"""What the first screen shows while a rule waits, compared with what the real rule and engine do a moment later."""

from __future__ import annotations

import contextlib
import json
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from grande_alpha.domain.account_models import Portfolio
from grande_alpha.domain.policy import EASTERN, market_stretch
from grande_alpha.execution.day_records import _fills, blank_day, loss_stop, open_records
from grande_alpha.execution.equity_execution import EquityOrderIntent
from grande_alpha.execution.situation import Trouble, situation
from grande_alpha.execution.situation import clock as clock_words
from grande_alpha.interfaces.phone_view import view
from grande_alpha.strategy.registry import strategy_profile
from grande_alpha.strategy.stream import QuoteStream

from .common import require
from .desk import live
from .night import ACCOUNT, NightBroker, _at
from .night_trading import _Desk

# Every rule for real money as it comes, and with settings of the owner's own beside another least confidence.
SETUPS = tuple((rule, interval, confidence, own) for rule, settings in {
    "qqq_momentum": ((0, .6, {}), (0, .3, {"lookback_minutes": 45, "entry_bps": 80}), (0, .9, {"entry_bps": 5})),
    "day": ((60, .6, {}), (60, .3, {"average_bps": 30}), (60, .9, {"average_bps": 5})),
    "close_momentum": ((300, .6, {}), (60, .3, {"close_momentum_bps": 40}), (60, 1.0, {"close_momentum_bps": .1})),
    "first_half_hour_momentum": ((300, .6, {}), (60, .2, {"close_momentum_bps": 3})),
    "opening_breakout": ((300, .6, {}), (60, .3, {"opening_range_minutes": 45, "breakout_buffer_bps": 9}), (60, .9, {"breakout_buffer_bps": .1})),
}.items() for interval, confidence, own in settings)
HAIR = 1e-6


class _Watched(_Desk):
    """The real plan, price history, engine and ledger, and what a screen is told after each check."""

    def __init__(self, directory: Path, clock: list, at: str, rule: str = "qqq_momentum", interval: int | None = None, *,
                 confidence: float = .6, own: dict | None = None, **limits) -> None:
        self.without: dict[str, list[str]] = {}
        self.confidence, self.profile = confidence, strategy_profile(rule, interval_seconds=interval, **own or {})
        super().__init__(directory, clock, at, **{"night": rule == "qqq_momentum", "strategy": self.profile} | limits)

    def day(self) -> dict:
        with open_records(self.directory) as db:
            held, loss = _fills(db, ACCOUNT)[0], loss_stop(db, ACCOUNT)
        ends = self.scope.expires_at
        return blank_day() | {"held": held, "loss": loss, "poll_seconds": 60, "approval": {
            "starts_at": self.scope.starts_at.isoformat(), "expires_at": ends and ends.isoformat(), "night": self.scope.night}}

    def lay(self, price: Callable[[datetime], float], since: str) -> None:
        """Lay a day of prices, one each 20 seconds until now, as a restarted session finds them."""
        first, now = _at(since), self.clock[0].astimezone(EASTERN)
        rows = [at for second in range(0, int((now - first).total_seconds()), 20)
                if market_stretch(at := first + timedelta(seconds=second), self.scope.night)[0].kind != "closed"]
        with self.source.db as db:
            db.execute("DELETE FROM quote_samples WHERE symbol='QQQ'")
            db.executemany("INSERT INTO quote_samples VALUES('QQQ',?,?,0)", ((_utc(at), price(at)) for at in rows))
        self.price(price(now))
        self.source.stream = QuoteStream(self.profile)

    def price(self, mid: float, half: float = .01) -> None:
        self.broker.prices["QQQ"] = mid - half, mid + half

    async def stock(self) -> None:
        """One share of a stock, bought before."""
        bought = EquityOrderIntent("00000000-0000-4000-8000-000000000001", "AAPL", "buy", "fixture", dollar_amount=100.01)
        self.ledger.reserve(ACCOUNT, "fixture", bought)
        self.ledger.mark_submitting(bought.ref_id, submitted_at=self.clock[0], notional=100.01)
        self.ledger.observe(ACCOUNT, bought.ref_id, await self.broker.place_order(ACCOUNT, bought), observed_at=self.clock[0])
        self.broker.orders.clear()
        self.advance(minutes=1)

    def records(self) -> list[str]:
        with open_records(self.directory) as db:
            return list(db.iterdump())

    async def check(self, seconds: float = 1) -> dict | None:
        """One check, as `run_cycles` makes it and the worker tells it."""
        self.advance(seconds=seconds)
        snapshot = await self.source.snapshot()
        self.result = await self.engine.cycle(snapshot["request"], snapshot["theses"])
        outlook = self.engine.outlook()
        lacks = {"ready": (), "later": (), "no_prices": ("signal", "QQQ")}.get(snapshot["coverage"]["rule_state"], ("signal",))
        self.without = {name: self.without.get(name, [self.clock[0].isoformat(), ""]) for name in lacks}
        self.status = live(self.result["status"], *self.result.get("reasons", ()), held=self.ledger.inventory(ACCOUNT), cover=snapshot["coverage"],
                           at=self.clock[0].isoformat(), outlook=outlook, without=self.without, failed=self.engine.failures() or {}) | {"market": {"night": self.engine.night}}
        return self.told()

    def told(self) -> dict | None:
        return situation(self.status, day=self.day(), now=self.clock[0]).watch

    @property
    def orders(self) -> list[tuple[str, str]]:
        return [(order.side, order.symbol) for order in self.broker.orders]


