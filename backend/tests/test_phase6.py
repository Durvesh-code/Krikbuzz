from __future__ import annotations

from app.script import DEMO_SCRIPT, TEAM_A, TEAM_B
from app.summary import (
    compute_innings_summary_stats,
    highlights_are_grounded,
    template_innings_highlights,
)


def _inn_rows(innings: int) -> list[dict]:
    return [
        {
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


def test_innings_summary_stats_and_grounding():
    stats1 = compute_innings_summary_stats(_inn_rows(1), 1, TEAM_A)
    assert stats1["runs"] == 180 and stats1["wickets"] == 9 and stats1["overs"] == "20.0"

    template = template_innings_highlights(stats1)
    assert len(template) == 3
    assert highlights_are_grounded(template, stats1) is True

    bad = [
        template[0],
        template[1],
        "Record crowd of 50000 cheered the finish!",
    ]
    assert highlights_are_grounded(bad, stats1) is False

    stats2 = compute_innings_summary_stats(_inn_rows(2), 2, TEAM_B)
    assert stats2["runs"] == 181 and stats2["overs"] == "17.3"
    assert highlights_are_grounded(template_innings_highlights(stats2), stats2) is True
