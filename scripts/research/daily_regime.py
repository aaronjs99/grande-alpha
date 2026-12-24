"""Fixed daily trend rules compared with cash, buy-and-hold and same-exposure controls.

Offline research on completed sessions. Nothing here forecasts, sizes or places an order.
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any

import numpy as np

from grande_alpha.domain.clock import utc_now
from grande_alpha.research.daily_prices import DailyHistory, sessions_behind

SCHEMA_VERSION = 1
SESSIONS_PER_YEAR = 252
WARM_UP = 50
COST_BPS = 5.0
STRESS_MULTIPLE = 3
# Longer than any rule's look-back. Moving weights up to this many sessions earlier would line a signal
# up with the returns that created it, so the timing test leaves those shifts out.
LOOK_AHEAD_SHIFTS = 60
SHIFT_BATCH = 250
BLOCKS = 4
TARGET_VOLATILITY = .30
EXTENDED_20, EXTENDED_50 = .05, .10
BARRIER_HORIZON, BARRIER_UP, BARRIER_DOWN = 5, .05, .05

# Frozen before looking at results. Every timing rule added here must also raise the p-value multiplier.
RULES = {
    "cash": ("TQQQ", "Hold cash"),
    "hold_qqq": ("QQQ", "Hold QQQ"),
    "hold_tqqq": ("TQQQ", "Hold TQQQ"),
    "qqq_trend": ("QQQ", "QQQ while its 20-day mean is above its 50-day mean"),
    "tqqq_trend": ("TQQQ", "TQQQ on the same trend"),
    "tqqq_trend_capped": ("TQQQ", "TQQQ on the trend unless QQQ is over 5%/10% above its 20/50-day mean"),
    "tqqq_trend_vol": ("TQQQ", "TQQQ on the trend, scaled in quarter steps to 30% volatility"),
}
TIMING_RULES = ("qqq_trend", "tqqq_trend", "tqqq_trend_capped", "tqqq_trend_vol")

LIMITATIONS = [
    "Yahoo prices exclude dividends and are expected to be split-adjusted; a user CSV is used as supplied. "
    "Split-sized jumps are rejected.",
    "Trades are assumed to fill exactly at the next regular open; cash earns nothing; taxes are ignored.",
    "The accuracy and usage rights of the price data are unverified.",
    "The rules come from common practice on this same history, so these dates are not an unseen test.",
    "The timing test has low power: 'not demonstrated' does not mean a rule has no effect.",
]
STATUS = {"recommendation": "cash", "live_approved": False}


def _rolling(values: np.ndarray, size: int, function) -> np.ndarray:
    result = np.full(len(values), np.nan)
    if len(values) >= size:
        result[size - 1:] = function(np.lib.stride_tricks.sliding_window_view(values, size), axis=1)
    return result


def _features(history: DailyHistory) -> dict[str, np.ndarray]:
    """Values at each close, using that close and earlier ones only."""
    qqq, tqqq = (np.array(history.prices[name]["close"]) for name in ("QQQ", "TQQQ"))
    mean20, mean50 = _rolling(qqq, 20, np.mean), _rolling(qqq, 50, np.mean)
    changes = np.concatenate([[np.nan], np.diff(np.log(tqqq))])
    return {
        "mean20": mean20, "mean50": mean50, "up": mean20 > mean50,
        "above20": qqq / mean20 - 1, "above50": qqq / mean50 - 1,
        "volatility": _rolling(changes, 20, lambda rows, axis: np.std(rows, axis=axis, ddof=1))
        * math.sqrt(SESSIONS_PER_YEAR),
        "drawdown": tqqq / _rolling(tqqq, 20, np.max) - 1,
    }


def _extended(features: dict[str, np.ndarray]) -> np.ndarray:
    return (features["above20"] > EXTENDED_20) | (features["above50"] > EXTENDED_50)


def daily_state(history: DailyHistory, *, now: datetime | None = None) -> dict[str, Any]:
    """Describe the last completed session. A value without enough history is None."""
    moment, last = now or utc_now(), history.days[-1]
    features = _features(history)

    def latest(name: str, scale: float = 1) -> float | None:
        value = float(features[name][-1]) * scale
        return value if math.isfinite(value) else None

    ready = latest("mean50") is not None
    return {
        "schema_version": SCHEMA_VERSION, "operation": "research_daily_state", "dataset": history.summary(),
        "as_of_session": last.isoformat(), "completed_sessions_since": sessions_behind(last, moment),
        "trend": ("uptrend" if features["up"][-1] else "downtrend") if ready else None,
        "extended": bool(_extended(features)[-1]) if ready else None,
        "qqq_close": history.prices["QQQ"]["close"][-1],
        "qqq_20_day_mean": latest("mean20"), "qqq_50_day_mean": latest("mean50"),
        "qqq_above_20_day_mean_pct": latest("above20", 100), "qqq_above_50_day_mean_pct": latest("above50", 100),
        "tqqq_20_day_annual_volatility_pct": latest("volatility", 100),
        "tqqq_below_20_day_high_close_pct": latest("drawdown", 100),
        "limitations": ["Describes past closes; it is not a forecast or a trading signal", *LIMITATIONS[:1], LIMITATIONS[2]],
        **STATUS,
    }


def _target(features: dict[str, np.ndarray], rule: str) -> np.ndarray:
    up = features["up"].astype(float)
    if rule == "cash":
        return np.zeros(len(up))
    if rule.startswith("hold_"):
        return np.ones(len(up))
    if rule == "tqqq_trend_capped":
        return up * ~_extended(features)
    if rule == "tqqq_trend_vol":
        scale = np.minimum(1, TARGET_VOLATILITY / np.maximum(features["volatility"], 1e-6))
        return up * np.nan_to_num(np.round(scale * 4) / 4)
    return up


def _traded(weights: np.ndarray, returns: np.ndarray) -> np.ndarray:
    """Fraction of equity traded at each open, including the drift back to a partial target."""
    drifted = weights * (1 + returns) / (1 + weights * returns)
    before = np.concatenate([np.zeros((*weights.shape[:-1], 1)), drifted[..., :-1]], axis=-1)
    return np.abs(weights - before)


def _net_log(weights: np.ndarray, returns: np.ndarray, cost_bps: float) -> np.ndarray:
    return np.log1p(weights * returns) + np.log1p(-_traded(weights, returns) * cost_bps / 1e4)


def _performance(weights: np.ndarray, returns: np.ndarray, cost_bps: float) -> dict[str, float]:
    growth = _net_log(weights, returns, cost_bps)
    # Starting equity is the first peak, so an initial loss counts as drawdown.
    equity = np.exp(np.concatenate([[0.0], np.cumsum(growth)]))
    years = len(growth) / SESSIONS_PER_YEAR
    return {
        "annual_return_pct": 100 * float(equity[-1] ** (1 / years) - 1),
        "annual_volatility_pct": 100 * float(np.std(np.expm1(growth), ddof=1)) * math.sqrt(SESSIONS_PER_YEAR),
        "max_drawdown_pct": 100 * float(1 - (equity / np.maximum.accumulate(equity)).min()),
        "average_exposure_pct": 100 * float(weights.mean()),
        "annual_turnover": float(_traded(weights, returns).sum()) / years,
    }


def _moved_growth(weights: np.ndarray, returns: np.ndarray, cost_bps: float) -> np.ndarray:
    """Growth with the weights moved later by 0, 1, 2 ... sessions, wrapping round; each shift is used once."""
    count = len(weights)
    offsets, sessions = np.arange(count - LOOK_AHEAD_SHIFTS), np.arange(count)
    return np.concatenate([
        _net_log(weights[(sessions - offsets[first:first + SHIFT_BATCH, None]) % count], returns[None], cost_bps).sum(axis=1)
        for first in range(0, len(offsets), SHIFT_BATCH)])


def _timing_test(weights: np.ndarray, returns: np.ndarray, cost_bps: float) -> dict[str, Any]:
    """Ask whether the rule's dates beat a constant holding, and the same dates moved in time."""
    control = np.full(len(weights), weights.mean())

    def excess(multiple: int) -> np.ndarray:
        return _net_log(weights, returns, cost_bps * multiple) - _net_log(control, returns, cost_bps * multiple)

    growth = float(_net_log(weights, returns, cost_bps).sum())
    # The unmoved dates are included, so p is never below 1/shifts. The tolerance keeps summation
    # order from making an always-invested rule look special.
    p_value = float((_moved_growth(weights, returns, cost_bps) >= growth - 1e-9).mean())
    base, stressed = excess(1), excess(STRESS_MULTIPLE)
    result = {
        "annual_log_excess_pct": 100 * float(base.mean()) * SESSIONS_PER_YEAR,
        "annual_log_excess_3x_cost_pct": 100 * float(stressed.mean()) * SESSIONS_PER_YEAR,
        "positive_blocks": sum(bool(block.mean() > 0) for block in np.array_split(base, BLOCKS)),
        "blocks": BLOCKS,
        "adjusted_p_value": min(1.0, p_value * len(TIMING_RULES)),
    }
    passed = bool(result["adjusted_p_value"] < .05 and stressed.mean() > 0 and result["positive_blocks"] >= 3)
    return {**result, "passed_screen": passed,
            "conclusion": "Passed on these past dates; a future edge is not demonstrated" if passed else "Not demonstrated"}


