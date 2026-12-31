"""A night order comes to a known end whatever breaks around it: the reads, an answer, the records, or the session itself."""

from __future__ import annotations

import asyncio
import contextlib
import sqlite3
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, call, patch

from grande_alpha import __version__
from grande_alpha.broker.base import BrokerReadUnavailable
from grande_alpha.execution import equity_ledger, session_runtime, session_worker
from grande_alpha.execution.mixed_engine import run_cycles
from grande_alpha.execution.session_runtime import BrokerSessionRuntime
from grande_alpha.execution.session_worker import SessionWorker
from grande_alpha.execution.situation import situation
from grande_alpha.execution.worker_control import WorkerControlStore
from grande_alpha.execution.worker_status import leftover_text
from grande_alpha.interfaces import phone
from grande_alpha.interfaces.cli import worker_cli

from .common import require
from .engine import _EngineFixture
from .night import ACCOUNT, _at, _NightDesk, _ticket

TEXT = "buy 2 TQQQ at $80.01"


class _Enough(Exception):
    """The scenario has seen what it came for."""


class _Computer:
    """What the way out knows as asyncio, on a computer whose clock counts the time asleep."""

    slept = 0

    def __getattr__(self, name: str):
        return getattr(asyncio, name)

    def get_running_loop(self):
        return SimpleNamespace(time=lambda: asyncio.get_running_loop().time() + self.slept)


def _reviewed(directory: Path) -> WorkerControlStore:
    control = WorkerControlStore(directory / "grande_alpha.db")
    control.review(account=ACCOUNT, scope_digest="fixture", candidate_path="x", authorization_path="x", earnings_database="x", poll_seconds=5)
    return control


@contextlib.asynccontextmanager
async def _left_behind(directory: Path, clock: list, *, sent: bool = True, end: float = .6, later: float = .02):
    """A worker that starts beside a night order whose session is gone. Every look at the order list takes two seconds."""
    desk = _NightDesk(directory, clock)
    if sent:
        await desk.check("RESPONSE_RECORDED", "A night order was not sent")
        desk.engine.stop()
    read = desk.broker.get_orders

    async def get_orders(account):
        clock[0] += timedelta(seconds=2)
        return await read(account)

    desk.broker.get_orders = get_orders
    control = _reviewed(desk.directory)
    worker = SessionWorker(control, BrokerSessionRuntime(desk.directory, control=control))
    worker.runtime.broker = desk.broker
    try:
        with patch.multiple(session_runtime, NIGHT_ORDER_END_SECONDS=end, NIGHT_ORDER_LOOK_SECONDS=.01, NIGHT_ORDER_LATER_SECONDS=later):
            yield desk, worker
    finally:
        await worker.close()
        control.close()
        desk.close()


async def _until(condition, message: str) -> None:
    with contextlib.suppress(TimeoutError):
        async with asyncio.timeout(10):
            while not condition():
                await asyncio.sleep(.005)
    require(condition(), message)


async def _outage(directory: Path, clock: list) -> None:
    """What cannot be read, the prices, the account or the order list, does not keep the end of a night order from being asked for."""
    for name in ("prices", "accounts", "orders"):
        desk = _NightDesk(directory / f"no {name}", clock)
        try:
            await desk.check("RESPONSE_RECORDED", "A night order was not sent")
            desk.broker.failures, desk.broker.cancelling = {name: [BrokerReadUnavailable("fixture")] * 999}, "late"
            told = []

            async def source(desk=desk, name=name):
                desk.advance(seconds=10)
                if name == "prices":
                    raise BrokerReadUnavailable("fixture")
                return {"request": {"stock_risk": []}, "theses": {}}

            def tell(result, desk=desk, told=told, name=name):
                told.append(result)
                if name == "orders":
                    desk.advance(seconds=10)  # The prices are not even asked for.
                if desk.broker.asked or len(told) == 8:
                    raise _Enough

            with patch("grande_alpha.execution.mixed_engine.OPEN_ORDER_SECONDS", .01), contextlib.suppress(_Enough):
                await run_cycles(desk.engine, source, poll_seconds=.01, cycle_reporter=tell)
            first, *_ = [*desk.asked_after(), 0]
            require(60 <= first <= 71, f"Without {name} the end of a night order was asked for after {desk.asked_after()} seconds")
            require((told[0]["status"], told[0]["reasons"]) == ("READ_UNAVAILABLE", [f"The night order to {TEXT} may still be open"]),
                    f"An outage of {name} hides the open night order: {told[0]}")
        finally:
            desk.close()


