from __future__ import annotations

import math
import statistics
from collections import deque

from grande_alpha.domain.clock import utc_now
from grande_alpha.domain.market_models import Bar, Regime, Signal
from grande_alpha.domain.policy import EASTERN

from .base import StrategyConfig


def ema(values: list[float], period: int) -> float:
    if not values:
        raise ValueError("EMA requires at least one value")
    alpha = 2.0 / (period + 1.0)
    result = values[0]
    for value in values[1:]:
        result = alpha * value + (1.0 - alpha) * result
    return result


class MomentumStrategy:
    def __init__(self, config: StrategyConfig) -> None:
        config.validate()
        self.config = config
        self.bars: deque[Bar] = deque(maxlen=max(config.warmup_bars, config.slow_ema * 3, config.momentum_bars + 1))
        self.last_signal = Signal(Regime.FLAT, 0.0, "Waiting for warm-up data")

    def on_bar(self, bar: Bar) -> Signal:
        self.bars.append(bar)
        closes = [item.close for item in self.bars]
        required = max(self.config.warmup_bars, self.config.slow_ema + 2, self.config.momentum_bars + 1)
        if len(closes) < required:
            self.last_signal = Signal(
                Regime.FLAT,
                0.0,
                f"Warm-up {len(closes)}/{required} completed bars",
                timestamp=bar.start, ready=False,
            )
            return self.last_signal

        fast = ema(closes[-self.config.slow_ema * 3 :], self.config.fast_ema)
        slow = ema(closes[-self.config.slow_ema * 3 :], self.config.slow_ema)
        separation_bps = (fast - slow) / slow * 10_000
        momentum_bps = (
            (closes[-1] - closes[-1 - self.config.momentum_bars])
            / closes[-1 - self.config.momentum_bars]
            * 10_000
        )
        threshold = self.config.trend_threshold_bps

        if separation_bps >= threshold and momentum_bps > 0:
            regime = Regime.BULLISH
        elif separation_bps <= -threshold and momentum_bps < 0:
            regime = Regime.BEARISH
        else:
            regime = Regime.FLAT
        confidence = min(1.0, abs(separation_bps) / max(threshold * 4.0, 1.0))
        reason = (
            f"QQQ EMA separation {separation_bps:+.1f} bps; "
            f"{self.config.momentum_bars}-bar momentum {momentum_bps:+.1f} bps"
        )
        self.last_signal = Signal(regime, confidence, reason, timestamp=bar.start)
        return self.last_signal

    def reset(self) -> None:
        self.bars.clear()
        self.last_signal = Signal(Regime.FLAT, 0.0, "Strategy reset", timestamp=utc_now())


class MultiHorizonTrendStrategy:
    """Causal trend agreement across three horizons; disagreement means cash."""

    def __init__(self, config: StrategyConfig) -> None:
        config.validate()
        self.config = config
        self.bars: deque[Bar] = deque(maxlen=max(config.warmup_bars, config.trend_long_bars + 1))
        self.last_signal = Signal(Regime.FLAT, 0.0, "Waiting for trend horizons")

    def on_bar(self, bar: Bar) -> Signal:
        self.bars.append(bar)
        closes = [item.close for item in self.bars]
        required = max(self.config.warmup_bars, self.config.trend_long_bars + 1)
        if len(closes) < required:
            self.last_signal = Signal(
                Regime.FLAT,
                0.0,
                f"Trend warm-up {len(closes)}/{required} bars",
                timestamp=bar.start, ready=False,
            )
            return self.last_signal
        horizons = (
            self.config.trend_short_bars,
            self.config.trend_medium_bars,
            self.config.trend_long_bars,
        )
        returns_bps = [(closes[-1] / closes[-1 - horizon] - 1.0) * 10_000 for horizon in horizons]
        threshold = self.config.trend_threshold_bps
        if all(value >= threshold for value in returns_bps):
            regime = Regime.BULLISH
        elif all(value <= -threshold for value in returns_bps):
            regime = Regime.BEARISH
        else:
            regime = Regime.FLAT
        weakest = min(abs(value) for value in returns_bps)
        confidence = min(1.0, weakest / max(threshold * 4.0, 1.0))
        reason = "QQQ multi-horizon returns " + "/".join(f"{value:+.1f}" for value in returns_bps) + " bps"
        self.last_signal = Signal(regime, confidence, reason, timestamp=bar.start)
        return self.last_signal

    def reset(self) -> None:
        self.bars.clear()
        self.last_signal = Signal(Regime.FLAT, 0.0, "Strategy reset", timestamp=utc_now())


class CostAwareTrendStrategy:
    """Fixed three-horizon trend rule with an observed cost/noise hurdle.

    This hurdle tests past movement, not expected return or a probability of profit.
    The 1.5 noise multiplier is a frozen research choice, not a fitted optimum.
    """

    def __init__(self, config: StrategyConfig) -> None:
        config.validate()
        self.config = config
        self.bars: deque[Bar] = deque(maxlen=max(config.warmup_bars, config.trend_long_bars + 1))
        self._cadence: float | None = None
        self.last_signal = Signal(Regime.FLAT, 0, "Waiting for cost-aware trend warm-up")

    def on_bar(self, bar: Bar) -> Signal:
        if not math.isfinite(bar.close) or bar.close <= 0:
            raise ValueError("Trend prices must be finite and positive")
        if self.bars:
            delta = (bar.start - self.bars[-1].start).total_seconds()
            if delta <= 0:
                raise ValueError("Trend bars must be strictly chronological")
            new_day = bar.start.astimezone(EASTERN).date() != self.bars[-1].start.astimezone(EASTERN).date()
            if new_day or (self._cadence is not None and delta > self._cadence * 1.5):
                self.reset()
            elif self._cadence is None:
                self._cadence = delta
        self.bars.append(bar)
        needed = max(self.config.warmup_bars, self.config.trend_long_bars + 1)
        if len(self.bars) < needed:
            self.last_signal = Signal(Regime.FLAT, 0, f"Cost-aware trend warm-up {len(self.bars)}/{needed}", timestamp=bar.start, ready=False)
            return self.last_signal
        closes = [item.close for item in self.bars]
        increments = [math.log(b / a) * 10_000 for a, b in zip(closes, closes[1:], strict=False)]
        noise = statistics.pstdev(increments[-self.config.trend_long_bars:])
        horizons = (self.config.trend_short_bars, self.config.trend_medium_bars, self.config.trend_long_bars)
        moves = [math.log(closes[-1] / closes[-1 - h]) * 10_000 for h in horizons]
        hurdles = [max(self.config.trend_threshold_bps,
                       self.config.round_trip_cost_bps + 1.5 * noise * math.sqrt(h)) for h in horizons]
        direction = 1 if all(m > t for m, t in zip(moves, hurdles, strict=True)) else (
            -1 if all(m < -t for m, t in zip(moves, hurdles, strict=True)) else 0)
        regime = Regime.BULLISH if direction == 1 else Regime.BEARISH if direction == -1 else Regime.FLAT
        confidence = min(1.0, min(abs(m) / max(t * 4, 1) for m, t in zip(moves, hurdles, strict=True))) if direction else 0.0
        self.last_signal = Signal(regime, confidence,
                                  "Trend moves " + "/".join(f"{m:+.1f}" for m in moves) +
                                  " bps; cost/noise hurdles " + "/".join(f"{t:.1f}" for t in hurdles) + " bps",
                                  timestamp=bar.start)
        return self.last_signal

    def reset(self) -> None:
        self.bars.clear()
        self._cadence = None
        self.last_signal = Signal(Regime.FLAT, 0, "Waiting for cost-aware trend warm-up")
