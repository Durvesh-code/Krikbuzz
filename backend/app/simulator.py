from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import asyncpg

from app.config import Settings
from app.cricket import score_prediction
from app.hub import RealtimeHub
from app.matches import format_ball_payload
from app.script import DEMO_MATCH_ID, DEMO_SCRIPT

logger = logging.getLogger(__name__)

# Atomic Lua scripts so a worker only refreshes or releases a lock it owns.
_LUA_REFRESH_LOCK = """
if redis.call("GET", KEYS[1]) == ARGV[1] then
    return redis.call("EXPIRE", KEYS[1], tonumber(ARGV[2]))
end
return 0
"""

_LUA_RELEASE_LOCK = """
if redis.call("GET", KEYS[1]) == ARGV[1] then
    return redis.call("DEL", KEYS[1])
end
return 0
"""


async def _score_over_predictions(
    conn: asyncpg.Connection,
    match_id: str,
    cycle: int,
    innings: int,
    over_no: int,
) -> int:
    """Score pending predictions for a finished over inside the caller's transaction."""
    pending = await conn.fetch(
        """
        SELECT id, bucket
        FROM predictions
        WHERE match_id = $1 AND cycle = $2 AND innings = $3 AND over_no = $4 AND points IS NULL
        """,
        match_id,
        cycle,
        innings,
        over_no,
    )
    if not pending:
        return 0

    over_runs = await conn.fetchval(
        """
        SELECT COALESCE(SUM(runs_bat + extra_runs), 0)
        FROM balls
        WHERE match_id = $1 AND cycle = $2 AND innings = $3 AND over_no = $4
        """,
        match_id,
        cycle,
        innings,
        over_no,
    )
    actual_runs = int(over_runs)
    for row in pending:
        pts = score_prediction(row["bucket"], actual_runs)
        await conn.execute(
            "UPDATE predictions SET points = $1 WHERE id = $2 AND points IS NULL",
            pts,
            row["id"],
        )
    return len(pending)


async def fetch_leaderboard(conn: asyncpg.Connection, match_id: str) -> list[dict[str, Any]]:
    rows = await conn.fetch(
        """
        SELECT u.id AS user_id, u.name, COALESCE(SUM(p.points), 0)::BIGINT AS points
        FROM predictions p
        JOIN users u ON u.id = p.user_id
        WHERE p.match_id = $1 AND p.points IS NOT NULL
        GROUP BY u.id, u.name
        ORDER BY points DESC, u.name ASC
        LIMIT 50
        """,
        match_id,
    )
    return [
        {
            "userId": int(r["user_id"]),
            "name": r["name"],
            "points": int(r["points"]),
        }
        for r in rows
    ]


