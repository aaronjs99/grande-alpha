"""The night: its hours, its approval, and how every order that waits in it comes to a known end."""

from __future__ import annotations

import asyncio
import contextlib
import json
import sqlite3
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from grande_alpha.broker.base import BrokerReadUnavailable, LocalBrokerError
from grande_alpha.domain.account_models import Account, Portfolio
from grande_alpha.domain.market_models import Quote
from grande_alpha.domain.order_models import BrokerExecution, BrokerOrder
from grande_alpha.domain.policy import EASTERN, market_stretch, session_bounds, trading_day_began
from grande_alpha.execution import day_records
from grande_alpha.execution.candidate_profile import (
    candidate_template,
    check_candidate_entries,
    check_candidate_shape,
    example_candidate,
    first_candidate,
    validate_candidate,
    with_night,
)
from grande_alpha.execution.equity_execution import NIGHT_ROUTE, EquityOrderIntent, EquityScope, assess_ticket
from grande_alpha.execution.equity_ledger import TicketDiffers
from grande_alpha.execution.mixed_engine import mixed_candidate_digest, run_cycles
from grande_alpha.execution.session_runtime import BrokerSessionRuntime
from grande_alpha.execution.session_worker import SessionWorker
from grande_alpha.execution.standing import NIGHT_TOOL_ARGUMENTS, REQUIRED_TOOL_ARGUMENTS, ROBINHOOD_URL
from grande_alpha.execution.worker_control import WorkerControlStore
from grande_alpha.execution.worker_status import leftover_text
from grande_alpha.strategy.registry import strategy_profile

from .common import before_the_night, rejected, require
from .engine import _EngineBroker, _EngineFixture

ACCOUNT = "FIXTURE-1234"
# What version 0.30.1 gave for the setup of _approval: an approval from before the night has to stay valid.
DIGEST_BEFORE_THE_NIGHT = "9c08d92e1d957ef1387f4b2cda8ae62b1a40e6c6c8513341da7d76ee954a4711"


def _at(text: str) -> datetime:
    """A New York time, such as "11-04 20:00", of 2026 unless the year is named."""
    return datetime.fromisoformat(text if text.startswith("20") else f"2026-{text}").replace(tzinfo=EASTERN)


def _hours() -> None:
    for now, night, kind, begins, ends, coming in (
            # Sunday 8 PM to Friday 8 PM; one night, although the trading day changes within it.
            ("11-04 11:00", True, "day", "11-04 09:30", "11-04 16:00", "11-04 16:00"),
            ("11-04 16:00", True, "night", "11-04 16:00", "11-05 09:30", "11-05 09:30"),
            ("11-04 20:00", True, "night", "11-04 16:00", "11-05 09:30", "11-05 09:30"),
            ("11-05 09:29:59", True, "night", "11-04 16:00", "11-05 09:30", "11-05 09:30"),
            ("11-06 19:59:59", True, "night", "11-06 16:00", "11-06 20:00", "11-08 20:00"),
            ("11-06 20:00", True, "closed", "11-06 20:00", "11-08 20:00", "11-08 20:00"),
            ("11-08 20:00", True, "night", "11-08 20:00", "11-09 09:30", "11-09 09:30"),
            # Thanksgiving is closed until 8 PM; the day after it is a half day and ends at 5 PM.
            ("11-25 19:59", True, "night", "11-25 16:00", "11-25 20:00", "11-26 20:00"),
            ("11-26 12:00", True, "closed", "11-25 20:00", "11-26 20:00", "11-26 20:00"),
            ("11-27 12:59", True, "day", "11-27 09:30", "11-27 13:00", "11-27 13:00"),
            ("11-27 16:59", True, "night", "11-27 13:00", "11-27 17:00", "11-29 20:00"),
            ("11-27 17:00", True, "closed", "11-27 17:00", "11-29 20:00", "11-29 20:00"),
            # A holiday on a Friday, and the night in which the clocks change.
            ("12-24 17:00", True, "closed", "12-24 17:00", "12-27 20:00", "12-27 20:00"),
            ("11-01 21:00", True, "night", "11-01 20:00", "11-02 09:30", "11-02 09:30"),
            # An approval without the night knows only the regular session.
            ("11-04 16:00", False, "closed", "11-04 16:00", "11-05 09:30", "11-05 09:30"),
            ("11-04 15:59", False, "day", "11-04 09:30", "11-04 16:00", "11-05 09:30"),
            ("11-27 13:00", False, "closed", "11-27 13:00", "11-30 09:30", "11-30 09:30")):
        now, *times = map(_at, (now, begins, ends, coming))
        found, following = market_stretch(now.astimezone(UTC), night)
        require((found.kind, found.starts_at, found.ends_at, following.starts_at) == (kind, *times)
                and following.kind != "closed" and (found.kind == "closed" or following.starts_at >= found.ends_at),
                f"At {now} the market is taken for {found}, then {following}")
    for hours, day, begins, ends in (("all_day_hours", "11-27", "11-26 20:00", "11-27 17:00"), ("extended_hours", "11-27", "11-27 07:00", "11-27 17:00"),
                                     ("all_day_hours", "11-05", "11-04 20:00", "11-05 20:00"), ("all_day_hours", "11-02", "11-01 20:00", "11-02 20:00")):
        require(session_bounds(_at(f"{day} 12:00"), hours) == (_at(begins), _at(ends)), f"{hours} of {day} are wrong")