def _utc(at: datetime) -> str:
    return at.astimezone(UTC).isoformat()


def _prices(rule: str, figure: float, now: datetime) -> Callable[[datetime], float]:
    """A day after which the rule sees this figure: the move of QQQ, its distance from the average, or for a rule with a range its price beside
    a range of 599 to 601."""
    if rule == "opening_breakout":
        return lambda at: 599 + at.minute % 3 if at < _at("11-04 10:15") else figure
    if rule == "day":  # The last complete minute alone has another price, which is part of the average too.
        closed = now.astimezone(EASTERN).replace(second=0, microsecond=0)
        minutes, size = round((closed - _at("11-04 09:30")).total_seconds() / 60), 1 + figure
        return lambda at: 600 if at < closed - timedelta(minutes=1) else 600 * size * (minutes - 1) / (minutes - size)
    begins = {"qqq_momentum": now, "close_momentum": _at("11-04 09:30:01"), "first_half_hour_momentum": _at("11-04 09:30")}[rule]
    return lambda at: 600 if at < begins else 600 * (1 + figure)


async def _edges(directory: Path, clock: list) -> None:
    """A hair before a figure nothing happens, and a hair beyond it the engine buys or sells at once."""
    for number, (rule, interval, confidence, own) in enumerate(SETUPS):
        at = "11-04 11:00" if rule in {"qqq_momentum", "opening_breakout"} else "11-04 15:40"
        since, middle = "11-03 15:30" if rule == "first_half_hour_momentum" else "11-04 09:30", 600 if rule == "opening_breakout" else 0

        def opened(name, setup=(rule, interval), more=(confidence, own), at=at, number=number):
            return _Watched(directory / f"edge-{number}-{name}", clock, at, *setup, confidence=more[0], own=more[1], night=False)

        async def sees(desk, figure, rule=rule, since=since):
            desk.advance(minutes=1)
            desk.lay(_prices(rule, figure, clock[0]), since)
            return await desk.check()

        desk = opened("before")
        told = await sees(desk, middle)
        seen = desk.status["data_coverage"]["figures"]["gauge"]
        buys, once = seen["buys"], rule == "first_half_hour_momentum"  # This one looks at QQQ once a day, so nothing moves any more.
        require(buys["SQQQ"] < middle < buys["TQQQ"] and seen["value"] == middle and seen["range"] == ([599, 601] if middle else None) and not told["barred"]
                and (told["kind"], told["gauge"] and told["gauge"]["buys"], told["why"]) == (("blocked", None, "No buying today") if once else ("judging", buys, "")),
                f"{rule} waits as {told}")
        for fund, edge in buys.items():
            near = await sees(desk, edge + (middle - edge) * HAIR)
            require(not desk.orders and near["kind"] == told["kind"] and (once or near["gauge"]["buys"] == buys), f"{rule} just before it buys {fund} at {edge}: {near}, {desk.orders}")
            beyond, away = opened(fund), (1 if fund == "TQQQ" else -1) * HAIR * (middle or 1)
            try:
                # The purchase names its own latest sale at once.
                bought = await sees(beyond, edge - (middle - edge) * HAIR)
                latest = clock[0] + timedelta(days=2) if rule not in {"close_momentum", "first_half_hour_momentum"} else _at("11-05 09:30") + timedelta(minutes=max(30, beyond.profile.warmup_minutes))
                require(beyond.orders == [("buy", fund)] and (bought["kind"], bought["fund"], bought["sells_by"]) == ("holding", fund, _utc(latest)),
                        f"{rule} just beyond {edge} orders {beyond.orders} and tells {bought}, not {latest}")
                turn = beyond.status["data_coverage"]["figures"]["gauge"]["turns"][fund]
                held = await sees(beyond, turn + away)
                require(len(beyond.orders) == 1 and held["kind"] == "holding" and (held["gauge"] is None if once else (
                    held["gauge"]["buys"] is None and held["gauge"]["turn"] == (turn if middle else held["gauge"]["first"] * (1 + turn))
                    and (held["gauge"]["price"] > held["gauge"]["turn"]) is (fund == "TQQQ"))), f"{rule} just before it sells {fund} at {turn}: {held}")
                beyond.broker.prices[fund] = 79.0, 81.0
                for _ in range(2):  # As long as no order can go out, the mark stands beyond the turn, and nothing promises the next check.
                    stuck = await sees(beyond, turn - away)
                    require(len(beyond.orders) == 1 and (stuck["kind"], stuck["why"], stuck["gauge"], stuck["sells_by"]) == ("selling", "Quote too old or too wide", None, None),
                            f"{rule} cannot sell {fund} beyond {turn}: {stuck}")
                beyond.broker.prices[fund] = 79.99, 80.01
                await sees(beyond, turn - away)
                require(beyond.orders[1:] == [("sell", fund)], f"{rule} just beyond {turn} orders {beyond.orders}")
            finally:
                beyond.close()
        desk.close()


