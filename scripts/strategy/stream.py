"""Adapt regular-session observations to the same signal rules used by replay."""

from __future__ import annotations

import math
from datetime import datetime, timedelta

from grande_alpha.domain.market_calendar import regular_session_times
from grande_alpha.domain.market_models import Bar, Regime, Signal
from grande_alpha.domain.policy import session_bounds

from .base import BarBuilder, SignalStrategy, WindowStrategy, reset_intraday_strategy
from .registry import StrategyProfile, build_strategy

REGIMES = {Regime.BULLISH: "bull", Regime.BEARISH: "bear", Regime.FLAT: "neutral"}
FUNDS = {"bull": "TQQQ", "bear": "SQQQ"}


def market_direction(signal: Signal | None) -> tuple[str, float]:
    if signal is None or not signal.ready:
        return "unavailable", 0.0
    return REGIMES[signal.regime], signal.confidence if signal.can_enter else 0.0


def start_session(rule: SignalStrategy, last: datetime, current: datetime, step: timedelta) -> None:
    """Carry a closing mark only from the preceding scheduled session's last bar."""
    opened, _ = session_bounds(current, "regular_hours")
    _, closed = session_bounds(last, "regular_hours")
    previous = opened.date() - timedelta(days=1)
    while regular_session_times(previous) is None:
        previous -= timedelta(days=1)
    if last + step == closed and closed.date() == previous:
        reset_intraday_strategy(rule)
    else:
        rule.reset()


class QuoteStream:
    """One private accumulator per session. No synthetic bar on a missing minute.

    Quote rules receive each distinct mid. Bar rules see the completed bucket
    only when the next bucket starts. available_at is never the opening time.
    """

    def __init__(self, profile: StrategyProfile):
        self.profile = profile
        self.rule = build_strategy(profile.config)
        self.step = timedelta(seconds=profile.interval_seconds)
        self.builder = BarBuilder(seconds=profile.interval_seconds) if self.step else None
        self.window_rule = self.rule if not self.step and isinstance(self.rule, WindowStrategy) else None
        self.last_at: datetime | None = None
        self.available_at: datetime | None = None
        self.signal: Signal | None = None
        self._open: datetime | None = None
        self._close: datetime | None = None

    def _session(self, at: datetime) -> bool:
        if self._open is not None and self._open <= at < self._close:
            return True
        opened, closed = session_bounds(at, "regular_hours")
        if not opened <= at < closed:
            return False
        if self._close is not None:
            final = self.builder.finish() if self.builder else None
            if final:
                self.rule.on_bar(final)
                start_session(self.rule, final.start, at, self.step)
            else:
                self.rule.reset()
            self.signal = self.available_at = None
        self._open, self._close = opened, closed
        return True

    def observe(self, at: datetime, mid: float) -> Signal | None:
        if at.utcoffset() is None or not math.isfinite(mid) or mid <= 0:
            raise ValueError("QQQ observations need a time zone and a positive finite mid")
        if self.last_at is not None:
            if at < self.last_at:
                return None
            if at == self.last_at:
                return self.signal
        if not self._session(at):
            return None
        self.last_at = at
        if self.builder is None:
            completed = Bar("QQQ", at, mid, mid, mid, mid, 1)
        else:
            completed = self.builder.observe(at, mid)
            if completed is None:
                return self.signal
            if at >= completed.start + 2 * self.step:
                self.rule.reset()
                self.signal = self.available_at = None
                return None
        self.signal = self.rule.on_bar(completed)
        self.available_at = completed.start + self.step
        return self.signal
