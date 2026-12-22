from __future__ import annotations

from dataclasses import dataclass, field

MAX_OVERS = 20
MAX_LEGAL_BALLS = MAX_OVERS * 6
MAX_WICKETS = 10

VALID_EXTRA_TYPES = {"wide", "no_ball", "bye", "leg_bye"}
VALID_WICKET_TYPES = {"bowled", "caught", "lbw", "run_out", "stumped"}
BUCKETS = ("0-5", "6-10", "11+")


@dataclass(frozen=True)
class DeliveryInput:
    bowler: str
    runs_bat: int = 0
    extra_type: str | None = None
    extra_runs: int = 0
    is_wicket: bool = False
    wicket_type: str | None = None


@dataclass
class BatterStats:
    runs: int = 0
    balls: int = 0
    fours: int = 0
    sixes: int = 0
    out: bool = False


@dataclass
class BowlerStats:
    runs_conceded: int = 0
    legal_balls: int = 0
    wickets: int = 0


@dataclass
class InningsState:
    innings: int
    batting_order: list[str]
    target: int | None = None
    striker_idx: int = 0
    non_striker_idx: int = 1
    next_batter_idx: int = 2
    total_runs: int = 0
    total_wickets: int = 0
    legal_balls: int = 0
    extras: int = 0
    ended: bool = False
    batters: dict[str, BatterStats] = field(default_factory=dict)
    bowlers: dict[str, BowlerStats] = field(default_factory=dict)

    @property
    def striker(self) -> str:
        return self.batting_order[self.striker_idx]

    @property
    def non_striker(self) -> str:
        return self.batting_order[self.non_striker_idx]


@dataclass(frozen=True)
class DeliveryResult:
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


def format_overs(legal_balls: int) -> str:
    return f"{legal_balls // 6}.{legal_balls % 6}"


def calc_run_rate(total_runs: int, legal_balls: int) -> float:
    if legal_balls <= 0:
        return 0.0
    return round((total_runs * 6) / legal_balls, 2)


def is_legal_delivery(extra_type: str | None) -> bool:
    return extra_type not in ("wide", "no_ball")


def next_over_target(
    cycle: int,
    innings: int,
    last_over_no: int | None,
    innings_ended: bool,
) -> dict[str, int]:
    """Return {cycle, innings, over} for the next over fans can still predict."""
    if last_over_no is None:
        return {"cycle": cycle, "innings": innings, "over": 1}
    if innings_ended:
        if innings == 1:
            return {"cycle": cycle, "innings": 2, "over": 1}
        return {"cycle": cycle + 1, "innings": 1, "over": 1}
    return {"cycle": cycle, "innings": innings, "over": last_over_no + 1}


def runs_to_bucket(runs: int) -> str:
    if runs <= 5:
        return "0-5"
    if runs <= 10:
        return "6-10"
    return "11+"


def score_prediction(predicted_bucket: str, actual_runs: int) -> int:
    if predicted_bucket not in BUCKETS:
        raise ValueError(f"Invalid bucket: {predicted_bucket}")
    actual_bucket = runs_to_bucket(actual_runs)
    diff = abs(BUCKETS.index(predicted_bucket) - BUCKETS.index(actual_bucket))
    if diff == 0:
        return 10
    if diff == 1:
        return 3
    return 0


def _validate_delivery(state: InningsState, delivery: DeliveryInput) -> None:
    if state.ended:
        raise ValueError("Cannot bowl after innings has ended")
    if delivery.runs_bat < 0 or delivery.extra_runs < 0:
        raise ValueError("Runs cannot be negative")
    if delivery.extra_type is not None and delivery.extra_type not in VALID_EXTRA_TYPES:
        raise ValueError(f"Invalid extra_type: {delivery.extra_type}")
    if delivery.extra_type in ("wide", "bye", "leg_bye") and delivery.runs_bat != 0:
        raise ValueError(f"{delivery.extra_type} cannot have bat runs")
    if delivery.extra_type == "wide" and delivery.extra_runs < 1:
        raise ValueError("wide must have extra_runs >= 1")
    if delivery.extra_type == "no_ball" and delivery.extra_runs != 1:
        raise ValueError("no_ball must have extra_runs == 1")
    if delivery.extra_type in ("bye", "leg_bye") and delivery.extra_runs < 1:
        raise ValueError(f"{delivery.extra_type} must have extra_runs >= 1")
    if delivery.is_wicket:
        if delivery.extra_type in ("wide", "no_ball"):
            raise ValueError("Wicket is not allowed on a wide or no-ball")
        if delivery.wicket_type not in VALID_WICKET_TYPES:
            raise ValueError(f"Invalid wicket_type: {delivery.wicket_type}")
    elif delivery.wicket_type is not None:
        raise ValueError("wicket_type must be None when is_wicket is False")


