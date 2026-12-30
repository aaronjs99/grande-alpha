"""What GRANDE buys and sells at night, when it holds back, and how day and night stay apart."""

from __future__ import annotations

import contextlib
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from grande_alpha.broker.base import BrokerError
from grande_alpha.data.live_data import LiveDataService
from grande_alpha.domain.account_models import Portfolio, Position
from grande_alpha.domain.market_models import Quote
from grande_alpha.domain.policy import market_fields, night_quiet
from grande_alpha.execution import mixed_engine
from grande_alpha.execution.candidate_profile import example_candidate, validate_candidate
from grande_alpha.execution.day_records import blank_day
from grande_alpha.execution.equity_execution import EquityOrderIntent
from grande_alpha.execution.mixed_engine import mixed_candidate_digest, run_cycles
from grande_alpha.execution.session_runtime import BrokerSessionRuntime, can_buy
from grande_alpha.execution.session_worker import SessionWorker
from grande_alpha.execution.situation import situation, stretch
from grande_alpha.execution.worker_control import WorkerControlStore
from grande_alpha.persistence.store import AuditStore
from grande_alpha.strategy.mixed_portfolio import AllocationPolicy
from grande_alpha.strategy.registry import strategy_profile

from .common import require
from .engine import _EngineFixture
from .night import ACCOUNT, NightBroker, _at
from .phone import _trades


class _Broker(NightBroker):
    """It keeps the names it was asked for quotes of, and what it was to judge."""

    def __init__(self, clock: list) -> None:
        super().__init__(clock)
        self.quoted: list[set[str]] = []
        self.judged = 0

    async def get_quotes(self, symbols):
        self.quoted.append(set(symbols))
        return await super().get_quotes(symbols)

    async def eligibility(self, account, intent):
        self.judged += 1
        return await super().eligibility(account, intent)


class _Desk(_EngineFixture):
    """The real plan, price history, engine and ledger at any hour."""

    Broker = _Broker

    def __init__(self, directory: Path, clock: list, at: str = "11-04 22:00", **limits) -> None:
        super().__init__(directory, clock, **{"night": True} | limits)
        self.go(at)

    def go(self, at: str) -> None:
        self.advance(seconds=(_at(at) - self.clock[0]).total_seconds())

    async def buy(self, at: str, change: float = .006) -> None:
        """What the rule buys at this time, filled."""
        self.go(at)
        self.trend(change)
        await self.cycle("RESPONSE_RECORDED", f"Nothing was bought at {at}")
        if self.broker.orders[-1].state == "queued":
            self.broker.fill_night(self.broker.orders[-1].quantity)

    async def says(self, reason: str, message: str, status: str = "RISK_BLOCKED") -> None:
        before = len(self.broker.orders)
        found = (await self.cycle(status, message))["reasons"]
        require(found == ([reason] if reason else []) and len(self.broker.orders) == before, f"{message}: {found}")

    def terms(self) -> tuple:
        order = self.broker.orders[-1]
        return order.side, order.symbol, order.quantity, order.raw.get("price"), order.raw["market_hours"]


def _quiet_times() -> None:
    for now, ends, quiet in (
            ("11-04 19:54:59", None, False), ("11-04 19:55:01", None, True), ("11-04 20:04:59", None, True), ("11-04 20:05", None, False),
            ("11-05 03:55:01", None, True), ("11-05 04:04:59", None, True), ("11-05 04:05", None, False), ("11-04 23:59:59", None, False),
            ("11-05 09:25", None, False), ("11-05 09:25:01", None, True), ("11-27 16:55:01", None, True), ("11-27 16:54:59", None, False),
            ("11-04 22:00", "11-04 22:05", False), ("11-04 22:00:01", "11-04 22:05", True), ("11-04 22:00", "11-09 16:00", False),
            # In the night in which the clocks changed, 8 PM and 4 AM are those of New York, not of UTC.
            ("11-01 20:04:59", None, True), ("11-02 03:55:01", None, True), ("11-02 04:05", None, False)):
        require(night_quiet(_at(now).astimezone(UTC), _at(ends) if ends else None) is quiet,
                f"At {now}, approved until {ends}, a night order {'goes out' if quiet else 'waits'}")
    evening, day = market_fields(_at("11-04 22:00").astimezone(UTC), True), market_fields(_at("11-04 22:00"), False)
    require(evening == {"kind": "night", "starts_at": "2026-11-04T16:00:00-05:00", "ends_at": "2026-11-05T09:30:00-05:00", "night": True,
                        "next": {"kind": "day", "starts_at": "2026-11-05T09:30:00-05:00", "ends_at": "2026-11-05T16:00:00-05:00"}}
            and (day["kind"], day["night"], day["ends_at"]) == ("closed", False, "2026-11-05T09:30:00-05:00"), f"The status tells the hours wrongly: {evening, day}")


