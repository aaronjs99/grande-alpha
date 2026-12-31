"""An order whose answer does not say what became of it: the real engine, records and adapter against a synthetic Robinhood."""

from __future__ import annotations

import asyncio
import contextlib
import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from mcp import McpError
from mcp.types import ErrorData

from grande_alpha.broker.permissions import VerifiedBrokerEligibility
from grande_alpha.broker.robinhood_mcp import RobinhoodMCPBroker
from grande_alpha.execution.day_records import read_day
from grande_alpha.execution.mixed_engine import run_cycles
from grande_alpha.execution.session_runtime import BrokerSessionRuntime
from grande_alpha.execution.session_worker import SessionWorker
from grande_alpha.execution.settling import ACCEPTED_AGE, CLOCK_SKEW, MINIMUM_AGE, UNCLEAR_FOR, own_order
from grande_alpha.execution.standing import REQUIRED_TOOL_ARGUMENTS, ROBINHOOD_URL
from grande_alpha.execution.worker_control import WorkerControlStore, left_behind

from .common import rejected, require
from .engine import _EngineFixture, set_clock

ACCOUNT = "FIXTURE-1234"
PRIVATE = "PRIVATE sentence about account 987654321"
TOOLS = {name: {"type": "object", "properties": {argument: {"type": "array" if argument == "symbols" else "string"}
                                                for argument in arguments}} for name, arguments in REQUIRED_TOOL_ARGUMENTS.items()}
# The answers to an order, of the day or of the night, that do not say what became of it.
WAYS = {"null": {"answer": "null"}, "timeout": {"answer": "timeout"}, "lost": {"answer": "lost"}, "error": {"answer": "error"},
        "broken": {"answer": "broken"}, "busy": {"answer": "error", "words": "503 Service Unavailable"},
        "side": {"changes": {"side": "sell"}}, "unreadable": {"changes": {"created_at": None}}}


class _Robinhood:
    """What Robinhood's trading tools answer, in the documented forms. `answer` says how it answers an order."""

    def __init__(self, clock: list) -> None:
        self.clock, self.cash, self.positions, self.orders, self.approvals = clock, 1000.0, {}, [], []
        self.prices = {"TQQQ": (79.99, 80.01), "SQQQ": (19.995, 20.005), "QQQ": (600.0, 600.02)}
        self.answer, self.arrives, self.fills, self.listed, self.required = "order", True, True, True, False
        self.reference, self.words, self.changes = None, PRIVATE, {}  # `reference` stands in place of ours, as after an approval.
        self.placed, self.asked, self.lists = [], [], []

    async def call_tool(self, name, arguments, read_timeout_seconds):
        self.asked.append(name)
        data = getattr(self, name)(**arguments)
        if isinstance(data, str):
            return SimpleNamespace(isError=True, content=[SimpleNamespace(type="text", text=data)])
        return SimpleNamespace(isError=False, structuredContent={"data": data, "guide": "fixture"}, content=[])

    def get_accounts(self):
        return {"accounts": [{"account_number": ACCOUNT, "type": "cash", "state": "active", "agentic_allowed": True}]}

    def get_portfolio(self, account_number):
        total = self.cash + sum(quantity * self.prices[symbol][0] for symbol, quantity in self.positions.items())
        return {"total_value": str(total), "cash": str(self.cash), "buying_power": {"buying_power": str(self.cash)}}

    def get_equity_positions(self, account_number):
        return {"positions": [{"symbol": symbol, "quantity": str(quantity), "shares_available_for_sells": str(quantity)}
                              for symbol, quantity in self.positions.items() if quantity], "next": None}

    def get_equity_orders(self, account_number, cursor=None):
        self.lists.append(self.clock[0])
        return {"orders": [dict(row) for row in reversed(self.orders)] if self.listed else [], "next": None}

    def quote(self, symbol):
        stamp = (self.clock[0] - timedelta(seconds=.02)).isoformat()
        bid, ask = self.prices[symbol]
        return {"symbol": symbol, "has_traded": True, "state": "active", "bid_price": str(bid), "ask_price": str(ask),
                "last_trade_price": str(bid), "venue_bid_time": stamp, "venue_ask_time": stamp, "venue_last_trade_time": stamp}

    def get_equity_quotes(self, symbols):
        return {"results": [{"quote": self.quote(symbol)} for symbol in symbols]}

    def get_equity_tradability(self, account_number, symbols):
        return {"results": [{"symbol": symbol, "tradeable": True} for symbol in symbols]}

    def review_equity_order(self, account_number, **ticket):
        return {**ticket, "order_checks": {"alert": None}, "quote_data": self.quote(ticket["symbol"])}

    def get_trade_approvals(self, account_number, approval_ids=None, cursor=None):
        return {"approvals": [dict(row) for row in self.approvals if (row["approval_id"] in approval_ids if approval_ids
                                                                      else row.get("state") == "pending")], "next": None}

    def get_trade_approval_setting(self, account_number):
        return {"setting": {"account_number": account_number, "human_must_approve_trades": self.required, "updated_at": None}}

    def place_equity_order(self, account_number, ref_id, **ticket):
        self.placed.append(ticket)
        if self.answer == "approval":
            number = f"approval-{len(self.placed)}"
            self.approvals.append({"approval_id": number, "state": "pending", "created_at": self.clock[0].isoformat()} | ticket)
            return {"order": None, "approval": {"approval_id": number, "state": "pending"}}
        if self.arrives:
            self.book(ref_id if self.reference is None else self.reference, ticket)
        if self.answer == "timeout":
            raise McpError(ErrorData(code=408, message="Timed out while waiting for response"))
        if self.answer == "lost":
            raise ConnectionResetError("fixture")
        if self.answer == "broken":
            raise McpError(ErrorData(code=-32000, message=self.words))
        if self.answer == "error":
            return self.words
        return {"order": None if self.answer == "null" else self.orders[-1] | self.changes}

    def book(self, reference, ticket, placed_by="agentic", age=timedelta(0)) -> dict:
        """List an order, and fill it at the shown price if fills are on."""
        dollars, shares = ticket.get("dollar_amount"), ticket.get("quantity")
        self.orders.append({
            "id": f"order-{len(self.orders)}", "ref_id": reference, "symbol": ticket["symbol"], "side": ticket["side"], "type": ticket["type"],
            "state": "queued", "quantity": shares or "0.000000", "dollar_based_amount": dollars and {"amount": dollars, "currency_code": "USD"},
            "time_in_force": ticket["time_in_force"], "market_hours": ticket["market_hours"], "average_price": None,
            "created_at": (self.clock[0] - age).isoformat(), "cumulative_quantity": "0", "executions": [],
            "placed_agent": placed_by, "agent_initiated": True})
        if self.fills:
            self.fill(self.orders[-1])
        return self.orders[-1]

    def fill(self, row) -> None:
        price = self.prices[row["symbol"]][row["side"] == "buy"]
        quantity = round(float(row["dollar_based_amount"]["amount"]) / price if row["dollar_based_amount"] else float(row["quantity"]), 6)
        row |= {"state": "filled", "average_price": str(price), "cumulative_quantity": str(quantity), "executions": [
            {"id": f"fill-{row['id']}", "quantity": str(quantity), "price": str(price), "fees": "0", "timestamp": self.clock[0].isoformat()}]}
        signed = quantity if row["side"] == "buy" else -quantity
        self.positions[row["symbol"]] = round(self.positions.get(row["symbol"], 0) + signed, 6)
        self.cash -= signed * price