def apply_delivery(state: InningsState, delivery: DeliveryInput) -> DeliveryResult:
    """Apply one delivery to InningsState in place and return the recorded result."""
    _validate_delivery(state, delivery)

    # 1-based over and legal ball being bowled (a wide/no-ball repeats ball_no).
    over_no = (state.legal_balls // 6) + 1
    ball_no = (state.legal_balls % 6) + 1

    batter = state.striker
    bowler = delivery.bowler
    batter_stats = state.batters.setdefault(batter, BatterStats())
    bowler_stats = state.bowlers.setdefault(bowler, BowlerStats())

    legal = is_legal_delivery(delivery.extra_type)
    runs_added = delivery.runs_bat + delivery.extra_runs
    state.total_runs += runs_added
    state.extras += delivery.extra_runs

    if legal:
        state.legal_balls += 1
        bowler_stats.legal_balls += 1

    # Balls faced: every delivery except wides.
    if delivery.extra_type != "wide":
        batter_stats.balls += 1
        batter_stats.runs += delivery.runs_bat
        if delivery.runs_bat == 4:
            batter_stats.fours += 1
        elif delivery.runs_bat == 6:
            batter_stats.sixes += 1

    # Bowler concedes bat runs, wides, and no-balls (not byes/leg byes).
    if delivery.extra_type in (None, "wide", "no_ball"):
        bowler_stats.runs_conceded += runs_added

    if delivery.is_wicket:
        state.total_wickets += 1
        batter_stats.out = True
        if delivery.wicket_type != "run_out":
            bowler_stats.wickets += 1

    # Runs that physically swap the batters between ends.
    if delivery.extra_type == "wide":
        runs_for_strike = delivery.extra_runs - 1
    elif delivery.extra_type in ("bye", "leg_bye"):
        runs_for_strike = delivery.extra_runs
    else:
        runs_for_strike = delivery.runs_bat

    if runs_for_strike % 2 == 1:
        state.striker_idx, state.non_striker_idx = state.non_striker_idx, state.striker_idx

    over_ended = legal and (state.legal_balls % 6 == 0)
    target_chased = state.target is not None and state.total_runs >= state.target
    innings_ended = (
        state.total_wickets >= MAX_WICKETS
        or state.legal_balls >= MAX_LEGAL_BALLS
        or target_chased
    )
    state.ended = innings_ended

    if delivery.is_wicket and not innings_ended:
        # Incoming batter replaces the dismissed striker (after any odd-run check).
        if state.batters[batter].out:
            if state.striker == batter:
                state.striker_idx = state.next_batter_idx
            else:
                state.non_striker_idx = state.next_batter_idx
            state.next_batter_idx += 1

    if over_ended and not innings_ended:
        state.striker_idx, state.non_striker_idx = state.non_striker_idx, state.striker_idx

    return DeliveryResult(
        innings=state.innings,
        over_no=over_no,
        ball_no=ball_no,
        batter=batter,
        bowler=bowler,
        runs_bat=delivery.runs_bat,
        extra_type=delivery.extra_type,
        extra_runs=delivery.extra_runs,
        is_wicket=delivery.is_wicket,
        wicket_type=delivery.wicket_type,
        total_runs=state.total_runs,
        total_wickets=state.total_wickets,
        legal_balls=state.legal_balls,
        overs=format_overs(state.legal_balls),
        run_rate=calc_run_rate(state.total_runs, state.legal_balls),
        over_ended=over_ended,
        innings_ended=innings_ended,
    )
