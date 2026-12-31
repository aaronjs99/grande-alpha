"""The figures of the screens: the account value, GRANDE's own result of today, and the worth of each holding."""

from __future__ import annotations

import contextlib
import json
import sqlite3
from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from grande_alpha.broker.base import BrokerReadUnavailable
from grande_alpha.domain.account_models import Account, Portfolio
from grande_alpha.domain.policy import EASTERN
from grande_alpha.execution.day_records import read_day
from grande_alpha.execution.session_runtime import BrokerSessionRuntime
from grande_alpha.execution.session_worker import SessionWorker
from grande_alpha.execution.situation import money, share_prices
from grande_alpha.execution.worker_control import WorkerControlStore
from grande_alpha.interfaces.phone_view import view

from .common import record_order, require
from .engine import _EngineBroker, _EngineFixture

ACCOUNT, OTHER, CLOSED = "FIXTURE-1234", "FIXTURE-5678", "FIXTURE-9999"  # GRANDE cannot trade in the last one.
AWAY = {"worker_reachable": False, "running": None, "held": []}  # What is saved while no worker answers.


class _Broker(_EngineBroker):
    """It counts what it is asked, and can be connected."""

    def __init__(self, clock: list) -> None:
        super().__init__(clock)
        self.connected, self.asked, self.accounts, self.total = False, Counter(), [ACCOUNT], None

    async def connect(self) -> None:
        self.connected = True

    async def disconnect(self) -> None:
        self.connected = False

    async def get_accounts(self):
        self.asked["accounts"] += 1
        return [Account(number, "", "cash", number != CLOSED, "active") for number in self.accounts]

    async def get_portfolio(self, account):
        self.asked["portfolio"] += 1
        self._fail("portfolio")
        if self.total is None:
            return await super().get_portfolio(account)
        return Portfolio(self.total[account] if isinstance(self.total, dict) else self.total, 0.0, 0.0)

    async def get_positions(self, account):
        self.asked["positions"] += 1
        self._fail("positions")
        return await super().get_positions(account)

    async def get_orders(self, account):
        self.asked["orders"] += 1
        return await super().get_orders(account)

    async def get_quotes(self, symbols):
        self.asked["quotes"] += 1
        return await super().get_quotes(symbols)


class _Desk(_EngineFixture):
    """An approved session, its worker, and what the phone's page reads of both."""

    Broker = _Broker

    def __init__(self, directory: Path, clock: list) -> None:
        super().__init__(directory, clock)
        self.control = WorkerControlStore(directory / "grande_alpha.db")
        self.setup = directory / "setup.json"
        self.setup.write_text(json.dumps({"scope": {"starts_at": None, "expires_at": None, "max_exposure_usd": 100}}), encoding="utf-8")
        self.review(ACCOUNT)
        self.restart()

    def review(self, account: str) -> None:
        self.control.review(account=account, scope_digest=self.engine.digest(), candidate_path=str(self.setup), authorization_path="x", earnings_database="x", poll_seconds=5)

    def trades(self, *, night: bool) -> None:
        """The setup that is approved from here on, by day only or also at night."""
        setup = json.loads(self.setup.read_text(encoding="utf-8"))
        self.setup.write_text(json.dumps(setup | {"scope": setup["scope"] | {"night": night}}), encoding="utf-8")

    def restart(self) -> None:
        """A new process on the same records: another runtime, another engine."""
        if self.engine.authority_id is not None:
            self.engine.shutdown()
        self.start()
        self.runtime = BrokerSessionRuntime(self.directory, control=self.control, broker_factory=lambda _: self.broker, contract_validator=lambda _: None)
        self.worker, self.engine.money = SessionWorker(self.control, self.runtime), self.runtime.money

    def price(self, middle: float, symbol: str = "TQQQ") -> None:
        self.broker.prices[symbol] = (middle - .01, middle + .01)

    async def look(self, **later) -> None:
        """What a check reads, without an order."""
        self.advance(**later or {"seconds": 31})
        await self.engine._snapshot()

    def shown(self, **status) -> dict:
        """The figures, which the meter of the exposure must agree with: it has no amount while a worth is not known or old."""
        told = view(self.worker.status() | status, {}, read_day(self.directory) | {"unread": ""}, {}, now=self.clock[0])["told"]
        held, exposure = told["money"]["held"], told["meters"]["exposure"]
        known = held is not None and all(item["worth"] is not None and not item["old"] for item in held)
        require(exposure == [round(sum(item["worth"] for item in held), 2) if known else None, 100], f"Beside {held} the exposure is told as {exposure}")
        return told["money"]

    def days(self, change: str = "SELECT * FROM mixed_daily_pnl") -> list:
        with contextlib.closing(sqlite3.connect(self.audit.path)) as db, db:
            return db.execute(change).fetchall()

    def close(self) -> None:
        self.control.close()
        super().close()