async def bowl_next_ball(
    pool: asyncpg.Pool,
    hub: RealtimeHub,
    match_id: str,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Advance match by one ball inside a transaction, then publish after commit."""
    scored_count = 0
    leaderboard: list[dict[str, Any]] | None = None
    innings_ended_info: tuple[int, int] | None = None

    async with pool.acquire() as conn:
        async with conn.transaction():
            match_row = await conn.fetchrow(
                "SELECT id FROM matches WHERE id = $1 FOR UPDATE",
                match_id,
            )
            if match_row is None:
                raise KeyError(f"Match not found: {match_id}")

            last = await conn.fetchrow(
                """
                SELECT seq, cycle, script_idx
                FROM balls
                WHERE match_id = $1
                ORDER BY seq DESC
                LIMIT 1
                """,
                match_id,
            )

            if last is None:
                seq = 1
                cycle = 1
                script_idx = 0
            else:
                prev_script = DEMO_SCRIPT[int(last["script_idx"])]
                seq = int(last["seq"]) + 1
                if prev_script.match_ended:
                    cycle = int(last["cycle"]) + 1
                    script_idx = 0
                else:
                    cycle = int(last["cycle"])
                    script_idx = int(last["script_idx"]) + 1

            sb = DEMO_SCRIPT[script_idx]

            await conn.execute(
                """
                INSERT INTO balls (
                    seq, cycle, innings, over_no, ball_no, script_idx,
                    runs_bat, extra_runs, total_runs, total_wickets, legal_balls,
                    is_wicket, match_id, batter, bowler, extra_type, wicket_type
                ) VALUES (
                    $1, $2, $3, $4, $5, $6,
                    $7, $8, $9, $10, $11,
                    $12, $13, $14, $15, $16, $17
                )
                """,
                seq,
                cycle,
                sb.innings,
                sb.over_no,
                sb.ball_no,
                sb.script_idx,
                sb.runs_bat,
                sb.extra_runs,
                sb.total_runs,
                sb.total_wickets,
                sb.legal_balls,
                sb.is_wicket,
                match_id,
                sb.batter,
                sb.bowler,
                sb.extra_type,
                sb.wicket_type,
            )

            commentary_text = await conn.fetchval(
                "SELECT text FROM commentary WHERE match_id = $1 AND script_idx = $2",
                match_id,
                sb.script_idx,
            )

            # Score when an over finishes OR when an innings ends mid-over.
            if sb.over_ended or sb.innings_ended:
                scored_count = await _score_over_predictions(
                    conn, match_id, cycle, sb.innings, sb.over_no
                )
                if scored_count > 0:
                    leaderboard = await fetch_leaderboard(conn, match_id)

            if sb.innings_ended:
                innings_ended_info = (cycle, sb.innings)

    ball_payload = format_ball_payload(
        {
            "match_id": match_id,
            "seq": seq,
            "cycle": cycle,
            "innings": sb.innings,
            "over_no": sb.over_no,
            "ball_no": sb.ball_no,
            "batter": sb.batter,
            "bowler": sb.bowler,
            "runs_bat": sb.runs_bat,
            "extra_type": sb.extra_type,
            "extra_runs": sb.extra_runs,
            "is_wicket": sb.is_wicket,
            "wicket_type": sb.wicket_type,
            "total_runs": sb.total_runs,
            "total_wickets": sb.total_wickets,
            "legal_balls": sb.legal_balls,
            "commentary": commentary_text,
        }
    )

    await hub.publish(match_id, ball_payload)

    if leaderboard is not None:
        await hub.publish(
            match_id,
            {"type": "leaderboard", "matchId": match_id, "leaderboard": leaderboard},
        )

    if innings_ended_info is not None and settings is not None:
        # Fire summary generation asynchronously so it never delays the live ball feed.
        try:
            from app.summary import publish_innings_summary

            cycle_no, inn_no = innings_ended_info
            asyncio.create_task(
                publish_innings_summary(pool, hub, match_id, cycle_no, inn_no, settings)
            )
        except ImportError:
            pass

    return ball_payload


class LeaderLock:
    """Optional Redis lock so only one worker runs the simulator in G1."""

    def __init__(self, redis_client: Any, key: str, owner: str, ttl_seconds: int = 10) -> None:
        self._redis = redis_client
        self._key = key
        self._owner = owner
        self._ttl = ttl_seconds
        self.held = False

    async def ensure(self) -> bool:
        if self._redis is None:
            self.held = True
            return True
        try:
            if self.held:
                refreshed = await self._redis.eval(
                    _LUA_REFRESH_LOCK, 1, self._key, self._owner, str(self._ttl)
                )
                if int(refreshed or 0) == 1:
                    return True
                self.held = False
            acquired = await self._redis.set(self._key, self._owner, nx=True, ex=self._ttl)
            self.held = bool(acquired)
            return self.held
        except Exception:
            logger.exception("Redis lock check failed; skipping tick safely.")
            self.held = False
            return False

    async def release(self) -> None:
        if self._redis is None or not self.held:
            self.held = False
            return
        try:
            await self._redis.eval(_LUA_RELEASE_LOCK, 1, self._key, self._owner)
        except Exception:
            pass
        self.held = False


async def run_simulator_loop(
    pool: asyncpg.Pool,
    hub: RealtimeHub,
    settings: Settings,
    leader_lock: LeaderLock | None = None,
) -> None:
    interval = max(0.5, settings.ball_interval)
    next_tick = time.monotonic()
    logger.info("Simulator loop started for match=%s interval=%.2fs", DEMO_MATCH_ID, interval)

    try:
        while True:
            next_tick += interval
            try:
                is_leader = True if leader_lock is None else await leader_lock.ensure()
                if is_leader:
                    await bowl_next_ball(pool, hub, DEMO_MATCH_ID, settings=settings)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Simulator tick failed; continuing next tick.")

            sleep_for = next_tick - time.monotonic()
            if sleep_for > 0:
                await asyncio.sleep(sleep_for)
            else:
                next_tick = time.monotonic()
    finally:
        if leader_lock is not None:
            await leader_lock.release()
