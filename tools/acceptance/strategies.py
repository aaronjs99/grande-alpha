"""One fixed tape through independent historical, paper and fake broker paths."""

from __future__ import annotations

import asyncio
import io
import json
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from dataclasses import asdict, replace
from datetime import UTC, date, datetime, timedelta
from itertools import groupby, pairwise
from pathlib import Path
from unittest.mock import patch

from grande_alpha.cli import main
from grande_alpha.data.earnings import LIMITS
from grande_alpha.domain.market_models import Bar, Quote
from grande_alpha.domain.policy import EASTERN, DecisionPolicy, PolicyConfig, PolicyPosition
from grande_alpha.execution.candidate_profile import (
    candidate_strategy,
    candidate_template,
    check_candidate_shape,
    check_live_rule,
    validate_candidate,
)
from grande_alpha.research.agent_models import AgentSettings
from grande_alpha.research.agent_runtime import AgentRuntime
from grande_alpha.research.bar_replay import SandboxReplayEngine
from grande_alpha.research.evidence_contract import strategy_fingerprint
from grande_alpha.research.evidence_search import candidate_grid
from grande_alpha.research.historical import assess_quality, regular_sessions
from grande_alpha.research.historical_models import HistoricalBundle, ReplayFrame
from grande_alpha.research.paper.etf import etf_decisions
from grande_alpha.research.paper.journal import read_journal
from grande_alpha.research.paper.ledger import PaperLedger
from grande_alpha.research.portfolio_replay import replay
from grande_alpha.research.sandbox_models import SandboxConfig
from grande_alpha.research.strategy_selection import compare_strategies
from grande_alpha.strategy.base import SETTINGS, WAITS, reset_intraday_strategy
from grande_alpha.strategy.market import MarketHistory, market_input
from grande_alpha.strategy.mixed_portfolio import ETFS, AllocationPolicy
from grande_alpha.strategy.past_years import CHANGED, approval_evidence
from grande_alpha.strategy.registry import (
    DEFAULT_LIVE_STRATEGY,
    OUTDATED,
    STRATEGIES,
    build_strategy,
    load_strategy,
    parse_strategy,
    strategy_catalog,
    strategy_profile,
)
from grande_alpha.strategy.stream import FUNDS, QuoteStream, market_direction, previous_close, start_session

from .common import before_the_night, rejected, require
from .engine import _EngineFixture

OPEN = datetime(2026, 11, 4, 14, 30, tzinfo=UTC)


def refusal(action) -> str:
    try:
        action()
    except ValueError as error:
        return str(error)
    raise AssertionError("Nothing was refused")


def _real_money():
    """Which rules may trade real money, what the owner reads about them, and a draft whose rule is out of date."""
    draft, live = before_the_night(candidate_template()), {name for name, rule in STRATEGIES.items() if rule.live}
    require(live == {"cash", "qqq_momentum", "day", "opening_breakout", "close_momentum", "first_half_hour_momentum"}
            and live == {row["profile"]["name"] for row in strategy_catalog() if row["live"]}, f"Other rules are offered for real money: {live}")
    for name, rule in STRATEGIES.items():
        for seconds in rule.intervals:
            profile = strategy_profile(name, interval_seconds=seconds)
            draft["strategy"] = profile.as_dict()
            said = refusal(lambda: validate_candidate(draft))  # noqa: B023, a live rule fails later, on the empty limits
            require((f"{rule.label} is for paper and comparison only: " in said) is (name not in live), f"{rule.label} is answered with: {said}")
            require(bool(rule.evidence) is rule.live and (not rule.live or approval_evidence(ETFS, profile).startswith(rule.evidence)
                    and ("of the nights." in rule.evidence) is (name != "cash")), f"{rule.label} has no sentence on its evidence")
    require(approval_evidence(ETFS, strategy_profile("opening_breakout", breakout_buffer_bps=4)).startswith(CHANGED[None]), "Untested settings borrow the evidence of the tested ones")
    check_live_rule(strategy_profile("opening_breakout", interval_seconds=300, opening_range_minutes=80))
    require("Opening range (minutes): enter at most 80." in refusal(lambda: check_live_rule(
        strategy_profile("opening_breakout", interval_seconds=300, opening_range_minutes=85))), "A rule may wake up after its holding was sold")
    draft["strategy"] = strategy_profile("opening_breakout").as_dict() | {"version": 1}
    check_candidate_shape(draft)
    require(OUTDATED in refusal(lambda: validate_candidate(draft)), "A setup with an outdated rule could be reviewed")


