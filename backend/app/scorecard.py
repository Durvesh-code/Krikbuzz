from __future__ import annotations

from collections import defaultdict
from typing import Any

from fastapi import APIRouter, HTTPException

from app.cricket import calc_run_rate, format_overs
from app.db import get_pool
from app.matches import ensure_match_exists
from app.script import DEMO_SCRIPT, TEAM_A, TEAM_A_XI, TEAM_B, TEAM_B_XI

router = APIRouter(tags=["scorecard"])

_SHORT_NAMES = {
    TEAM_A: "MUM",
    TEAM_B: "BLR",
}


def _short_name(team: str) -> str:
    if team in _SHORT_NAMES:
        return _SHORT_NAMES[team]
    words = [w for w in team.split() if w]
    if not words:
        return "TEAM"
    return (words[0][:3]).upper()


def _format_dismissal(wicket_type: str | None, bowler: str) -> str:
    if wicket_type == "bowled":
        return f"b {bowler}"
    if wicket_type == "caught":
        return f"caught (b {bowler})"
    if wicket_type == "lbw":
        return f"lbw b {bowler}"
    if wicket_type == "stumped":
        return f"st b {bowler}"
    if wicket_type == "run_out":
        return "run out"
    return f"out (b {bowler})"


def build_innings_scorecard(
    rows: list[dict[str, Any]],
    innings: int,
    team_name: str,
    batting_xi: list[str],
    target: int | None = None,
) -> dict[str, Any]:
    if not rows:
        return {
            "innings": innings,
            "team": team_name,
            "shortName": _short_name(team_name),
            "started": False,
            "runs": 0,
            "wickets": 0,
            "overs": "0.0",
            "runRate": 0.0,
            "target": target,
            "extras": {"total": 0, "wide": 0, "noBall": 0, "bye": 0, "legBye": 0},
            "batters": [],
            "didNotBat": list(batting_xi),
            "fallOfWickets": [],
            "bowlers": [],
        }

    batters: dict[str, dict[str, Any]] = {}
    bowlers: dict[str, dict[str, Any]] = {}
    bowler_overs: dict[tuple[str, int], dict[str, int]] = defaultdict(
        lambda: {"legal_balls": 0, "runs": 0}
    )
    extras = {"total": 0, "wide": 0, "noBall": 0, "bye": 0, "legBye": 0}
    fow: list[dict[str, Any]] = []

    for r in rows:
        batter = r["batter"]
        bowler = r["bowler"]
        over_no = int(r["over_no"])
        runs_bat = int(r["runs_bat"])
        extra_type = r["extra_type"]
        extra_runs = int(r["extra_runs"])

        b_entry = batters.setdefault(
            batter,
            {"name": batter, "runs": 0, "balls": 0, "fours": 0, "sixes": 0, "status": "not out", "isOut": False},
        )
        bw_entry = bowlers.setdefault(
            bowler,
            {"name": bowler, "legal_balls": 0, "runs": 0, "wickets": 0, "maidens": 0},
        )

        if extra_type != "wide":
            b_entry["balls"] += 1
            b_entry["runs"] += runs_bat
            if runs_bat == 4:
                b_entry["fours"] += 1
            elif runs_bat == 6:
                b_entry["sixes"] += 1

        if extra_type == "wide":
            extras["wide"] += extra_runs
            extras["total"] += extra_runs
        elif extra_type == "no_ball":
            extras["noBall"] += extra_runs
            extras["total"] += extra_runs
        elif extra_type == "bye":
            extras["bye"] += extra_runs
            extras["total"] += extra_runs
        elif extra_type == "leg_bye":
            extras["legBye"] += extra_runs
            extras["total"] += extra_runs

        ov_bucket = bowler_overs[(bowler, over_no)]
        if extra_type not in ("wide", "no_ball"):
            bw_entry["legal_balls"] += 1
            ov_bucket["legal_balls"] += 1
        if extra_type in (None, "wide", "no_ball"):
            conceded = runs_bat + extra_runs
            bw_entry["runs"] += conceded
            ov_bucket["runs"] += conceded

        if r["is_wicket"]:
            b_entry["isOut"] = True
            b_entry["status"] = _format_dismissal(r["wicket_type"], bowler)
            if r["wicket_type"] != "run_out":
                bw_entry["wickets"] += 1
            fow.append(
                {
                    "wicket": int(r["total_wickets"]),
                    "runs": int(r["total_runs"]),
                    "batter": batter,
                    "over": format_overs(int(r["legal_balls"])),
                }
            )

    for (bowler, _over_no), stats in bowler_overs.items():
        if stats["legal_balls"] == 6 and stats["runs"] == 0:
            bowlers[bowler]["maidens"] += 1

    batter_list = [
        {
            "name": b["name"],
            "runs": b["runs"],
            "balls": b["balls"],
            "fours": b["fours"],
            "sixes": b["sixes"],
            "sr": round((b["runs"] * 100) / b["balls"], 2) if b["balls"] > 0 else 0.0,
            "status": b["status"],
            "isOut": b["isOut"],
        }
        for b in batters.values()
    ]

    bowler_list = [
        {
            "name": bw["name"],
            "overs": format_overs(bw["legal_balls"]),
            "maidens": bw["maidens"],
            "runs": bw["runs"],
            "wickets": bw["wickets"],
            "econ": calc_run_rate(bw["runs"], bw["legal_balls"]),
        }
        for bw in bowlers.values()
    ]

    did_not_bat = [p for p in batting_xi if p not in batters]
    last = rows[-1]
    total_runs = int(last["total_runs"])
    legal_balls = int(last["legal_balls"])

    return {
        "innings": innings,
        "team": team_name,
        "shortName": _short_name(team_name),
        "started": True,
        "runs": total_runs,
        "wickets": int(last["total_wickets"]),
        "overs": format_overs(legal_balls),
        "runRate": calc_run_rate(total_runs, legal_balls),
        "target": target,
        "extras": extras,
        "batters": batter_list,
        "didNotBat": did_not_bat,
        "fallOfWickets": fow,
        "bowlers": bowler_list,
    }


