from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any

import asyncpg
import httpx

from app.config import Settings
from app.script import DEMO_MATCH_ID, DEMO_SCRIPT, ScriptBall

logger = logging.getLogger(__name__)

GEMINI_CHAT_URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"
OPENROUTER_CHAT_URL = "https://openrouter.ai/api/v1/chat/completions"

COMMENTARY_BATCH_SIZE = 20
COMMENTARY_BATCH_DELAY_SECONDS = 10.0

_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
_JSON_OBJ_RE = re.compile(r"\{.*\}", re.DOTALL)


def _providers(settings: Settings, *, prefer_fast: bool = False) -> list[dict[str, Any]]:
    gemini: list[dict[str, Any]] = []
    if settings.gemini_api_key:
        gemini.append(
            {
                "name": "gemini-3.5-flash-lite",
                "url": GEMINI_CHAT_URL,
                "key": settings.gemini_api_key,
                "model": "gemini-3.5-flash-lite",
                "extra": {"reasoning_effort": "minimal"},
            }
        )
        gemini.append(
            {
                "name": "gemini-3.1-flash-lite",
                "url": GEMINI_CHAT_URL,
                "key": settings.gemini_api_key,
                "model": "gemini-3.1-flash-lite",
                "extra": {"reasoning_effort": "minimal"},
            }
        )

    groq: list[dict[str, Any]] = []
    if settings.groq_api_key:
        groq.append(
            {
                "name": "groq-gpt-oss-20b",
                "url": GROQ_CHAT_URL,
                "key": settings.groq_api_key,
                "model": "openai/gpt-oss-20b",
                "extra": {"reasoning_effort": "low"},
            }
        )

    openrouter: list[dict[str, Any]] = []
    if settings.openrouter_api_key:
        openrouter.append(
            {
                "name": f"openrouter-{settings.openrouter_model}",
                "url": OPENROUTER_CHAT_URL,
                "key": settings.openrouter_api_key,
                "model": settings.openrouter_model,
                "extra": {},
            }
        )

    # Interactive calls (chat moderation, Ask) prefer low-latency Groq first so
    # sequential chat bursts stay well inside the 10s sliding rate-limit window.
    if prefer_fast:
        return groq + gemini + openrouter
    return gemini + groq + openrouter


def extract_json_object(raw: str | None) -> dict[str, Any] | None:
    if not raw:
        return None
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        match = _JSON_OBJ_RE.search(text)
        if not match:
            return None
        try:
            parsed = json.loads(match.group(0))
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            return None


async def chat_completion(
    messages: list[dict[str, str]],
    settings: Settings,
    *,
    timeout_s: float = 4.0,
    max_tokens: int = 512,
    total_budget_s: float | None = None,
    prefer_fast: bool = False,
) -> str | None:
    """Call providers in priority order; return None if every provider fails."""
    providers = _providers(settings, prefer_fast=prefer_fast)
    if not providers:
        return None

    deadline = (asyncio.get_running_loop().time() + total_budget_s) if total_budget_s else None

    async with httpx.AsyncClient() as client:
        for provider in providers:
            req_timeout = timeout_s
            if deadline is not None:
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0.2:
                    return None
                req_timeout = min(timeout_s, remaining)

            payload: dict[str, Any] = {
                "model": provider["model"],
                "messages": messages,
                "temperature": 0.2,
                "max_tokens": max_tokens,
                **provider["extra"],
            }
            headers = {
                "Authorization": f"Bearer {provider['key']}",
                "Content-Type": "application/json",
            }
            try:
                resp = await client.post(
                    provider["url"],
                    json=payload,
                    headers=headers,
                    timeout=req_timeout,
                )
                if resp.status_code != 200:
                    logger.warning(
                        "LLM %s returned HTTP %s; trying next.",
                        provider["name"],
                        resp.status_code,
                    )
                    continue
                data = resp.json()
                content = data["choices"][0]["message"]["content"]
                if isinstance(content, str) and content.strip():
                    return content.strip()
            except Exception as exc:
                logger.warning("LLM %s failed (%s); trying next.", provider["name"], exc.__class__.__name__)
    return None


async def moderate_chat(text: str, settings: Settings) -> bool | None:
    """Return True if abusive, False if clean, None if all LLMs unavailable."""
    messages = [
        {
            "role": "system",
            "content": (
                "You are a cricket fan-chat moderator. Detect hate speech, slurs, profanity, "
                "threats, sexual harassment, or abusive insults in English, Hindi, or Marathi "
                "(including Latin script/Hinglish and obfuscated spelling). Normal sports banter "
                "and criticism of bowling/batting are NOT abusive. "
                'Reply with ONLY JSON: {"abusive": true} or {"abusive": false}.'
            ),
        },
        {"role": "user", "content": text},
    ]
    raw = await chat_completion(
        messages,
        settings,
        timeout_s=1.2,
        max_tokens=256,
        total_budget_s=1.5,
        prefer_fast=True,
    )
    parsed = extract_json_object(raw)
    if parsed is None or not isinstance(parsed.get("abusive"), bool):
        return None
    return parsed["abusive"]