def _near(found, wanted, off: float = .0051) -> bool:
    return found is wanted if wanted is None or found is None else abs(found - wanted) < off


def _of(at: str, read: str) -> bool:
    """Whether a price has the time of its quote, which is a moment before it was read."""
    return timedelta(0) < datetime.fromisoformat(read) - datetime.fromisoformat(at) < timedelta(seconds=1)


async def _days(directory: Path, clock: list) -> None:
    """From the first check ever over a night, a sale with a gain, one with a loss and a restart to a weekend."""
    desk = _Desk(directory / "days", clock)
    broker = desk.broker

    def told(message: str, today: float | None, *, symbol: str = "TQQQ", worth: float | None = None, held: bool = True) -> dict:
        found = desk.shown()
        require(_near(found["today"], today) and bool(found["held"]) is held, f"{message}: {found} instead of a result of {today}")
        if held:
            (item,) = found["held"]
            shares, paid = broker.positions[symbol], broker.orders[-1].executions[0].quantity * broker.orders[-1].executions[0].price
            require(item["symbol"] == symbol and item["shares"] == shares and _near(item["paid"], paid)
                    and _near(item["worth"], None if worth is None else shares * worth) and _near(item["gain"], None if worth is None else shares * worth - paid, .0101),
                    f"{message}: {item} instead of {shares} {symbol} at {worth}, paid {paid}")
        return found

    try:
        found = told("Before the first check", None, held=False)
        require(found == {"value": None, "value_at": None, "value_old": False, "today": None, "today_at": None, "today_old": False, "today_since": None, "held": []},
                f"Something is known before the first check: {found}")
        # The first day ever. The purchase has its worth at once, and the next check marks it.
        desk.trend(.006)
        await desk.cycle("RESPONSE_RECORDED", "The entry failed")
        shares, checked = broker.positions["TQQQ"], clock[0].isoformat()
        found = told("After the purchase", 0.0, worth=80.0)
        require(found["value"] == 1000.0 and found["value_at"] == checked and _of(found["held"][0]["at"], checked) and not found["value_old"] and not found["held"][0]["old"],
                f"The figures of the last check are told as {found}")
        desk.price(82.0)
        await desk.look()
        found = told("The first day", shares * (81.99 - 80.01), worth=82.0)
        require(_near(found["value"], broker.cash + shares * 81.99), "The account value is not the one of the check")
        require(found["today_at"] == clock[0].isoformat() and not found["today_old"] and found["today_since"] is None, f"The result of this check is told as {found}")
        # Money that comes or goes moves the account, not GRANDE's result.
        for moved in (5000.0, -5400.0):
            broker.cash += moved
            await desk.look()
            require(_near(told("After a deposit or a withdrawal", shares * 1.98, worth=82.0)["value"], broker.cash + shares * 81.99), "A deposit is missing in the account value")
        broker.cash += 400.0
        await desk.look()
        kept, last = desk.shown(), clock[0].isoformat()

        # After the last check the price goes on. From 8 PM a new day has begun, and nothing is known of it. Who trades by day only sees the
        # finished day until midnight.
        desk.price(84.0)
        for at, night, today in ((datetime(2026, 11, 4, 20, 5, tzinfo=EASTERN), True, None), (datetime(2026, 11, 4, 23, 59, tzinfo=EASTERN), False, kept["today"]),
                                 (datetime(2026, 11, 5, 0, 0, tzinfo=EASTERN), False, None)):
            clock[0] = at.astimezone(UTC)
            desk.trades(night=night)
            found = told(f"At {at} with the night {night}", today, worth=82.0)
            require(found["value"] == kept["value"] and found["value_at"] == last and _of(found["held"][0]["at"], last) and found["value_old"] and found["held"][0]["old"],
                    f"Figures of the afternoon are told in the evening without their time: {found}")
            require(today is None or found["today_at"] == last and found["today_old"], f"The result of a finished day is told as one of now: {found}")
            require((read_day(desk.directory)["lost"] is None) is (today is None), f"At {at} the loss stop's count is not the one of the day that is shown")
        # A holding without a usable price: the value is new, its worth is the old one, and a day carried over has no result of 0.
        clock[0] = datetime(2026, 11, 5, 9, 45, tzinfo=EASTERN).astimezone(UTC)
        for wrong in ({"unquoted": {"TQQQ"}}, {"lags": {"TQQQ": 90}}, {"prices": broker.prices | {"TQQQ": (80.0, 88.0)}}):
            with patch.multiple(broker, **wrong):
                await desk.look()
            require(len(desk.days()) == 2, "The day was not carried over")
            found = told(f"With {wrong}", None, worth=82.0)
            require(_of(found["held"][0]["at"], last) and found["held"][0]["old"] and found["value_at"] == clock[0].isoformat() and not found["value_old"],
                    f"A price that no sale may use is told as {found}")
        # The first mark takes over all that happened since the last one of the day before.
        await desk.look()
        told("The night counts to the new day", shares * 2, worth=84.0)
        desk.scope = replace(desk.scope, max_daily_loss_usd=50.0)
        desk.restart()
        found = told("After a restart with another setup", shares * 2)
        require(found["value"] is None and found["value_at"] is None and found["held"][0]["at"] is None, f"A new process knows an old value: {found}")
        require(found["today_old"] and found["today_at"] is None, f"A result from before the restart is told as one of now: {found}")
        await desk.look()
        told("The first check after the restart", shares * 2, worth=84.0)
        # A half-read check: the account value is new, but not the holdings and the result. So it is with a Connect after a STOP.
        read, desk.broker.failures = clock[0].isoformat(), {"positions": [ValueError("fixture")]}
        with contextlib.suppress(ValueError):
            await desk.look(minutes=2)
        found = told("After half a check", shares * 2, worth=84.0)
        require(found["value_at"] == clock[0].isoformat() and not found["value_old"] and _of(found["held"][0]["at"], read) and found["held"][0]["old"]
                and found["today_at"] == read and found["today_old"],
                f"Half a check is told as {found}")
        # Robinhood's answer without its total arrives as 0.
        with patch.object(broker, "total", 0.0):
            await desk.look(minutes=2)
            found = told("Without a total", shares * 2, worth=84.0)
            require(found["value"] > 900 and found["value_old"] and not found["held"][0]["old"], f"A missing account value is told as {found}")

        # A sale with a gain, then a purchase and a sale with a loss, both of today. The rule judges only by the prices since the opening.
        desk.advance(hours=1)
        desk.trend(-.006)
        await desk.cycle("RESPONSE_RECORDED", "The exit failed")
        desk.price(20.0, "SQQQ")
        desk.advance(seconds=31)
        await desk.cycle("RESPONSE_RECORDED", "The other fund was not bought")
        other = broker.positions["SQQQ"]
        gain = shares * 2.0  # From yesterday's last mark at 81.99 to the sale at 83.99.
        told("After a sale with a gain", gain, symbol="SQQQ", worth=20.0)
        desk.price(19.0, "SQQQ")
        await desk.look()
        told("A holding that lost", gain - other * 1.02, symbol="SQQQ", worth=19.0)
        desk.trend(.006)
        await desk.cycle("RESPONSE_RECORDED", "The second exit failed")
        clock[0] += timedelta(minutes=2)
        require(told("After a sale that no check has followed", gain - other * 1.02, held=False)["today_old"], "A result from before the sale is told as one of now")
        await desk.look()
        told("After a sale with a loss", gain - other * 1.02, held=False)

        # A day on which nothing is held and nothing traded has a result, and it is 0. A weekend has none.
        clock[0] = datetime(2026, 11, 6, 11, 0, tzinfo=EASTERN).astimezone(UTC)
        await desk.look()
        told("A day without a trade", 0.0, held=False)
        clock[0] += timedelta(minutes=9)
        require(not told("Nine minutes later", 0.0, held=False)["today_old"], "Without a holding the result is told as an old one")
        desk.trend(.006)
        await desk.cycle("RESPONSE_RECORDED", "The third entry failed")
        told("After the first purchase of a day", 0.0, worth=84.0)
        desk.price(85.0)
        await desk.look()
        told("A holding of today", broker.positions["TQQQ"] * (84.99 - 84.01), worth=85.0)
        for at, night in ((datetime(2026, 11, 6, 20, 0, tzinfo=EASTERN), True), (datetime(2026, 11, 7, 0, 0, tzinfo=EASTERN), False),
                          (datetime(2026, 11, 7, 12, 0, tzinfo=EASTERN), False), (datetime(2026, 11, 8, 19, 59, tzinfo=EASTERN), True)):
            clock[0] = at.astimezone(UTC)
            desk.trades(night=night)
            found = told("At the weekend", None, worth=85.0)
            require(found["value_old"] and found["held"][0]["old"], f"At the weekend Friday's figures have no time: {found}")
        # On Monday a price as on Friday is a result of 0 once a check has seen it. The records alone could also mean that none has.
        clock[0] = datetime(2026, 11, 9, 11, 0, tzinfo=EASTERN).astimezone(UTC)
        await desk.look()
        told("Monday at Friday's price", 0.0, worth=85.0)
        desk.restart()
        told("A result of 0 after a restart", None)
        desk.price(83.0)
        await desk.look()
        found = told("Monday counts from Friday's last mark", broker.positions["TQQQ"] * (82.99 - 84.99), worth=83.0)
        require(found["today_since"] is None, f"A weekend is told as days without GRANDE: {found}")
        clock[0] = datetime(2026, 11, 11, 11, 0, tzinfo=EASTERN).astimezone(UTC)
        desk.price(82.0)
        await desk.look()
        found = told("Wednesday counts from Monday's last mark", -broker.positions["TQQQ"], worth=82.0)
        require(found["today_since"] == "2026-11-09", f"A result of three days is told as the one of today: {found}")
        # Older fills whose days have no row would all count to today.
        desk.days("DELETE FROM mixed_daily_pnl WHERE et_date<'2026-11-11'")
        told("Without the days before", None, worth=82.0)
    finally:
        desk.close()


