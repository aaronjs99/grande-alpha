from __future__ import annotations

import math
import statistics
from collections import deque
from datetime import datetime

from grande_alpha.domain.market_models import Bar, Gauge, Regime, Signal
from grande_alpha.domain.policy import EASTERN, session_bounds

from .base import WAITS, StrategyConfig


def ema(values: list[float], period: int) -> float:
    if not values:
        raise ValueError("EMA requires at least one value")
    alpha = 2.0 / (period + 1.0)
    result = values[0]
    for value in values[1:]:
        result = alpha * value + (1.0 - alpha) * result
    return result


class ClosesRule:
    """Needs a number of closes of one session with no hole between them."""

    def __init__(self, config: StrategyConfig, required: int, keep: int = 0) -> None:
        config.validate()
        self.config = config
        self.required = required
        self.bars: deque[Bar] = deque(maxlen=max(self.required, keep))
        self.reset()

    def reset(self) -> None:
        self.waits = ""
        self.bars.clear()

    def on_gap(self, since: datetime) -> None:
        self.reset()

    def warmup_minutes(self, step: int) -> int:
        return self.required * step

    def _collect(self, bar: Bar) -> Signal | None:
        """Keep the bar. The answer is a signal only while closes are missing."""
        step = bar.start - self.bars[-1].start if self.bars else None
        self.bars.append(bar)
        missing = self.required - len(self.bars)
        too_late = missing > 0 and step and bar.start + step * (missing + 1) > session_bounds(bar.start, "regular_hours")[1]
        self.waits = f"Too few bars are left today. {WAITS}" if too_late else ""
        return Signal(Regime.FLAT, 0.0, self.waits or f"Warm-up {len(self.bars)}/{self.required} bars",
                      bar.start, ready=False) if missing > 0 else None


class MomentumStrategy(ClosesRule):
    def __init__(self, config: StrategyConfig) -> None:
        super().__init__(config, max(config.warmup_bars, config.slow_ema + 2, config.momentum_bars + 1), config.slow_ema * 3)

    def on_bar(self, bar: Bar) -> Signal:
        if warming := self._collect(bar):
            return warming
        closes = [item.close for item in self.bars]
        fast = ema(closes[-self.config.slow_ema * 3 :], self.config.fast_ema)
        slow = ema(closes[-self.config.slow_ema * 3 :], self.config.slow_ema)
        separation_bps = (fast - slow) / slow * 10_000
        before = closes[-1 - self.config.momentum_bars]
        momentum_bps = (closes[-1] - before) / before * 10_000
        threshold = self.config.trend_threshold_bps
        regime = (Regime.BULLISH if separation_bps >= threshold and momentum_bps > 0 else
                  Regime.BEARISH if separation_bps <= -threshold and momentum_bps < 0 else Regime.FLAT)
        least, full = threshold / 10_000, max(threshold * 4.0, 1.0)
        return Signal(regime, min(1.0, abs(separation_bps) / full),
                      f"QQQ EMA separation {separation_bps:+.1f} bps; "
                      f"{self.config.momentum_bars}-bar momentum {momentum_bps:+.1f} bps", bar.start,
                      gauge=Gauge(separation_bps / 10_000, fast, slow, (-least, least), least, full / 10_000))


class MultiHorizonTrendStrategy(ClosesRule):
    """Causal trend agreement across three horizons; disagreement means cash."""

    def __init__(self, config: StrategyConfig) -> None:
        super().__init__(config, max(config.warmup_bars, config.trend_long_bars + 1))

    def on_bar(self, bar: Bar) -> Signal:
        if warming := self._collect(bar):
            return warming
        closes = [item.close for item in self.bars]
        horizons = (self.config.trend_short_bars, self.config.trend_medium_bars, self.config.trend_long_bars)
        returns_bps = [(closes[-1] / closes[-1 - horizon] - 1.0) * 10_000 for horizon in horizons]
        threshold = self.config.trend_threshold_bps
        regime = (Regime.BULLISH if all(value >= threshold for value in returns_bps) else
                  Regime.BEARISH if all(value <= -threshold for value in returns_bps) else Regime.FLAT)
        weakest = min(abs(value) for value in returns_bps)
        return Signal(regime, min(1.0, weakest / max(threshold * 4.0, 1.0)),
                      "QQQ multi-horizon returns " + "/".join(f"{value:+.1f}" for value in returns_bps) + " bps", bar.start)


class CostAwareTrendStrategy(ClosesRule):
    """Fixed three-horizon trend rule with an observed cost/noise hurdle.

    This hurdle tests past movement, not expected return or a probability of profit.
    The 1.5 noise multiplier is a frozen research choice, not a fitted optimum.
    """

    def __init__(self, config: StrategyConfig) -> None:
        super().__init__(config, max(config.warmup_bars, config.trend_long_bars + 1))

    def reset(self) -> None:
        super().reset()
        self._cadence: float | None = None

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
        if warming := self._collect(bar):
            return warming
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
        return Signal(regime, confidence, "Trend moves " + "/".join(f"{m:+.1f}" for m in moves) +
                      " bps; cost/noise hurdles " + "/".join(f"{t:.1f}" for t in hurdles) + " bps", bar.start)