async def _listed_again(directory: Path, clock: list) -> None:
    """Robinhood's list has the last word: an order that it shows open after all is ended after all, and so is a second one of ours."""
    desk = _NightDesk(directory / "again", clock)
    try:
        await desk.check("RESPONSE_RECORDED", "A night order was not sent")
        await desk.check("WAITING_ON_ORDER", "The end was not asked for", after=60)
        desk.wanted = None
        await desk.check("NO_TICKET", "A cancelled order was not reconciled")
        ended = desk.broker.orders[-1]
        desk.broker.orders[-1], desk.broker.cancelling = replace(ended, state="queued"), "late"
        await desk.check("WAITING_ON_ORDER", "An ended order that is listed open again was forgotten", after=300)
        require(len(desk.broker.asked) == 2 and desk.engine.night_order().ended_at is None and len(desk.receipts("mixed_night_reopened")) == 1,
                f"Its end was asked for {len(desk.broker.asked)} times, with {desk.engine.night_order()}")
        # In the day it stops every sale. That is said as what it is, not as an order that is a little slow.
        found = await desk.check("WAITING_ON_ORDER", "An open night order was not waited for")
        require("NIGHT_ORDER_STAYS_OPEN" not in found["reasons"], "The night calls its own order a trouble")
        desk.go("11-05 09:30:01")
        found = await desk.check("WAITING_ON_ORDER", "The day went on beside an open night order")
        shown = situation({"version": __version__, "running": True, "connected": True, "phase": "Running", "last_cycle": found | {"at": clock[0].isoformat()}}, now=clock[0])
        require("NIGHT_ORDER_STAYS_OPEN" in found["reasons"] and [(trouble.key, trouble.words, trouble.line) for trouble in shown.troubles]
                == [("cancel", "Night order still open", "Cancel it in the Robinhood app")] and shown.light == "veiled",
                f"Nobody says why nothing is sold: {found} {shown.troubles} {shown.light}")
        desk.broker.orders[-1] = ended
        await desk.check("NO_TICKET", "Trading did not go on after the end")
    finally:
        desk.close()

    # One reference and two orders at Robinhood: both have to end, but the owner's own order is his.
    async with _left_behind(directory / "twins", clock, sent=False) as (desk, worker):
        await desk.check("RESPONSE_RECORDED", "A night order was not sent")
        ours = desk.broker.orders[0]
        desk.broker.orders = [replace(ours, order_id="own", raw={**ours.raw, "ref_id": "own"}), replace(ours, order_id="twin"), ours]

        async def cancel_order(_account, order_id):
            desk.broker.orders = [replace(order, state="cancelled") if order.order_id == order_id else order for order in desk.broker.orders]
            return True

        desk.broker.cancel_order = cancel_order
        await desk.fails(f"one more open order to {TEXT} than GRANDE sent", "A second order of ours did not end the session")
        worker.runtime._engine = desk.engine
        worker.runtime.look_after_orders()
        await _until(lambda: worker.runtime._order_watch.done(), "The way out did not end")
        require({order.order_id: order.state for order in desk.broker.orders} == {"own": "queued", "twin": "cancelled", ours.order_id: "cancelled"},
                f"Two orders under one reference ended as {[(order.order_id, order.state) for order in desk.broker.orders]}")