async def _tickets(directory: Path, clock: list) -> None:
    """A night order is as many whole shares as every limit allows at its own price, which is rounded against us to a whole cent."""
    desk = _Desk(directory / "tickets", clock, symbols=("TQQQ", "SQQQ", "AAPL"))
    try:
        desk.broker.prices["TQQQ"] = (79.991, 80.003)
        desk.trend(.006)
        await desk.cycle("RESPONSE_RECORDED", "Nothing was bought at night")
        require(desk.terms() == ("buy", "TQQQ", 2.0, "80.0100", "all_day_hours"), f"The purchase at night is {desk.terms()}")
        require(desk.broker.quoted and all(names <= {"QQQ", "TQQQ", "SQQQ"} for names in desk.broker.quoted), f"The night looks at stocks: {desk.broker.quoted}")
        desk.broker.fill_night(2.0)
        desk.advance(minutes=2)
        desk.trend(-.006)
        await desk.cycle("RESPONSE_RECORDED", "What the night bought was not sold at night when the rule turned")
        require(desk.terms() == ("sell", "TQQQ", 2.0, "79.9900", "all_day_hours"), f"The sale at night is {desk.terms()}")
    finally:
        desk.close()

    # Each limit at its edge, for one share at 80.01. A held stock counts, although the plan of the night leaves it out.
    desk = _Desk(directory / "limits", clock, symbols=("TQQQ", "SQQQ", "AAPL"))
    quotes = {name: Quote(name, *desk.broker.prices[name], 80.0, clock[0], clock[0], clock[0]) for name in ("TQQQ", "AAPL")}
    wide = {"max_order_usd": 500.0, "max_exposure_usd": 900.0, "max_daily_notional_usd": 900.0}
    try:
        for reason, limits, spent, cash, fund, stock, total in (
                ("ONE_SHARE_OVER_LIMIT", {"max_order_usd": 80.0}, 0, 900.0, 0, 0, 1000.0), ("", {"max_order_usd": 80.01}, 0, 900.0, 0, 0, 1000.0),
                ("ORDER_OR_DAILY_CAP", {}, 820.0, 900.0, 0, 0, 1000.0), ("", {}, 819.99, 900.0, 0, 0, 1000.0),
                ("INSUFFICIENT_SETTLED_BUYING_POWER", {}, 0, 80.0, 0, 0, 1000.0), ("", {}, 0, 80.01, 0, 0, 1000.0),
                ("PORTFOLIO_EXPOSURE_CAP", {"max_exposure_usd": 180.0, "max_order_usd": 100.0}, 0, 900.0, 0, 1.0, 1000.0),
                ("", {"max_exposure_usd": 180.02, "max_order_usd": 100.0}, 0, 900.0, 0, 1.0, 1000.0),
                ("ALLOCATION_ENVELOPE", {}, 0, 900.0, 2.0, 0, 1000.0), ("ALLOCATION_ENVELOPE", {}, 0, 900.0, 0, 9.0, 1000.0), ("", {}, 0, 900.0, 1.0, 0, 1000.0)):
            desk.engine.scope = replace(desk.scope, **wide | limits)
            held = [Position(name, quantity, quantity) for name, quantity in (("TQQQ", fund), ("AAPL", stock)) if quantity]
            with patch.object(desk.engine, "_used_today", return_value=(1, spent)):
                try:
                    ticket, found = desk.engine._night_ticket({"symbol": "TQQQ", "delta_usd": 120.0, "target_usd": 200.0},
                                                              (None, Portfolio(total, cash, cash), held, quotes, None)), ""
                except mixed_engine._NotSent as held_back:
                    found = held_back.result["reasons"][0]
            require(found == reason and (reason or (ticket.quantity, ticket.limit_price) == (1.0, 80.01)), f"{limits, spent, cash, fund, stock}: {found or ticket}, not {reason}")
    finally:
        desk.close()

    # One share that costs more than the limit is quiet: Robinhood is not asked, and nothing is an alarm.
    desk = _Desk(directory / "small", clock, max_order_usd=80.0)
    try:
        desk.trend(.006)
        await desk.says("ONE_SHARE_OVER_LIMIT", "A share dearer than the limit was ordered")
        require(not desk.broker.judged and not desk.receipts("mixed_failure") and desk.engine.authority_id, "Robinhood was asked, or an alarm was raised")
    finally:
        desk.close()

    # At night such a share stays until the opening, and so does what is less than a share.
    for name, sellable, limit, reason in (("dear", 2.0, 79.0, "TQQQ: ONE_SHARE_OVER_LIMIT"), ("part", .5, 500.0, "TQQQ: LESS_THAN_ONE_SHARE")):
        desk = _Desk(directory / name, clock)
        try:
            await desk.buy("11-04 22:00")
            await desk.cycle("NO_TICKET", "The fill was not reconciled")
            desk.engine.stop()
            desk.scope = replace(desk.scope, max_order_usd=limit)
            desk.start()
            desk.advance(minutes=2)
            desk.trend(-.006)
            desk.broker.get_positions = AsyncMock(return_value=[Position("TQQQ", 2.0, sellable)])
            await desk.says(reason, f"{name}: a night sale went out")
        finally:
            desk.close()