def _profiles(directory):
    draft = before_the_night(candidate_template())
    del draft["strategy"]
    rejected(lambda: check_candidate_shape(draft))
    draft["schema_version"] = 1
    check_candidate_shape(draft)
    require(candidate_strategy(draft) == DEFAULT_LIVE_STRATEGY, "A legacy setup changed its rolling rule")
    draft["strategy"] = DEFAULT_LIVE_STRATEGY.as_dict()
    rejected(lambda: check_candidate_shape(draft))
    ema = strategy_profile("ema_momentum", fast_ema=7)
    doc = ema.as_dict()
    for key, value in (("name", "unregistered"), ("version", True), ("version", 999), ("interval_seconds", 1),
                       ("max_order_usd", 2), ("parameters", {})):
        rejected(lambda key=key, value=value: parse_strategy(doc | {key: value}))
    for value in (float("inf"), float("nan"), "3", True, -1):
        rejected(lambda value=value: strategy_profile("qqq_momentum", entry_bps=value))
    for name, changes in (("ema_momentum", {"fast_ema": 21}), ("multi_horizon_trend", {"trend_medium_bars": 3}),
                          ("conservative_ensemble", {"ensemble_min_votes": 5}), ("opening_breakout", {"opening_range_minutes": 4})):
        said = refusal(lambda name=name, changes=changes: strategy_profile(name, **changes))
        require(said.startswith(SETTINGS[next(iter(changes))].label + ": enter "), f"The refusal names no field: {said}")
    for row in strategy_catalog():
        require(0 < len(row["what"]) < 60 and row["settings"].keys() == row["profile"]["parameters"].keys(),
                f"{row['label']}: say in under 60 characters what the rule does, and name its settings")
        for label, meaning in row["settings"].values():
            require("0.01" not in label and 0 < len(meaning) < 60 and not meaning.endswith("."), f"{label}: say in under 60 characters and in plain units what it means")
    # Files keep steps of 0.01%, and people read and type percent. No number may change on its way there and back.
    percent = SETTINGS["entry_bps"]
    require(percent.shown(30.0) == .3 and percent.kept(.3) == 30 and SETTINGS["fast_ema"].shown(8) == 8
            and all(percent.kept(percent.shown(steps / 100)) == steps / 100 for steps in range(1, 100_001)), "A percentage changes when it is shown")
    rejected(lambda: strategy_profile("opening_breakout", interval_seconds=300, opening_range_minutes=7))
    rejected(lambda: SandboxConfig().with_profile(ema, "5m"))
    for profile, most in ((ema, 30), (strategy_profile("close_momentum", interval_seconds=300), 150)):
        profile.check_poll(most)
        require(f"enter at most {most}." in refusal(lambda profile=profile, most=most: profile.check_poll(most + .5)),
                "A rule was checked so rarely that it could miss a whole bar")
    require("1-minute or 5-minute bars" in refusal(lambda: strategy_profile("cash", interval_seconds=0))
            and "Choose quotes" in refusal(lambda: strategy_profile("qqq_momentum", interval_seconds=60)), "The kind of price is refused unclearly")
    ensemble = strategy_profile("conservative_ensemble").as_dict()
    ensemble["components"]["ema_momentum"] += 1
    rejected(lambda: parse_strategy(ensemble))
    file = directory / "rule.json"
    for text in ('{"name":"cash","name":"cash","version":1,"parameters":{},"interval_seconds":60}', ' ' * 8193):
        file.write_text(text, encoding="utf-8")
        rejected(lambda: load_strategy(file))
    # The template of the command line has the rule of the file, and the night only with a rule that can trade it.
    for rule, night in ((DEFAULT_LIVE_STRATEGY, True), (strategy_profile("opening_breakout", interval_seconds=300), False)):
        file.write_text(json.dumps(rule.as_dict()), encoding="utf-8")
        with redirect_stdout(io.StringIO()) as out:
            main(["session", "candidate-template", "--strategy-file", str(file)])
        document = json.loads(out.getvalue())
        check_candidate_shape(document)
        require(candidate_strategy(document) == rule and document["schema_version"] == 3 and document["scope"]["night"] is night, f"The template for {rule.label} is {document}")
    file.write_text(json.dumps(ema.as_dict()), encoding="utf-8")
    with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as why:
        code = main(["session", "candidate-template", "--strategy-file", str(file)])
    require(code == 2 and not out.getvalue() and "for paper and comparison only" in why.getvalue(), f"A template with a rule for paper only: {out.getvalue()} {why.getvalue()}")
    require(ema.fingerprint != strategy_profile(ema.name).fingerprint, "Settings were absent from the identity")
    stream = QuoteStream(ema)
    stream.observe(OPEN, 500)
    require(stream.observe(OPEN + timedelta(seconds=59), 501) is None, "A forming bar produced a signal")
    second = OPEN + timedelta(minutes=1)
    warm = stream.observe(second, 502)
    require(warm and not warm.ready and stream.observe(second, 999) is warm, "Duplicate book advanced the rule")
    require(stream.observe(OPEN, 800) is None, "An old quote was accepted")
    require(stream.observe(second + timedelta(minutes=2), 505) is None, "A gap generated a made-up bar")
    policy = DecisionPolicy(PolicyConfig())
    held = PolicyPosition("TQQQ", 80, 80)
    require(policy.decide(warm, second, held).target_symbol == "TQQQ", "Warm-up liquidated a position")
    require(policy.decide(warm, second, PolicyPosition("TQQQ", 80, 70)).target_symbol is None,
            "Warm-up bypassed the hard stop")
    rolling = QuoteStream(DEFAULT_LIVE_STRATEGY)
    for i in range(7):
        weak = rolling.observe(OPEN + timedelta(minutes=5 * i), 500 + .1 * i)
    require(weak.ready and policy.decide(weak, second, held).target_symbol == "TQQQ" and
            policy.decide(weak, second).target_symbol is None, "A weak return opened a new position")