async def _without_a_session(directory: Path, clock: list) -> None:
    """The night order of a session that was killed is ended although no session runs, or the next one never gets that far."""
    for name in ("nothing saved", "approval withdrawn", "setup gone", "stop meanwhile"):
        async with _left_behind(directory / name, clock) as (desk, worker):
            runtime, waiting = worker.runtime, asyncio.Event()
            if name != "nothing saved":
                worker.control.start("fixture")

            async def connect_again(_state, waiting=waiting):
                waiting.set()
                await asyncio.Event().wait()

            with patch.object(runtime, "permit", return_value=name != "approval withdrawn"), \
                 patch.object(runtime, "_connect_again", connect_again if name == "stop meanwhile" else AsyncMock()):
                await worker.recover()
                if name == "stop meanwhile":
                    await asyncio.wait_for(waiting.wait(), 5)
                    await worker.stop()
                await _until(lambda: desk.engine.night_order() is None and not (worker.status()["ending_order"] or worker.status()["running"]),
                             f"{name}: the order of a killed session was left open")
            status = worker.status()
            require(status["orders_cancelled"] and not status["running"] and not status["order_unresolved"] and status["night_order"] is None,
                    f"{name}: its end is told wrongly: {status}")

    # Whoever closes GRANDE waits for the end, and the order ends in its own account, whichever one was reviewed since.
    async with _left_behind(directory / "leaving", clock) as (desk, worker):
        worker.control.review(account="FIXTURE-5678", scope_digest="fixture", candidate_path="x", authorization_path="x", earnings_database="x", poll_seconds=5)
        await worker.recover()
        require(worker.status()["ending_order"], "The night order in another account was left alone")
        status = await worker.stop(leaving=True)
        require(not status["ending_order"] and status["orders_cancelled"] and status["night_order"] is None, f"The worker left before the end of a night order: {status}")

    # An order that Robinhood lists late is found by the later looks, and an order that Robinhood ended itself was not cancelled.
    async with _left_behind(directory / "listed late", clock, end=.1) as (desk, worker):
        listed, desk.broker.orders = desk.broker.orders, []
        await worker.recover()
        await _until(lambda: not worker.status()["ending_order"], "The way out did not end")
        require(worker.status()["night_order"] and not worker.status()["orders_cancelled"], "An order that is not listed was called cancelled")
        desk.broker.orders = listed
        await _until(lambda: worker.status()["night_order"] is None, "An order that was listed late stayed open")
        require(worker.status()["orders_cancelled"] and len(desk.receipts("mixed_night_end")) == 2, f"Its end is told as {worker.status()}")
    for state in ("rejected", "failed"):
        async with _left_behind(directory / state, clock) as (desk, worker):
            desk.broker.end = lambda desk=desk, state=state: desk.broker.orders.__setitem__(-1, replace(desk.broker.orders[-1], state=state))
            await worker.recover()
            await _until(lambda: not worker.status()["ending_order"], "The way out did not end")
            require(worker.status()["night_order"] is None and not worker.status()["orders_cancelled"], f"A {state} order was called cancelled")


async def _two_accounts(directory: Path, clock: list) -> None:
    """Each account may have left a night order. All of them are ended, and STOP begins again when a failure had ended that."""
    other = "FIXTURE-5678"
    for name in ("both", "after a failure"):
        async with _left_behind(directory / name, clock) as (desk, worker):
            later = replace(_ticket("buy", 1.0), created_at=clock[0])
            desk.ledger.reserve(other, "fixture", later)
            desk.ledger.mark_submitting(later.ref_id, submitted_at=clock[0], notional=80.01)
            desk.ledger.observe(other, later.ref_id, await desk.broker.place_order(other, later), observed_at=clock[0])
            books = dict(zip((ACCOUNT, other), ([order] for order in desk.broker.orders), strict=True))

            async def get_orders(account, books=books):
                clock[0] += timedelta(seconds=2)
                return list(books[account])

            async def cancel_order(account, order_id, books=books):
                books[account] = [replace(order, state="cancelled") for order in books[account] if order.order_id == order_id]
                return True

            desk.broker.get_orders, desk.broker.cancel_order = get_orders, cancel_order
            if name == "both":
                await worker.recover()
            else:
                with patch.object(session_runtime, "EquityLedger", side_effect=sqlite3.OperationalError("fixture")) as failed:
                    await worker.recover()
                    await _until(lambda failed=failed: failed.called and not worker.status()["ending_order"], "The failure did not end the look after the orders")
                await worker.stop()
            await _until(lambda: worker.status()["night_order"] is None and not worker.status()["ending_order"], f"{name}: a night order was left open")
            require([order.state for book in books.values() for order in book] == ["cancelled"] * 2 and worker.status()["orders_cancelled"]
                    and not worker.status()["order_unresolved"] and len(desk.receipts("mixed_night_end")) == 2, f"{name}: two orders ended as {books}, {worker.status()}")