async def _day_and_night(directory: Path, clock: list) -> None:
    """A fund of the day rests at night, and a fund of the night does not outlive the opening."""
    desk = _Desk(directory / "rests", clock, "11-04 15:00")
    try:
        await desk.buy("11-04 15:00")
        require(desk.terms()[4] == "regular_hours", "The day sent a night order")
        for change in (-.006, .006):
            desk.go("11-04 22:00" if change < 0 else "11-05 02:00")
            desk.trend(change)
            await desk.says("TQQQ: BOUGHT_IN_THE_DAY", "A fund bought in the day did not rest at night", "NO_TICKET")
        desk.go("11-05 10:15")  # The day has collected prices of its own by then.
        desk.trend(-.006)
        await desk.cycle("RESPONSE_RECORDED", "A fund of the day was not sold in the next day")
        require(desk.terms()[::4] == ("sell", "regular_hours"), f"It was sold by {desk.terms()}")
        await desk.buy("11-05 22:00")
        require(desk.terms()[4] == "all_day_hours", "The night did not buy after the fund of the day was sold")
    finally:
        desk.close()

    for name, night in (("goes on", True), ("day only", False)):
        desk = _Desk(directory / f"opening, {name}", clock)
        try:
            await desk.buy("11-05 08:00")
            desk.go("11-05 09:00")
            desk.trend(.006)
            await desk.says("", "A night that holds what it may went on, or called one share too dear", "NO_TICKET")
            if not night:
                desk.engine.stop()
                desk.scope = replace(desk.scope, night=False)
                desk.start()
            desk.go("11-05 09:30")
            desk.trend(.006)  # The rule would keep it.
            found = await desk.cycle("RESPONSE_RECORDED", f"{name}: what the night bought outlived the opening")
            require(found["reasons"] == ["BOUGHT_AT_NIGHT"] and desk.terms()[::4] == ("sell", "regular_hours") and not desk.broker.positions.get("TQQQ"),
                    f"{name}: what the night bought was sold by {desk.terms()} because of {found['reasons']}")
        finally:
            desk.close()