def barrier_outcomes(history: DailyHistory, *, horizon: int = BARRIER_HORIZON, up: float = BARRIER_UP,
                     down: float = BARRIER_DOWN) -> dict[str, Any]:
    """How often TQQQ, bought at the next open, first touched +up, -down, or neither."""
    if type(horizon) is not int or horizon < 1 or not (math.isfinite(up) and up > 0 and 0 < down < 1):
        raise ValueError("Barrier horizon and distances must be positive")
    opened, high, low = (np.array(history.prices["TQQQ"][name]) for name in ("open", "high", "low"))
    # Leave out every decision without a full horizon, including those that already hit a barrier.
    decisions = np.arange(WARM_UP - 1, len(opened) - horizon)
    entry, outcome = opened[decisions + 1], np.zeros(len(decisions), int)
    for step in range(1, horizon + 1):
        pending = outcome == 0
        fell = low[decisions + step] <= entry * (1 - down)
        rose = high[decisions + step] >= entry * (1 + up)
        # Daily bars do not show which came first, so a bar touching both counts as down.
        outcome[pending & fell] = -1
        outcome[pending & rose & ~fell] = 1
    features = _features(history)
    trend, extended = features["up"][decisions], _extended(features)[decisions]
    groups = {"all": np.ones(len(decisions), bool), "downtrend": ~trend,
              "uptrend": trend & ~extended, "extended": trend & extended}
    rows = []
    for name, selected in groups.items():
        found, count = outcome[selected], int(selected.sum())
        rows.append({"group": name, "decisions": count, "approximate_independent": count // horizon,
                     **{f"{label}_pct": 100 * float((found == value).mean()) if count else None
                        for label, value in (("up", 1), ("down", -1), ("neither", 0))}})
    return {"symbol": "TQQQ", "entry": "next regular open", "horizon_sessions": horizon, "up_pct": 100 * up,
            "down_pct": 100 * down, "overlapping": True, "both_in_one_session": "down",
            "excluded_latest_decisions": horizon, "rows": rows}


