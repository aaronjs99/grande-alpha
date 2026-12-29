"""Adapt regular-session observations to the same signal rules used by replay."""

from __future__ import annotations

import math
from datetime import datetime, timedelta

from grande_alpha.domain.market_calendar import regular_session_times
from grande_alpha.domain.market_models import Bar, Regime, Signal
from grande_alpha.domain.policy import EASTERN, session_bounds

from .base import BarBuilder, SignalStrategy, WindowStrategy, reset_intraday_strategy
from .registry import StrategyProfile, build_strategy

REGIMES = {Regime.BULLISH: "bull", Regime.BEARISH: "bear", Regime.FLAT: "neutral"}
FUNDS = {"bull": "TQQQ", "bear": "SQQQ"}


def market_direction(signal: Signal | None) -> tuple[str, float]:
    if signal is None or not signal.ready:
        return "unavailable", 0.0
    strong = signal.can_enter and signal.regime is not Regime.FLAT
    return REGIMES[signal.regime], signal.confidence if strong else 0.0


def previous_close(at: datetime) -> datetime:
    """The scheduled close of the session before the day of `at`."""
    day = session_bounds(at, "regular_hours")[0].date() - timedelta(days=1)
    while (hours := regular_session_times(day)) is None:
        day -= timedelta(days=1)
    return datetime.combine(day, hours[1], EASTERN)


def start_session(rule: SignalStrategy, last: datetime, current: datetime, step: timedelta) -> None:
    """Carry a closing mark only from the preceding scheduled session's last bar."""
    if last + step == previous_close(current):
        reset_intraday_strategy(rule)
    else:
        rule.reset()


class QuoteStream:
    """One private accumulator per session. No synthetic bar on a missing minute.

    Quote rules receive each distinct mid. Bar rules see the completed bucket only when the next bucket starts.
    A price older than one and a half bars is no price: it enters no bar, no signal rests on it, and the rule is told of a
    hole. One and a half, because a slow account can take a little more than a bar from one check to the next. For its sake
    a single wide quote between two good ones also counts as one that was seen: it must not cost the rule its day.
    """

    def __init__(self, profile: StrategyProfile):
        self.profile = profile
        self.rule = build_strategy(profile.config)
        self.step = timedelta(seconds=profile.interval_seconds)
        self.builder = BarBuilder(profile.interval_seconds) if self.step else None
        self.window_rule = self.rule if not self.step and isinstance(self.rule, WindowStrategy) else None
        self.oldest = 1.5 * self.step
        self.last_at: datetime | None = None
        self.priced_at: datetime | None = None  # The time of the last price in a bar.
        self.hole_from: datetime | None = None  # The last good price, or a single wide quote after it.
        self.signal: Signal | None = None
        self.signal_priced_at: datetime | None = None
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
            if final and self._close - self.priced_at <= self.oldest:
                self.rule.on_bar(final)
                start_session(self.rule, final.start, at, self.step)
            else:
                self.rule.reset()
            self.signal = None
        self._open, self._close, self.hole_from = opened, closed, at
        return True

    def observe(self, at: datetime, mid: float, priced_at: datetime | None = None) -> Signal | None:
        """Take the price of the quote of `at`. `priced_at` is the time of the last good price, if that quote was too wide."""
        priced_at = priced_at or at
        if at.utcoffset() is None or not math.isfinite(mid) or mid <= 0:
            raise ValueError("QQQ observations need a time zone and a positive finite mid")
        if self.last_at is not None and at < self.last_at or not self._session(at):
            return None
        if at == self.last_at:
            return self.standing(at)
        last_at, self.last_at = self.last_at, at
        if self.builder is None:
            self.signal, self.signal_priced_at = self.rule.on_bar(Bar("QQQ", at, mid, mid, mid, mid, 1)), at
            return self.signal
        if at - min(priced_at, self.hole_from) > self.oldest and (cut := self.builder.finish()):
            # The last bar before the hole may have stopped half way. Only its opening price is sure.
            self.rule.on_bar(cut)
            self.rule.on_gap(cut.start)
        if at - priced_at > self.oldest:
            return None
        self.hole_from = at if priced_at in (at, last_at) else priced_at
        if completed := self.builder.observe(at, mid):
            self.signal, self.signal_priced_at = self.rule.on_bar(completed), self.priced_at
        self.priced_at = priced_at
        return self.standing(at)

    def standing(self, at: datetime) -> Signal | None:
        """The last completed bar's signal, until its last good price is too old."""
        if self.signal is None or not self._open <= at < self._close or at - self.signal_priced_at > self.oldest:
            return None
        return self.signal

    def waits(self, at: datetime) -> str:
        """Why the rule cannot act any more in the session of `at`, in plain words."""
        return self.rule.waits if self._open is not None and self._open <= at < self._close else ""