async def _beside_a_stock(directory: Path, clock: list) -> None:
    """A stock that is held stays untouched at night, whatever its report says, and bars no fund. The day asks for it again at once."""
    desk = _Desk(directory / "stock", clock, "11-04 15:00", symbols=("TQQQ", "SQQQ", "AAPL"))
    try:
        bought = EquityOrderIntent("00000000-0000-4000-8000-000000000001", "AAPL", "buy", "fixture", dollar_amount=100.01)
        desk.ledger.reserve(ACCOUNT, "fixture", bought)
        desk.ledger.mark_submitting(bought.ref_id, submitted_at=clock[0], notional=100.01)
        desk.ledger.observe(ACCOUNT, bought.ref_id, await desk.broker.place_order(ACCOUNT, bought), observed_at=clock[0])
        await desk.buy("11-04 22:00")
        require(desk.terms()[:2] == ("buy", "TQQQ") and desk.broker.positions["AAPL"] == 1.0, f"Beside a stock the night sent {desk.terms()}")
        # A check that runs into the opening asks once more, now for the stock as well.
        desk.go("11-05 09:29:59")
        desk.broker.quoted.clear()
        desk.broker.latency = 2.0
        await desk.source.snapshot()
        require(desk.broker.quoted == [{"QQQ", "TQQQ", "SQQQ"}, {"QQQ", "TQQQ", "SQQQ", "AAPL"}], f"Across the opening it asked for {desk.broker.quoted}")
    finally:
        desk.close()


async def _just_before_sending(directory: Path, clock: list) -> None:
    """The hours are looked at once more when an order is ready: the reads and the order review took time."""
    for name, begins, seconds, reason in (("evening", "11-04 19:54:30", 40, "NIGHT_PAUSE"), ("end of the approval", "11-04 22:54:30", 40, "NIGHT_PAUSE"),
                                          ("closing bell", "11-04 15:59:30", 40, "REGULAR_SESSION_CLOSED"), ("in time", "11-04 19:54:00", 40, None)):
        desk = _Desk(directory / f"late, {name}", clock, begins, max_quote_age_seconds=60.0, **(
            {"expires_at": _at("11-04 23:00")} if name == "end of the approval" else {}))
        try:
            desk.trend(.006)
            orders_since = desk.ledger.orders_since

            def slow(*arguments, desk=desk, seconds=seconds, orders_since=orders_since):
                desk.advance(seconds=seconds)  # After the hours were judged for the last time before this one.
                return orders_since(*arguments)

            assess = "grande_alpha.execution.mixed_engine.assess_ticket"
            with patch.object(desk.ledger, "orders_since", slow), patch(assess, return_value={"allowed": True, "estimated_notional": 160.02, "reasons": []}):
                if reason:
                    await desk.says(reason, f"{name}: an order went out too late")
                    require(not desk.ledger.unresolved(ACCOUNT) and desk.engine.authority_id, f"{name}: the order that was held back left a trace")
                else:
                    await desk.cycle("RESPONSE_RECORDED", "An order in time was held back")
        finally:
            desk.close()

    # In a quiet time Robinhood is not even asked for an order review.
    desk = _Desk(directory / "quiet", clock, "11-04 19:57")
    try:
        desk.trend(.006)
        await desk.says("NIGHT_PAUSE", "A night order went out right before 8 PM")
        require(not desk.broker.judged, "A quiet time asked for an order review")
    finally:
        desk.close()

    # Prices of the night are no reason for an order of the day, nor the reverse, and nothing is counted in between.
    for name, asked, sent in (("opening", "11-05 09:29:58", "11-05 09:30:01"), ("close", "11-04 15:59:58", "11-04 16:00:01"), ("weekend", "11-06 19:59:58", "11-06 20:00:01"),
                              ("closed", "11-06 20:00:01", "11-06 20:00:03")):
        desk = _Desk(directory / f"across, {name}", clock, asked)
        try:
            desk.trend(.006)
            snapshot = await desk.source.snapshot()
            desk.go(sent)
            found = await desk.engine.cycle(snapshot["request"], snapshot["theses"])
            require(found["status"] == "WAITING_ON_DATA" and "opened or closed" in found["reasons"][0] and not desk.broker.orders, f"{name}: {found}")
        finally:
            desk.close()


