from __future__ import annotations

import re
from typing import Any

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from app.auth import get_current_user
from app.db import get_pool
from app.hub import RealtimeHub
from app.matches import ensure_match_exists, match_exists_cached
from app.ratelimit import SlidingWindowLimiter

router = APIRouter(tags=["chat"])

chat_limiter = SlidingWindowLimiter(name="chat", max_events=5, window_seconds=10.0)

# Normalized Latin-script abuse list (English + common Hindi/Marathi slurs).
_BLOCKED_TERMS = {
    "fuck", "fucking", "fucker", "motherfucker", "shit", "bitch", "bastard",
    "asshole", "dick", "cunt", "idiot", "moron", "slut", "whore",
    "madarchod", "bhenchod", "behenchod", "chutiya", "chutiye", "bsdk",
    "bhosdike", "bhosdi", "gandu", "harami", "kamina", "kamine", "randi",
    "lavde", "laude", "lodu", "zavnya", "zhavnya", "zhavadya", "yedzhavya",
    "gaandu", "mc", "bc",
}

_LEET_MAP = str.maketrans({
    "0": "o",
    "1": "i",
    "3": "e",
    "4": "a",
    "5": "s",
    "7": "t",
    "@": "a",
    "$": "s",
    "!": "i",
})

_NON_ALPHA_RE = re.compile(r"[^a-z\s]+")
_REPEAT_RE = re.compile(r"(.)\1{2,}")
_COLLAPSE_RE = re.compile(r"(.)\1+")


def _normalize_text(text: str) -> str:
    lowered = text.lower().translate(_LEET_MAP)
    cleaned = _NON_ALPHA_RE.sub(" ", lowered)
    return _REPEAT_RE.sub(r"\1\1", cleaned)


def is_locally_abusive(text: str) -> bool:
    """Fast deterministic word-boundary check before calling an LLM."""
    normalized = _normalize_text(text)
    tokens = normalized.split()
    if not tokens:
        return False
    for token in tokens:
        if token in _BLOCKED_TERMS:
            return True
        collapsed = _COLLAPSE_RE.sub(r"\1", token)
        if collapsed in _BLOCKED_TERMS:
            return True
    # Catch spaced-out evasions like "f u c k" or "m c".
    joined = "".join(t for t in tokens if len(t) == 1)
    if len(joined) >= 2 and joined in _BLOCKED_TERMS:
        return True
    return False


class ChatRequest(BaseModel):
    text: str = Field(min_length=1, max_length=300)

    @field_validator("text")
    @classmethod
    def strip_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Message cannot be empty")
        if len(cleaned) > 300:
            raise ValueError("Message must be 300 characters or fewer")
        return cleaned


def _require_pool() -> asyncpg.Pool:
    pool = get_pool()
    if pool is None:
        raise HTTPException(status_code=503, detail="Database is unavailable")
    return pool


@router.get("/api/matches/{match_id}/chat")
async def list_chat(match_id: str):
    pool = _require_pool()
    if not await match_exists_cached(pool, match_id):
        raise HTTPException(status_code=404, detail="Match not found")
        rows = await conn.fetch(
            """
            SELECT m.id, m.match_id, m.user_id, u.name, m.text, m.created_at
            FROM chat_messages m
            JOIN users u ON u.id = m.user_id
            WHERE m.match_id = $1
            ORDER BY m.id DESC
            LIMIT 50
            """,
            match_id,
        )
    messages = [
        {
            "type": "chat",
            "id": int(r["id"]),
            "matchId": r["match_id"],
            "userId": int(r["user_id"]),
            "name": r["name"],
            "text": r["text"],
            "createdAt": r["created_at"].isoformat(),
        }
        for r in reversed(rows)
    ]
    return {"messages": messages}


@router.post("/api/matches/{match_id}/chat")
async def post_chat(
    match_id: str,
    payload: ChatRequest,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),
):
    pool = _require_pool()
    if not await match_exists_cached(pool, match_id):
        raise HTTPException(status_code=404, detail="Match not found")

    # Record attempt BEFORE moderation so abusive spam still hits the 10s rate limit.
    allowed = await chat_limiter.allow(user["id"])
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many messages. Limit is 5 messages per 10 seconds.",
        )

    if is_locally_abusive(payload.text):
        raise HTTPException(
            status_code=422,
            detail="Message blocked by moderation (abusive language).",
        )

    # Optional LLM moderation check (added in Phase 5; passes clean text if LLMs fail).
    try:
        from app.llm import moderate_chat

        flagged = await moderate_chat(payload.text, request.app.state.settings)
        if flagged is True:
            raise HTTPException(
                status_code=422,
                detail="Message blocked by AI moderation.",
            )
    except ImportError:
        pass

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            INSERT INTO chat_messages (match_id, user_id, text)
            VALUES ($1, $2, $3)
            RETURNING id, created_at
            """,
            match_id,
            user["id"],
            payload.text,
        )

    message = {
        "type": "chat",
        "id": int(row["id"]),
        "matchId": match_id,
        "userId": user["id"],
        "name": user["name"],
        "text": payload.text,
        "createdAt": row["created_at"].isoformat(),
    }
    hub: RealtimeHub = request.app.state.hub
    await hub.publish(match_id, message)
    return message
