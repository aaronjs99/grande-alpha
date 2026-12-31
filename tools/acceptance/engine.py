"""The trading engine against a fake broker: positions, orders, reads and missing data."""

from __future__ import annotations

import asyncio
import contextlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from grande_alpha.execution.session_runtime import BrokerSessionRuntime
from grande_alpha.execution.session_worker import SessionWorker
from grande_alpha.execution.worker_control import WorkerControlStore, WorkerPermission
from grande_alpha.persistence.store import AuditStore

from .common import before_the_night, rejected, require


class _EngineBroker:
    """Synthetic cash account: one market order at a time, filled at the shown bid or ask."""

    connected = True
    allow_reopen = staticmethod(lambda _allowed: None)

    def __init__(self, clock: list) -> None:
        self.clock, self.cash, self.positions, self.orders = clock, 1000.0, {}, []
        self.prices = {"TQQQ": (79.99, 80.01), "SQQQ": (19.995, 20.005), "QQQ": (600.0, 600.02), "AAPL": (99.99, 100.01)}
        self.lags, self.latency, self.fills, self.leave = {}, 0.0, True, 0.0
        self.failures, self.place_error, self.reported = {}, None, None
        self.unquoted, self.halted, self.locked, self.refused, self.warned = set(), set(), set(), set(), set()
        self.behind = timedelta(0)
        self.eligibility_seconds, self.review_quotes = 0, {}

    def _fail(self, name: str) -> None:
        if self.failures.get(name):
            raise self.failures[name].pop(0)

    async def get_accounts(self):
        from grande_alpha.domain.account_models import Account
        self._fail("accounts")
        return [Account("FIXTURE-1234", "", "cash", True, "active")]

    async def get_portfolio(self, _account):
        from grande_alpha.domain.account_models import Portfolio
        return Portfolio(self.cash + sum(q * self.prices[s][0] for s, q in self.positions.items()), self.cash, self.cash)

    async def get_positions(self, _account):
        from grande_alpha.domain.account_models import Position
        held = self.positions if self.reported is None else self.reported
        return [Position(symbol, quantity, 0 if symbol in self.locked else quantity)
                for symbol, quantity in held.items() if quantity]

    async def get_orders(self, _account):
        self._fail("orders")
        return list(self.orders)

    async def get_approvals(self, _account, _approval_id=""):
        return []

    async def get_quotes(self, symbols):
        from grande_alpha.domain.market_models import Quote
        self.clock[0] += timedelta(seconds=self.latency)
        result = {}
        for symbol in set(symbols) - self.unquoted:
            stamp = self.clock[0] - timedelta(seconds=self.lags.get(symbol, .02))
            result[symbol] = Quote(symbol, *self.prices[symbol], self.prices[symbol][0], stamp, stamp, stamp)
        return result

    async def eligibility(self, _account, intent):
        from grande_alpha.broker.base import TicketRefused
        self._fail("eligibility")
        if intent.symbol in self.warned:
            raise TicketRefused("The broker's order review returned warnings")
        self.clock[0] += timedelta(seconds=self.eligibility_seconds)
        return *(intent.symbol not in self.halted,) * 2, self.review_quotes.get(intent.symbol)

    async def place_order(self, _account, intent):
        from grande_alpha.domain.order_models import BrokerOrder
        if self.place_error is not None:
            raise self.place_error
        raw = {"ref_id": intent.ref_id, "type": "market", "time_in_force": "gfd", "market_hours": "regular_hours"}
        self.orders.append(BrokerOrder(f"order-{len(self.orders)}", intent.symbol, intent.side,
                                       "rejected" if intent.symbol in self.refused else "queued", intent.quantity,
                                       intent.dollar_amount, None, self.clock[0] - self.behind, raw, (), 0.0, None))
        if self.fills and intent.symbol not in self.refused:
            self.fill()
        return self.orders[-1]

    def fill(self) -> None:
        from dataclasses import replace

        from grande_alpha.domain.order_models import BrokerExecution
        order = self.orders[-1]
        price = self.prices[order.symbol][1 if order.side == "buy" else 0]
        quantity = round((order.quantity or order.dollar_amount / price) - self.leave, 6)
        execution = BrokerExecution(f"fill-{order.order_id}", quantity, price, 0.0, self.clock[0] - self.behind)
        self.orders[-1] = replace(order, state="partially_filled_rest_cancelled" if self.leave else "filled",
                                  average_price=price, executions=(execution,), cumulative_quantity=quantity)
        signed = quantity if order.side == "buy" else -quantity
        self.positions[order.symbol] = round(self.positions.get(order.symbol, 0) + signed, 6)
        self.cash -= signed * price


class _EngineFixture:
    """The real ledger, engine and quote service driven by a synthetic broker and clock."""

    Broker = _EngineBroker
    confidence = .6  # The least confidence that buys.

    def __init__(self, directory: Path, clock: list, *, symbols=("TQQQ", "SQQQ"), events=(), strategy=None, broker=None, **limits) -> None:
        from grande_alpha.execution.equity_execution import EquityScope
        from grande_alpha.execution.equity_ledger import EquityLedger

        directory.mkdir()
        self.directory, self.clock, self.broker = directory, clock, broker or self.Broker(clock)
        clock[0] = datetime(2026, 11, 4, 16, 0, tzinfo=UTC)  # Wednesday, 11:00 Eastern
        self.scope = EquityScope(**{
            "account_number": "FIXTURE-1234", "allowed_symbols": symbols, "starts_at": clock[0] - timedelta(days=9),
            "expires_at": None, "max_order_usd": 500.0, "max_exposure_usd": 900.0, "max_daily_notional_usd": 9000.0,
            "max_daily_loss_usd": 500.0, "max_orders": 90, "max_quote_age_seconds": 8.0, "max_spread_bps": 20.0,
            "max_orders_per_minute": 90, **limits})
        self.audit = AuditStore(directory / "grande_alpha.db")
        self.ledger = EquityLedger(self.audit)
        self.earnings = SimpleNamespace(events_for_symbols=lambda _symbols: list(events))
        self.start(strategy)

    def start(self, strategy=None, *, continues: bool = False) -> None:
        """A new approved session on the same account and records, or the same one in a new process."""
        from grande_alpha.data.earnings import LIMITS
        from grande_alpha.data.live_data import LiveDataService
        from grande_alpha.execution.mixed_engine import MixedExecutionEngine
        from grande_alpha.strategy.mixed_portfolio import AllocationPolicy

        scope, thresholds, policy = self.scope, dict.fromkeys(LIMITS, 10), AllocationPolicy(min_regime_confidence=self.confidence)
        options = {"strategy": strategy} if strategy else {}
        before = self.engine if continues else None
        self.source = LiveDataService(self.directory / "market.db", self.broker, self.earnings, scope, policy, thresholds,
                                      blind_minutes=lambda: self.ledger.blind_minutes(scope.account_number), **options)
        self.engine = MixedExecutionEngine(self.broker, self.ledger, self.audit, scope, policy, thresholds,
                                           eligibility=self.broker.eligibility, authorization_gate=lambda _digest: True, **options)
        if before is None:
            return self.engine.arm()
        self.ledger.release_lease(scope.account_number, before._lease_owner)  # It runs out by itself.
        self.engine.recover(before.authority_id)

    def close(self) -> None:
        self.source.close()
        self.audit.close()

    def trend(self, change: float, symbol: str = "QQQ", minutes: int = 60) -> None:
        """Replace recent history with one sample a minute ending at the current price. The change is that of an hour."""
        mid = sum(self.broker.prices[symbol]) / 2
        with self.source.db:
            self.source.db.execute("DELETE FROM quote_samples WHERE symbol=?", (symbol,))
            self.source.db.executemany("INSERT INTO quote_samples VALUES(?,?,?,1)", [
                (symbol, (self.clock[0] - timedelta(minutes=minute)).isoformat(), mid / (1 + change * minute / 60))
                for minute in range(minutes, 0, -1)])

    def advance(self, **delta) -> None:
        self.clock[0] += timedelta(**delta)
        if self.engine.authority_id is not None:
            self.ledger.acquire_lease("FIXTURE-1234", self.engine._lease_owner, now=self.clock[0])

    async def cycle(self, status: str, message: str) -> dict:
        self.advance(seconds=1)
        snapshot = await self.source.snapshot()
        result = await self.engine.cycle(snapshot["request"], snapshot["theses"])
        require(result["status"] == status, f"{message}: {result}")
        return result

    async def stops(self, message: str) -> str:
        try:
            await self.cycle("STOPPED", message)
        except (RuntimeError, ValueError) as error:
            require(self.engine.authority_id is None, message)
            return str(error)
        raise AssertionError(message)

    def receipts(self, category: str) -> list:
        return [row for row in self.audit.recent_receipts() if row["category"] == category]


