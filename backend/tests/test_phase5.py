from __future__ import annotations

from app.ask import (
    UNSUPPORTED_REPLY,
    classify_question_local,
    compute_ask_answer,
)
from app.config import Settings
from app.llm import _providers, commentary_line_is_grounded, extract_json_object
from app.script import DEMO_SCRIPT


def _sample_rows(limit: int = 120) -> list[dict]:
    return [
        {
            "seq": i + 1,
            "cycle": 1,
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
        for i, b in enumerate(DEMO_SCRIPT[:limit])
    ]


def test_extract_json_object_handles_fences_and_noise():
    assert extract_json_object('```json\n{"abusive": true}\n```') == {"abusive": True}
    assert extract_json_object('Sure! {"intent": "score"}') == {"intent": "score"}
    assert extract_json_object("no json here") is None


def test_commentary_number_guardrail():
    four_ball = next(b for b in DEMO_SCRIPT if b.runs_bat == 4 and not b.extra_type)
    assert commentary_line_is_grounded(f"{four_ball.batter} creams it for 4!", four_ball) is True
    # Hallucinated distance/speed/score must be rejected.
    assert commentary_line_is_grounded(f"{four_ball.batter} hits a 4 at 140 kmph!", four_ball) is False
    assert commentary_line_is_grounded("Smashes a 102m six!", four_ball) is False
    assert commentary_line_is_grounded("line one\nline two", four_ball) is False


def test_local_classifier_and_grounded_answers():
    rows = _sample_rows(len(DEMO_SCRIPT))

    assert classify_question_local("Who is the top scorer?")["intent"] == "top_scorer"
    top_ans = compute_ask_answer(classify_question_local("Who is the top scorer?"), rows)
    assert "top scorer" in top_ans and "runs" in top_ans

    assert classify_question_local("Who is the best bowler?")["intent"] == "best_bowler"
    bowl_ans = compute_ask_answer(classify_question_local("Who is the best bowler?"), rows)
    assert "wicket(s)" in bowl_ans

    assert classify_question_local("How is the weather?")["intent"] == "unsupported"
    assert compute_ask_answer(classify_question_local("How is the weather?"), rows) == UNSUPPORTED_REPLY

    over_cls = classify_question_local("Runs in over 5 of innings 1?")
    assert over_cls["intent"] == "over_runs" and over_cls["over"] == 5 and over_cls["innings"] == 1
    over_ans = compute_ask_answer(over_cls, rows)
    assert "over 5" in over_ans

    target_ans = compute_ask_answer(classify_question_local("What is the target?"), rows)
    assert "target" in target_ans.lower() and "181" in target_ans

    extras_ans = compute_ask_answer(classify_question_local("How many extras in innings 1?"), rows)
    assert "extras" in extras_ans

    unknown_player = compute_ask_answer(
        {"intent": "batter", "player": "V. Kohli", "innings": None, "over": None},
        rows,
    )
    assert "No batting stats" in unknown_player

    inn1_only = [r for r in rows if r["innings"] == 1]
    assert "not started" in compute_ask_answer(
        {"intent": "score", "player": None, "innings": 2, "over": None},
        inn1_only,
    )


def test_llm_provider_fallback_order():
    from pathlib import Path

    base = dict(
        database_url="",
        jwt_secret="s",
        admin_email="",
        admin_password="",
        redis_url="",
        ball_interval=2.5,
        web_concurrency=1,
        static_dir=Path("."),
        instance_id="test",
    )
    all_keys = Settings(
        gemini_api_key="g",
        groq_api_key="q",
        openrouter_api_key="o",
        openrouter_model="openrouter/free",
        **base,
    )
    names = [p["name"] for p in _providers(all_keys)]
    assert names == [
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
        "groq-gpt-oss-20b",
        "openrouter-openrouter/free",
    ]

    fast_names = [p["name"] for p in _providers(all_keys, prefer_fast=True)]
    assert fast_names == [
        "groq-gpt-oss-20b",
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
        "openrouter-openrouter/free",
    ]

    only_openrouter = Settings(
        gemini_api_key="",
        groq_api_key="",
        openrouter_api_key="o",
        openrouter_model="meta-llama/llama-3.2-3b-instruct:free",
        **base,
    )
    assert [p["name"] for p in _providers(only_openrouter)] == [
        "openrouter-meta-llama/llama-3.2-3b-instruct:free"
    ]
