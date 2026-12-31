"""Looks after an order until its end is known: it reads how the order stands and asks Robinhood to cancel it, if it is one of the night.

It trades nothing, so it needs no authority: a session uses it, and so does the way out of one.
"""

from __future__ import annotations

import contextlib
import sqlite3
from collections.abc import Callable
from datetime import datetime, timedelta

from grande_alpha.broker.base import order_is_terminal
from grande_alpha.domain.clock import utc_now
from grande_alpha.domain.order_models import BrokerOrder
from grande_alpha.execution.equity_ledger import NightOrder
from grande_alpha.execution.read_retry import read_with_backoff
from grande_alpha.execution.settling import named, own_order

# The end of a night order may be asked for when it has begun to fill, so its last shares, and its end itself, may be listed as
# late as this after its end was seen.
NIGHT_LAG_GRACE = timedelta(seconds=60)
ASK_AGAIN = (15, 30, 60)  # Seconds from one request to cancel to the next, the last one for every further request.
_REMEMBERED = timedelta(days=2)  # Longer than any night order can be open.


class OrderWatch:
    def __init__(self, broker, ledger, audit, account: str, *, due: Callable[[NightOrder, datetime], bool] = lambda _order, _now: True,
                 again: tuple[int, ...] = ASK_AGAIN) -> None:
        self.broker, self.ledger, self.audit, self.account = broker, ledger, audit, account
        self.strays: dict[str, NightOrder] = {}  # Open orders at Robinhood, by number, beside the one that the ledger follows.
        self.last_state = ""  # Robinhood's word for how the followed night order stood at the last look.
        self._due, self._again = due, again
        # How often the end of each order was asked for, and when last. In memory, because a full disk must not make it forget.
        self._asked: dict[str, tuple[int, datetime]] = {}

    def night_order(self) -> NightOrder | None:
        """The night order whose end is not known yet. There is only one: no other order goes out beside it."""
        return next((order for order in self.ledger.night_orders(self.account, utc_now()) if order.open), None)

    def just_ended(self) -> list[NightOrder]:
        """Night orders that ended so lately that the order list or the holdings may not agree about it yet."""
        since = utc_now()-NIGHT_LAG_GRACE
        return [order for order in self.ledger.night_orders(self.account, since) if order.ended_at and order.ended_at >= since]

    async def settle(self) -> list[BrokerOrder]:
        """Ask for the end of a night order when that is due, then read how it, or an open order of the day, stands."""
        if self.strays or self.ledger.unresolved(self.account):
            await self._cancel_when_due()
            return await self.read()
        return []

    async def read(self) -> list[BrokerOrder]:
        """The broker's order list, with the state of ours recorded, and what should be over by now asked to end."""
        orders = await read_with_backoff(lambda: self.broker.get_orders(self.account))
        if len({order.order_id for order in orders}) != len(orders):
            raise RuntimeError("Duplicate provider order identities")
        sent, known = self.ledger.night_orders(self.account, utc_now()-_REMEMBERED), self.ledger.references(self.account)
        listed = {}  # Which of Robinhood's open orders each of them is, or would be if there were two.
        for order in sent:
            own = own_order(order.ticket, orders, self.ledger, self.account) if order.order_id is None else None
            listed[order.ref] = [found for found in orders if not order_is_terminal(found) and (found is own or named(order.ticket, found, known))]
        lagging = {order.ref for order in self.just_ended()}
        for order in sent:
            if listed[order.ref] and not order.open and order.ref not in lagging and self.ledger.reopen(order.ref):
                self.audit.receipt("mixed_night_reopened", "The broker lists a night order as open that was recorded as ended",
                                   {"ref": order.ref}, "warning")
        for pending in self.ledger.unresolved_tickets(self.account, ("submitting", "unknown", "open")):
            if (found := own_order(pending, orders, self.ledger, self.account)) is not None:
                self.observe(pending["ref"], found, ours=True)
        followed = {order.order_id for order in (self.night_order(), *self.just_ended()) if order is not None}
        self.strays = {found.order_id: order for order in sent for found in listed[order.ref] if found.order_id not in followed}
        await self._cancel_when_due()
        return orders

    def observe(self, ref: str, order: BrokerOrder, *, ours: bool = False) -> None:
        self.last_state = order.state
        if self.ledger.observe(self.account, ref, order, observed_at=utc_now(), ours=ours):
            self.audit.receipt("mixed_clock_skew", "This computer's clock is ahead of the broker's; correct it",
                               {"ref": ref}, "warning")

    async def _cancel_when_due(self) -> None:
        """Ask Robinhood to cancel what should be over. No answer proves an end: only the order list does."""
        now, order = utc_now(), self.night_order()
        due = dict(self.strays)
        if order is not None and order.order_id is not None and (order.order_id in self._asked or self._due(order, now)):
            due[order.order_id] = order
        for order_id, order in due.items():
            requests, last = self._asked.get(order_id, (0, now))
            if requests and 0 <= (now-last).total_seconds() < self._again[min(requests, len(self._again))-1]:
                continue
            self._asked[order_id] = requests+1, now
            # Recorded first, so that no crash or lost answer can hide the request. A full disk must not leave the order open.
            with contextlib.suppress(sqlite3.Error):
                self.ledger.note_cancel(order.ref, now)
            try:
                answer = "accepted" if await self.broker.cancel_order(self.account, order_id) else "not accepted"
            except Exception as error:
                answer = type(error).__name__
            self.audit.receipt("mixed_night_cancel", "Asked the broker to cancel a night order",
                               {"ref": order.ref, "requests": order.asks+1, "answer": answer}, "warning")