async def _left_by_day(directory: Path, clock: list) -> None:
    """A day order fills at once, but STOP may come before its fill was read. It is read then, and never cancelled."""
    async with _left_behind(directory / "day", clock, sent=False) as (desk, worker):
        desk.engine.stop()
        desk.go("11-05 11:00")
        ticket = replace(_ticket("buy", 1.0), order_type="market", market_hours="regular_hours", time_in_force="gfd", limit_price=None, created_at=clock[0])
        desk.ledger.reserve(ACCOUNT, "fixture", ticket)
        desk.ledger.mark_submitting(ticket.ref_id, submitted_at=clock[0], notional=80.0)
        desk.broker.fills = False
        await desk.broker.place_order(ACCOUNT, ticket)
        worker.runtime._engine = desk.engine  # The session that sent it has ended.
        status = await worker.stop()
        require(status["order_unresolved"] and not status["ending_order"], f"A day order is told as one that is being cancelled: {status}")
        desk.broker.fill()
        await _until(lambda: not desk.ledger.unresolved(ACCOUNT), "After STOP nobody read that the day order had filled")
        await _until(lambda: worker.runtime._order_watch.done(), "The look after a day order did not end")
        require(worker.status()["held"] == ["1.000000 TQQQ"] and not desk.broker.asked, f"The day order was cancelled, or its fill is told as {worker.status()['held']}")


async def _little_time(directory: Path, clock: list) -> None:
    """The way out has twenty seconds. A lost request is repeated within them, and a computer that slept gets them again."""
    async with _left_behind(directory / "lost", clock, later=60) as (desk, worker):
        cancel, tries = desk.broker.cancel_order, []

        async def cancel_order(account, order_id):
            tries.append(clock[0])
            if len(tries) < 3:
                return True  # Robinhood takes the request and does nothing.
            return await cancel(account, order_id)

        desk.broker.cancel_order = cancel_order
        await worker.recover()
        await _until(lambda: not worker.status()["ending_order"], "The way out did not end")
        tries = [(at - tries[0]).total_seconds() for at in tries]
        require(worker.status()["orders_cancelled"] and tries == [0, 4, 8], f"The end was asked for {tries} seconds after STOP")

    async with _left_behind(directory / "asleep", clock, later=60) as (desk, worker):
        cancel, computer = desk.broker.cancel_order, _Computer()

        async def cancel_order(account, order_id):
            if not computer.slept:
                computer.slept = 3600
                clock[0] += timedelta(hours=1)
                raise BrokerReadUnavailable("fixture")
            return await cancel(account, order_id)

        desk.broker.cancel_order = cancel_order
        with patch.object(session_runtime, "asyncio", computer):
            await worker.recover()
            await _until(lambda: not worker.status()["ending_order"], "The way out did not end")
        require(worker.status()["orders_cancelled"], "A computer that slept gave up without a try")

    # What a client waits for an exit is enough for all that may happen before the answer.
    require(session_worker.EXIT_ANSWER_SECONDS >= session_worker.STOP_ANSWER_SECONDS + session_runtime.NIGHT_ORDER_END_SECONDS + 6 + 5,
            "A client gives up before the end of a night order is known")