async def _engine_guards(directory: Path, clock: list) -> None:
    """The limits of the plan, each at its edge, and an approval revoked while its session runs."""
    from grande_alpha.broker.permissions import VerifiedBrokerEligibility
    from grande_alpha.execution import authorization
    from grande_alpha.execution.production import build_production_engine
    from grande_alpha.strategy.mixed_portfolio import plan

    desk = _EngineFixture(directory / "guards", clock, max_order_usd=100.0, max_exposure_usd=300.0, max_daily_notional_usd=500.0,
                          max_orders=2, max_orders_per_minute=1)
    desk.trend(.006)
    request = (await desk.source.snapshot())["request"] | {"capital_usd": 1000.0}

    def fund(*, spread=1.0, volatility=.01, age=None):
        """The plan for a rise of QQQ: TQQQ is bought, or kept if it is held for so long already."""
        opened = datetime.fromisoformat(request["earnings"]["as_of"]) - (age or timedelta(0))
        held = [{"symbol": "TQQQ", "market_value": 200.0, "opened_at": opened.isoformat(), "thesis_valid": True}] if age else []
        return plan(request | {"market": request["market"] | {"spread_bps": spread, "daily_volatility": volatility}, "holdings": held})["exclusions"].values()

    try:
        for reason, value, last, beyond in (
                ("ETF_SIGNAL_UNQUALIFIED", "spread", 20.0, 20.01),
                ("ETF_SIGNAL_UNQUALIFIED", "volatility", .1, .1001),
                ("HOLDING_HORIZON_REACHED", "age", timedelta(days=2) - timedelta(microseconds=1), timedelta(days=2))):
            require(not (told := fund(**{value: last})), f"{value} = {last} is still allowed, but was refused: {told}")
            require(set(told := fund(**{value: beyond})) == {reason}, f"{value} = {beyond} must be refused with {reason}, and only that: {told}")

        # A running session reads its approval again at every check. A clock that ran fast at approval blocks neither it nor a revocation.
        permit = directory / "guards" / "permit.json"
        authorization.create_authorization(permit, "FIXTURE-1234", desk.engine.digest(), now=datetime.now(UTC) + timedelta(hours=5))
        real = build_production_engine(desk.broker, desk.ledger, desk.audit, desk.scope, desk.engine.policy, desk.engine.thresholds,
                                       authorization_permit=permit, earnings_store=MagicMock(), strategy=desk.engine.strategy)
        require(isinstance(real.eligibility, VerifiedBrokerEligibility), "The worker's engine asks Robinhood for no order review")
        desk.engine.authorization_gate = WorkerPermission(SimpleNamespace(may_submit=lambda *_args: True), 1, real.authorization_gate)
        await desk.cycle("RESPONSE_RECORDED", "An approved session did not buy")
        authorization.revoke_authorization(permit)
        desk.advance(minutes=2)
        desk.trend(-.006)
        told = await desk.stops("A session went on after its approval was revoked on disk")
        require("revoked" in told and len(desk.broker.orders) == 1, f"A session ended by a revocation says {told}")
    finally:
        desk.close()


async def _engine_position(directory: Path, clock: list) -> None:
    """Build to target in capped orders, exit in capped orders, then reverse."""
    from dataclasses import replace

    from grande_alpha.execution.equity_execution import EquityOrderIntent
    from grande_alpha.research.live_trades import live_trades
    from grande_alpha.research.trade_history import report_notes, trade_report

    desk = _EngineFixture(directory / "position", clock, max_order_usd=100.0)
    broker = desk.broker
    try:
        desk.trend(.006)
        await desk.cycle("RESPONSE_RECORDED", "Entry failed")
        await desk.cycle("WAITING_ON_POSITION", "A buy was sized from an account total that may lack the last fill")
        desk.advance(seconds=30)
        await desk.cycle("RESPONSE_RECORDED", "A capped order did not build toward the target")
        await desk.cycle("NO_TICKET", "The position did not settle at its target")
        require(199 < broker.positions["TQQQ"] * 80 < 200.01, "Build-up missed the policy target")
        require(desk.ledger.holdings_opened("FIXTURE-1234")["TQQQ"] == (broker.orders[0].executions[0].timestamp.isoformat(), False),
                "An addition restarted the holding limit")
        broker.prices["TQQQ"] = (86.99, 87.01)
        drifted = await desk.engine._snapshot()
        intent = EquityOrderIntent("00000000-0000-4000-8000-000000000000", "SQQQ", "buy", "fixture", dollar_amount=1.0)
        require(desk.engine._projected_caps(intent, drifted, {"stock_risk": []}) == "ALLOCATION_ENVELOPE",
                "Price drift over a cap was not reported as a blocked order")
        broker.prices["TQQQ"] = (81.99, 82.01)
        desk.trend(-.006)
        for _ in range(3):
            await desk.cycle("RESPONSE_RECORDED", "A capped exit stopped early")
        require(not broker.positions["TQQQ"], "A full exit left shares behind")
        desk.advance(seconds=30)
        await desk.cycle("RESPONSE_RECORDED", "The opposite ETF was blocked after a full exit")
        require(broker.orders[-1].symbol == "SQQQ" and broker.orders[-1].side == "buy", "The regime change was not followed")
        # Every fill was half a spread worse than the middle: one cent for TQQQ, half a cent for SQQQ.
        activity, history, costs = live_trades(desk.audit.path)
        report = trade_report(activity, history, costs=costs)
        filled = [(order, order.executions[0].quantity) for order in broker.orders]
        half_spreads = sum(quantity * (.01 if order.symbol == "TQQQ" else .005) for order, quantity in filled)
        gain = sum(quantity * order.average_price * (1 if order.side == "sell" else -1)
                   for order, quantity in filled if order.symbol == "TQQQ")
        result = desk.ledger.mark_to_market_pnl("FIXTURE-1234", await broker.get_quotes(["SQQQ"]))["total_usd"]
        require(abs(result - gain + filled[-1][1] * .01) < .006, f"The daily loss stop sees a result of {result}, not {gain}")
        require(costs["measured_fills"] == len(broker.orders) == 6 and abs(float(costs["cost"]) - half_spreads) < 1e-6
                and abs(float(report["totals"]["realized_pnl"]) - gain) < .006 and [item.symbol for item in history.open] == ["SQQQ"]
                and any(note.startswith("Trading cost: $0.0") for note in report_notes(report)),
                f"The report on GRANDE's own live trades is wrong: {report}")
    finally:
        desk.close()

    # Only a clear move buys. A smaller one keeps the fund without adding to it, and a move the other way sells it.
    for sign, fund in ((1, "TQQQ"), (-1, "SQQQ")):
        desk = _EngineFixture(directory / f"gap-{fund}", clock)
        try:
            for change, price, spread, status in (
                    (.0029, 80, .02, "NO_TICKET"), (.0031, 80, .02, "RESPONSE_RECORDED"), (.0002, 60, .02, "NO_TICKET"),
                    (.0031, 60, .02, "RESPONSE_RECORDED"), (.0002, 60, 3, "NO_TICKET"), (.0002, 100, .02, "RESPONSE_RECORDED"),
                    (0, 100, .02, "RESPONSE_RECORDED"), (.0031, 100, .02, "RESPONSE_RECORDED"),
                    (-.0002, 100, .02, "RESPONSE_RECORDED"), (-.0029, 100, .02, "NO_TICKET")):
                desk.advance(seconds=31)
                desk.trend(sign * change)
                desk.broker.prices[fund] = (price - .01, price + .01)
                desk.broker.prices["QQQ"] = (600.01 - spread / 2, 600.01 + spread / 2)
                result = await desk.cycle(status, f"A move of {sign * change:.2%} with {fund} at ${price} was followed wrongly")
                require(not result["submitted"] or result["reasons"] == (["MOVE_TURNED_AROUND"] if change <= 0 else []),
                        f"A move of {sign * change:.2%} gives a wrong reason for the order: {result}")
            require([order.side for order in desk.broker.orders] == ["buy", "buy", "sell", "sell", "buy", "sell"]
                    and not desk.broker.positions[fund], "The gap between buying and selling did not hold")
        finally:
            desk.close()

    # The newer quote of the order review decides about the order, and measures what the fill cost.
    from grande_alpha.domain.market_models import Quote

    desk = _EngineFixture(directory / "review-quote", clock, max_daily_notional_usd=100.05, max_order_usd=33.35)
    try:
        for age, bid, ask, status in ((0, 78.5, 81.5, "RISK_BLOCKED"), (9, 78.5, 81.5, "RESPONSE_RECORDED"),
                                      (0, 79.99, 80.03, "RESPONSE_RECORDED"),
                                      (0, 79.99, 80.03, "RESPONSE_RECORDED"), (0, 79.99, 80.03, "RISK_BLOCKED")):
            desk.advance(seconds=31)
            desk.trend(.006)
            stamp = clock[0] + timedelta(seconds=1 - age)
            desk.broker.review_quotes["TQQQ"] = Quote("TQQQ", bid, ask, bid, stamp, stamp, stamp)
            result = await desk.cycle(status, f"A review quote of {bid} to {ask}, {age} s old, was judged wrongly")
        require(result["reasons"] == ["ORDER_OR_DAILY_CAP"], f"The daily amount was not used up exactly: {result}")
        saved = [json.loads(row["payload_json"]) for row in desk.receipts("mixed_order")]
        require(sorted((row["bid"], row["ask"]) for row in saved) == [(79.99, 80.01), (79.99, 80.03), (79.99, 80.03)],
                f"The cost is measured from another quote than the last one: {saved}")
    finally:
        desk.close()

    # A holding that rose past its own limit bars more of itself, but not a purchase of something else.
    desk = _EngineFixture(directory / "own-limit", clock, symbols=("TQQQ", "SQQQ", "AAPL"))
    try:
        desk.trend(.006)
        await desk.cycle("RESPONSE_RECORDED", "Entry failed")
        desk.broker.prices.update(TQQQ=(89.99, 90.01), AAPL=(99.99, 100.01))
        now = await desk.engine._snapshot()
        risk = {"stock_risk": [{"symbol": "AAPL", "sector": "x", "daily_volatility": .02, "available_at": clock[0].isoformat()}]}
        for symbol, amount, blocked in (("TQQQ", 1.0, True), ("AAPL", 100.0, False), ("AAPL", 250.0, True)):
            intent = EquityOrderIntent("00000000-0000-4000-8000-000000000000", symbol, "buy", "fixture", dollar_amount=amount)
            require((desk.engine._projected_caps(intent, now, risk) is not None) is blocked,
                    f"${amount:.0f} of {symbol} was {'allowed' if blocked else 'blocked'} beside TQQQ over its own limit")
        total = await desk.broker.get_portfolio("")
        for held, sectors, symbol, blocked in (({"A": 215}, "xx", "B", True), ({"A": 215}, "xy", "B", False),
                                               ({"A": 230, "B": 200}, "xyz", "C", True), ({"A": 225, "B": 195}, "xy", "TQQQ", True)):
            now = (None, replace(total, total_value=1000.0), [SimpleNamespace(symbol=s, quantity=v) for s, v in held.items()],
                   {s: SimpleNamespace(mid=1.0) for s in held}, None)
            risk = {"stock_risk": [{"symbol": s, "sector": sector, "daily_volatility": .02, "available_at": clock[0].isoformat()}
                                   for s, sector in zip("ABC", sectors, strict=False)]}
            intent = EquityOrderIntent("00000000-0000-4000-8000-000000000000", symbol, "buy", "fixture", dollar_amount=195.0)
            require((desk.engine._projected_caps(intent, now, risk) is not None) is blocked,
                    f"$195 of {symbol} beside {held} in sectors {sectors} was judged wrongly")
    finally:
        desk.close()

    # A move toward a fund that is not approved sells the approved one and does not end the session.
    # Idle money in a Treasury-bill fund counts in the account value, needs no quote and is never traded.
    desk = _EngineFixture(directory / "one-fund", clock, symbols=("TQQQ",))
    desk.broker.cash, desk.broker.positions["SGOV"], desk.broker.prices["SGOV"] = 300.0, 7.0, (100.0, 100.01)
    desk.broker.unquoted.add("SGOV")
    rejected(replace(desk.engine.scope, allowed_symbols=("TQQQ", "SGOV")).validate)
    try:
        for change in (.006, -.006):
            desk.trend(change)
            await desk.cycle("RESPONSE_RECORDED", "The only approved fund was not bought and sold")
            require(change < 0 or 199 < desk.broker.positions["TQQQ"] * 80 < 200.01, "A Treasury-bill fund changed the size")
        desk.engine.spare_cash = None
        await desk.cycle("NO_TICKET", "A fund that is not approved ended the session")
        require(not desk.broker.positions["TQQQ"], "The only approved fund was kept")
        require(desk.broker.positions["SGOV"] == 7 and "SGOV" not in {order.symbol for order in desk.broker.orders},
                "GRANDE traded the owner's Treasury-bill fund")
        require(desk.engine.spare_cash == 0, "Cash that GRANDE may still need was called spare")
        desk.advance(seconds=30)
        desk.trend(.006)
        with patch.object(desk.engine, "cash_beyond_limits", return_value=7.0):
            await desk.cycle("RESPONSE_RECORDED", "The only approved fund was not bought again")
        require(desk.engine.spare_cash == 7, "A check did not keep the cash that the limits leave idle")
        account = await desk.broker.get_portfolio("")
        with patch.object(desk.engine, "cash_beyond_limits", return_value=99.0), \
             patch.object(desk.broker, "get_portfolio", AsyncMock(side_effect=[account, replace(account, total_value=0.0)])):
            await desk.cycle("BELOW_MINIMUM", "An account without a value was traded")
        require(desk.engine.spare_cash == 7, "Idle cash was worked out from an account without a value")
        desk.engine.stop()
        # $100 held at one time (a fifth of a small account) and five orders of $10 a day: more cash than $150 is never needed at once.
        for daily, total, cash, power, spare in ((9000.0, 1000.0, 600.0, 500.0, 350), (9000.0, 1000.0, 500.0, 600.0, 350),
                                                 (20.0, 1000.0, 600.0, 500.0, 380), (9000.0, 100.0, 600.0, 500.0, 430)):
            small = replace(desk.engine.scope, max_order_usd=10.0, max_exposure_usd=100.0, max_orders=5, max_daily_notional_usd=daily)
            account = SimpleNamespace(total_value=total, cash=cash, buying_power=power)
            with patch.object(desk.engine, "scope", small):
                require(abs(desk.engine.cash_beyond_limits(account) - spare) < 1e-9, "The cash that the limits leave idle is wrong")
        desk.engine.scope = desk.source.scope = replace(desk.engine.scope, allowed_symbols=("SQQQ",))
        desk.engine._digest = desk.engine.digest()
        desk.engine.arm()
        try:
            await desk.cycle("STOPPED", "A holding outside the setup was ignored")
        except RuntimeError as error:
            require("still holds TQQQ" in str(error), f"The holding outside the setup was not named: {error}")
    finally:
        desk.close()

    # A residue worth a cent or less from older versions counts as flat.
    desk = _EngineFixture(directory / "residue", clock)
    broker = desk.broker
    try:
        desk.trend(.006)
        await desk.cycle("RESPONSE_RECORDED", "Entry failed")
        desk.trend(0)
        broker.leave = .000001
        await desk.cycle("RESPONSE_RECORDED", "Exit failed")
        broker.leave = 0.0
        await desk.cycle("NO_TICKET", "An unsellable residue was offered again")
        desk.advance(days=5)
        desk.trend(.006)
        await desk.cycle("RESPONSE_RECORDED", "An old residue blocked re-entry")
        await desk.cycle("NO_TICKET", "A new position inherited the residue's opening time")
        desk.trend(-.006)
        broker.leave = .000001
        await desk.cycle("RESPONSE_RECORDED", "Exit failed")
        broker.leave = 0.0
        desk.advance(seconds=30)
        await desk.cycle("RESPONSE_RECORDED", "A residue blocked the opposite ETF")
    finally:
        desk.close()


