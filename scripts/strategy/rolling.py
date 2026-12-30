"""Time-based momentum, sampled on quotes or on historical closes."""

from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta

from grande_alpha.domain.market_models import Bar, Gauge, Quote, Regime, Signal

from .base import MAX_GAP, MAX_SAMPLES, MIN_SAMPLES, MIN_SPAN, StrategyConfig

FULL_MOVE = .005  # A move of this size has all the confidence.


def momentum_signal(config: StrategyConfig, first: float, last: float, at: datetime, since: datetime | None = None) -> Signal:
    """A smaller move may keep an existing fund, but cannot open or add to it."""
    change = last / first - 1
    direction = Regime.BULLISH if change > 0 else Regime.BEARISH if change < 0 else Regime.FLAT
    least = config.entry_bps / 10_000
    strong = abs(change) >= least
    confidence = min(1.0, abs(change) / FULL_MOVE) if strong else 0.0
    return Signal(direction, confidence, f"Rolling QQQ return {change * 10_000:+.1f} bps",
                  at, can_enter=strong, gauge=Gauge(change, last, first, (0.0, 0.0), least, FULL_MOVE, since=since))


class RollingMomentumStrategy:
    """Use the oldest observation still inside the lookback, with a 30 minute minimum."""

    waits = ""

    def __init__(self, config: StrategyConfig) -> None:
        config.validate()
        self.config = config
        self.window = timedelta(minutes=config.lookback_minutes)
        self.samples: deque[tuple[datetime, float]] = deque(maxlen=MAX_SAMPLES)

    def reset(self) -> None:
        self.samples.clear()

    def on_gap(self, since: datetime) -> None:
        self.reset()

    def warmup_minutes(self, step: int) -> int:
        return int(MIN_SPAN.total_seconds() // 60)

    def on_window(self, points: deque[tuple[datetime, float]], quote: Quote, at: datetime) -> Signal:
        """Reuse the risk window, including after restart. For a wide quote the
        last valid mark is clipped to the new bid and ask, and buying is blocked.
        """
        for index, (stamp, first) in enumerate(points):
            if at - stamp <= self.window:
                price = min(quote.ask, max(quote.bid, points[-1][1]))
                return self._evaluate(at, stamp, points[-1][0], len(points) - index, first, price)
        return Signal(Regime.FLAT, 0, "Waiting for QQQ history", at, ready=False)

    def _evaluate(self, at, start, end, count, first, price) -> Signal:
        if count < MIN_SAMPLES or end - start < MIN_SPAN:
            return Signal(Regime.FLAT, 0, "Waiting for 30 minutes of QQQ history", at, ready=False)
        return momentum_signal(self.config, first, price, at, start)

    def on_bar(self, bar: Bar) -> Signal:
        at = bar.start
        if self.samples:
            delta = at - self.samples[-1][0]
            if delta <= timedelta(0):
                raise ValueError("Momentum samples must be strictly chronological")
            if delta > MAX_GAP:
                self.reset()
        while self.samples and at - self.samples[0][0] > self.window:
            self.samples.popleft()
        self.samples.append((at, bar.close))
        first_at, first = self.samples[0]
        return self._evaluate(at, first_at, at, len(self.samples), first, bar.close)
