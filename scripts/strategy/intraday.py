from __future__ import annotations

from datetime import datetime
from functools import lru_cache

from grande_alpha.domain.market_calendar import regular_session_times
from grande_alpha.domain.market_models import Bar, Gauge, Regime, Signal
from grande_alpha.domain.policy import EASTERN

from .base import WAITS, StrategyConfig

# Minutes after midnight in New York.
OPEN = 9 * 60 + 30
HALF_HOUR = OPEN + 30
CLOSING_MINUTES = 30
LATER = "This rule only buys in the last half hour"


@lru_cache(maxsize=64)
def _close_minute(day) -> int:
    hours = regular_session_times(day)
    return hours[1].hour * 60 + hours[1].minute if hours else 0


def _minute(moment: datetime) -> int:
    local = moment.astimezone(EASTERN)
    return local.hour * 60 + local.minute


def _closing_window(bar: Bar) -> bool:
    close = _close_minute(bar.start.astimezone(EASTERN).date())
    return close - CLOSING_MINUTES <= _minute(bar.start) < close


def _direction(return_bps: float, threshold: float) -> Regime:
    return Regime.BULLISH if return_bps >= threshold else Regime.BEARISH if return_bps <= -threshold else Regime.FLAT


def full_move(threshold: float) -> float:
    """The basis points at which a move, or the distance from the range, has all the confidence."""
    return max(threshold * 4.0, 1.0)


def _move(return_bps: float, price: float, first: float, threshold: float, *, settled: bool = False) -> Gauge:
    least = threshold / 10_000
    return Gauge(return_bps / 10_000, price, first, (-least, least), least, full_move(threshold) / 10_000, settled=settled)


class CloseMomentumStrategy:
    """Trades only the closing window using the completed rest-of-day QQQ return."""

    def __init__(self, config: StrategyConfig) -> None:
        config.validate()
        self.config = config
        self.reset()

    def reset(self) -> None:
        self.waits = self.later = ""
        self.session_open: float | None = None

    def on_gap(self, since: datetime) -> None:
        """The opening price is known or missed for good; a later hole changes neither."""

    def warmup_minutes(self, step: int) -> int:
        return step

    def on_bar(self, bar: Bar) -> Signal:
        if _minute(bar.start) == OPEN:
            self.session_open = bar.open
        self.waits = "" if self.session_open is not None else f"Missed the opening price. {WAITS}"
        if self.waits:
            return Signal(Regime.FLAT, 0.0, self.waits, bar.start, ready=False)
        return_bps = (bar.close / self.session_open - 1.0) * 10_000
        self.later = "" if _closing_window(bar) else LATER
        if self.later:
            return Signal(Regime.FLAT, 0.0, f"Closing window inactive; rest-of-day return {return_bps:+.1f} bps", bar.start)
        threshold = self.config.close_momentum_bps
        return Signal(_direction(return_bps, threshold), min(1.0, abs(return_bps) / full_move(threshold)),
                      f"QQQ rest-of-day return {return_bps:+.1f} bps in closing window", bar.start,
                      gauge=_move(return_bps, bar.close, self.session_open, threshold))