async def _records(directory: Path, clock: list) -> None:
    """The result by the records alone: which day, which account, and what was held overnight."""
    desk = _Desk(directory / "records", clock)
    today, night = clock[0].date().isoformat(), clock[0].replace(hour=1)  # 8 PM in New York.

    def result(days: list, *fills) -> dict | None:
        for table in ("mixed_daily_pnl", "equity_v1_fills", "equity_v1_dispatch", "equity_v1_intents"):
            desk.days(f"DELETE FROM {table}")
        for account, day, last in days:
            desk.days(f"INSERT INTO mixed_daily_pnl VALUES('{account}','{day}',99,{last},500,0)")
        with contextlib.closing(sqlite3.connect(desk.audit.path)) as db, db:
            for number, (account, side, shares, at) in enumerate(fills):
                record_order(db, account, str(number), side, shares, 50, at.isoformat())
        return read_day(desk.directory)["today"]

    try:
        earlier, mine = night - timedelta(hours=9), [(ACCOUNT, "2026-11-02", 3.0), (ACCOUNT, today, 1.0)]
        sure = {"usd": -2.0, "since": None, "unsure": False}
        for message, days, fills, wanted in (
                ("Another account's day", [*mine, (OTHER, "2026-11-03", 84.0)], (), sure),
                ("Another account's fills, and one as the first day begins", mine[1:], [(OTHER, "buy", 1, earlier), (ACCOUNT, "buy", 1, night)], sure | {"usd": 1.0}),
                ("Another account's holding", mine, [(OTHER, "buy", 1, earlier)], sure),
                ("A fill as the day begins", mine, [(ACCOUNT, "buy", 1, night)], sure),
                ("What was sold before the night", mine, [(ACCOUNT, "buy", 1, earlier), (ACCOUNT, "sell", 1, earlier)], sure),
                ("A crumb over night", mine, [(ACCOUNT, "buy", .00001, earlier)], sure),
                ("A holding over a day without GRANDE", mine, [(ACCOUNT, "buy", 1, earlier)], sure | {"since": "2026-11-02"})):
            require((found := result(days, *fills)) == wanted, f"{message}: {found} instead of {wanted}")
    finally:
        desk.close()


