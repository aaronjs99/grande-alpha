from __future__ import annotations

import math
import random
import statistics
from dataclasses import replace

from grande_alpha.research.bar_replay import SandboxReplayEngine
from grande_alpha.research.evidence_replay import _sessions
from grande_alpha.research.historical_models import HistoricalBundle
from grande_alpha.research.sandbox_models import (
    SandboxConfig,
    SandboxResult,
    interval_minutes,
)


def probabilistic_sharpe_ratio(
    returns: list[float], benchmark_annual_sharpe: float = 0.0, periods_per_year: int = 252
) -> float:
    """Probability that Sharpe exceeds a benchmark after skew and kurtosis adjustment."""

    if len(returns) < 3 or periods_per_year < 1:
        return 0.0
    deviation = statistics.stdev(returns)
    if deviation <= 1e-12:
        return 1.0 if statistics.fmean(returns) > 0 else 0.0
    period_sharpe = statistics.fmean(returns) / deviation
    centered = [(value - statistics.fmean(returns)) / deviation for value in returns]
    skew = statistics.fmean(value**3 for value in centered)
    kurtosis = statistics.fmean(value**4 for value in centered)
    benchmark = benchmark_annual_sharpe / math.sqrt(periods_per_year)
    variance_term = 1.0 - skew * period_sharpe + (kurtosis - 1.0) * period_sharpe**2 / 4.0
    statistic = (
        (period_sharpe - benchmark) * math.sqrt(len(returns) - 1) / math.sqrt(max(variance_term, 1e-12))
    )
    return statistics.NormalDist().cdf(statistic)


def expected_maximum_sharpe(
    trial_annual_sharpes: list[float], periods_per_year: int = 252, total_trials: int | None = None
) -> float:
    """Expected maximum Sharpe under multiple independent zero-mean trials."""

    count = max(len(trial_annual_sharpes), total_trials or 0)
    if count < 2 or periods_per_year < 1:
        return 0.0
    period_values = [value / math.sqrt(periods_per_year) for value in trial_annual_sharpes]
    dispersion = statistics.pstdev(period_values)
    if dispersion <= 1e-12:
        return 0.0
    euler_gamma = 0.5772156649015329
    normal = statistics.NormalDist()
    first = normal.inv_cdf(1.0 - 1.0 / count)
    second = normal.inv_cdf(1.0 - 1.0 / (count * math.e))
    expected_period = dispersion * ((1.0 - euler_gamma) * first + euler_gamma * second)
    return expected_period * math.sqrt(periods_per_year)


def deflated_sharpe_ratio(
    returns: list[float],
    trial_annual_sharpes: list[float],
    periods_per_year: int = 252,
    total_trials: int | None = None,
) -> float:
    benchmark = expected_maximum_sharpe(trial_annual_sharpes, periods_per_year, total_trials)
    return probabilistic_sharpe_ratio(returns, benchmark, periods_per_year)


def cost_stress(
    bundle: HistoricalBundle,
    base: SandboxConfig,
) -> dict[float, SandboxResult]:
    return {
        multiplier: SandboxReplayEngine(cost_stressed_config(base, multiplier)).run(bundle)
        for multiplier in (1.0, 2.0, 3.0)
    }


def cost_stressed_config(base: SandboxConfig, multiplier: float) -> SandboxConfig:
    """Scale every monetary execution-cost term, including the dynamic spread term."""

    if not math.isfinite(multiplier) or multiplier <= 0:
        raise ValueError("Cost multiplier must be finite and positive")
    return replace(
        base,
        signal_cost_bps=base.strategy_config().round_trip_cost_bps,
        slippage_bps=base.slippage_bps * multiplier,
        base_spread_bps=base.base_spread_bps * multiplier,
        spread_volatility_multiplier=base.spread_volatility_multiplier * multiplier,
        commission_per_order=base.commission_per_order * multiplier,
    )


def forced_flatten_count(result: SandboxResult) -> int:
    """Count the sales that only the end of the day caused, not the rule."""
    return sum(event.reason == "Session-end forced virtual flatten" for event in result.execution_events)


def random_entry_control(
    bundle: HistoricalBundle,
    config: SandboxConfig,
    strategy: SandboxResult,
    trials: int = 100,
) -> float:
    """Return the strategy's percentile among seeded random entries of the same size and hold."""
    rng = random.Random(config.random_seed + 99)
    buys = [fill.quantity * fill.price for fill in strategy.fills if fill.side == "buy"]
    if buys:
        config = replace(config, order_notional=sum(buys) / len(buys))
    grouped = _sessions(bundle)
    hold_bars = max(1, round(config.max_hold_minutes / interval_minutes(bundle.interval)))
    returns = []
    for _ in range(trials):
        pnl = 0.0
        for frames in grouped.values():
            if len(frames) < 3:
                continue
            entries = min(config.max_entries_per_day, max(1, len(frames) // hold_bars))
            if config.settlement_model == "cash_t1":
                settled_tranches = max(1, int(config.initial_cash // config.order_notional))
                entries = min(entries, settled_tranches)
            choices = sorted(rng.sample(range(1, len(frames) - 1), min(entries, len(frames) - 2)))
            for entry_index in choices:
                exit_index = min(len(frames) - 1, entry_index + hold_bars - 1)
                alias = "TQQQS" if rng.random() < 0.5 else "SQQQS"
                entry = frames[entry_index].bar_for_alias(alias).open
                exit_price = frames[exit_index].bar_for_alias(alias).close
                gross = config.order_notional * (exit_price / entry - 1.0)
                costs = config.order_notional * (2 * config.slippage_bps + config.base_spread_bps) / 10_000
                costs += 2 * config.commission_per_order
                pnl += gross - costs
        returns.append(pnl / config.initial_cash * 100.0)
    return _percentile_rank(returns, strategy.return_pct)


def _percentile_rank(returns: list[float], strategy_return_pct: float) -> float:
    if not returns:
        raise ValueError("Random-entry control requires at least one trial")
    return sum(value <= strategy_return_pct for value in returns) / len(returns) * 100.0