def _approval() -> None:
    """Old setups keep their approval and mean the day only; the night needs a yes of its own, and only where it can work."""
    current = before_the_night(example_candidate())
    current["scope"].update(account_number=ACCOUNT, allowed_symbols=["TQQQ", "SQQQ"], starts_at="2026-11-04T09:30:00-05:00", expires_at=None)
    first = {name: value for name, value in current.items() if name != "strategy"} | {"schema_version": 1}
    for begun, night in ((candidate_template(), True), (first_candidate(), True), (example_candidate(), True), (candidate_template(strategy_profile("opening_breakout")), False),
                         (candidate_template(strategy_profile("cash")), False)):
        check_candidate_shape(begun)
        require(begun["schema_version"] == 3 and begun["scope"]["night"] is night, f"A setup that nothing was chosen in begins with {begun}")
    for old in (first, current):
        scope, *_ = found = validate_candidate(old)
        require(not scope.night and mixed_candidate_digest(*found) == DIGEST_BEFORE_THE_NIGHT,
                f"A setup of version {old['schema_version']} lost its approval, or gained the night")
        rejected(lambda old=old: validate_candidate(old | {"scope": old["scope"] | {"night": False}}))

    offered = with_night(first)
    require(offered["schema_version"] == 3 and offered["scope"]["night"] is True and "night" not in first["scope"]
            and with_night(offered | {"scope": offered["scope"] | {"night": False}})["scope"]["night"] is False,
            "The forms do not offer the night, or overrule a choice")
    stale = current | {"strategy": current["strategy"] | {"version": 0}}
    require(with_night(stale)["scope"]["night"] is True and with_night(stale)["strategy"] == stale["strategy"], "A form swaps a rule that is out of date, or cannot show it")
    for odd in (5, [["TQQQ"]]):
        document = {**first, "scope": first["scope"] | {"allowed_symbols": odd}}
        require(with_night(document)["scope"] == document["scope"] | {"night": False}, f"A form cannot show the symbols {odd!r}")
    digests = set()
    for night in (True, False):
        chosen = offered | {"scope": offered["scope"] | {"night": night}}
        check_candidate_entries(chosen)
        found = validate_candidate(chosen)
        require(found[0].night is night, "The choice of the night was lost")
        digests.add(mixed_candidate_digest(*found))
    require(len(digests) == 2 and DIGEST_BEFORE_THE_NIGHT in digests, "The night can be added without a new approval")

    for changes, symbols, named in (({}, ["AAPL"], "TQQQ and SQQQ"), ({"strategy": strategy_profile("cash").as_dict()}, ["TQQQ"], "Cash"),
                                    ({"strategy": strategy_profile("opening_breakout").as_dict()}, ["TQQQ"], "bars of the regular session")):
        impossible = offered | changes | {"scope": offered["scope"] | {"allowed_symbols": symbols}}
        try:
            validate_candidate(impossible)
        except ValueError as error:
            require(str(error).startswith("night: ") and named in str(error), f"The night was refused without its field and reason: {error}")
        else:
            raise AssertionError(f"The night was approved for {symbols} with {changes}")
        validate_candidate(impossible | {"scope": impossible["scope"] | {"night": False}})
        require(with_night(current | changes | {"scope": current["scope"] | {"allowed_symbols": symbols}})["scope"]["night"] is False,
                f"The forms offer the night for {symbols} with {changes}")
    for wrong in (1, "true", None):
        rejected(lambda wrong=wrong: validate_candidate(offered | {"scope": offered["scope"] | {"night": wrong}}))
    rejected(lambda: check_candidate_shape(offered | {"scope": current["scope"]}))

    # Exactly two kinds of order exist: the market order of the day, and whole shares at a price in whole cents at night.
    night, day = _ticket("buy", 2.0), EquityOrderIntent("00000000-0000-4000-8000-000000000000", "TQQQ", "buy", "fixture", dollar_amount=5.25)
    for valid in (night, day, replace(day, side="sell", dollar_amount=None, quantity=.5), replace(night, side="sell")):
        valid.validate()
    for changes in ({"quantity": 1.5}, {"limit_price": 80.015}, {"limit_price": None}, {"limit_price": 0.0}, {"time_in_force": "gtc"},
                    {"market_hours": "extended_hours"}, {"market_hours": "regular_hours"}, {"order_type": "market"},
                    {"quantity": None, "dollar_amount": 160.0}):
        rejected(replace(night, **changes).validate)
    rejected(replace(day, limit_price=80.0).validate)


def _gate() -> None:
    """The last gate lets a night order pass only at night, with the night approved, for TQQQ and SQQQ, and counts its own price."""
    at, account = _at("11-04 22:00"), Account(ACCOUNT, "", "cash", True, "active")
    scope = EquityScope(ACCOUNT, ("TQQQ", "SQQQ", "AAPL"), at - timedelta(days=1), None, max_order_usd=160.02, max_exposure_usd=900.0,
                        max_daily_notional_usd=160.02, max_daily_loss_usd=50.0, max_orders=5, max_quote_age_seconds=8.0, max_spread_bps=20.0, night=True)
    night, day = _ticket("buy", 2.0), replace(_ticket("buy", 2.0), order_type="market", market_hours="regular_hours", limit_price=None)
    for reason, ticket, now, limits in (
            ("", night, at, scope), ("", replace(night, symbol="SQQQ"), _at("11-05 09:29"), scope), ("", replace(day, quantity=1.0), _at("11-05 11:00"), scope),
            ("", replace(day, quantity=None, dollar_amount=5.25), _at("11-05 11:00"), scope),
            ("NIGHT_MARKET_CLOSED", night, at, replace(scope, night=False)), ("NIGHT_MARKET_CLOSED", night, _at("11-05 11:00"), scope),
            ("NIGHT_MARKET_CLOSED", night, _at("11-06 20:00"), scope), ("REGULAR_SESSION_CLOSED", replace(day, quantity=1.0), at, scope),
            ("SYMBOL_OUTSIDE_SCOPE", replace(night, symbol="AAPL"), at, scope), ("SYMBOL_OUTSIDE_SCOPE", night, at, replace(scope, allowed_symbols=("SQQQ",))),
            # Three shares cost 240.03000000000003 dollars for a computer. They may use up all there is to the cent.
            ("", replace(night, quantity=3.0), at, replace(scope, max_order_usd=240.03, max_exposure_usd=240.03, max_daily_notional_usd=240.03)),
            ("INSUFFICIENT_SETTLED_BUYING_POWER", replace(night, quantity=3.0, limit_price=80.02), at, replace(scope, max_order_usd=300.0, max_daily_notional_usd=300.0)),
            ("ORDER_OR_DAILY_CAP", night, at, replace(scope, max_order_usd=160.01)), ("ORDER_OR_DAILY_CAP", day, _at("11-05 11:00"), scope)):
        quote = Quote(ticket.symbol, 80.02, 80.03, 80.02, now, now, now)  # Dearer than the price of the night order.
        found = assess_ticket(replace(ticket, created_at=now), limits, account=account, portfolio=Portfolio(1000.0, 240.03, 240.03), positions=[],
                              quotes={ticket.symbol: quote}, now=now, reconciled_at=now, tradable=True, fractional=True, daily_notional=0.0,
                              daily_orders=0, orders_last_minute=0, daily_loss_latched=False)
        require(found["reasons"] == ([reason] if reason else []), f"At {now} the order {ticket} was judged {found} instead of {reason or 'allowed'}")
        require(found["estimated_notional"] == (ticket.dollar_amount or ticket.quantity * (ticket.limit_price or 80.03)),
                f"The order {ticket} was counted as {found['estimated_notional']} dollars, not at its own price")