async def _moving(directory: Path, clock: list) -> None:
    """A gauge is only drawn for a figure that the next prices still change; what a rule has settled for the day is told in words."""
    for number, (rule, move, funds, says) in enumerate((
            ("qqq_momentum", .0024, "TQQQ SQQQ", ""), ("close_momentum", .0024, "TQQQ SQQQ", ""), ("opening_breakout", .0024, "TQQQ SQQQ", ""),
            ("first_half_hour_momentum", .0024, "TQQQ SQQQ", "moved only +0.24%"), ("first_half_hour_momentum", -.002999, "TQQQ SQQQ", "moved only \u22120.29%"),
            ("first_half_hour_momentum", -.0051, "TQQQ", "moved \u22120.51%"), ("first_half_hour_momentum", .0051, "TQQQ SQQQ", "TQQQ"), ("first_half_hour_momentum", -.0051, "TQQQ SQQQ", "SQQQ"))):
        first = _prices(rule, 600.5 if rule == "opening_breakout" else move, _at("11-04 09:30"))
        for at in ("11-04 10:06", "11-04 15:36") if says else ("11-04 15:36",):
            desk = _Watched(directory / f"moving-{number}-{at[-2:]}{at[6:8]}", clock, at, rule, 300 if rule != "qqq_momentum" else None, night=False, symbols=tuple(funds.split()))
            try:
                desk.lay(first, "11-03 15:30")
                told, bar = await desk.check(), situation(desk.status, day=desk.day(), now=clock[0]).bar
                if says in funds.split():
                    late = at.endswith("15:36")
                    require(desk.orders == [("buy", says)] * late and (told["kind"], told["fund"], told["until"], bar.line2) == (
                        ("holding", says, None, bar.line2) if late else ("time", says, _utc(_at("11-04 15:35")), f"Until {clock_words(_at('11-04 15:35'))}")),
                        f"{rule}, settled for {says}, is told at {at} as {told} and {bar}")
                    continue
                if says:
                    require((told["kind"], told["why"], told["line"], told["until"], told["gauge"], bar.line1) == (
                        "blocked", "No buying today", f"QQQ {says} by {clock_words(_at('11-04 10:00'))}", None, None, "Live, not buying"), f"{rule} is told at {at} as {told} and {bar}")
                else:
                    require(told["kind"] == "judging", f"{rule} is told as {told}")
                before = told["gauge"]
                for _ in range(12):
                    desk.price(desk.broker.prices["QQQ"][0] + .05)
                    told = await desk.check(50)
                require(not desk.orders and (told["gauge"] is None if says else told["gauge"]["value"] > before["value"]), f"{rule} draws a figure that does not move: {before}, {told}")
            finally:
                desk.close()


async def _waiting(directory: Path, clock: list) -> None:
    """QQQ moves strongly from the first price on. The ring ends when the engine buys, and the latest sale it names is when it sells."""
    horizon, cash = "HOLDING_HORIZON_REACHED", "RULE_WANTS_CASH"
    for number, (rule, interval, begins, says, until, sale, why) in enumerate((
            ("qqq_momentum", None, "11-04 09:30", ["collecting"], "11-04 10:00", "11-06 10:00", horizon),
            ("qqq_momentum", None, "11-04 13:10", ["collecting"], "11-04 13:40", "", ""),
            ("close_momentum", 300, "11-04 09:30", ["time"], "11-04 15:35", "11-05 10:00", cash),
            ("close_momentum", 60, "11-04 15:21", ["time"], "11-04 15:31", "", ""),  # A restart: the prices since the opening are there.
            ("first_half_hour_momentum", 300, "11-04 09:30", ["collecting", "blocked", "time"], "11-05 15:35", "11-06 10:05", cash),
            ("opening_breakout", 300, "11-04 09:30", ["time"], "11-04 10:05", "11-06 10:05", horizon),
            ("opening_breakout", 60, "11-04 09:30", ["time"], "11-04 10:01", "", ""),
            ("day", 60, "11-04 09:30", ["collecting"], "11-04 10:00", "11-06 10:00", horizon))):
        desk, step = _Watched(directory / f"wait-{number}", clock, begins, rule, interval, night=False), 30 if interval == 60 else 100
        told, heard, bought, last = None, [], False, None
        desk.broker.lags = dict.fromkeys(desk.broker.prices, 0)

        def rising(at, slow=step):  # By a dollar a bar at least, so that each breaks out of the range before it.
            return 600 + (at - _at("11-04 09:30")).total_seconds() / slow

        if interval:
            desk.lay(rising, "11-04 09:30")
        try:
            while len(desk.orders) < (2 if sale else 1):
                now = clock[0].astimezone(EASTERN)
                require(now < _at("11-06 15:59"), f"{rule} never traded: {told}")
                desk.price(rising(now))  # Also overnight it rises, so that a rule that may stay does.
                if number % 2 and now.minute % 7 == 0:
                    desk.source.stream = QuoteStream(desk.profile)  # A restart changes nothing.
                told = await desk.check(0)
                if len(desk.orders) == 1 and not bought:
                    bought = True
                    require(_at(until) <= now < _at(until) + timedelta(seconds=step), f"{rule} from {begins} on bought at {now}, not from {until} on")
                elif told and not bought:
                    heard += [told["kind"]] if told["kind"] not in heard else []
                    require(told["until"] == (None if heard[-1] != says[-1] else _utc(_at(until))) and (told["done"] is None) == (told["kind"] != "collecting"),
                            f"{rule} at {now} waits as {told}")
                    if told["kind"] == "collecting":
                        require(told["needed"] == 30 and 0 <= told["done"] < 30 and told["since"] == _utc(_at(begins)), f"Collected at {now}: {told}")
                elif told:
                    last = told["sells_by"]
                    require(told["kind"] == "holding" and _utc(_at(sale)) <= last <= _utc(_at(sale) + timedelta(seconds=step)), f"{rule} holds at {now} as {told}")
                    bar = situation(desk.status, day=desk.day(), now=clock[0]).bar.line2
                    require("Sells" not in bar, f"The bar says {bar!r} beside a latest sale at {last}")
                desk.advance(seconds=step)
                if clock[0] >= _at(f"{now:%m-%d} 16:00"):
                    desk.go(f"{now + timedelta(days=1):%m-%d} 09:30")
            require(heard == says and (not sale or last <= _utc(now) < _utc(datetime.fromisoformat(last) + timedelta(seconds=step)) and desk.result["reasons"] == [why]),
                    f"{rule} said {heard}, sold at {now} instead of {last} for {desk.result}")
        finally:
            desk.close()


