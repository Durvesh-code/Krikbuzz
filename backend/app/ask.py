from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from app.auth import get_current_user
from app.cricket import calc_run_rate, format_overs
from app.db import get_pool
from app.llm import chat_completion, extract_json_object
from app.matches import ensure_match_exists
from app.ratelimit import SlidingWindowLimiter
from app.script import DEMO_SCRIPT, TEAM_A, TEAM_A_XI, TEAM_B, TEAM_B_XI

router = APIRouter(tags=["ask"])

ask_limiter = SlidingWindowLimiter(name="ask", max_events=10, window_seconds=60.0)

ALLOWED_INTENTS = {
    "score",
    "run_rate",
    "target",
    "extras",
    "top_scorer",
    "batter",
    "best_bowler",
    "bowler",
    "boundaries",
    "over_runs",
    "last_wicket",
    "current_players",
    "summary",
    "unsupported",
}

UNSUPPORTED_REPLY = "I can only answer from this match's ball data."
_KNOWN_PLAYERS = TEAM_A_XI + TEAM_B_XI
_OVER_RE = re.compile(r"\bover\s*(\d{1,2})\b")
_INNINGS_RE = re.compile(r"\b(?:innings?|inn)\s*([12])\b|\b(1st|2nd|first|second)\s+innings?\b")


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=300)

    @field_validator("question")
    @classmethod
    def strip_question(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Question cannot be empty")
        return cleaned


def _find_player_in_text(text: str, players: list[str]) -> str | None:
    lowered = text.lower()
    # Exact full name first.
    for player in players:
        if player.lower() in lowered:
            return player
    # Then unique surname match (e.g. "Iyer" -> "R. Iyer").
    surname_hits: list[str] = []
    for player in players:
        surname = player.split()[-1].lower()
        if re.search(rf"\b{re.escape(surname)}\b", lowered):
            surname_hits.append(player)
    return surname_hits[0] if len(surname_hits) == 1 else None


def _resolve_player(candidate: str | None, players: list[str]) -> str | None:
    if not candidate:
        return None
    needle = candidate.strip().lower()
    if not needle:
        return None
    for player in players:
        if player.lower() == needle:
            return player
    hits = [p for p in players if needle in p.lower() or p.split()[-1].lower() == needle]
    return hits[0] if len(hits) == 1 else (hits[0] if hits else candidate.strip())


def classify_question_local(question: str, players: list[str] | None = None) -> dict[str, Any]:
    """Deterministic keyword fallback when all LLMs are unavailable."""
    q = question.lower()
    known = players if players is not None else _KNOWN_PLAYERS

    innings: int | None = None
    inn_match = _INNINGS_RE.search(q)
    if inn_match:
        tok = inn_match.group(1) or inn_match.group(2)
        innings = 1 if tok in ("1", "1st", "first") else 2

    over: int | None = None
    ov_match = _OVER_RE.search(q)
    if ov_match:
        num = int(ov_match.group(1))
        if 1 <= num <= 20:
            over = num

    player = _find_player_in_text(q, known)

    if any(k in q for k in ("weather", "rain", "ticket", "stadium", "umpire", "toss", "salary", "president", "who won yesterday", "world cup", "ipl")):
        intent = "unsupported"
    elif any(k in q for k in ("top scorer", "highest scorer", "most runs", "leading run", "who scored most")):
        intent = "top_scorer"
    elif any(k in q for k in ("best bowler", "most wickets", "top wicket", "leading wicket")):
        intent = "best_bowler"
    elif any(k in q for k in ("last wicket", "recent wicket", "latest wicket", "who got out")):
        intent = "last_wicket"
    elif any(k in q for k in ("current player", "at the crease", "batting now", "bowling now", "who is batting", "who is bowling")):
        intent = "current_players"
    elif any(k in q for k in ("run rate", "crr", "scoring rate")):
        intent = "run_rate"
    elif "target" in q or "how many to win" in q or "need to win" in q:
        intent = "target"
    elif any(k in q for k in ("extra", "wide", "no ball", "no-ball", "leg bye", "bye")):
        intent = "extras"
    elif any(k in q for k in ("boundar", "four", "six")):
        intent = "boundaries"
    elif over is not None and any(k in q for k in ("run", "score", "over", "happen")):
        intent = "over_runs"
    elif "summary" in q or "recap" in q or "highlight" in q:
        intent = "summary"
    elif player and any(k in q for k in ("bowl", "wicket", "econom", "conced")):
        intent = "bowler"
    elif player:
        intent = "batter"
    elif any(k in q for k in ("score", "total", "how many runs", "wickets down", "match status")):
        intent = "score"
    else:
        intent = "unsupported"

    return {"intent": intent, "player": player, "innings": innings, "over": over}


async def classify_question(question: str, settings: Any) -> dict[str, Any]:
    messages = [
        {
            "role": "system",
            "content": (
                "Classify this cricket match question into a JSON object ONLY with keys: "
                "intent, player, innings, over.\n"
                f"Allowed intent values: {', '.join(sorted(ALLOWED_INTENTS))}.\n"
                "Rules:\n"
                "- player: string player name mentioned in question, else null.\n"
                "- innings: 1 or 2 if specified, else null.\n"
                "- over: integer 1..20 if a specific over is asked about, else null.\n"
                "- If the question cannot be answered from ball-by-ball match data (weather, "
                "venues, umpires, career stats, other matches, trivia), use intent 'unsupported'.\n"
                "Do NOT answer the question and do NOT output any numbers other than innings/over."
            ),
        },
        {"role": "user", "content": question},
    ]
    raw = await chat_completion(
        messages,
        settings,
        timeout_s=2.5,
        max_tokens=200,
        total_budget_s=4.0,
        prefer_fast=True,
    )
    parsed = extract_json_object(raw)
    if not parsed:
        return classify_question_local(question)

    intent = str(parsed.get("intent", "unsupported")).strip().lower()
    if intent not in ALLOWED_INTENTS:
        intent = "unsupported"

    innings = parsed.get("innings")
    innings = int(innings) if innings in (1, 2, "1", "2") else None

    over = parsed.get("over")
    if isinstance(over, (int, str)) and str(over).isdigit():
        ov_int = int(over)
        over = ov_int if 1 <= ov_int <= 20 else None
    else:
        over = None

    player = parsed.get("player")
    player = str(player).strip() if isinstance(player, str) and player.strip() else None

    return {"intent": intent, "player": player, "innings": innings, "over": over}


def _aggregate_innings(rows: list[dict[str, Any]]) -> dict[str, Any]:
    batters: dict[str, dict[str, int]] = defaultdict(lambda: {"runs": 0, "balls": 0, "fours": 0, "sixes": 0})
    bowlers: dict[str, dict[str, int]] = defaultdict(lambda: {"runs": 0, "legal_balls": 0, "wickets": 0})
    extras = {"total": 0, "wide": 0, "no_ball": 0, "bye": 0, "leg_bye": 0}
    fours = 0
    sixes = 0
    last_wicket: dict[str, Any] | None = None

    for r in rows:
        batter = r["batter"]
        bowler = r["bowler"]
        runs_bat = int(r["runs_bat"])
        extra_type = r["extra_type"]
        extra_runs = int(r["extra_runs"])

        if extra_type != "wide":
            batters[batter]["balls"] += 1
            batters[batter]["runs"] += runs_bat
            if runs_bat == 4:
                batters[batter]["fours"] += 1
                fours += 1
            elif runs_bat == 6:
                batters[batter]["sixes"] += 1
                sixes += 1

        if extra_type:
            extras["total"] += extra_runs
            extras[extra_type] += extra_runs

        if extra_type not in ("wide", "no_ball"):
            bowlers[bowler]["legal_balls"] += 1
        if extra_type in (None, "wide", "no_ball"):
            bowlers[bowler]["runs"] += runs_bat + extra_runs

        if r["is_wicket"]:
            if r["wicket_type"] != "run_out":
                bowlers[bowler]["wickets"] += 1
            last_wicket = r

    last = rows[-1]
    total_runs = int(last["total_runs"])
    total_wickets = int(last["total_wickets"])
    legal_balls = int(last["legal_balls"])

    return {
        "innings": int(last["innings"]),
        "runs": total_runs,
        "wickets": total_wickets,
        "legal_balls": legal_balls,
        "overs": format_overs(legal_balls),
        "run_rate": calc_run_rate(total_runs, legal_balls),
        "fours": fours,
        "sixes": sixes,
        "extras": extras,
        "batters": batters,
        "bowlers": bowlers,
        "last_wicket": last_wicket,
        "last_ball": last,
    }


def compute_ask_answer(
    classification: dict[str, Any],
    rows: list[dict[str, Any]],
    team_a: str = TEAM_A,
    team_b: str = TEAM_B,
) -> str:
    """Compute a strictly grounded answer using ONLY stored balls from this cycle."""
    intent = classification.get("intent", "unsupported")
    if intent == "unsupported":
        return UNSUPPORTED_REPLY

    if not rows:
        return "No deliveries have been bowled in this match cycle yet."

    inn_req = classification.get("innings")
    inn1_rows = [r for r in rows if int(r["innings"]) == 1]
    inn2_rows = [r for r in rows if int(r["innings"]) == 2]
    current_innings = 2 if inn2_rows else 1

    def pick_rows() -> list[dict[str, Any]]:
        if inn_req == 1:
            return inn1_rows
        if inn_req == 2:
            return inn2_rows
        return inn2_rows if current_innings == 2 else inn1_rows

    chosen = pick_rows()
    if inn_req == 2 and not inn2_rows:
        return "The second innings has not started yet."
    if not chosen:
        return "No ball data is available for that innings yet."

    team_name = team_a if int(chosen[-1]["innings"]) == 1 else team_b
    stats = _aggregate_innings(chosen)

    if intent == "score":
        return (
            f"{team_name} are {stats['runs']}/{stats['wickets']} after "
            f"{stats['overs']} overs in innings {stats['innings']}."
        )

    if intent == "run_rate":
        return (
            f"{team_name}'s run rate in innings {stats['innings']} is "
            f"{stats['run_rate']:.2f} ({stats['runs']}/{stats['wickets']} in {stats['overs']} overs)."
        )

    if intent == "target":
        if not inn1_rows:
            return UNSUPPORTED_REPLY
        last_inn1 = inn1_rows[-1]
        if int(last_inn1["innings"]) == 1 and not inn2_rows:
            script_ball = DEMO_SCRIPT[int(last_inn1["script_idx"])]
            if not script_ball.innings_ended:
                return "The first innings is still in progress, so no target is set yet."
        target = int(last_inn1["total_runs"]) + 1
        if inn2_rows:
            chased = int(inn2_rows[-1]["total_runs"])
            need = max(0, target - chased)
            rem_balls = max(0, 120 - int(inn2_rows[-1]["legal_balls"]))
            if need == 0:
                return f"The target was {target}, and {team_b} have already chased it down ({chased}/{inn2_rows[-1]['total_wickets']})."
            return f"The target for {team_b} is {target}. They need {need} more runs from {rem_balls} balls."
        return f"The target for {team_b} is {target}."

    if intent == "extras":
        ex = stats["extras"]
        return (
            f"In innings {stats['innings']}, there are {ex['total']} extras "
            f"(wides: {ex['wide']}, no-balls: {ex['no_ball']}, byes: {ex['bye']}, leg byes: {ex['leg_bye']})."
        )

    if intent == "boundaries":
        total = stats["fours"] + stats["sixes"]
        return (
            f"In innings {stats['innings']}, there have been {total} boundaries: "
            f"{stats['fours']} fours and {stats['sixes']} sixes."
        )

    if intent == "over_runs":
        over_no = classification.get("over")
        if over_no is None:
            over_no = int(chosen[-1]["over_no"])
        over_rows = [r for r in chosen if int(r["over_no"]) == over_no]
        if not over_rows:
            return f"Over {over_no} of innings {stats['innings']} has not been bowled yet."
        over_runs = sum(int(r["runs_bat"]) + int(r["extra_runs"]) for r in over_rows)
        over_wkts = sum(1 for r in over_rows if r["is_wicket"])
        return (
            f"Innings {stats['innings']}, over {over_no}: {over_runs} runs "
            f"and {over_wkts} wicket(s) from {len(over_rows)} deliveries."
        )

    if intent == "last_wicket":
        lw = stats["last_wicket"]
        if lw is None:
            return f"No wickets have fallen in innings {stats['innings']} yet."
        wtype = (lw["wicket_type"] or "out").replace("_", " ")
        return (
            f"Last wicket in innings {stats['innings']}: {lw['batter']} ({wtype}) "
            f"off {lw['bowler']} at {lw['total_runs']}/{lw['total_wickets']} "
            f"({format_overs(int(lw['legal_balls']))} overs)."
        )

    if intent == "current_players":
        last = stats["last_ball"]
        return (
            f"On the latest ball ({format_overs(int(last['legal_balls']))} overs, "
            f"innings {stats['innings']}), {last['bowler']} bowled to {last['batter']}."
        )

    if intent == "top_scorer":
        pool_rows = rows if inn_req is None else chosen
        scope_label = "this match so far" if inn_req is None else f"innings {inn_req}"
        all_batters: dict[str, dict[str, int]] = defaultdict(lambda: {"runs": 0, "balls": 0, "fours": 0, "sixes": 0})
        for r in pool_rows:
            if r["extra_type"] != "wide":
                b = all_batters[r["batter"]]
                b["runs"] += int(r["runs_bat"])
                b["balls"] += 1
                if int(r["runs_bat"]) == 4:
                    b["fours"] += 1
                elif int(r["runs_bat"]) == 6:
                    b["sixes"] += 1
        name, s = max(all_batters.items(), key=lambda item: (item[1]["runs"], -item[1]["balls"]))
        return (
            f"The top scorer in {scope_label} is {name} with {s['runs']} runs "
            f"off {s['balls']} balls ({s['fours']} fours, {s['sixes']} sixes)."
        )

    if intent == "best_bowler":
        pool_rows = rows if inn_req is None else chosen
        scope_label = "this match so far" if inn_req is None else f"innings {inn_req}"
        all_bowlers: dict[str, dict[str, int]] = defaultdict(lambda: {"wickets": 0, "runs": 0, "legal_balls": 0})
        for r in pool_rows:
            bw = all_bowlers[r["bowler"]]
            if r["extra_type"] not in ("wide", "no_ball"):
                bw["legal_balls"] += 1
            if r["extra_type"] in (None, "wide", "no_ball"):
                bw["runs"] += int(r["runs_bat"]) + int(r["extra_runs"])
            if r["is_wicket"] and r["wicket_type"] != "run_out":
                bw["wickets"] += 1
        name, s = max(all_bowlers.items(), key=lambda item: (item[1]["wickets"], -item[1]["runs"]))
        return (
            f"The best bowler in {scope_label} is {name} with {s['wickets']} wicket(s) "
            f"for {s['runs']} runs in {format_overs(s['legal_balls'])} overs."
        )

    if intent in ("batter", "bowler"):
        all_players = sorted({r["batter"] for r in rows} | {r["bowler"] for r in rows})
        resolved = _resolve_player(classification.get("player"), all_players)
        if not resolved:
            return UNSUPPORTED_REPLY

        if intent == "batter":
            b_rows = [r for r in rows if r["batter"] == resolved]
            if not b_rows:
                return f"No batting stats recorded for {resolved} in this match cycle yet."
            runs = sum(int(r["runs_bat"]) for r in b_rows if r["extra_type"] != "wide")
            balls = sum(1 for r in b_rows if r["extra_type"] != "wide")
            fours = sum(1 for r in b_rows if r["extra_type"] != "wide" and int(r["runs_bat"]) == 4)
            sixes = sum(1 for r in b_rows if r["extra_type"] != "wide" and int(r["runs_bat"]) == 6)
            return f"{resolved} has scored {runs} runs off {balls} balls ({fours} fours, {sixes} sixes)."

        bw_rows = [r for r in rows if r["bowler"] == resolved]
        if not bw_rows:
            return f"No bowling stats recorded for {resolved} in this match cycle yet."
        wkts = sum(1 for r in bw_rows if r["is_wicket"] and r["wicket_type"] != "run_out")
        runs = sum(
            int(r["runs_bat"]) + int(r["extra_runs"])
            for r in bw_rows
            if r["extra_type"] in (None, "wide", "no_ball")
        )
        legal = sum(1 for r in bw_rows if r["extra_type"] not in ("wide", "no_ball"))
        return (
            f"{resolved} has taken {wkts} wicket(s) for {runs} runs "
            f"in {format_overs(legal)} overs."
        )

    if intent == "summary":
        parts = []
        if inn1_rows:
            s1 = _aggregate_innings(inn1_rows)
            parts.append(
                f"Innings 1 ({team_a}): {s1['runs']}/{s1['wickets']} ({s1['overs']} ov, "
                f"RR {s1['run_rate']:.2f}, {s1['fours']} fours, {s1['sixes']} sixes)."
            )
        if inn2_rows:
            s2 = _aggregate_innings(inn2_rows)
            parts.append(
                f"Innings 2 ({team_b}): {s2['runs']}/{s2['wickets']} ({s2['overs']} ov, "
                f"RR {s2['run_rate']:.2f}, {s2['fours']} fours, {s2['sixes']} sixes)."
            )
        return " ".join(parts)

    return UNSUPPORTED_REPLY


@router.post("/api/matches/{match_id}/ask")
async def ask_match(
    match_id: str,
    payload: AskRequest,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),
):
    pool = get_pool()
    if pool is None:
        raise HTTPException(status_code=503, detail="Database is unavailable")

    allowed = await ask_limiter.allow(user["id"])
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many questions. Limit is 10 questions per minute.",
        )

    async with pool.acquire() as conn:
        match = await ensure_match_exists(conn, match_id)
        latest_cycle = await conn.fetchval(
            "SELECT cycle FROM balls WHERE match_id = $1 ORDER BY seq DESC LIMIT 1",
            match_id,
        )
        rows = []
        if latest_cycle is not None:
            db_rows = await conn.fetch(
                """
                SELECT seq, cycle, innings, over_no, ball_no, script_idx,
                       batter, bowler, runs_bat, extra_type, extra_runs,
                       is_wicket, wicket_type, total_runs, total_wickets, legal_balls
                FROM balls
                WHERE match_id = $1 AND cycle = $2
                ORDER BY seq ASC
                """,
                match_id,
                int(latest_cycle),
            )
            rows = [dict(r) for r in db_rows]

    classification = await classify_question(payload.question, request.app.state.settings)
    answer = compute_ask_answer(
        classification,
        rows,
        team_a=match["team_a"],
        team_b=match["team_b"],
    )
    return {"answer": answer}
