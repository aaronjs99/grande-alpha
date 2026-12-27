"""Common input, state lifetime and numeric constraints for streaming QQQ rules."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol, runtime_checkable

from grande_alpha.configuration.value_checks import require_finite_fields, require_integer_fields
from grande_alpha.domain.market_models import Bar, Quote, Signal

# Shared quote coverage constraints, independent of the selected formula.
RISK_WINDOW = timedelta(hours=2)
MAX_GAP = timedelta(minutes=15)
MIN_SPAN = timedelta(minutes=30)
MIN_SAMPLES = 6
MAX_SAMPLES = int(RISK_WINDOW.total_seconds()) * 4 + 1  # 250 ms polling


class BarBuilder:
    """Aggregate in constant space. A later bucket closes the previous one."""

    def __init__(self, symbol: str = "QQQ", seconds: int = 60) -> None:
        if type(seconds) is not int or seconds <= 0:
            raise ValueError("Bar seconds must be a positive integer")
        self.symbol = symbol
        self.seconds = seconds
        self._bucket: datetime | None = None
        self._last: datetime | None = None
        self._samples = 0
        self._open = self._high = self._low = self._close = 0.0

    def update(self, quote: Quote) -> Bar | None:
        if quote.symbol != self.symbol:
            return None
        return self.observe(quote.timestamp, quote.mid)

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
        result = Bar(self.symbol, self._bucket, self._open, self._high,
                     self._low, self._close, self._samples)
        self._bucket = None
        return result


DEFAULT_COST_BPS = 10.0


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
        if not 31 <= self.lookback_minutes <= 120 or not 0 < self.entry_bps <= 10_000:
            raise ValueError("Use 31 to 120 minutes and a positive entry threshold up to 10000 bps")
        if max(self.warmup_bars, self.momentum_bars, self.trend_long_bars, self.slow_ema) > 4096:
            raise ValueError("Indicator windows cannot exceed 4096 bars")
        if self.round_trip_cost_bps < 0:
            raise ValueError("The round-trip cost floor must be finite and nonnegative")
        if self.fast_ema < 1 or self.slow_ema < 2 or self.fast_ema >= self.slow_ema:
            raise ValueError("Fast EMA must be positive and smaller than slow EMA")
        if self.momentum_bars < 1 or self.warmup_bars < 1 or (
            "slow_ema" in STRATEGIES[self.strategy_name].parameters and self.warmup_bars < self.slow_ema + 2
        ):
            raise ValueError("Warm-up must be at least slow EMA + 2; momentum must be positive")
        if self.trend_threshold_bps <= 0:
            raise ValueError("Trend threshold must be positive")
        horizons = (self.trend_short_bars, self.trend_medium_bars, self.trend_long_bars)
        if not (0 < horizons[0] < horizons[1] < horizons[2]):
            raise ValueError("Trend horizons must be positive and strictly increasing")
        if self.close_momentum_bps <= 0 or self.breakout_buffer_bps < 0:
            raise ValueError("Momentum threshold must be positive and breakout buffer nonnegative")
        if not 5 <= self.opening_range_minutes <= 120:
            raise ValueError("Opening range must be between 5 and 120 minutes")
        size = len(STRATEGIES[self.strategy_name].components)
        if "ensemble_min_votes" in STRATEGIES[self.strategy_name].parameters and not 1 <= self.ensemble_min_votes <= size:
            raise ValueError(f"Ensemble vote threshold must be between 1 and {size}")


class SignalStrategy(Protocol):
    last_signal: Signal

    def on_bar(self, bar: Bar) -> Signal: ...

    def reset(self) -> None: ...


@runtime_checkable
class WindowStrategy(Protocol):
    """Optional quote adapter to reuse the broker's bounded risk history."""

    def on_window(self, points: deque[tuple[datetime, float]], quote: Quote, at: datetime) -> Signal: ...


def reset_intraday_strategy(strategy: SignalStrategy) -> None:
    """A rule may carry explicit cross-session inputs such as a prior close."""
    getattr(strategy, "new_session", strategy.reset)()