async def _night(directory: Path, clock: list) -> None:
    """The night collects prices of its own, a hole begins them anew, and no moment is named at which no night order may go out."""
    for number, (begins, until, hole, ends) in enumerate((
            ("11-04 22:00", "11-04 22:30", 0, None), ("11-04 16:00:01", "11-04 16:30", 0, None), ("11-04 22:00", "11-04 23:01", 16, None),
            ("11-04 19:20", "11-04 19:50", 0, None), ("11-04 19:26", "11-04 20:05", 0, None), ("11-05 03:30", "11-05 04:05", 0, None),
            ("11-05 08:54", "11-05 09:24", 0, None), ("11-05 08:56", "11-05 10:00", 0, None), ("11-04 22:00", "the approval ends", 0, "11-04 22:34"),
            ("11-05 08:56", "the approval ends", 0, "11-05 09:50"), ("11-06 19:30", "the market closes", 0, None), ("11-04 22:00", "11-04 22:30", 0, "11-04 22:36"))):
        desk = _Watched(directory / f"night-{number}", clock, begins, expires_at=ends and _at(ends))
        try:
            known, step, opens = until[0].isdigit(), 100, _at("11-05 09:30")
            morning = known and _at(begins) < opens < _at(until)  # The day collects its own prices, and its first one comes a step after the opening.
            late = timedelta(seconds=2 * step if morning else 0)
            while not desk.orders:
                now = clock[0].astimezone(EASTERN)
                minutes = (now - _at(begins)).total_seconds() / 60
                desk.price(600 + minutes / 2)
                told = await desk.check(0)
                if desk.orders:
                    break
                paused = known and told["why"] == "Short pause at night"  # The prices are there before the pause is over.
                require((told["every"] == 60 or morning and now >= opens) and told["kind"] == (
                    "blocked" if paused or not known else "time" if morning and now < opens else "collecting"), f"From {begins} on, {now} tells {told}")
                if known and (not hole or minutes > 15):
                    require(_utc(_at(until))[:16] <= told["until"][:16] <= _utc(_at(until) + late)[:16], f"From {begins} on, {now} tells {told}")
                elif not known:
                    require((told["why"], told["until"], told["done"]) == (f"No buy before {until}", None, None), f"From {begins} on, {now} tells {told}")
                    break
                desk.advance(seconds=hole * 60 if hole and 14 < minutes < 16 else step)
            require(bool(desk.orders) is known and (not known or _at(until) <= now < _at(until) + late + timedelta(seconds=step + 1)), f"From {begins} on it bought at {now}, not from {until} on")
        finally:
            desk.close()