async def _trading_is_the_same(directory: Path, clock: list) -> None:
    """A check asks the broker for nothing more, and figures that cannot be kept change no order."""
    desk = _Desk(directory / "same", clock)
    try:
        await desk.look()
        require(desk.broker.asked == dict.fromkeys(("accounts", "orders", "portfolio", "positions", "quotes"), 1), f"A check asked the broker for {desk.broker.asked}")
        desk.engine.money = None
        desk.trend(.006)
        await desk.cycle("RESPONSE_RECORDED", "Without a place for its figures a check bought nothing")
        desk.trend(-.006)
        desk.advance(seconds=31)
        await desk.cycle("RESPONSE_RECORDED", "Without a place for its figures a check sold nothing")
    finally:
        desk.close()


async def _connect(directory: Path, clock: list) -> None:
    """A Connect reads the value of the one account that is meant and what a share costs, and works without them. A session is not asked for them."""
    desk = _Desk(directory / "connect", clock)
    broker, worker = desk.broker, desk.worker

    async def connect(**changes) -> float | None:
        with patch.multiple(broker, **{"accounts": [ACCOUNT]} | changes):
            answer = await worker.handle("connect", {"authenticate": False})
        require(answer["connected"] and len(answer["accounts"]) == len(changes.get("accounts", [ACCOUNT])), f"Connect answered {answer}")
        return desk.shown()["value"]

    try:
        for fault in ({"side_effect": BrokerReadUnavailable("fixture")}, {"side_effect": ValueError("fixture")},
                      *({"return_value": Portfolio(total, 0.0, 0.0)} for total in (0.0, float("nan"), float("inf"))),
                      {"return_value": Portfolio(1000.0, 0.0, 0.0, "GBP")}):
            read = AsyncMock(**fault)
            broker.asked.clear()
            require(await connect(get_portfolio=read) is None and read.await_count == 1, f"A Connect with {fault} shows an account value or asked again")
            require(share_prices(worker.status(), {}).keys() == {"TQQQ", "SQQQ"} and broker.asked["quotes"] == 1, f"A Connect with {fault} knows no price of a share")
        read = AsyncMock(side_effect=BrokerReadUnavailable("fixture"))
        require(await connect(get_quotes=read) == 1000.0 and read.await_count == 1, "A Connect without prices knows no account value or asked again")
        with patch.object(desk.control, "current", side_effect=sqlite3.DatabaseError("fixture")):
            require((await worker.handle("connect", {"authenticate": False}))["connected"], "Connect fails when only the figures need the control record")
        both = {"accounts": [ACCOUNT, OTHER], "total": {ACCOUNT: 1004.1, OTHER: 77.0}}
        require(await connect(**both) == 1004.1, "The value is not the one of the reviewed account")
        found, last = desk.shown(), json.loads(json.dumps(worker.status()))
        desk.price(82.0)
        with patch.object(broker, "prices", broker.prices | {"SQQQ": (20.0, 22.0)}):  # Its middle is no price.
            await connect(**both)
        prices = share_prices(worker.status(), {})
        require({symbol: price for symbol, (price, _at) in prices.items()} == {"TQQQ": 82.0, "SQQQ": 20.0} and all(_of(at, clock[0].isoformat()) for _price, at in prices.values()),
                f"A Connect of this moment tells the prices {prices}")
        require(share_prices(AWAY, last)["TQQQ"][0] == 80.0, "The last answer of a worker that is gone has lost its prices")
        require(found["value_at"] == clock[0].isoformat() and not found["value_old"], f"A Connect of this moment is told as {found}")
        # A session checks every 5 seconds, which may take a minute. Without one nothing is read again. A clock can also be set back.
        day = read_day(desk.directory)
        for seconds, running, old in ((60, False, False), (61, False, True), (64, True, False), (66, True, True), (-61, False, True)):
            found = money(worker.status() | {"running": running}, {}, day, clock[0] + timedelta(seconds=seconds))
            require(found["value_old"] is old, f"After {seconds} seconds the value counts as {'new' if old else 'old'}, with running={running}")
        clock[0] += timedelta(minutes=2)
        require(money(AWAY, last, day, clock[0])["value"] == money(AWAY, last, None, clock[0])["value"] == 1004.1, "The last answer of a worker that is gone is lost")

        # What is paid, its worth and the gain add up as they are written, although the exact gain is 1.458 here.
        (item,) = money(worker.status() | {"money": last["money"] | {"prices": {"TQQQ": [75.914, last["money"]["value_at"]]}}}, {},
                        day | {"held": [{"symbol": "TQQQ", "quantity": 1, "cost": 74.456}]}, clock[0])["held"]
        require((item["paid"], item["worth"], item["gain"]) == (74.46, 75.91, 1.45), f"The figures of a holding do not add up: {item}")

        # The owner changes the account. Neither the worker, nor its last answer, nor a day read before may tell of the other one.
        await desk.look()
        prices = share_prices(worker.status(), {})
        desk.review(OTHER)
        require(desk.shown()["value"] is None and share_prices(worker.status(), {}) == prices, "The value of another account is shown, or a price was lost")
        require(money(AWAY, last, read_day(desk.directory), clock[0])["value"] is None, "The last answer tells the value of another account")
        result = {"usd": 5.0, "since": None, "unsure": False}
        late = money(worker.status(), last, day | {"today": result, "held": [{"symbol": "TQQQ", "quantity": 1, "cost": 80}]}, clock[0])
        require(late["today"] is None and late["held"] is None, f"A day of another account is told as {late}")
        crumbs = money(worker.status(), {}, day | {"account": OTHER, "today": result | {"usd": -.001}, "held": [{"symbol": "TQQQ", "quantity": .00001, "cost": .001}]}, clock[0])
        require(str(crumbs["today"]) == "0.0" and crumbs["held"] == [], f"Less than a cent is told as {crumbs}")
        # A result of 0 beside a holding counts only once a check has marked it since that day began, also after 8 PM for a finished day.
        for hours, told in ((-1, 0.0), (1, None)):
            began, marked = (clock[0] + timedelta(hours=hours)).isoformat(), {"money": {"account": OTHER, "marked_at": clock[0].isoformat()}}
            found = money(worker.status() | marked, {}, day | {"account": OTHER, "began_at": began, "today": {"usd": 0, "since": None, "unsure": True}}, clock[0] + timedelta(hours=9))
            require(found["today"] == told, f"Marked {-hours} hours after the day began, a result that is not sure is told as {found['today']}")
        found = desk.shown(held=["9.996 TQQQ"])
        require(found["held"] is None, f"What the earlier account still holds is told as {found}")
        read = AsyncMock(side_effect=BrokerReadUnavailable("fixture"))
        require(await connect(**both, get_quotes=read) == 77.0 and share_prices(worker.status(), {}) == prices, "The value of the new account was not read, or a price was lost")
        found = money(worker.status(), {}, day | {"account": OTHER, "today": result, "held": [{"symbol": "TQQQ", "quantity": 1, "cost": 80}]}, clock[0])
        require(found["today"] == 5.0 and found["today_old"] and found["today_at"] is None, f"The result of the new account has the time of another one: {found}")

        # A session reads it at its checks, and nothing may hold up the end of a night order for as long as the engine looks after it.
        broker.asked.clear()
        with patch.object(desk.runtime, "order_look", "WAITING_ON_ORDER"):
            with patch.object(desk.control, "left_behind", lambda **_besides: {"night_open": True}):
                await connect(**both)
            require(not broker.asked["portfolio"] and not broker.asked["quotes"], "A Connect beside an open night order read the account value or prices")
            await connect(**both)
            require(broker.asked["portfolio"] == broker.asked["quotes"] == 1, "A Connect beside an order of the day, which may rest for hours, knows no figures")
        broker.asked.clear()
        desk.control.start(desk.engine.digest())
        await connect(**both)
        require(not broker.asked["portfolio"] and not broker.asked["quotes"], "A Connect for a session read the account value or prices")
    finally:
        await worker.close()
        desk.close()

    # Without a reviewed account only the one that GRANDE could trade in is meant, and nothing of an earlier sign-in stays.
    folder = directory / "unreviewed"
    folder.mkdir()
    with contextlib.closing(WorkerControlStore(folder / "grande_alpha.db")) as control:
        broker = _Broker(clock)
        worker = SessionWorker(control, BrokerSessionRuntime(folder, control=control, broker_factory=lambda _: broker, contract_validator=lambda _: None))
        for accounts, value in (([ACCOUNT, CLOSED], 1000.0), ([ACCOUNT, OTHER], None), ([ACCOUNT], 1000.0), ([OTHER], None)):
            broker.accounts, broker.failures = accounts, {"portfolio": [ValueError("fixture")] if accounts == [OTHER] else []}
            await worker.handle("connect", {})
            found = money(worker.status(), {}, read_day(folder), clock[0])
            require(found["value"] == value and found["held"] == [], f"With {accounts} and no setup the value is told as {found}")
            require(share_prices(worker.status(), {}).keys() == {"TQQQ", "SQQQ"} and broker.asked["quotes"] == 1, "Without a setup no price of a share is known")
            broker.asked.clear()
        await worker.close()


