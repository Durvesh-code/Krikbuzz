from __future__ import annotations

from typing import Any, Literal

import asyncpg
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth import get_current_user
from app.cricket import next_over_target
from app.db import get_pool
from app.matches import ensure_match_exists
from app.script import DEMO_SCRIPT
from app.simulator import fetch_leaderboard

router = APIRouter(tags=["predictions"])

BucketType = Literal["0-5", "6-10", "11+"]


class PredictionRequest(BaseModel):
    innings: int = Field(ge=1, le=2)
    over: int = Field(ge=1, le=20)
    bucket: BucketType


def _require_pool() -> asyncpg.Pool:
    pool = get_pool()
    if pool is None:
        raise HTTPException(status_code=503, detail="Database is unavailable")
    return pool


@router.post("/api/matches/{match_id}/predictions")
async def create_prediction(
    match_id: str,
    payload: PredictionRequest,
    user: dict[str, Any] = Depends(get_current_user),
):
    pool = _require_pool()
    async with pool.acquire() as conn:
        await ensure_match_exists(conn, match_id)
        last = await conn.fetchrow(
            """
            SELECT cycle, innings, over_no, script_idx
            FROM balls
            WHERE match_id = $1
            ORDER BY seq DESC
            LIMIT 1
            """,
            match_id,
        )

        if last is None:
            expected = next_over_target(cycle=1, innings=1, last_over_no=None, innings_ended=False)
        else:
            sb = DEMO_SCRIPT[int(last["script_idx"])]
            expected = next_over_target(
                cycle=int(last["cycle"]),
                innings=int(last["innings"]),
                last_over_no=int(last["over_no"]),
                innings_ended=sb.innings_ended,
            )

        if payload.innings != expected["innings"] or payload.over != expected["over"]:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Predictions are only open for innings {expected['innings']}, "
                    f"over {expected['over']}"
                ),
            )

        try:
            # Single atomic insert: refuses if any delivery (even a wide) exists for that over.
            row = await conn.fetchrow(
                """
                INSERT INTO predictions (match_id, cycle, innings, over_no, user_id, bucket)
                SELECT $1, $2, $3, $4, $5, $6
                WHERE NOT EXISTS (
                    SELECT 1 FROM balls
                    WHERE match_id = $1 AND cycle = $2 AND innings = $3 AND over_no = $4
                )
                RETURNING id, match_id, cycle, innings, over_no, user_id, bucket, points, created_at
                """,
                match_id,
                expected["cycle"],
                payload.innings,
                payload.over,
                user["id"],
                payload.bucket,
            )
        except asyncpg.UniqueViolationError as exc:
            raise HTTPException(
                status_code=409,
                detail="You already submitted a prediction for this over",
            ) from exc

        if row is None:
            raise HTTPException(
                status_code=409,
                detail="Over has already started; predictions are locked",
            )

    return {
        "prediction": {
            "id": int(row["id"]),
            "matchId": row["match_id"],
            "cycle": int(row["cycle"]),
            "innings": int(row["innings"]),
            "over": int(row["over_no"]),
            "userId": int(row["user_id"]),
            "bucket": row["bucket"],
            "points": row["points"],
            "createdAt": row["created_at"].isoformat(),
        }
    }


@router.get("/api/matches/{match_id}/predictions/mine")
async def my_predictions(
    match_id: str,
    user: dict[str, Any] = Depends(get_current_user),
):
    pool = _require_pool()
    async with pool.acquire() as conn:
        await ensure_match_exists(conn, match_id)
        rows = await conn.fetch(
            """
            SELECT id, cycle, innings, over_no, bucket, points, created_at
            FROM predictions
            WHERE match_id = $1 AND user_id = $2
            ORDER BY id DESC
            LIMIT 20
            """,
            match_id,
            user["id"],
        )
    return {
        "predictions": [
            {
                "id": int(r["id"]),
                "cycle": int(r["cycle"]),
                "innings": int(r["innings"]),
                "over": int(r["over_no"]),
                "bucket": r["bucket"],
                "points": int(r["points"]) if r["points"] is not None else None,
                "createdAt": r["created_at"].isoformat(),
            }
            for r in rows
        ]
    }


@router.get("/api/matches/{match_id}/leaderboard")
async def get_leaderboard(match_id: str):
    pool = _require_pool()
    async with pool.acquire() as conn:
        await ensure_match_exists(conn, match_id)
        board = await fetch_leaderboard(conn, match_id)
    return {"leaderboard": board}
