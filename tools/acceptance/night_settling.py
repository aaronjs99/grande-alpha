"""A night order whose answer, or the answer to its cancellation, does not say what became of it: the real engine, records and
adapter against a synthetic Robinhood, whose night orders rest until they are filled, cancelled or ended at 8 PM New York time."""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from mcp import McpError
from mcp.types import ErrorData

from grande_alpha.broker.base import LocalBrokerError
from grande_alpha.domain.policy import trading_day_began
from grande_alpha.execution.equity_execution import EquityOrderIntent
from grande_alpha.execution.mixed_engine import run_cycles
from grande_alpha.execution.settling import MINIMUM_AGE, NIGHT_AGE, REFUSED_AGE, UNCLEAR_FOR
from grande_alpha.execution.standing import NIGHT_TOOL_ARGUMENTS

from .common import require
from .engine import set_clock
from .night import ACCOUNT, _at, _NightDesk, _ticket
from .settling import TOOLS, WAYS, _Adapter, _matches, _Robinhood, _state

NIGHT_TOOLS = {name: {"type": "object", "properties": TOOLS.get(name, {}).get("properties", {}) | {argument: {"type": "string"} for argument in arguments}}
               for name, arguments in NIGHT_TOOL_ARGUMENTS.items()}
STEP = 10  # Seconds from one check to the next.


class _NightRobinhood(_Robinhood):
    """An order of the day fills at once. What rests at night can still fill, so nothing may be sent beside it."""

    def __init__(self, clock: list) -> None:
        super().__init__(clock)
        self.cancelling, self.cancels, self.beside = "cancelled", [], []  # `cancelling` says what a request to cancel does.
        self.references = set()

    def resting(self) -> list[dict]:
        for row in self.orders:
            if row["state"] in {"queued", "partially_filled"} and datetime.fromisoformat(row["created_at"]) < trading_day_began(self.clock[0]):
                self.end(row)
        return [row for row in self.orders if row["state"] in {"queued", "partially_filled"}]

    def get_equity_orders(self, account_number, cursor=None):
        self.resting()
        return super().get_equity_orders(account_number, cursor)

    def get_equity_tradability(self, account_number, symbols):
        return {"results": [{"symbol": symbol, "tradeable": True, "all_day_tradability": "tradable"} for symbol in symbols]}

    def place_equity_order(self, account_number, ref_id, **ticket):
        if self.resting() or ref_id in self.references:
            self.beside.append((ref_id, ticket))
        self.references.add(ref_id)
        self.fills = ticket["market_hours"] == "regular_hours"
        return super().place_equity_order(account_number, ref_id, **ticket)

    def book(self, reference, ticket, *arguments, **options) -> dict:
        row = super().book(reference, ticket, *arguments, **options)
        row["price"] = ticket.get("limit_price")
        return row

    def take(self, shares: float) -> None:
        """Somebody trades so many shares of the last order at its price."""
        row = self.orders[-1]
        filled, signed = float(row["cumulative_quantity"]) + shares, shares if row["side"] == "buy" else -shares
        row |= {"state": "filled" if filled == float(row["quantity"]) else "partially_filled", "average_price": row["price"], "cumulative_quantity": str(filled),
                "executions": [*row["executions"], {"id": f"part-{row['id']}-{filled}", "quantity": str(shares), "price": row["price"], "fees": "0",
                                                    "timestamp": self.clock[0].isoformat()}]}
        self.positions[row["symbol"]] = self.positions.get(row["symbol"], 0) + signed
        self.cash -= signed * float(row["price"])

    @staticmethod
    def end(row: dict) -> None:
        row["state"] = "partially_filled_rest_cancelled" if row["executions"] else "cancelled"

    def cancel_equity_order(self, account_number, order_id):
        self.cancels.append(self.clock[0])
        row = next(row for row in self.orders if row["id"] == order_id)
        if self.cancelling == "filled":
            self.take(float(row["quantity"]) - float(row["cumulative_quantity"]))
        elif self.cancelling in {"cancelled", "unanswered"}:
            self.end(row)
        if self.cancelling in {"unanswered", "lost"}:
            raise McpError(ErrorData(code=408, message="Timed out while waiting for response"))
        return self.words if self.cancelling == "error" else {"accepted": self.cancelling in {"cancelled", "late"}}