@router.get("/api/matches/{match_id}/scorecard")
async def get_scorecard(match_id: str):
    pool = get_pool()
    if pool is None:
        raise HTTPException(status_code=503, detail="Database is unavailable")

    async with pool.acquire() as conn:
        match = await ensure_match_exists(conn, match_id)
        latest = await conn.fetchrow(
            "SELECT cycle, innings, seq FROM balls WHERE match_id = $1 ORDER BY seq DESC LIMIT 1",
            match_id,
        )
        rows: list[dict[str, Any]] = []
        cycle = 1
        active_innings = 1
        last_seq = 0
        if latest is not None:
            cycle = int(latest["cycle"])
            active_innings = int(latest["innings"])
            last_seq = int(latest["seq"])
            db_rows = await conn.fetch(
                """
                SELECT innings, over_no, ball_no, script_idx, batter, bowler,
                       runs_bat, extra_type, extra_runs, is_wicket, wicket_type,
                       total_runs, total_wickets, legal_balls
                FROM balls
                WHERE match_id = $1 AND cycle = $2
                ORDER BY seq ASC
                """,
                match_id,
                cycle,
            )
            rows = [dict(r) for r in db_rows]

    inn1_rows = [r for r in rows if int(r["innings"]) == 1]
    inn2_rows = [r for r in rows if int(r["innings"]) == 2]

    inn2_target: int | None = None
    if inn2_rows:
        inn2_target = DEMO_SCRIPT[int(inn2_rows[0]["script_idx"])].target
    elif inn1_rows and DEMO_SCRIPT[int(inn1_rows[-1]["script_idx"])].innings_ended:
        inn2_target = int(inn1_rows[-1]["total_runs"]) + 1

    return {
        "matchId": match_id,
        "title": match["title"],
        "teamA": match["team_a"],
        "teamB": match["team_b"],
        "cycle": cycle,
        "activeInnings": active_innings,
        "lastSeq": last_seq,
        "innings": [
            build_innings_scorecard(inn1_rows, 1, match["team_a"], TEAM_A_XI),
            build_innings_scorecard(inn2_rows, 2, match["team_b"], TEAM_B_XI, target=inn2_target),
        ],
    }