def _session_boundaries():
    history = MarketHistory()
    for minute in range(51):
        history.add(OPEN + timedelta(minutes=minute), 500, 200 if 30 < minute < 50 else 1, 20)
        if minute == 30:
            require(history.volatility(.01) == .01, "Half an hour of good books did not warm risk")
    require(len(history.points) == 32 and history.ready, "Wide quotes were taken for a time without quotes")
    history.add(OPEN + timedelta(minutes=66), 500, 1, 20)
    require(len(history.points) == 1 and not history.ready, "Sixteen minutes without a quote were bridged")
    closing = QuoteStream(strategy_profile("close_momentum", interval_seconds=300))
    half_day = datetime(2026, 11, 27, 14, 30, tzinfo=UTC)
    for i in range(38):
        signal = closing.observe(half_day + timedelta(minutes=5 * i), 500 + i)
        if i == 36:
            require(market_direction(signal)[0] == "neutral", "Forming closing bar caused a lookahead")
    require(market_direction(signal)[0] == "bull", "Scheduled 13:00 close ignored")
    require(closing.observe(half_day + timedelta(hours=3, minutes=30), 550) is None, "After-hours signal")
    rule = build_strategy(strategy_profile("first_half_hour_momentum").config)
    for days, minute, ready in ((1, 59, True), (1, 58, False), (2, 59, False)):
        last = OPEN.replace(hour=20, minute=minute) - timedelta(days=days)
        rule.reset()
        rule.on_bar(Bar("QQQ", last, 490, 490, 490, 490, 1))
        start_session(rule, last, OPEN, timedelta(minutes=1))
        for i in range(31):
            signal = rule.on_bar(Bar("QQQ", OPEN + timedelta(minutes=i), 500, 500, 500, 500, 1))
        require(signal.ready == ready, "A missing close was taken from a partial or skipped day")
    for good, ready in ((440, True), (660, False)):  # Seconds before the bell. After that one wide quote, then none.
        stream, bell = QuoteStream(strategy_profile("first_half_hour_momentum", interval_seconds=300)), OPEN - timedelta(hours=17, minutes=30)
        for second in (good, 240):
            stream.observe(bell - timedelta(seconds=second), 490, bell - timedelta(seconds=good))
        for i in range(8):
            signal = stream.observe(OPEN + timedelta(minutes=5 * i), 500)
        require(signal.ready == ready, f"A price of {good} seconds before the bell was taken wrongly as the close")
    for day, closed in (("2026-11-09", "2026-11-06T21:00"), ("2026-11-27", "2026-11-25T21:00"), ("2026-11-30", "2026-11-27T18:00")):
        require(previous_close(datetime.fromisoformat(f"{day}T16:00+00:00")) == datetime.fromisoformat(f"{closed}+00:00"),
                f"The last close before {day} is wrong over a weekend, a holiday or an early close")


# Short days, worked out by hand. Left: one price a bar from the open, "100x5" is five bars, "-" a missing one, "|" the next
# day. Right: the answer after each bar. "." not ready, "0" cash, then the direction with its strength in percent, "w" too
# weak to buy. The last bar of a day has no answer. Bars last a minute, quotes of the rolling rule come every five.
TREND = {"warmup_bars": 1, "trend_short_bars": 1, "trend_medium_bars": 2, "trend_long_bars": 3}
VOTES = TREND | {"warmup_bars": 4, "fast_ema": 1, "slow_ema": 2, "momentum_bars": 2, "trend_threshold_bps": 10,
                 "opening_range_minutes": 5}
TAPES = (
    # Every price of one, two and three bars ago counts, and none before them.
    ("multi_horizon_trend", TREND, "104 100 101 102 103 102.5 103", ".x3 0 +100 0"),
    ("multi_horizon_trend", TREND, "100 101 102 103 - 104 105 106 107 108", ".x7 +100"),
    ("multi_horizon_trend", TREND, "100 101 102 103 | 104 105 106 107 108", ".x3 | .x3 +100"),
    # Averages 101 and 100.7407: 25.7 of the 40 for full strength. The last two bars rose, the last three did not.
    ("ema_momentum", {"warmup_bars": 4, "fast_ema": 1, "slow_ema": 2, "momentum_bars": 2, "trend_threshold_bps": 10},
     "102 100 100 101 101", ".x3 +64"),
    # Each bar rises by 1 %, so there is no noise. 99.5 of the 360 that four times the cost asks for.
    ("cost_aware_trend", TREND | {"round_trip_cost_bps": 90}, "104 100 101 102.01 103.0301 103", ".x3 0 +28"),
    # The price of 35 minutes ago: first 100, then 110. A move of 0.2 % is weak, 0.4 % has 80 % of full strength.
    ("qqq_momentum", {"lookback_minutes": 35}, "100 110x5 100.2 100.4 100.5", ".x6 +w +80 -100"),
    ("qqq_momentum", {}, "100x7 -x3 101 101", ".x6 0 .x2"),
    # 1 % beyond the range counts. For full strength of 400, 102 is 99 above 101 and 98 is 102 below 99. A hole costs one bar.
    ("opening_breakout", {"opening_range_minutes": 5, "breakout_buffer_bps": 100}, "100x5 101 100.5 102 102 - 102 98 102", ".x5 0x2 +25 . +25 -26"),
    ("opening_breakout", {"opening_range_minutes": 5}, "100x3 - 100x2 102x3", ".x7"),
    # A broker session buys from 60 %, so from 3.4 times the distance of 0.03 %.
    ("opening_breakout", {"opening_range_minutes": 5}, "100x5 100.101 100.103 100", ".x5 +59 +61"),
    # A tiny distance of 0.001 % asks for more than that: 0.005 % is five times as far, and still too weak.
    ("opening_breakout", {"opening_range_minutes": 5, "breakout_buffer_bps": .1}, "100x5 100.005 100.008 100", ".x5 +40 +70"),
    ("opening_breakout", {"opening_range_minutes": 5}, "100x6 102 102 | - 102x9", ".x5 0 +100 | .x8"),
    # From 15:30 on, the move since the open: 0.5 % is all of four times 0.125 %. A hole at noon changes nothing.
    ("close_momentum", {"close_momentum_bps": 25}, "100 101x150 -x20 101x188 100.5x8", "0x150 . 0x189 +50x6"),
    ("close_momentum", {}, "- 100x5", ".x4"),
    ("close_momentum", {}, "100 -x5 100x3", ". 0x2"),
    # From the last close to 10:00: 1 % of the 2 % for full strength. The first day has no last close.
    ("first_half_hour_momentum", {"close_momentum_bps": 50}, "100x390 | 99x29 101 99x100 -x9 99x221 98x9", ".x389 | .x30 0x99 . 0x221 +50x8"),
    ("first_half_hour_momentum", {}, "100x390 | 99x20 -x15 99x325 98x9", ".x389 | .x353"),
    # Only the breakout rises by 0.05 %, then three of four rules rise. The morning rule has no last close, so nobody waits for it.
    ("conservative_ensemble", VOTES, "100x5 100.05 101 101", ".x5 0 +75"),
    ("conservative_ensemble", VOTES, "100x6 101 - 102x5", ".x5 0 .x4 0"),
    ("conservative_ensemble", VOTES, "100x6 | - 102x9", ".x5 | .x3 0x5"),  # The breakout missed its range, so two averages of the new day suffice.
    ("cash", {}, "100 101x4", "0x4"),
    # 0.75 % above the average of 100.25 is five times the smallest distance, and 0.2 % below that of 100.2 is 1.33 times.
    ("day", {}, "100x3 101 100 100", "0x3 +100 -80"),
    ("day", {"average_bps": 100}, "100x3 101 100 100", "0x3 +w -w"),
    ("day", {}, "100 -x15 100 100", ". 0"),
    ("day", {}, "100 -x16 100 100", ".x2"),
    # A line through ten closes. A hole of one minute starts it again.
    ("speed", {"slope_minutes": 10}, "100x10 101 101", ".x9 0 +100"),
    ("speed", {"slope_minutes": 10}, "100x6 - 100x12", ".x15 0x2"),
    # A jump at the end bends the line upwards. Once it lies in the middle, the line is steep but no longer bent.
    ("bend", {"slope_minutes": 10}, "100x10 101x6", ".x9 0 +100x4 0"),
    # The last of ten closes is 3 deviations below their average of 99.9, with a spread of 0.3. Then it is 1.1 below it, and at last above it.
    ("band", {"band_minutes": 10}, "100x10 99 99.5 100 100", ".x9 0 +90 +w -w"),
)


