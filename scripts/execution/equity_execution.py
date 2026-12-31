"""Shared ticket and risk checks used by the mixed execution path."""

from __future__ import annotations

import math
import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from grande_alpha.data.earnings import _number
from grande_alpha.domain.account_models import Account, Portfolio, Position
from grande_alpha.domain.loss_recovery import validate_recovery
from grande_alpha.domain.market_models import Quote
from grande_alpha.domain.order_models import OrderIntent
from grande_alpha.domain.policy import market_stretch
from grande_alpha.strategy.mixed_portfolio import ETFS, RESIDUE_USD

# Treasury-bill funds in which the owner may keep idle money beside GRANDE's trades.
CASH_FUNDS = frozenset({"SGOV", "BIL"})
CASH_FUND_YIELD = .04  # What both paid a year in December 2026.


def without_cash_funds(positions: list[Position], inventory: dict[str, float]) -> list[Position]:
    """Leave out the owner's Treasury-bill funds: they count in the account value, and GRANDE never trades them."""
    return [p for p in positions if p.symbol not in CASH_FUNDS or inventory.get(p.symbol, 0) > 0]


def symbol_valid(symbol) -> bool:
    return isinstance(symbol, str) and re.fullmatch(r"[A-Z][A-Z0-9.\-]{0,9}", symbol) is not None


# The only two ways an order goes out: order type, market hours, time in force. At night Robinhood takes whole shares at a fixed
# price only, and such an order lives until 8 PM New York time.
DAY_ROUTE = ("market", "regular_hours", "gfd")
NIGHT_ROUTE = ("limit", "all_day_hours", "gfd")


def night_refusal(allowed_symbols, strategy) -> str:
    """Why a setup with this rule and these symbols cannot trade at night; empty when it can."""
    if strategy.name == "cash":
        return "night: the rule Cash buys nothing, so there is nothing to trade at night. Set night to false"
    if strategy.interval_seconds:
        return f"night: the rule {strategy.rule.label} needs bars of the regular session. Set night to false, or choose a rule that follows quotes"
    if not ETFS & set(allowed_symbols):
        return "night: only TQQQ and SQQQ are traded at night, and neither is allowed. Set night to false, or allow one of them"
    return ""


@dataclass(frozen=True)
class EquityOrderIntent(OrderIntent):
    def _validate_symbol(self) -> None:
        if not symbol_valid(self.symbol):
            raise ValueError("Invalid equity ticker")

    def validate(self) -> None:
        super().validate()
        try:
            if str(uuid.UUID(self.ref_id)) != self.ref_id:
                raise ValueError("Noncanonical idempotency key")
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("Equity ticket requires a canonical UUID reference") from exc
        if self.created_at.tzinfo is None or self.created_at.utcoffset() is None:
            raise ValueError("Ticket creation time must be timezone-aware")
        if (self.order_type, self.market_hours, self.time_in_force) not in (DAY_ROUTE, NIGHT_ROUTE):
            raise ValueError("Only a market order in regular hours, or a limit order for the 24 Hour Market, is supported")
        # That a limit order has whole shares only is already sure here.
        for value, precision in ((self.dollar_amount, Decimal(".01")), (self.quantity, Decimal(".000001")), (self.limit_price, Decimal(".01"))):
            if value is not None and Decimal(str(value)) % precision != 0:
                raise ValueError("Ticket amount would change during broker serialization")
        if self.side == "sell" and self.quantity is None:
            raise ValueError("Stock exits require an exact reconciled share quantity")


