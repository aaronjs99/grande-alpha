"""The observed QQQ risk window shared by mixed replay and live allocation.

Only market data enters this module. Scope, holdings, order permission and
portfolio sizing belong to callers.
"""

from __future__ import annotations

import math
from collections import deque
from datetime import UTC, datetime
from itertools import pairwise

from grande_alpha.domain.market_models import Quote, Signal

from .base import MAX_GAP, MAX_SAMPLES, MIN_SAMPLES, MIN_SPAN, RISK_WINDOW
from .stream import QuoteStream, market_direction


class MarketHistory:
    """At most two hours of usable mids. No interpolation across missing data."""

    def __init__(self):
        self.points: deque[tuple[datetime, float]] = deque(maxlen=MAX_SAMPLES)
        self.latest: datetime | None = None

    def add(self, at: datetime, mid: float, spread: float, limit: float) -> None:
        if at.utcoffset() is None or not math.isfinite(mid) or mid <= 0 or not math.isfinite(spread) or spread < 0:
            raise ValueError("Price history must have positive mids and valid spreads")
        if self.latest is not None:
            if at < self.latest:
                raise ValueError("Quote history must be chronological")
            if at == self.latest:
                return
        # Wide quotes show that the market was watched: only a time without any quote is a gap.
        if self.latest is not None and at - self.latest > MAX_GAP:
            self.points.clear()
        self.latest = at
        if spread <= limit:
            self.points.append((at, mid))
        self.trim(at)

    def trim(self, now: datetime) -> None:
        cutoff = now - RISK_WINDOW
        while self.points and self.points[0][0] < cutoff:
            self.points.popleft()

    def collecting(self, now: datetime) -> bool:
        return bool(self.points) and now - self.points[-1][0] <= MAX_GAP

    @property
    def ready(self) -> bool:
        return len(self.points) >= MIN_SAMPLES and self.points[-1][0] - self.points[0][0] >= MIN_SPAN

    def volatility(self, floor: float) -> float | None:
        if not self.ready:
            return None
        span = self.points[-1][0] - self.points[0][0]
        squared = sum(math.log(right / left) ** 2 for (_, left), (_, right) in pairwise(self.points))
        return max(floor, math.sqrt(squared * 390 / (span.total_seconds() / 60)))


def market_input(stream: QuoteStream, history: MarketHistory, quote: Quote | None, now: datetime,
                 policy) -> tuple[dict, Signal | None]:
    """Compute direction and risk independently. The quote must be fresh, also when the signal is a completed bar's."""
    history.trim(now)
    vol = history.volatility(policy.volatility_floor) if quote is not None else None
    signal, observed = None, now
    if quote is not None:
        observed = at = quote.latest_book_timestamp or quote.timestamp
        if at <= now and (now - at).total_seconds() <= policy.max_signal_age_seconds:
            if stream.window_rule is not None:
                signal = stream.window_rule.on_window(history.points, quote, at)
            elif at == history.latest and history.points:
                priced_at, mid = history.points[-1]
                signal = stream.observe(at, mid, priced_at)
            else:
                signal = stream.standing(at)
    direction, confidence = market_direction(signal if vol is not None else None)
    return {
        "observed_at": observed.astimezone(UTC).isoformat(),
        "available_at": now.isoformat(), "regime": direction, "confidence": confidence,
        "daily_volatility": vol or policy.volatility_floor,
        "spread_bps": quote.spread_bps if quote else policy.max_spread_bps + 1,
    }, signal