def _spread(text: str) -> list[str]:
    parts = [part.partition("x") for part in text.split()]
    return [value for value, _, count in parts for _ in range(int(count or 1))]


def _token(signal) -> str:
    if signal is None or not signal.ready:
        return "."
    sign = {"bull": "+", "bear": "-", "neutral": "0"}[market_direction(signal)[0]]
    return sign if sign == "0" else sign + (f"{signal.confidence:.0%}"[:-1] if signal.can_enter else "w")


def _tapes():
    for name, settings, days, expected in TAPES:
        profile = strategy_profile(name, **settings)
        stream, told = QuoteStream(profile), []
        for number, day in enumerate(days.split("|")):
            told.append([])
            for i, price in enumerate(_spread(day)):
                if price != "-":
                    at = OPEN + timedelta(days=number, seconds=i * (profile.interval_seconds or 300))
                    told[-1].append(_token(stream.observe(at, float(price))))
            if profile.interval_seconds:
                del told[-1][0]
        require(told == [_spread(day) for day in expected.split("|")],
                f"{name} answers {days} with " + " | ".join(" ".join(f"{value}x{len(list(same))}" for value, same in groupby(day)) for day in told))


def _old_prices():
    """What a rule of 5-minute bars makes of a time without quotes, or with wide ones only.

    First one price above the range, and after that time a good price inside it: the old one no longer counts.
    """
    profile, policy = strategy_profile("opening_breakout", interval_seconds=300), AllocationPolicy()
    for wide in (False, True):
        stream, history, told = QuoteStream(profile), MarketHistory(), {}
        for second in (*range(0, 3601, 10), *(range(3610, 4190, 10) if wide else ()), 4195):
            at = OPEN + timedelta(seconds=second)
            mid, half = 505 if second == 3600 else 500, 5 if 3600 < second < 4195 else .01
            quote = Quote("QQQ", mid - half, mid + half, mid, at, at, at)
            history.add(at, quote.mid, quote.spread_bps, policy.max_spread_bps)
            told[second] = market_input(stream, history, quote, at, policy)[0]["regime"]
        require((told[3590], told[4195]) == ("neutral", "unavailable"), f"A price of ten minutes ago still asks for {told[4195]}, wide quotes: {wide}")
    # Seconds after the open: how often a quote comes, from when to when they are too wide, and from when to when there are none.
    for name, every, wide, silent, said in (
        ("opening_breakout", 10, (0, 0), (600, 1030), ""),  # 7:20 without a price are no hole, 7:40 are one.
        ("opening_breakout", 10, (0, 0), (600, 1050), "Missed part of the opening range"),
        ("opening_breakout", 10, (0, 0), (1700, 2150), "Missed part of the opening range"),
        ("opening_breakout", 10, (640, 1090), (0, 0), "Missed part of the opening range"),
        ("opening_breakout", 10, (640, 1480), (0, 0), "Missed part of the opening range"),
        ("opening_breakout", 10, (640, 1040), (1040, 1480), "Missed part of the opening range"),
        ("opening_breakout", 10, (960, 1450), (0, 0), "Missed part of the opening range"),  # It ends within a bar that began wide.
        ("opening_breakout", 240, (720, 721), (0, 0), ""),  # One wide quote between two good ones.
        ("first_half_hour_momentum", 10, (950, 1800), (0, 0), "Missed the price at 10:00"),
    ):
        stream = QuoteStream(strategy_profile(name, interval_seconds=300))
        stream.observe(OPEN - timedelta(hours=17, minutes=31), 500)
        for second in range(0, 2710, every):
            at = OPEN + timedelta(seconds=second)
            if not wide[0] <= second < wide[1]:
                good = at
            if not silent[0] <= second < silent[1]:
                stream.observe(at, 500, good)
        require(stream.waits(at).partition(".")[0] == said, f"{name}, wide {wide}, silent {silent}: {stream.waits(at)}")