async def _records(directory: Path, clock: list) -> None:
    """A full disk repeats no request, an order that never went out leaves nothing, and only time strikes out one that may rest."""
    desk = _NightDesk(directory / "full disk", clock)
    try:
        await desk.check("RESPONSE_RECORDED", "A night order was not sent")
        desk.advance(seconds=60)
        desk.broker.cancelling = "late"
        with patch.object(desk.ledger, "note_cancel", side_effect=sqlite3.OperationalError("disk full")):
            for _ in range(5):
                await desk.engine.settle_night_order()
                desk.advance(seconds=2)
        require(len(desk.broker.asked) == 1, f"With a full disk the end was asked for {len(desk.broker.asked)} times in ten seconds")
    finally:
        desk.close()

    desk = _NightDesk(directory / "never sent", clock)
    try:
        note = desk.ledger.mark_submitting

        def stopped(*arguments, **terms):
            note(*arguments, **terms)
            desk.engine.stop()  # STOP, right before the request.

        with patch.object(desk.ledger, "mark_submitting", stopped):
            await desk.fails("approval was withdrawn", "A stopped session sent an order")
        require(not desk.broker.orders and not desk.ledger.unresolved(ACCOUNT) and desk.engine.night_order() is None and desk.used() == (0, 0),
                f"An order that never went out is kept as {desk.ledger.unresolved(ACCOUNT)}")
    finally:
        desk.close()

    async with _left_behind(directory / "struck out", clock, sent=False) as (desk, worker):
        desk.broker.lose = "answer"
        await desk.check("SETTLING", "A lost answer ended the session")
        desk.engine.stop()
        listed, desk.broker.orders = desk.broker.orders, []
        ref = desk.engine.night_order().ref
        for minutes, struck in ((5, False), (9, False), (1.1, True)):
            desk.advance(minutes=minutes)
            found = await worker.runtime.resolve_order(worker.control.current(), ref)
            require(found["resolved"] is struck and (struck or "15 minutes" in found["reasons"][0]), f"{minutes} minutes later a night order was judged {found}")
        # Should it be listed after all, it is ours again, and it ends.
        desk.broker.orders = listed
        desk.start()
        desk.wanted = None
        await desk.check("WAITING_ON_ORDER", "An order that was struck out rests on")
        await desk.check("NO_TICKET", "Trading did not go on after its end")
        require([order for _at_, order in desk.broker.asked] == [listed[0].order_id], f"Of the order that was struck out {desk.broker.asked} was asked")

    # Years of orders are not read again at every check: the limits count one day.
    desk = _EngineFixture(directory / "old", clock)
    try:
        for days in (400, 30, 5, 1, 0):
            ticket = replace(_ticket("buy", 1.0), created_at=clock[0] - timedelta(days=days))
            desk.ledger.reserve(ACCOUNT, "fixture", ticket)
            desk.ledger.mark_submitting(ticket.ref_id, submitted_at=ticket.created_at, notional=80.01)
            desk.ledger.mark_unknown(ticket.ref_id)
            desk.ledger.resolve_absent(ACCOUNT, ticket.ref_id)
        with patch.object(equity_ledger, "trading_date", side_effect=equity_ledger.trading_date) as looked:
            require(desk.ledger.daily_usage(ACCOUNT, "2026-11-04") == {"orders": 1, "notional": 80.01}, "The orders of a day are counted wrongly")
        require(looked.call_count == 2, f"For one day {looked.call_count} orders were read")
    finally:
        desk.close()