class _Adapter(RobinhoodMCPBroker):
    """GRANDE's own adapter with its request queue. Only the network and the sign-in are left out."""

    def __init__(self, server: _Robinhood, *, tools=("get_trade_approvals", "get_trade_approval_setting")) -> None:
        super().__init__(ROBINHOOD_URL, allow_interactive_auth=False)
        self.server, self.prices, self.opened = server, server.prices, 0
        self.offered = TOOLS | {name: {"type": "object"} for name in tools}
        self.eligibility = VerifiedBrokerEligibility(self)

    async def _session_owner(self, ready, interactive):
        self.opened += 1
        self._tools = dict(self.offered)
        self._tool_contracts = {name: {"name": name, "inputSchema": schema} for name, schema in self.offered.items()}
        self._connected = self._accepting_calls = True
        ready.set_result(None)
        try:
            await self._serve_requests(self.server)
        finally:
            self._lost, self._connected, self._accepting_calls = True, False, False
            self._forget_tools()
            self._fail_pending_requests()


@contextlib.asynccontextmanager
async def _trading(directory: Path, clock: list, name: str, *, tools=("get_trade_approvals", "get_trade_approval_setting"), **limits):
    server = _Robinhood(clock)
    adapter = _Adapter(server, tools=tools)
    desk = _EngineFixture(directory / name, clock, broker=adapter, **limits)
    desk.server = server
    try:
        await adapter.connect()
        desk.trend(.006)
        yield desk
    finally:
        await adapter.disconnect()
        desk.close()


async def _settle(desk, *, seconds: float = 15, most: int = 100) -> list[str]:
    """Look again and again as the engine does, until the order is settled, and return what the status said meanwhile."""
    told = []
    while (looked := await desk.engine.settle()) is not None:
        told.append(looked["status"])
        require(len(told) < most and looked["submitted"] is False, f"An order did not settle: {told[-3:]}")
        desk.advance(seconds=seconds)
    return told


def _state(desk) -> list[str]:
    return [row["state"] for row in desk.ledger._db.execute("SELECT state FROM equity_v1_intents ORDER BY rowid")]


def _matches(desk) -> bool:
    """Whether the records hold what Robinhood holds, and every order was sent once."""
    actual = {symbol: quantity for symbol, quantity in desk.server.positions.items() if quantity}
    return {symbol: round(quantity, 6) for symbol, quantity in desk.ledger.inventory(ACCOUNT).items() if quantity} == actual