@dataclass(frozen=True)
class EquityScope:
    account_number: str
    allowed_symbols: tuple[str, ...]
    starts_at: datetime
    expires_at: datetime | None
    max_order_usd: float
    max_exposure_usd: float
    max_daily_notional_usd: float
    max_daily_loss_usd: float
    max_orders: int
    max_quote_age_seconds: float
    max_spread_bps: float
    max_orders_per_minute: int = 2
    loss_recovery_delay: int | None = None
    loss_recovery_unit: str = "manual"
    night: bool = False  # Whether the approval covers the 24 Hour Market outside the regular session.

    def validate(self):
        if not isinstance(self.account_number, str) or not self.account_number.strip():
            raise ValueError("An explicit account is required")
        if (not isinstance(self.allowed_symbols, tuple) or not 1 <= len(self.allowed_symbols) <= 100
                or any(not symbol_valid(s) for s in self.allowed_symbols)
                or len(set(self.allowed_symbols)) != len(self.allowed_symbols)):
            raise ValueError("An exact unique equity universe is required")
        if CASH_FUNDS & set(self.allowed_symbols):
            raise ValueError("SGOV and BIL are for your own idle money and cannot be traded; remove them from the allowed symbols")
        for timestamp in (self.starts_at,):
            if not isinstance(timestamp, datetime) or timestamp.tzinfo is None or timestamp.utcoffset() is None:
                raise ValueError("Scope times must be timezone-aware")
        if self.expires_at is not None:
            if (not isinstance(self.expires_at, datetime) or self.expires_at.tzinfo is None
                    or self.expires_at.utcoffset() is None or self.expires_at <= self.starts_at):
                raise ValueError("Optional scope expiry must be after the aware start time")
        for name in ("max_order_usd", "max_exposure_usd", "max_daily_notional_usd", "max_daily_loss_usd",
                     "max_quote_age_seconds", "max_spread_bps"):
            _number(getattr(self, name), name, positive=True)
        if self.max_order_usd > min(self.max_exposure_usd, self.max_daily_notional_usd):
            raise ValueError("Order cap exceeds portfolio or daily envelope")
        if type(self.max_orders) is not int or self.max_orders <= 0:
            raise ValueError("An explicit positive order count is required")
        if type(self.max_orders_per_minute) is not int or self.max_orders_per_minute <= 0:
            raise ValueError("An explicit positive order-rate limit is required")
        validate_recovery(self.loss_recovery_delay, self.loss_recovery_unit)
        if type(self.night) is not bool:
            raise ValueError("night: enter true or false")


def quote_executable(quote: Quote, scope: EquityScope, now: datetime) -> bool:
    return (quote.latest_book_timestamp <= now and quote.age_seconds(now) <= scope.max_quote_age_seconds
            and quote.spread_bps <= scope.max_spread_bps)