def compare_daily(history: DailyHistory, *, cost_bps: float = COST_BPS) -> dict[str, Any]:
    """Run the frozen rules: decide at a close, trade at the next open, hold to the following open."""
    if not math.isfinite(cost_bps) or not 0 <= cost_bps <= 1000:
        raise ValueError("Cost must be between 0 and 1000 basis points")
    decisions = np.arange(WARM_UP - 1, len(history.days) - 2)
    count = len(decisions)
    if count <= 2 * LOOK_AHEAD_SHIFTS:
        raise ValueError("Not enough completed sessions to compare daily rules")
    features = _features(history)
    rules, tests = [], []
    for name, (symbol, description) in RULES.items():
        opened = np.array(history.prices[symbol]["open"])
        returns = opened[decisions + 2] / opened[decisions + 1] - 1
        weights = _target(features, name)[decisions]
        rules.append({"rule": name, "description": description, **_performance(weights, returns, cost_bps)})
        if name in TIMING_RULES:
            tests.append({"rule": name, **_timing_test(weights, returns, cost_bps)})
    return {
        "schema_version": SCHEMA_VERSION, "operation": "research_daily_compare", "dataset": history.summary(),
        "assumptions": {
            "first_trade_session": history.days[decisions[0] + 1].isoformat(),
            "final_valuation_session": history.days[-1].isoformat(), "valuation": "regular open",
            "cost_bps_per_trade": cost_bps, "stress_cost_multiple": STRESS_MULTIPLE,
            "timing_shifts": count - LOOK_AHEAD_SHIFTS, "excluded_look_ahead_shifts": LOOK_AHEAD_SHIFTS,
            "rules_tested": len(TIMING_RULES),
        },
        "rules": rules, "timing_tests": tests, "outcomes": barrier_outcomes(history), "limitations": LIMITATIONS,
        "blockers": ["No unseen forward evidence", "Data source is unverified", "Not connected to any order route"],
        **STATUS,
    }