def _replay_gap():
    """A hole in the bars costs a scheduled switch its purchase, never its sale."""
    minutes = [*range(21), *range(40, 43)]  # The fund is bought on the way up. The fall at the end asks for the other one.
    prices = [*range(100, 120), 110, 109, 108, 107]
    frames = [ReplayFrame(at, *(Bar(symbol, at, price, price, price, price, 1e6) for symbol, price in (("QQQ", mid), ("TQQQ", 80.), ("SQQQ", 20.))))
              for at, mid in zip((OPEN + timedelta(minutes=minute) for minute in minutes), prices, strict=True)]
    config = SandboxConfig(strategy_name="multi_horizon_trend", trend_threshold_bps=1, **TREND)
    bundle = HistoricalBundle(source="Fixture", downloaded_at=OPEN, frames=frames)
    result = SandboxReplayEngine(config).run(bundle)
    require([(fill.symbol, fill.side, fill.timestamp) for fill in result.fills][1:] == [("TQQQS", "sell", frames[21].start)],
            f"The replay handled a hole wrongly: {result.fills}")
    require("Gaps in the prices restarted the rule: 1" in result.warnings, f"The hole is not counted: {result.warnings}")
    result = SandboxReplayEngine(replace(config, trend_long_bars=30)).run(bundle)
    require("never ready" in result.warnings[0], f"A rule that never woke up is not named: {result.warnings}")


def _quotes(at, mid):
    return {s: Quote(s, p, p, p, at, at, at) for s, p in (("QQQ", mid), ("TQQQ", 80.), ("SQQQ", 20.))}


def _paper_moves():
    """Paper with the default rule: a weak move buys nothing and keeps the fund, and so does a QQQ quote that is too wide."""
    stream, settings, told = QuoteStream(DEFAULT_LIVE_STRATEGY), AgentSettings(), []
    for i, held, mid, half in (*((i, (), 500, 0) for i in range(6)), (6, (), 500.6, 0), (6.1, ("TQQQ",), 500.6, 0), (6.2, ("TQQQ",), 500.6, 5), (6.3, (), 505, 0)):
        at = OPEN + timedelta(minutes=5 * i)
        quotes = _quotes(at, mid) | {"QQQ": Quote("QQQ", mid - half, mid + half, mid, at, at, at)}
        state = {"positions": {f"equity:{name}": {} for name in held}, "source": "broker_quotes"}
        told.append([row.action for row in etf_decisions(stream, quotes, at, settings, state)])
    require(told == [["hold", "hold"]] * 9 + [["buy", "hold"]], f"Paper decides {told}")


def _comparison():
    """Every day opens higher, and Morning move buys near its end if the closing bar of the day before is there."""
    days = [datetime.fromisoformat(f"{day}T09:30").replace(tzinfo=EASTERN) for day in regular_sessions(date(2026, 9, 1), date(2026, 10, 20))][:30]
    frames = [ReplayFrame(at, *(Bar(symbol, at, price, price, price, price, 1e6) for symbol, price in (("QQQ", 500. + number), ("TQQQ", 80.), ("SQQQ", 20.))))
              for number, day in enumerate(days) for bar in range(77 if number in (3, 9) else 78) for at in [day.astimezone(UTC) + timedelta(minutes=5 * bar)]]
    quality = assess_quality(frames, "5m")
    bundle = HistoricalBundle(source="Fixture", downloaded_at=OPEN, frames=frames, interval="5m", dataset_hash=quality.dataset_hash, quality=quality)
    said = compare_strategies(bundle, profile=strategy_profile("first_half_hour_momentum", interval_seconds=300))
    trips = {row["strategy"]: row["round_trips"] for row in said["candidates"]}
    require(trips == {"cash": 0, "first_half_hour_momentum": 21 - 1 - 2}, f"The comparison traded {trips}")


async def _paper_quotes(directory):
    now, tape = OPEN, {}
    calls = []

    async def quotes(symbols):
        calls.append(set(symbols))
        if tape is None:
            raise TimeoutError
        return tape

    async def unexpected(*args):
        calls.append("crypto")
        raise AssertionError("The QQQ adapter requested crypto data")

    path = directory / "etf-paper.db"
    runtime = AgentRuntime(equity_quotes=quotes, crypto_pairs=unexpected, crypto_quotes=unexpected,
                           connected=lambda: True, clock=lambda: now, log=lambda *a, **kw: None,
                           paper=PaperLedger(path))
    profile = strategy_profile("ema_momentum", warmup_bars=5, fast_ema=2, slow_ema=3, trend_threshold_bps=4.75)
    key = "equity:TQQQ"
    try:
        rejected(lambda: runtime.start_paper(AgentSettings(news_enabled=True), "broker_quotes", strategy=profile))
        with patch.object(runtime, "_run", new=asyncio.Event().wait):
            runtime.start_paper(AgentSettings(), "broker_quotes", strategy=profile)
        rejected(lambda: runtime.start_paper(AgentSettings(), strategy=DEFAULT_LIVE_STRATEGY))
        for i in range(6):
            now = OPEN + timedelta(minutes=i)
            tape = _quotes(now - timedelta(seconds=8), 500 + i)
            tape["QQQ"] = _quotes(now, 500 + i)["QQQ"]
            await runtime.cycle()
        require(key in runtime.paper.state["pending"], "No paper signal on rising QQQ")
        now += timedelta(seconds=2)
        tape["TQQQ"] = _quotes(now - timedelta(seconds=6), 505)["TQQQ"]
        await runtime.cycle()
        require(not runtime.paper.state["fills"], "An earlier fund quote filled a later QQQ decision")
        now += timedelta(seconds=2)
        tape = None
        await runtime.cycle()
        require(not runtime.paper.state["pending"], "An entry survived lost QQQ data")
        for _ in range(2):
            now += timedelta(seconds=2)
            tape = _quotes(now, 506)
            await runtime.cycle()
        require(set(runtime.paper.state["positions"]) == {key}, "Paper did not recover after a failed read")
        require(all(s == {"QQQ", "TQQQ", "SQQQ"} for s in calls), "ETF paper used unrelated data sources")
        require(not runtime._ai_jobs, "ETF paper started a model job")
    finally:
        await runtime.close()
    saved = PaperLedger(path)
    try:
        require(saved.state["strategy"]["profile"] == profile.as_dict() and saved.state["fill_count"] == 1,
                "Paper restart lost the profile or recorded a duplicate fill")
    finally:
        saved.close()
    summary = read_journal(path)["session"]
    restored = parse_strategy(summary["strategy_profile"])
    require(restored == profile and restored.fingerprint == summary["strategy_fingerprint"],
            "A saved fractional threshold could not be loaded again")


