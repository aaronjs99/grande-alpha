from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from numbers import Real

from grande_alpha.domain.clock import utc_now


class Regime(StrEnum):
    BULLISH = "bullish"
    BEARISH = "bearish"
    FLAT = "flat"


@dataclass(frozen=True)
class Quote:
    symbol: str
    bid: float
    ask: float
    last: float
    timestamp: datetime
    bid_timestamp: datetime | None = None
    ask_timestamp: datetime | None = None

    def validate(self) -> None:
        if any(
            isinstance(value, bool) or not isinstance(value, Real)
            for value in (self.bid, self.ask, self.last)
        ):
            raise ValueError("Quote prices must be numeric")
        try:
            prices = (float(self.bid), float(self.ask), float(self.last))
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("Quote prices must be numeric") from exc
        if not all(math.isfinite(value) and value > 0 for value in prices):
            raise ValueError("Quote prices must be finite and positive")
        if prices[1] < prices[0]:
            raise ValueError("Quote ask cannot be below bid")
        if (
            not isinstance(self.timestamp, datetime)
            or self.timestamp.tzinfo is None
            or self.timestamp.utcoffset() is None
        ):
            raise ValueError("Quote timestamp must be timezone-aware")
        for label, value in (
            ("bid timestamp", self.bid_timestamp),
            ("ask timestamp", self.ask_timestamp),
        ):
            if value is not None and (
                not isinstance(value, datetime)
                or value.tzinfo is None
                or value.utcoffset() is None
            ):
                raise ValueError(f"Quote {label} must be timezone-aware")
        if (self.bid_timestamp is None) != (self.ask_timestamp is None):
            raise ValueError("Quote bid and ask timestamps must be provided together")

    @property
    def mid(self) -> float:
        if self.bid > 0 and self.ask > 0:
            return (self.bid + self.ask) / 2.0
        return self.last

    @property
    def spread_bps(self) -> float:
        if self.bid <= 0 or self.ask <= 0 or self.mid <= 0:
            return float("inf")
        return (self.ask - self.bid) / self.mid * 10_000

    def age_seconds(self, now: datetime | None = None) -> float:
        reference = now or utc_now()
        timestamp = self.book_timestamp or self.timestamp
        return max(0.0, (reference - timestamp).total_seconds())

    @property
    def book_timestamp(self) -> datetime | None:
        """Conservative executable-book clock; the older side defines freshness."""

        if self.bid_timestamp is None or self.ask_timestamp is None:
            return None
        return min(self.bid_timestamp, self.ask_timestamp)

    @property
    def latest_book_timestamp(self) -> datetime | None:
        if self.bid_timestamp is None or self.ask_timestamp is None:
            return None
        return max(self.bid_timestamp, self.ask_timestamp)


@dataclass(frozen=True)
class Bar:
    symbol: str
    start: datetime
    open: float
    high: float
    low: float
    close: float
    samples: int
    volume: float = 0.0


@dataclass(frozen=True, slots=True)
class Gauge:
    """What a rule compared for one signal, so that a screen can show how far it is from a purchase or a sale. No decision reads it."""
    value: float  # QQQ's move as a fraction, or its price for a rule that watches a range.
    price: float  # What is compared with `first`: the price now, or the fast average.
    first: float | None  # The price from which the move counts, or the average that the price is compared with.
    turns: tuple[float, float]  # The fund for falling prices is kept below the first value, the one for rising prices above the second.
    least: float  # The smallest move that may buy.
    full: float  # The confidence grows evenly from none at no move, or at the edge of the range, to all of it here.
    band: tuple[float, float] | None = None  # The range that the rule watches.
    settled: bool = False  # No later price of the day changes the value.
    since: datetime | None = None  # The time of the first price that counts.
    line: tuple[float, ...] = ()  # The line that the rule lays through the prices, evenly spread from `since` to now.
    second: float | None = None  # A second value that must point the same way: whether the move gets faster.
    unit: float = 1.0  # What 1 of `value` is as a share of `first`. Below 0 where the fund for rising prices is bought after a fall.

    def price_at(self, value: float) -> float | None:
        """The price of QQQ at which the rule measures this value. None where no single price says it, as for a slope."""
        return value if self.band else self.first * (1 + value * self.unit) if self.first else None

    def buys(self, confidence: float) -> tuple[float, float]:
        """The values from which on the rule buys the fund for falling prices, and the one for rising prices, at this least confidence."""
        reach = max(self.least, confidence * self.full)
        return (self.turns[0] / (1 + reach), self.turns[1] * (1 + reach)) if self.band else (-reach, reach)


@dataclass(frozen=True)
class Signal:
    regime: Regime
    confidence: float
    reason: str
    timestamp: datetime = field(default_factory=utc_now)
    # Missing evidence and a deliberate flat target have different exit semantics.
    ready: bool = True
    can_enter: bool = True
    gauge: Gauge | None = None  # Only of the rules that compare one value, and only while they judge.