async def _engine_open_order(directory: Path, clock: list) -> None:
    from dataclasses import replace

    desk = _EngineFixture(directory / "open", clock)
    broker = desk.broker
    try:
        desk.trend(.006)
        broker.fills = False
        await desk.cycle("RESPONSE_RECORDED", "Entry failed")
        broker.orders[0].raw["ref_id"] = None  # The recorded order id is enough to identify it.
        authority = desk.engine.authority_id
        await desk.cycle("WAITING_ON_ORDER", "A known open order was not waited for")
        for _ in range(3):
            desk.advance(minutes=4)
            desk.trend(.006)
            await desk.cycle("WAITING_ON_ORDER", "A known open order was not waited for")
        require(len(desk.receipts("mixed_order_open")) == 1, "A long-open order was not reported exactly once")
        # The fill lands after the market snapshot and before the engine reads orders.
        snapshot = await desk.source.snapshot()
        desk.advance(seconds=1)
        broker.reported = {}
        broker.fill()
        result = await desk.engine.cycle(snapshot["request"], snapshot["theses"])
        require(result["status"] == "WAITING_ON_POSITION", f"Positions trailing a fresh fill were not waited for: {result}")
        broker.reported = None
        result = await desk.engine.cycle(snapshot["request"], snapshot["theses"])
        require(result["status"] == "WAITING_ON_DATA", f"Research older than the holding was used: {result}")
        await desk.cycle("NO_TICKET", "The filled order was not reconciled")
        filled = broker.orders[0]
        broker.orders[0] = replace(filled, state="queued", executions=(), cumulative_quantity=0.0, average_price=None)
        await desk.cycle("WAITING_ON_ORDER", "A list that shows an older state of a finished order ended the session")
        broker.orders[0] = filled
        require(len(broker.orders) == 1 and desk.engine.authority_id == authority, "Waiting placed or renewed something")
        broker.reported = {"TQQQ": 1.0}
        desk.advance(minutes=1)
        await desk.stops("A lasting position mismatch was accepted")
    finally:
        desk.close()
    desk = _EngineFixture(directory / "foreign", clock)
    try:
        desk.trend(.006)
        desk.broker.fills = False
        await desk.cycle("RESPONSE_RECORDED", "Entry failed")
        queued = desk.broker.orders[0]
        desk.broker.fill()
        for order in (replace(desk.broker.orders[0], state="partially_filled"), queued):
            desk.broker.orders = [order]
            await desk.cycle("WAITING_ON_ORDER", "An older state of a partly filled order ended the session")
        listed, desk.broker.orders = desk.broker.orders, []
        await desk.cycle("WAITING_ON_ORDER", "A new order that the broker does not list yet ended the session")
        desk.broker.orders = [*listed, replace(listed[0], order_id="foreign", raw={})]
        require("not in GRANDE's records (TQQQ buy)" in await desk.stops("A foreign open order was waited for"),
                "The owner's own open order was not named")
        desk.engine.arm()
        desk.advance(seconds=30)
        listed, desk.broker.orders = desk.broker.orders[:1], []
        for _ in range(2):  # Looked for like an order without an answer. A list that shows it again begins the ten minutes anew.
            for _ in range(9):
                await desk.cycle("SETTLING", "An order that the broker does not list yet ended the session")
                desk.advance(minutes=1)
            desk.broker.orders = listed
            await desk.cycle("WAITING_ON_ORDER", "An order that the broker lists again was not waited for")
            desk.broker.orders = []
        await desk.cycle("SETTLING", "An order that the broker does not list yet ended the session")
        desk.advance(minutes=10)
        told = await desk.cycle("SETTLING", "An order that the broker never listed ended the session")
        require(told["reasons"] == ["ORDER_NOT_LISTED"] and desk.engine.authority_id, f"After ten minutes the owner is told {told}")
        # Only an order that is still missing a day later can be recorded as absent, and then trading goes on.
        desk.engine.stop()
        control = WorkerControlStore(directory / "foreign" / "grande_alpha.db")
        control.review(account="FIXTURE-1234", scope_digest="fixture", candidate_path="fixture", authorization_path="fixture",
                       earnings_database="fixture", poll_seconds=5)
        runtime = BrokerSessionRuntime(directory / "foreign", control=control)
        runtime.broker = desk.broker
        ref = desk.ledger.unresolved("FIXTURE-1234")[0]["ref"]
        for days in (0, 1):
            desk.advance(days=days)
            result = await runtime.resolve_order(control.current(), ref)
            require(result["resolved"] is bool(days), f"An accepted order that is never listed was handled wrongly: {result}")
        await runtime.close()
        control.close()
        desk.engine.arm()
        desk.trend(.006)
        await desk.cycle("NO_TICKET", "An accepted order recorded as absent still blocked trading")
    finally:
        desk.close()
    # An execution listed only after the order ended is recorded, unless the owner has already traded the difference.
    desk = _EngineFixture(directory / "late", clock)
    broker = desk.broker
    try:
        desk.trend(.006)
        broker.fills = False
        await desk.cycle("RESPONSE_RECORDED", "Entry failed")
        desk.trend(0)
        queued, broker.orders[0] = broker.orders[0], replace(broker.orders[0], state="cancelled")
        await desk.cycle("NO_TICKET", "A cancelled order was not reconciled")
        broker.orders[0] = queued
        broker.fill()
        bought, broker.positions = broker.positions, {}
        await desk.cycle("NO_TICKET", "A late execution blocked an account whose holdings match the records")
        broker.positions = bought
        await desk.cycle("WAITING_ON_POSITION", "A late execution of an own order was not recorded")
        require(desk.ledger.inventory("FIXTURE-1234") == bought, "A late execution was recorded wrongly")
    finally:
        desk.close()
    desk = _EngineFixture(directory / "resold", clock, max_orders=1)  # A used-up day holds back no sale.
    try:
        for change in (.006, 0):
            desk.trend(change)
            before = dict(desk.broker.positions)
            await desk.cycle("RESPONSE_RECORDED", "Entry or exit failed")
        desk.broker.reported = before
        await desk.cycle("WAITING_ON_POSITION", "Shares sold just after their purchase looked like a foreign trade")
        desk.broker.reported = None
        await desk.cycle("NO_TICKET", "Trading did not continue once the holdings were current")
    finally:
        desk.close()


