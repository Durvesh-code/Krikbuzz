from __future__ import annotations

import json
import logging
import re
from collections import defaultdict
from typing import Any

import asyncpg

from app.config import Settings
from app.cricket import calc_run_rate, format_overs
from app.hub import RealtimeHub
from app.llm import chat_completion, extract_json_object
from app.script import TEAM_A, TEAM_B

logger = logging.getLogger(__name__)
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")


def compute_innings_summary_stats(
    rows: list[dict[str, Any]],
    innings: int,
    team_name: str,
) -> dict[str, Any]:
    batters: dict[str, dict[str, int]] = defaultdict(lambda: {"runs": 0, "balls": 0})
    bowlers: dict[str, dict[str, int]] = defaultdict(lambda: {"wickets": 0, "runs": 0, "legal_balls": 0})
    fours = 0
    sixes = 0
    extras = 0

    for r in rows:
        runs_bat = int(r["runs_bat"])
        extra_runs = int(r["extra_runs"])
        extra_type = r["extra_type"]
        extras += extra_runs
        if extra_type != "wide":
            batters[r["batter"]]["runs"] += runs_bat
            batters[r["batter"]]["balls"] += 1
            if runs_bat == 4:
                fours += 1
            elif runs_bat == 6:
                sixes += 1
        if extra_type not in ("wide", "no_ball"):
            bowlers[r["bowler"]]["legal_balls"] += 1
        if extra_type in (None, "wide", "no_ball"):
            bowlers[r["bowler"]]["runs"] += runs_bat + extra_runs
        if r["is_wicket"] and r["wicket_type"] != "run_out":
            bowlers[r["bowler"]]["wickets"] += 1

    last = rows[-1]
    total_runs = int(last["total_runs"])
    total_wickets = int(last["total_wickets"])
    legal_balls = int(last["legal_balls"])

    top_batter, top_bat_stats = max(
        batters.items(),
        key=lambda item: (item[1]["runs"], -item[1]["balls"]),
    )
    best_bowler, best_bowl_stats = max(
        bowlers.items(),
        key=lambda item: (item[1]["wickets"], -item[1]["runs"]),
    )

    return {
        "innings": innings,
        "team": team_name,
        "runs": total_runs,
        "wickets": total_wickets,
        "overs": format_overs(legal_balls),
        "run_rate": calc_run_rate(total_runs, legal_balls),
        "fours": fours,
        "sixes": sixes,
        "extras": extras,
        "top_batter": top_batter,
        "top_batter_runs": top_bat_stats["runs"],
        "top_batter_balls": top_bat_stats["balls"],
        "best_bowler": best_bowler,
        "best_bowler_wickets": best_bowl_stats["wickets"],
        "best_bowler_runs": best_bowl_stats["runs"],
        "best_bowler_overs": format_overs(best_bowl_stats["legal_balls"]),
    }


def template_innings_highlights(stats: dict[str, Any]) -> list[str]:
    return [
        (
            f"{stats['team']} finished innings {stats['innings']} on "
            f"{stats['runs']}/{stats['wickets']} ({stats['overs']} overs, RR {stats['run_rate']:.2f})."
        ),
        (
            f"Top batter: {stats['top_batter']} scored {stats['top_batter_runs']} runs "
            f"off {stats['top_batter_balls']} balls."
        ),
        (
            f"Standout bowler: {stats['best_bowler']} took {stats['best_bowler_wickets']} "
            f"wicket(s) for {stats['best_bowler_runs']} runs ({stats['best_bowler_overs']} overs); "
            f"innings included {stats['fours']} fours, {stats['sixes']} sixes, and {stats['extras']} extras."
        ),
    ]


def highlights_are_grounded(highlights: list[str], stats: dict[str, Any]) -> bool:
    if len(highlights) != 3:
        return False
    allowed: set[float] = set()
    for val in stats.values():
        for tok in _NUMBER_RE.findall(str(val)):
            allowed.add(float(tok))
    for line in highlights:
        if not isinstance(line, str) or not line.strip() or len(line) > 200:
            return False
        for num in _NUMBER_RE.findall(line):
            if float(num) not in allowed:
                return False
    return True


async def _generate_highlights(stats: dict[str, Any], settings: Settings) -> tuple[list[str], bool]:
    """Return (3 highlights, from_llm)."""
    messages = [
        {
            "role": "system",
            "content": (
                "Write exactly 3 crisp one-sentence cricket innings highlights using ONLY "
                "the numbers and names in the JSON stats provided. Do not invent any new "
                "numbers or facts. Reply with ONLY JSON: "
                '{"highlights": ["...", "...", "..."]}.'
            ),
        },
        {"role": "user", "content": json.dumps(stats, separators=(",", ":"))},
    ]
    raw = await chat_completion(messages, settings, timeout_s=5.0, max_tokens=512)
    parsed = extract_json_object(raw)
    if parsed and isinstance(parsed.get("highlights"), list):
        cleaned = [" ".join(str(x).strip().split()) for x in parsed["highlights"]]
        if highlights_are_grounded(cleaned, stats):
            return cleaned, True
    return template_innings_highlights(stats), False


async def publish_innings_summary(
    pool: asyncpg.Pool,
    hub: RealtimeHub,
    match_id: str,
    cycle: int,
    innings: int,
    settings: Settings,
) -> None:
    """Compute stats, reuse cached summary at script_idx -1/-2, and publish summary frame."""
    summary_idx = -1 if innings == 1 else -2
    try:
        async with pool.acquire() as conn:
            cached = await conn.fetchval(
                "SELECT text FROM commentary WHERE match_id = $1 AND script_idx = $2",
                match_id,
                summary_idx,
            )
            highlights: list[str] | None = None
            if cached:
                try:
                    loaded = json.loads(cached)
                    if isinstance(loaded, list) and len(loaded) == 3:
                        highlights = [str(x) for x in loaded]
                except json.JSONDecodeError:
                    highlights = None

            if highlights is None:
                rows = await conn.fetch(
                    """
                    SELECT batter, bowler, runs_bat, extra_type, extra_runs,
                           is_wicket, wicket_type, total_runs, total_wickets, legal_balls
                    FROM balls
                    WHERE match_id = $1 AND cycle = $2 AND innings = $3
                    ORDER BY seq ASC
                    """,
                    match_id,
                    cycle,
                    innings,
                )
                if not rows:
                    return
                team_name = TEAM_A if innings == 1 else TEAM_B
                stats = compute_innings_summary_stats([dict(r) for r in rows], innings, team_name)
                highlights, from_llm = await _generate_highlights(stats, settings)
                # Cache LLM highlights once forever; let template fallback retry next cycle if LLM was down.
                if from_llm:
                    await conn.execute(
                        """
                        INSERT INTO commentary (match_id, script_idx, text)
                        VALUES ($1, $2, $3)
                        ON CONFLICT (match_id, script_idx) DO NOTHING
                        """,
                        match_id,
                        summary_idx,
                        json.dumps(highlights),
                    )

        await hub.publish(
            match_id,
            {
                "type": "summary",
                "matchId": match_id,
                "cycle": cycle,
                "innings": innings,
                "highlights": highlights,
            },
        )
    except Exception:
        logger.exception("Failed to publish innings summary for match=%s inn=%s", match_id, innings)