class _Desk(_NightDesk):
    """The loop of a session, one check after the other. By day it sends the market orders of the day."""

    server: _NightRobinhood

    def start(self, strategy=None) -> None:
        super().start(strategy)
        tonight = self.engine._ticket

        def ticket(*arguments):
            if arguments[-1]:
                return tonight()
            amount = {"quantity": self.wanted.quantity} if self.wanted.side == "sell" else {"dollar_amount": 80.0}
            return EquityOrderIntent(str(uuid.uuid4()), "TQQQ", self.wanted.side, "fixture", created_at=self.clock[0], **amount)

        self.engine._ticket = ticket

    async def turn(self, seconds: float = STEP) -> str:
        self.advance(seconds=seconds)
        if (looked := await self.engine.settle()) is not None:
            return looked["status"]
        if self.engine.night_order():
            await self.engine.settle_night_order()
        return (await self.engine.cycle({"stock_risk": []}, {}))["status"]

    async def until(self, done: Callable[[], bool], what: str, *, most: timedelta) -> tuple[timedelta, set[str]]:
        """How long it takes, and what the status says meanwhile."""
        began, told = self.clock[0], set()
        while not done():
            require(self.clock[0] - began <= most, f"{what} did not happen within {most}: {told}")
            told.add(await self.turn())
        return self.clock[0] - began, told

    def settled(self) -> bool:
        return not self.ledger.unresolved(ACCOUNT)

    def day(self, day: str) -> tuple[int, float]:
        usage = self.ledger.daily_usage(ACCOUNT, day)
        return usage["orders"], round(usage["notional"], 2)


@contextlib.asynccontextmanager
async def _night(directory: Path, clock: list, name: str, at: str = "11-04 22:00", **limits):
    server = _NightRobinhood(clock)
    adapter = _Adapter(server)
    adapter.offered |= NIGHT_TOOLS
    desk = _Desk(directory / name, clock, at, broker=adapter, **limits)
    desk.server = server
    try:
        await adapter.connect()
        yield desk
        require(not server.beside, f"{name}: sent beside an order that may fill, or sent twice: {server.beside}")
    finally:
        await adapter.disconnect()
        desk.close()


async def _ways(directory: Path, clock: list) -> None:
    """Each way an answer can fail, for an order that rests, that is taken in part or whole, and for one that never arrived."""
    ways = WAYS | {"refused": {"answer": "error", "words": "Not enough buying power."}}
    for name, setup in ways.items():
        for reference, taken in ((None, 0), ("another-reference", 1), ("", 2), (None, 1)):
            async with _night(directory, clock, f"{name}-{reference}-{taken}") as desk:
                server = desk.server
                vars(server).update(setup, reference=reference)
                require(await desk.turn() == "SETTLING" and _state(desk) == ["unknown"], f"A night order with the answer {name} ended the session")
                sent = clock[0]
                vars(server).update(answer="order", changes={}, reference=None)
                if taken:
                    server.take(taken)
                require(await desk.turn() == ("WAITING_ON_POSITION" if taken == 2 else "WAITING_ON_ORDER"), f"A night order was not found at once: {name}, {reference!r}")
                desk.wanted = None
                await desk.until(desk.settled, f"The end of the order after {name}", most=timedelta(minutes=2))
                asked = [(at - sent).total_seconds() for at in server.cancels]
                require(asked == ([] if taken == 2 else [60]), f"An order that was found after {name} was cancelled after {asked} seconds")
                require(_state(desk) == ["terminal"] and _matches(desk) and desk.engine.failures() is None and desk.used() == (int(taken > 0), 80.01 * taken),
                        f"It was recorded wrongly after {name}: {_state(desk)}, {desk.used()}")
                desk.wanted = _ticket("sell", taken) if taken else _ticket("buy", 2.0)
                waited, _ = await desk.until(lambda server=server: len(server.placed) == 2, f"The next order after {name}", most=timedelta(minutes=6))
                require(taken or waited >= timedelta(minutes=4, seconds=50), "An order that nobody took was repeated at once")

        async with _night(directory, clock, f"{name}-absent") as desk:
            server = desk.server
            vars(server).update(setup, arrives=False)
            require(await desk.turn() == "SETTLING", f"A night order with the answer {name} ended the session")
            sent, age = clock[0], REFUSED_AGE if name == "refused" else NIGHT_AGE
            _, told = await desk.until(desk.settled, f"The end of an order that never arrived after {name}", most=age + timedelta(minutes=1))
            require(clock[0] - sent >= age and told <= {"SETTLING", "WAITING_TO_RETRY"} and _state(desk) == ["resolved_absent"],
                    f"After {name} it counts as absent {clock[0] - sent} after its sending: {told}")
            require(desk.used() == (1, 160.02) and desk.engine.failures()["count"] == 1 and not server.cancels, f"An absent order used {desk.used()}")
            settled = clock[0]
            vars(server).update(answer="order", arrives=True, changes={})
            await desk.until(lambda server=server: len(server.placed) == 2, f"The next order after {name}", most=timedelta(minutes=6))
            require(clock[0] - settled >= timedelta(minutes=5) - timedelta(seconds=STEP), "An order that failed was repeated at once")