async def _parity(directory, clock, profile):
    interval = "5m" if profile.interval_seconds == 300 else "1m"
    config = SandboxConfig().with_profile(profile, interval)
    require(config.profile(interval) == profile == parse_strategy(profile.as_dict()), "Profile did not round trip")
    historical = build_strategy(config.strategy_config())
    stream = QuoteStream(profile)
    step = timedelta(seconds=profile.interval_seconds or 60)
    yesterday = OPEN - timedelta(hours=17, minutes=30) - step
    slope = -.001 if interval == "5m" else .001
    woke = None
    history = [(yesterday, 500.)]
    historical.on_bar(Bar("QQQ", yesterday, 500., 500., 500., 500., 1))
    reset_intraday_strategy(historical)
    stream.observe(yesterday, 500.)
    settings, state = AgentSettings(), {"positions": {}, "source": "broker_quotes"}
    for i in range(int(timedelta(minutes=370) / step) + 1):
        at = OPEN + i * step
        mid = 500 * (1 + slope) ** (i + 2)
        history.append((at, mid))
        if not profile.interval_seconds or i:
            start, price = history[-2 if profile.interval_seconds else -1]
            signal = historical.on_bar(Bar("QQQ", start, price, price, price, price, 1))
            woke = woke or (signal.ready and at)
        decisions = etf_decisions(stream, _quotes(at, mid), at, settings, state)
        if profile.interval_seconds and not i:
            continue
        context = decisions[0].strategy_context
        direction = market_direction(signal)
        require(direction == (context["regime"], context["confidence"]), f"{profile.label} paper drift at {at}")
    require(woke - OPEN == timedelta(minutes=profile.warmup_minutes), f"{profile.label} woke up at {woke}, not after {profile.warmup_minutes} minutes")
    expected = "neutral" if profile.name == "cash" else "bull" if (slope > 0) is (profile.name != "band") else "bear"  # Back to average buys against the move.
    require(direction[0] == expected, f"{profile.label} never ready")
    if not profile.rule.live:  # The engine itself refuses it, whatever let the setup through.
        require("is for paper and comparison only: " in refusal(lambda: _EngineFixture(directory / f"{profile.name}-{profile.interval_seconds}", clock, strategy=profile)),
                f"{profile.label} got an engine that can order")
        return
    desk = _EngineFixture(directory / f"{profile.name}-{profile.interval_seconds}", clock, strategy=profile)
    try:
        desk.advance(seconds=(at - clock[0]).total_seconds())
        desk.broker.prices["QQQ"] = (mid, mid)
        desk.broker.lags = dict.fromkeys(desk.broker.prices, 0)
        with desk.source.db:
            desk.source.db.executemany("INSERT INTO quote_samples VALUES('QQQ',?,?,0)",
                                       ((stamp.isoformat(), price) for stamp, price in history[:-1]))
        snap = await desk.source.snapshot()
        request = snap["request"]
        market = request["market"]
        require(direction == (market["regime"], market["confidence"]), f"{profile.label} broker restart drift")
        changed = strategy_profile("ema_momentum", fast_ema=6).as_dict()
        rejected(lambda: desk.engine._plan(request | {"strategy": changed}, snap["theses"], (None,) * 5))
        result = await desk.engine.cycle(request, snap["theses"])
        target = FUNDS.get(direction[0]) if direction[1] >= desk.engine.policy.min_regime_confidence else None
        require([o.symbol for o in desk.broker.orders] == ([target] if target else []),
                f"{profile.label} fake broker allocation drift: {result}")
    finally:
        desk.close()


# QQQ by minutes after the open. The first day leaves its opening range upwards, the second falls and then stays inside it.
PATHS = (((0, 500), (30, 505), (60, 503), (390, 509)), ((0, 506), (20, 503), (60, 504), (390, 504)))
DAYS = {
    ("opening_breakout", 300): "Wed 12:31 buy TQQQ, Thu 10:05 sell TQQQ RULE_WANTS_CASH",
    ("close_momentum", 300): "Wed 15:35 buy TQQQ, Thu 10:00 sell TQQQ RULE_WANTS_CASH, Thu 15:35 buy SQQQ",
    ("first_half_hour_momentum", 300): "Thu 15:35 buy SQQQ",
    ("opening_breakout", 60): "",
    ("close_momentum", 60): "Mon 15:31 buy SQQQ",
    ("first_half_hour_momentum", 60): "Mon 15:31 buy SQQQ",
    ("day", 60): "Mon 10:00 buy SQQQ, Mon 10:23 sell SQQQ MOVE_TURNED_AROUND",  # At 10:23 the price of 503.825 is above the average of 503.802.
    ("qqq_momentum", 0): "Mon 10:00 buy SQQQ, Mon 11:43 sell SQQQ MOVE_TURNED_AROUND",
}


