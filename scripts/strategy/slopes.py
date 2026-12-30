"""Rules on the closes of one-minute bars: how fast QQQ moves, whether it gets faster, and how far it is from an average.

They decide exactly as in the test on ten years of prices (docs/historical/SLOPES_AND_AVERAGES_2026-12-30.md). Only what is equal but for
the rounding of the computer counts as equal here.
"""

from __future__ import annotations

import math
from datetime import datetime

from grande_alpha.domain.market_models import Bar, Gauge, Regime, Signal
from grande_alpha.domain.policy import session_bounds

from .base import MIN_SPAN, WAITS, StrategyConfig
from .trends import ClosesRule

START = int(MIN_SPAN.total_seconds() // 60)  # A longer look back begins with this many minutes and grows from there.
SURE = .6  # The confidence of the smallest move that may buy. From there it grows evenly.
ROUNDING = 1e-12  # The computer's own error, as a share of the price. The smallest real difference is a thousand times as large.
MISSING = 15  # With more missing minutes in a day its average is another one.


def _sign(value: float) -> int:
    return 0 if abs(value) < ROUNDING else 1 if value > 0 else -1


def _minute(moment: datetime) -> float:
    return moment.timestamp() / 60


def _signal(bar: Bar, size: float, direction: int, least: float, reason: str, first: float | None, since: datetime, **more) -> Signal:
    """Buys from the smallest move on, and keeps a fund for as long as the direction stays."""
    strong = direction != 0 and abs(size) >= least
    return Signal({1: Regime.BULLISH, 0: Regime.FLAT, -1: Regime.BEARISH}[direction], min(1.0, SURE * (abs(size) / least)) if strong else 0.0,
                  reason, bar.start, can_enter=strong,
                  gauge=Gauge(size, bar.close, first, (0.0, 0.0), least, least / SURE, since=since, **more))


class SpeedStrategy(ClosesRule):
    """The slope of a straight line through the closes, as the move that it makes in this time: the first derivative."""

    def __init__(self, config: StrategyConfig) -> None:
        super().__init__(config, min(config.slope_minutes, START), config.slope_minutes)
        self.least = config.slope_bps / 10_000

    def _fit(self) -> tuple[list[float], float, float]:
        """The minutes from the middle of the time, the slope there, and the average price."""
        at = [_minute(bar.start) for bar in self.bars]
        middle, price = sum(at) / len(at), sum(bar.close for bar in self.bars) / len(at)
        offsets = [value - middle for value in at]
        slope = sum(x * (bar.close - price) for x, bar in zip(offsets, self.bars, strict=True)) / sum(x * x for x in offsets)
        return offsets, slope, price

    def on_bar(self, bar: Bar) -> Signal:
        if warming := self._collect(bar):
            return warming
        offsets, slope, price = self._fit()
        begins, ends = offsets[0] - 1, offsets[-1]  # A close belongs to the end of its minute, so the line begins one minute before the first.
        speed = slope * (ends - begins) / price
        return self._judge(bar, offsets, slope, price, speed, begins, ends)

    def _judge(self, bar, offsets, slope, price, speed, begins, ends) -> Signal:
        return _signal(bar, speed, _sign(speed), self.least, f"QQQ slope {speed * 10_000:+.1f} bps in {len(offsets)} minutes",
                       None, self.bars[0].start, line=(price + slope * begins, price + slope * ends))


class SpeedingUpStrategy(SpeedStrategy):
    """Speed, but only while a curve through the closes bends the same way: the second derivative."""

    def _judge(self, bar, offsets, slope, price, speed, begins, ends) -> Signal:
        count, square, cube = len(offsets), sum(x * x for x in offsets), sum(x ** 3 for x in offsets)

        def bow(x: float) -> float:
            """What a bend adds to the straight line, so that it changes neither its slope nor its height."""
            return x * x - square / count - cube / square * x

        bows = [bow(x) for x in offsets]
        bend = sum(value * item.close for value, item in zip(bows, self.bars, strict=True)) / sum(value * value for value in bows)
        faster = bend * (count / 2) ** 2 / price
        direction = _sign(speed) if _sign(speed) == _sign(faster) else 0
        return _signal(bar, speed, direction, self.least, f"QQQ slope {speed * 10_000:+.1f} bps in {count} minutes; bend {faster * 10_000:+.1f} bps",
                       None, self.bars[0].start, second=faster,
                       line=tuple(price + slope * x + bend * bow(x) for x in (begins + (ends - begins) * i / 8 for i in range(9))))


class ReturnToAverageStrategy(ClosesRule):
    """Buys against the move: how many standard deviations the price is from the average of the closes, until it is back there."""

    def __init__(self, config: StrategyConfig) -> None:
        super().__init__(config, min(config.band_minutes, START), config.band_minutes)

    def on_bar(self, bar: Bar) -> Signal:
        if warming := self._collect(bar):
            return warming
        closes = [item.close for item in self.bars]
        average = sum(closes) / len(closes)
        spread = math.sqrt(sum((close - average) ** 2 for close in closes) / len(closes))
        size = (average - bar.close) / spread if spread / average >= ROUNDING else 0.0
        return _signal(bar, size, _sign((average - bar.close) / average), self.config.band_width,
                       f"QQQ is {-size:+.1f} deviations from its average of {len(closes)} minutes", average, self.bars[0].start, unit=-spread / average)


class DayAverageStrategy:
    """How far the price is from the average of all closes since the opening."""

    def __init__(self, config: StrategyConfig) -> None:
        config.validate()
        self.least = config.average_bps / 10_000
        self.reset()

    def reset(self) -> None:
        self.waits = ""
        self.total, self.count = 0.0, 0
        self.opened: datetime | None = None

    def on_gap(self, since: datetime) -> None:
        """The average of the minutes that were seen stays. How many are missing is counted with every bar."""

    def warmup_minutes(self, step: int) -> int:
        return step

    def on_bar(self, bar: Bar) -> Signal:
        self.opened = self.opened or session_bounds(bar.start, "regular_hours")[0]
        self.total, self.count = self.total + bar.close, self.count + 1
        if _minute(bar.start) + 1 - _minute(self.opened) - self.count > MISSING:
            self.waits = f"Missed too much of the day. {WAITS}"
            return Signal(Regime.FLAT, 0.0, self.waits, bar.start, ready=False)
        average = self.total / self.count
        size = bar.close / average - 1
        return _signal(bar, size, _sign(size), self.least, f"QQQ {size * 10_000:+.1f} bps from its average of the day", average, self.opened)
