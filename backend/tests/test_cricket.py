from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.auth import (
    SignupRequest,
    create_access_token,
    decode_access_token,
    hash_password_sync,
    verify_password_sync,
)
from app.cricket import (
    DeliveryInput,
    InningsState,
    apply_delivery,
    calc_run_rate,
    format_overs,
    next_over_target,
    score_prediction,
)
from app.script import DEMO_SCRIPT, build_demo_script


def _make_state(target: int | None = None) -> InningsState:
    order = [f"P{i}" for i in range(1, 12)]
    return InningsState(innings=1, batting_order=order, target=target)


def test_run_rate_and_overs_formatting():
    assert format_overs(0) == "0.0"
    assert format_overs(5) == "0.5"
    assert format_overs(6) == "1.0"
    assert format_overs(76) == "12.4"
    assert format_overs(120) == "20.0"
    assert calc_run_rate(0, 0) == 0.0
    assert calc_run_rate(112, 76) == 8.84


def test_wide_repeats_ball_and_batter_does_not_face():
    state = _make_state()
    wide = apply_delivery(state, DeliveryInput(bowler="B1", extra_type="wide", extra_runs=1))
    assert wide.over_no == 1 and wide.ball_no == 1
    assert wide.overs == "0.0" and wide.total_runs == 1
    assert state.batters["P1"].balls == 0
    assert state.bowlers["B1"].runs_conceded == 1
    assert state.bowlers["B1"].legal_balls == 0

    legal = apply_delivery(state, DeliveryInput(bowler="B1", runs_bat=4))
    assert legal.over_no == 1 and legal.ball_no == 1
    assert legal.overs == "0.1" and legal.total_runs == 5
    assert state.batters["P1"].balls == 1
    assert state.batters["P1"].runs == 4
    assert state.batters["P1"].fours == 1
    assert state.bowlers["B1"].runs_conceded == 5
    assert state.bowlers["B1"].legal_balls == 1


def test_wide_with_extra_run_swaps_strike():
    state = _make_state()
    res = apply_delivery(state, DeliveryInput(bowler="B1", extra_type="wide", extra_runs=2))
    assert res.total_runs == 2
    assert state.striker == "P2"


def test_no_ball_counts_ball_faced_and_repeats_ball_no():
    state = _make_state()
    nb = apply_delivery(
        state,
        DeliveryInput(bowler="B1", runs_bat=6, extra_type="no_ball", extra_runs=1),
    )
    assert nb.over_no == 1 and nb.ball_no == 1
    assert nb.overs == "0.0" and nb.total_runs == 7
    assert state.batters["P1"].balls == 1
    assert state.batters["P1"].runs == 6
    assert state.batters["P1"].sixes == 1
    assert state.bowlers["B1"].runs_conceded == 7
    assert state.bowlers["B1"].legal_balls == 0


def test_byes_and_leg_byes_are_legal_and_not_charged_to_bowler():
    state = _make_state()
    bye = apply_delivery(state, DeliveryInput(bowler="B1", extra_type="bye", extra_runs=1))
    assert bye.overs == "0.1" and bye.total_runs == 1
    assert state.striker == "P2"  # odd bye swaps strike
    assert state.batters["P1"].balls == 1 and state.batters["P1"].runs == 0
    assert state.bowlers["B1"].runs_conceded == 0
    assert state.bowlers["B1"].legal_balls == 1

    lb = apply_delivery(state, DeliveryInput(bowler="B1", extra_type="leg_bye", extra_runs=2))
    assert lb.overs == "0.2" and lb.total_runs == 3
    assert state.striker == "P2"  # even leg bye keeps strike
    assert state.batters["P2"].balls == 1 and state.batters["P2"].runs == 0
    assert state.bowlers["B1"].runs_conceded == 0
    assert state.bowlers["B1"].legal_balls == 2


def test_no_wickets_on_wide_or_no_ball():
    state = _make_state()
    with pytest.raises(ValueError):
        apply_delivery(
            state,
            DeliveryInput(bowler="B1", extra_type="wide", extra_runs=1, is_wicket=True, wicket_type="stumped"),
        )
    with pytest.raises(ValueError):
        apply_delivery(
            state,
            DeliveryInput(bowler="B1", extra_type="no_ball", extra_runs=1, is_wicket=True, wicket_type="bowled"),
        )


