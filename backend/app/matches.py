from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query, Request, WebSocket, WebSocketDisconnect

from app.auth import require_admin
from app.cricket import calc_run_rate, format_overs, next_over_target
from app.db import get_pool
from app.hub import RealtimeHub
from app.script import DEMO_SCRIPT

logger = logging.getLogger(__name__)

router = APIRouter(tags=["matches"])

MAX_REPLAY_BALLS = 5000
REPLAY_CHUNK_SIZE = 500
# Cache confirmed match IDs in memory to avoid 50 redundant DB lookups on WS reconnect storms.
_known_match_ids: set[str] = set()


def template_commentary(
    bowler: str,
    batter: str,
    runs_bat: int,
    extra_type: str | None,
    extra_runs: int,
    is_wicket: bool,
    wicket_type: str | None,
) -> str:
    """Deterministic fallback line built strictly from this ball's own fields."""
    if is_wicket:
        label = (wicket_type or "out").replace("_", " ").upper()
        return f"WICKET! {bowler} to {batter}, {label}!"
    if extra_type == "wide":
        if extra_runs > 1:
            return f"{bowler} to {batter}, wide plus {extra_runs - 1} run(s) ({extra_runs} extras)."
        return f"{bowler} to {batter}, wide ball ({extra_runs} extra)."
    if extra_type == "no_ball":
        if runs_bat > 0:
            return f"{bowler} to {batter}, no-ball and {runs_bat} off the bat!"
        return f"{bowler} to {batter}, no-ball ({extra_runs} extra)."
    if extra_type in ("bye", "leg_bye"):
        label = "leg bye" if extra_type == "leg_bye" else "bye"
        return f"{bowler} to {batter}, {extra_runs} {label}(s)."
    if runs_bat == 6:
        return f"{bowler} to {batter}, SIX!"
    if runs_bat == 4:
        return f"{bowler} to {batter}, FOUR!"
    if runs_bat == 0:
        return f"{bowler} to {batter}, no run."
    if runs_bat == 1:
        return f"{bowler} to {batter}, 1 run."
    return f"{bowler} to {batter}, {runs_bat} runs."


def format_ball_payload(row: asyncpg.Record | dict[str, Any]) -> dict[str, Any]:
    commentary = row["commentary"] if row["commentary"] else template_commentary(
        row["bowler"],
        row["batter"],
        int(row["runs_bat"]),
        row["extra_type"],
        int(row["extra_runs"]),
        bool(row["is_wicket"]),
        row["wicket_type"],
    )
    legal_balls = int(row["legal_balls"])
    total_runs = int(row["total_runs"])
    return {
        "type": "ball",
        "seq": int(row["seq"]),
        "matchId": row["match_id"],
        "cycle": int(row["cycle"]),
        "innings": int(row["innings"]),
        "over": int(row["over_no"]),
        "ball": int(row["ball_no"]),
        "batter": row["batter"],
        "bowler": row["bowler"],
        "runs": int(row["runs_bat"]),
        "extraType": row["extra_type"],
        "extraRuns": int(row["extra_runs"]),
        "isWicket": bool(row["is_wicket"]),
        "wicketType": row["wicket_type"],
        "commentary": commentary,
        "score": {
            "runs": total_runs,
            "wickets": int(row["total_wickets"]),
            "overs": format_overs(legal_balls),
            "runRate": calc_run_rate(total_runs, legal_balls),
        },
    }


def _require_pool() -> asyncpg.Pool:
    pool = get_pool()
    if pool is None:
        raise HTTPException(status_code=503, detail="Database is unavailable")
    return pool