async def _own_prices(directory: Path, clock: list) -> None:
    """Day and night each collect their own thirty minutes of prices."""
    desk = _Desk(directory / "prices", clock, "11-04 15:59")
    try:
        for at, seen in (("11-04 15:59", 60), ("11-04 16:05", 5), ("11-04 20:30", 60), ("11-05 09:29", 60), ("11-05 09:40", 10)):
            desk.go(at)
            desk.trend(.006)
            found = len(desk.source._history("QQQ", clock[0]).points)
            require(found in {seen, seen + 1}, f"At {at} the rule sees {found} of the last 60 minutes instead of {seen}")
        # A quote from the last seconds before the opening is one of the night, unless the night is not traded.
        with desk.source.db as prices:
            prices.execute("DELETE FROM quote_samples")
            prices.executemany("INSERT INTO quote_samples VALUES('QQQ',?,600,1)", [
                (_at(at).astimezone(UTC).isoformat(),) for at in ("11-05 09:29:00", "11-05 09:29:55", "11-05 09:30:20")])
        for night, seen in ((True, 1), (False, 2)):
            source = LiveDataService(desk.directory / "market.db", None, None, replace(desk.scope, night=night), AllocationPolicy(), desk.engine.thresholds)
            with contextlib.closing(source):
                found = len(source._history("QQQ", _at("11-05 09:31").astimezone(UTC)).points)
            require(found == seen, f"Shortly after the opening {found} prices count with night={night}, not {seen}")
        desk.go("11-05 09:31")
        await desk.cycle("NO_TICKET", "Without thirty minutes of its own the day bought on prices of the night")
    finally:
        desk.close()

    # A rule on bars ignores what the night of another setup recorded.
    directory = directory / "bars"
    directory.mkdir()
    source = LiveDataService(directory / "market.db", None, None, replace(desk.scope, night=False), AllocationPolicy(), desk.engine.thresholds,
                             strategy=strategy_profile("opening_breakout"))
    with contextlib.closing(source):
        times = ("11-04 15:58", "11-04 23:00", "11-05 09:20", "11-05 09:29:55", "11-05 09:31")
        with source.db as prices:
            prices.executemany("INSERT INTO quote_samples VALUES('QQQ',?,?,1)", [(_at(at).astimezone(UTC).isoformat(), 600.0 + n) for n, at in enumerate(times)])
        source.stream = MagicMock(step=source.stream.step, oldest=source.stream.oldest)
        source._restore_bars(_at("11-05 09:40").astimezone(UTC))
        found = [call.args[1] for call in source.stream.observe.call_args_list]
        require(found == [600.0, 603.0, 604.0], f"The bars were built from {found}")


async def _without_data(directory: Path, clock: list) -> None:
    """Missing data sells nothing at night and is not counted, and what the day counted stays."""
    desk = _Desk(directory / "blind", clock)
    try:
        await desk.buy("11-04 22:00")
        await desk.cycle("NO_TICKET", "The fill was not reconciled")
        desk.ledger.add_blind_seconds(ACCOUNT, {"TQQQ": 600.0})
        desk.broker.unquoted = {"QQQ"}
        for _ in range(4):
            desk.advance(hours=1)
            await desk.says("TQQQ", "A night without prices sold, or counted its minutes", "HOLDING_WITHOUT_DATA")
        require(desk.ledger.blind_minutes(ACCOUNT) == {"TQQQ": 10}, f"The night changed what the day counted: {desk.ledger.blind_minutes(ACCOUNT)}")
        desk.broker.unquoted = set()
        desk.trend(.006)
        await desk.says("", "With its prices back the night did not go on", "NO_TICKET")
        require(desk.ledger.blind_minutes(ACCOUNT) == {"TQQQ": 10}, f"The night cleared what the day counted: {desk.ledger.blind_minutes(ACCOUNT)}")
        # Not even its own quote: at night it is told, but not as something that cannot be sold.
        desk.broker.unquoted = {"QQQ", "TQQQ"}
        told = []
        await run_cycles(desk.engine, desk.source.snapshot, poll_seconds=.05, max_cycles=1, cycle_reporter=told.append)
        require(told[0]["unsold"] == {}, f"The night calls something unsellable: {told}")
        desk.start()
        desk.go("11-05 09:31")
        await run_cycles(desk.engine, desk.source.snapshot, poll_seconds=.05, max_cycles=1, cycle_reporter=told.append)
        require(told[1]["unsold"], f"The day does not say that what the night bought cannot be sold: {told}")
    finally:
        desk.close()