async def _settling_ways(directory: Path, clock: list) -> None:
    """Each way an answer can fail to say what became of the order, for an order that arrived and for one that did not."""
    for name, setup in (WAYS | {"amount": {"changes": {"dollar_based_amount": {"amount": "7.00"}}}}).items():
        # Robinhood lists it under our reference, under one that we do not know, or under none.
        for reference in (None, "another-reference", ""):
            async with _trading(directory, clock, f"{name}-{reference}") as desk:
                server = desk.server
                vars(server).update(setup, reference=reference)
                opened = desk.broker.opened
                await desk.cycle("SETTLING", f"An order with the answer {name} ended the session")
                require(_state(desk) == ["unknown"] and len(server.placed) == 1, f"The order was not kept as unknown: {name}")
                require(desk.broker._worker.done() is (name in {"timeout", "lost"}), f"{name} left the wrong connection")
                require(await _settle(desk) == [], f"An order that Robinhood lists was not found at once: {name}, {reference!r}")
                require(desk.broker.opened - opened == int(name in {"timeout", "lost"}), f"{name} opened the wrong connections")
                require(_state(desk) == ["terminal"] and _matches(desk) and desk.engine.failures() is None, f"It was recorded wrongly: {name}")
                require(len(desk.receipts("mixed_order_found")) == 1 and len(desk.receipts("mixed_order")) == 1, "No receipt tells of it")
                vars(server).update(answer="order", changes={}, reference=None)
                desk.advance(minutes=1)
                desk.trend(.006)
                await desk.cycle("NO_TICKET", f"The session did not go on after {name}")
                desk.trend(-.006)
                await desk.cycle("RESPONSE_RECORDED", f"What was found after {name} could not be sold")
                require(len(server.placed) == 2 and _matches(desk), "The sale was wrong")

    for name, setup, soonest, latest in (
            ("null", {"answer": "null"}, 120, 150), ("timeout", {"answer": "timeout"}, 120, 150), ("lost", {"answer": "lost"}, 120, 150),
            *((f"gateway-{number}", {"answer": answer, "words": words}, 120, 150) for number, words in enumerate((
                PRIVATE, "503 Service Unavailable", "upstream connect error or disconnect/reset before headers", "rpc error: code = Unavailable",
                "context canceled", "unexpected EOF", "request canceled while waiting for response")) for answer in ("error", "broken")),
            ("error", {"answer": "error", "words": "Not enough buying power."}, 30, 60),
            ("broken", {"answer": "broken", "words": "The market is closed."}, 30, 60)):
        async with _trading(directory, clock, f"absent-{name}-{setup['answer']}") as desk:
            server = desk.server
            vars(server).update(setup, arrives=False)
            await desk.cycle("SETTLING", f"An order with the answer {name} ended the session")
            sent = clock[0]
            server.lists.clear()
            require(set(await _settle(desk)) == {"SETTLING"} and _state(desk) == ["resolved_absent"], f"It did not prove absent: {name}")
            took = (clock[0] - sent).total_seconds()
            require(soonest <= took <= latest, f"An order with the answer {name} proved absent after {took} seconds")
            gap = MINIMUM_AGE if soonest == 120 else timedelta(seconds=15)
            require(any(first - sent >= gap and server.lists[-1] - first >= gap for first in server.lists), "The two lists were too close")
            failed = desk.engine.failures()
            require(failed["count"] == 1 and set(failed["again"]) == {"buy"}, f"The failure was not counted: {failed}")
            require(len(server.placed) == 1 and len(desk.receipts("mixed_order_absent")) == 1, "No receipt tells of the absent order")
            require(desk.ledger.daily_usage(ACCOUNT, "2026-11-04")["orders"] == 1, "An absent order no longer counts for the day")

    # The list may describe the order in its own way: another route, or only the shares that were bought for the dollars.
    for reference in (None, "another-reference"):
        async with _trading(directory, clock, f"described-{reference}") as desk:
            server = desk.server
            vars(server).update(answer="null", reference=reference)
            await desk.cycle("SETTLING", "An order without an answer ended the session")
            row = server.orders[-1]
            row |= {"type": "limit", "market_hours": "extended_hours", "dollar_based_amount": None, "quantity": row["cumulative_quantity"]}
            require(await _settle(desk) == [] and _state(desk) == ["terminal"] and _matches(desk), "An order that is listed in another way was not found")
            vars(server).update(answer="order", reference=None)
            desk.advance(minutes=1)
            desk.trend(-.006)
            await desk.cycle("RESPONSE_RECORDED", "What was found could not be sold")
            require(_matches(desk), "The sale was wrong")

    # Right after a fill its fee may be missing, its times a moment apart, and the order listed with a part of its fill.
    async with _trading(directory, clock, "first-moment") as desk:
        server, whole = desk.server, {}
        book = server.book

        def early(*arguments, **options):
            row = book(*arguments, **options)
            fill = row["executions"][0]
            whole.update(state="filled", executions=[fill | {"fees": "0.01"}], last_transaction_at=fill["timestamp"])
            before = (clock[0] - timedelta(milliseconds=300)).isoformat()
            row |= {"state": "partially_filled", "executions": [fill | {"fees": None, "timestamp": before}], "last_transaction_at": ""}
            return row

        server.book = early
        await desk.cycle("RESPONSE_RECORDED", "A fill without a fee was not recorded")
        row = server.orders[0]
        desk.advance(minutes=1)
        desk.trend(.006)
        row["executions"] = None
        await desk.cycle("READ_UNAVAILABLE", "An order that is listed with a part of its fill ended the session")
        row |= whole
        await desk.cycle("NO_TICKET", "A fee that came later ended the session")
        with contextlib.closing(sqlite3.connect(desk.directory / "grande_alpha.db")) as db:
            require(db.execute("SELECT fee,executed_at FROM equity_v1_fills").fetchall() == [(.01, whole["last_transaction_at"])],
                    "The fee that came later was not recorded")
        require(_matches(desk) and len(server.placed) == 1, "It was recorded wrongly")

    # A reference of its own in a good answer is the normal case of Robinhood, and no trouble at all.
    async with _trading(directory, clock, "foreign-reference") as desk:
        desk.server.reference = "approval-of-its-own"
        await desk.cycle("RESPONSE_RECORDED", "An order placed under the id of its approval was not recognised")
        desk.advance(minutes=1)
        desk.trend(.006)
        await desk.cycle("NO_TICKET", "An order placed under the id of its approval did not reconcile")
        require(await desk.engine.settle() is None and _matches(desk), "It was recorded wrongly")

    # The same purchase twice within a minute: the first, which GRANDE knows, is not taken for the second, which never arrived.
    async with _trading(directory, clock, "same-twice", max_order_usd=20) as desk:
        desk.server.reference = "approval-of-its-own"
        await desk.cycle("RESPONSE_RECORDED", "The first purchase failed")
        desk.advance(seconds=40)
        desk.trend(.006)
        vars(desk.server).update(answer="timeout", arrives=False)
        await desk.cycle("SETTLING", "The second purchase ended the session")
        require(desk.server.placed[0] == desk.server.placed[1], "The two purchases differ")
        await _settle(desk)
        require(_state(desk) == ["terminal", "resolved_absent"] and _matches(desk), f"One order stood for two: {_state(desk)}")


