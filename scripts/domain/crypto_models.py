"""Crypto pair rules and quotes for research; never reuse equity share or fee semantics."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal, InvalidOperation

from grande_alpha.domain.clock import utc_now
from grande_alpha.domain.market_models import Quote


def decimal_amount(value, field: str, *, positive: bool = False) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (str, int, Decimal)):
        raise ValueError(f"{field} must be an exact decimal")
    try:
        parsed = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"{field} must be an exact decimal") from exc
    if not parsed.is_finite() or parsed < 0 or (positive and parsed == 0):
        raise ValueError(f"{field} must be finite and {'positive' if positive else 'nonnegative'}")
    if parsed.as_tuple().exponent < -18 or parsed.adjusted() > 18:
        raise ValueError(f"{field} exceeds supported decimal precision")
    return parsed


@dataclass(frozen=True)
class CryptoPairRules:
    pair_id: str
    symbol: str
    tradability: str
    display_only: bool
    halted: bool
    min_quantity: Decimal
    max_quantity: Decimal
    quantity_increment: Decimal
    price_increment: Decimal
    min_notional: Decimal | None
    market_orders_only: bool
    account_type_overrides: tuple[tuple[str, str], ...] = ()

    def restriction(self, side: str, account_type: str = "") -> str:
        status = dict(self.account_type_overrides).get(account_type, self.tradability)
        if self.display_only:
            return "Pair is display-only"
        if self.halted:
            return "Pair has a reported halt; regional eligibility is unresolved"
        allowed = {"tradable", "buy_only" if side == "buy" else "sell_only"}
        if status not in allowed:
            return f"Pair does not allow {side} orders for this account type ({status})"
        return ""


@dataclass(frozen=True)
class CryptoQuote(Quote):
    routing: str = ""

    def validate(self) -> None:
        # Crypto independently omits either book clock. Keep the clocks we do know.
        Quote.validate(replace(self, bid_timestamp=None, ask_timestamp=None))
        for stamp in (self.bid_timestamp, self.ask_timestamp):
            if stamp is not None and (not isinstance(stamp, datetime) or stamp.utcoffset() is None):
                raise ValueError("Crypto book timestamp must be timezone-aware")

    def age_seconds(self, now: datetime | None = None) -> float:
        oldest = min(t for t in (self.timestamp, self.bid_timestamp, self.ask_timestamp) if t is not None)
        return max(0.0, ((now or utc_now()) - oldest).total_seconds())