async def _engine_reads(directory: Path, clock: list) -> None:
    from grande_alpha.broker.base import BrokerError, BrokerReadUnavailable, LocalBrokerError
    from grande_alpha.broker.robinhood_mcp import RobinhoodMCPBroker
    from grande_alpha.execution.mixed_engine import run_cycles

    desk = _EngineFixture(directory / "reads", clock)
    broker = desk.broker
    try:
        desk.trend(.006)
        for name, error in (("eligibility", TimeoutError()), ("eligibility", BrokerReadUnavailable("Lost review")),
                            ("orders", BrokerReadUnavailable("Fixture outage"))):
            broker.failures[name] = [error] * (1 if name == "eligibility" else 3)
            await desk.cycle("READ_UNAVAILABLE", "A temporary read failure before reservation was fatal")
        require(not broker.orders and not desk.ledger.unresolved("FIXTURE-1234"), "A failed read reserved an order")
        broker.fills, attempts, seen = False, [], []

        async def source():
            attempts.append(1)
            if len(attempts) == 1:
                raise BrokerReadUnavailable("Fixture outage")
            return await desk.source.snapshot()

        await run_cycles(desk.engine, source, poll_seconds=.01, max_cycles=2, cycle_reporter=lambda row: seen.append(row["status"]))
        require(seen == ["READ_UNAVAILABLE", "RESPONSE_RECORDED", "WAITING_ON_ORDER"], f"Waiting was not reported: {seen}")
    finally:
        desk.close()

    # The provider parser drops only the unusable rows; a malformed response stays an error.
    real, changes = RobinhoodMCPBroker(allow_interactive_auth=False), {}

    async def respond(_name, arguments):
        stamp = clock[0].isoformat()
        return {"results": [{"quote": {
            "symbol": symbol, "has_traded": True, "state": "active", "venue_bid_time": stamp, "venue_ask_time": stamp,
            "venue_last_trade_time": stamp, "last_trade_price": "80", "bid_price": "79.99", "ask_price": "80.01",
            **changes.get(symbol, {})}} for symbol in arguments["symbols"]]}

    real._call = respond
    for bad in ({"bid_price": "0.000000"}, {"bid_price": "81"}, {"ask_price": None}, {"state": "halted"}, {"has_traded": False},
                {"venue_bid_time": None}, {"venue_last_trade_time": None}):
        changes = {"AAPL": bad}
        require(set(await real.get_quotes(["AAPL", "TQQQ"])) == {"TQQQ"}, f"One unusable quote was kept or was fatal: {bad}")
    for bad in ({"symbol": "TQQQ"}, {"symbol": "TQQQ", "bid_price": "0"}, {"symbol": ""}):
        changes = {"AAPL": bad}
        try:
            await real.get_quotes(["AAPL", "TQQQ"])
        except BrokerError:
            continue
        raise AssertionError(f"A malformed quote response was accepted: {bad}")

    for ahead in (1.9, 2.1):  # A clock up to two seconds slow must not hide current quotes.
        stamp = (clock[0] + timedelta(seconds=ahead)).isoformat()
        changes = {"TQQQ": {"venue_bid_time": stamp, "venue_ask_time": stamp}}
        quote = (await real.get_quotes(["TQQQ"]))["TQQQ"]
        require((quote.latest_book_timestamp <= clock[0]) is (ahead < 2), f"A quote {ahead} seconds ahead was judged wrongly")

    # Discovery problems are described in GRANDE's own words, which status may show.
    async def unusable(_name, _arguments):
        return {"results": [7]}

    real._call = unusable
    real._tools = {"get_currency_pairs": {"properties": {"limit": {}}}}
    try:
        await real.discover_crypto()
    except LocalBrokerError as error:
        require("non-object row" in str(error), f"A discovery problem was described wrongly: {error}")
    else:
        raise AssertionError("A malformed discovery response was accepted")


