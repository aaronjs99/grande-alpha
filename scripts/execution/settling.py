"""What became of an order whose answer did not say it: the one judge, for the engine, which looks again and again before it
sends anything else, and for `session resolve-order`, which looks once for the owner.

Whatever Robinhood does not say clearly makes GRANDE wait and look again. It never makes it trade.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta

from grande_alpha.broker.base import (
    BrokerAnswerUnclear,
    BrokerError,
    LocalBrokerError,
    TradeApproval,
    order_is_terminal,
)
from grande_alpha.domain.clock import utc_now
from grande_alpha.domain.order_models import BrokerOrder
from grande_alpha.domain.policy import market_stretch, session_bounds
from grande_alpha.execution.equity_execution import without_cash_funds
from grande_alpha.execution.equity_ledger import TicketDiffers, for_the_night, other_terms
from grande_alpha.execution.read_retry import is_transient_read_error, read_with_backoff

# The broker's order list may trail an attempt that did arrive.
MINIMUM_AGE = timedelta(minutes=1)
# "On error, the order was NOT placed", says Robinhood's own guide. The lists then only confirm it, and a due sale waits meanwhile.
REFUSED_AGE = timedelta(seconds=15)
# An order of the day fills at once, so the holdings show it, too. One of the night may rest for hours and is seen in the order
# list alone. Taken for absent too early, it would rest there beside the next order, so the list gets longer to show it.
NIGHT_AGE = timedelta(minutes=15)
# An order the broker accepted may only be listed late; a day order can no longer fill after this.
ACCEPTED_AGE = timedelta(days=1)
# How far this computer's clock may run ahead of the broker's when a finished order
# without our reference is dated before the ticket.
CLOCK_SKEW = timedelta(minutes=5)
# An order under a reference that we do not know is ours only if it was created in this span around the sending.
CREATED_BEFORE, CREATED_AFTER = timedelta(minutes=1), timedelta(minutes=2)
UNCLEAR_FOR = timedelta(minutes=10)  # Then only the owner can say what the signs mean.
LATE_FILL = timedelta(hours=1)  # For so long, shares that appear may be those of an order that seemed absent.
# Minutes until the next order of that side, after the first, the second and every further one in a row that failed or that nobody took.
FAILURE_WAITS = {"buy": (5, 15, 60), "sell": (1, 2, 5)}
FAILURES_COUNT = timedelta(hours=12)  # A failure of an earlier session day says nothing about today.
HINT = ". Choose Resolve the order"
# States of a request for the owner's yes that decide nothing. They hold an order back for a time, never for good.
APPROVAL_DOUBTS = {
    "unreadable": "Robinhood's list of approvals could not be read",
    "unknown": "Robinhood does not say what became of its request for your yes",
    "approved": "Robinhood shows its request as approved and does not list the order",
}


class OrderUnclear(LocalBrokerError):
    """The signs have contradicted each other for too long, and only the owner can say what they mean."""


def failure_wait(side: str, count: int) -> timedelta:
    waits = FAILURE_WAITS[side]
    return timedelta(minutes=waits[min(count, len(waits)) - 1])


@dataclass(frozen=True)
class Look:
    """What one complete look at the broker shows of a ticket."""

    own: BrokerOrder | None = None
    approval: str = ""  # The state of the request for the owner's yes that fits it, or "unreadable".
    approval_id: str = ""
    reasons: tuple[str, ...] = ()  # Every other sign that the order may exist.
    filling: bool = False  # The only such sign is that shares of just this ticket are held, or gone. The list may only be late.
    offered: BrokerOrder | None = None  # Only the owner can say whether it is this ticket.
    orders: int = 0
    positions: int = 0


def _same_amount(ticket: dict, dollars: float | None, quantity: float | None) -> bool:
    ours, theirs = (ticket["dollar_amount"], dollars) if ticket["dollar_amount"] is not None else (ticket["quantity"], quantity)
    return theirs is not None and math.isclose(ours, theirs, rel_tol=1e-9, abs_tol=1e-8)


def _fits(ticket: dict, order: BrokerOrder) -> bool:
    """Whether an order says what was sent, as far as the list tells it. A list that leaves the dollars out still tells what was
    paid. Shares are rounded, so that comes close and no more."""
    if (order.symbol, order.side) != (ticket["symbol"], ticket["side"]) or other_terms(ticket, order, known=True):
        return False
    if ticket["dollar_amount"] is not None and order.dollar_amount is None and order.cumulative_quantity and order.average_price:
        return math.isclose(ticket["dollar_amount"], order.cumulative_quantity * order.average_price, rel_tol=1e-2)
    return _same_amount(ticket, order.dollar_amount, order.quantity)


def listing_age(ticket: dict) -> timedelta:
    """How long after its sending an order may still be missing in Robinhood's list although it arrived."""
    return REFUSED_AGE if ticket["refused"] else NIGHT_AGE if for_the_night(ticket) else MINIMUM_AGE