def _words(now: datetime) -> None:
    """The owner reads which order may still be open, and that it is being cancelled, wherever he looks."""
    idle = {"version": __version__, "connected": True, "phase": "Connected", "last_cycle": {}, "research": {}}
    left = idle | {"running": False, "order_unresolved": True, "held": [], "night_order": {"text": TEXT, "until": "2026-11-05T20:00:00-05:00"}}
    named = f"The night order to {TEXT} may still be open until 8:00 PM New York time on Nov 5. "
    trouble, = situation(left, now=now).troubles
    require((trouble.key, trouble.words) == ("night", "An order may still be open") and trouble.line.endswith("Cancel it in the Robinhood app") and TEXT in trouble.text
            and "what the night bought is not sold before its end is known" in trouble.text and leftover_text(left) == f"{named}Cancel it in the Robinhood app.",
            f"What a night order left behind is told as {trouble}, {leftover_text(left)}")
    ending = left | {"phase": "Cancelling the night order", "ending_order": True}
    told = situation(ending, now=now)
    require((told.line, told.troubles, (told.bar.line1, told.bar.line2)) == ("Cancelling the night order", (), ("Stopping", "Ending the night order")),
            f"While GRANDE cancels the night order it says {told}")
    for moment, line in (("stopping", ""), ("closing", "then GRANDE closes")):
        found = [situation(status, now=now, moment=moment).line for status in (left, left | {"ending_order": True})]
        require(found == [line, "Cancelling the night order"], f"While GRANDE is {moment} it says {found}")
    silent = {"at": now.isoformat(), "status": "READ_UNAVAILABLE", "reasons": [f"The night order to {TEXT} may still be open"],
              "unread_since": (now - timedelta(minutes=9)).isoformat()}
    told = [trouble.text for trouble in situation(idle | {"running": True, "phase": "Running", "last_cycle": silent}, now=now).troubles if trouble.key == "broker"]
    require(len(told) == 1 and told[0].startswith(silent["reasons"][0]), f"A silent Robinhood hides the open night order: {told}")

    # Whoever asks for an exit waits for its end.
    with patch.object(worker_cli, "_client") as client, patch.object(worker_cli, "_show"):
        worker_cli.command_worker_control(SimpleNamespace(session_command="shutdown"))
    require(client().request.call_args == call("shutdown", {}, timeout_seconds=session_worker.EXIT_ANSWER_SECONDS)
            and phone.SECONDS["shutdown"] == session_worker.EXIT_ANSWER_SECONDS, f"An exit is waited for as {client().request.call_args}")


async def _hanging(directory: Path, _clock: list) -> None:
    """A session that ignores the first request to end gets a second one, also when nobody waits for the answer to STOP any more."""
    control, ended = _reviewed(directory), []

    async def run(_state, *, recover):
        for _ in range(2):
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                ended.append(recover)

    worker = SessionWorker(control, SimpleNamespace(run=run, last_cycle={}, stop_research=AsyncMock(), close=AsyncMock()))
    try:
        worker._launch(control.start("fixture"), recover=False)
        await asyncio.sleep(0)
        with patch.object(session_worker, "STOP_ANSWER_SECONDS", 30):
            stopping = asyncio.create_task(worker.stop())
            await _until(lambda: ended, "STOP did not reach the session")
            stopping.cancel()
            await asyncio.gather(stopping, return_exceptions=True)
            await _until(lambda: len(ended) == 2, "A session that hangs was asked to end only once")
    finally:
        await worker.close()
        control.close()


async def check_night_orders(directory: Path) -> None:
    clock = [_at("11-04 22:00").astimezone(UTC)]

    async def immediate(_seconds):
        return None

    with contextlib.ExitStack() as patches:
        for name in ("broker.robinhood_mcp", "data.live_data", "execution.day_records", "execution.mixed_engine", "execution.order_watch",
                     "execution.session_runtime", "execution.settling", "execution.worker_control", "persistence.store"):
            patches.enter_context(patch(f"grande_alpha.{name}.utc_now", new=lambda: clock[0]))
        patches.enter_context(patch("grande_alpha.execution.read_retry.asyncio", new=SimpleNamespace(sleep=immediate)))
        for scenario in (_outage, _listed_again, _without_a_session, _two_accounts, _left_by_day, _little_time, _records, _hanging):
            place = directory / scenario.__name__
            place.mkdir()
            await scenario(place, clock)
    _words(_at("11-05 11:00").astimezone(UTC))