class FirstHalfHourMomentumStrategy:
    """Use the completed first half-hour return to signal only in the last half-hour."""

    def __init__(self, config: StrategyConfig) -> None:
        config.validate()
        self.config = config
        self.reset()

    def reset(self) -> None:
        self.waits = self.later = ""
        self.session_date = None
        self.previous_close: float | None = None
        self.first_half_hour_close: float | None = None
        self.last_session_mark: float | None = None

    def new_session(self) -> None:
        """The last bar was the closing bar of the session before."""
        mark = self.last_session_mark
        self.reset()
        self.previous_close = mark

    def on_gap(self, since: datetime) -> None:
        if _minute(since) < HALF_HOUR:
            self.first_half_hour_close = None  # Until a later bar before 10:00 brings a newer price.

    def warmup_minutes(self, step: int) -> int:
        return 30 + step

    def on_bar(self, bar: Bar) -> Signal:
        day, minute = bar.start.astimezone(EASTERN).date(), _minute(bar.start)
        if self.session_date != day:
            if self.session_date is not None:
                self.new_session()
            self.session_date = day
        if OPEN <= minute < HALF_HOUR:
            self.first_half_hour_close = bar.close
        self.last_session_mark = bar.close
        self.waits = (f"No price from the last close. {WAITS}" if self.previous_close is None else
                      f"Missed the price at 10:00. {WAITS}" if minute >= HALF_HOUR and self.first_half_hour_close is None else "")
        if self.waits or minute < HALF_HOUR:
            return Signal(Regime.FLAT, 0.0, self.waits or "Waiting for the price at 10:00", bar.start, ready=False)
        return_bps = (self.first_half_hour_close / self.previous_close - 1.0) * 10_000
        self.later, threshold = "" if _closing_window(bar) else LATER, self.config.close_momentum_bps
        gauge = _move(return_bps, self.first_half_hour_close, self.previous_close, threshold, settled=True)
        if self.later:
            return Signal(Regime.FLAT, 0.0, f"Last-half-hour window inactive; first-half-hour return {return_bps:+.1f} bps", bar.start, gauge=gauge)
        regime = _direction(return_bps, threshold)
        return Signal(regime, 0.0 if regime is Regime.FLAT else min(1.0, abs(return_bps) / full_move(threshold)),
                      f"First-half-hour QQQ return {return_bps:+.1f} bps", bar.start, gauge=gauge)


class OpeningRangeBreakoutStrategy:
    """Causal breakout using only the completed opening range."""

    def __init__(self, config: StrategyConfig) -> None:
        config.validate()
        self.config = config
        self.cutoff = OPEN + config.opening_range_minutes
        self.reset()

    def reset(self) -> None:
        self.waits = ""
        self.range_high: float | None = None
        self.range_low: float | None = None

    def on_gap(self, since: datetime) -> None:
        if _minute(since) < self.cutoff:
            self.range_high = self.range_low = None

    def warmup_minutes(self, step: int) -> int:
        return self.config.opening_range_minutes + step

    def on_bar(self, bar: Bar) -> Signal:
        minute = _minute(bar.start)
        if minute == OPEN:
            self.range_high, self.range_low = bar.high, bar.low
        elif OPEN < minute < self.cutoff and self.range_high is not None:
            self.range_high, self.range_low = max(self.range_high, bar.high), min(self.range_low, bar.low)
        self.waits = f"Missed part of the opening range. {WAITS}" if minute >= OPEN and self.range_high is None else ""
        if self.range_high is None or minute < self.cutoff:
            return Signal(Regime.FLAT, 0.0, self.waits or "Building the opening range", bar.start, ready=False)
        if minute >= _close_minute(bar.start.astimezone(EASTERN).date()):
            return Signal(Regime.FLAT, 0.0, "The regular session is over", bar.start)
        buffer = self.config.breakout_buffer_bps / 10_000
        upper, lower = self.range_high * (1.0 + buffer), self.range_low * (1.0 - buffer)
        regime, distance_bps = Regime.FLAT, 0.0
        if bar.close > upper:
            regime, distance_bps = Regime.BULLISH, (bar.close / upper - 1.0) * 10_000
        elif bar.close < lower:
            regime, distance_bps = Regime.BEARISH, (lower / bar.close - 1.0) * 10_000
        full = full_move(self.config.breakout_buffer_bps)
        return Signal(regime, min(1.0, distance_bps / full),
                      f"QQQ opening range {self.range_low:.2f}-{self.range_high:.2f}; close {bar.close:.2f}", bar.start,
                      gauge=Gauge(bar.close, bar.close, None, (lower, upper), 0.0, full / 10_000, (self.range_low, self.range_high)))