async def _session(directory: Path, clock: list) -> None:
    """The figures reach the status from the engine of a real session, and stay after its end."""
    desk = _Desk(directory / "session", clock)
    runtime = desk.runtime

    async def cycles(engine, _source, **_options):
        await engine._snapshot()

    desk.engine.shutdown()
    desk.engine.money = {}
    try:
        with patch.multiple("grande_alpha.execution.session_runtime", run_cycles=cycles, LiveDataService=MagicMock(), EarningsObservationStore=MagicMock(),
                            load_api_key=MagicMock(side_effect=RuntimeError), build_production_engine=lambda *_args, **_options: desk.engine), \
             patch.multiple(runtime, connect=AsyncMock(), permit=MagicMock(return_value=True), _verify_live_account=AsyncMock(),
                            _check_reviewed_candidate=lambda _state: (desk.scope, desk.engine.policy, desk.engine.thresholds, desk.engine.strategy)):
            await runtime.run(desk.control.start(desk.engine.digest()), recover=False)
        require(desk.shown()["value"] == 1000.0, f"The value of a session did not reach the status: {desk.worker.status()['money']}")
    finally:
        desk.close()


async def check_money(directory: Path) -> None:
    clock = [datetime(2026, 11, 4, 16, 0, tzinfo=UTC)]

    async def immediate(_seconds):
        return None

    modules = ("broker.robinhood_mcp", "data.live_data", "execution.day_records", "execution.mixed_engine", "execution.session_runtime",
               "execution.worker_control", "persistence.store")
    with contextlib.ExitStack() as patches:
        for name in modules:
            patches.enter_context(patch(f"grande_alpha.{name}.utc_now", new=lambda: clock[0]))
        patches.enter_context(patch("grande_alpha.execution.read_retry.asyncio", new=SimpleNamespace(sleep=immediate)))
        for scenario in (_days, _records, _trading_is_the_same, _connect, _session):
            await scenario(directory, clock)