async def _settling_approvals(directory: Path, clock: list) -> None:
    """While Robinhood waits for the owner's yes nothing is sent. Then the order is taken over, or is absent."""
    for end in ("approved", "declined", "expired"):
        for answer in ("named", "bare", "refused"):  # Without the id in the answer the list of what waits has to do.
            async with _trading(directory, clock, f"approval-{end}-{answer}") as desk:
                server = desk.server
                server.answer = "approval"
                place = server.place_equity_order
                if answer == "bare":
                    server.place_equity_order = lambda place=place, **ticket: place(**ticket) | {"approval": None}
                    # Without an id only what waits is listed, so a request without a state waits.
                    server.get_trade_approvals = lambda listed=server.get_trade_approvals, **asked: {"approvals": [
                        {key: value for key, value in row.items() if key != "state" or "approval_ids" in asked}
                        for row in listed(**asked)["approvals"]]}
                elif answer == "refused":  # An error whose words may only mean that the order waits.
                    server.place_equity_order = lambda place=place, **ticket: str(place(**ticket)["approval"])
                await desk.cycle("SETTLING", "An order that needs the owner's yes ended the session")
                for _ in range(40):
                    looked = await desk.engine.settle()
                    require(looked["status"] == "WAITING_FOR_YES" and len(server.placed) == 1, f"It did not wait for the owner: {looked}")
                    desk.advance(seconds=15)
                # One check cannot read the approvals. They wait all the same, so the owner is not called anew after it.
                asked, server.get_trade_approvals = server.get_trade_approvals, lambda **_arguments: "Internal error"
                require((await desk.engine.settle())["status"] == "WAITING_FOR_YES", "A failed read ended the wait for the owner")
                server.get_trade_approvals = asked
                request = server.approvals[0]
                request["state"] = end
                ticket = server.placed[0]
                if end == "approved":
                    server.book(request["approval_id"], ticket, placed_by="user")
                since = clock[0]
                told = await _settle(desk)
                require("WAITING_FOR_YES" not in told and _matches(desk), f"After the owner's answer: {told}")
                if end == "approved":
                    require(not told and _state(desk) == ["terminal"], f"An approved order was not taken over: {told}")
                else:
                    require(_state(desk) == ["resolved_absent"] and clock[0] - since >= timedelta(seconds=100), f"{end}: {told}, {clock[0] - since}")
                    require(desk.engine.failures()["kind"] == "approval", "The reason of the failure is wrong")

    # A state that nobody has described, a list that cannot be read and an approved order that is not listed only make GRANDE wait.
    for name, change in (("state", {"state": "something-new"}), ("nothing", {"approval_id": "approval-1"}), ("approved", {"state": "approved"})):
        async with _trading(directory, clock, f"approval-{name}") as desk:
            desk.server.answer = "approval"
            await desk.cycle("SETTLING", "An order that needs the owner's yes ended the session")
            desk.server.approvals[0] = {"approval_id": "approval-1"} | change
            began = clock[0]
            await _unclear(desk, f"An unknown answer about an approval ({name}) counted as absent")
            require(clock[0] - began >= UNCLEAR_FOR, "GRANDE gave up too early")
    # Robinhood named a request and then never shows it, or cannot tell of any. That proves nothing, and no second order may follow.
    for name, tools, answer, listed in (("no-tool", ("get_trade_approval_setting",), "approval", None),
                                        ("left-out", ("get_trade_approvals",), "approval", {"approvals": [], "next": None}),
                                        ("unreadable", ("get_trade_approvals",), "null", {"something": "else"}),
                                        ("failing", ("get_trade_approvals",), "timeout", "Internal error")):
        async with _trading(directory, clock, f"approval-{name}", tools=tools) as desk:
            vars(desk.server).update(answer=answer, arrives=False)
            if listed is not None:
                desk.server.get_trade_approvals = lambda listed=listed, **_arguments: listed
            await desk.cycle("SETTLING", "An order without an answer ended the session")
            began = clock[0]
            told = await _unclear(desk, f"A request that Robinhood does not show ({name}) counted as absent")
            require(clock[0] - began >= UNCLEAR_FOR and "approvals" in told or "your yes" in told, f"GRANDE gave up too early or without the reason: {told}")
    # A server without these tools asks for no approvals, so the lists of orders decide alone.
    async with _trading(directory, clock, "approval-no-tools", tools=()) as desk:
        desk.server.answer, desk.server.arrives = "timeout", False
        await desk.cycle("SETTLING", "An order without an answer ended the session")
        await _settle(desk)
        require(_state(desk) == ["resolved_absent"] and "get_trade_approvals" not in desk.server.asked, "Missing tools held an order up")


async def _unclear(desk, message: str) -> str:
    """The engine looks for a while, then ends the session and leaves the order to the owner."""
    sent = len(desk.server.placed)
    try:
        told = await _settle(desk)
    except RuntimeError as error:
        require("Resolve the order" in str(error) and desk.engine.authority_id is None and _state(desk)[-1] == "unknown"
                and len(desk.server.placed) == sent, f"{message}: {error}")
        with contextlib.closing(sqlite3.connect(desk.directory / "grande_alpha.db")) as db:
            require(left_behind(db)["order_unclear"] is True, "The status does not say that only the owner can tell")
        return str(error)
    raise AssertionError(f"{message}: {told[-3:]}, {_state(desk)}")


async def _settling_doubts(directory: Path, clock: list) -> None:
    """What could be another order is never taken over, and what could be ours never counts as absent."""
    # An order under the reference of another ticket is never this one, however alike they are.
    alike = {"symbol": "TQQQ", "side": "buy", "dollar_amount": 10.0, "quantity": None, "limit_price": None, "market_hours": "regular_hours"}
    order = SimpleNamespace(order_id="one", created_at=clock[0], raw={"ref_id": "another", "type": "market", "agent_initiated": True}, **alike)
    ticket = {"ref": "ours", "order_id": None, "order_type": "market", "submitted_at": clock[0].isoformat()} | alike
    for known in ({"ours": "ours"}, {"ours": "ours", "another": "another"}):
        ledger = SimpleNamespace(bound_order_ids=lambda _account: set(), references=lambda _account, known=known: known)
        require((own_order(ticket, [order], ledger, ACCOUNT) is None) is ("another" in known), "An order of another ticket was taken for this one")
        if len(known) == 1:  # Beside it stands one over another amount.
            other = SimpleNamespace(**vars(order) | {"order_id": "two", "dollar_amount": 11.0})
            require(own_order(ticket, [other, order], ledger, ACCOUNT) is order, "An order over another amount hides ours")
    for name in ("two", "owner", "amount", "old", "late", "holding", "named-twice"):
        async with _trading(directory, clock, f"doubt-{name}") as desk:
            server = desk.server
            vars(server).update(answer="timeout", reference="another-reference", arrives=False)
            await desk.cycle("SETTLING", "An order without an answer ended the session")
            ticket = server.placed[0]
            if name == "two":
                server.book("one", ticket)
                server.book("two", ticket)
                listed = (await desk.broker.get_orders(ACCOUNT))[0]
                rejected(lambda desk=desk, listed=listed: desk.ledger.observe(
                    ACCOUNT, desk.ledger.unresolved(ACCOUNT)[0]["ref"], listed, observed_at=clock[0]))
            elif name == "owner":  # The owner bought the same amount in the app at that moment.
                server.book("one", ticket).update(placed_agent="user", agent_initiated=False)
            elif name == "amount":
                server.book("one", ticket | {"dollar_amount": "33.00"})
            elif name == "old":
                server.book("one", ticket, age=CLOCK_SKEW - timedelta(minutes=2))
            elif name == "late":  # Another agent sent the same later.
                server.fills = False
                server.book("one", ticket, age=-timedelta(minutes=3))
            elif name == "holding":
                server.positions["TQQQ"] = 2.5
                with desk.audit.transaction() as db:  # The process had ended while the order was being sent.
                    db.execute("UPDATE equity_v1_intents SET state='submitting'")
            else:
                ref = desk.ledger.unresolved(ACCOUNT)[0]["ref"]
                server.book(ref, ticket)
                server.book(ref, ticket)
            await _unclear(desk, f"An unclear case was decided: {name}")
            require(not any(desk.ledger.inventory(ACCOUNT).values()), f"A foreign order was recorded as ours: {name}")
            if name == "two":  # The owner has cleared it up: approving again is enough, no typed word is needed.
                server.orders.pop()
                server.positions["TQQQ"] = float(server.orders[0]["cumulative_quantity"])
                desk.start()
                require(await _settle(desk) == [] and _state(desk) == ["terminal"] and _matches(desk), "A new session did not look again")