async def _whole_days(directory, clock, profile, expected):
    """A rule of a broker session from open to close through the real data service and engine. Every ninth QQQ quote is too wide,
    and lies far below the market when the rule reads bars. Each day begins with a restart, and so does every 14th check.

    Half a bar and a little more lies between two checks, and five seconds around the start of the last half hour, where every
    ninth quote is also older than the one before it.
    """
    desk = _EngineFixture(directory / f"days-{profile.name}-{profile.interval_seconds}", clock, strategy=profile)
    orders, weekend = [], profile.interval_seconds != 300
    label, waiting = profile.label, profile.name == "first_half_hour_momentum" and not weekend
    try:
        if weekend:  # The Friday was watched until just after the bell. That last price is no closing price.
            bell = OPEN + timedelta(days=2, hours=6, minutes=30)
            with desk.source.db as db:
                db.executemany("INSERT INTO quote_samples VALUES('QQQ',?,?,1)",
                               (((bell + timedelta(seconds=late)).isoformat(), mid) for late, mid in ((-10, 509), (20, 400))))
        for day, path in ((5, PATHS[1]),) if weekend else enumerate(PATHS):
            second, told, share = .4, [], []
            while second < 390 * 60:
                desk.advance(seconds=(OPEN + timedelta(days=day, seconds=second) - clock[0]).total_seconds())
                if len(told) % 14 == 0:
                    desk.engine.stop()
                    desk.source.close()
                    desk.start(profile)
                    desk.source.db.execute("PRAGMA synchronous=OFF")
                minute, wide = second / 60, len(told) % 9 == 4
                mid = next(x + (y - x) * (minute - a) / (b - a) for (a, x), (b, y) in pairwise(path) if minute <= b)
                mid, half = (mid - (11 if profile.interval_seconds else 0), 1) if wide else (mid, .01)
                desk.broker.prices["QQQ"] = (mid - half, mid + half)
                often = 358 <= minute < 368
                desk.broker.lags["QQQ"] = 6 if often and len(told) % 9 == 7 else .02
                snapshot = await desk.source.snapshot()
                before = len(desk.broker.orders)
                result = await desk.engine.cycle(snapshot["request"], snapshot["theses"])
                orders += [" ".join([clock[0].astimezone(EASTERN).strftime("%a %H:%M"), order.side, order.symbol, *result["reasons"]])
                           for order in desk.broker.orders[before:]]
                state = snapshot["coverage"]["rule_state"]
                told.append(state)
                if minute > desk.source.warmup_minutes + 1:  # The very first check may meet a wide quote.
                    share.append(state in {"ready", "later"} and snapshot["request"]["market"]["regime"] != "unavailable")
                second += 5 if often else (profile.interval_seconds or 60) / 2 + 1.3
            judged = [state for state, _ in groupby(state for state in told if state in {"later", "ready"})]
            wanted = [] if waiting and not day else ["later", "ready"] if hasattr(desk.source.stream.rule, "later") else ["ready"]
            require(judged == wanted and (sum(share) >= .95 * len(share) if wanted else told.count("not_today") > .75 * len(told)),
                    f"{label} had a signal in {sum(share)} of {len(share)} checks after its warm-up and said {judged}")
        require(", ".join(orders) == expected, f"{label} traded {orders}")
    finally:
        desk.close()


async def _missed_opening(directory, clock):
    """A fund is held and the rule cannot act any more today. The note says why the fund will be sold, and when."""
    profile = strategy_profile("opening_breakout")
    desk = _EngineFixture(directory / "missed-opening", clock, strategy=profile)
    try:
        with desk.source.db as db:
            db.executemany("INSERT INTO quote_samples VALUES('QQQ',?,?,1)",
                           (((OPEN + timedelta(seconds=i)).isoformat(), 500 if i < 5000 else 505) for i in range(0, 5400, 20)))
        desk.broker.prices["QQQ"] = (504.99, 505.01)
        await desk.cycle("RESPONSE_RECORDED", "The breakout was not bought")
        with desk.source.db as db:
            db.execute("DELETE FROM quote_samples WHERE quote_at BETWEEN ? AND ?",
                       ((OPEN + timedelta(minutes=9)).isoformat(), (OPEN + timedelta(minutes=12)).isoformat()))
        desk.source.stream = QuoteStream(profile)
        notes = []
        for minutes in (0, 37, 0, 16):
            desk.advance(minutes=minutes)
            if minutes == 16:  # After a quarter of an hour without prices the limit is 45 minutes again.
                desk.broker.prices["QQQ"] = (500, 510)
            notes.append((await desk.source.snapshot())["coverage"]["rule_note"])
            result = await desk.cycle("RESPONSE_RECORDED" if minutes == 16 else "HOLDING_WITHOUT_DATA", "A wrong moment for the sale")
        notes.append((await desk.source.snapshot())["coverage"]["rule_note"])
        missed = "Missed part of the opening range. "
        require([notes[i] for i in (0, 2, 3, 4)] == [missed + WAITS, missed + "TQQQ will be sold within 53 minutes without a signal",
                                                     missed + "TQQQ will be sold within 8 minutes without a signal", missed + WAITS]
                and result["reasons"] == ["DATA_UNAVAILABLE"], f"The sale is announced wrongly: {notes}")
    finally:
        desk.close()


async def _restarts(directory, clock):
    """A restart before every check changes no answer, overnight and behind wide quotes."""
    profile, answers = strategy_profile("first_half_hour_momentum", interval_seconds=300), []
    for often in (False, True):
        desk = _EngineFixture(directory / f"restarts-{often}", clock, strategy=profile)
        try:
            told = []
            for second in (*range(-1200, 0, 100), *range(0, 2500, 100)):  # From 15:40 on, and from the next open to 10:10.
                desk.clock[0] = OPEN + timedelta(seconds=second, hours=-17 if second < 0 else 0, minutes=-30 if second < 0 else 0)
                half = 5 if -300 <= second < 0 or 1200 <= second < 2100 else .01
                desk.broker.prices["QQQ"] = (500 - half, 500 + half)
                if often:
                    desk.source.stream = QuoteStream(profile)
                told.append((await desk.source.snapshot())["coverage"]["rule_note"])
            answers.append([(note.partition(".")[0], len(list(same))) for note, same in groupby(told)])
        finally:
            desk.close()
    require(answers[0] == answers[1] and [note for note, _ in answers[0][2:]] == [
        "Collecting 30 minutes of prices", "Waiting for the next complete bar", "Missed the price at 10:00"],
            f"Without and with restarts: {answers}")