async def _barred(directory: Path, clock: list) -> None:
    """What stands against a purchase is named before the rule asks for it, and is what the engine says when it does."""
    async def no_cash(_account):
        return Portfolio(1000.0, 5.0, 5.0)

    day, night, quiet, cash = "11-04 11:00", "11-04 22:00", "11-05 03:57", {"get_portfolio": no_cash}
    small, pause = "One share costs more than your limit", "Short pause at night"
    for number, (at, limits, broker, says, funds) in enumerate((  # The funds that are barred; the first screen shows a gauge while one is not.
            (day, {}, cash, "Not enough settled cash; SGOV, BIL and unsettled money do not count", "SQQQ TQQQ"),
            (night, {}, cash, "Not enough settled cash; SGOV, BIL and unsettled money do not count", "SQQQ TQQQ"),
            (day, {"max_orders": 3}, {"used": 3}, "Daily limit used up", "SQQQ TQQQ"), (day, {"max_orders": 3}, {"used": 2}, "", ""),
            (night, {"max_orders": 3}, {"used": 3}, "Daily limit used up", "SQQQ TQQQ"), (night, {"max_order_usd": 15.0}, {}, small, "SQQQ TQQQ"),
            (night, {"max_order_usd": 100.0, "max_exposure_usd": 115.0, "symbols": ("TQQQ", "SQQQ", "AAPL")}, {"stock": True}, "No room for another order", "SQQQ TQQQ"),
            (night, {"max_order_usd": 100.0, "max_exposure_usd": 125.0, "symbols": ("TQQQ", "SQQQ", "AAPL")}, {"stock": True}, "No room for another order", "TQQQ"),
            (night, {"max_order_usd": 80.0}, {}, small, "TQQQ"), (day, {"max_order_usd": 15.0}, {}, "", ""),
            (quiet, {}, {}, pause, "SQQQ TQQQ"), (quiet, {}, cash, "Not enough settled cash; SGOV, BIL and unsettled money do not count", "SQQQ TQQQ"),
            (night, {"expires_at": _at("11-04 22:04")}, {}, pause, "SQQQ TQQQ"),
            (day, {}, {"prices": {"TQQQ": (79.0, 81.0)}}, "Quote too old or too wide", "TQQQ"), (day, {}, {"lags": {"SQQQ": 7.5}}, "", ""),
            (day, {}, {"lags": {"SQQQ": 9.0}}, "Quote too old or too wide", "SQQQ"), (day, {}, {"prices": {"QQQ": (599.0, 601.0)}}, "QQQ quote too wide", "SQQQ TQQQ"),
            (day, {"symbols": ("TQQQ",)}, {}, "", ""))):
        desk = _Watched(directory / f"barred-{number}", clock, at, **limits)
        since = "11-04 20:00" if at != day else "11-04 09:30"
        try:
            desk.lay(lambda _at: 600, since)
            if {"used", "stock"} & broker.keys():
                await desk.check()  # The result of the day is on record before its first order.
            if "stock" in broker:
                await desk.stock()
            for name, value in {name: value for name, value in broker.items() if name not in {"used", "stock"}}.items():
                setattr(desk.broker, name, getattr(desk.broker, name) | value if isinstance(value, dict) else value)
            if used := broker.get("used"):
                desk.engine._used_today = lambda _now, used=used: (used, 0.0)
            told, kept = await desk.check(), desk.records()
            desk.engine.outlook()
            require(kept == desk.records(), "Looking ahead changed the records")
            whole, both = says == "QQQ quote too wide", len(funds.split()) == 2
            require(told["kind"] == ("blocked" if both else "judging") and told["why"] == (says if both else ""), f"{at, limits, broker} is told as {told}")
            require(whole or {fund: f"{words[:1].upper()}{words[1:]}" for fund, words in told["barred"].items()} == dict.fromkeys(funds.split(), says), f"{at, limits, broker} bars {told}")
            require(both or [fund for fund, edge in told["gauge"]["buys"].items() if edge is None] == (funds.split() or [fund for fund in ("SQQQ", "TQQQ") if fund not in desk.scope.allowed_symbols]),
                    f"{at, limits, broker} draws {told}")
            require(told["until"] == ({quiet: _utc(_at("11-05 04:05"))}.get(at) if says == pause else None), f"{at, limits, broker} ends at {told['until']}")
            for fund, move in (("TQQQ", .006), ("SQQQ", -.006)):
                if fund not in desk.scope.allowed_symbols or whole:
                    continue
                desk.price(600 * (1 + move))
                asked = await desk.check()
                if fund in funds.split():
                    require(not desk.orders and asked["kind"] == told["kind"] and (asked["why"] == says if both else asked["gauge"]["buys"][fund] is None),
                            f"{at, limits, broker}: when the rule asks for {fund}, {desk.result} is told as {asked}")
                else:
                    require(desk.orders == [("buy", fund)] and (asked["kind"] == "holding" if at == day else asked is None), f"{at, limits, broker}: {fund} was not barred, but {desk.result}")
                    break
        finally:
            desk.close()