def allowed_numbers_for_ball(ball: ScriptBall) -> set[str]:
    allowed = {
        str(ball.runs_bat),
        str(ball.extra_runs),
        str(ball.runs_bat + ball.extra_runs),
    }
    if ball.extra_type == "wide" and ball.extra_runs > 1:
        allowed.add(str(ball.extra_runs - 1))
    return allowed


def commentary_line_is_grounded(line: str, ball: ScriptBall) -> bool:
    """Reject empty, multi-line, overly long, or number-hallucinating lines."""
    if not isinstance(line, str):
        return False
    cleaned = line.strip()
    if not cleaned or len(cleaned) > 160 or "\n" in cleaned:
        return False
    allowed = allowed_numbers_for_ball(ball)
    for num in _NUMBER_RE.findall(cleaned):
        if num not in allowed:
            return False
    return True


def _ball_prompt_fields(ball: ScriptBall) -> dict[str, Any]:
    return {
        "idx": ball.script_idx,
        "bowler": ball.bowler,
        "batter": ball.batter,
        "runs_bat": ball.runs_bat,
        "extra_type": ball.extra_type,
        "extra_runs": ball.extra_runs,
        "is_wicket": ball.is_wicket,
        "wicket_type": ball.wicket_type,
    }


async def generate_commentary_batch(
    batch: list[ScriptBall],
    settings: Settings,
) -> dict[int, str]:
    items = [_ball_prompt_fields(b) for b in batch]
    by_idx = {b.script_idx: b for b in batch}
    messages = [
        {
            "role": "system",
            "content": (
                "Write exactly ONE punchy cricket commentary line per delivery using ONLY "
                "the JSON fields provided for that delivery. Do NOT mention total score, "
                "overs, distances, speeds, strike rates, or any extra numbers not present in "
                "that delivery's own fields. Avoid all digits unless directly quoting runs/extras "
                "from that delivery. "
                'Reply with ONLY JSON: {"lines": [{"idx": 0, "text": "..."}]}.'
            ),
        },
        {"role": "user", "content": json.dumps(items, separators=(",", ":"))},
    ]
    raw = await chat_completion(messages, settings, timeout_s=8.0, max_tokens=2048)
    parsed = extract_json_object(raw)
    if not parsed or not isinstance(parsed.get("lines"), list):
        return {}

    valid: dict[int, str] = {}
    for entry in parsed["lines"]:
        if not isinstance(entry, dict):
            continue
        idx = entry.get("idx")
        text = entry.get("text")
        if isinstance(idx, int) and idx in by_idx and isinstance(text, str):
            cleaned = " ".join(text.strip().split())
            if commentary_line_is_grounded(cleaned, by_idx[idx]):
                valid[idx] = cleaned
    return valid


async def seed_commentary_background(
    pool: asyncpg.Pool,
    settings: Settings,
    match_id: str = DEMO_MATCH_ID,
) -> None:
    """Populate commentary table once per script_idx (20 balls/req, 10s apart)."""
    if not _providers(settings):
        logger.info("No LLM API keys configured; skipping commentary pre-generation.")
        return

    try:
        async with pool.acquire() as conn:
            existing_rows = await conn.fetch(
                "SELECT script_idx FROM commentary WHERE match_id = $1 AND script_idx >= 0",
                match_id,
            )
        existing = {int(r["script_idx"]) for r in existing_rows}
        missing = [b for b in DEMO_SCRIPT if b.script_idx not in existing]
        if not missing:
            logger.info("All %d commentary lines already cached.", len(DEMO_SCRIPT))
            return

        logger.info(
            "Generating commentary for %d/%d uncached balls in batches of %d.",
            len(missing),
            len(DEMO_SCRIPT),
            COMMENTARY_BATCH_SIZE,
        )
        saved_total = 0
        for start in range(0, len(missing), COMMENTARY_BATCH_SIZE):
            batch = missing[start : start + COMMENTARY_BATCH_SIZE]
            generated = await generate_commentary_batch(batch, settings)
            if generated:
                async with pool.acquire() as conn:
                    await conn.executemany(
                        """
                        INSERT INTO commentary (match_id, script_idx, text)
                        VALUES ($1, $2, $3)
                        ON CONFLICT (match_id, script_idx) DO NOTHING
                        """,
                        [(match_id, idx, text) for idx, text in generated.items()],
                    )
                saved_total += len(generated)
            if start + COMMENTARY_BATCH_SIZE < len(missing):
                await asyncio.sleep(COMMENTARY_BATCH_DELAY_SECONDS)

        logger.info("Commentary pre-generation finished; saved %d new lines.", saved_total)
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("Commentary background job failed; template fallback remains active.")
