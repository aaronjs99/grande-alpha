from __future__ import annotations

from functools import lru_cache

from grande_alpha.domain.clock import utc_now
from grande_alpha.domain.market_calendar import regular_session_times
from grande_alpha.domain.market_models import Bar, Regime, Signal
from grande_alpha.domain.policy import EASTERN

from .base import StrategyConfig


@lru_cache(maxsize=64)
def _close_minute(day) -> int:
    hours = regular_session_times(day)
    return hours[1].hour * 60 + hours[1].minute if hours else 0


class CloseMomentumStrategy:
    """Trades only the closing window using the completed rest-of-day QQQ return."""

    def __init__(self, config: StrategyConfig) -> None:
        config.validate()
        self.config = config
        self.session_date = None
        self.session_open: float | None = None
        self.last_signal = Signal(Regime.FLAT, 0.0, "Waiting for closing window")

    def on_bar(self, bar: Bar) -> Signal:
        local = bar.start.astimezone(EASTERN)
        if self.session_date != local.date():
            self.session_date = local.date()
            self.session_open = bar.open if (local.hour, local.minute) == (9, 30) else None
        if self.session_open is None:
            self.last_signal = Signal(Regime.FLAT, 0, "Session open unavailable", bar.start, ready=False)
            return self.last_signal
        minute = local.hour * 60 + local.minute
        close = _close_minute(local.date())
        if not close - 30 <= minute < close:
            regime = Regime.FLAT
            return_bps = (bar.close / self.session_open - 1.0) * 10_000
            reason = f"Closing window inactive; rest-of-day return {return_bps:+.1f} bps"
            confidence = 0.0
        else:
            return_bps = (bar.close / self.session_open - 1.0) * 10_000
            threshold = self.config.close_momentum_bps
            if return_bps >= threshold:
                regime = Regime.BULLISH
            elif return_bps <= -threshold:
                regime = Regime.BEARISH
            else:
                regime = Regime.FLAT
            confidence = min(1.0, abs(return_bps) / max(threshold * 4.0, 1.0))
            reason = f"QQQ rest-of-day return {return_bps:+.1f} bps in closing window"
        self.last_signal = Signal(regime, confidence, reason, timestamp=bar.start)
        return self.last_signal

    def reset(self) -> None:
        self.session_date = None
        self.session_open = None
        self.last_signal = Signal(Regime.FLAT, 0.0, "Strategy reset", timestamp=utc_now())


class FirstHalfHourMomentumStrategy:
    """Use the completed first half-hour return to signal only in the last half-hour."""

    def __init__(self, config: StrategyConfig) -> None:
        config.validate()
        self.config = config
        self.session_date = None
        self.previous_close: float | None = None
        self.first_half_hour_close: float | None = None
        self.last_session_mark: float | None = None
        self.last_signal = Signal(Regime.FLAT, 0.0, "Waiting for first-half-hour evidence")

    def on_bar(self, bar: Bar) -> Signal:
        local = bar.start.astimezone(EASTERN)
        if self.session_date != local.date():
            if self.session_date is not None:
                self.previous_close = self.last_session_mark
            self.session_date = local.date()
            self.first_half_hour_close = None
        minute = local.hour * 60 + local.minute
        if 9 * 60 + 30 <= minute < 10 * 60:
            self.first_half_hour_close = bar.close
        self.last_session_mark = bar.close

        close = _close_minute(local.date())
        active = close - 30 <= minute < close
        if self.previous_close is None or self.first_half_hour_close is None:
            regime, confidence = Regime.FLAT, 0.0
            reason = "Prior close or completed first half-hour is unavailable"
        else:
            return_bps = (self.first_half_hour_close / self.previous_close - 1.0) * 10_000
            threshold = self.config.close_momentum_bps
            if not active:
                regime, confidence = Regime.FLAT, 0.0
                reason = f"Last-half-hour window inactive; first-half-hour return {return_bps:+.1f} bps"
            elif return_bps >= threshold:
                regime = Regime.BULLISH
                confidence = min(1.0, abs(return_bps) / max(threshold * 4.0, 1.0))
                reason = f"First-half-hour QQQ return {return_bps:+.1f} bps predicts closing direction"
            elif return_bps <= -threshold:
                regime = Regime.BEARISH
                confidence = min(1.0, abs(return_bps) / max(threshold * 4.0, 1.0))
                reason = f"First-half-hour QQQ return {return_bps:+.1f} bps predicts closing direction"
            else:
                regime, confidence = Regime.FLAT, 0.0
                reason = f"First-half-hour QQQ return {return_bps:+.1f} bps is below threshold"
        self.last_signal = Signal(regime, confidence, reason, timestamp=bar.start,
                                  ready=self.previous_close is not None and self.first_half_hour_close is not None)
        return self.last_signal

    def new_session(self) -> None:
        # The first new bar rolls the last mark into previous_close.
        pass

    def reset(self) -> None:
        self.session_date = None
        self.previous_close = None
        self.first_half_hour_close = None
        self.last_session_mark = None
        self.last_signal = Signal(Regime.FLAT, 0.0, "Strategy reset", timestamp=utc_now())


class OpeningRangeBreakoutStrategy:
    """Causal breakout using only the completed opening range."""

    def __init__(self, config: StrategyConfig) -> None:
        config.validate()
        self.config = config
        self.session_date = None
        self.range_high: float | None = None
        self.range_low: float | None = None
        self.last_signal = Signal(Regime.FLAT, 0.0, "Building opening range")

    def on_bar(self, bar: Bar) -> Signal:
        local = bar.start.astimezone(EASTERN)
        if self.session_date != local.date():
            self.session_date = local.date()
            self.range_high = None
            self.range_low = None
        minute = local.hour * 60 + local.minute
        open_minute = 9 * 60 + 30
        cutoff = open_minute + self.config.opening_range_minutes
        if minute == open_minute or (open_minute < minute < cutoff and self.range_high is not None):
            self.range_high = bar.high if self.range_high is None else max(self.range_high, bar.high)
            self.range_low = bar.low if self.range_low is None else min(self.range_low, bar.low)
            regime, confidence, reason = Regime.FLAT, 0.0, "Building completed-bar opening range"
        elif self.range_high is None or self.range_low is None or minute >= _close_minute(local.date()):
            regime, confidence, reason = Regime.FLAT, 0.0, "Opening range unavailable"
        else:
            buffer = self.config.breakout_buffer_bps / 10_000
            upper = self.range_high * (1.0 + buffer)
            lower = self.range_low * (1.0 - buffer)
            if bar.close > upper:
                regime = Regime.BULLISH
                distance_bps = (bar.close / upper - 1.0) * 10_000
            elif bar.close < lower:
                regime = Regime.BEARISH
                distance_bps = (lower / bar.close - 1.0) * 10_000
            else:
                regime = Regime.FLAT
                distance_bps = 0.0
            confidence = min(1.0, distance_bps / max(self.config.breakout_buffer_bps * 4.0, 1.0))
            reason = f"QQQ opening range {self.range_low:.2f}-{self.range_high:.2f}; close {bar.close:.2f}"
        self.last_signal = Signal(regime, confidence, reason, timestamp=bar.start, ready=self.range_high is not None)
        return self.last_signal

    def reset(self) -> None:
        self.session_date = None
        self.range_high = None
        self.range_low = None
        self.last_signal = Signal(Regime.FLAT, 0.0, "Strategy reset", timestamp=utc_now())