async def _refused(directory: Path, clock: list) -> None:
    """What only a real try can show is named from then on, and a rule that cannot buy today says why."""
    for name, broker, says in (("halted", {"halted": {"TQQQ"}}, "not tradable now; no part of a share can be bought now"), ("warned", {"warned": {"TQQQ"}}, "Order refused")):
        desk = _Watched(directory / name, clock, "11-04 11:00")
        try:
            vars(desk.broker).update(broker)
            desk.lay(lambda at: 600 if at < clock[0] else 603, "11-04 09:30")
            told = await desk.check()
            require(not desk.orders and told["kind"] == "judging" and told["barred"] == {"TQQQ": says} and told["gauge"]["buys"]["TQQQ"] is None
                    and told["gauge"]["buys"]["SQQQ"] == -.003, f"An order that was {name} is told as {told}")
        finally:
            desk.close()

    for rule, since, at, line in (("cash", "11-04 09:30", "11-04 11:00", "The rule is Cash"), ("opening_breakout", "11-04 09:45", "11-04 11:00", "Missed part of the opening range"),
                                  ("close_momentum", "11-04 10:00", "11-04 15:45", "Missed the opening price"), ("first_half_hour_momentum", "11-04 09:30", "11-04 15:45", "No price from the last close")):
        desk = _Watched(directory / f"no buying, {rule}", clock, at, rule, night=False)
        try:
            desk.lay(lambda at: 600 + at.minute % 9, since)
            told = await desk.check()
            says = "Buying no fund" if rule == "cash" else "No buying today"
            require((told["kind"], told["why"], told["line"], told["until"]) == ("blocked", says, line, None) and not desk.orders, f"{rule} from {since} on is told as {told}")
        finally:
            desk.close()

    # An order of the night that nobody took: the next try has its time.
    desk = _Watched(directory / "untaken", clock, "11-04 22:00")
    try:
        desk.lay(lambda at: 600 if at < clock[0] else 603, "11-04 20:00")
        require(await desk.check() is None and desk.orders == [("buy", "TQQQ")], "The night bought nothing")
        for _ in range(2):  # Its minute is over, then its end is known.
            desk.advance(seconds=70)
            await desk.engine.settle_night_order()
        told = await desk.check()
        again = datetime.fromisoformat(told["until"])
        require(told["kind"] == "blocked" and told["why"] == "Nobody took the last night order; waiting before the next" and again > clock[0], f"An order in vain is told as {told}")
        for at, orders in ((again - timedelta(seconds=5), 1), (again, 2)):
            desk.advance(seconds=(at - clock[0]).total_seconds())
            require((desk.told() is None) is (orders == 2), f"At {at}, before the next check, an order in vain is told as {desk.told()}")
            desk.price(603)
            await desk.check()
            require(len(desk.orders) == orders, f"At {at} there were {len(desk.orders)} orders, not {orders}")
    finally:
        desk.close()


async def _failed(directory: Path, clock: list) -> None:
    """After an order that Robinhood did not take the next try has its time, and after three the card says it instead."""
    desk, wrong, place = _Watched(directory / "failed", clock, "11-04 11:00", night=False), True, NightBroker.place_order

    async def take(account, intent):
        order = await place(desk.broker, account, intent)
        if wrong:
            desk.broker.orders[-1] = order = replace(order, state="rejected")
        return order

    try:
        desk.broker.fills, desk.broker.place_order = False, take
        for turn, minutes in enumerate((5, 15, 60), 1):
            desk.lay(lambda at: 600 if at < clock[0] else 603, "11-04 09:30")
            require(await desk.check() is None and len(desk.orders) == turn, f"Try {turn} did not go out, or a card stands beside it")
            again = clock[0] + timedelta(minutes=minutes)
            for wait in (20, minutes * 60 - 40):
                desk.advance(seconds=wait)
                desk.price(603)
                told = await desk.check(0)
                near = told and abs(datetime.fromisoformat(told["until"]) - again) < timedelta(seconds=5)
                require(len(desk.orders) == turn and (told is None if turn == 3 else near and (told["kind"], told["why"], told["barred"]) == (
                    "blocked", "The last order failed", dict.fromkeys(("SQQQ", "TQQQ"), "the last order failed"))), f"After failure {turn} it is told as {told}")
            desk.advance(seconds=25)
            require(turn == 3 or desk.told() is None, f"The next try is due, and it is told as {desk.told()}")
        desk.broker.fills, wrong = True, False
        desk.lay(lambda at: 600 if at < clock[0] else 603, "11-04 09:30")
        require((await desk.check())["kind"] == "holding", "The next purchase did not go out")
        desk.broker.fills, wrong = False, True
        for ahead in (60, 30):  # The sale is tried, then it waits.
            desk.advance(seconds=ahead)
            desk.price(597)
            told = await desk.check(0)
        require((told["kind"], told["why"]) == ("selling", "The last order failed") and len(desk.orders) == 5, f"A sale that waits for its next try is told as {told}")
    finally:
        desk.close()