def agent_made(order: BrokerOrder) -> bool:
    """Whether Robinhood says that an agent placed it, such as GRANDE on any device. The owner's own orders are none of these."""
    return order.raw.get("agent_initiated") is True or order.raw.get("placed_agent") == "agentic"


def named(ticket: dict, order: BrokerOrder, known: dict[str, str]) -> bool:
    """Whether Robinhood lists an order under the number of this ticket, or under a reference that belongs to it."""
    return order.order_id == ticket["order_id"] or known.get(str(order.raw.get("ref_id"))) == ticket["ref"]


def own_order(ticket: dict, orders: list[BrokerOrder], ledger, account: str) -> BrokerOrder | None:
    """The one order that is this ticket: by its number once that is known, otherwise by our reference, by the id of its
    approval, or as the only one of its kind.

    Robinhood places an order under the id of an approval, also of one that it gives itself, and a lost answer never told us
    that id. An order that an agent made at that moment, with the same amount to the cent, and that no other ticket of ours
    claims, is then the one that was sent. The owner's own order is none that an agent made.
    """
    if ticket["order_id"] is not None:
        return next((order for order in orders if order.order_id == ticket["order_id"]), None)
    known, bound, sent = ledger.references(account), ledger.bound_order_ids(account), datetime.fromisoformat(ticket["submitted_at"])
    free = [order for order in orders if order.order_id not in bound]
    ours = [order for order in free if named(ticket, order, known)]
    if ours and for_the_night(ticket):  # Whatever its terms and its number are, it has to be cancelled, so it is taken over.
        ours = [order for order in ours if (order.symbol, order.side) == (ticket["symbol"], ticket["side"])]
        return min(ours, key=order_is_terminal, default=None)
    # Named or not, an order over another amount is not the one that was sent.
    fitting = [order for order in ours or free if _fits(ticket, order) and (ours or (
        str(order.raw.get("ref_id")) not in known
        and agent_made(order)
        and order.created_at is not None and sent - CREATED_BEFORE <= order.created_at <= sent + CREATED_AFTER))]
    return fitting[0] if len(fitting) == 1 and len(ours) <= 1 else None


def offered_order(ticket: dict, orders: list[BrokerOrder], positions: list, ledger, account: str) -> BrokerOrder | None:
    """The one order that may be this ticket although nothing proves it, as after a yes to a request that GRANDE never saw.

    Its amount fits exactly, no other one is like it, and it alone explains what is held. The engine never takes it over:
    `session resolve-order` shows it to the owner, who knows.
    """
    known, bound = ledger.references(account), ledger.bound_order_ids(account)
    since = datetime.fromisoformat(ticket["submitted_at"]) - CLOCK_SKEW
    fitting = [order for order in orders if order.order_id not in bound and known.get(str(order.raw.get("ref_id")), ticket["ref"]) == ticket["ref"]
               and _fits(ticket, order) and order.created_at is not None and order.created_at >= since]
    if len(fitting) != 1 or ticket["order_id"] is not None:
        return None
    filled = (fitting[0].cumulative_quantity or 0) * (1 if ticket["side"] == "buy" else -1)
    held = ledger.inventory(account)
    return None if _differing(held | {ticket["symbol"]: held.get(ticket["symbol"], 0) + filled}, positions) else fitting[0]


def _differing(recorded: dict[str, float], positions: list) -> list[str]:
    """The symbols of which the broker holds another quantity than recorded."""
    actual = {position.symbol: position.quantity for position in without_cash_funds(positions, recorded)}
    return [symbol for symbol in sorted(set(recorded) | set(actual))
            if not math.isclose(recorded.get(symbol, 0), actual.get(symbol, 0), abs_tol=1e-8, rel_tol=1e-8)]


def _filled(ticket: dict, positions: list, ledger, account: str) -> float:
    """How many shares of this ticket the holdings show as traded beyond the records, if they differ in nothing else."""
    recorded, symbol = ledger.inventory(account), ticket["symbol"]
    if _differing(recorded, positions) != [symbol] or len({position.symbol for position in positions}) != len(positions):
        return 0.0
    shares = next((position.quantity for position in positions if position.symbol == symbol), 0.0) - recorded.get(symbol, 0)
    shares *= 1 if ticket["side"] == "buy" else -1
    return shares if shares > 0 and (ticket["quantity"] is None or shares <= ticket["quantity"] + 1e-8) else 0.0