def _ticket(side: str, quantity: float, price: float = 80.01) -> EquityOrderIntent:
    import uuid

    kind, hours, lasts = NIGHT_ROUTE
    return EquityOrderIntent(str(uuid.uuid4()), "TQQQ", side, "fixture", quantity=quantity, limit_price=price,
                             order_type=kind, market_hours=hours, time_in_force=lasts)


class NightBroker(_EngineBroker):
    """Its night orders wait. They fill, and answer a request to cancel, as the scenario says."""

    def __init__(self, clock: list) -> None:
        super().__init__(clock)
        needed = {name: REQUIRED_TOOL_ARGUMENTS.get(name, frozenset()) | NIGHT_TOOL_ARGUMENTS.get(name, frozenset())
                  for name in REQUIRED_TOOL_ARGUMENTS | NIGHT_TOOL_ARGUMENTS}
        self.tools = [{"name": name, "inputSchema": {"properties": {
            argument: {"type": "array" if argument == "symbols" else "string"} for argument in arguments}}} for name, arguments in needed.items()]
        self.asked, self.lose, self.echo = [], "", {}  # When which order was to be cancelled; what gets lost; other terms than ours.
        self.cancelling = "cancelled"  # Or: "late", "refused", "filled", "unanswered", "unreachable", "hangs".

    def tool_contract_snapshot(self) -> dict:
        return {"server_url": ROBINHOOD_URL, "tools": self.tools}

    async def place_order(self, account, intent):
        if not intent.night:
            return await super().place_order(account, intent)
        raw = {"ref_id": intent.ref_id, "type": intent.order_type, "time_in_force": intent.time_in_force,
               "market_hours": intent.market_hours, "price": f"{intent.limit_price:.4f}"} | self.echo
        if self.lose != "order":
            self.orders.append(BrokerOrder(f"night-{len(self.orders)}", intent.symbol, intent.side, "queued", raw.pop("quantity", intent.quantity),
                                           None, None, self.clock[0], raw, (), 0.0, None))
        if self.lose:
            raise LocalBrokerError("Robinhood place_equity_order timed out; the remote outcome is unknown")
        return self.orders[-1]

    async def cancel_order(self, _account, order_id):
        self.asked.append((self.clock[0], order_id))
        way = self.cancelling
        if way == "hangs":
            await asyncio.Event().wait()
        if way == "unreachable":
            raise BrokerReadUnavailable("fixture")
        if way == "refused":
            return False
        if way == "filled":
            self.fill_night(self.orders[-1].quantity)
            return False
        if way == "late":
            self.orders[-1] = replace(self.orders[-1], state="pending_cancelled")
            return True
        self.end()
        if way == "unanswered":
            raise BrokerReadUnavailable("fixture")
        return True

    def fill_night(self, quantity: float, price: float = 80.0) -> None:
        """So many more of its shares are bought or sold at its price; it stays open until all of them are."""
        order = self.orders[-1]
        part = BrokerExecution(f"fill-{order.order_id}-{len(order.executions)}", quantity, price, 0.0, self.clock[0])
        total = order.cumulative_quantity + quantity
        self.orders[-1] = replace(order, state="filled" if total == order.quantity else "partially_filled", average_price=price,
                                  executions=(*order.executions, part), cumulative_quantity=total)
        self.positions[order.symbol] = self.positions.get(order.symbol, 0) + (quantity if order.side == "buy" else -quantity)
        self.cash -= price * quantity * (1 if order.side == "buy" else -1)

    def end(self) -> None:
        self.orders[-1] = replace(self.orders[-1], state="partially_filled_rest_cancelled" if self.orders[-1].executions else "cancelled")


