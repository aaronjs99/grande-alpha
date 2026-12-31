from __future__ import annotations

import statistics
from collections.abc import Iterable
from dataclasses import replace
from itertools import product

from grande_alpha.research.bar_replay import SandboxReplayEngine
from grande_alpha.research.evidence_contract import (
    SensitivityPoint,
    WalkForwardFold,
    WalkForwardResult,
)
from grande_alpha.research.evidence_replay import _sessions
from grande_alpha.research.historical import subset_sessions
from grande_alpha.research.historical_models import HistoricalBundle
from grande_alpha.research.sandbox_models import SandboxConfig
from grande_alpha.strategy.registry import STRATEGIES

# Sensitivity ranges belong to research. Production always uses a single frozen profile.
_RANGES = {
    "entry_bps": lambda x: (x / 2, min(10_000, x * 2)),
    "close_momentum_bps": lambda x: (max(2., x * .5), x * 1.5),
    "opening_range_minutes": lambda x: (15, 60),
    "breakout_buffer_bps": lambda x: (x * .5, x * 2),
    "slope_minutes": lambda x: (max(10, x // 2), min(120, x * 2)),
    "slope_bps": lambda x: (x / 2, min(10_000, x * 2)),
    "average_bps": lambda x: (x / 2, min(10_000, x * 2)),
    "band_minutes": lambda x: (max(10, x // 2), min(120, x * 2)),
    "band_width": lambda x: (x * .5, x * 1.5),
    "trend_threshold_bps": lambda x: (max(.5, x / 2), x * 2),
    "ensemble_min_votes": lambda x: (2, 3),
    "fast_ema": lambda x: (max(2, x - 3), x + 3),
    "slow_ema": lambda x: (max(5, x - 8), x + 8),
}


def candidate_grid(base: SandboxConfig) -> list[SandboxConfig]:
    keys = STRATEGIES[base.strategy_name].sweep
    if not keys:
        return [base]
    ranges = []
    for key in keys:
        center = getattr(base, key)
        ranges.append(sorted({center, *_RANGES[key](center)}))
    configs = []
    for values in product(*ranges):
        updates = dict(zip(keys, values, strict=True))
        if "slow_ema" in updates:
            updates["warmup_bars"] = max(base.warmup_bars, updates["slow_ema"] + 2)
        candidate = replace(base, **updates)
        try:
            candidate.strategy_config().validate()
        except ValueError:
            continue  # A neighbor outside the supported bounds is not a new candidate.
        configs.append(candidate)
    return configs


def parameter_sweep(
    bundle: HistoricalBundle,
    configs: Iterable[SandboxConfig],
) -> list[SensitivityPoint]:
    points = []
    for config in configs:
        result = SandboxReplayEngine(config).run(bundle)
        points.append(
            SensitivityPoint(
                config.strategy_name,
                _candidate_label(config),
                config.fast_ema,
                config.slow_ema,
                config.trend_threshold_bps,
                config.hard_stop_pct,
                result.return_pct,
                result.max_drawdown_pct,
                result.profit_factor,
                result.round_trips,
                result.sharpe,
            )
        )
    return points


def _candidate_label(config: SandboxConfig) -> str:
    rule = STRATEGIES[config.strategy_name]
    values = [f"{key.replace('_', ' ')} {getattr(config, key):g}" for key in rule.sweep]
    return ", ".join(values) or rule.label


def walk_forward(
    bundle: HistoricalBundle,
    candidates: list[SandboxConfig],
    train_sessions: int = 20,
    test_sessions: int = 5,
    step_sessions: int = 5,
    purge_sessions: int = 1,
) -> WalkForwardResult:
    names = sorted(_sessions(bundle))
    if len(names) < train_sessions + test_sessions:
        raise ValueError(
            f"Walk-forward needs {train_sessions + test_sessions} sessions; dataset has {len(names)}"
        )
    folds = []
    cursor = 0
    if purge_sessions < 0:
        raise ValueError("Purged walk-forward gap cannot be negative")
    while cursor + train_sessions + purge_sessions + test_sessions <= len(names):
        train_names = names[cursor : cursor + train_sessions]
        test_start = cursor + train_sessions + purge_sessions
        test_names = names[test_start : test_start + test_sessions]
        train_bundle = subset_sessions(bundle, train_names)
        test_bundle = subset_sessions(bundle, test_names)
        # Missing bars can leave a test block too short for a slow candidate.
        usable = [config for config in candidates if len(test_bundle.frames) >= config.required_warmup + 3]
        scored = []
        for config in usable or candidates:
            result = SandboxReplayEngine(config).run(train_bundle)
            score = result.return_pct - 0.5 * result.max_drawdown_pct
            scored.append((score, config))
        _, selected = max(scored, key=lambda item: item[0])
        test_result = SandboxReplayEngine(selected).run(test_bundle)
        folds.append(
            WalkForwardFold(
                selected,
                test_result.return_pct,
                test_result.profit_factor,
                test_result.round_trips,
                test_result.expectancy,
            )
        )
        cursor += step_sessions
    test_returns = [fold.test_return_pct for fold in folds]
    return WalkForwardResult(
        folds,
        sum(value > 0 for value in test_returns) / len(test_returns) * 100.0,
        sum(fold.test_round_trips for fold in folds),
        statistics.median(fold.test_profit_factor for fold in folds),
        statistics.median(fold.test_expectancy for fold in folds),
    )