async def _cancels(directory: Path, clock: list) -> None:
    """Whatever a request to cancel is answered, only the order list tells the end. Nothing else goes out before."""
    for answer in ("order", "timeout"):
        for way in ("unanswered", "filled", "lost", "late", "refused", "error"):
            for taken in (0, 1):
                async with _night(directory, clock, f"{answer}-{way}-{taken}") as desk:
                    server = desk.server
                    server.answer, server.cancelling = answer, way
                    require(await desk.turn() == ("RESPONSE_RECORDED" if answer == "order" else "SETTLING"), "A night order was not sent")
                    sent = clock[0]
                    if taken:
                        server.take(taken)
                    if way in {"lost", "late", "refused", "error"}:  # Nothing came of it, so it is asked for again and again.
                        while clock[0] - sent < timedelta(minutes=5):
                            require(await desk.turn(5) == "WAITING_ON_ORDER", f"A request to cancel that was {way} ended the session")
                        server.cancelling = "cancelled"
                    desk.wanted = None
                    await desk.until(desk.settled, f"The end after a request that was {way}", most=timedelta(minutes=2))
                    asked = [(at - sent).total_seconds() for at in server.cancels]
                    require(asked == ([60] if way in {"unanswered", "filled"} else [60, 75, 105, 165, 225, 285, 350]), f"{way}: the end was asked for after {asked} seconds")
                    held = 2 if way == "filled" else taken
                    require(_matches(desk) and server.positions.get("TQQQ", 0) == held and desk.used() == (int(held > 0), 80.01 * held),
                            f"{way}: the end of the order was recorded as {desk.used()}, {desk.ledger.inventory(ACCOUNT)}")