class _NightDesk(_EngineFixture):
    """The real engine and ledger at night. The ticket is given here; how one is chosen is checked in night_trading.py."""

    Broker = NightBroker

    def __init__(self, directory: Path, clock: list, at: str = "11-04 22:00", **limits) -> None:
        self.wanted: EquityOrderIntent | None = _ticket("buy", 2.0)
        super().__init__(directory, clock, **{"night": True} | limits)
        with contextlib.closing(WorkerControlStore(self.directory / "grande_alpha.db")) as control:
            control.review(account=ACCOUNT, scope_digest="x", candidate_path="x", authorization_path="x", earnings_database="x", poll_seconds=5)
        self.go(at)

    def start(self, strategy=None) -> None:
        super().start(strategy)

        def planned(*_arguments):
            sale = self.wanted is not None and self.wanted.side == "sell"
            night = market_stretch(self.clock[0], self.scope.night)[0].kind == "night"
            return {"night": night, "held_without_data": {}, "wide_quotes": [], "rebalance_reviews": [] if self.wanted is None else [
                {"symbol": "TQQQ", "review_rebalance": True, "delta_usd": -160.0 if sale else 160.0, "target_usd": 0.0 if sale else 160.0,
                 "exit_reason": ""}]}

        self.engine._plan = planned
        self.engine._ticket = lambda *_arguments: replace(_ticket(self.wanted.side, self.wanted.quantity), created_at=self.clock[0])

    def go(self, at: str) -> None:
        self.advance(seconds=(_at(at) - self.clock[0]).total_seconds())

    async def check(self, status: str, message: str, *, after: float = 1) -> dict:
        self.advance(seconds=after)
        result = await self.engine.cycle({"stock_risk": []}, {})
        require(result["status"] == status, f"{message}: {result}")
        return result

    async def fails(self, words: str, message: str) -> None:
        try:
            result = await self.check("STOPPED", message)
        except (LocalBrokerError, RuntimeError, ValueError) as error:
            require(words in str(error) and self.engine.authority_id is None, f"{message}: {error}")
        else:
            raise AssertionError(f"{message}: {result}")

    def used(self) -> tuple[int, float]:
        """Orders and dollars of this trading day, for the engine and for the picture of the day alike."""
        day = (trading_day_began(self.clock[0]) + timedelta(hours=12)).date().isoformat()
        usage = self.ledger.daily_usage(ACCOUNT, day)
        shown = day_records.read_day(self.directory, True)["used"]
        require((shown["orders"], shown["traded"]) == (usage["orders"], usage["notional"]), f"The day shows {shown}, but the limits see {usage}")
        return usage["orders"], round(usage["notional"], 2)

    def asked_after(self) -> list[float]:
        """When the end of the last order was asked for, in seconds after it was sent."""
        last = self.broker.orders[-1]
        return [(at - last.created_at).total_seconds() for at, order in self.broker.asked if order == last.order_id]


async def _trading_day(directory: Path, clock: list) -> None:
    """The limits, the loss stop and the picture of the day all begin at 8 PM New York time, as Robinhood's night does."""
    desk = _NightDesk(directory / "day", clock, "11-04 19:58", max_daily_loss_usd=5.0)
    control = WorkerControlStore(desk.directory / "grande_alpha.db")
    candidate = desk.directory / "setup.json"
    setup = {"scope": {"starts_at": None, "expires_at": None, "night": True}}
    candidate.write_text(json.dumps(setup), encoding="utf-8")
    control.review(account=ACCOUNT, scope_digest="x", candidate_path=str(candidate), authorization_path="x", earnings_database="x", poll_seconds=5)
    try:
        with desk.audit.transaction() as db:  # Two orders of the version before the ledger, one second before and at 8 PM.
            columns = [row["name"] for row in db.execute("PRAGMA table_info(order_intents)") if row["notnull"] and row["dflt_value"] is None]
            for index, at in enumerate(("11-04 19:59:59", "11-04 20:00")):
                values = dict.fromkeys(columns, "x") | {"ref_id": f"old-{index}", "account_number": ACCOUNT, "authorized_notional": 10.0 + index,
                                                        "submission_started_at": _at(at).astimezone(UTC).isoformat()}
                db.execute(f"INSERT INTO order_intents({','.join(values)}) VALUES({','.join('?' * len(values))})", tuple(values.values()))
        for day, amount in (("2026-11-04", 10.0), ("2026-11-05", 11.0)):
            require(desk.audit.live_daily_usage(ACCOUNT, day)["daily_notional"] == amount, f"An older order counts for another day than {day}")
        with desk.audit.transaction() as db:
            db.execute("DELETE FROM order_intents")

        await desk.check("RESPONSE_RECORDED", "The first night order was not sent")
        desk.broker.fill_night(2.0)
        desk.wanted = None
        await desk.check("NO_TICKET", "A filled night order was not reconciled")
        desk.broker.prices["TQQQ"] = (77.0, 77.02)
        await desk.check("NO_TICKET", "The loss was not measured")
        require(desk.used() == (1, 160.0) and len(day_records.read_day(desk.directory)["orders"]) == 1, "The order of the evening is missing")
        with day_records.open_records(desk.directory) as db:
            stop = day_records.loss_stop(db, ACCOUNT)
            require(stop["today"] and db.execute("SELECT loss_day FROM loss_recovery").fetchone()[0] == "2026-11-04", "A loss before 8 PM is of another day")
            require(day_records.read_day(desk.directory)["opens_at"] == "2026-11-04T09:30:00-05:00", "The evening shows another session than that of its day")
            desk.go("11-04 20:00")
            require(not day_records.loss_stop(db, ACCOUNT)["today"], "The loss stop of a day outlives 8 PM")
        shown = day_records.read_day(desk.directory)
        require(shown["opens_at"] == "2026-11-05T09:30:00-05:00" and shown["used"] == {"orders": 0, "traded": 0}
                and shown["began_at"] == _at("11-04 20:00").astimezone(UTC).isoformat() and shown["starts_at"] == _at("11-04 16:00").astimezone(UTC).isoformat()
                and [order["at"] < shown["began_at"] for order in shown["orders"]] == [True]  # The picture is that of the whole night.
                and [round(held["quantity"], 6) for held in shown["held"]] == [2.0], f"The day did not begin at 8 PM: {shown}")
        require(desk.used() == (0, 0), "The daily amount is not free again at 8 PM")
        await desk.check("NO_TICKET", "The new day did not begin")
        with day_records.open_records(desk.directory) as db:
            days = sorted(row["et_date"] for row in db.execute("SELECT * FROM mixed_daily_pnl"))
            require(days == ["2026-11-04", "2026-11-05"], f"The result of the night was recorded for {days}")
        # Who trades in the day only still sees the finished day in the evening, until midnight as before: all of it, and nothing of the next one.
        del setup["scope"]["night"]
        candidate.write_text(json.dumps(setup), encoding="utf-8")
        later = replace(_ticket("buy", 1.0), created_at=clock[0])
        desk.ledger.reserve(ACCOUNT, "fixture", later)
        desk.ledger.mark_submitting(later.ref_id, submitted_at=clock[0], notional=80.01)
        require(desk.used() == (1, 80.01), "An order after 8 PM does not count to the new day")
        for at, opens, traded, stopped in (("11-04 23:59:59", "2026-11-04", 160.0, True), ("11-05 00:00", "2026-11-05", 80.01, False)):
            with patch("grande_alpha.execution.day_records.utc_now", return_value=_at(at)):
                shown = day_records.read_day(desk.directory)
            require((shown["opens_at"][:10], [order["dollars"] for order in shown["orders"]], shown["used"], shown["loss"]["today"], shown["lost"] >= 5, shown["starts_at"])
                    == (opens, [traded], {"orders": 1, "traded": traded}, stopped, stopped, _at(f"{opens[5:]} 09:30").astimezone(UTC).isoformat()), f"At {at} a day trader sees {shown}")
    finally:
        control.close()
        desk.close()
    desk = _NightDesk(directory / "one a day", clock, "11-04 19:50", max_orders=1)
    try:
        desk.wanted = _ticket("buy", 1.0)
        await desk.check("RESPONSE_RECORDED", "The one order of the day was not sent")
        desk.broker.fill_night(1.0)
        await desk.check("WAITING_ON_POSITION", "A purchase was sized before the last fill settled")
        held = await desk.check("RISK_BLOCKED", "A second order went out on a day of one order", after=60)
        require(held["reasons"] == ["ORDER_OR_DAILY_CAP"], f"The used-up day was named wrongly: {held}")
        desk.go("11-04 20:00")
        await desk.check("RESPONSE_RECORDED", "The order of the new day was held back by the last one")
    finally:
        desk.close()