async def _engine_missing_data(directory: Path, clock: list) -> None:
    from dataclasses import asdict, replace

    from grande_alpha.strategy.mixed_portfolio import plan

    desk = _EngineFixture(directory / "missing", clock)
    broker = desk.broker
    try:
        desk.trend(.006)
        broker.unquoted = {"TQQQ"}
        await desk.cycle("WAITING_ON_DATA", "A candidate without a quote was bought or ended the session")
        broker.unquoted = set()
        broker.latency, broker.lags["QQQ"] = .15, .02
        await desk.cycle("RESPONSE_RECORDED", "A quote updated during its own request ended the session")
        broker.latency = 5
        result = await desk.cycle("WAITING_ON_DATA", "Slow account reads did not make a check wait")
        require("quote age limit" in str(result), f"Slow account reads were explained wrongly: {result}")
        broker.latency = 0.0
        for lag in (9, -.3):
            broker.lags["QQQ"] = lag
            await desk.cycle("HOLDING_WITHOUT_DATA", "One unusable quote was not held through")
            require((await desk.source.snapshot())["coverage"]["clock_slow"] is (lag < 0), "A slow computer clock was not reported")
        broker.lags.clear()
        usable, broker.prices["QQQ"] = broker.prices["QQQ"], (560.0, 600.02)
        await desk.cycle("NO_TICKET", "One wide quote sold the position")
        broker.prices["QQQ"] = usable
        await desk.cycle("NO_TICKET", "Restored data was not used")

        async def slow_refresh(*_args, **_kwargs):
            desk.advance(seconds=20)
            return {}

        desk.earnings.refresh_observations, desk.source.earnings_client = slow_refresh, object()
        await desk.cycle("NO_TICKET", "A slow earnings refresh made fresh quotes look stale")
        desk.source.earnings_client = None

        # 15:40 Eastern to 09:45 the next day is 35 minutes of session time.
        clock[0] = datetime(2026, 11, 4, 20, 40, tzinfo=UTC)
        desk.advance()
        desk.trend(.006)
        await desk.cycle("NO_TICKET", "Data was unavailable before the outage")
        broker.lags["QQQ"] = 9
        await desk.cycle("HOLDING_WITHOUT_DATA", "The outage sold the position")
        clock[0] = datetime(2026, 11, 5, 14, 45, tzinfo=UTC)
        desk.advance()
        result = await desk.cycle("HOLDING_WITHOUT_DATA", "Closed-market time counted toward the blind-hold limit")
        require(result["reasons"] == ["TQQQ: 35 of 45 minutes"], f"Blind time is wrong: {result}")
        desk.engine.stop()
        desk.engine.arm()
        desk.advance(minutes=5)
        result = await desk.cycle("HOLDING_WITHOUT_DATA", "A restart changed the blind hold")
        require(result["reasons"] == ["TQQQ: 35 of 45 minutes"], f"A restart reset or inflated blind time: {result}")
        desk.advance(minutes=11)
        result = await desk.cycle("RESPONSE_RECORDED", "The blind-hold limit did not exit")
        require(result["reasons"] == ["DATA_UNAVAILABLE"] and not broker.positions["TQQQ"], "Wrong blind-hold exit")
        await desk.cycle("NO_TICKET", "Missing data opened a position")
    finally:
        desk.close()

    # History that is warming up again outlives the 45-minute limit, but not the 90-minute one.
    desk = _EngineFixture(directory / "warming", clock)
    try:
        desk.trend(.006)
        await desk.cycle("RESPONSE_RECORDED", "Entry failed")
        await desk.cycle("NO_TICKET", "The entry did not settle")
        desk.advance(minutes=20)
        for minute in range(30):
            desk.broker.prices["QQQ"] = (600 + minute / 5, (610 if minute == 9 else 600.02) + minute / 5)
            result = await desk.cycle("HOLDING_WITHOUT_DATA", "A holding was sold while its history was warming up")
            require(result["reasons"][0].endswith(f"of {45 if minute == 9 else 90} minutes"), f"Without a price now nothing warms up: {result}")
            desk.advance(seconds=60)
        await desk.cycle("NO_TICKET", "The warm-up did not finish")
        desk.advance(minutes=44)
        price = desk.broker.prices["QQQ"]
        told = []
        for turn in range(5):
            desk.broker.prices["QQQ"] = (590, 620) if turn == 2 else price  # Past 45 minutes, one wide quote sells nothing.
            told += (await desk.cycle("HOLDING_WITHOUT_DATA", "A holding was sold while its history was warming up"))["reasons"]
            desk.advance(minutes=10)
        require(told == [f"TQQQ: {minutes} of 90 minutes" for minutes in (44, 54, 64, 74, 84)], f"Wrong warm-up limit: {told}")
        desk.broker.unquoted = {"QQQ"}
        result = await desk.cycle("RESPONSE_RECORDED", "A warm-up held a position past its limit")
        require(result["reasons"] == ["DATA_UNAVAILABLE"], f"Wrong exit after a warm-up: {result}")
    finally:
        desk.close()

    stamp = datetime(2026, 11, 4, 14, 0, tzinfo=UTC)
    event = {"event_id": "fixture", "symbol": "AAPL", "source_id": "fixture", "actual_eps": 2.0, "consensus_eps": 1.0,
             "actual_basis": "eps", "consensus_basis": "eps", "actual_period": "Q3", "consensus_period": "Q3",
             "actual_currency": "USD", "consensus_currency": "USD", "price_currency": "USD",
             "reference_price": 90.0, "post_price": 95.0, "bid": 95.0, "ask": 95.01}
    event |= {name: (stamp + timedelta(minutes=offset)).isoformat() for name, offset in (
        ("consensus_available_at", -90), ("reference_at", -60), ("reference_available_at", -59), ("announced_at", 0),
        ("actual_available_at", 1), ("post_at", 2), ("post_available_at", 3), ("quote_at", 4), ("quote_available_at", 4))}
    desk = _EngineFixture(directory / "stock", clock, symbols=("TQQQ", "SQQQ", "AAPL"), events=(event,))
    try:
        desk.trend(0)
        desk.trend(.001, "AAPL")
        await desk.cycle("RESPONSE_RECORDED", "The qualified stock was not bought")
        # A fund beside a stock keeps its share whatever the size of the move, also below the threshold and with a lowered setting.
        request = (await desk.source.snapshot())["request"]
        share = 0.0
        for confidence in (1.0, .6, 0.0):
            market = request["market"] | {"regime": "bull", "confidence": confidence}
            held = [{"symbol": "TQQQ", "market_value": share, "opened_at": clock[0].isoformat(), "thesis_valid": True}]
            targets = plan(request | {"capital_usd": 1000.0, "market": market, "holdings": held,
                                      "policy": asdict(replace(desk.engine.policy, min_regime_confidence=.2))})["targets_usd"]
            require(targets == {"AAPL": 200.0, "TQQQ": 200.0}, f"A fund and a stock that both fit took from each other: {targets}")
            share = targets["TQQQ"]
        # Holdings keep what they have within the limits, and stay until their rise is gone. Others are bought with what is left.
        base, risk = request["earnings"]["events"][0], request["stock_risk"][0]
        strong = {"market": request["market"] | {"regime": "bull", "confidence": 1.0}}
        calm = (.03, .03, .03)
        old = {name: (datetime.fromisoformat(base[name]) - timedelta(days=11)).isoformat() for name in (
            "announced_at", "reference_at", "reference_available_at", "consensus_available_at")}
        for rises, volatilities, held, orders, fund, change in (
                ((500, 500, 500), (.0300, .0302, .0301), {"A": 200, "B": 200}, {}, 200, {}),
                ((500, 500, 500), (.095, .03, .095), {"A": 140}, {"B": 200}, 200, {}),
                ((500, 0, 0), (.095, .03, .03), {"A": 100}, {}, 200, {}),
                ((500, 500, 500), calm, {"A": 150, "B": 150, "C": 100}, {}, 200, {}),
                ((500, 500, 500), calm, {"A": 200, "B": 190, "C": 100}, {"C": -90}, 200, {}),
                ((500, 500, 0), calm, {"A": 206}, {"B": 194}, 200, {}),  # A little over its limit, so less is left.
                ((500, 500, 0), calm, {"A": 206, "B": 206}, {}, 196, {}),
                ((4, 500, 4), calm, {"A": 150, "B": 200}, {}, 200, {}),
                ((4, 0, 0), calm, {"A": 250}, {"A": -50}, 200, {}),
                ((11, 500, 0), calm, {"A": 200, "B": 200}, {}, 200, {}),
                ((0, 500, 4), calm, {"A": 150, "B": 200}, {"A": -150}, 200, {}),
                ((500, 0, 0), calm, {"A": 200}, {"A": -200}, 200, {"actual_eps": 1.0}),  # The provider corrected the result.
                ((500, 0, 0), calm, {"A": 200}, {"A": -200}, 200, old),
                ((4, 500, 0), calm, {"A": 100}, {}, 0, {"bid": 94.0, "ask": 96.076})):  # Wide and fading: nothing is added.
            events = [base | {"event_id": name, "symbol": name, "bid": 95 * (1 + rise / 1e4) - .001, "ask": 95 * (1 + rise / 1e4) + .001}
                      for name, rise in zip("ABC", rises, strict=True)]
            events[0] |= change
            asked = request | {
                "capital_usd": 1000.0, "earnings": request["earnings"] | {"events": events},
                "stock_risk": [risk | {"symbol": name, "daily_volatility": value} for name, value in zip("ABC", volatilities, strict=True)],
                "holdings": [{"symbol": name, "market_value": float(value), "opened_at": clock[0].isoformat(), "thesis_valid": True}
                             for name, value in held.items()]}
            alone, beside = plan(asked), plan(asked | strong)
            for planned, expected in ((alone, orders), (beside, orders | ({"TQQQ": fund} if fund else {}))):
                found = {row["symbol"]: round(row["delta_usd"], 2) for row in planned["rebalance_reviews"] if row["review_rebalance"]}
                require(found == expected and bool(planned["wide_quotes"]) is not bool(fund),
                        f"Holdings of {held} and rises of {rises} bps cause the orders {found}, not {expected}")
        full = [{"symbol": name, "market_value": value, "opened_at": clock[0].isoformat(), "thesis_valid": True}
                for name, value in (("TQQQ", 215.0), ("A", 196.0), ("B", 196.0))]
        events = [base | {"event_id": name, "symbol": name, "bid": 99.999, "ask": 100.001} for name in "AB"]
        planned = plan(asked | strong | {"earnings": request["earnings"] | {"events": events}, "holdings": full})
        require(not any(row["review_rebalance"] for row in planned["rebalance_reviews"]), "A rise of the fund sold part of a stock")
        planned = plan(asked | {"earnings": request["earnings"] | {"events": []}, "holdings": full[1:2]})
        require(planned["rebalance_reviews"][0]["exit_reason"] == "NO_EARNINGS_REPORT", f"A sale got a wrong reason: {planned}")
        desk.broker.lags["AAPL"] = 9
        await desk.cycle("HOLDING_WITHOUT_DATA", "One stale stock quote was treated as a failed thesis")
        desk.broker.lags.clear()
        for prices in ((90.0, 100.01), (99.93, 100.07)):
            desk.broker.prices["AAPL"] = prices
            await desk.cycle("NO_TICKET", "One wide stock quote sold the holding")
        desk.trend(.5, "AAPL")
        await desk.cycle("RESPONSE_RECORDED", "A wide quote kept a stock that had become too volatile")
        desk.broker.prices["AAPL"] = (99.99, 100.01)
        desk.trend(.001, "AAPL")
        desk.advance(seconds=30)
        await desk.cycle("RESPONSE_RECORDED", "The stock was not bought again")
        desk.earnings.events_for_symbols = lambda _symbols: []
        result = await desk.cycle("RESPONSE_RECORDED", "A withdrawn thesis was held")
        require(result["reasons"] == ["THESIS_INVALID"] and not desk.broker.positions["AAPL"], "Wrong stock exit")
    finally:
        desk.close()

    # A stock that cannot be sold or priced must not hold up the exit of another holding.
    for name, disrupt, ended, status in (
        ("wide", lambda broker: broker.prices.update(AAPL=(99.5, 100.5)), True, "RISK_BLOCKED"),
        ("stale", lambda broker: broker.lags.update(AAPL=60), False, "HOLDING_WITHOUT_DATA"),
        ("halted", lambda broker: broker.halted.add("AAPL"), True, "RISK_BLOCKED"),
        ("locked", lambda broker: broker.locked.add("AAPL"), True, "RISK_BLOCKED"),
        ("warned", lambda broker: broker.warned.add("AAPL"), True, "RISK_BLOCKED"),
        ("unquoted", lambda broker: broker.unquoted.add("AAPL"), False, "WAITING_ON_DATA"),
        ("refused", lambda broker: broker.refused.add("AAPL"), True, None),
        # Neither a slow check that ages the quotes nor the shared order limit may cost an exit its turn forever.
        ("slow", lambda broker: broker.halted.add("AAPL") or setattr(broker, "eligibility_seconds", 5), True, None),
        ("limited", lambda broker: broker.refused.add("AAPL"), True, None),
    ):
        limited = name == "limited"
        desk = _EngineFixture(directory / name, clock, symbols=("TQQQ", "SQQQ", "AAPL"), events=(event,),
                              **({"max_orders_per_minute": 1} if limited else {}))
        broker = desk.broker
        try:
            desk.trend(.006)
            desk.trend(.001, "AAPL")
            broker.warned = {"AAPL"} if name == "warned" else set()  # The next purchase then goes first.
            broker.halted = {"AAPL"} if name == "halted" else set()
            if name == "warned":
                with patch.object(desk.ledger, "orders_since", return_value=90):
                    result = await desk.cycle("RISK_BLOCKED", "A purchase ignored the order rate limit")
                require(result["reasons"] == ["AAPL: The broker's order review returned warnings", "ORDER_RATE_LIMIT"],
                        f"A limit of the account hid a purchase that the broker refused: {result}")
            for _ in range(2):
                await desk.cycle("RESPONSE_RECORDED", "Entry failed")
                broker.warned.clear()
                broker.halted.clear()
                desk.advance(seconds=61 if limited else 30)
            require(set(broker.positions) == {"AAPL", "TQQQ"}, "The two holdings were not bought")
            if name == "unquoted":
                desk.advance(days=1)
            desk.trend(-.006)
            desk.trend(.001, "AAPL")
            disrupt(broker)
            if ended:
                desk.earnings.events_for_symbols = lambda _symbols: []
            if name in {"refused", "limited"}:
                await desk.cycle("RESPONSE_RECORDED", "The exit that the broker refuses was not sent")
            if name == "halted":
                broker.halted.add("TQQQ")
                await desk.cycle("RISK_BLOCKED", "Two halted holdings were not held back")
                broker.halted.remove("TQQQ")  # It goes first now, and the check does not get to the stock.
            if name in {"slow", "limited"}:
                desk.advance(seconds=30)
                await desk.cycle("RISK_BLOCKED", f"A {name} exit was not held back")
                desk.advance(seconds=30)
            await desk.cycle("RESPONSE_RECORDED", f"A {name} stock blocked another exit")
            require((broker.orders[-1].symbol, broker.orders[-1].side) == ("TQQQ", "sell"), "The wrong holding was sold")
            require("TQQQ" not in desk.engine.unsold and (name != "halted" or desk.engine.unsold["AAPL"]), f"What cannot be sold is told as {desk.engine.unsold}")
            if status is None:
                continue
            result = await desk.cycle(status, f"A {name} stock was not reported")
            require(all(reason.startswith("AAPL") for reason in result["reasons"]) and len(broker.orders) == 3,
                    f"The blocked stock was not named: {result}")
            broker.unquoted.clear()
            if name == "unquoted":
                desk.advance(seconds=30)
                await desk.cycle("RESPONSE_RECORDED", "Trading did not continue once the stock had a quote")
        finally:
            desk.close()


