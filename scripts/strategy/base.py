"""Common input, state lifetime and numeric constraints for streaming QQQ rules."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from types import MappingProxyType
from typing import Protocol, runtime_checkable

from grande_alpha.configuration.value_checks import require_finite_fields, require_integer_fields
from grande_alpha.domain.market_models import Bar, Quote, Signal

# Shared quote coverage constraints, independent of the selected formula.
RISK_WINDOW = timedelta(hours=2)
MAX_GAP = timedelta(minutes=15)
MIN_SPAN = timedelta(minutes=30)
MIN_SAMPLES = 6
MAX_SAMPLES = int(RISK_WINDOW.total_seconds()) * 4 + 1  # 250 ms polling
WAITS = "This rule waits for the next trading day"


class BarBuilder:
    """Bars of QQQ in constant space. A later bucket closes the previous one."""

    def __init__(self, seconds: int) -> None:
        if type(seconds) is not int or seconds <= 0:
            raise ValueError("Bar seconds must be a positive integer")
        self.seconds = seconds
        self._bucket: datetime | None = None
        self._last: datetime | None = None
        self._samples = 0
        self._open = self._high = self._low = self._close = 0.0

    def observe(self, timestamp: datetime, mid: float) -> Bar | None:
        if self._last is not None and timestamp < self._last:
            return None
        self._last = timestamp
        epoch = int(timestamp.timestamp())
        bucket = datetime.fromtimestamp(epoch - epoch % self.seconds, tz=timestamp.tzinfo)
        completed = None
        if self._bucket != bucket:
            completed = self.finish()
            self._open = self._high = self._low = mid
            self._samples = 0
            self._bucket = bucket
        self._high = max(self._high, mid)
        self._low = min(self._low, mid)
        self._close = mid
        self._samples += 1
        return completed

    def finish(self) -> Bar | None:
        if self._bucket is None:
            return None
        result = Bar("QQQ", self._bucket, self._open, self._high,
                     self._low, self._close, self._samples)
        self._bucket = None
        return result


DEFAULT_COST_BPS = 15.0  # What the comparison charges: 5 for the spread, and 5 of slippage each way


@dataclass(frozen=True, slots=True, kw_only=True)
class StrategyParameters:
    """One set of parameter defaults for stored experiments and signal builders."""

    strategy_name: str = "ema_momentum"
    warmup_bars: int = 24
    fast_ema: int = 8
    slow_ema: int = 21
    trend_threshold_bps: float = 4.0
    momentum_bars: int = 3
    trend_short_bars: int = 3
    trend_medium_bars: int = 12
    trend_long_bars: int = 36
    close_momentum_bps: float = 15.0
    opening_range_minutes: int = 30
    breakout_buffer_bps: float = 3.0
    ensemble_min_votes: int = 2
    lookback_minutes: int = 120
    entry_bps: float = 30.0


# The settings of the rules in plain words, for every surface. A step is one completed bar; 100 times 0.01% is 1%.
SETTINGS = MappingProxyType({
    "lookback_minutes": "Look back (minutes)",
    "entry_bps": "Smallest move to buy (0.01%)",
    "warmup_bars": "Steps before the first signal",
    "fast_ema": "Fast average (steps)",
    "slow_ema": "Slow average (steps)",
    "momentum_bars": "Latest move (steps)",
    "trend_threshold_bps": "Smallest trend (0.01%)",
    "trend_short_bars": "Short trend (steps)",
    "trend_medium_bars": "Middle trend (steps)",
    "trend_long_bars": "Long trend (steps)",
    "round_trip_cost_bps": "Cost, buy and sell (0.01%)",
    "close_momentum_bps": "Smallest move (0.01%)",
    "opening_range_minutes": "Opening range (minutes)",
    "breakout_buffer_bps": "Distance from the range (0.01%)",
    "ensemble_min_votes": "Votes needed",
})


@dataclass(frozen=True, slots=True, kw_only=True)
class StrategyConfig(StrategyParameters):
    round_trip_cost_bps: float = DEFAULT_COST_BPS

    def validate(self) -> None:
        from .registry import STRATEGIES

        if not isinstance(self.strategy_name, str) or self.strategy_name not in STRATEGIES:
            raise ValueError(f"Unknown strategy: {self.strategy_name}")
        require_integer_fields(self, (
            "warmup_bars", "fast_ema", "slow_ema", "momentum_bars", "lookback_minutes", "trend_short_bars",
            "trend_medium_bars", "trend_long_bars", "opening_range_minutes", "ensemble_min_votes",
        ))
        require_finite_fields(self, (
            "trend_threshold_bps", "close_momentum_bps", "breakout_buffer_bps", "round_trip_cost_bps", "entry_bps",
        ))
        used = STRATEGIES[self.strategy_name]
        short, medium, long = self.trend_short_bars, self.trend_medium_bars, self.trend_long_bars
        warmup = self.slow_ema + 2 if "slow_ema" in used.parameters else 1
        voters = len(used.components)
        for name, valid, need in (
            ("lookback_minutes", 31 <= self.lookback_minutes <= 120, "enter 31 to 120"),
            ("entry_bps", 0 < self.entry_bps <= 10_000, "enter more than 0, up to 10000"),
            *((name, getattr(self, name) <= 4096, "enter at most 4096")
              for name in ("warmup_bars", "momentum_bars", "trend_long_bars", "slow_ema")),
            ("round_trip_cost_bps", self.round_trip_cost_bps >= 0, "enter 0 or more"),
            ("slow_ema", self.slow_ema >= 2, "enter at least 2"),
            ("fast_ema", 1 <= self.fast_ema < self.slow_ema, "enter at least 1 and less than the slow average"),
            ("momentum_bars", self.momentum_bars >= 1, "enter at least 1"),
            ("warmup_bars", self.warmup_bars >= warmup, f"enter at least {warmup}"),
            ("trend_threshold_bps", self.trend_threshold_bps > 0, "enter more than 0"),
            ("trend_short_bars", short > 0, "enter at least 1"),
            ("trend_medium_bars", short < medium, "enter more than the short trend"),
            ("trend_long_bars", medium < long, "enter more than the middle trend"),
            ("close_momentum_bps", self.close_momentum_bps > 0, "enter more than 0"),
            ("breakout_buffer_bps", self.breakout_buffer_bps >= 0, "enter 0 or more"),
            ("opening_range_minutes", 5 <= self.opening_range_minutes <= 120, "enter 5 to 120"),
            ("ensemble_min_votes", not voters or 1 <= self.ensemble_min_votes <= voters, f"enter 1 to {voters}"),
        ):
            if not valid:
                raise ValueError(f"{SETTINGS[name]}: {need}")


class SignalStrategy(Protocol):
    """One rule. Its state lasts for one session, and it never sees a bar that is not complete."""

    waits: str  # Why the rule cannot act today any more, in plain words. Empty while it still can.

    def on_bar(self, bar: Bar) -> Signal: ...

    def on_gap(self, since: datetime) -> None:
        """Bars from `since` on are missing in this session. Drop only what they were needed for."""

    def reset(self) -> None: ...

    def warmup_minutes(self, step: int) -> int:
        """Minutes from the open to the first signal, with bars of `step` minutes."""


@runtime_checkable
class WindowStrategy(Protocol):
    """Optional quote adapter to reuse the broker's bounded risk history."""

    def on_window(self, points: deque[tuple[datetime, float]], quote: Quote, at: datetime) -> Signal: ...


def reset_intraday_strategy(strategy: SignalStrategy) -> None:
    """A rule may carry explicit cross-session inputs such as a prior close."""
    getattr(strategy, "new_session", strategy.reset)()