async def _order_life(directory: Path, clock: list) -> None:
    """An order that nobody takes is cancelled, asked for again until its end is known, and tried again only after a while."""
    desk = _NightDesk(directory / "life", clock)
    broker = desk.broker
    try:
        broker.cancelling = "late"
        await desk.check("RESPONSE_RECORDED", "A night order was not sent")
        for _ in range(230):
            await desk.check("WAITING_ON_ORDER", "An open night order was not waited for")
        require(desk.asked_after() == [60, 75, 105, 165, 225] and len(broker.orders) == 1 and desk.used() == (1, 160.02),
                f"The end was asked for after {desk.asked_after()} seconds, and {desk.used()} is used")
        require([row["severity"] for row in desk.receipts("mixed_night_cancel")] == ["warning"] * 5, "The requests to cancel left no record")
        broker.end()
        for tries, minutes in enumerate((5, 15, 60, 60), 1):
            await desk.check("RISK_BLOCKED", "The next try did not wait")
            require(desk.engine.night_order() is None and desk.used() == (0, 0), "An order that filled nothing used up the daily amount")
            require("NIGHT_ORDER_WAS_NOT_TAKEN" in str(await desk.check("RISK_BLOCKED", "The next try did not wait", after=minutes * 60 - 2)),
                    f"After {tries} tries in vain the next one waited less than {minutes} minutes")
            broker.cancelling = "cancelled"
            await desk.check("RESPONSE_RECORDED", f"After {tries} tries in vain the next one waited longer than {minutes} minutes", after=2)
            if tries < 4:
                await desk.check("WAITING_ON_ORDER", "Nobody asked for the end after a minute", after=60)
        broker.fill_night(1.0)
        desk.wanted = None
        await desk.check("WAITING_ON_ORDER", "A partly filled order was not waited for")
        require(desk.used() == (1, 160.02), "An open order does not count in full")
        await desk.check("WAITING_ON_ORDER", "Nobody cancelled the rest", after=60)
        await desk.check("NO_TICKET", "The filled part of an order was not held")
        require(desk.used() == (1, 80.0) and desk.ledger.inventory(ACCOUNT) == {"TQQQ": 1.0} and desk.engine.next_night_try() is None,
                f"A partly filled order counts as {desk.used()}")
        # A sale works alike, and tries of an earlier stretch hold nothing back.
        desk.wanted = _ticket("sell", 1.0)
        await desk.check("RESPONSE_RECORDED", "A holding was not sold at night", after=31)
        await desk.check("WAITING_ON_ORDER", "Nobody asked for the end of a sale", after=61)
        await desk.check("RISK_BLOCKED", "The next sale did not wait")
        desk.go("11-05 16:00:01")
        require(desk.engine.next_night_try() is None, "A new stretch waits for the tries of the last one")
        await desk.check("RESPONSE_RECORDED", "A holding was not sold in the new stretch")
        broker.fill_night(1.0)
        desk.wanted = None
        await desk.check("NO_TICKET", "A sale at night was not reconciled")
        require(not desk.ledger.inventory(ACCOUNT)["TQQQ"], "Shares sold at night are still held")
    finally:
        desk.close()

    # The end of the stretch or of the approval does not wait for the minute, and an unanswered request is only repeated.
    for name, at, seconds, limits in (("stretch", "11-05 09:25:40", 20, {}), ("approval", "11-04 22:05:40", 20, {"expires_at": _at("11-04 22:10")}),
                                      ("friday", "11-06 19:55:40", 20, {}), ("half day", "11-27 16:55:40", 20, {})):
        desk = _NightDesk(directory / name, clock, at, **limits)
        try:
            desk.broker.cancelling = "unreachable"
            await desk.check("RESPONSE_RECORDED", "A night order was not sent", after=0)
            for _ in range(40):
                await desk.check("WAITING_ON_ORDER", "A failed request to cancel ended the session")
            require(desk.asked_after() == [seconds, seconds + 15], f"Before the end of the {name} the order was cancelled after {desk.asked_after()} s")
            desk.broker.cancelling = "refused"
            await desk.check("WAITING_ON_ORDER", "A refused request to cancel ended the session", after=30)
            desk.broker.cancelling = "unanswered"
            await desk.check("WAITING_ON_ORDER", "A lost answer to a request ended the session", after=60)
            await desk.check("RISK_BLOCKED", "The order list did not tell the end")
        finally:
            desk.close()

    # The end of an order of Friday evening is first seen on Sunday. It holds nothing back in the new stretch.
    desk = _NightDesk(directory / "weekend", clock, "11-06 19:50")
    try:
        await desk.check("RESPONSE_RECORDED", "A night order was not sent")
        desk.go("11-08 20:00:05")
        desk.broker.end()
        require((await desk.check("RESPONSE_RECORDED", "A try of Friday held back the night of Sunday"))["submitted"] and not desk.broker.asked,
                "An ended order was cancelled")
    finally:
        desk.close()

    # Only an order that GRANDE sent for the night is ever cancelled.
    desk = _NightDesk(directory / "others", clock, "11-04 11:00")
    try:
        engine = desk.engine
        rejected(lambda: type(engine)(desk.broker, desk.ledger, desk.audit, replace(desk.scope, allowed_symbols=("AAPL",)), engine.policy,
                                      engine.thresholds, eligibility=desk.broker.eligibility))
        ticket = EquityOrderIntent(_ticket("buy", 1.0).ref_id, "TQQQ", "buy", "fixture", dollar_amount=100.0)
        desk.engine._ticket = lambda *_arguments: replace(ticket, created_at=clock[0])
        desk.broker.fills = False
        await desk.check("RESPONSE_RECORDED", "A day order was not sent")
        await desk.check("WAITING_ON_ORDER", "A day order was not waited for", after=600)
        rejected(lambda: desk.ledger.note_cancel(ticket.ref_id, clock[0]))
        desk.broker.orders.append(replace(desk.broker.orders[0], order_id="foreign", raw={"type": "limit", "market_hours": "all_day_hours"}))
        await desk.fails("not in GRANDE's records", "A foreign order was waited for")
        await desk.engine.settle_night_order()
        require(not desk.broker.asked and not desk.ledger.night_orders(ACCOUNT, _at("01-01 12:00")), "An order was cancelled that is not GRANDE's to cancel")
    finally:
        desk.close()


