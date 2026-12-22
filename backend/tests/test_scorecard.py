from __future__ import annotations

from app.scorecard import build_innings_scorecard
from app.script import DEMO_SCRIPT, TEAM_A, TEAM_A_XI, TEAM_B, TEAM_B_XI


def _rows(innings: int) -> list[dict]:
    return [
        {
            "innings": b.innings,
            "over_no": b.over_no,
            "ball_no": b.ball_no,
            "script_idx": b.script_idx,
            "batter": b.batter,
            "bowler": b.bowler,
            "runs_bat": b.runs_bat,
            "extra_type": b.extra_type,
            "extra_runs": b.extra_runs,
            "is_wicket": b.is_wicket,
            "wicket_type": b.wicket_type,
            "total_runs": b.total_runs,
            "total_wickets": b.total_wickets,
            "legal_balls": b.legal_balls,
        }
        for b in DEMO_SCRIPT
        if b.innings == innings
    ]


def test_scorecard_innings_totals_and_fow():
    card1 = build_innings_scorecard(_rows(1), 1, TEAM_A, TEAM_A_XI)
    assert card1["started"] is True
    assert card1["runs"] == 180 and card1["wickets"] == 9 and card1["overs"] == "20.0"
    assert len(card1["fallOfWickets"]) == 9
    assert len(card1["batters"]) + len(card1["didNotBat"]) == len(TEAM_A_XI)
    assert sum(b["runs"] for b in card1["batters"]) + card1["extras"]["total"] == card1["runs"]

    card2 = build_innings_scorecard(_rows(2), 2, TEAM_B, TEAM_B_XI, target=181)
    assert card2["runs"] == 181 and card2["wickets"] == 1 and card2["overs"] == "17.3"
    assert len(card2["batters"]) == 3
    assert len(card2["didNotBat"]) == 8
    assert len(card2["fallOfWickets"]) == 1
    assert sum(b["runs"] for b in card2["batters"]) + card2["extras"]["total"] == card2["runs"]


def test_scorecard_maiden_over_and_unstarted_innings():
    empty = build_innings_scorecard([], 2, TEAM_B, TEAM_B_XI)
    assert empty["started"] is False
    assert empty["didNotBat"] == TEAM_B_XI

    maiden_rows = [
        {
            "innings": 1, "over_no": 1, "ball_no": i, "script_idx": i - 1,
            "batter": "A. Kulkarni", "bowler": "S. Khan",
            "runs_bat": 0, "extra_type": None, "extra_runs": 0,
            "is_wicket": False, "wicket_type": None,
            "total_runs": 0, "total_wickets": 0, "legal_balls": i,
        }
        for i in range(1, 7)
    ]
    card = build_innings_scorecard(maiden_rows, 1, TEAM_A, TEAM_A_XI)
    assert card["bowlers"][0]["overs"] == "1.0"
    assert card["bowlers"][0]["maidens"] == 1
    assert card["bowlers"][0]["econ"] == 0.0