def assess_ticket(intent: EquityOrderIntent, scope: EquityScope, *, account: Account,
                  portfolio: Portfolio, positions: list[Position], quotes: dict[str, Quote],
                  now: datetime, reconciled_at: datetime, tradable: bool, fractional: bool,
                  daily_notional: float, daily_orders: int, daily_loss_latched: bool,
                  orders_last_minute: int) -> dict:
    """Pure preflight. Returning allowed=True grants no authority and submits nothing."""
    scope.validate()
    intent.validate()
    portfolio.validate()
    for flag in (tradable, fractional, daily_loss_latched):
        if type(flag) is not bool:
            raise ValueError("Broker eligibility and risk flags must be explicit booleans")
    for timestamp in (now, reconciled_at):
        if not isinstance(timestamp, datetime) or timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("Risk snapshot time must be timezone-aware")
    used = _number(daily_notional, "daily_notional")
    if used < 0 or type(daily_orders) is not int or daily_orders < 0:
        raise ValueError("Invalid durable daily usage")
    if type(orders_last_minute) is not int or orders_last_minute < 0:
        raise ValueError("Invalid durable order-rate usage")
    reasons = []
    if now < scope.starts_at or (scope.expires_at is not None and now >= scope.expires_at):
        reasons.append("SCOPE_EXPIRED_OR_NOT_STARTED")
    if intent.created_at > now or (now-intent.created_at).total_seconds() > scope.max_quote_age_seconds:
        reasons.append("TICKET_NOT_FRESH")
    if not 0 <= (now-reconciled_at).total_seconds() <= scope.max_quote_age_seconds:
        reasons.append("ACCOUNT_NOT_FRESH")
    if (account.account_number != scope.account_number or account.agentic_allowed is not True
            or account.state != "active" or account.account_type.lower() != "cash" or portfolio.currency != "USD"):
        reasons.append("ACCOUNT_OR_CURRENCY_MISMATCH")
    if intent.symbol not in scope.allowed_symbols or intent.night and intent.symbol not in ETFS:
        reasons.append("SYMBOL_OUTSIDE_SCOPE")
    if market_stretch(now, scope.night)[0].kind != ("night" if intent.night else "day"):
        reasons.append("NIGHT_MARKET_CLOSED" if intent.night else "REGULAR_SESSION_CLOSED")
    if not tradable:
        reasons.append("INSTRUMENT_NOT_TRADABLE")
    by_symbol, exposure = {}, 0.0
    for position in positions:
        if not symbol_valid(position.symbol) or position.symbol in by_symbol:
            raise ValueError("Positions require unique valid symbols")
        quantity = _number(position.quantity, "position quantity")
        sellable = _number(position.sellable_quantity, "sellable quantity")
        if quantity < 0 or not 0 <= sellable <= quantity:
            raise ValueError("Portfolio must be long-only with reconciled sellable quantity")
        by_symbol[position.symbol] = position
    # Exposure limits only buys, so another holding's quote must not hold up an exit.
    for symbol in {intent.symbol} | (set(by_symbol) if intent.side == "buy" else set()):
        quote = quotes.get(symbol)
        if quote is None:
            raise ValueError("Every ticket, and every held asset before a buy, requires an exact quote")
        quote.validate()
        if quote.symbol != symbol or quote.book_timestamp is None or quote.latest_book_timestamp is None:
            raise ValueError("Exact bid and ask timestamps are required")
        if not quote_executable(quote, scope, now):
            reasons.append("QUOTE_NOT_EXECUTABLE")
        if symbol in by_symbol:
            exposure += by_symbol[symbol].quantity*quote.ask
    quote = quotes[intent.symbol]
    notional = (float(intent.dollar_amount) if intent.dollar_amount is not None
                else float(intent.quantity)*(intent.limit_price or quote.ask))  # Only an order at night has a price of its own.
    if not math.isfinite(notional) or not math.isfinite(exposure):
        raise ValueError("Risk calculation overflowed")
    if not fractional and (intent.dollar_amount is not None or intent.quantity != int(intent.quantity)):
        reasons.append("FRACTIONAL_ELIGIBILITY_MISSING")
    if notional > scope.max_order_usd + 1e-8 or (intent.side == "buy" and
                                         (used+notional > scope.max_daily_notional_usd + 1e-8
                                          or daily_orders >= scope.max_orders)):
        reasons.append("ORDER_OR_DAILY_CAP")
    if orders_last_minute >= scope.max_orders_per_minute:
        reasons.append("ORDER_RATE_LIMIT")
    if intent.side == "buy":
        if daily_loss_latched:
            reasons.append("DAILY_LOSS_STOP")
        if exposure+notional > scope.max_exposure_usd + 1e-8:
            reasons.append("PORTFOLIO_EXPOSURE_CAP")
        if notional > min(portfolio.cash, portfolio.buying_power) + 1e-8:
            reasons.append("INSUFFICIENT_SETTLED_BUYING_POWER")
        if any(s not in scope.allowed_symbols and p.quantity > 0 for s, p in by_symbol.items()):
            reasons.append("UNMANAGED_INVENTORY")
        opposite = {"TQQQ": "SQQQ", "SQQQ": "TQQQ"}.get(intent.symbol)
        if opposite in by_symbol and by_symbol[opposite].quantity*quotes[opposite].mid > RESIDUE_USD:
            reasons.append("OPPOSING_LEVERAGED_POSITION")
    else:
        held = by_symbol.get(intent.symbol)
        if held is None or intent.quantity > held.sellable_quantity:
            reasons.append("SELL_NOT_BACKED_BY_INVENTORY")
    return {"allowed": not reasons, "reasons": reasons, "estimated_notional": notional,
            "authority_granted": False}
