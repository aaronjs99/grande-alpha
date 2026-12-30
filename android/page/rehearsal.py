"""What the made-up engine of the browser demo takes from the real one: its rules, its words, and how each rule behaves.
Worked out when the page is built, after load_engine(), so that src/demo.js copies nothing."""

from types import SimpleNamespace

from grande_alpha import __version__
from grande_alpha.data.live_data import LiveDataService
from grande_alpha.execution.candidate_profile import BOUNDS, OTHER, USD, check_live_rule
from grande_alpha.execution.check_words import CHECKS, REASONS
from grande_alpha.execution.situation import AGAIN, ALONE, ASKING, UNRESOLVED
from grande_alpha.interfaces.phone_view import rules
from grande_alpha.research.paper.etf import DEMO_DAYS, demo_quotes, demo_timestamps
from grande_alpha.strategy.mixed_portfolio import (
    MAX_BLIND_HOLD_MINUTES,
    MAX_WARMING_HOLD_MINUTES,
    AllocationPolicy,
    approval_evidence,
)
from grande_alpha.strategy.registry import (
    DEFAULT_LIVE_STRATEGY,
    OUTDATED,
    StrategyProfile,
    strategy_profile,
)
from grande_alpha.strategy.stream import FUNDS, QuoteStream, market_direction

DAY, PART, LATE = 390, 13, 60  # Minutes.
clock = demo_timestamps(QuoteStream(DEFAULT_LIVE_STRATEGY))
TAPE = [(now, demo_quotes(now)) for now in (next(clock) for _ in range(DEMO_DAYS * DAY))]


def refusal(check, *values) -> str:
    try:
        check(*values)
    except ValueError as error:
        return str(error)
    return ""


def told(profile: StrategyProfile, tape: list, blind: dict[str, float]) -> list[list]:
    """What a rule says of itself while a session runs: each minute with a new state or reason."""
    stream, changes = QuoteStream(profile), []
    service = SimpleNamespace(stream=stream, policy=AllocationPolicy(), blind_minutes=lambda: blind)
    for minute, (now, quotes) in enumerate(tape):
        signal = stream.observe(now, quotes["QQQ"].mid)
        state = LiveDataService._rule_state(service, quotes["QQQ"], SimpleNamespace(ready=minute >= 30), signal, set())
        if not changes or changes[-1][1:] != [*state]:
            changes.append([minute, *state])
    return changes


def points(profile: StrategyProfile) -> str:
    """Where a rule points at the end of each part of the paper demo: T or S for a fund, small if it only keeps it, else a dot."""
    stream, signs = QuoteStream(profile), ""
    for now, quotes in TAPE:
        signal = stream.observe(now, quotes["QQQ"].mid)
        sign = FUNDS.get(market_direction(signal)[0], ".")[0]
        signs += sign if signal and signal.can_enter else sign.lower()
    return signs[PART - 1::PART]


def behaviour(name: str) -> dict:
    profile = strategy_profile(name)
    if not profile.rule.live:
        return {"points": points(profile), "refusal": refusal(check_live_rule, profile)}
    bars = {step: strategy_profile(name, interval_seconds=step) for step in profile.rule.intervals}
    wide = {step: strategy_profile(name, interval_seconds=step, opening_range_minutes=120) for step in bars if "opening_range_minutes" in profile.rule.parameters}
    return {"points": points(profile), "evidence": approval_evidence({"TQQQ"}, profile), "warmup": max(30, profile.warmup_minutes),
            "poll": {step: refusal(bar.check_poll, 1e3) for step, bar in bars.items()}, "range": {step: refusal(check_live_rule, bar) for step, bar in wide.items()},
            "early": told(profile, TAPE[:DAY], {}), "late": told(profile, TAPE[LATE:DAY], {})[-1][1:], "kept": told(profile, TAPE[LATE:DAY], {"TQQQ": 0})[-1][2]}


def rehearsal() -> dict:
    own, *others = rules()
    return {"version": __version__, "checks": CHECKS, "reasons": REASONS, "again": AGAIN, "alone": ALONE, "asking": ASKING, "unresolved": UNRESOLVED,
            "rules": [own, *(rule | behaviour(rule["profile"]["name"]) for rule in others)], "outdated": OUTDATED,
            "untested": approval_evidence({"TQQQ"}, strategy_profile("opening_breakout", opening_range_minutes=60)),
            "stale": LiveDataService._rule_state(None, None, None, None, set()), "blind": [MAX_BLIND_HOLD_MINUTES, MAX_WARMING_HOLD_MINUTES],
            "bounds": BOUNDS | {"usd": USD, "other": OTHER},
            "prices": {name: [round(quotes[name].mid, 3) for _, quotes in TAPE[PART - 1::PART]] for name in FUNDS.values()}}
