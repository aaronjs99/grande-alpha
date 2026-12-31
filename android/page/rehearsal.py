"""What the made-up engine of the browser demo takes from the real one: its rules, its words, and how each rule behaves.
Worked out when the page is built, after load_engine(), so that src/demo.js copies nothing."""

import base64
import gzip
import itertools
import json
import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from grande_alpha import __version__
from grande_alpha.data.live_data import LiveDataService
from grande_alpha.execution.candidate_profile import (
    AMOUNT_PRESETS,
    BOUNDS,
    OTHER,
    SESSION_FIELDS,
    USD,
    candidate_template,
    check_live_rule,
    example_candidate,
    first_candidate,
)
from grande_alpha.execution.check_words import CHECKS, ORDER_STATES, REASONS
from grande_alpha.execution.equity_execution import night_refusal
from grande_alpha.execution.situation import (
    ALONE,
    ASKING,
    LASTING,
    LEFT_OPEN,
    RUN_OUT,
    SOLD_BY_HAND,
    UNRESOLVED,
    UNSETTLED,
)
from grande_alpha.execution.strategy_look import EXAMPLE, MAX_POSITIONS, _walk, look, recorded_days
from grande_alpha.execution.worker_ipc import CONNECTION_LOST
from grande_alpha.execution.worker_status import _disconnected_status
from grande_alpha.interfaces.phone_view import rules
from grande_alpha.research.paper.etf import DEMO_DAYS, demo_quotes, demo_timestamps
from grande_alpha.strategy.base import WAITS
from grande_alpha.strategy.choices import CHOICES, CONFIDENCE, ORDER
from grande_alpha.strategy.mixed_portfolio import (
    ETFS,
    MAX_BLIND_HOLD_MINUTES,
    MAX_WARMING_HOLD_MINUTES,
    RESIDUE_USD,
    AllocationPolicy,
)
from grande_alpha.strategy.past_years import CHANGED, LINES, approval_evidence, past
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


def evidence(profile: StrategyProfile) -> list[str]:
    """What an approval says of past prices, for the day alone and with the night."""
    return [approval_evidence(ETFS, profile, night=night) for night in (False, True)]


def behaviour(name: str) -> dict:
    profile = strategy_profile(name)
    if not profile.rule.live:
        return {"points": points(profile), "refusal": refusal(check_live_rule, profile)}
    bars = {step: strategy_profile(name, interval_seconds=step) for step in profile.rule.intervals}
    wide = {step: strategy_profile(name, interval_seconds=step, opening_range_minutes=120) for step in bars if "opening_range_minutes" in profile.rule.parameters}
    return {"points": points(profile), "evidence": evidence(profile), "untried": past(profile, {"TQQQ"}), "warmup": max(30, profile.warmup_minutes), "day_only": night_refusal(ETFS, profile),
            "poll": {step: refusal(bar.check_poll, 1e3) for step, bar in bars.items()}, "range": {step: refusal(check_live_rule, bar) for step, bar in wide.items()},
            "early": told(profile, TAPE[:DAY], {}), "late": told(profile, TAPE[LATE:DAY], {})[-1][1:], "kept": told(profile, TAPE[LATE:DAY], {"TQQQ": 0})[-1][2]}


MONDAY = datetime(2027, 1, 11, 14, 18, tzinfo=UTC)  # When the demo begins.
RECORDED = {date(2027, 1, 6): (2, .008), date(2027, 1, 7): (12, .005), date(2027, 1, 8): (6, .007)}  # Made-up days before it: where their chance begins, and how far they swing.
KEPT = {"qqq_momentum": [[100, .5]]}  # Settings between the steps, as an older setup may have them.