async def _settling_unreadable(directory: Path, clock: list) -> None:
    """One row that cannot be read tells nothing. The next list may be whole, so only a lasting one ends the session."""
    changes = {
        "no zone": lambda row: row.update(created_at=row["created_at"][:19]), "amount": lambda row: row.update(dollar_based_amount="200.00"),
        "no id": lambda row: row["executions"][0].pop("id"), "behind": lambda row: row.update(cumulative_quantity="0"),
        "no price": lambda row: row.update(average_price=None), "no fills": lambda row: row.update(executions=None)}
    for name, change in changes.items():
        async with _trading(directory, clock, f"unreadable-{name}") as desk:
            server, whole = desk.server, {}
            vars(server).update(answer="null", reference="another-reference")
            await desk.cycle("SETTLING", "An order without an answer ended the session")
            whole.update(json.loads(json.dumps(server.orders[0])))
            change(server.orders[0])
            for _ in range(int(UNCLEAR_FOR.total_seconds()) // 15 - 1):
                looked = await desk.engine.settle()
                require(looked is not None and looked["status"] == "SETTLING", f"A row that cannot be read ({name}) was decided: {looked}")
                desk.advance(seconds=15)
            server.orders[0] = whole
            require(await _settle(desk) == [] and _state(desk) == ["terminal"] and _matches(desk), f"The whole row ({name}) was not taken over")
    async with _trading(directory, clock, "unreadable-for-good") as desk:
        vars(desk.server).update(answer="null", reference="another-reference")
        await desk.cycle("SETTLING", "An order without an answer ended the session")
        changes["no id"](desk.server.orders[0])
        await _unclear(desk, "A row that can never be read was waited for without an end")


async def _settling_owner(directory: Path, clock: list) -> None:
    """What the engine must not decide, the owner can: the one order that fits is shown, or none is there. No doubt lasts for good."""
    @contextlib.asynccontextmanager
    async def left(name, tools=("get_trade_approvals",), **setup):
        """A session that has ended with an order without an answer, and what `session resolve-order` asks and says of it."""
        async with _trading(directory, clock, name, tools=tools) as desk:
            vars(desk.server).update({"answer": "null", "arrives": False} | setup)
            await desk.cycle("SETTLING", "An order without an answer ended the session")
            desk.engine.stop()
            control = WorkerControlStore(desk.directory / "grande_alpha.db")
            control.review(account=ACCOUNT, scope_digest="fixture", candidate_path="fixture", authorization_path="fixture",
                           earnings_database="fixture", poll_seconds=5)
            runtime = BrokerSessionRuntime(desk.directory, control=control)
            runtime.broker, ref = desk.broker, desk.ledger.unresolved(ACCOUNT)[0]["ref"]
            try:
                yield desk, lambda **asked: runtime.resolve_order(control.current(), ref, **asked)
            finally:
                runtime.broker = None
                await runtime.close()
                control.close()

    # The yes to a request that GRANDE never saw came later than the engine may assume. The owner recognises the order, and it can be sold.
    async with left("offered", reference="approval-of-its-own") as (desk, ask):
        server = desk.server
        desk.advance(minutes=9)
        server.book("approval-of-its-own", server.placed[0], placed_by="user")
        desk.advance(minutes=1)
        desk.start()
        await _unclear(desk, "The engine took over an order that only the owner can recognise")
        found = await ask(absent=False)
        offer = found["offer"]
        require(not found["resolved"] and offer["order_id"] == "order-0" and offer["dollar_amount"] == float(server.placed[0]["dollar_amount"])
                and _state(desk) == ["unknown"], f"The order that fits was not offered: {found}")
        require(not (await ask())["resolved"], "An order that Robinhood lists was recorded as absent")
        require(not (await ask(order_id="order-1"))["resolved"] and _state(desk) == ["unknown"], "Another order than the one shown was taken over")
        require((await ask(order_id="order-0"))["state"] == "taken_over" and _state(desk) == ["terminal"] and _matches(desk), "It was not taken over")
        vars(server).update(answer="order", arrives=True, reference=None)
        desk.start()
        desk.trend(-.006)
        await desk.cycle("RESPONSE_RECORDED", "What the owner recognised could not be sold")
        require(_matches(desk) and len(server.placed) == 2 and server.positions["TQQQ"] == 0, "The sale was wrong")
    # Nothing is offered that does not fit in everything, or that is not the only one.
    for name in ("two", "amount", "side", "holdings", "bound", "waits"):
        async with left(f"offered-{name}") as (desk, ask):
            server, ticket = desk.server, desk.server.placed[0]
            desk.advance(minutes=9)
            server.book("one", ticket | {"amount": {"dollar_amount": "33.00"}, "side": {"side": "sell"}}.get(name, {}), placed_by="user")
            if name == "two":
                server.book("two", ticket, placed_by="user")
            elif name == "holdings":
                server.positions["TQQQ"] += 1
            elif name == "bound":
                with desk.audit.transaction() as db:
                    db.execute("INSERT INTO equity_v1_intents SELECT 'other',account,authority,payload,'terminal','order-0' FROM equity_v1_intents")
            elif name == "waits":
                server.approvals.append({"approval_id": "approval-9", "state": "pending"})
            desk.advance(minutes=2)
            found = await ask(absent=False)
            require(not found["resolved"] and found["offer"] is None, f"An order that does not fit ({name}) was offered: {found}")
            require(not (await ask(order_id="order-0"))["resolved"], f"An order that does not fit ({name}) was taken over")

    # A doubt about a request holds the record back for a day, and is told then. A request that waits holds it back for good.
    ended = "Internal error"
    for name, tools, listed, words in (("failing", ("get_trade_approvals",), ended, "could not be read"),
                                       ("unknown", ("get_trade_approvals",), {"approvals": [{"approval_id": "approval-1", "state": "new-word"}]}, "does not say"),
                                       ("approved", ("get_trade_approvals",), {"approvals": [{"approval_id": "approval-1", "state": "approved"}]}, "as approved"),
                                       ("no-tool", (), None, "does not say"),
                                       ("pending", ("get_trade_approvals",), {"approvals": [{"approval_id": "approval-1", "state": "pending"}]}, "")):
        async with left(f"doubt-{name}", tools=tools, answer="approval") as (desk, ask):
            if listed is not None:
                desk.server.get_trade_approvals = lambda listed=listed, **_arguments: listed
            desk.advance(minutes=30)
            found = await ask()
            require(not found["resolved"] and (words in found["reasons"][0] and "a day after" in found["reasons"][0] if words
                                               else "still waits" in found["reasons"][0]), f"The doubt ({name}) is not told: {found}")
            clock[0] += ACCEPTED_AGE
            found = await ask()
            require(found["resolved"] is bool(words) and words in found.get("doubt", ""), f"A day later ({name}): {found}")
            require(_state(desk) == ["resolved_absent" if words else "unknown"], "It was recorded wrongly")
            if words:
                desk.server.answer = "order"
                desk.start()
                desk.trend(.006)
                require((await desk.engine.settle()) is None, "The account stayed blocked")


async def _settling_later(directory: Path, clock: list) -> None:
    """Restarts, STOP, an order that shows up after it seemed absent, and one that was filled long ago."""
    for arrives in (True, False):
        # The process ended while the order was being sent, or while the engine looked for it.
        for state in ("submitting", "unknown"):
            async with _trading(directory, clock, f"restart-{arrives}-{state}") as desk:
                server = desk.server
                vars(server).update(answer="lost", arrives=arrives, listed=False)
                await desk.cycle("SETTLING", "An order without an answer ended the session")
                with desk.audit.transaction() as db:
                    db.execute("UPDATE equity_v1_intents SET state=?", (state,))
                require((await desk.engine.settle())["status"] == "SETTLING", "An order that is not listed yet was decided at once")
                desk.engine.stop()
                with contextlib.closing(sqlite3.connect(desk.directory / "grande_alpha.db")) as db:
                    left = left_behind(db)
                    require(left["order_unresolved"] and not left["order_unclear"], f"The owner is asked although GRANDE can look itself: {left}")
                desk.advance(minutes=3)
                server.listed, server.answer = True, "order"
                desk.start()  # Approving again is enough.
                told = await _settle(desk)
                require(_state(desk) == ["terminal" if arrives else "resolved_absent"] and _matches(desk) and len(server.placed) == 1,
                        f"A restart settled an order wrongly: {told}, {_state(desk)}")
                require(arrives or len(told) >= 4, f"One list after a restart was enough: {told}")

    # STOP works at every moment, also during a read, and leaves the order for the next session.
    async with _trading(directory, clock, "stopped") as desk:
        vars(desk.server).update(answer="timeout", arrives=False)
        await desk.cycle("SETTLING", "An order without an answer ended the session")
        reading = asyncio.Event()

        async def hang(_account):
            reading.set()
            await asyncio.Event().wait()

        desk.broker.get_orders, get_orders = hang, desk.broker.get_orders
        looking = asyncio.create_task(run_cycles(desk.engine, desk.source.snapshot, poll_seconds=.01))
        await asyncio.wait_for(reading.wait(), 5)
        desk.engine.authorization_gate = lambda _digest: False  # As the record of STOP does it.
        await asyncio.wait_for(asyncio.gather(looking, return_exceptions=True), 5)
        require(desk.engine.authority_id is None and _state(desk) == ["unknown"], "STOP did not end the look for an order")
        desk.broker.get_orders = get_orders
        desk.start()
        ending = asyncio.Event()

        async def slow(*_arguments):
            try:
                await asyncio.Event().wait()
            finally:
                ending.set()
                await asyncio.sleep(1)

        with patch.object(desk.engine, "_watch", slow):  # A look that is just ending is ended by it too.
            looking = asyncio.create_task(desk.engine.settle())
            await asyncio.wait_for(ending.wait(), 5)
            looking.cancel()
            await asyncio.gather(looking, return_exceptions=True)
            require(looking.cancelled(), "A STOP at the end of a look was lost")
        await _settle(desk)
        require(_state(desk) == ["resolved_absent"], "An order left by STOP was not settled by the next session")

    # It shows up after it seemed absent: as an order, or first as shares. It is taken over and not sent twice.
    for shares_first in (False, True):
        async with _trading(directory, clock, f"late-{shares_first}") as desk:
            server = desk.server
            vars(server).update(answer="timeout", arrives=False, reference="another-reference")
            await desk.cycle("SETTLING", "An order without an answer ended the session")
            sent = clock[0]
            await _settle(desk)
            require(_state(desk) == ["resolved_absent"], "It did not prove absent")
            server.answer, server.listed, server.fills = "order", not shares_first, shares_first
            server.book("another-reference", server.placed[0], age=clock[0] - sent)
            desk.advance(minutes=6)
            desk.trend(.006)
            await desk.cycle("SETTLING", "An order that showed up late was not looked for")
            require(len(server.placed) == 1, "An order that showed up late was sent again")
            if shares_first:
                require((await desk.engine.settle())["status"] == "SETTLING", "Shares without an order were taken for the order")
                server.listed = True
            else:  # Still waiting at Robinhood, so only the list shows it.
                require(await _settle(desk) == [] and _state(desk) == ["open"], "A late order was not taken over")
                server.fill(server.orders[0])
                await desk.cycle("NO_TICKET", "A late order did not fill")
            require(await _settle(desk) == [] and _state(desk) == ["terminal"] and _matches(desk), "A late order was not taken over")
            require(desk.engine.failures() is None, "An order that was taken after all still counts as a failure")
            desk.advance(minutes=1)
            desk.trend(.006)
            await desk.cycle("NO_TICKET", "The session did not go on after a late order")
            require(len(server.placed) == 1, "A late order was doubled")

    # A sale that shows up late, first by the shares that are gone.
    async with _trading(directory, clock, "late-sale") as desk:
        server = desk.server
        await desk.cycle("RESPONSE_RECORDED", "Entry failed")
        desk.advance(minutes=1)
        desk.trend(-.006)
        vars(server).update(answer="timeout", arrives=False)
        await desk.cycle("SETTLING", "A sale without an answer ended the session")
        sent = clock[0]
        await _settle(desk)
        server.listed = False
        server.book("another-reference", server.placed[1], age=clock[0] - sent)
        desk.advance(minutes=2)
        desk.trend(-.006)
        await desk.cycle("SETTLING", "A sale that showed up late was not looked for")
        server.listed = True
        require(await _settle(desk) == [] and _state(desk) == ["terminal", "terminal"] and _matches(desk) and len(server.placed) == 2,
                "A late sale was not taken over")

    # Queued when it was found, filled later: from then on it is an order like every other.
    async with _trading(directory, clock, "filled-late") as desk:
        vars(desk.server).update(answer="null", fills=False, reference="another-reference")
        await desk.cycle("SETTLING", "An order without an answer ended the session")
        require(await _settle(desk) == [] and _state(desk) == ["open"], "A queued order was not found")
        await desk.cycle("WAITING_ON_ORDER", "An order that was found is not waited for")
        desk.server.fill(desk.server.orders[0])
        await desk.cycle("NO_TICKET", "A late fill was not recorded")
        require(_matches(desk) and _state(desk) == ["terminal"], "A late fill was recorded wrongly")


async def _settling_retries(directory: Path, clock: list) -> None:
    """An order that failed is not repeated at once, and Robinhood's own words stay on this device."""
    async with _trading(directory, clock, "purchases", max_order_usd=100.0) as desk:
        server = desk.server
        vars(server).update(answer="error", arrives=False, words=f"Not enough buying power. {PRIVATE}")
        kept = desk.engine.order_told
        for turn, minutes in enumerate((5, 15, 60, 60), 1):
            desk.trend(.006)
            await desk.cycle("SETTLING", "A refused order ended the session")
            await _settle(desk)
            failed, since = desk.engine.failures(), clock[0]
            require(kept()["taken"] is False, "An order that never reached Robinhood is told as sent")
            require(failed["count"] == turn and failed["kind"] == "buying_power", f"The failures were counted wrongly: {failed}")
            for ahead in (timedelta(seconds=1), timedelta(minutes=minutes, seconds=-20)):
                clock[0] = since
                desk.advance(seconds=ahead.total_seconds())
                desk.trend(.006)
                result = await desk.cycle("WAITING_TO_RETRY", f"Failure {turn} was followed by another order at once")
                require(result["reasons"] == ["not enough buying power"], f"The reason is wrong: {result}")
            require(len(server.placed) == turn, "A refused order was repeated too early")
            desk.engine.stop()
            desk.start()  # A new session waits as well.
            desk.trend(.006)
            await desk.cycle("WAITING_TO_RETRY", "Approving again skipped the wait")
            clock[0] = since
            desk.advance(minutes=minutes)
        # A success ends the row, and the next failure waits for five minutes again.
        vars(server).update(answer="order", arrives=True)
        desk.trend(.006)
        await desk.cycle("RESPONSE_RECORDED", "The next order did not go out after its wait")
        require(desk.engine.order_told()["taken"] is True, "An order that Robinhood has is not told as sent")
        require(desk.engine.failures() is None and desk.engine.said == "", "A success did not reset the failures")
        require(all("PRIVATE" not in json.dumps(row, default=str) for row in desk.audit.recent_receipts()), "A receipt quotes Robinhood")

    async with _trading(directory, clock, "words") as desk:
        vars(desk.server).update(answer="error", arrives=False)
        await desk.cycle("SETTLING", "A refused order ended the session")
        require(desk.engine.said == "PRIVATE sentence about account ****", f"Robinhood's sentence is not masked: {desk.engine.said}")
        await _settle(desk)
        for path in desk.directory.iterdir():
            require(b"PRIVATE" not in path.read_bytes(), f"Robinhood's sentence was saved in {path.name}")
        vars(desk.server).update(answer="order", arrives=True)
        desk.advance(minutes=6)
        desk.trend(.006)
        await desk.cycle("RESPONSE_RECORDED", "The next order did not go out after its wait")
        require(desk.engine.said == "", "Details still quote what Robinhood said of an earlier order")

    # A sale waits 1, 2 and 5 minutes, and says so. It goes also when the day's orders are used up.
    async with _trading(directory, clock, "sales", max_orders=1) as desk:
        server = desk.server
        await desk.cycle("RESPONSE_RECORDED", "Entry failed")
        desk.advance(minutes=1)
        vars(server).update(answer="error", arrives=False)
        for turn, minutes in enumerate((1, 2, 5, 5), 1):
            desk.trend(-.006)
            await desk.cycle("SETTLING", "A refused sale ended the session")
            await _settle(desk)
            since = clock[0]
            desk.advance(seconds=minutes * 60 - 20)
            desk.trend(-.006)
            await desk.cycle("WAITING_TO_RETRY", "A refused sale was repeated at once")
            require(desk.engine.unsold == {"TQQQ": "LAST_ORDER_FAILED"} and len(server.placed) == turn + 1, "The waiting sale is not told")
            with contextlib.closing(WorkerControlStore(desk.directory / "grande_alpha.db")) as control:
                control.review(account=ACCOUNT, scope_digest=desk.engine.digest(), candidate_path="x", authorization_path="x", earnings_database="x", poll_seconds=5)
            require([item["unsold"] for item in read_day(desk.directory)["held"]] == [True], "The records do not tell that the last sale failed")
            clock[0] = since
            desk.advance(minutes=minutes)
        vars(server).update(answer="order", arrives=True)
        desk.trend(-.006)
        await desk.cycle("RESPONSE_RECORDED", "A due sale did not go out after its wait")
        require(_matches(desk) and not any(desk.ledger.inventory(ACCOUNT).values()), "The sale was recorded wrongly")

    # An answer that names a rejected order is a failure as well. Otherwise the same order would go out at every check.
    for side, waits in (("buy", (5, 15, 60)), ("sell", (1, 2, 5))):
        for state in ("rejected", "failed", "voided"):
            async with _trading(directory, clock, f"rejected-{side}-{state}", max_order_usd=100.0) as desk:
                server, before = desk.server, 0
                if side == "sell":
                    await desk.cycle("RESPONSE_RECORDED", "Entry failed")
                    desk.advance(minutes=1)
                    before = 1
                vars(server).update(fills=False, changes={"state": state})
                book = server.book
                server.book = lambda *arguments, book=book, state=state, **options: book(*arguments, **options) | {"state": state}
                for turn, minutes in enumerate(waits, 1):
                    desk.trend(.006 if side == "buy" else -.006)
                    await desk.cycle("RESPONSE_RECORDED", "A rejected order ended the session")
                    server.orders[-1]["state"] = state
                    since = clock[0]
                    for later in (15, minutes * 60 - 20):
                        clock[0] = since
                        desk.advance(seconds=later)
                        desk.trend(.006 if side == "buy" else -.006)
                        await desk.cycle("WAITING_TO_RETRY", f"An order that Robinhood rejected was repeated after {later} seconds")
                    failed = desk.engine.failures()
                    require(failed["count"] == turn and failed["kind"] == "rejected" and len(server.placed) == turn + before, f"Counted wrongly: {failed}")
                    clock[0] = since
                    desk.advance(minutes=minutes)

    # An absent purchase uses up the day's limits all the same.
    async with _trading(directory, clock, "limits", max_orders=1) as desk:
        vars(desk.server).update(answer="timeout", arrives=False)
        await desk.cycle("SETTLING", "An order without an answer ended the session")
        await _settle(desk)
        desk.advance(minutes=6)
        desk.trend(.006)
        result = await desk.cycle("RISK_BLOCKED", "An absent order gave its place in the day's limits back")
        require(len(desk.server.placed) == 1, f"The day's limits were passed: {result}")


async def _settling_session(directory: Path, clock: list) -> None:
    """The loop of a session: it looks before anything else, at any hour, and never beside another order."""
    async with _trading(directory, clock, "loop") as desk:
        server, told = desk.server, []
        vars(server).update(answer="timeout", arrives=False)

        def report(result):
            told.append(result["status"])
            desk.advance(hours=5 if len(told) == 3 else 0, seconds=20)  # The market closes meanwhile.
            require(len(server.placed) == 1, "Something was sent beside an unsettled order")

        session = asyncio.create_task(run_cycles(desk.engine, desk.source.snapshot, poll_seconds=.01, cycle_reporter=report))
        async with asyncio.timeout(10):
            while "SETTLED" not in told:  # No check follows that would tell it: the market is closed.
                await asyncio.sleep(.05)
            await asyncio.sleep(.2)
        require(not session.done() and _state(desk) == ["resolved_absent"] and set(told[:-1]) == {"SETTLING"} and len(told) > 4 and told[-1] == "SETTLED",
                f"A session did not settle its order after the close, or did not say so once: {told}")
        session.cancel()
        await asyncio.gather(session, return_exceptions=True)

    # The status says when the order is in another account than the one approved last, for GRANDE looks nowhere else.
    async with _trading(directory, clock, "elsewhere") as desk:
        vars(desk.server).update(answer="timeout", arrives=False)
        await desk.cycle("SETTLING", "An order without an answer ended the session")
        control = WorkerControlStore(desk.directory / "grande_alpha.db")
        for account in (ACCOUNT, "FIXTURE-5678"):
            control.review(account=account, scope_digest="fixture", candidate_path="x", authorization_path="x", earnings_database="x", poll_seconds=5)
            with contextlib.closing(sqlite3.connect(desk.directory / "grande_alpha.db")) as db:
                require(left_behind(db)["order_elsewhere"] is (account != ACCOUNT), "The status names the wrong account of an order without an answer")
        control.close()

    # Robinhood's Trade approvals are read at Connect. They hold nothing up, and GRANDE only ever reads them.
    control = WorkerControlStore(directory / "approvals.db")
    runtime = BrokerSessionRuntime(directory, control=control)
    worker = SessionWorker(control, runtime)
    try:
        for tools, required, expected in (((), True, False), (("get_trade_approval_setting",), True, True),
                                          (("get_trade_approval_setting",), False, False), (("get_trade_approval_setting",), "yes", False)):
            server = _Robinhood(clock)
            server.required = required
            runtime.broker = _Adapter(server, tools=tools)
            await runtime.broker.connect()
            await runtime._accounts(False)
            require(runtime.approvals_required is expected, f"Trade approvals were read wrongly: {tools}, {required}")
            # The owner turns them off while nothing trades. The status sees it a few minutes later, and one failed read changes nothing.
            for answer, later, still in (({"setting": None}, 301, expected), ("Internal error", 301, expected), (None, 0, expected), (None, 301, False)):
                server.required, runtime._approvals_read = False, runtime._approvals_read - later
                server.get_trade_approval_setting = (lambda account_number, answer=answer: answer) if answer else (
                    lambda account_number, server=server: _Robinhood.get_trade_approval_setting(server, account_number))
                await worker.handle("status", {})
                if runtime._approvals_task is not None:
                    await runtime._approvals_task
                require(runtime.approvals_required is still, f"Trade approvals that were turned off are told wrongly: {answer}, {later}")
            await runtime.broker.disconnect()
    finally:
        await runtime.close()
        control.close()


async def check_settling(directory: Path) -> None:
    clock = [datetime(2026, 11, 4, 16, 0, tzinfo=UTC)]

    async def immediate(_seconds):
        pass

    with set_clock(clock), patch("grande_alpha.execution.read_retry.asyncio", new=SimpleNamespace(sleep=immediate)):
        for scenario in (_settling_ways, _settling_approvals, _settling_doubts, _settling_unreadable, _settling_owner, _settling_later, _settling_retries, _settling_session):
            await scenario(directory, clock)
