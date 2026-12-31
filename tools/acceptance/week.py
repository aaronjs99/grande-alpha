"""Whole synthetic weeks: the real loop, engine, ledger and price history, with a clock that jumps instead of waiting."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import math
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from .common import require
from .engine import _EngineBroker, _EngineFixture
from .night import NightBroker

EASTERN = ZoneInfo("America/New_York")
STEP = 20  # Seconds between two looks at the approval while nothing is open. An account lease lives for 30.
# Requests, orders and a fingerprint of both, as version 0.30.1 gave them for the same week of the same setup.
DAY_ONLY = (3191, 30, "fb4bbd099b7ed8d984babb7d845f658c113106f8ccf59afec2ee3fea9adcd2c4")


def at_new_york(text: str) -> datetime:
    """Such as "11-22 20:00", of 2026, as the records write a time."""
    return datetime.fromisoformat(f"2026-{text}").replace(tzinfo=EASTERN).astimezone(UTC)


class _Over(Exception):
    """The synthetic time is over."""


class _JumpingTime:
    """What the loop knows as asyncio. While it waits for its next check the clock jumps; everything else takes no time."""

    def __init__(self, clock: list, end: datetime, busy) -> None:
        self.clock, self.end, self.busy, self.waits, self.driver = clock, end, busy, False, asyncio.current_task()

    def __getattr__(self, name: str):
        return getattr(asyncio, name)

    def get_running_loop(self):
        return self

    def time(self) -> float:
        self.waits = self.waits or asyncio.current_task() is self.driver
        return self.clock[0].timestamp()

    def create_task(self, coroutine):
        self.waits = False  # The loop reads the market now, and next the engine works.
        return asyncio.create_task(coroutine)

    async def sleep(self, _seconds: float) -> None:
        if self.waits and asyncio.current_task() is self.driver:
            step = 5 if self.busy() else STEP
            self.clock[0] += timedelta(seconds=step - self.clock[0].timestamp() % step)
            if self.clock[0] >= self.end:
                raise _Over
        await asyncio.sleep(0)


class WeekBroker(_EngineBroker):
    """Prices that swing all the time, and a note of every request."""

    PACE = 2.1

    def __init__(self, clock: list) -> None:
        super().__init__(clock)
        self.requests: list[tuple[datetime, str]] = []
        for name in ("get_accounts", "get_portfolio", "get_positions", "get_orders", "get_quotes", "eligibility", "place_order"):
            setattr(self, name, self._noted(name, getattr(self, name)))

    def _noted(self, name: str, request):
        async def noted(*arguments):
            self.requests.append((self.clock[0], name + (f" {' '.join(arguments[0])}" if name == "get_quotes" else "")))
            self._move()
            return await request(*arguments)
        return noted

    def _move(self) -> None:
        hours = self.clock[0].timestamp() / 3600
        move = .012 * math.sin(hours * self.PACE) + .006 * math.sin(hours * .37)
        for symbol, price, times in (("QQQ", 600, 1), ("TQQQ", 80, 3), ("SQQQ", 20, -3), ("AAPL", 100, 1)):
            mid = round(price * (1 + times * move), 3)
            self.prices[symbol] = (mid - .004, mid + .004)


class WeekDesk(_EngineFixture):
    Broker = WeekBroker


class NightWeekBroker(WeekBroker, NightBroker):
    """Its night orders fill at once, partly, late, or never; and it adds up by itself what the limits allow."""

    PACE = 1.3
    FATES = ("at once", "partly", "never", "late", "at once", "while it is cancelled")

    def __init__(self, clock: list) -> None:
        super().__init__(clock)
        self.ended: dict[str, datetime] = {}  # When each night order ended.
        self.sent: list[dict] = []  # Every order, with what was held and traded when it came.
        self.night_bought: set[str] = set()

    def fate(self) -> str:
        return self.FATES[int(self.orders[-1].order_id.split("-")[1]) % len(self.FATES)]

    def open_order(self) -> bool:
        return bool(self.orders) and self.orders[-1].state not in {"filled", "cancelled", "partially_filled_rest_cancelled"}

    async def get_orders(self, account):
        if self.open_order():
            order, age = self.orders[-1], (self.clock[0] - self.orders[-1].created_at).total_seconds()
            fate = self.fate()
            if fate == "at once" or fate == "late" and age >= 40:
                self.fill_night(order.quantity - order.cumulative_quantity)
            elif fate == "partly" and age >= 10 and order.quantity > 1 and not order.executions:
                self.fill_night(1.0)
        return await super().get_orders(account)

    async def cancel_order(self, account, order_id):
        self.cancelling = "cancelled"
        if self.fate() == "while it is cancelled":
            order = self.orders[-1]
            self.fill_night(order.quantity - order.cumulative_quantity)
            self.asked.append((self.clock[0], order_id))
            return False
        return await super().cancel_order(account, order_id)

    def end(self) -> None:
        super().end()
        self.ended[self.orders[-1].order_id] = self.clock[0]

    def fill_night(self, quantity: float) -> None:
        super().fill_night(quantity, float(self.orders[-1].raw["price"]))
        if self.orders[-1].state == "filled":
            self.ended[self.orders[-1].order_id] = self.clock[0]

    async def place_order(self, account, intent):
        held = {symbol: quantity * self.prices[symbol][1] for symbol, quantity in self.positions.items() if quantity * self.prices[symbol][1] > .01}
        price = intent.limit_price or self.prices[intent.symbol][intent.side == "buy"]
        amount = intent.dollar_amount or intent.quantity * price
        self.sent.append({"at": self.clock[0], "index": len(self.orders), "night": intent.night, "side": intent.side, "symbol": intent.symbol, "amount": amount, "quantity": intent.quantity,
                          "price": intent.limit_price, "held": held, "open": self.open_order(), "cash": self.cash, "from_night": set(self.night_bought)})
        if intent.side == "buy" and not held.get(intent.symbol):
            (self.night_bought.add if intent.night else self.night_bought.discard)(intent.symbol)
        return await super().place_order(account, intent)


class NightWeekDesk(_EngineFixture):
    Broker = NightWeekBroker


async def run_week(desk: _EngineFixture, begin: datetime, end: datetime, *, poll_seconds: float, reporter=None) -> None:
    """Let the armed engine work from one moment to another, as a worker does."""
    from grande_alpha.execution.mixed_engine import run_cycles

    desk.advance(seconds=(begin - desk.clock[0]).total_seconds())
    time = _JumpingTime(desk.clock, end, getattr(desk.broker, "open_order", lambda: False))
    with patch("grande_alpha.execution.mixed_engine.asyncio", time), contextlib.suppress(_Over):
        await run_cycles(desk.engine, desk.source.snapshot, poll_seconds=poll_seconds, cycle_reporter=reporter)


async def day_only_week(directory: Path, clock: list) -> tuple[int, int, str]:
    """A setup without the night in the week of Thanksgiving, with the half day after it: when it asks for what, and each order."""
    reported = at_new_york("11-20 09:00")
    event = {"event_id": "fixture", "symbol": "AAPL", "source_id": "fixture", "actual_eps": 2.0, "consensus_eps": 1.0,
             "actual_basis": "eps", "consensus_basis": "eps", "actual_period": "Q3", "consensus_period": "Q3", "actual_currency": "USD",
             "consensus_currency": "USD", "price_currency": "USD", "reference_price": 90.0, "post_price": 95.0, "bid": 95.0, "ask": 95.01} | {
        name: (reported + timedelta(minutes=minutes)).isoformat() for name, minutes in (
            ("consensus_available_at", -90), ("reference_at", -60), ("reference_available_at", -59), ("announced_at", 0), ("actual_available_at", 1),
            ("post_at", 2), ("post_available_at", 3), ("quote_at", 4), ("quote_available_at", 4))}
    desk = WeekDesk(directory / "day only", clock, symbols=("TQQQ", "SQQQ", "AAPL"), events=(event,), max_order_usd=100.0, max_daily_notional_usd=700.0)
    try:
        await run_week(desk, at_new_york("11-22 18:00"), at_new_york("11-28 00:00"), poll_seconds=300)
        told = [f"{at.isoformat()} {name}" for at, name in desk.broker.requests] + [
            f"{order.created_at.isoformat()} {order.side} {order.symbol} {order.quantity} {order.dollar_amount} {order.raw['type']} {order.raw['market_hours']}"
            for order in desk.broker.orders]
        return len(desk.broker.requests), len(desk.broker.orders), hashlib.sha256(json.dumps(told).encode()).hexdigest()
    finally:
        desk.close()


async def night_week(desk: NightWeekDesk, begin: str, end: str, open_hours: dict[str, tuple[tuple[str, str], ...]], reporter) -> None:
    """The night is on. The hours are written out here, so that a wrong calendar of the engine cannot hide itself."""
    await run_week(desk, at_new_york(begin), at_new_york(end), poll_seconds=300, reporter=reporter)
    broker, scope = desk.broker, desk.scope
    hours = {kind: [tuple(map(at_new_york, pair)) for pair in pairs] for kind, pairs in open_hours.items()}
    five, used = timedelta(minutes=5), {}
    for sent in broker.sent:
        at, kind = sent["at"], "night" if sent["night"] else "day"
        within = [(opens, closes) for opens, closes in hours[kind] if opens <= at < closes]
        told = f"{at.astimezone(EASTERN):%a %H:%M:%S}: {sent}"
        require(bool(within), f"A {kind} order left outside its hours, {told}")
        require(not sent["open"], f"An order left beside an open one, {told}")
        if sent["night"]:
            local = at.astimezone(EASTERN)
            require(within[0][1] - at >= five and all(abs(local - local.replace(hour=hour, minute=0, second=0)) >= five for hour in (4, 20)),
                    f"A night order left at a quiet time, {told}")
            require(sent["symbol"] in {"TQQQ", "SQQQ"} and sent["quantity"] == int(sent["quantity"]) and round(sent["price"], 2) == sent["price"],
                    f"A night order is not for whole shares of a fund at whole cents, {told}")
            require({"TQQQ", "SQQQ"} & sent["held"].keys() <= sent["from_night"], f"A fund bought in the day did not rest, {told}")
        # The limits of a day bar purchases. What was sold counts, too, and so does each order of which anything was filled.
        count, traded = used.get(day := (at.astimezone(EASTERN) + timedelta(hours=4)).date(), (0, 0.0))
        require(sent["amount"] <= scope.max_order_usd + 1e-6, f"An order is larger than allowed, {told}")
        if sent["side"] == "buy":
            require(count < scope.max_orders and traded + sent["amount"] <= scope.max_daily_notional_usd + 1e-6, f"Bought beyond the limits of a day, {told}, {count, traded}")
            require(sum(sent["held"].values()) + sent["amount"] <= scope.max_exposure_usd + 1e-6 and sent["amount"] <= sent["cash"], f"Too much was bought, {told}")
        filled = sum(part.quantity * part.price for part in broker.orders[sent["index"]].executions)
        used[day] = count + bool(filled), traded + filled
    for order in broker.orders:
        if order.raw["market_hours"] == "all_day_hours":
            closes = next(closes for opens, closes in hours["night"] if opens <= order.created_at < closes)
            require(order.order_id in broker.ended and broker.ended[order.order_id] < closes, f"A night order was still open at {closes}: {order}")
    for opens, _closes in hours["day"]:
        if (at_open := [sent for sent in broker.sent if sent["at"] >= opens][:1]) and (kept := at_open[0]["from_night"] & at_open[0]["held"].keys()):
            require(at_open[0]["at"] == opens and at_open[0]["side"] == "sell" and at_open[0]["symbol"] in kept, f"What the night bought was not sold at {opens}: {at_open}")
    for at, name in broker.requests:
        require(any(opens <= at < closes for pairs in hours.values() for opens, closes in pairs), f"{name} was asked at {at}, when everything is closed")


@contextlib.contextmanager
def synthetic_clock(clock: list):
    """Every part of GRANDE that a week needs reads this clock."""
    with contextlib.ExitStack() as patches:
        for name in ("data.live_data", "execution.day_records", "execution.mixed_engine", "execution.order_watch", "execution.settling", "persistence.store"):
            patches.enter_context(patch(f"grande_alpha.{name}.utc_now", new=lambda: clock[0]))
        yield


THANKSGIVING = {
    "night": (("11-22 20:00", "11-23 09:30"), ("11-23 16:00", "11-24 09:30"), ("11-24 16:00", "11-25 09:30"), ("11-25 16:00", "11-25 20:00"),
              ("11-26 20:00", "11-27 09:30"), ("11-27 13:00", "11-27 17:00")),
    "day": (("11-23 09:30", "11-23 16:00"), ("11-24 09:30", "11-24 16:00"), ("11-25 09:30", "11-25 16:00"), ("11-27 09:30", "11-27 13:00"))}
CLOCKS_CHANGE = {
    "night": (("10-30 16:00", "10-30 20:00"), ("11-01 20:00", "11-02 09:30"), ("11-02 16:00", "11-03 09:30")),
    "day": (("10-30 09:30", "10-30 16:00"), ("11-02 09:30", "11-02 16:00"), ("11-03 09:30", "11-03 16:00"))}


async def check_week(directory: Path) -> None:
    clock = [at_new_york("11-22 00:00")]
    with synthetic_clock(clock):
        found = await day_only_week(directory, clock)
        require(found == DAY_ONLY, f"A setup without the night no longer does what it did before: {found}")
        seen: Counter = Counter()

        def note(result: dict) -> None:
            seen.update([result["status"], *(reason.split(": ")[-1] for reason in result.get("reasons", ()))])

        for name, begin, end, hours, limits in (("thanksgiving", "11-22 18:00", "11-28 00:00", THANKSGIVING, {}),
                                                # With so little for a day, its limits are what ends the buying.
                                                ("clocks change", "10-30 14:00", "11-03 11:00", CLOCKS_CHANGE, {"max_daily_notional_usd": 700.0, "max_orders": 9})):
            desk = NightWeekDesk(directory / name, clock, **{"night": True, "max_order_usd": 170.0} | limits)
            try:
                await night_week(desk, begin, end, hours, note)
                seen.update(f"{sent['side']} at night" if sent["night"] else f"{sent['side']} by day" for sent in desk.broker.sent)
                seen.update(f"{order.state} at night" for order in desk.broker.orders if order.raw["market_hours"] == "all_day_hours")
            finally:
                desk.close()
        # Weeks in which one of these never happened would prove less than they seem to.
        missing = {"buy at night", "sell at night", "buy by day", "sell by day", "filled at night", "cancelled at night", "partially_filled_rest_cancelled at night",
                   "BOUGHT_AT_NIGHT", "BOUGHT_IN_THE_DAY", "NIGHT_PAUSE", "NIGHT_ORDER_WAS_NOT_TAKEN", "ORDER_OR_DAILY_CAP"} - seen.keys()
        require(not missing, f"The weeks were too quiet, without {missing}: {seen}")
        require("ONE_SHARE_OVER_LIMIT" not in seen, f"One share costs less than an order may, and the owner is told that it costs more: {seen}")