async def _races(directory: Path, clock: list) -> None:
    """A fill may arrive while the order is being cancelled. It is waited for, but nothing larger, later or opposite is."""
    async def ended(name: str, filled: float = 0.0) -> _NightDesk:
        desk = _NightDesk(directory / name, clock)
        await desk.check("RESPONSE_RECORDED", "A night order was not sent")
        if filled:
            desk.broker.fill_night(filled)
        await desk.check("WAITING_ON_ORDER", "The end was not asked for", after=60)
        desk.wanted = None
        await desk.check("NO_TICKET", "A cancelled order was not reconciled")
        return desk

    desk = await ended("listed late")
    try:
        cancelled = desk.broker.orders[-1]
        desk.broker.orders[-1] = replace(cancelled, state="queued")
        await desk.check("WAITING_ON_ORDER", "An older state in the list ended the session")
        desk.broker.fill_night(2.0)
        filled, desk.broker.orders[-1] = desk.broker.orders[-1], cancelled
        await desk.check("WAITING_ON_POSITION", "Shares bought during the request to cancel ended the session")
        desk.broker.orders[-1] = filled
        await desk.check("WAITING_ON_POSITION", "The late fill was not recorded")
        await desk.check("NO_TICKET", "Trading did not go on after a late fill")
        order, = desk.ledger.night_orders(ACCOUNT, _at("11-04 22:00"))
        require(desk.ledger.inventory(ACCOUNT) == {"TQQQ": 2.0} and desk.used() == (1, 160.0) and desk.engine.next_night_try() is None
                and (order.ended_at - order.submitted_at).total_seconds() == 61, f"A late fill counts as a try in vain, or moves its end: {order}")
    finally:
        desk.close()
    for name, before, shown, waits, after in (("rest", 1.0, 2.0, True, 1), ("too much", 1.0, 2.5, False, 1), ("too late", 1.0, 2.0, False, 61),
                                              ("opposite", 0.0, -1.0, False, 1)):
        desk = await ended(name, before)
        try:
            desk.broker.reported = {"TQQQ": shown}
            if waits:
                await desk.check("WAITING_ON_POSITION", f"{name}: a possible fill ended the session", after=after)
            else:
                desk.advance(seconds=31 if before else 0)  # Beyond the time that holdings may trail a recorded fill.
                await desk.fails("until they match", f"{name}: a difference was explained by the order") if after == 1 else None
                if after != 1:
                    desk.advance(seconds=after)
                    await desk.fails("until they match", f"{name}: a difference was waited for without end")
        finally:
            desk.close()
    desk = _NightDesk(directory / "filled", clock)
    try:
        desk.broker.cancelling = "filled"
        await desk.check("RESPONSE_RECORDED", "A night order was not sent")
        await desk.check("WAITING_ON_ORDER", "The end was not asked for", after=60)
        desk.wanted = None
        await desk.check("NO_TICKET", "An order that filled during the request was not reconciled")
        require(desk.ledger.inventory(ACCOUNT) == {"TQQQ": 2.0} and len(desk.broker.asked) == 1, "A filled order was cancelled again")
    finally:
        desk.close()


