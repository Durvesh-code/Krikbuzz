from __future__ import annotations

import random
from dataclasses import dataclass

from app.cricket import DeliveryInput, InningsState, apply_delivery

DEMO_MATCH_ID = "demo"
TEAM_A = "Mumbai Mavericks"
TEAM_B = "Bengaluru Blazers"
DEMO_TITLE = f"{TEAM_A} vs {TEAM_B}"

TEAM_A_XI = [
    "A. Kulkarni",
    "R. Iyer",
    "V. Nair",
    "K. Deshmukh",
    "S. Joshi",
    "M. Shaikh",
    "P. Tiwari",
    "D. Pawar",
    "N. Rao",
    "T. Verma",
    "H. Patel",
]

TEAM_B_XI = [
    "R. Menon",
    "S. Shetty",
    "K. Gowda",
    "A. Reddy",
    "D. Chatterjee",
    "V. Kulkarni",
    "J. Thomas",
    "S. Khan",
    "M. Yadav",
    "P. Bhat",
    "G. Singh",
]

# 5 bowlers rotating through 4 overs each (max 20 overs), never consecutive overs.
TEAM_A_BOWLERS = ["D. Pawar", "N. Rao", "T. Verma", "H. Patel", "P. Tiwari"]
TEAM_B_BOWLERS = ["S. Khan", "M. Yadav", "P. Bhat", "G. Singh", "J. Thomas"]

_OVER_BOWLER_PATTERN = [0, 1, 0, 1, 2, 3, 2, 4, 3, 4, 2, 4, 3, 4, 2, 0, 3, 1, 0, 1]
_WICKET_TYPES = ["caught", "bowled", "lbw", "caught", "stumped", "run_out"]


@dataclass(frozen=True)
class ScriptBall:
    script_idx: int
    innings: int
    over_no: int
    ball_no: int
    batter: str
    bowler: str
    runs_bat: int
    extra_type: str | None
    extra_runs: int
    is_wicket: bool
    wicket_type: str | None
    total_runs: int
    total_wickets: int
    legal_balls: int
    overs: str
    run_rate: float
    over_ended: bool
    innings_ended: bool
    match_ended: bool
    target: int | None


def _pick_delivery(
    rng: random.Random,
    bowler: str,
    over_no: int,
    chasing: bool,
) -> DeliveryInput:
    roll = rng.random()

    # Extras (~6% combined): wides, no-balls, byes, leg byes.
    if roll < 0.032:
        wide_runs = 1 if rng.random() < 0.88 else 2
        return DeliveryInput(bowler=bowler, extra_type="wide", extra_runs=wide_runs)
    if roll < 0.044:
        nb_bat = rng.choices([0, 1, 2, 4, 6], weights=[35, 30, 10, 18, 7])[0]
        return DeliveryInput(bowler=bowler, runs_bat=nb_bat, extra_type="no_ball", extra_runs=1)
    if roll < 0.052:
        return DeliveryInput(bowler=bowler, extra_type="bye", extra_runs=rng.choices([1, 2, 4], weights=[70, 20, 10])[0])
    if roll < 0.064:
        return DeliveryInput(bowler=bowler, extra_type="leg_bye", extra_runs=rng.choices([1, 2, 4], weights=[75, 18, 7])[0])

    # Slightly higher scoring and wicket risk in powerplay (1-6) and death (16-20).
    is_death = over_no >= 16
    is_powerplay = over_no <= 6
    wicket_prob = 0.068 if is_death else (0.042 if is_powerplay else 0.040)
    if roll < 0.064 + wicket_prob:
        wtype = rng.choice(_WICKET_TYPES)
        # Allow occasional run-out with 1 run? Keep clean: wickets are 0 bat runs.
        return DeliveryInput(bowler=bowler, runs_bat=0, is_wicket=True, wicket_type=wtype)

    if is_death:
        runs = rng.choices([0, 1, 2, 3, 4, 6], weights=[22, 28, 12, 2, 20, 16])[0]
    elif is_powerplay:
        runs = rng.choices([0, 1, 2, 3, 4, 6], weights=[34, 30, 10, 2, 17, 7])[0]
    elif chasing:
        runs = rng.choices([0, 1, 2, 3, 4, 6], weights=[26, 38, 11, 2, 14, 9])[0]
    else:
        runs = rng.choices([0, 1, 2, 3, 4, 6], weights=[30, 38, 11, 2, 13, 6])[0]

    return DeliveryInput(bowler=bowler, runs_bat=runs)


def build_demo_script(seed: int = 42) -> list[ScriptBall]:
    rng = random.Random(seed)
    balls: list[ScriptBall] = []

    innings1 = InningsState(innings=1, batting_order=TEAM_A_XI, target=None)
    while not innings1.ended:
        over_index = innings1.legal_balls // 6
        bowler = TEAM_B_BOWLERS[_OVER_BOWLER_PATTERN[over_index]]
        delivery = _pick_delivery(rng, bowler, over_index + 1, chasing=False)
        res = apply_delivery(innings1, delivery)
        balls.append(
            ScriptBall(
                script_idx=len(balls),
                innings=res.innings,
                over_no=res.over_no,
                ball_no=res.ball_no,
                batter=res.batter,
                bowler=res.bowler,
                runs_bat=res.runs_bat,
                extra_type=res.extra_type,
                extra_runs=res.extra_runs,
                is_wicket=res.is_wicket,
                wicket_type=res.wicket_type,
                total_runs=res.total_runs,
                total_wickets=res.total_wickets,
                legal_balls=res.legal_balls,
                overs=res.overs,
                run_rate=res.run_rate,
                over_ended=res.over_ended,
                innings_ended=res.innings_ended,
                match_ended=False,
                target=None,
            )
        )

    target = innings1.total_runs + 1
    innings2 = InningsState(innings=2, batting_order=TEAM_B_XI, target=target)
    while not innings2.ended:
        over_index = innings2.legal_balls // 6
        bowler = TEAM_A_BOWLERS[_OVER_BOWLER_PATTERN[over_index]]
        delivery = _pick_delivery(rng, bowler, over_index + 1, chasing=True)
        res = apply_delivery(innings2, delivery)
        balls.append(
            ScriptBall(
                script_idx=len(balls),
                innings=res.innings,
                over_no=res.over_no,
                ball_no=res.ball_no,
                batter=res.batter,
                bowler=res.bowler,
                runs_bat=res.runs_bat,
                extra_type=res.extra_type,
                extra_runs=res.extra_runs,
                is_wicket=res.is_wicket,
                wicket_type=res.wicket_type,
                total_runs=res.total_runs,
                total_wickets=res.total_wickets,
                legal_balls=res.legal_balls,
                overs=res.overs,
                run_rate=res.run_rate,
                over_ended=res.over_ended,
                innings_ended=res.innings_ended,
                match_ended=res.innings_ended,
                target=target,
            )
        )

    return balls


DEMO_SCRIPT: tuple[ScriptBall, ...] = tuple(build_demo_script(42))