class _Pauses:
    """What the loop knows as asyncio, to see how long it wants to wait."""

    def __init__(self, clock: list) -> None:
        import asyncio

        self.real, self.clock, self.began, self.found = asyncio, clock, None, []

    def __getattr__(self, name: str):
        return getattr(self.real, name)

    def get_running_loop(self):
        return self

    def time(self) -> float:
        return self.clock[0].timestamp()

    async def sleep(self, seconds: float) -> None:
        if seconds and self.real.current_task().get_name() == "driver":
            self.clock[0] += timedelta(seconds=seconds)
        await self.real.sleep(0)


async def _pace(directory: Path, clock: list) -> None:
    """At night a check every 30 seconds or as rarely as the owner chose, 5 beside an order that has not ended, also by day, and at once at the opening."""
    import asyncio

    for name, begins, poll, beside, night, expected in (
            ("night", "11-04 22:00", 5, "", True, [30.0, 30.0]), ("slow", "11-04 22:00", 60, "", True, [60.0, 60.0]), ("open order", "11-04 22:00", 60, "order", True, [5.0, 5.0]),
            ("open order by day", "11-04 11:00", 300, "order", True, [5.0, 5.0]), ("open order, by the day only", "11-04 11:00", 300, "order", False, [5.0, 5.0]),
            ("before the opening", "11-05 09:29:50", 60, "", True, [10.0, 60.0]), ("day", "11-04 11:00", 5, "", True, [5.0, 5.0]), ("day only", "11-04 11:00", 5, "", False, [5.0, 5.0]),
            ("before the close", "11-04 15:59:50", 60, "", True, [10.0, 60.0]),
            # What the night bought waits for its sale: no longer than 30 seconds, and not past the opening, also when the night rests by now.
            ("not sold yet", "11-05 09:30:00", 300, "unsold", True, [30.0, 30.0]), ("all sold", "11-05 09:30:00", 300, "", True, [300.0, 300.0]),
            ("the night rests", "11-05 09:29:50", 300, "unsold", False, [10.0, 30.0, 30.0])):
        desk = _Desk(directory / f"pace, {name}", clock, begins, night=night)
        try:
            started, checks = clock[0], []

            async def snapshot(checks=checks):
                checks.append(clock[0])
                return {"request": {}, "theses": {}}

            desk.engine.cycle = AsyncMock(return_value={"status": "NO_TICKET", "submitted": False})
            desk.ledger.bought_at_night = lambda _account, beside=beside: {"TQQQ"} if beside == "unsold" else set()
            with (patch("grande_alpha.execution.mixed_engine.asyncio", _Pauses(clock)),
                  patch.object(desk.ledger, "unresolved", return_value=[{"ref": "fixture", "state": "open"}] if beside == "order" else [])):
                await asyncio.create_task(run_cycles(desk.engine, snapshot, poll_seconds=poll, max_cycles=3), name="driver")
            pauses = [round((later - earlier).total_seconds()) for earlier, later in zip((started, *checks), checks, strict=False)]
            require(len(pauses) == 3 and all(abs(found - wanted) <= 1 for found, wanted in zip(pauses[-len(expected):], expected, strict=True)),
                    f"{name}: the checks were {pauses} seconds apart")
        finally:
            desk.close()