def presence_evidence(ticket: dict, orders: list, positions: list, ledger, account: str) -> list[str]:
    """List every sign that the uncertain order may exist at the broker."""
    reasons = []
    since = datetime.fromisoformat(ticket["created_at"]) - CLOCK_SKEW
    # After a day a finished order is judged by the holdings below: the owner may have traded the difference.
    recent = utc_now() - datetime.fromisoformat(ticket["submitted_at"]) < ACCEPTED_AGE
    bound, known = ledger.bound_order_ids(account), ledger.references(account)
    if len({order.order_id for order in orders}) != len(orders):
        reasons.append("The broker returned duplicate order identities")
    for order in orders:
        owner = {known.get(str(order.raw.get(key))) for key in ("ref_id", "client_order_id", "client_id")} - {None}
        if order.order_id == ticket["order_id"] or ticket["ref"] in owner:
            reasons.append("The broker has an order with this reference; start trading to reconcile it")
        elif (order.symbol == ticket["symbol"] and order.side == ticket["side"] and order.order_id not in bound and not owner
              and (not order_is_terminal(order) or recent and (
                  order.created_at is None or order.created_at.tzinfo is None or order.created_at >= since))):
            reasons.append(f"A {order.state} {order.side} order for {order.symbol} at the broker may be this one")
    if len({position.symbol for position in positions}) != len(positions):
        reasons.append("The broker returned duplicate holdings")
    return reasons + [f"{symbol} holdings differ from the recorded fills" for symbol in _differing(ledger.inventory(account), positions)]


def _may_be(ticket: dict, approval: TradeApproval) -> bool:
    """Whether a request can be for this ticket. A field that Robinhood left out speaks for it, never against it."""
    amount = approval.dollar_amount if ticket["dollar_amount"] is not None else approval.quantity
    return (approval.symbol in {"", ticket["symbol"]} and approval.side in {"", ticket["side"]}
            and (amount is None or _same_amount(ticket, amount, amount)) and (
                approval.created_at is None or approval.created_at >= datetime.fromisoformat(ticket["submitted_at"]) - CLOCK_SKEW))


async def _approval(broker, ticket: dict, account: str) -> tuple[str, str]:
    """The state and the id of the request for the owner's yes that belongs to this ticket; two empty texts without one."""
    named = "" if ticket["approval_id"] == ticket["ref"] else ticket["approval_id"]
    try:
        if named:
            for found in await read_with_backoff(lambda: broker.get_approvals(account, named)):
                if found.approval_id == named:
                    return found.state, named
        fitting = [found for found in await read_with_backoff(lambda: broker.get_approvals(account)) if _may_be(ticket, found)]
    except (BrokerError, OSError):  # Orders and holdings were read just before this, so it is no outage that ends by itself.
        return "unreadable", ""
    if len(fitting) == 1:
        return fitting[0].state, fitting[0].approval_id
    if fitting:  # Of several, no single one can be followed. While one of them waits, the ticket waits.
        return "pending" if any(found.state == "pending" for found in fitting) else "unknown", ""
    return "unknown" if named else "", ""  # Robinhood named a request, so that it does not show it proves nothing.


def approval_doubt(ticket: dict, approval: str) -> str:
    """Why the state of the request does not let the order count as absent; empty if it does."""
    return "" if approval == "approved" and ticket["refused"] else APPROVAL_DOUBTS.get(approval, "")


async def look(broker, ledger, ticket: dict, account: str) -> Look:
    """Read the orders first: what is approved or filled between these reads then shows in the later ones."""
    orders = await read_with_backoff(lambda: broker.get_orders(account))
    if (own := own_order(ticket, orders, ledger, account)) is not None:
        return Look(own=own, orders=len(orders))
    positions = await read_with_backoff(lambda: broker.get_positions(account))
    approval, approval_id = await _approval(broker, ticket, account)
    reasons = tuple(presence_evidence(ticket, orders, positions, ledger, account))
    return Look(None, approval, approval_id, reasons, len(reasons) == 1 and _filled(ticket, positions, ledger, account) > 0,
                # While a request waits, another order could still follow the one that fits.
                None if approval == "pending" else offered_order(ticket, orders, positions, ledger, account), len(orders), len(positions))