async def _engine_unknown_order(directory: Path, clock: list) -> None:
    from dataclasses import replace

    from grande_alpha.broker.base import BrokerError
    from grande_alpha.broker.robinhood_contract import _required_number
    from grande_alpha.domain.order_models import BrokerOrder
    from grande_alpha.execution.equity_execution import EquityOrderIntent
    from grande_alpha.execution.mixed_engine import run_cycles
    from grande_alpha.execution.settling import presence_evidence
    from grande_alpha.execution.worker_ipc import failure_text

    # Stopping during a placement leaves it unknown: the broker may already have it.
    desk = _EngineFixture(directory / "stopped", clock)
    placing = asyncio.Event()

    async def hang(*_args):
        placing.set()
        await asyncio.Event().wait()

    async def unusable():
        _required_number(None, field="TQQQ quote price")

    try:
        try:
            await run_cycles(desk.engine, unusable)
        except BrokerError as error:
            with patch("grande_alpha.execution.worker_ipc.logging.error") as logged:
                require("TQQQ quote price" in failure_text("live session", error), "The reason a session ended was lost")
            require("robinhood_contract.py" in logged.call_args.args[-1], "The log lost the line that failed")
        desk.engine.arm()
        desk.trend(.006)
        desk.broker.place_order = hang
        cycle = asyncio.create_task(desk.cycle("STOPPED", "A stopped placement returned"))
        await asyncio.wait_for(placing.wait(), 5)
        cycle.cancel()
        await asyncio.gather(cycle, return_exceptions=True)
        require([row["state"] for row in desk.ledger.unresolved("FIXTURE-1234")] == ["unknown"],
                "A placement cancelled by Stop was not kept as unknown")
        require("CancelledError" in str(desk.receipts("mixed_failure")[0]), "The failure receipt omitted its cause")
    finally:
        desk.close()

    desk = _EngineFixture(directory / "unknown", clock)
    broker = desk.broker
    control = WorkerControlStore(directory / "unknown" / "grande_alpha.db")
    runtime = BrokerSessionRuntime(directory / "unknown", control=control)
    worker = SessionWorker(control, runtime)
    try:
        desk.trend(.006)
        broker.place_error = BrokerError("Order placement timed out; outcome is unknown")
        await desk.cycle("SETTLING", "A placement timeout ended the session")
        require(desk.engine.last_order["text"] == "buy TQQQ, about $200.00", "The order whose outcome is unknown was not named")
        broker.place_error = None
        pending = desk.ledger.unresolved("FIXTURE-1234")
        require([row["state"] for row in pending] == ["unknown"] and not broker.orders, "An uncertain placement was not kept")
        require(worker.status()["order_unresolved"], "A worker that answers hid an order without a known outcome")
        await desk.stops("An order went out beside one whose fate is unknown")

        ref = pending[0]["ref"]
        approved = {"ref": ref, "phrase": f"RESOLVE {ref}"}

        async def blocked(payload, message):
            try:
                result = await worker.handle("resolve_order", payload)
            except (RuntimeError, ValueError):
                return
            require(result["resolved"] is False and bool(result["reasons"]), message)

        await blocked(approved, "Resolved an order without a reviewed account")
        control.review(account="FIXTURE-1234", scope_digest="fixture", candidate_path="fixture", authorization_path="fixture",
                       earnings_database="fixture", poll_seconds=5)
        listed = (await worker.handle("resolve_order", {}))["unresolved"]
        require([(row["ref"], row["state"], row["symbol"], row["side"]) for row in listed] == [(ref, "unknown", "TQQQ", "buy")],
                "Unresolved orders were not listed")
        await blocked(approved, "Resolved an order without a broker connection")
        runtime.broker = broker
        await blocked({**approved, "phrase": "RESOLVE"}, "Resolved an order without the exact phrase")
        await blocked({**approved, "order_id": "maybe"}, "Took an order over without the exact phrase")
        await blocked(approved, "Resolved an order the broker may not list yet")
        desk.advance(minutes=5)
        running = control.start("fixture", expected_generation=control.current().generation)
        await blocked(approved, "Resolved an order while trading was running")
        control.stop(expected_generation=running.generation)
        candidate = BrokerOrder("maybe", "TQQQ", "buy", "rejected", None, 200.0, None, clock[0] - timedelta(minutes=5), {}, (), 0.0)
        for orders in ([candidate], [replace(candidate, created_at=None)],
                       [replace(candidate, state="queued", created_at=clock[0] - timedelta(days=1))],
                       [replace(candidate, created_at=clock[0] - timedelta(minutes=7))],
                       [replace(candidate, symbol="SQQQ", raw={"ref_id": ref})]):
            broker.orders = orders
            await blocked(approved, "Resolved an order the broker may hold")
        # After a day the holdings decide about a finished order without our reference.
        ticket = runtime.unresolved_orders(control.current())[0]
        clock[0] += timedelta(days=1)
        for state, held, clear in (("filled", {}, True), ("filled", {"TQQQ": 2.5}, False), ("queued", {}, False)):
            evidence = presence_evidence(ticket, [replace(candidate, state=state)], [
                SimpleNamespace(symbol=symbol, quantity=quantity) for symbol, quantity in held.items()], desk.ledger, "FIXTURE-1234")
            require((not evidence) is clear, f"A {state} order a day old with {held} held was judged wrongly: {evidence}")
        clock[0] -= timedelta(days=1)
        broker.orders = [replace(candidate, side="sell"), replace(candidate, created_at=clock[0] - timedelta(days=1), order_id="old")]
        broker.reported = {"TQQQ": 2.5}
        await blocked(approved, "Resolved an order despite unexplained holdings")
        broker.reported = {"SGOV": 7.0}  # The owner's Treasury-bill fund is no sign of an order.
        require(len(desk.ledger.unresolved("FIXTURE-1234")) == 1, "A refusal changed the durable record")
        used = desk.ledger.daily_usage("FIXTURE-1234", "2026-11-04")
        await blocked({"ref": ref, "phrase": f"TAKE {ref}", "order_id": "maybe"}, "Took an order over that does not fit")
        result = await worker.handle("resolve_order", {"ref": ref})
        require(result == {"resolved": False, "ref": ref, "reasons": [], "offer": None}, f"A look at an order decided something: {result}")
        result = await worker.handle("resolve_order", approved)
        require(result["resolved"] is True and not desk.ledger.unresolved("FIXTURE-1234"), f"Resolution failed: {result}")
        require(used["orders"] == 1 and desk.ledger.daily_usage("FIXTURE-1234", "2026-11-04") == used,
                "A resolved order no longer counts toward daily limits")
        broker.reported = None
        require(len(desk.receipts("mixed_order_resolved")) == 1, "Resolution was not audited")
        await blocked(approved, "Resolved an order twice")
        broker.orders = []
        desk.engine.arm()
        desk.trend(.006)
        broker.behind = timedelta(minutes=2)
        await desk.cycle("RESPONSE_RECORDED", "A resolved order, or a computer clock ahead of the broker, blocked trading")
        await desk.cycle("NO_TICKET", "An order with our reference was not reconciled")
        require(len(desk.receipts("mixed_clock_skew")) == 1, "The clock difference was not reported exactly once")
        # A restart releases a ticket that never went out. One that may have gone out bars every order until it is settled.
        for sent in (False, True):
            ticket = EquityOrderIntent(f"00000000-0000-4000-8000-00000000000{sent:d}", "TQQQ", "buy", "fixture",
                                       dollar_amount=10.0, created_at=clock[0])
            desk.ledger.reserve("FIXTURE-1234", "fixture", ticket)
            if sent:
                desk.ledger.mark_submitting(ticket.ref_id, submitted_at=clock[0], notional=10.0)
            desk.engine.stop()
            desk.engine.arm()
            require(bool(desk.ledger.unresolved("FIXTURE-1234")) is sent,
                    f"A restart {'released a ticket that may be at the broker' if sent else 'kept a ticket that was never sent'}")
        desk.trend(-.006)
        await desk.stops("An order went out beside one that may be at the broker")
    finally:
        await runtime.close()
        control.close()
        desk.close()