async def _bells(directory: Path, clock: list) -> None:
    """The day begins, the night begins, or a new trading day begins while the fate of an order is open."""
    # 9:30 AM. It may rest through the whole day, so nothing goes out before it is found, and then it ends at once.
    for taken in (0, 1, 2):
        async with _night(directory, clock, f"opening-{taken}", "11-05 09:24:40") as desk:
            server = desk.server
            vars(server).update(answer="timeout", listed=False)
            require(await desk.turn() == "SETTLING", "A night order without an answer ended the session")
            if taken:
                server.take(taken)
            _, told = await desk.until(lambda: clock[0] >= _at("11-05 09:33"), "9:33 AM", most=timedelta(minutes=10))
            require(told == {"SETTLING"}, f"Across the opening the status says {told}")
            vars(server).update(answer="order", listed=True)
            desk.wanted = _ticket("sell", taken) if taken else _ticket("buy", 2.0)
            await desk.until(lambda server=server: len(server.placed) == 2, "The first order of the day", most=timedelta(minutes=2))
            require(server.placed[1]["market_hours"] == "regular_hours" and len(server.cancels) == int(taken < 2) and _state(desk)[0] == "terminal",
                    f"The night order ended as {_state(desk)} after {len(server.cancels)} requests")
            desk.wanted = None
            await desk.until(desk.settled, "The fill of the day", most=timedelta(minutes=2))
            require(_matches(desk), "The day began with wrong holdings")

    # What the night bought is sold as soon as it is proved that the last night order never arrived.
    async with _night(directory, clock, "sale", "11-04 22:00") as desk:
        server = desk.server
        await desk.turn()
        server.take(2.0)
        desk.wanted = None
        await desk.until(desk.settled, "The purchase", most=timedelta(minutes=1))
        desk.go("11-05 09:24:40")
        vars(server).update(answer="timeout", arrives=False)
        desk.wanted = _ticket("sell", 2.0)
        require(await desk.turn() == "SETTLING", "A sale without an answer ended the session")
        vars(server).update(answer="order", arrives=True)
        await desk.until(lambda: len(server.placed) == 3, "The sale of the day", most=timedelta(minutes=17))
        require(server.placed[2]["market_hours"] == "regular_hours" and clock[0] < _at("11-05 09:42"), f"It was sold at {clock[0]}")
        desk.wanted = None
        await desk.until(desk.settled, "The fill of the sale", most=timedelta(minutes=1))
        require(_matches(desk) and not server.positions["TQQQ"], "The sale was recorded wrongly")

    # 4 PM. An order of the day that did or did not arrive, and the first one of the night after it.
    for arrives in (True, False):
        async with _night(directory, clock, f"close-{arrives}", "11-04 15:59:40") as desk:
            server = desk.server
            vars(server).update(answer="timeout", arrives=arrives, listed=False)
            require(await desk.turn() == "SETTLING" and server.placed[0]["market_hours"] == "regular_hours", "An order without an answer ended the session")
            sent = clock[0]
            for _ in range(2):
                require(await desk.turn(15) == "SETTLING", "At 4 PM the order was forgotten")
            vars(server).update(answer="order", arrives=True, listed=True)
            await desk.until(lambda server=server: len(server.placed) == 2, "The first order of the night", most=timedelta(minutes=8))
            require(_state(desk)[0] == ("terminal" if arrives else "resolved_absent") and server.placed[1]["market_hours"] == "all_day_hours"
                    and (arrives or clock[0] - sent >= MINIMUM_AGE + timedelta(minutes=5) - timedelta(seconds=STEP)), f"The day ended with {_state(desk)}")
            desk.wanted = None
            await desk.until(desk.settled, "The end of the night order", most=timedelta(minutes=2))
            require(_matches(desk), "The night began with wrong holdings")

    # 8 PM. Robinhood ends what rests, the order counts to the day of its sending, and the new day has its own.
    for arrives, taken in ((True, 0), (True, 1), (False, 0)):
        async with _night(directory, clock, f"new-day-{arrives}-{taken}", "11-04 19:54:40", max_orders=1) as desk:
            server = desk.server
            vars(server).update(answer="timeout", arrives=arrives, listed=False)
            require(await desk.turn() == "SETTLING", "A night order without an answer ended the session")
            if taken:
                server.take(taken)
            await desk.until(lambda: clock[0] >= _at("11-04 20:01"), "8:01 PM", most=timedelta(minutes=7))
            require(_state(desk) == ["unknown"] and desk.day("2026-11-04") == (1, 160.02) and desk.used() == (0, 0), "The order counts to the new day")
            vars(server).update(answer="order", arrives=True, listed=True)
            await desk.until(lambda server=server: len(server.placed) == 2, "The order of the new day", most=timedelta(minutes=16))
            counted = (1, 80.01) if taken else (0, 0) if arrives else (1, 160.02)
            require(desk.day("2026-11-04") == counted and desk.used() == (1, 160.02) and not server.cancels, f"The last day counts {desk.day('2026-11-04')}")
            desk.wanted = None
            await desk.until(desk.settled, "The end of the second order", most=timedelta(minutes=2))
            require(_matches(desk), "The new day began with wrong holdings")