async def _tools_missing(directory: Path, clock: list) -> None:
    """Without a way to cancel the whole night rests, the day goes on, and it is told once."""
    desk = _Desk(directory / "tools", clock, "11-04 22:00")
    tools = desk.broker.tools
    asked = []

    async def snapshot():
        asked.append(clock[0])
        return await desk.source.snapshot()

    async def look(at: str, cycles: int | None) -> None:
        import asyncio

        desk.engine.stop()
        desk.engine.arm()
        desk.go(at)
        running = asyncio.create_task(run_cycles(desk.engine, snapshot, poll_seconds=.05, max_cycles=cycles))
        if cycles is None:
            await asyncio.sleep(.2)
            running.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await running

    try:
        desk.broker.tools = [tool for tool in tools if tool["name"] != "cancel_equity_order"]
        await look("11-04 22:00", None)
        require(not asked and desk.engine.night is False and len(desk.receipts("mixed_night")) == 1, "The night went on without a way to cancel, or it was not told once")
        await look("11-05 11:00", 1)
        require(len(asked) == 1, "The day rests because of a tool of the night")
        desk.broker.tools = tools
        with patch.object(desk.broker, "tool_contract_snapshot", side_effect=BrokerError("Connect first")):
            await look("11-05 21:00", None)
        require(len(asked) == 1 and desk.engine.authority_id is None and not desk.engine.night, "Without a connection the night was judged")
        await look("11-05 22:00", 1)
        require(len(asked) == 2 and desk.engine.night is True and len(desk.receipts("mixed_night")) == 2, "The night did not go on when the tool was back")
        # A lost connection says nothing about the tools, and only the next read opens it again.
        with patch.object(desk.broker, "tool_contract_snapshot", side_effect=BrokerError("Connect first")):
            await look("11-05 23:00", 1)
        require(len(asked) == 3 and desk.engine.night is True, "A lost connection ended the night, or the session")
    finally:
        desk.close()


async def _session(directory: Path, clock: list) -> None:
    """The status has the hours in one place, and an outage is remembered for one stretch."""
    clock[0] = _at("11-04 17:00").astimezone(UTC)
    directory.mkdir()
    control = WorkerControlStore(directory / "grande_alpha.db")
    runtime = BrokerSessionRuntime(directory, control=control)
    draft = example_candidate()
    draft["scope"].update(account_number=ACCOUNT, allowed_symbols=["TQQQ"], starts_at="2026-11-04T09:30:00-05:00", expires_at=None, night=True)
    draft["strategy"] = strategy_profile("qqq_momentum").as_dict()
    candidate = directory / "setup.json"
    candidate.write_text(json.dumps(draft), encoding="utf-8")
    digest = mixed_candidate_digest(*validate_candidate(draft))
    control.review(account=ACCOUNT, candidate_path=str(candidate), scope_digest=digest, poll_seconds=5, authorization_path=str(directory / "x.json"), earnings_database=str(directory / "x.db"))
    control.start(digest)
    engine = SimpleNamespace(spare_cash=None, last_order=None, order_told=lambda: None, failures=dict, said="", arm=lambda: None, authorization_gate=None, watch=SimpleNamespace(strays={}), night=True)
    worker = SessionWorker(control, runtime)

    async def outages(running, _source, *, poll_seconds, cycle_reporter):
        for at, since in (("11-04 17:00", "11-04 17:00"), ("11-04 23:00", "11-04 17:00"), ("11-05 09:20", "11-04 17:00"),  # One night, on two dates.
                          ("11-05 09:31", "11-05 09:31"), ("11-05 15:59", "11-05 09:31"), ("11-05 16:01", "11-05 16:01")):
            clock[0] = _at(at).astimezone(UTC)
            cycle_reporter({"status": "READ_UNAVAILABLE"})
            require(runtime.last_cycle["unread_since"] == _at(since).astimezone(UTC).isoformat(), f"At {at} the outage began at {runtime.last_cycle['unread_since']}")
        for at, night, kind, phase, shown in (
                ("11-05 22:00", True, "night", "Running", "moon Live, TQQQ rests"), ("11-05 22:00", False, "closed", "Waiting for market", "clock Live, market closed"),
                ("11-06 11:00", False, "day", "Running", "sun Live, holds TQQQ"), ("11-07 11:00", True, "closed", "Waiting for market", "clock Live, market closed")):
            clock[0], running.night = _at(at).astimezone(UTC), night
            cycle_reporter({"status": "NO_TICKET"})
            status, held = worker.status(), [{"symbol": "TQQQ", "quantity": 2.0, "cost": 160.0, "at_night": False}]
            # The words go by what the engine says, not by the approval that they knew before.
            told = situation(status, day=blank_day() | {"held": held, "approval": {"starts_at": None, "expires_at": None, "night": not night}}, now=clock[0])
            require(f"{told.bar.icon} {told.bar.line1}" == shown and stretch(status, None, clock[0])["kind"] == kind, f"At {at} the words of the engine's status are {told}")
            market = status["market"]
            require((market["kind"], market["night"], runtime.phase) == (kind, night, phase) and {"starts_at", "ends_at", "next"} <= market.keys(), f"At {at} the status says {market}, {runtime.phase}")

    try:
        with patch.multiple("grande_alpha.execution.session_runtime", run_cycles=outages, LiveDataService=MagicMock(), EquityLedger=MagicMock(
                return_value=SimpleNamespace(inventory=lambda _account: {"TQQQ": 2.0}, close=lambda: None, blind_minutes=lambda _account: {})),
                            EarningsObservationStore=MagicMock(), load_api_key=MagicMock(side_effect=RuntimeError), build_production_engine=lambda *_args, **_options: engine), \
             patch.multiple(runtime, connect=AsyncMock(), permit=MagicMock(), _verify_live_account=AsyncMock()):
            await runtime.run(control.current(), recover=False)
        require(worker.status()["market"]["night"] is False, "Without a session the status says that the night is traded")
    finally:
        await worker.close()
        control.close()


