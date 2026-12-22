from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.ask import ask_limiter
from app.ask import router as ask_router
from app.auth import router as auth_router
from app.auth import seed_admin
from app.chat import chat_limiter
from app.chat import router as chat_router
from app.config import load_settings
from app.db import close_pool, init_pool
from app.hub import RealtimeHub
from app.llm import seed_commentary_background
from app.matches import router as matches_router
from app.predictions import router as predictions_router
from app.scorecard import router as scorecard_router
from app.script import DEMO_MATCH_ID, DEMO_TITLE, TEAM_A, TEAM_B
from app.simulator import LeaderLock, run_simulator_loop

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

settings = load_settings()
hub = RealtimeHub()


@asynccontextmanager
async def lifespan(application: FastAPI):
    logger.info("Starting Krikbuzz Live instance=%s", settings.instance_id)
    pool = await init_pool(settings)
    application.state.hub = hub
    application.state.redis = None
    application.state.simulator_task = None
    application.state.commentary_task = None

    leader_lock: LeaderLock | None = None
    if settings.redis_url:
        try:
            import redis.asyncio as aioredis

            redis_client = aioredis.from_url(settings.redis_url, decode_responses=True)
            await redis_client.ping()
            application.state.redis = redis_client
            await hub.attach_redis(redis_client)
            chat_limiter.attach_redis(redis_client)
            ask_limiter.attach_redis(redis_client)
            leader_lock = LeaderLock(
                redis_client,
                key=f"krikbuzz:leader:{DEMO_MATCH_ID}",
                owner=settings.instance_id,
                ttl_seconds=10,
            )
            logger.info("Connected to Redis for pub/sub, rate limiting, and leader lock.")
        except Exception:
            logger.exception("Redis connection failed; running in single-instance local mode.")

    if pool is not None:
        try:
            async with pool.acquire() as conn:
                await conn.execute(
                    """
                    INSERT INTO matches (id, title, team_a, team_b)
                    VALUES ($1, $2, $3, $4)
                    ON CONFLICT (id) DO NOTHING
                    """,
                    DEMO_MATCH_ID,
                    DEMO_TITLE,
                    TEAM_A,
                    TEAM_B,
                )
            await seed_admin(pool, settings)
            application.state.simulator_task = asyncio.create_task(
                run_simulator_loop(pool, hub, settings, leader_lock=leader_lock)
            )
            should_seed_commentary = True
            if application.state.redis is not None:
                try:
                    acquired = await application.state.redis.set(
                        "krikbuzz:seed_commentary",
                        settings.instance_id,
                        nx=True,
                        ex=300,
                    )
                    should_seed_commentary = bool(acquired)
                except Exception:
                    should_seed_commentary = False
            if should_seed_commentary:
                application.state.commentary_task = asyncio.create_task(
                    seed_commentary_background(pool, settings)
                )
        except Exception:
            logger.exception("Startup DB seed skipped (run schema.sql if tables are missing).")

    yield

    for task_attr in ("simulator_task", "commentary_task"):
        task = getattr(application.state, task_attr, None)
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
    await hub.close()
    if application.state.redis is not None:
        try:
            await application.state.redis.aclose()
        except Exception:
            pass
    await close_pool()


app = FastAPI(title="Krikbuzz Live", lifespan=lifespan)
app.state.settings = settings
app.state.hub = hub
app.include_router(auth_router)
app.include_router(matches_router)
app.include_router(scorecard_router)
app.include_router(predictions_router)
app.include_router(chat_router)
app.include_router(ask_router)

# Compress HTTP responses to stay comfortably inside Render's free bandwidth limit.
app.add_middleware(GZipMiddleware, minimum_size=500)


@app.middleware("http")
async def add_instance_header(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Instance-Id"] = settings.instance_id
    return response


@app.api_route("/api/health", methods=["GET", "HEAD"])
async def health():
    # Intentionally performs no DB call so health checks stay fast and isolated.
    return {"status": "ok"}


def _mount_frontend(application: FastAPI, static_dir: Path) -> None:
    resolved_root = static_dir.resolve()
    index_file = resolved_root / "index.html"
    assets_dir = resolved_root / "assets"

    if assets_dir.is_dir():
        application.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @application.api_route("/{full_path:path}", methods=["GET", "HEAD"])
    async def spa_fallback(full_path: str):
        if full_path.startswith("api/"):
            return JSONResponse(status_code=404, content={"detail": "Not found"})

        if not index_file.is_file():
            return JSONResponse(
                status_code=503,
                content={"detail": "Frontend build not found. Run npm run build in frontend/."},
            )

        if full_path:
            candidate = (resolved_root / full_path).resolve()
            if candidate.is_file() and candidate.is_relative_to(resolved_root):
                return FileResponse(str(candidate))

        return FileResponse(str(index_file))


_mount_frontend(app, settings.static_dir)