async def _held(directory: Path, clock: list) -> None:
    """The latest sale of a holding that the opening, missing prices or the end of the approval decide, and a loss stop after it."""
    async def held(name, at, since, **limits):
        desk = _Watched(directory / name, clock, at, **limits)
        desk.lay(lambda at: 600 if at < clock[0] else 603, since)
        await desk.check()
        if desk.broker.orders[-1].state == "queued":
            desk.broker.fill_night(desk.broker.orders[-1].quantity)
        desk.advance(minutes=1)
        return desk

    desk = await held("bought at night", "11-05 08:00", "11-05 06:00")
    try:
        told = await desk.check()
        require((told["kind"], told["sells_by"], told["gauge"]["turn"]) == ("holding", _utc(_at("11-05 09:30")), 600), f"What the night bought is told as {told}")
        # The market opens with a quote that no sale may use. The sale is due, but nothing says that the next check brings it.
        desk.go("11-05 09:30:01")
        desk.broker.prices["TQQQ"] = 78.0, 82.0
        for _ in range(5):
            told = await desk.check(30)
            require((told["kind"], told["why"], told["line"], told["sells_by"], told["gauge"]) == ("selling", "Quote too old or too wide", "", None, None), f"A sale that cannot go out is told as {told}")
        desk.broker.prices["TQQQ"] = 79.99, 80.01
        await desk.check(30)
        require(desk.orders == [("buy", "TQQQ"), ("sell", "TQQQ")], f"After the opening it ordered {desk.orders}")
    finally:
        desk.close()

    # Over a weekend or a holiday the longest time ends in a night before the next opening, at its first moment for an order.
    for bought, since, until, sells in (("11-06 17:00", "11-06 16:00:01", None, "11-08 20:05"), ("2027-01-15 17:00", "2027-01-15 16:00:01", None, "2027-01-18 20:05"),
                                        ("11-25 17:00", "11-25 16:00:01", None, "11-27 09:30"), ("11-06 17:00", "11-06 16:00:01", "11-08 20:03", None)):
        desk = await held(f"bought {bought} until {until}".replace(":", ""), bought, since, expires_at=until and _at(until))
        try:
            told = await desk.check()
            require((told["kind"], told["sells_by"], told["ends"]) == ("holding", sells and _utc(_at(sells)), until and _utc(_at(until))), f"Bought at {bought}, it is told as {told}")
            if sells and sells.endswith("20:05"):
                for at, sold in ((_at(sells) - timedelta(minutes=2), 0), (_at(sells) - timedelta(seconds=1), 0), (_at(sells) + timedelta(seconds=1), 1)):
                    desk.go(f"{at:%Y-%m-%d %H:%M:%S}")
                    told = await desk.check(0)
                    require(desk.orders[1:] == [("sell", "TQQQ")] * sold, f"At {at}, not at {sells}, it ordered {desk.orders}")
                    require(sold or (told["kind"], told["why"]) == ("selling", "Short pause at night"), f"At {at} the sale of {sells} is told as {told}")
        finally:
            desk.close()

    # A sale in many orders goes on, wherever the price stands meanwhile, and so does a purchase.
    desk = _Watched(directory / "in slices", clock, "11-04 11:00", max_order_usd=30.0, max_orders=99, max_orders_per_minute=1)
    try:
        desk.lay(lambda at: 600 if at < clock[0] else 603, "11-04 09:30")
        await desk.check()
        told = await desk.check(40)
        require((told["kind"], told["line"]) == ("holding", "Buying, one order a minute") and told["sells_by"], f"A fund that is still being bought is told as {told}")
        desk.advance(minutes=1)
        await desk.check()
        desk.advance(minutes=1)
        desk.lay(lambda at: 600 if at < clock[0] else 599, "11-04 09:30")
        for pause in (0, 20, 5, 30):
            told = await desk.check(pause)
            require((told["kind"], told["why"], told["line"], told["gauge"]) == ("selling", "", "One order a minute", None), f"A sale in slices is told as {told} after {desk.result}")
        require(desk.orders[-1] == ("sell", "TQQQ") and desk.ledger.inventory(ACCOUNT), f"It ordered {desk.orders}")
    finally:
        desk.close()

    desk = await held("bought by day", "11-04 15:50", "11-04 14:00", expires_at=_at("11-06 15:00"))
    try:
        told = await desk.check()
        require((told["sells_by"], told["ends"]) == (None, _utc(_at("11-06 15:00"))), f"A sale after the end of the approval is told as {told}")
        desk.go("11-04 22:00")
        require(await desk.check() is None, "What rests until the opening is watched")
        desk.go("11-05 09:30:01")
        told = await desk.check()
        # The rule judges it again before the time is over after which it is sold without a signal, so neither the page nor the bar names that.
        for _ in range(8):
            told = await desk.check(60)
        require((told["kind"], told["why"], told["gauge"], told["until"][:16], told["blind_by"]) == ("holding", "Collecting prices", None, _utc(_at("11-05 10:00"))[:16], None)
                and "Sells" not in situation(desk.status, day=desk.day(), now=clock[0]).bar.line2, f"A holding in the morning is told as {told}")
        # Without prices it is sold after a while. That is named with one time that stays, until they are back.
        desk.price(604)
        while clock[0] < _at("11-05 10:00:30"):
            told = await desk.check(60)
        require(told["kind"] == "holding" and told["gauge"] and not told["why"], f"After its prices the rule judges what is held as {told}")
        desk.broker.prices["QQQ"] = (590.0, 610.0)
        desk.advance(minutes=16)
        named, seen = set(), clock[0]
        while len(desk.orders) == 1 and seen < _at("11-05 11:15"):
            seen = clock[0]
            told = await desk.check(37)
            if told:  # After five minutes the card of a trouble says it.
                named.add((told["why"], told["blind_by"]))
        require(len(named) == 1, f"While no price comes it names {named}")
        (why, due), = named
        require(why == "QQQ quote too wide" and seen <= datetime.fromisoformat(due) <= clock[0] and desk.result["reasons"] == ["DATA_UNAVAILABLE"],
                f"Sold at {clock[0]}, not by {named}: {desk.result}")
    finally:
        desk.close()

    for delay, unit, until in ((None, "manual", None), (1, "hours", None), (2, "days", "11-06 11")):
        desk = await held(f"loss stop, {unit}", "11-04 11:00", "11-04 09:30", max_daily_loss_usd=5.0, loss_recovery_delay=delay, loss_recovery_unit=unit)
        try:
            desk.broker.prices["TQQQ"] = (70.0, 70.02)
            require((await desk.check())["kind"] == "holding", "A loss stop hides the holding")
            desk.lay(lambda at: 600 if at < clock[0] else 599, "11-04 09:30")
            await desk.check()
            desk.advance(minutes=1)
            told = await desk.check()
            require(desk.orders[1:] == [("sell", "TQQQ")] and (told["kind"], told["why"]) == ("blocked", "Loss limit reached") and (
                told["until"] is None if until is None else told["until"].startswith(_utc(_at(f"{until}:00"))[:13])), f"After a loss stop of {delay} {unit} it tells {told}")
        finally:
            desk.close()