async def _later(directory: Path, clock: list) -> None:
    """What becomes known late: the owner's yes, an order that seemed absent, one of an earlier session, and one that is not listed."""
    for end in ("approved", "declined"):
        async with _night(directory, clock, f"yes-{end}") as desk:
            server = desk.server
            server.answer = "approval"
            require(await desk.turn() == "SETTLING", "A night order that needs a yes ended the session")
            for _ in range(130):
                require(await desk.turn() == "WAITING_FOR_YES", "The status does not say that a night order waits for the owner")
            waited, asked = clock[0], server.approvals[-1]
            asked["state"], server.answer = end, "order"
            if end == "approved":
                server.fills = False
                server.book(asked["approval_id"], server.placed[-1])
            desk.wanted = None
            await desk.until(desk.settled, f"The end of an order that was {end}", most=timedelta(minutes=2))
            require(_state(desk) == ["terminal" if end == "approved" else "resolved_absent"] and clock[0] - waited >= timedelta(minutes=1)
                    and len(server.cancels) == int(end == "approved"), f"An order that was {end} ended as {_state(desk)} after {clock[0] - waited}")

    for listed_after, taken in ((16, 0), (18, 1), (400, 1)):  # Minutes. Fills may show in the holdings alone, at any hour of its day.
        async with _night(directory, clock, f"late-{listed_after}-{taken}") as desk:
            server = desk.server
            vars(server).update(answer="timeout", listed=False)
            require(await desk.turn() == "SETTLING", "A night order without an answer ended the session")
            desk.wanted = None
            await desk.until(desk.settled, "The finding that it is absent", most=timedelta(minutes=16))
            require(_state(desk) == ["resolved_absent"], "An order that was never listed is not absent")
            desk.advance(minutes=listed_after - 15)
            if taken:
                server.take(taken)
                require(await desk.turn() == "SETTLING" and _state(desk) == ["unknown"], "Shares of an order that seemed absent were not looked for")
            server.listed = True
            await desk.until(lambda desk=desk: _state(desk) == ["terminal"], "The end of an order that seemed absent", most=timedelta(minutes=1))
            require(len(server.cancels) == 1 and _matches(desk) and desk.engine.failures() is None, "A late order was not taken over and ended")

    async with _night(directory, clock, "restart") as desk:
        server = desk.server
        server.answer = "timeout"
        require(await desk.turn() == "SETTLING", "A night order without an answer ended the session")
        desk.engine.stop()
        desk.start()
        desk.wanted = None
        await desk.turn()
        require(len(server.cancels) == 1 and desk.settled(), "The next session did not end what the last one had lost")

    # Under our reference and with another price: its number is kept, the session ends, and so does the order.
    async with _night(directory, clock, "other-price") as desk:
        server = desk.server
        server.answer = "timeout"
        require(await desk.turn() == "SETTLING", "A night order without an answer ended the session")
        server.orders[-1]["price"] = "80.0200"
        try:
            told = await desk.turn()
        except LocalBrokerError as error:
            require("another price" in str(error) and desk.engine.authority_id is None, f"It is told as {error}")
        else:
            raise AssertionError(f"An order with another price did not end the session: {told}")
        for _ in range(2):
            await desk.engine.settle_night_order()
        require(len(server.cancels) == 1 and desk.settled(), "An order with another price stayed open")

    # Robinhood took it and stops listing it. It is looked for, and after ten minutes the owner is asked.
    for back in (True, False):
        async with _night(directory, clock, f"unlisted-{back}") as desk:
            server = desk.server
            require(await desk.turn() == "RESPONSE_RECORDED", "A night order was not sent")
            server.listed, server.cancelling = False, "lost"
            gone = clock[0] + timedelta(seconds=STEP)
            while clock[0] < gone + UNCLEAR_FOR - timedelta(seconds=STEP):
                require((told := await desk.turn()) in {"SETTLING", "WAITING_ON_ORDER"}, f"An order that is not listed is told as {told}")
            require(server.cancels and told == "SETTLING", f"An order with a known number was not cancelled while it was not listed: {told}")
            if back:
                server.listed, server.cancelling, desk.wanted = True, "cancelled", None
                await desk.until(desk.settled, "The end of an order that is listed again", most=timedelta(minutes=2))
                continue
            try:
                for _ in range(6):
                    told = await desk.turn()
            except RuntimeError as error:
                require("Resolve the order" in str(error) and not desk.settled(), f"The owner is told {error}")
            else:
                raise AssertionError(f"An order that is not listed for ten minutes is told as {told}")


async def _weekend(directory: Path, clock: list) -> None:
    """The market closes on Friday while the fate of an order is open. It is looked for all the same."""
    async with _night(directory, clock, "friday", "11-06 19:54") as desk:
        server, told, source = desk.server, [], AsyncMock()
        vars(server).update(answer="timeout", listed=False)
        require(await desk.turn() == "SETTLING", "A night order without an answer ended the session")
        server.take(1.0)

        def report(result):
            told.append(result["status"])
            desk.advance(seconds=30)
            server.listed = clock[0] >= _at("11-06 20:02")

        desk.go("11-06 20:00")
        session = asyncio.create_task(run_cycles(desk.engine, source, poll_seconds=.01, cycle_reporter=report))
        async with asyncio.timeout(20):
            while "SETTLED" not in told and not session.done():
                await asyncio.sleep(.02)
        require(not session.done() and set(told[:-1]) == {"SETTLING"} and _state(desk) == ["terminal"] and _matches(desk) and not source.called,
                f"On Friday evening the status said {told}")
        session.cancel()
        await asyncio.gather(session, return_exceptions=True)


async def check_night_settling(directory: Path) -> None:
    clock = [_at("11-04 22:00").astimezone(UTC)]

    async def immediate(_seconds):
        return None

    with set_clock(clock) as patches:
        for name in ("execution.day_records", "execution.worker_control"):
            patches.enter_context(patch(f"grande_alpha.{name}.utc_now", new=lambda: clock[0]))
        patches.enter_context(patch("grande_alpha.execution.read_retry.asyncio", new=SimpleNamespace(sleep=immediate)))
        for scenario in (_ways, _cancels, _bells, _later, _weekend):
            place = directory / scenario.__name__
            place.mkdir()
            await scenario(place, clock)