async def _uncertain(directory: Path, clock: list) -> None:
    """A restart, a lost answer and an order with other terms than ours: the order is found by its number and cancelled."""
    desk = _NightDesk(directory / "restart", clock)
    try:
        await desk.check("RESPONSE_RECORDED", "A night order was not sent")
        desk.engine.stop()  # The process ends without a word.
        desk.wanted = None
        desk.start()
        await desk.check("WAITING_ON_ORDER", "An order from before the restart was not waited for")
        require(desk.asked_after() == [1], f"The order of an earlier session was cancelled after {desk.asked_after()} s")
        await desk.check("NO_TICKET", "Trading did not go on after the restart")
    finally:
        desk.close()

    for lose in ("answer", "order"):
        desk = _NightDesk(directory / f"lost {lose}", clock)
        try:
            desk.broker.lose = lose
            await desk.check("SETTLING", "A night order without an answer ended the session")
            require([row["state"] for row in desk.ledger.unresolved(ACCOUNT)] == ["unknown"] and desk.used() == (1, 160.02), "A lost order was forgotten")
            require(day_records.read_day(desk.directory)["night_order"] is None, "An order that nobody has seen is told as waiting")
            desk.engine.stop()  # The way out has no engine, and finds the order, too.
            for _ in range(2):
                await desk.engine.settle_night_order()
            found = lose == "answer"
            require(len(desk.broker.asked) == int(found) and (desk.engine.night_order() is None) is found and desk.used() == ((0, 0) if found else (1, 160.02)),
                    f"A lost {lose} left {desk.engine.night_order()}")
        finally:
            desk.close()

    for index, echo in enumerate(({"price": "80.0200"}, {"price": None}, {"quantity": 3.0}, {"type": "market"}, {"market_hours": "extended_hours"},
                                  {"time_in_force": "gtc"})):
        desk = _NightDesk(directory / f"echo {index}", clock)
        try:
            desk.broker.echo = echo
            named = next(iter(echo)) if next(iter(echo)) == "price" else "amount" if "quantity" in echo else "route"
            await desk.fails(f"another {named}", f"An order recorded with {echo} did not end the session")
            require(desk.engine.night_order().order_id == "night-0", "The number of an order with other terms was lost")
            for _ in range(2):
                await desk.engine.settle_night_order()
            require(desk.engine.night_order() is None and [order for _at_, order in desk.broker.asked] == ["night-0"], f"An order recorded with {echo} stayed open")
        finally:
            desk.close()
    # The price is compared at every reading, also when the first answer was right.
    desk = _NightDesk(directory / "price", clock)
    try:
        await desk.check("RESPONSE_RECORDED", "A night order was not sent")
        desk.broker.orders[-1].raw["price"] = "80.0099"
        rejected(lambda: desk.engine.watch.observe(desk.engine.night_order().ref, desk.broker.orders[-1]), TicketDiffers)
        desk.engine.watch.observe(desk.engine.night_order().ref, desk.broker.orders[-1])  # Told once; its end must still be readable.
        rejected(lambda: desk.engine.watch.observe(desk.engine.night_order().ref, replace(desk.broker.orders[-1], side="sell")))
    finally:
        desk.close()


async def _closed_hours(directory: Path, clock: list) -> None:
    """A session that waits for the market still looks after a night order that an earlier one left open."""
    for name, sent, later, night in (("weekend", "11-06 19:50", "11-06 20:00:05", True), ("day only", "11-04 22:00", "11-04 22:00:10", False)):
        await _left_open(_NightDesk(directory / f"closed, {name}", clock, sent), later, night)


async def _left_open(desk: _NightDesk, later: str, night: bool) -> None:
    try:
        await desk.check("RESPONSE_RECORDED", "A night order was not sent")
        desk.engine.stop()
        desk.go(later)
        desk.scope = replace(desk.scope, night=night)
        desk.start()
        desk.broker.failures["orders"] = [BrokerReadUnavailable("fixture")] * 4
        source = AsyncMock()
        # Beside an open order the pause between two looks is short, whatever the approval says.
        with patch("grande_alpha.execution.mixed_engine.OPEN_ORDER_SECONDS", .02):
            waiting = asyncio.create_task(run_cycles(desk.engine, source, poll_seconds=60))
            await asyncio.sleep(0)
        async with asyncio.timeout(10):
            while desk.engine.night_order() is not None and not waiting.done():
                await asyncio.sleep(.01)
        require(not waiting.done() and desk.broker.orders[-1].state == "cancelled" and not source.called, "A waiting session left a night order open")
        waiting.cancel()
        await asyncio.gather(waiting, return_exceptions=True)
    finally:
        desk.close()


