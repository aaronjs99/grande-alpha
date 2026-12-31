from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime

from grande_alpha.domain.account_models import Account, EquityTradability, Portfolio, Position
from grande_alpha.domain.market_models import Quote
from grande_alpha.domain.order_models import BrokerOrder, OrderIntent, OrderReview
from grande_alpha.research.agent_models import Instrument

TERMINAL_ORDER_STATES = frozenset(
    {
        "filled",
        "cancelled",
        "canceled",
        "partially_filled_rest_cancelled",
        "rejected",
        "failed",
        "expired",
        "voided",
    }
)

REJECTED_ORDER_STATES = frozenset({"rejected", "failed", "voided"})  # It never could fill. Whoever cancels an order had one.


def normalized_order_state(state: str) -> str:
    return str(state or "").strip().lower()


def order_is_terminal(order: BrokerOrder) -> bool:
    """Treat unknown states as open so execution fails closed."""

    return normalized_order_state(order.state) in TERMINAL_ORDER_STATES


class BrokerError(RuntimeError):
    """A broker failure whose text may quote the provider; status and logs never repeat it."""


class LocalBrokerError(BrokerError):
    """A broker failure described only in GRANDE's own words, which status may show.

    Never put provider text in it: at most a number or a ticker of valid form.
    """


class BrokerReadUnavailable(LocalBrokerError):
    """A read, an order review or a cancel request got no usable answer. It may be repeated."""


class BrokerAnswerUnclear(BrokerReadUnavailable):
    """An answer came, but it contradicts itself, as for an order that is listed halfway through its fill."""


class TicketRefused(LocalBrokerError):
    """The broker's answer bars this one ticket before it is sent; other tickets may still proceed."""


class PlacementUnanswered(LocalBrokerError):
    """An order went out, and the answer does not say what became of it. Only a later look at the order list can.

    `refused`: Robinhood answered that it did not place it. `kind` is GRANDE's own word for the reason, a key of
    check_words.FAILURES. `said` is Robinhood's own sentence, shortened and masked: it stays in memory, for Details on this device.
    """

    def __init__(self, text: str, *, approval_id: str = "", refused: bool = False, kind: str = "", said: str = "") -> None:
        super().__init__(text)
        self.approval_id, self.refused, self.kind, self.said = approval_id, refused, kind, said


@dataclass(frozen=True)
class TradeApproval:
    """A request for the customer's yes in the Robinhood app. A field that the answer left out is empty."""

    approval_id: str
    state: str  # "pending", "approved", "declined", "expired", or "unknown".
    symbol: str = ""
    side: str = ""
    dollar_amount: float | None = None
    quantity: float | None = None
    created_at: datetime | None = None


class Broker(ABC):
    def allow_reopen(self, allowed: bool) -> None:
        """Permit or forbid later reads to reopen a lost connection, when the adapter can."""
        return None

    async def discover_crypto(self) -> list[Instrument]:
        raise BrokerError("This broker does not expose crypto discovery")

    async def get_crypto_quotes(self, instruments: list[Instrument], *, rhs_account_number: str = "") -> dict[str, Quote]:
        raise BrokerError("This broker does not expose crypto quotes")

    @abstractmethod
    async def connect(self) -> None: ...

    @abstractmethod
    async def disconnect(self) -> None: ...

    @abstractmethod
    async def get_accounts(self) -> list[Account]: ...

    @abstractmethod
    async def get_portfolio(self, account_number: str) -> Portfolio: ...

    @abstractmethod
    async def get_quotes(self, symbols: list[str]) -> dict[str, Quote]: ...

    async def get_tradability(self, account_number: str, symbols: list[str]) -> dict[str, EquityTradability]:
        """Return current session eligibility when the provider exposes it."""
        return {}

    @abstractmethod
    async def get_positions(self, account_number: str) -> list[Position]: ...

    @abstractmethod
    async def get_orders(self, account_number: str) -> list[BrokerOrder]: ...

    async def get_approvals(self, account_number: str, approval_id: str = "") -> list[TradeApproval]:
        """Requests that wait for the customer's yes, or this one in any state. A provider without them has none."""
        return []

    async def approvals_required(self, account_number: str) -> bool | None:
        """Whether the provider asks the customer about each order; None when it does not say."""
        return None

    @abstractmethod
    async def review_order(self, account_number: str, intent: OrderIntent) -> OrderReview: ...

    @abstractmethod
    async def place_order(self, account_number: str, intent: OrderIntent) -> BrokerOrder: ...

    async def cancel_order(self, account_number: str, order_id: str) -> bool:
        """Ask for the end of an open order. True means only that the request was accepted; the order list tells the end."""
        raise BrokerError("This broker cannot cancel an order")


class ReadOnlyBroker(Broker):
    """Read-only broker facade used by diagnostics and safe readiness checks."""

    def __init__(self, wrapped: Broker) -> None:
        self.wrapped = wrapped

    async def connect(self) -> None:
        await self.wrapped.connect()

    async def disconnect(self) -> None:
        await self.wrapped.disconnect()

    async def get_accounts(self) -> list[Account]:
        return await self.wrapped.get_accounts()

    async def get_portfolio(self, account_number: str) -> Portfolio:
        return await self.wrapped.get_portfolio(account_number)

    async def get_quotes(self, symbols: list[str]) -> dict[str, Quote]:
        return await self.wrapped.get_quotes(symbols)

    async def get_tradability(
        self, account_number: str, symbols: list[str]
    ) -> dict[str, EquityTradability]:
        return await self.wrapped.get_tradability(account_number, symbols)

    async def get_positions(self, account_number: str) -> list[Position]:
        return await self.wrapped.get_positions(account_number)

    async def get_orders(self, account_number: str) -> list[BrokerOrder]:
        return await self.wrapped.get_orders(account_number)

    async def get_approvals(self, account_number: str, approval_id: str = "") -> list[TradeApproval]:
        return await self.wrapped.get_approvals(account_number, approval_id)

    async def approvals_required(self, account_number: str) -> bool | None:
        return await self.wrapped.approvals_required(account_number)

    async def review_order(self, account_number: str, intent: OrderIntent) -> OrderReview:
        raise BrokerError("Read-only broker facade blocks order review")

    async def place_order(self, account_number: str, intent: OrderIntent) -> BrokerOrder:
        raise BrokerError("Read-only broker facade blocks order placement")

    async def cancel_order(self, account_number: str, order_id: str) -> bool:
        raise BrokerError("Read-only broker facade blocks order cancellation")