def answers() -> str:
    """What the page Strategy gets on these days for every step of every slider, from the rules themselves. Packed, because it is large."""
    def tried(directory: Path, mode: str, name: str, day: str) -> dict:
        steps = [[slider.show(stop, CONFIDENCE) for stop in slider.stops] for slider in CHOICES[name].sliders]
        positions, found = [*map(list, itertools.product(*steps)), *KEPT.get(name, [])], []
        for start in range(0, len(positions), MAX_POSITIONS):
            found += look(directory, name, day, mode, positions[start:start + MAX_POSITIONS], document=candidate_template())["positions"]
        # The key as JSON.stringify writes it in the page: 2 and not 2.0. What a choice costs names times of this computer; the demo tells those of the phone.
        return {json.dumps([int(value) if value == int(value) else value for value in position["values"]], separators=(",", ":")): {key: value for key, value in position.items() if key != "cost"} for position in found}

    with TemporaryDirectory() as folder, patch("grande_alpha.execution.strategy_look.utc_now", lambda: MONDAY):
        directory = Path(folder)
        with closing(sqlite3.connect(directory / "market_v1.db")) as db, db:
            db.execute("CREATE TABLE quote_samples (symbol TEXT,quote_at TEXT,mid REAL,spread_bps REAL)")
            price = 606.0
            for day, (seed, swing) in RECORDED.items():  # A price every 15 seconds is enough for a picture. Of the first day only the close is known.
                rows = _walk(seed, day, price, swing, returns=False)[::3]
                price = rows[-1][1]
                db.executemany("INSERT INTO quote_samples VALUES('QQQ',?,?,?)", ((at.astimezone(UTC).isoformat(), mid, spread) for at, mid, spread in rows[-30 if day == min(RECORDED) else 0:]))
        days = recorded_days(directory)
        shown = {day: look(directory, "cash", day, "paper", [[]], document={}, prices=True) for day in (EXAMPLE, *(day["id"] for day in days))}
        found = {"days": days, "shown": {day: {"day": answer["day"], "prices": answer["prices"]} for day, answer in shown.items()},
                 "rules": {f"{mode} {name} {day}": tried(directory, mode, name, day) for mode, names in ORDER.items() for name in names for day in shown}}
    return base64.b64encode(gzip.compress(json.dumps(found, separators=(",", ":")).encode(), mtime=0)).decode()


def rehearsal() -> dict:
    own, *others = rules(first_candidate())
    untested = evidence(strategy_profile("opening_breakout", opening_range_minutes=60))
    example = example_candidate()
    example["scope"]["starts_at"] = None  # The demo has a clock of its own, and the page stays the same whenever it is built.
    return {"version": __version__, "checks": CHECKS, "reasons": REASONS, "order_states": ORDER_STATES, "lasting": sorted(LASTING), "alone": ALONE, "asking": ASKING, "unresolved": UNRESOLVED, "unsettled": UNSETTLED, "left_open": LEFT_OPEN, "run_out": RUN_OUT,
            "sold_by_hand": SOLD_BY_HAND, "waits": WAITS, "connection_lost": CONNECTION_LOST, "residue": RESIDUE_USD,
            "silent": {"missing": _disconnected_status("missing"), **{f"{'absent' if absent else 'mute'}, {'running' if running else 'stopped'}": _disconnected_status(
                "available", (0, running), absent=absent) for absent in (False, True) for running in (False, True)}},
            "rules": [own, *(rule | behaviour(rule["profile"]["name"]) | {"misses": CHOICES[rule["profile"]["name"]].misses} for rule in others)], "outdated": OUTDATED,
            "order": ORDER, "answers": answers(),
            # What an approval says of changed settings, by the line below their picture.
            "changed": {line: [text.replace(CHANGED[None], CHANGED[reading]) for text in untested] for reading, line in LINES.items()},
            "stale": LiveDataService._rule_state(None, None, None, None, set()), "blind": [MAX_BLIND_HOLD_MINUTES, MAX_WARMING_HOLD_MINUTES],
            "template": candidate_template(), "example": example, "presets": AMOUNT_PRESETS, "fields": SESSION_FIELDS, "bounds": BOUNDS | {"usd": USD, "other": OTHER},
            "prices": {name: [round(quotes[name].mid, 3) for _, quotes in TAPE[PART - 1::PART]] for name in FUNDS.values()}}
