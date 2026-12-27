"""One fixed tape through independent historical, paper and fake broker paths."""

from __future__ import annotations

import asyncio
from contextlib import ExitStack
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from grande_alpha.data.earnings import LIMITS
from grande_alpha.domain.market_models import Bar, Quote
from grande_alpha.domain.policy import DecisionPolicy, PolicyConfig, PolicyPosition
from grande_alpha.execution.candidate_profile import (
    candidate_strategy,
    candidate_template,
    check_candidate_shape,
)
from grande_alpha.research.agent_models import AgentSettings
from grande_alpha.research.agent_runtime import AgentRuntime
from grande_alpha.research.evidence_contract import strategy_fingerprint
from grande_alpha.research.evidence_search import candidate_grid
from grande_alpha.research.paper.etf import etf_decisions
from grande_alpha.research.paper.journal import read_journal
from grande_alpha.research.paper.ledger import PaperLedger
from grande_alpha.research.portfolio_replay import replay
from grande_alpha.research.sandbox_models import SandboxConfig
from grande_alpha.strategy.base import StrategyConfig, reset_intraday_strategy
from grande_alpha.strategy.ensemble import ConservativeEnsembleStrategy
from grande_alpha.strategy.market import MarketHistory
from grande_alpha.strategy.mixed_portfolio import AllocationPolicy
from grande_alpha.strategy.registry import (
    DEFAULT_LIVE_STRATEGY,
    STRATEGIES,
    build_strategy,
    load_strategy,
    parse_strategy,
    strategy_profile,
)
from grande_alpha.strategy.stream import FUNDS, QuoteStream, market_direction, start_session

from .common import rejected, require
from .engine import _EngineFixture

OPEN = datetime(2026, 11, 4, 14, 30, tzinfo=UTC)


def _profiles(directory):
    draft = candidate_template()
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
    rejected(lambda: strategy_profile("ema_momentum", fast_ema=21))
    rejected(lambda: strategy_profile("opening_breakout", interval_seconds=300, opening_range_minutes=7))
    rejected(lambda: SandboxConfig().with_profile(ema, "5m"))
    rejected(lambda: ema.check_poll(61))
    ensemble = strategy_profile("conservative_ensemble").as_dict()
    voters = ConservativeEnsembleStrategy(StrategyConfig()).components
    require([voter.config.strategy_name for voter in voters] == list(ensemble["components"]),
            "Direct and registered ensemble construction disagree about the voters")
    ensemble["components"]["ema_momentum"] += 1
    rejected(lambda: parse_strategy(ensemble))
    file = directory / "rule.json"
    for text in ('{"name":"cash","name":"cash","version":1,"parameters":{},"interval_seconds":60}', ' ' * 8193):
        file.write_text(text, encoding="utf-8")
        rejected(lambda: load_strategy(file))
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
    require(len(history.points) == 1 and history.volatility(.01) is None,
            "Wide quotes bridged a gap in usable prices")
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
            rule.on_bar(Bar("QQQ", OPEN + timedelta(minutes=i), 500, 500, 500, 500, 1))
        require(rule.last_signal.ready == ready, "A missing close was taken from a partial or skipped day")


def _quotes(at, mid):
    return {s: Quote(s, p, p, p, at, at, at) for s, p in (("QQQ", mid), ("TQQQ", 80.), ("SQQQ", 20.))}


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
        decisions = etf_decisions(stream, _quotes(at, mid), at, settings, state)
        if profile.interval_seconds and not i:
            continue
        context = decisions[0].strategy_context
        direction = market_direction(signal)
        require(direction == (context["regime"], context["confidence"]), f"{profile.label} paper drift at {at}")
    expected = "neutral" if profile.name == "cash" else "bull" if slope > 0 else "bear"
    require(direction[0] == expected, f"{profile.label} never ready")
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
    _session_boundaries()
    _mixed_replay()
    await _paper_quotes(directory)
    clock = [OPEN]
    with ExitStack() as stack:
        for module in ("data.live_data", "execution.mixed_engine", "execution.session_runtime", "persistence.store"):
            stack.enter_context(patch(f"grande_alpha.{module}.utc_now", new=lambda: clock[0]))
        for name, rule in STRATEGIES.items():
            for seconds in rule.intervals:
                await _parity(directory, clock, strategy_profile(name, interval_seconds=seconds))