async def _hidden(directory: Path, clock: list) -> None:
    """Nothing is told while nothing trades, the market is closed, an order is on its way, or a trouble outweighs it. The phone gets the same."""
    desk = _Watched(directory / "hidden", clock, "11-04 11:00", night=False)
    desk.lay(lambda _at: 600, "11-04 09:30")
    told, status, day = await desk.check(), desk.status, desk.day()
    desk.close()

    def seen(more=(), *, now=clock[0], known=(), **said):
        return situation(status | dict(more), day=day | dict(known), now=now, **said).watch

    def cycle(**changed):
        return {"last_cycle": status["last_cycle"] | changed}

    figures = status["data_coverage"]["figures"]
    later = day["approval"] | {"starts_at": (clock[0] + timedelta(minutes=9)).isoformat()}
    for name, found in {
            "stopped": seen({"running": False, "phase": "Idle"}), "silent": seen({"worker_reachable": False, "control_record": "available", "running": None, "recorded_running": True}),
            "stopping": seen(moment="stopping"), "a STOP without an answer": seen(stop_requested=True), "closed": seen(now=_at("11-04 16:00")), "no new check": seen(now=clock[0] + timedelta(minutes=9)),
            "before the first check": seen({"last_cycle": {}}), "yesterday's check": seen(now=_at("11-05 09:30:01")), "order sent": seen(cycle(status="RESPONSE_RECORDED")),
            "order open": seen(cycle(status="WAITING_ON_ORDER")), "after a fill": seen(cycle(status="WAITING_ON_POSITION")), "no answer": seen(cycle(status="READ_UNAVAILABLE")),
            "no outlook": seen(cycle(outlook={})), "an older engine": seen({"data_coverage": {"rule_state": "ready"}}), "slow clock": seen({"data_coverage": status["data_coverage"] | {"clock_slow": True}}),
            "about to buy": seen({"data_coverage": status["data_coverage"] | {"figures": figures | {"gauge": figures["gauge"] | {"over": "TQQQ"}}}}),
            "a purchase without its fill": seen(cycle(status="RESPONSE_RECORDED", outlook={"held_until": {}})), "approved for later": seen(known={"approval": later}), "unread records": seen(unread="disk error")}.items():
        require(found is None, f"{name}: a wait is told as {found}")
    require(told["kind"] == "judging" and seen() == told == seen(also=(Trouble("battery", "Battery", ""),))
            == view(json.loads(json.dumps(status)), {}, day | {"unread": ""}, {}, now=clock[0])["told"]["watch"], "The phone is told something else")
    paced = seen(cycle(outlook={"barred": dict.fromkeys(("TQQQ", "SQQQ"), "ORDER_RATE_LIMIT")}))
    require(paced["kind"] == "judging" and not paced["barred"], f"What ends within a minute is told as {paced}")
    foreign = seen(cycle(outlook={"barred": dict.fromkeys(("TQQQ", "SQQQ"), "UNMANAGED_INVENTORY")}))
    require((foreign["kind"], foreign["why"]) == ("blocked", "A rest of another fund is held"), f"A rest of another fund is told as {foreign}")

    # The quiet time of the night can begin after the last check.
    desk = _Watched(directory / "into the pause", clock, "11-05 03:54:50")
    try:
        desk.lay(lambda _at: 600, "11-05 02:00")
        require((await desk.check())["kind"] == "judging", "The night is told as blocked before its quiet time")
        desk.advance(seconds=20)
        told = desk.told()
        require((told["kind"], told["until"]) == ("blocked", _utc(_at("11-05 04:05"))) and told["why"] == "Short pause at night", f"In the quiet time it tells {told}")
        desk.go("11-05 04:04:40")
        await desk.check()
        desk.advance(seconds=30)  # The pause is over, but the next check has not run yet.
        require((told := desk.told())["kind"] == "judging", f"After the quiet time it tells {told}")
        desk.go("11-05 09:25:10")  # The last minutes of the night: next comes the day, which collects its own prices.
        desk.lay(lambda _at: 600, "11-05 07:00")
        told = await desk.check()
        require((told["kind"], told["why"], told["until"]) == ("time", "", _utc(_at("11-05 10:00"))), f"At the end of the night it tells {told}")
    finally:
        desk.close()


async def check_watch(directory: Path) -> None:
    clock = [_at("11-04 11:00")]
    with contextlib.ExitStack() as patches:
        for name in ("broker.robinhood_mcp", "data.live_data", "execution.day_records", "execution.mixed_engine", "execution.order_watch",
                     "execution.session_runtime", "execution.settling", "persistence.store"):
            patches.enter_context(patch(f"grande_alpha.{name}.utc_now", new=lambda: clock[0]))
        for scenario in (_edges, _moving, _waiting, _night, _barred, _refused, _failed, _held, _hidden):
            await scenario(directory, clock)