class Settling:
    """The engine's own way to settle one order after the other. A restart only begins the waiting again."""

    def __init__(self, broker, ledger, audit, account: str) -> None:
        self.broker, self.ledger, self.audit, self.account = broker, ledger, audit, account
        self._ref = ""
        self._absent = self._unclear = None  # Since when every look has shown it so.
        self._held: datetime | None = None  # When its request last waited for the owner: until then nothing had gone out.
        self._waits = False  # It waited when Robinhood's approvals were last read.
        self._unlisted: datetime | None = None  # Since when Robinhood's list has lacked an order that it had taken.
        self.found: dict[str, str] | None = None  # The last order that a look has found, for the status.

    async def step(self) -> dict | None:
        """Look once. None: no order is unsettled, so the next check may trade. Otherwise what the status says meanwhile."""
        ticket = next(iter(self.ledger.unresolved_tickets(self.account, ("submitting", "unknown"))), None)
        if ticket is None:
            return None
        ref = ticket["ref"]
        if ref != self._ref:
            self._ref, self._absent, self._unclear, self._held, self._waits = ref, None, None, None, False
        if ticket["state"] == "submitting":  # Its process ended while it was being sent.
            self.ledger.mark_unknown(ref)
        asked = utc_now()  # A list shows at least what had arrived when it was asked for.
        try:
            found = await look(self.broker, self.ledger, ticket, self.account)
        except LocalBrokerError as error:
            if is_transient_read_error(error) and not isinstance(error, BrokerAnswerUnclear):
                raise  # An outage. It ends by itself.
            found = Look(approval="unreadable", reasons=(str(error),))  # An answer came, and the next one may be whole.
        if found.own is not None and self._bind(ref, found.own):
            quantity = ticket["quantity"]
            amount = f"about ${ticket['dollar_amount']:,.2f}" if quantity is None else f"{quantity:g} share{'s' * (quantity != 1)}"
            self.found = {"ref": ref, "text": f"{ticket['side']} {ticket['symbol']}, {amount}"}
            return None
        if found.approval != "unreadable":
            self._waits = found.approval == "pending"
        if found.approval_id and not ticket["approval_id"]:
            self.ledger.note_unanswered(ref, approval_id=found.approval_id)
        if found.approval in {"pending", "declined", "expired"}:
            self.ledger.note_unanswered(ref, kind="approval")
        if found.approval == "pending":  # It can still go out, whatever the answer said.
            self.ledger.note_unanswered(ref, refused=0)
            self._absent, self._unclear, self._held = None, None, asked
            return self._told("WAITING_FOR_YES", ticket)
        out_for = asked - self.out_since(ticket)
        reasons = list(found.reasons)
        if found.own is not None:
            reasons.append("The listed order does not match the ticket")
        if doubt := approval_doubt(ticket, found.approval):
            reasons.append(doubt)
        if reasons:
            self._absent, self._unclear = None, self._unclear or asked
            if asked - self._unclear < UNCLEAR_FOR or found.filling and out_for < listing_age(ticket):
                # A list that cannot be read does not end the wait for the owner.
                return self._told("WAITING_FOR_YES" if self._waits else "SETTLING", ticket)
            self.ledger.note_unanswered(ref, unclear=1)
            raise OrderUnclear(f"Order to {ticket['side']} {ticket['symbol']}: {reasons[0]}{HINT}")
        self._unclear = None
        # Declined, it never went to the market, so no list can still be late with it.
        age = MINIMUM_AGE if found.approval in {"declined", "expired"} else listing_age(ticket)
        pause = min(age, MINIMUM_AGE)
        if self._absent is None:
            if out_for >= pause:
                self._absent = asked
        elif asked - self._absent >= pause and out_for >= age:
            self._record_absent(ref, found.orders, found.positions)
            return None
        return self._told("SETTLING", ticket)

    def out_since(self, ticket: dict) -> datetime:
        """From when on the order of the last look could be at the market: since it was sent, or since it last waited for the owner's yes."""
        return self._held if ticket["ref"] == self._ref and self._held else datetime.fromisoformat(ticket["submitted_at"])

    def _record_absent(self, ref: str, orders: int, positions: int) -> None:
        with self.audit.transaction():
            self.ledger.resolve_absent(self.account, ref, failed_at=utc_now())
            self.audit.receipt("mixed_order_absent", "Neither Robinhood's list nor the holdings show an order that was sent",
                               {"ref": ref, "orders_checked": orders, "positions_checked": positions}, "warning")

    async def unlisted(self, orders: list[BrokerOrder]) -> dict | None:
        """What the status says while Robinhood's list lacks an order that it had taken, or still calls one open that has ended.
        None: there is none such.

        The missing one is ours, so the holdings can tell its fill, too: just its shares, at what they should have cost. Of one that
        they do not show nobody knows the end before its trading day is over. After ten minutes the owner is told, and nothing else
        goes out meanwhile.
        """
        ticket, bound = next(iter(self.ledger.unresolved_tickets(self.account, ("open",))), None), self.ledger.bound_order_ids(self.account)
        if ticket is not None and any(order.order_id == ticket["order_id"] for order in orders):
            ticket = None
        if ticket is None and not any(order.order_id in bound and not order_is_terminal(order) for order in orders):
            self._unlisted = None
            return None
        now = utc_now()
        self._unlisted = self._unlisted or now
        told = {"status": "SETTLING", "submitted": False, "reasons": ["ORDER_NOT_LISTED"] if now - self._unlisted >= UNCLEAR_FOR else []}
        if ticket is None or now - self._unlisted < MINIMUM_AGE:
            return told
        positions = await read_with_backoff(lambda: self.broker.get_positions(self.account))
        ends_at = session_bounds(datetime.fromisoformat(ticket["submitted_at"]), ticket["market_hours"])[1]
        if now >= ends_at + LATE_FILL and not _differing(self.ledger.inventory(self.account), positions):  # It can fill no more.
            self._record_absent(ticket["ref"], len(orders), len(positions))
            self._unlisted = None
            return None
        shares = _filled(ticket, positions, self.ledger, self.account)
        paid = next((position.average_price for position in positions if position.symbol == ticket["symbol"]), None) or 0.0
        if not shares or not (math.isclose(shares, ticket["quantity"], abs_tol=1e-8) if ticket["quantity"] is not None
                              else math.isclose(shares * paid, ticket["dollar_amount"], rel_tol=2e-2)):
            return told
        with self.audit.transaction():
            self.ledger.record_unlisted_fill(self.account, ticket["ref"], shares, seen_at=now)
            self.audit.receipt("mixed_order_held", "The holdings show the fill of an order that Robinhood took and does not list",
                               {"ref": ticket["ref"], "quantity": shares}, "warning")
        self._unlisted = None
        return None

    def failures(self) -> dict | None:
        """How many orders in a row Robinhood did not take, why not the last one, and when the next may go out: "buy", or the symbol to sell.

        What keeps one purchase away, such as too little cash, does so with every other. One sale never holds back that of another symbol.
        The night trades on another way than the day, so its failures say nothing about the day, nor the reverse.
        """
        failed = self.ledger.failures(self.account, market_stretch(utc_now(), True)[0].starts_at)
        again = {}
        for side, what in {(row["side"], row["symbol"] if row["side"] == "sell" else "buy") for row in failed}:
            at = [row["at"] for row in failed if what in {row["side"], row["symbol"]} and row["side"] == side]
            again[what] = (max(at) + failure_wait(side, len(at))).isoformat()
        return {"count": len(failed), "kind": failed[0]["kind"], "at": failed[0]["at"].isoformat(), "again": again} if failed else None

    @staticmethod
    def _told(status: str, ticket: dict) -> dict:
        return {"status": status, "submitted": False, "reasons": [f"{ticket['symbol']} {ticket['side']}"]}

    def _bind(self, ref: str, order: BrokerOrder) -> bool:
        differs = None
        try:
            with self.audit.transaction():
                try:
                    self.ledger.observe(self.account, ref, order, observed_at=utc_now(), ours=True, waited=self._held)
                except TicketDiffers as error:  # Its number is recorded, and must stay so, for it to be cancelled.
                    differs = error
                self.audit.receipt("mixed_order_found", "An order without an answer was found at Robinhood", {"ref": ref}, "warning")
        except ValueError:  # Its executions contradict each other, or do not fit what was sent.
            return False
        if differs is not None:
            raise differs
        return True

    def take_back(self, orders: list[BrokerOrder], differing: dict[str, float]) -> bool:
        """Whether an order that proved absent shows up after all. It is then looked for again, so that it is taken over
        and never sent twice. `differing` is by how much more of a symbol is held than recorded: fills may be listed first."""
        now = utc_now()
        for ticket in self.ledger.unresolved_tickets(self.account, ("resolved_absent",)):
            age = now - datetime.fromisoformat(ticket["submitted_at"])
            more = differing.get(ticket["symbol"], 0) * (1 if ticket["side"] == "buy" else -1)
            late = ACCEPTED_AGE if for_the_night(ticket) else LATE_FILL  # One of the night may fill at any hour of its day.
            if age < ACCEPTED_AGE and own_order(ticket, orders, self.ledger, self.account) is not None or age < late and more > 0:
                self.ledger.reopen(ticket["ref"])  # Not while another one is unsettled: that one ends first.
                return True
        return False