async def _engine_interruptions(directory: Path, clock: list) -> None:
    """Unusable quotes, a corrected clock, sleep and an ended runner must neither mislead nor end a session needlessly."""
    import sqlite3

    from grande_alpha.domain.account_models import Portfolio
    from grande_alpha.execution.candidate_profile import example_candidate, validate_candidate
    from grande_alpha.execution.equity_ledger import ExecutionLeaseBusy
    from grande_alpha.execution.mixed_engine import mixed_candidate_digest, run_cycles
    from grande_alpha.strategy.registry import strategy_profile

    # A quote too wide or too old to trade on is no loss; the same price on a usable quote is.
    for name, prices, lag, after in (("wide", (74.0, 86.0), .02, "RESPONSE_RECORDED"), ("old", (74.0, 74.02), 600, "RESPONSE_RECORDED"),
                                     ("loss", (74.0, 74.02), .02, "RISK_BLOCKED")):
        desk = _EngineFixture(directory / f"mark-{name}", clock, max_order_usd=100.0, max_daily_loss_usd=5.0)
        try:
            desk.trend(.006)
            await desk.cycle("RESPONSE_RECORDED", "Entry failed")
            desk.advance(seconds=30)
            usable, desk.broker.prices["TQQQ"], desk.broker.lags["TQQQ"] = desk.broker.prices["TQQQ"], prices, lag
            blocked = await desk.cycle("RISK_BLOCKED", "A buy ignored an unusable or losing quote")
            require(("DAILY_LOSS_STOP" in str(blocked["reasons"])) is (name == "loss"), f"A {name} quote was named wrongly: {blocked}")
            desk.broker.prices["TQQQ"], desk.broker.lags["TQQQ"] = usable, .02
            await desk.cycle(after, f"The daily loss stop misread a {name} quote")
            if name == "loss":  # The stop of the day outlives a cleared pause, and an open pause outlives the day. Both outlive the process.
                desk.start(continues=True)
                desk.trend(.006)
                await desk.cycle("RISK_BLOCKED", "A continued session bought again after the loss stop")
                desk.audit.acknowledge_loss_recovery("FIXTURE-1234", observed_at=clock[0])
                await desk.cycle("RISK_BLOCKED", "Clearing the pause ended the stop of the same day")
                with desk.audit.transaction() as db:
                    db.execute("UPDATE loss_recovery SET cleared_at=NULL")
                desk.advance(days=1)
                desk.trend(.006)
                await desk.cycle("RISK_BLOCKED", "The pause after a loss stop ended with its day")
                desk.start(continues=True)
                desk.trend(.006)
                await desk.cycle("RISK_BLOCKED", "A continued session cleared the pause after a loss stop")
                desk.audit.acknowledge_loss_recovery("FIXTURE-1234", observed_at=clock[0])
                await desk.cycle("RESPONSE_RECORDED", "Buying stayed off after the pause was cleared")
        finally:
            desk.close()

    desk = _EngineFixture(directory / "interrupted", clock)
    try:
        desk.trend(.006)
        await desk.cycle("RESPONSE_RECORDED", "Entry failed")
        desk.advance(seconds=1)
        snapshot = await desk.source.snapshot()
        clock[0] -= timedelta(seconds=2)
        result = await desk.engine.cycle(snapshot["request"], snapshot["theses"])
        require(result["status"] == "WAITING_ON_DATA", f"Correcting a fast clock was not waited out: {result}")

        def sleep(result):  # The clock moves on without the heartbeat that keeps the account lease.
            statuses.append(result["status"])
            clock[0] += timedelta(seconds=35)
            if len(statuses) == 3:
                desk.ledger.acquire_lease("FIXTURE-1234", "another engine", now=clock[0])
                statuses.append("taken over")

        statuses = []
        desk.advance(seconds=9)
        try:
            await run_cycles(desk.engine, desk.source.snapshot, poll_seconds=.05, max_cycles=9, cycle_reporter=sleep)
        except ExecutionLeaseBusy:
            pass
        require(len(statuses) == 4 and len(desk.broker.orders) == 1, f"Sleep ended a session or shared its account: {statuses}")
    finally:
        desk.close()

    # Clearing old quotes must not fail on a damaged page, which would leave every holding unmanaged.
    desk = _EngineFixture(directory / "damaged", clock)
    with desk.source.db as quotes:
        quotes.executemany("INSERT INTO quote_samples VALUES('QQQ',?,1,1)", [(f"2026-01-01T{row:04}",) for row in range(900)])
    desk.close()
    path = directory / "damaged" / "market.db"
    path.write_bytes(path.read_bytes()[:-4096] + bytes(4096))
    type(desk.source)(path, None, None, None, None, None).close()

    async def no_total(_account):
        return Portfolio(0.0, 0.0, 0.0)

    # The broker's total can be missing, or trail the quotes. Neither may end a session or sell a holding by itself.
    desk = _EngineFixture(directory / "total", clock)
    try:
        desk.trend(.006)
        await desk.cycle("RESPONSE_RECORDED", "Entry failed")
        desk.broker.cash, get_portfolio, desk.broker.get_portfolio = 0.0, desk.broker.get_portfolio, no_total
        await desk.cycle("BELOW_MINIMUM", "An account without a total was traded")
        desk.broker.get_portfolio = get_portfolio
        desk.trend(-.006)
        await desk.cycle("RESPONSE_RECORDED", "Without spare cash a due exit was not sent")
    finally:
        desk.close()

    # Like a restart, waking after 100 minutes keeps the holding while price history is collected again.
    # The same goes for sleep during a read, but an order that was being sent stays unknown.
    desk = _EngineFixture(directory / "slept", clock, max_quote_age_seconds=60.0)
    broker, statuses = desk.broker, []
    get_orders = broker.get_orders

    async def read_asleep(account):
        broker.get_orders = get_orders
        clock[0] += timedelta(minutes=100)
        return await get_orders(account)

    async def review_asleep(*args, **options):
        clock[0] += timedelta(seconds=40)
        return await broker.eligibility(*args, **options)

    async def send_asleep(*_args):
        clock[0] += timedelta(minutes=100)
        await asyncio.Event().wait()

    def close_lid(result):
        statuses.append(result["status"])
        if len(statuses) == 1:
            clock[0] += timedelta(minutes=100)
        elif len(statuses) == 2:
            broker.get_orders = read_asleep

    try:
        desk.trend(.006)
        await desk.cycle("RESPONSE_RECORDED", "Entry failed")
        await run_cycles(desk.engine, desk.source.snapshot, poll_seconds=.05, max_cycles=4, cycle_reporter=close_lid)
        require(statuses[1:] == ["HOLDING_WITHOUT_DATA", "WAITING_ON_DATA", "HOLDING_WITHOUT_DATA"] and len(broker.orders) == 1,
                f"Time asleep sold a holding: {statuses}")
        desk.engine.arm()
        desk.trend(-.006)
        desk.engine.eligibility = review_asleep
        result = await desk.cycle("WAITING_ON_DATA", "A check interrupted by sleep sent an order")
        require("slept" in result["reasons"][0] and len(broker.orders) == 1, f"Wrong reason after sleep: {result}")
        desk.engine.eligibility = broker.eligibility
        broker.place_order = send_asleep
        await asyncio.wait_for(asyncio.gather(desk.cycle("STOPPED", "An order outlived sleep"), return_exceptions=True), 5)
        require([row["state"] for row in desk.ledger.unresolved("FIXTURE-1234")] == ["unknown"],
                "An order interrupted by sleep was not kept as unknown")
    finally:
        desk.close()

    control = WorkerControlStore(directory / "runner.db")
    # A check that hangs while the owner presses STOP can end with an error, and is no session that ended by itself.
    ending, ends = asyncio.Event(), [asyncio.CancelledError(), asyncio.CancelledError(), ValueError("fixture")]

    async def run(_state, *, recover):
        await ending.wait()
        raise ends.pop()

    async def nothing():
        return None

    worker = SessionWorker(control, SimpleNamespace(run=run, stop_research=nothing, close=nothing, last_cycle={"status": "RISK_BLOCKED"}))
    try:
        fields = dict.fromkeys(("account", "scope_digest", "candidate_path", "authorization_path", "earnings_database"), "x")
        for user_stops, phase in ((True, "Stopped"), (True, "Stopped"), (False, "Error")):
            control.review(**fields, poll_seconds=5)
            worker._launch(control.start("x"), recover=False)
            require(not worker.status()["last_cycle"], "A new session showed the last check of an earlier one")
            await asyncio.sleep(0)
            if user_stops:
                control.stop()
            ending.set()
            with patch.object(control, "stop", side_effect=control.stop if user_stops else sqlite3.OperationalError("disk full")):
                await asyncio.wait([worker._task])
                await asyncio.sleep(0)
            require(worker.status()["phase"] == phase and bool(worker.status()["error"]) is not user_stops
                    and not worker.status()["running"], f"The end of a session was misreported: {worker.status()}")
            ending.clear()
        worker._finished(worker._task, control.current().generation)
        require(not worker.status()["running"] and "during a check" in worker.status()["error"],
                f"A session that ended by itself gave no reason: {worker.status()}")

        async def one_check(running, _source, *, poll_seconds, cycle_reporter):
            running.spare_cash = 850.0  # Known only from the first check on.
            for status, waits in (("WAITING_FOR_YES", True), ("READ_UNAVAILABLE", True), ("SETTLING", False), ("READ_UNAVAILABLE", False)):
                cycle_reporter({"status": status})
                require(runtime.last_cycle["wants_yes"] is waits, "A check that could not read ended the wait for the owner's yes")
            for status, order, unread in (("READ_UNAVAILABLE", None, True), ("RESPONSE_RECORDED", "sell TQQQ, about $9.91", False),
                                          ("READ_UNAVAILABLE", None, True), ("NO_TICKET", None, False)):
                running.last_order = order or running.last_order
                cycle_reporter({"status": status})
                last = runtime.last_cycle
                require(bool(last["unread_since"]) is unread and last["holdings"] == {"TQQQ": 1.5}
                        and last["order"] == running.last_order, f"The last check was recorded wrongly: {last}")
            require("sell TQQQ" in last["order"], "The last order was gone before a desktop could show it")
            require(last["failed"] == {"count": 3, "said": "Not now"}, "The status hides that Robinhood takes no orders")
            began = clock[0].isoformat()
            for _ in range(2):
                cycle_reporter({"status": "READ_UNAVAILABLE"})
                clock[0] += timedelta(minutes=6)
            require(runtime.last_cycle["unread_since"] == began, "An outage was dated from its latest failure")
            clock[0] += timedelta(days=1)
            cycle_reporter({"status": "READ_UNAVAILABLE"})
            require(runtime.last_cycle["unread_since"] == clock[0].isoformat(), "One failed check in the morning counted the night as an outage")
            running.last_order = "buy TQQQ, still unanswered"  # STOP came before Robinhood's reply, so no check reports it.

        runtime = BrokerSessionRuntime(directory, control=control)
        draft = before_the_night(example_candidate())
        draft["scope"].update(account_number="FIXTURE-1234", allowed_symbols=["TQQQ"],
                              starts_at=clock[0].isoformat(), expires_at=None)
        draft["strategy"] = strategy_profile("opening_breakout", breakout_buffer_bps=4).as_dict()
        candidate = directory / "runner.json"
        candidate.write_text(json.dumps(draft), encoding="utf-8")
        digest = mixed_candidate_digest(*validate_candidate(draft))
        control.review(account="FIXTURE-1234", candidate_path=str(candidate), scope_digest=digest, poll_seconds=5,
                       authorization_path=str(directory / "unused.json"), earnings_database=str(directory / "unused.db"))
        engine, service = SimpleNamespace(spare_cash=None, last_order=None, order_told=lambda: engine.last_order, failures=lambda: {"count": 3}, said="Not now", arm=lambda: None,
                                          authorization_gate=None, watch=SimpleNamespace(strays={}), night=False), MagicMock()
        with patch.multiple("grande_alpha.execution.session_runtime", run_cycles=one_check, LiveDataService=service,
                            EquityLedger=MagicMock(return_value=SimpleNamespace(inventory=lambda _account: {"TQQQ": 1.5}, close=lambda: None,
                                                                                blind_minutes=lambda _account: {"TQQQ": 12})),
                            EarningsObservationStore=MagicMock(), load_api_key=MagicMock(side_effect=RuntimeError),
                            build_production_engine=lambda *_args, **_options: engine), \
             patch.multiple(runtime, connect=AsyncMock(), permit=MagicMock(), _verify_live_account=AsyncMock()):
            await runtime.run(control.current(), recover=False)
        require(service.call_args.kwargs["blind_minutes"]() == {"TQQQ": 12}, "A session cannot say when it will sell a fund without a signal")
        require(isinstance(engine.authorization_gate, WorkerPermission), "A session does not look at the record of STOP")
        require(runtime.last_cycle["spare_cash"] == 850, "The worker did not report the cash that the limits leave idle")
        require("unanswered" in runtime.last_cycle["order"], "An order that was on its way when the session ended was not named")
    finally:
        await worker.close()
        control.close()