def test_over_end_and_odd_run_double_swap():
    state = _make_state()
    for _ in range(5):
        apply_delivery(state, DeliveryInput(bowler="B1", runs_bat=0))
    assert state.striker == "P1"
    last = apply_delivery(state, DeliveryInput(bowler="B1", runs_bat=1))
    assert last.over_ended is True
    assert last.overs == "1.0"
    # Odd run swaps P1->P2, over end swaps P2->P1 back.
    assert state.striker == "P1"


def test_innings_ends_on_ten_wickets():
    state = _make_state()
    for i in range(10):
        res = apply_delivery(
            state,
            DeliveryInput(bowler="B1", is_wicket=True, wicket_type="bowled"),
        )
        if i < 9:
            assert res.innings_ended is False
        else:
            assert res.innings_ended is True
            assert res.total_wickets == 10
    assert state.bowlers["B1"].wickets == 10
    with pytest.raises(ValueError):
        apply_delivery(state, DeliveryInput(bowler="B1", runs_bat=0))


def test_run_out_does_not_credit_bowler_wicket():
    state = _make_state()
    apply_delivery(state, DeliveryInput(bowler="B1", is_wicket=True, wicket_type="run_out"))
    assert state.total_wickets == 1
    assert state.bowlers["B1"].wickets == 0
    assert state.striker == "P3"


def test_innings_ends_on_target_chased_or_twenty_overs():
    chase = _make_state(target=5)
    res = apply_delivery(chase, DeliveryInput(bowler="B1", runs_bat=6))
    assert res.innings_ended is True
    assert res.total_runs == 6

    full = _make_state()
    for _ in range(120):
        last = apply_delivery(full, DeliveryInput(bowler="B1", runs_bat=1))
    assert last.innings_ended is True
    assert last.overs == "20.0"
    assert last.total_runs == 120


def test_next_over_target_boundaries():
    assert next_over_target(1, 1, None, False) == {"cycle": 1, "innings": 1, "over": 1}
    # Even a wide on ball 1 of over 1 locks over 1 -> next is over 2.
    assert next_over_target(1, 1, 1, False) == {"cycle": 1, "innings": 1, "over": 2}
    # After ball 6 of over 1, over 2 has not started yet -> still over 2.
    assert next_over_target(1, 1, 1, False) == {"cycle": 1, "innings": 1, "over": 2}
    # Early all-out in innings 1 moves to innings 2 over 1.
    assert next_over_target(1, 1, 15, True) == {"cycle": 1, "innings": 2, "over": 1}
    # End of innings 2 moves to next cycle innings 1 over 1.
    assert next_over_target(3, 2, 18, True) == {"cycle": 4, "innings": 1, "over": 1}


def test_prediction_scoring():
    assert score_prediction("0-5", 0) == 10
    assert score_prediction("0-5", 5) == 10
    assert score_prediction("0-5", 6) == 3
    assert score_prediction("0-5", 11) == 0
    assert score_prediction("6-10", 5) == 3
    assert score_prediction("6-10", 8) == 10
    assert score_prediction("6-10", 12) == 3
    assert score_prediction("11+", 15) == 10
    assert score_prediction("11+", 10) == 3
    assert score_prediction("11+", 4) == 0
    with pytest.raises(ValueError):
        score_prediction("99+", 5)


def test_demo_script_is_deterministic_and_valid():
    assert list(DEMO_SCRIPT) == build_demo_script(42)
    innings_seen = {b.innings for b in DEMO_SCRIPT}
    assert innings_seen == {1, 2}
    assert DEMO_SCRIPT[-1].match_ended is True
    for i, b in enumerate(DEMO_SCRIPT):
        assert b.script_idx == i
        if b.is_wicket:
            assert b.extra_type not in ("wide", "no_ball")


def test_auth_helpers_and_role_stripping():
    req = SignupRequest(
        email=" Fan@Example.COM ",
        password="secret",
        name="  Asha ",
        role="admin",
    )
    assert req.email == "fan@example.com"
    assert req.name == "Asha"
    assert not hasattr(req, "role")

    pw_hash = hash_password_sync("secret")
    assert verify_password_sync("secret", pw_hash) is True
    assert verify_password_sync("wrong", pw_hash) is False

    user = {"id": 7, "email": "fan@example.com", "name": "Asha", "role": "fan"}
    token = create_access_token(user, "test-secret-key-at-least-32-bytes")
    claims = decode_access_token(token, "test-secret-key-at-least-32-bytes")
    assert claims["sub"] == "7" and claims["role"] == "fan"

    with pytest.raises(HTTPException) as exc:
        decode_access_token(token, "wrong-secret-key-at-least-32-bytes")
    assert exc.value.status_code == 401