def _asked(directory: Path, clock: list, starts: str, ends: str, night: bool, **limits) -> bool:
    document = example_candidate()
    document["strategy"] = strategy_profile("qqq_momentum").as_dict()
    document["scope"] |= {"account_number": ACCOUNT, "allowed_symbols": ["TQQQ"], "starts_at": _at(starts).isoformat(), "expires_at": _at(ends).isoformat(),
                          "night": night, **limits}
    clock[0] = _at(starts).astimezone(UTC)
    return can_buy(directory, directory / "earnings.db", *validate_candidate(document))


def _worth_approving(directory: Path, clock: list) -> None:
    """An approval says beforehand whether the night can still buy."""
    directory.mkdir()
    for starts, ends, night, can in (
            ("12-28 17:00", "12-28 18:00", True, True), ("12-28 17:00", "12-28 18:00", False, False),  # The night buys after half an hour of prices.
            ("12-28 17:00", "12-28 17:30", True, False), ("12-28 19:28", "12-28 20:05", True, False),  # Then only the quiet minutes would be left.
            ("12-29 09:00", "12-29 09:45", True, False), ("12-29 09:00", "12-29 10:10", True, True),  # The opening begins to collect anew.
            ("12-29 15:50", "12-29 16:20", True, False), ("12-26 12:00", "12-27 21:00", True, True), ("12-26 12:00", "12-27 20:20", True, False)):
        require(_asked(directory, clock, starts, ends, night) is can, f"From {starts} to {ends}, night={night}, GRANDE can{'not' if can else ''} buy")


    # The one order of the day is spent: with the night another may go from 8 PM on, without it from the next opening.
    AuditStore(directory / "grande_alpha.db").close()
    _trades(directory / "grande_alpha.db", ACCOUNT, _at("12-28 10:10"))
    for ends, night, can in (("12-28 19:00", True, False), ("12-28 21:00", True, True), ("12-28 21:00", False, False), ("12-29 16:00", False, True)):
        require(_asked(directory, clock, "12-28 17:00", ends, night, max_orders=1) is can,
                f"With the order of the day spent, until {ends}, night={night}, GRANDE can{'not' if can else ''} buy")


async def check_night_trading(directory: Path) -> None:
    _quiet_times()
    clock = [datetime(2026, 11, 5, 3, tzinfo=UTC)]

    async def immediate(_seconds):
        return None

    with contextlib.ExitStack() as patches:
        for name in ("broker.robinhood_mcp", "data.live_data", "execution.day_records", "execution.mixed_engine", "execution.order_watch",
                     "execution.session_runtime", "execution.settling", "execution.worker_control", "persistence.store"):
            patches.enter_context(patch(f"grande_alpha.{name}.utc_now", new=lambda: clock[0]))
        patches.enter_context(patch("grande_alpha.execution.read_retry.asyncio", new=SimpleNamespace(sleep=immediate)))
        for scenario in (_tickets, _day_and_night, _beside_a_stock, _just_before_sending, _own_prices, _without_data, _pace, _tools_missing):
            await scenario(directory, clock)
        await _session(directory / "session", clock)
        _worth_approving(directory / "approving", clock)