async def ensure_match_exists(conn: asyncpg.Connection, match_id: str) -> asyncpg.Record:
    row = await conn.fetchrow(
        "SELECT id, title, team_a, team_b FROM matches WHERE id = $1",
        match_id,
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Match not found")
    _known_match_ids.add(match_id)
    return row


async def match_exists_cached(pool: asyncpg.Pool, match_id: str) -> bool:
    if match_id in _known_match_ids:
        return True
    async with pool.acquire() as conn:
        exists = await conn.fetchval("SELECT 1 FROM matches WHERE id = $1", match_id)
    if exists:
        _known_match_ids.add(match_id)
        return True
    return False


@router.get("/api/matches")
async def list_matches():
    pool = _require_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT
                m.id, m.title, m.team_a, m.team_b,
                b.seq, b.cycle, b.innings, b.over_no, b.script_idx,
                b.total_runs, b.total_wickets, b.legal_balls
            FROM matches m
            LEFT JOIN LATERAL (
                SELECT seq, cycle, innings, over_no, script_idx,
                       total_runs, total_wickets, legal_balls
                FROM balls
                WHERE balls.match_id = m.id
                ORDER BY seq DESC
                LIMIT 1
            ) b ON TRUE
            ORDER BY m.id ASC
            """
        )

    matches: list[dict[str, Any]] = []
    for r in rows:
        if r["seq"] is None:
            matches.append(
                {
                    "id": r["id"],
                    "title": r["title"],
                    "teamA": r["team_a"],
                    "teamB": r["team_b"],
                    "cycle": 1,
                    "innings": 1,
                    "runs": 0,
                    "wickets": 0,
                    "overs": "0.0",
                    "runRate": 0.0,
                    "target": None,
                    "lastSeq": 0,
                    "nextOver": {"innings": 1, "over": 1},
                }
            )
            continue

        script_ball = DEMO_SCRIPT[int(r["script_idx"])]
        target_info = next_over_target(
            cycle=int(r["cycle"]),
            innings=int(r["innings"]),
            last_over_no=int(r["over_no"]),
            innings_ended=script_ball.innings_ended,
        )
        legal_balls = int(r["legal_balls"])
        total_runs = int(r["total_runs"])
        matches.append(
            {
                "id": r["id"],
                "title": r["title"],
                "teamA": r["team_a"],
                "teamB": r["team_b"],
                "cycle": int(r["cycle"]),
                "innings": int(r["innings"]),
                "runs": total_runs,
                "wickets": int(r["total_wickets"]),
                "overs": format_overs(legal_balls),
                "runRate": calc_run_rate(total_runs, legal_balls),
                "target": script_ball.target,
                "lastSeq": int(r["seq"]),
                "nextOver": {"innings": target_info["innings"], "over": target_info["over"]},
            }
        )
    return {"matches": matches}


@router.get("/api/matches/{match_id}/balls")
async def get_balls(match_id: str, since: int = Query(0)):
    pool = _require_pool()
    effective_since = max(0, since)
    async with pool.acquire() as conn:
        await ensure_match_exists(conn, match_id)
        rows = await conn.fetch(
            """
            SELECT
                b.match_id, b.seq, b.cycle, b.innings, b.over_no, b.ball_no,
                b.batter, b.bowler, b.runs_bat, b.extra_type, b.extra_runs,
                b.is_wicket, b.wicket_type, b.total_runs, b.total_wickets,
                b.legal_balls, c.text AS commentary
            FROM balls b
            LEFT JOIN commentary c
                ON c.match_id = b.match_id AND c.script_idx = b.script_idx
            WHERE b.match_id = $1 AND b.seq > $2
            ORDER BY b.seq ASC
            LIMIT $3
            """,
            match_id,
            effective_since,
            MAX_REPLAY_BALLS,
        )
    return {"balls": [format_ball_payload(r) for r in rows]}


@router.post("/api/matches/{match_id}/simulate")
async def simulate_one(
    match_id: str,
    request: Request,
    _admin: dict[str, Any] = Depends(require_admin),
):
    from app.simulator import bowl_next_ball

    pool = _require_pool()
    hub: RealtimeHub = request.app.state.hub
    settings = request.app.state.settings
    try:
        ball = await bowl_next_ball(pool, hub, match_id, settings=settings)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Match not found") from exc
    return ball


@router.websocket("/ws")
async def websocket_match(websocket: WebSocket):
    match_id = (websocket.query_params.get("matchId") or "").strip()
    since_raw = websocket.query_params.get("since")

    if not match_id:
        await websocket.close(code=1008, reason="matchId is required")
        return

    since: int | None = None
    if since_raw is not None and since_raw.strip() != "":
        try:
            since = max(0, int(since_raw))
        except ValueError:
            await websocket.close(code=1008, reason="Invalid since parameter")
            return

    pool = get_pool()
    if pool is None:
        await websocket.close(code=1011, reason="Database unavailable")
        return

    # Use in-memory match cache so 50 concurrent sockets don't queue on Postgres.
    if not await match_exists_cached(pool, match_id):
        await websocket.close(code=1008, reason="Match not found")
        return

    hub: RealtimeHub = websocket.app.state.hub

    # Step 1: accept and register queue FIRST so live events pile up during DB replay.
    await websocket.accept()
    queue = hub.register(match_id, websocket)
    last_sent = since if since is not None else -1

    async def _watch_disconnect() -> None:
        try:
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            pass
        except Exception:
            pass

    receiver = asyncio.create_task(_watch_disconnect())

    try:
        # Step 2: replay missed balls in chunks of 500, borrowing/releasing DB per chunk.
        if since is not None:
            latest_cached = hub.last_seq.get(match_id)
            if latest_cached is not None and since >= latest_cached:
                # Client is already caught up — skip DB replay queries completely.
                cursor = latest_cached
                replayed = MAX_REPLAY_BALLS
            else:
                if latest_cached is not None:
                    max_seq = latest_cached
                else:
                    async with pool.acquire() as conn:
                        max_seq = int(
                            await conn.fetchval(
                                "SELECT COALESCE(MAX(seq), 0) FROM balls WHERE match_id = $1",
                                match_id,
                            )
                        )
                cursor = max(since, max_seq - MAX_REPLAY_BALLS)
                replayed = 0
            while replayed < MAX_REPLAY_BALLS and not receiver.done():
                batch_limit = min(REPLAY_CHUNK_SIZE, MAX_REPLAY_BALLS - replayed)
                async with pool.acquire() as conn:
                    rows = await conn.fetch(
                        """
                        SELECT
                            b.match_id, b.seq, b.cycle, b.innings, b.over_no, b.ball_no,
                            b.batter, b.bowler, b.runs_bat, b.extra_type, b.extra_runs,
                            b.is_wicket, b.wicket_type, b.total_runs, b.total_wickets,
                            b.legal_balls, c.text AS commentary
                        FROM balls b
                        LEFT JOIN commentary c
                            ON c.match_id = b.match_id AND c.script_idx = b.script_idx
                        WHERE b.match_id = $1 AND b.seq > $2
                        ORDER BY b.seq ASC
                        LIMIT $3
                        """,
                        match_id,
                        cursor,
                        batch_limit,
                    )
                if not rows:
                    break
                for row in rows:
                    if receiver.done():
                        break
                    ball = format_ball_payload(row)
                    await websocket.send_text(json.dumps(ball, separators=(",", ":")))
                    cursor = ball["seq"]
                    last_sent = ball["seq"]
                    replayed += 1
                if len(rows) < batch_limit:
                    break

        # Step 3: drain live queue forever, dropping duplicate balls with seq <= last_sent.
        while not receiver.done():
            get_task = asyncio.create_task(queue.get())
            done, pending = await asyncio.wait(
                {get_task, receiver},
                return_when=asyncio.FIRST_COMPLETED,
            )
            if receiver in done:
                get_task.cancel()
                try:
                    await get_task
                except asyncio.CancelledError:
                    pass
                break

            payload = get_task.result()
            frame = json.loads(payload)
            if frame.get("type") == "ball" and frame.get("seq", -1) <= last_sent:
                continue
            if frame.get("type") == "ball":
                last_sent = frame["seq"]
            await websocket.send_text(payload)
    except WebSocketDisconnect:
        pass
    except Exception:
        logger.debug("WebSocket loop ended for match=%s", match_id, exc_info=True)
    finally:
        receiver.cancel()
        try:
            await receiver
        except asyncio.CancelledError:
            pass
        hub.unregister(match_id, queue)