@contextlib.contextmanager
def set_clock(clock: list):
    """One synthetic time for every module that asks for it."""
    with contextlib.ExitStack() as patches:
        for name in ("broker.robinhood_mcp", "data.live_data", "execution.mixed_engine", "execution.order_watch",
                     "execution.session_runtime", "execution.settling", "persistence.store"):
            patches.enter_context(patch(f"grande_alpha.{name}.utc_now", new=lambda: clock[0]))
        yield patches


def _engine_limits() -> None:
    """The last gate before an order, whatever the plan asked for: at its exact limits a purchase passes, and beyond each one it does not."""
    from dataclasses import replace

    from grande_alpha.domain.account_models import Account, Portfolio, Position
    from grande_alpha.domain.market_models import Quote
    from grande_alpha.execution.equity_execution import EquityOrderIntent, EquityScope, assess_ticket

    noon, soon, fresh = datetime(2026, 11, 4, 17, tzinfo=UTC), timedelta(milliseconds=1), timedelta(seconds=8)
    opens, closes, long_ago = noon - timedelta(hours=2, minutes=30), noon + timedelta(hours=4), fresh + soon
    account, held = Account("TEST-1", "", "cash", True, "active"), Position("TQQQ", 2.0, 1.0)
    scope = EquityScope("TEST-1", ("TQQQ", "SQQQ"), opens - timedelta(hours=1), noon + timedelta(days=9), max_order_usd=100.0, max_exposure_usd=300.0,
                        max_daily_notional_usd=250.0, max_daily_loss_usd=50.0, max_orders=5, max_quote_age_seconds=8.0, max_spread_bps=2.1)
    buy = EquityOrderIntent("00000000-0000-4000-8000-000000000000", "TQQQ", "buy", "fixture", dollar_amount=100.0)
    sell = replace(buy, side="sell", dollar_amount=None, quantity=1.0)

    def refused(ticket=buy, at=noon, age=timedelta(0), bid=99.98, limits=scope, **changes) -> list[str]:
        quotes = {symbol: Quote(symbol, bid, 100.0, bid, at - age, at - age, at - age) for symbol in ("TQQQ", "SQQQ", "AAPL")}
        return assess_ticket(replace(ticket, created_at=changes.pop("created_at", at)), limits, **{
            "account": account, "portfolio": Portfolio(1000.0, 100.0, 100.0), "positions": [held], "quotes": quotes, "now": at, "reconciled_at": at,
            "tradable": True, "fractional": True, "daily_notional": 150.0, "daily_orders": 4, "orders_last_minute": 1,
            "daily_loss_latched": False} | changes)["reasons"]

    for reason, *cases in (
            ("", {"limits": replace(scope, starts_at=noon)}, {"at": opens}, {"at": closes - soon},
             {"age": fresh, "created_at": noon - fresh, "reconciled_at": noon - fresh},
             # A sale passes when buying is over for the day.
             {"ticket": sell, "daily_notional": 250.0, "daily_orders": 5, "daily_loss_latched": True, "portfolio": Portfolio(200.0, 0.0, 0.0)}),
            ("SCOPE_EXPIRED_OR_NOT_STARTED", {"limits": replace(scope, starts_at=noon + soon)},
             {"limits": replace(scope, starts_at=noon - soon, expires_at=noon)}),
            ("TICKET_NOT_FRESH", {"created_at": noon - long_ago}), ("ACCOUNT_NOT_FRESH", {"reconciled_at": noon - long_ago}),
            ("ACCOUNT_OR_CURRENCY_MISMATCH", *({"account": replace(account, **{name: value})} for name, value in (
                ("account_number", "TEST-2"), ("agentic_allowed", False), ("state", "closed"), ("account_type", "margin"))),
             {"portfolio": Portfolio(1000.0, 100.0, 100.0, "EUR")}),
            ("SYMBOL_OUTSIDE_SCOPE", {"ticket": sell, "limits": replace(scope, allowed_symbols=("SQQQ",))}),
            ("REGULAR_SESSION_CLOSED", {"at": opens - soon}, {"at": closes}, {"at": datetime(2026, 11, 7, 17, tzinfo=UTC)}),
            ("INSTRUMENT_NOT_TRADABLE", {"tradable": False}), ("FRACTIONAL_ELIGIBILITY_MISSING", {"fractional": False}),
            ("QUOTE_NOT_EXECUTABLE", {"age": long_ago}, {"age": -soon}, {"bid": 99.97}),
            ("ORDER_OR_DAILY_CAP", {"limits": replace(scope, max_order_usd=99.99)}, {"daily_notional": 150.01}, {"daily_orders": 5}),
            ("ORDER_RATE_LIMIT", {"orders_last_minute": 2}, {"ticket": sell, "orders_last_minute": 2}),
            ("DAILY_LOSS_STOP", {"daily_loss_latched": True}), ("PORTFOLIO_EXPOSURE_CAP", {"limits": replace(scope, max_exposure_usd=299.99)}),
            ("INSUFFICIENT_SETTLED_BUYING_POWER", {"portfolio": Portfolio(1000.0, 99.99, 100.0)}, {"portfolio": Portfolio(1000.0, 100.0, 99.99)}),
            ("UNMANAGED_INVENTORY", {"positions": [Position("AAPL", .1, .1)]}),
            ("OPPOSING_LEVERAGED_POSITION", {"positions": [Position("SQQQ", 1.0, 1.0)]}),
            ("SELL_NOT_BACKED_BY_INVENTORY", {"ticket": replace(sell, quantity=1.000001), "limits": replace(scope, max_order_usd=200.0)},
             {"ticket": sell, "positions": []})):
        for changes in cases:
            found = refused(**changes)
            require(set(found) == ({reason} if reason else set()), f"With {changes} an order was judged {found} instead of {reason or 'allowed'}")


async def check_engine(directory: Path) -> None:
    _engine_limits()
    clock = [datetime(2026, 11, 4, 16, 0, tzinfo=UTC)]

    async def immediate(_seconds):
        return None

    with set_clock(clock) as patches:
        patches.enter_context(patch("grande_alpha.execution.read_retry.asyncio", new=SimpleNamespace(sleep=immediate)))
        for scenario in (_engine_guards, _engine_position, _engine_open_order, _engine_reads, _engine_missing_data, _engine_unknown_order,
                         _engine_interruptions):
            await scenario(directory, clock)
