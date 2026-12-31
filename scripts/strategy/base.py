"""Common input, state lifetime and numeric constraints for streaming QQQ rules."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from types import MappingProxyType
from typing import NamedTuple, Protocol, runtime_checkable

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
    slope_minutes: int = 30
    slope_bps: float = 15.0
    average_bps: float = 15.0
    band_minutes: int = 20
    band_width: float = 2.0


class Setting(NamedTuple):
    """A setting of a rule in plain words, for every surface. A step is one completed bar.

    A percentage is kept in steps of 0.01%, as in every saved setup, and shown and typed in percent.
    """

    label: str
    help: str

    @property
    def percent(self) -> bool:
        return self.label.endswith("(%)")

    def shown(self, kept: float) -> float:
        return float(f"{kept / 100:.15g}") if self.percent else kept

    def kept(self, shown: float) -> float:
        return float(f"{shown * 100:.15g}") if self.percent else shown


_AGO = "Compares QQQ with its price this many steps ago"
SETTINGS = MappingProxyType({
    "lookback_minutes": Setting("Look back (minutes)", "Compares QQQ with its price this long ago"),
    "entry_bps": Setting("Smallest move to buy (%)", "Buys only after a move at least this large"),
    "warmup_bars": Setting("Steps before the first signal", "Reads this many steps of prices first"),
    "fast_ema": Setting("Fast average (steps)", "The average that follows QQQ closely"),
    "slow_ema": Setting("Slow average (steps)", "With the fast average above it, QQQ rises"),
    "momentum_bars": Setting("Latest move (steps)", "The move over these steps must point the same way"),
    "trend_threshold_bps": Setting("Smallest trend (%)", "A smaller one counts as no trend"),
    "trend_short_bars": Setting("Short trend (steps)", _AGO),
    "trend_medium_bars": Setting("Middle trend (steps)", _AGO),
    "trend_long_bars": Setting("Long trend (steps)", _AGO),
    "round_trip_cost_bps": Setting("Cost, buy and sell (%)", "A trend must be larger than this cost"),
    "close_momentum_bps": Setting("Smallest move (%)", "Holds a fund only while the move is at least this large"),
    "opening_range_minutes": Setting("Opening range (minutes)", "The range is the high and low of these first minutes"),
    "breakout_buffer_bps": Setting("Distance from the range (%)", "Holds a fund only while QQQ is this far outside the range"),
    "ensemble_min_votes": Setting("Votes needed", "So many rules must agree"),
    "slope_minutes": Setting("Look back (minutes)", "Compares QQQ with its price this long ago"),
    "slope_bps": Setting("Smallest move to buy (%)", "Buys only after a move at least this large"),
    "average_bps": Setting("Distance from the average (%)", "Buys only this far above or below the average of the day"),
    "band_minutes": Setting("Look back (minutes)", "The average and the band come from these last minutes"),
    "band_width": Setting("Width of the band (deviations)", "Buys only this far outside the usual swings"),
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
            "trend_medium_bars", "trend_long_bars", "opening_range_minutes", "ensemble_min_votes", "slope_minutes", "band_minutes",
        ))
        require_finite_fields(self, (
            "trend_threshold_bps", "close_momentum_bps", "breakout_buffer_bps", "round_trip_cost_bps", "entry_bps",
            "slope_bps", "average_bps", "band_width",
        ))
        used = STRATEGIES[self.strategy_name]
        short, medium, long = self.trend_short_bars, self.trend_medium_bars, self.trend_long_bars
        warmup = self.slow_ema + 2 if "slow_ema" in used.parameters else 1
        voters = len(used.components)
        for name, valid, need in (
            ("lookback_minutes", 31 <= self.lookback_minutes <= 120, "enter 31 to 120"),
            *((name, 10 <= getattr(self, name) <= 120, "enter 10 to 120") for name in ("slope_minutes", "band_minutes")),
            *((name, 0 < getattr(self, name) <= 10_000, "enter more than 0, up to 100") for name in ("entry_bps", "slope_bps", "average_bps")),
            ("band_width", 0 < self.band_width <= 10, "enter more than 0, up to 10"),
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
                raise ValueError(f"{SETTINGS[name].label}: {need}")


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