async def _session_end(directory: Path, clock: list) -> None:
    """STOP, the end of the approval and a lost answer: the stop is saved first, then the order is cancelled and its end looked for."""
    for name, cancelling, seen, cancelled in (
            ("stop", "cancelled", True, True), ("stop, late", "late", False, False), ("stop, filled", "filled", True, False),
            ("stop twice", "unanswered", True, True), ("stop, asked before", "cancelled", True, True), ("stop, no way", "unreachable", False, False), ("stop, silent", "hangs", False, False),
            ("approval", "cancelled", True, True), ("lost", "cancelled", True, True), ("partly", "cancelled", True, True)):
        desk = _NightDesk(directory / f"end by {name}", clock)
        desk.engine.stop()
        desk.broker.cancelling = cancelling
        control = WorkerControlStore(desk.directory / "grande_alpha.db")
        digest = desk.engine.digest()
        control.review(account=ACCOUNT, scope_digest=digest, candidate_path="x", authorization_path="x", earnings_database="x", poll_seconds=5)
        runtime = BrokerSessionRuntime(desk.directory, control=control)
        runtime.broker, engine, placed, forbidden = desk.broker, desk.engine, asyncio.Event(), []
        cancel = desk.broker.cancel_order

        async def cancel_order(account, order_id, *, control=control, engine=engine, forbidden=forbidden, cancel=cancel, name=name):
            state = control.current()
            forbidden.append(engine.authority_id is not None or not engine.night_order().asks or name.startswith("stop") and state.running)
            return await cancel(account, order_id)

        async def cycles(running, _source, *, desk=desk, placed=placed, name=name, cancelling=cancelling, forbidden=forbidden, **_options):
            try:
                if name == "lost":
                    desk.broker.lose = "answer"
                    await desk.check("SETTLING", "A lost answer ended the session")
                    desk.broker.connected = False
                    raise LocalBrokerError("fixture: the connection was lost, too")
                await desk.check("RESPONSE_RECORDED", "A night order was not sent")
                if name == "partly":
                    desk.broker.fill_night(1.0)
                if name == "stop, asked before":  # STOP may cut off the last request, so it does not wait for its turn.
                    desk.broker.cancelling = "unreachable"
                    await desk.check("WAITING_ON_ORDER", "The end was not asked for", after=60)
                    desk.broker.cancelling, clock[0] = cancelling, clock[0] + timedelta(seconds=5)
                    del forbidden[:]
                placed.set()
                if name == "approval":
                    raise RuntimeError("The approved time window has ended")
                await asyncio.Event().wait()
            finally:
                running.shutdown()

        async def connect(authenticate, *, desk=desk, runtime=runtime):
            require(authenticate is False, "The way out asked somebody to sign in")
            desk.broker.connected, runtime.broker = True, desk.broker

        worker = SessionWorker(control, runtime)
        connecting = AsyncMock(side_effect=connect)
        try:
            with patch.multiple("grande_alpha.execution.session_runtime", run_cycles=cycles, LiveDataService=MagicMock(), EarningsObservationStore=MagicMock(),
                                load_api_key=MagicMock(side_effect=RuntimeError), build_production_engine=lambda *_args, engine=engine, **_options: engine,
                                NIGHT_ORDER_END_SECONDS=.6, NIGHT_ORDER_LOOK_SECONDS=.01), \
                 patch.multiple(runtime, connect=connecting, permit=MagicMock(return_value=True), _verify_live_account=AsyncMock(), revoke=MagicMock(),
                                _check_reviewed_candidate=lambda _state, desk=desk, engine=engine: (desk.scope, engine.policy, engine.thresholds, engine.strategy)), \
                 patch.object(desk.broker, "cancel_order", cancel_order):
                worker._launch(control.start(digest), recover=False)
                task = worker._task
                if name.startswith("stop") or name == "partly":
                    await asyncio.wait({task, asyncio.ensure_future(placed.wait())}, timeout=10, return_when=asyncio.FIRST_COMPLETED)
                    require(placed.is_set(), f"{name}: the session ended before its order: {worker.status()['error']}")
                    if name == "stop twice":
                        desk.broker.cancelling = "unreachable"
                        first = asyncio.create_task(worker.stop())
                        while not runtime.ending_order:
                            await asyncio.sleep(.005)
                        require(runtime.phase == "Cancelling the night order", f"While the order is cancelled the worker says {runtime.phase}")
                        desk.broker.cancelling, clock[0] = cancelling, clock[0] + timedelta(seconds=16)
                        await asyncio.gather(first, worker.stop())
                    else:
                        if name == "stop, late":  # STOP answers in time, and says that the order is still being cancelled.
                            with patch("grande_alpha.execution.session_worker.STOP_ANSWER_SECONDS", .05):
                                told = await asyncio.wait_for(worker.stop(), .5)
                                require(not task.done() and not told["running"] and told["stopping"] and told["stopped_at"] is None and told["ending_order"],
                                        f"STOP did not answer before the end of the order was known: {told}")
                                await asyncio.wait_for(worker.stop(leaving=True), 5)
                            require(task.done(), "The worker left while it was cancelling an order")
                        await asyncio.wait_for(worker.stop(), 5)
                await asyncio.wait({task}, timeout=5)
                await asyncio.sleep(0)
                status = worker.status()
                require(task.done() and not status["running"] and desk.broker.asked and not any(forbidden),
                        f"{name}: the order was not cancelled, or before the stop was saved: {status}")
                require(not status["stopping"] and (status["stopped_at"] is None) is (name in {"approval", "lost"}), f"{name}: the end of the session is told as {status}")
                require(status["orders_cancelled"] is cancelled and (engine.night_order() is None) is seen,
                        f"{name}: the end of the order is told wrongly: {status}")
                require(bool(status["error"]) is (name in {"approval", "lost"}) and connecting.called is (name == "lost"),
                        f"{name}: the way out hid why the session ended, or connected without need: {status}")
                if seen:
                    require(status["night_order"] is None and not status["order_unresolved"], f"{name}: an ended order is told as open: {status}")
                else:
                    left = status["night_order"]
                    require(left["asked"] and left | {"asked": ""} == {"text": "buy 2 TQQQ at $80.01", "until": "2026-11-05T20:00:00-05:00", "asked": ""}
                            and "buy 2 TQQQ at $80.01 may still be open until 8:00 PM New York time on Nov 5" in leftover_text(status),
                            f"{name}: nobody says which order may still be open, and until when: {leftover_text(status)}")
                    clock[0] = _at("11-05 20:00")
                    require(worker.status()["night_order"] is None, "An order that Robinhood has ended by now is still told as waiting")
                ending = desk.receipts("mixed_night_end")
                require([row["severity"] for row in ending] == ["warning" if seen else "critical"], f"{name}: the end was recorded as {ending}")
                told = await worker.handle("revoke", {"phrase": f"REVOKE {ACCOUNT}"})
                require(told["orders_cancelled"] is cancelled, f"{name}: a revocation tells the end of the order wrongly")
        finally:
            await worker.close()
            control.close()
            desk.close()

    # A full disk must not keep an order open that a session leaves behind.
    desk = _NightDesk(directory / "full disk", clock)
    try:
        await desk.check("RESPONSE_RECORDED", "A night order was not sent")
        desk.engine.stop()
        with patch.object(desk.ledger, "note_cancel", side_effect=sqlite3.OperationalError("disk full")), contextlib.suppress(sqlite3.Error):
            await desk.engine.settle_night_order()
        require(len(desk.broker.asked) == 1, "A full disk kept a night order open")
    finally:
        desk.close()


async def check_night(directory: Path) -> None:
    _hours()
    _approval()
    _gate()
    clock = [_at("11-04 22:00").astimezone(UTC)]

    async def immediate(_seconds):
        return None

    modules = ("broker.robinhood_mcp", "data.live_data", "execution.day_records", "execution.mixed_engine", "execution.order_watch",
               "execution.session_runtime", "execution.settling", "execution.worker_control", "persistence.store")
    with contextlib.ExitStack() as patches:
        for name in modules:
            patches.enter_context(patch(f"grande_alpha.{name}.utc_now", new=lambda: clock[0]))
        patches.enter_context(patch("grande_alpha.execution.read_retry.asyncio", new=SimpleNamespace(sleep=immediate)))
        # These two send orders at the edges of the night, where a new one waits by now, to see how an order that is open ends there.
        with patch("grande_alpha.domain.policy.NIGHT_QUIET", timedelta(0)):
            for scenario in (_trading_day, _order_life):
                await scenario(directory, clock)
        for scenario in (_races, _uncertain, _closed_hours, _session_end):
            await scenario(directory, clock)