async def _rule_notes(directory, clock):
    """Only a good quote is collected, and a session without a fund says nothing of the rule."""
    desk, notes = _EngineFixture(directory / "rule-notes", clock), []
    desk.broker.unquoted.add("AAPL")
    try:
        for half, symbol in ((5, "TQQQ"), (.01, "TQQQ"), (5, "TQQQ"), (.01, "AAPL")):
            desk.advance(seconds=20)
            desk.broker.prices["QQQ"] = (500 - half, 500 + half)
            desk.source.scope = replace(desk.scope, allowed_symbols=(symbol,))
            notes.append((await desk.source.snapshot())["coverage"]["rule_note"])
        require(notes == ["The QQQ quote is too wide", *["Collecting 30 minutes of prices"] * 2, ""], f"The rule says {notes}")
    finally:
        desk.close()


async def _taken_over(directory, clock):
    """A fund bought by another rule: a session with a new one keeps it while QQQ rises, then sells it."""
    desk = _EngineFixture(directory / "taken-over", clock, strategy=strategy_profile("day"))
    try:
        desk.trend(.03, minutes=90)  # From the opening on: the rule needs its average.
        await desk.cycle("RESPONSE_RECORDED", "The old rule did not buy")
        await desk.cycle("NO_TICKET", "The old rule did not keep the fund")
        desk.engine.stop()
        desk.source.close()
        desk.start(strategy_profile("qqq_momentum"))
        await desk.cycle("NO_TICKET", "The new rule did not keep the fund")
        desk.trend(-.006)
        result = await desk.cycle("RESPONSE_RECORDED", "The new rule did not sell the fund of the old one")
        require(result["reasons"] == ["MOVE_TURNED_AROUND"] and not desk.broker.positions["TQQQ"], f"The fund was sold wrongly: {result}")
    finally:
        desk.close()


def _mixed_replay():
    profile = strategy_profile("ema_momentum", fast_ema=7).as_dict()
    data = {"initial_cash": 1000, "daily_loss_usd": 100, "slippage_bps": 1, "fee_bps": 0,
            "max_quote_age_seconds": 10, "max_execution_delay_seconds": 120, "strategy": profile, "frames": []}
    for i in range(35):
        at = OPEN + timedelta(minutes=i)
        stamp = at.isoformat()
        request = {"capital_usd": 1000, "holdings": [], "policy": asdict(AllocationPolicy()), "stock_risk": [],
                   "earnings": {"schema_version": 1, "events": [], "thresholds": dict.fromkeys(LIMITS, 1),
                                "as_of": stamp}, "market": {"regime": "bear"}}
        quotes = {s: {"bid": q.bid, "ask": q.ask, "observed_at": stamp, "available_at": stamp}
                  for s, q in _quotes(at, 500 + i).items()}
        data["frames"].append({"request": request, "quotes": quotes, "theses": {"TQQQ": True, "SQQQ": True},
                               "corporate_actions": []})
    result = replay(data)
    require(result["strategy"] == profile and not result["live_eligible"] and not result["authority_granted"],
            "Replay lost the selected strategy or granted permission")
    require(result["fills"] and all(f["symbol"] == "TQQQ" and f["at"] > f["decision_at"] for f in result["fills"]),
            "Replay trusted a supplied direction or used a noncausal fill")
    require(not replay(data | {"strategy": strategy_profile("cash").as_dict()})["fills"], "Cash bought an ETF")
    data["frames"][1]["request"]["strategy"] = DEFAULT_LIVE_STRATEGY.as_dict()
    rejected(lambda: replay(data))


def _grid():
    base = SandboxConfig(fast_ema=6, signal_cost_bps=99., initial_cash=876)
    for name, rule in STRATEGIES.items():
        profile = strategy_profile(name)
        config = base.with_profile(profile, "1m")
        require(config.initial_cash == 876 and config.strategy_config() == profile.config, "A swap leaked old settings")
        neighbors = candidate_grid(config)
        identities = {strategy_fingerprint(row, "1m") for row in neighbors}
        require(config in neighbors and len(neighbors) == len(identities) and set(rule.sweep) <= set(rule.parameters),
                f"{name} sweep missed its center or tested duplicates")
        require(all(row.profile("1m").name == name for row in neighbors), "A sweep changed the active rule")
    tuned = replace(base, strategy_name="cash")
    require(strategy_fingerprint(base, "1m") == strategy_fingerprint(replace(base, trend_threshold_bps=4), "1m"),
            "Whole-valued thresholds from mobile changed the trial identity")
    require(strategy_fingerprint(tuned, "1m") == strategy_fingerprint(replace(tuned, fast_ema=7), "1m"),
            "An inactive parameter created a duplicate trial")
    require(strategy_fingerprint(base, "1m") != strategy_fingerprint(replace(base, hard_stop_pct=.02), "1m"),
            "The execution risk envelope disappeared from the trial identity")


async def check_strategies(directory: Path):
    _profiles(directory)
    _grid()
    _real_money()
    _session_boundaries()
    _tapes()
    _old_prices()
    _replay_gap()
    _mixed_replay()
    _paper_moves()
    _comparison()
    await _paper_quotes(directory)
    clock = [OPEN]
    with ExitStack() as stack:
        for module in ("data.live_data", "execution.mixed_engine", "execution.order_watch", "execution.session_runtime", "persistence.store"):
            stack.enter_context(patch(f"grande_alpha.{module}.utc_now", new=lambda: clock[0]))
        for name, rule in STRATEGIES.items():
            for seconds in rule.intervals:
                await _parity(directory, clock, strategy_profile(name, interval_seconds=seconds))
        await _missed_opening(directory, clock)
        await _restarts(directory, clock)
        await _rule_notes(directory, clock)
        await _taken_over(directory, clock)
        for (name, seconds), expected in DAYS.items():
            await _whole_days(directory, clock, strategy_profile(name, interval_seconds=seconds), expected)
