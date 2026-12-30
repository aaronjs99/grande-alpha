"""Mixed-strategy dispatch, closed by default without an exact user permit.

The foreground CLI activates this engine through separate authorization, broker,
data, and risk checks. Source availability does not imply provider acceptance.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import itertools
import json
import math
import uuid
from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime, timedelta
from decimal import ROUND_DOWN, Decimal

from grande_alpha.broker.base import PlacementUnanswered, TicketRefused, order_is_terminal
from grande_alpha.data.earnings import _number, _time
from grande_alpha.domain.clock import utc_now
from grande_alpha.domain.market_calendar import regular_session_times
from grande_alpha.domain.policy import EASTERN
from grande_alpha.execution.check_words import why_failed
from grande_alpha.execution.equity_execution import (
    EquityOrderIntent,
    EquityScope,
    assess_ticket,
    quote_executable,
    without_cash_funds,
)
from grande_alpha.execution.read_retry import is_transient_read_error, read_with_backoff
from grande_alpha.execution.settling import HINT, UNCLEAR_FOR, Settling
from grande_alpha.strategy.mixed_portfolio import (
    ETFS,
    RESIDUE_USD,
    AllocationPolicy,
    blind_hold_limit,
    plan,
    regular_session_seconds,
    symbols_without_data,
)
from grande_alpha.strategy.registry import DEFAULT_LIVE_STRATEGY, StrategyProfile, parse_strategy

# No exit can run while an order is open, so a slow one is reported once.
OPEN_ORDER_WARNING = timedelta(minutes=5)
# Broker positions and the account total may trail a fill, and the order list an order's state, for this long.
POSITION_LAG_GRACE = timedelta(seconds=30)
# These concern one purchase only, so the next one may still go.
OWN_BUY_BLOCKS = {"ALLOCATION_ENVELOPE", "QUOTE_NOT_EXECUTABLE", "INSTRUMENT_NOT_TRADABLE", "FRACTIONAL_ELIGIBILITY_MISSING"}
SETTLE_SECONDS = 15.0  # The longest pause between two looks for an order without an answer: a due sale may wait for it.


# Raise this when the live rule changes: an approval holds only for the rule it was given for.
RULE_VERSION = 4


def mixed_candidate_digest(scope: EquityScope, policy: AllocationPolicy, earnings_thresholds: dict,
                           strategy: StrategyProfile = DEFAULT_LIVE_STRATEGY) -> str:
    """Canonical identity shared by offline checks and the live engine."""
    scope.validate()
    policy.validate()
    raw = json.dumps(
        {"rule": RULE_VERSION, "scope": asdict(scope), "policy": asdict(policy),
         "earnings_thresholds": earnings_thresholds, "strategy": strategy.as_dict()},
        sort_keys=True, default=str, allow_nan=False,
    )
    return hashlib.sha256(raw.encode()).hexdigest()


class _NotSent(Exception):
    """An expected outcome in which this cycle sends nothing and the session keeps polling."""

    def __init__(self, status: str, *reasons: str) -> None:
        super().__init__(status)
        self.result = {"status": status, "submitted": False, "reasons": list(reasons)}


def _without_quote(positions, quotes) -> list[str]:
    """Held symbols that cannot be valued now. They bar every buy, but not another holding's exit."""
    return sorted(position.symbol for position in positions if position.symbol not in quotes)


def _closed_gate(_):
    raise RuntimeError("Mixed-strategy authorization is not configured")


async def run_cycles(
    engine, source, *, poll_seconds: float = 5, max_cycles: int | None = None,
    cycle_reporter: Callable[[dict], None] | None = None,
):
    """Drive an already-armed engine from current broker and stored earnings observations.

    Never renews authority, reconnects/retries broker writes, or installs a scheduler.
    The optional local reporter receives completed cycle results for status display only.
    """
    _number(poll_seconds, "poll_seconds", positive=True)
    if max_cycles is not None and (type(max_cycles) is not int or max_cycles <= 0):
        raise ValueError("max_cycles must be a positive integer")
    count, settling = 0, False

    async def idle(seconds=poll_seconds):
        loop = asyncio.get_running_loop()
        until = loop.time() + seconds
        renewal = loop.time()
        while loop.time() < until:
            engine._check()
            if loop.time() >= renewal:
                engine.heartbeat()
                renewal = loop.time() + 5
            await asyncio.sleep(min(.1, max(0, until-loop.time())))

    try:
        while True:
            engine.heartbeat()
            # First and at any hour: nothing may be sent beside an order whose fate is unknown, and it can still fill.
            while (looked := await engine.settle()) is not None:
                settling = True
                if cycle_reporter is not None:
                    cycle_reporter(looked | {"unsold": engine.unsold})
                await idle(min(poll_seconds, SETTLE_SECONDS))
            now = utc_now().astimezone(EASTERN)
            session = regular_session_times(now.date())
            if session is None or not session[0] <= now.time().replace(tzinfo=None) < session[1]:
                # Standing authorization is valid independently of exchange hours.
                # Keep the process and lease alive, but do not request a strategy
                # snapshot or construct an order while this v1 route is closed.
                if settling and cycle_reporter is not None:  # No check follows soon that would tell what the look has found.
                    still = engine.ledger.unresolved(engine.scope.account_number)
                    cycle_reporter({"status": "WAITING_ON_ORDER" if still else "SETTLED", "submitted": False, "unsold": engine.unsold})
                settling = False
                await idle()
                continue
            source_task = asyncio.create_task(source())
            try:
                async with asyncio.timeout(30):
                    while not source_task.done():
                        await asyncio.sleep(.1)
                        engine.heartbeat()
                    snapshot = await source_task
            except BaseException as exc:
                source_task.cancel()
                # Awaiting the failed task again would discard the lines that raised its error.
                await asyncio.gather(source_task, return_exceptions=True)
                if not is_transient_read_error(exc):
                    raise
                engine.audit.receipt("mixed_data_wait", "Read-only market data unavailable; no order submitted",
                                     {}, "warning")
                if cycle_reporter is not None:
                    cycle_reporter({"status": "READ_UNAVAILABLE", "submitted": False})
                await idle()
                continue
            engine._check()
            result = await engine.cycle(snapshot["request"], snapshot["theses"])
            if cycle_reporter is not None:
                cycle_reporter(result | {"unsold": engine.unsold})
            settling = result["status"] == "SETTLING"
            count += 1
            if max_cycles is not None and count >= max_cycles:
                return count
            # Observe revocation while idle too, without launching another process.
            await idle(min(poll_seconds, SETTLE_SECONDS) if settling else poll_seconds)
    finally:
        engine.shutdown()


class MixedExecutionEngine:
    def __init__(self, broker, ledger, audit, scope: EquityScope, policy: AllocationPolicy,
                 earnings_thresholds: dict, *, eligibility, authorization_gate=_closed_gate,
                 research_verifier=None, strategy: StrategyProfile = DEFAULT_LIVE_STRATEGY):
        scope.validate()
        policy.validate()
        self.broker, self.ledger, self.audit = broker, ledger, audit
        self.scope, self.policy = scope, policy
        self.thresholds = copy.deepcopy(earnings_thresholds)
        self.strategy = strategy
        self.eligibility = eligibility
        self.authorization_gate = authorization_gate
        self.research_verifier = research_verifier
        self.authority_id = None
        self._lease_owner = None
        self._lease_lapses = 0
        self._lock = asyncio.Lock()
        self._digest = self.digest()
        self._data_checked_at: dict[str, datetime] = {}
        self._reported_open: set[str] = set()
        self._exit_turns: dict[str, int] = {}  # The turn each exit last used; the lowest goes first.
        self._next_turn = itertools.count(1)
        self.spare_cash: float | None = None
        self.unsold: dict[str, str] = {}  # What is held and could not be sold at the last check, and why. Only the status reads it.
        self.last_order: dict[str, str] | None = None
        self._unlisted: datetime | None = None  # Since when Robinhood's list has lacked the present state of an order that it had taken.
        self._settling = Settling(broker, ledger, audit, scope.account_number)
        self.said = ""  # Robinhood's own words on the last order that it did not take. Only the status of this device reads them.

    def digest(self):
        return mixed_candidate_digest(self.scope, self.policy, self.thresholds, self.strategy)

    def arm(self):
        """Require an exact user permit before acquiring the durable process lease."""
        if self.authority_id is not None:
            raise RuntimeError("Revoke the existing session before rearming")
        if self.authorization_gate(self._digest) is not True:
            raise RuntimeError("Authorization did not approve the exact scope")
        if not self._scope_current():
            raise RuntimeError("The approved time window has ended; review and start a setup that expires later")
        authority_id = str(uuid.uuid4())
        lease_owner = str(uuid.uuid4())
        self.ledger.acquire_lease(self.scope.account_number, lease_owner, now=utc_now())
        try:
            self._prepare_session()
            self.audit.register_standing(authority_id, self._digest)
            self.audit.receipt("mixed_authority", "Mixed-engine session armed",
                               {"scope_digest": self._digest, "authority_id": authority_id}, "warning")
        except BaseException:
            self.ledger.release_lease(self.scope.account_number, lease_owner)
            self.audit.stop_standing(authority_id)
            raise
        self.authority_id, self._lease_owner = authority_id, lease_owner

    def recover(self, authority_id: str) -> None:
        """Recover an unexpired, unchanged durable grant after process restart."""
        if self.authority_id is not None or not isinstance(authority_id, str) or not authority_id.strip():
            raise RuntimeError("Recovery requires one inactive engine and an exact authority ID")
        if self.authorization_gate(self._digest) is not True:
            raise RuntimeError("Authorization did not approve the exact recovered scope")
        if not self._scope_current():
            raise RuntimeError("Recovered mixed scope has expired")
        if not self.audit.standing_active(authority_id, self._digest):
            raise RuntimeError("Standing authority is missing, stopped, or changed")
        lease_owner = str(uuid.uuid4())
        self.ledger.acquire_lease(self.scope.account_number, lease_owner, now=utc_now())
        try:
            self._prepare_session()
        except BaseException:
            self.ledger.release_lease(self.scope.account_number, lease_owner)
            raise
        self.authority_id, self._lease_owner = authority_id, lease_owner
        self.audit.receipt("mixed_recovery", "Existing mixed authority recovered after restart",
                           {"scope_digest": self._digest, "authority_id": authority_id}, "warning")

    def _prepare_session(self) -> None:
        """Reset the data clock and release tickets that an ended process never sent.

        Dispatch is committed as 'submitting' before the broker call, and the lease
        excludes another engine, so a 'reserved' ticket was never sent.
        """
        self._data_checked_at.clear()
        for row in self.ledger.unresolved(self.scope.account_number):
            if row["state"] == "reserved":
                self.ledger.abandon_reserved(row["ref"])
                self.audit.receipt("mixed_ticket_released", "Released a ticket that was never sent", {"ref": row["ref"]})

    def stop(self):
        authority_id, self.authority_id = self.authority_id, None
        lease_owner, self._lease_owner = self._lease_owner, None
        if authority_id is not None:
            self.audit.stop_standing(authority_id)
        if lease_owner is not None:
            self.ledger.release_lease(self.scope.account_number, lease_owner)

    def shutdown(self) -> None:
        """Revoke writes, then record which orders have no known end. Nothing is cancelled at the broker."""
        authority_id = self.authority_id
        self.stop()
        remaining = sorted(row["ref"] for row in self.ledger.unresolved(self.scope.account_number))
        self.audit.receipt("mixed_shutdown", "Local authority stopped; broker order status unverified",
                           {"authority_id": authority_id, "unresolved_refs": remaining},
                           "critical" if remaining else "warning")

    def heartbeat(self) -> None:
        self._check()
        self.ledger.renew_lease(self.scope.account_number, self._lease_owner, now=utc_now())

    def reclaim_lease(self) -> None:
        """Take back a lease that lapsed while the computer slept, unless another engine holds it."""
        if self._lease_owner is not None and not self.ledger.lease_active(
                self.scope.account_number, self._lease_owner, now=utc_now()):
            self.ledger.acquire_lease(self.scope.account_number, self._lease_owner, now=utc_now())
            self._lease_lapses += 1
            self._data_checked_at.clear()  # As after a restart, the time asleep is not time without data.

    async def _watch(self, driver: asyncio.Task, sending: Callable[[], bool] = lambda: False) -> None:
        """Keep the lease while the driver works, and cancel it as soon as the session may not go on."""
        last_renewal = asyncio.get_running_loop().time()
        while True:
            await asyncio.sleep(.1)
            try:
                self._check(sending=sending())
                if asyncio.get_running_loop().time() - last_renewal >= 5:
                    self.heartbeat()
                    last_renewal = asyncio.get_running_loop().time()
            except Exception:
                driver.cancel()
                return

    def order_told(self) -> dict | None:
        """The last order for the status, and whether Robinhood has it for all that is known."""
        return self.last_order and {"text": self.last_order["text"], "at": self.last_order["at"], "taken": self.ledger.taken(self.last_order["ref"])}

    def failures(self) -> dict | None:
        """The orders in a row that never reached Robinhood, for the status."""
        return self._settling.failures()

    async def settle(self) -> dict | None:
        """Look once for an order whose fate is unknown, also one of an earlier session. None: there is none, so trading goes on."""
        async with self._lock:
            watcher = asyncio.create_task(self._watch(asyncio.current_task()))
            try:
                self._check()
                async with asyncio.timeout(120):
                    looked = await self._settling.step()
                found = self._settling.found  # Perhaps one of an earlier session, which this one has not named yet.
                if found and (self.last_order is None or self.last_order["at"] < found["at"]):
                    self.last_order = found
                return looked
            except BaseException as exc:
                if is_transient_read_error(exc):
                    return {"status": "READ_UNAVAILABLE", "submitted": False}
                self.stop()
                self.audit.receipt("mixed_failure", "Mixed execution stopped; inspect unresolved orders",
                                   {"error": type(exc).__name__}, "critical")
                raise
            finally:
                watcher.cancel()
                await asyncio.gather(watcher, return_exceptions=True)  # Its own end is no news, but a STOP at this moment is.

    def _scope_current(self) -> bool:
        now = utc_now()
        return self.scope.expires_at is None or now < self.scope.expires_at

    def _check(self, *, sending: bool = False):
        """Raise unless this session may go on. A lease that lapsed is final only while an order is being sent."""
        if not self._scope_current():
            raise RuntimeError("The approved time window has ended")
        if not sending:
            self.reclaim_lease()
        if (self.authority_id is None or self._lease_owner is None or self.digest() != self._digest
                or not self.audit.standing_active(self.authority_id, self._digest)
                or not self.ledger.lease_active(self.scope.account_number, self._lease_owner, now=utc_now())):
            raise RuntimeError("The approval was withdrawn, changed or has run out")
        if self.authorization_gate(self._digest) is not True:
            raise RuntimeError("Authorization did not approve the exact scope")

    def _projected_caps(self, intent, snapshot, request) -> str | None:
        """Return why a buy would leave the allocation envelope, using the plan's own midpoint marks."""
        if intent.side == "sell":
            return None
        _, portfolio, positions, quotes, _ = snapshot
        values = {p.symbol: value for p in positions if (value := p.quantity*quotes[p.symbol].mid) > RESIDUE_USD}
        values[intent.symbol] = values.get(intent.symbol, 0)+intent.dollar_amount
        stocks = {s: v for s, v in values.items() if s not in ETFS}
        risk = {row["symbol"]: row for row in request["stock_risk"]}
        sectors = {}
        for symbol, value in stocks.items():
            if symbol not in risk:
                raise RuntimeError("Held stock sector/risk metadata is missing")
            age = (utc_now()-_time(risk[symbol]["available_at"], "risk available_at")).total_seconds()/86400
            if not 0 <= age <= self.policy.max_risk_age_days:
                raise RuntimeError("Held stock risk metadata is stale")
            sector = risk[symbol]["sector"]
            sectors[sector] = sectors.get(sector, 0)+value
        total = portfolio.total_value
        bounds = [(sum(values.values()), self.policy.max_invested_fraction),
                  (sum(v*(3 if s in ETFS else 1) for s, v in values.items()), self.policy.max_gross_leverage_proxy)]
        # A holding that rose past its own limit bars only purchases that add to that limit.
        if intent.symbol in ETFS:
            bounds += [(sum(v for s, v in values.items() if s in ETFS), self.policy.max_etf_fraction)]
        else:
            bounds += [(sum(stocks.values()), self.policy.max_stock_fraction),
                       (stocks[intent.symbol], self.policy.max_single_stock_fraction),
                       (sectors[risk[intent.symbol]["sector"]], self.policy.max_sector_fraction)]
        return "ALLOCATION_ENVELOPE" if any(value > total*cap+1e-8 for value, cap in bounds) else None

    def cash_beyond_limits(self, portfolio) -> float:
        """Settled cash beyond the largest total holding plus one day's largest purchases, whose sale settles a day later."""
        policy, funds = self.policy, ETFS & set(self.scope.allowed_symbols)
        stocks = set(self.scope.allowed_symbols) - ETFS - {"QQQ"}
        share = min(policy.max_invested_fraction, policy.max_etf_fraction*bool(funds) + policy.max_stock_fraction*bool(stocks))
        held = min(self.scope.max_exposure_usd, share*portfolio.total_value)
        bought = min(self.scope.max_daily_notional_usd, self.scope.max_orders*self.scope.max_order_usd)
        return max(0.0, min(portfolio.cash, portfolio.buying_power)-held-bought)

    def _observe(self, ref: str, order) -> None:
        if self.ledger.observe(self.scope.account_number, ref, order, observed_at=utc_now()):
            self.audit.receipt("mixed_clock_skew", "This computer's clock is ahead of the broker's; correct it",
                               {"ref": ref}, "warning")

    async def _snapshot(self):
        started = utc_now()
        accounts = [a for a in await read_with_backoff(self.broker.get_accounts)
                    if a.account_number == self.scope.account_number]
        if len(accounts) != 1:
            raise RuntimeError("Exact scoped account was not found uniquely")
        if accounts[0].agentic_allowed is not True:
            raise RuntimeError("Broker Agentic order permission is unavailable")
        # Orders come first: a fill that lands between these reads then shows as a
        # still-open order instead of an unexplained position.
        orders = await read_with_backoff(lambda: self.broker.get_orders(self.scope.account_number))
        if len({o.order_id for o in orders}) != len(orders):
            raise RuntimeError("Duplicate provider order identities")
        for pending in self.ledger.unresolved(self.scope.account_number):
            matches = [o for o in orders if o.order_id == pending["order_id"] or o.raw.get("ref_id") == pending["ref"]]
            if len(matches) > 1:
                raise RuntimeError("Ambiguous broker reference mapping")
            if matches:
                self._observe(pending["ref"], matches[0])
        self._require_none_back(orders, {})
        self._require_no_open_order(orders)
        portfolio = await read_with_backoff(lambda: self.broker.get_portfolio(self.scope.account_number))
        portfolio.validate()
        positions = await read_with_backoff(lambda: self.broker.get_positions(self.scope.account_number))
        inventory = self.ledger.inventory(self.scope.account_number)
        if len({p.symbol for p in positions}) != len(positions):
            raise RuntimeError("Duplicate position symbols")
        positions = without_cash_funds(positions, inventory)
        actual = {p.symbol: p.quantity for p in positions}
        self._require_matching_positions(inventory, actual, orders)
        quotes = await read_with_backoff(
            lambda: self.broker.get_quotes(sorted(set(self.scope.allowed_symbols) | set(actual)))
        )
        self._check()
        day = utc_now().astimezone(EASTERN).date().isoformat()
        usage = self.ledger.daily_usage(self.scope.account_number, day)
        legacy = self.audit.live_daily_usage(self.scope.account_number, day)
        ordered = usage["orders"]+legacy["submitted_orders"] > 0
        if not self._can_mark(positions, quotes):
            self.audit.carry_mixed_daily_pnl(self.scope.account_number, day, self.scope.max_daily_loss_usd,
                                             require_existing=ordered)
            return accounts[0], portfolio, positions, quotes, started
        pnl = self.ledger.mark_to_market_pnl(self.scope.account_number, quotes)
        self.audit.record_mixed_daily_pnl(
            self.scope.account_number, day, pnl["total_usd"], self.scope.max_daily_loss_usd,
            require_existing=ordered,
            carry_previous_observation=True, scope_digest=self._digest,
            recovery_delay=self.scope.loss_recovery_delay,
            recovery_unit=self.scope.loss_recovery_unit,
        )
        return accounts[0], portfolio, positions, quotes, started

    def _can_mark(self, positions, quotes) -> bool:
        """A stale or wide quote is no observed loss. It bars every buy until a usable one is marked."""
        return all(p.symbol in quotes and quote_executable(quotes[p.symbol], self.scope, utc_now()) for p in positions)

    def _require_no_open_order(self, orders) -> None:
        """Wait for a known order; anything unknown, foreign or lastingly missing stays fatal."""
        pending = self.ledger.unresolved(self.scope.account_number)
        live = {order.order_id: order for order in orders if not order_is_terminal(order)}
        missing, self._unlisted = self._unlisted, None
        if not pending and not live:
            return
        if all(row["state"] == "open" for row in pending) and {row["order_id"] for row in pending} == set(live):
            for row in pending:
                order = live[row["order_id"]]
                if row["ref"] not in self._reported_open and utc_now()-order.created_at >= OPEN_ORDER_WARNING:
                    self._reported_open.add(row["ref"])
                    self.audit.receipt("mixed_order_open", "An order is still open; no other order or exit can run until it ends",
                                       {"ref": row["ref"], "symbol": order.symbol, "side": order.side}, "warning")
            raise _NotSent("WAITING_ON_ORDER", *(f"{o.symbol} {o.side} is {o.state}" for o in live.values()))
        account, since, bound = self.scope.account_number, utc_now()-POSITION_LAG_GRACE, self.ledger.bound_order_ids(self.scope.account_number)
        if all(row["state"] == "open" for row in pending) and set(live) <= bound:
            if self.ledger.orders_since(account, since) or self.ledger.recent_fill_quantities(account, since):
                raise _NotSent("WAITING_ON_ORDER", "The broker's order list does not show the last order's current state yet")
            self._unlisted = missing or utc_now()
            if utc_now()-self._unlisted < UNCLEAR_FOR:  # As for an order without an answer: look again, and send nothing meanwhile.
                raise _NotSent("SETTLING")
        hint = HINT if any(row["order_id"] not in live for row in pending) else ""
        unknown = sorted(f"{order.symbol} {order.side}" for key, order in live.items() if key not in bound)
        if unknown and not hint:
            raise RuntimeError(f"Robinhood lists an open order that is not in GRANDE's records ({', '.join(unknown)}). "
                               "Let it finish or cancel it in the Robinhood app, then start again")
        raise RuntimeError(f"Outstanding order must reconcile before another allocation{hint}")

    def _require_none_back(self, orders: list, differing: dict[str, float]) -> None:
        """Send nothing beside an order that seemed absent and shows up after all."""
        if self._settling.take_back(orders, differing):
            raise _NotSent("SETTLING")

    def _require_matching_positions(self, inventory: dict, actual: dict, orders: list) -> None:
        def close(left, right):
            return math.isclose(left, right, abs_tol=1e-8, rel_tol=1e-8)

        differing = [s for s in sorted(set(inventory) | set(actual)) if not close(inventory.get(s, 0), actual.get(s, 0))]
        if not differing:
            return
        recent = self.ledger.recent_fill_quantities(self.scope.account_number, utc_now()-POSITION_LAG_GRACE)
        for symbol in differing:
            # The broker may still lack shares just bought, or still show shares just sold.
            current, (bought, sold) = inventory.get(symbol, 0), recent.get(symbol, (0, 0))
            if not (current-bought-1e-8 <= actual.get(symbol, 0) <= current+sold+1e-8 or self.ledger.record_late_fills(
                    self.scope.account_number, symbol, actual.get(symbol, 0), orders, observed_at=utc_now())):
                self._require_none_back(orders, {symbol: actual.get(symbol, 0)-current})
                raise RuntimeError(
                    f"The broker reports {round(actual.get(symbol, 0), 6)} {symbol} but GRANDE recorded "
                    f"{round(current, 6)}. It cannot trade this account until they match; see 'Stop, close, and recover' in the user guide")
        raise _NotSent("WAITING_ON_POSITION", *(f"{symbol} fill is not in the broker's positions yet" for symbol in differing))

    def _blind_minutes(self, request, positions, quotes) -> dict[str, float]:
        """Advance the durable clock for holdings that cannot be evaluated.

        It counts session time since this session last had data for the symbol. The
        total survives a restart; time while no session was running is not added.
        """
        now, missing, elapsed = utc_now(), symbols_without_data(request), {}
        for position in positions:
            symbol = position.symbol
            if symbol in missing and (symbol not in quotes or position.quantity*quotes[symbol].mid > RESIDUE_USD):
                elapsed[symbol] = regular_session_seconds(self._data_checked_at.get(symbol, now), now)
        self._data_checked_at = {position.symbol: now for position in positions}
        return {s: total/60 for s, total in self.ledger.add_blind_seconds(self.scope.account_number, elapsed).items()}

    def _plan(self, request, theses, snapshot):
        _, portfolio, positions, quotes, _ = snapshot
        data = copy.deepcopy(request)
        if parse_strategy(data.get("strategy")) != self.strategy:
            raise RuntimeError("The quote stream uses a different ETF strategy from the reviewed setup")
        if data["policy"] != asdict(self.policy) or data["earnings"]["thresholds"] != self.thresholds:
            raise RuntimeError("Research parameters differ from the bound candidate")
        if self.research_verifier is not None:
            for event in data["earnings"]["events"]:
                if self.research_verifier(event) is not True:
                    raise RuntimeError("Earnings event lacks exact point-in-time provider provenance")
        if not isinstance(theses, dict) or any(type(value) is not bool for value in theses.values()):
            raise ValueError("An explicit thesis status map is required")
        if portfolio.total_value <= 0:  # An account without money yet, or a reply without its total.
            raise _NotSent("BELOW_MINIMUM", "The broker reports no account value")
        opened = self.ledger.holding_open_times(self.scope.account_number)
        data["data_unavailable"] = (dict.fromkeys(data.get("data_unavailable", {}), 0.0)
                                    | self._blind_minutes(data, positions, quotes))
        data["holdings"] = []
        # A stock outside the setup has no thesis status, so even a residue of it must be named here.
        held = {p.symbol for p in positions if p.symbol not in theses or p.symbol not in quotes
                or p.quantity*quotes[p.symbol].mid > RESIDUE_USD}
        if outside := sorted(held - set(self.scope.allowed_symbols)):
            raise RuntimeError(f"GRANDE still holds {', '.join(outside)}, which this setup does not allow. "
                               "Add it to the allowed symbols so that it can be managed and sold")
        for position in positions:
            if position.symbol not in theses or position.symbol not in opened:
                raise RuntimeError("Holding thesis or opening provenance is missing")
            if position.symbol not in quotes:
                continue
            data["holdings"].append({"symbol": position.symbol, "market_value": position.quantity*quotes[position.symbol].mid,
                                     "opened_at": opened[position.symbol], "thesis_valid": theses[position.symbol]})
        # Quotes are newer than the broker's total, so without spare cash the holdings can look worth more than it.
        data["capital_usd"] = max(portfolio.total_value, sum(row["market_value"] for row in data["holdings"]))
        as_of = _time(data["earnings"]["as_of"], "as_of")
        age = (utc_now()-as_of).total_seconds()
        if age > self.scope.max_quote_age_seconds:
            raise _NotSent("WAITING_ON_DATA", "Reading the account took longer than the quote age limit")
        if age < 0 or any(_time(value, "opened_at") > as_of for value in opened.values()):
            # A corrected clock, or a fill newer than the research: the next poll brings a current one.
            raise _NotSent("WAITING_ON_DATA", "The market snapshot is older than the account data")
        result = plan(data)
        if not set(result["targets_usd"]) <= set(self.scope.allowed_symbols):
            raise RuntimeError("Allocation proposes an asset outside the exact scope")
        return result

    def _ticket(self, selected, positions, quotes, theses) -> EquityOrderIntent:
        symbol, ref = selected["symbol"], str(uuid.uuid4())
        amount = min(abs(selected["delta_usd"]), self.scope.max_order_usd)
        if selected["delta_usd"] > 0:
            if theses.get(symbol) is not True:
                raise _NotSent("THESIS_NOT_VALID")
            amount = float(Decimal(str(amount)).quantize(Decimal(".01"), rounding=ROUND_DOWN))
            if amount <= 0:
                raise _NotSent("BELOW_MINIMUM")
            if symbol not in quotes:
                raise _NotSent("WAITING_ON_DATA", f"{symbol}: no usable quote")
            return EquityOrderIntent(ref, symbol, "buy", "mixed allocation", dollar_amount=amount, created_at=utc_now())
        held = next(p for p in positions if p.symbol == symbol)
        if selected["target_usd"] == 0:
            # A full exit sells every share the order cap allows; sizing it from the
            # midpoint value would leave half the spread behind.
            amount = self.scope.max_order_usd
        quantity = min(held.sellable_quantity, amount/quotes[symbol].ask)
        quantity = float(Decimal(str(quantity)).quantize(Decimal(".000001"), rounding=ROUND_DOWN))
        if quantity <= 0:
            raise _NotSent("BELOW_MINIMUM")
        return EquityOrderIntent(ref, symbol, "sell", "mixed allocation exit", quantity=quantity, created_at=utc_now())

    async def _approved_ticket(self, selected, snapshot, request, theses):
        """Build one ticket and run every check that precedes its reservation, or raise _NotSent or TicketRefused."""
        account, portfolio, positions, quotes, reconciled_at = snapshot
        if selected["target_usd"] > 0 and self.ledger.recent_fill_quantities(
                account.account_number, utc_now()-POSITION_LAG_GRACE):
            # This size follows from the broker's account total, which may trail the fill. A full exit does not need it.
            raise _NotSent("WAITING_ON_POSITION", "The account total may not include the last fill yet")
        intent = self._ticket(selected, positions, quotes, theses)
        blocked = self._projected_caps(intent, snapshot, request)
        if blocked is not None:
            raise _NotSent("RISK_BLOCKED", blocked)
        tradable, fractional, latest = await self.eligibility(account.account_number, intent)
        now = utc_now()
        day = now.astimezone(EASTERN).date().isoformat()
        usage = self.ledger.daily_usage(account.account_number, day)
        recent_orders = self.ledger.orders_since(account.account_number, now - timedelta(minutes=1))
        legacy = self.audit.live_daily_usage(account.account_number, day)
        loss_stopped = True  # Unknown while a holding cannot be marked; only buys depend on it.
        if self._can_mark(positions, quotes):
            pnl = self.ledger.mark_to_market_pnl(account.account_number, quotes)
            loss = self.audit.record_mixed_daily_pnl(
                account.account_number, day, pnl["total_usd"], self.scope.max_daily_loss_usd,
                require_existing=usage["orders"]+legacy["submitted_orders"] > 0,
                scope_digest=self._digest,
                recovery_delay=self.scope.loss_recovery_delay,
                recovery_unit=self.scope.loss_recovery_unit,
            )
            loss_stopped = loss["loss_latched"] or loss["recovery_blocked"]
        elif intent.side == "buy":
            raise _NotSent("RISK_BLOCKED", "HOLDING_QUOTE_NOT_EXECUTABLE")  # No loss was observed, so name no loss stop.
        decision = assess_ticket(intent, self.scope, account=account, portfolio=portfolio,
                                 positions=positions, quotes=quotes, now=now, reconciled_at=reconciled_at,
                                 tradable=tradable, fractional=fractional,
                                 daily_notional=usage["notional"]+legacy["daily_notional"],
                                 daily_orders=usage["orders"]+legacy["submitted_orders"],
                                 daily_loss_latched=loss_stopped,
                                 orders_last_minute=recent_orders)
        if not decision["allowed"]:
            raise _NotSent("RISK_BLOCKED", *decision["reasons"])
        # The order review comes with a quote of its own. The newer one decides, just before a market order.
        quote = max(filter(None, (latest, quotes[intent.symbol])), key=lambda item: item.latest_book_timestamp)
        if not quote_executable(quote, self.scope, now):
            raise _NotSent("RISK_BLOCKED", "QUOTE_NOT_EXECUTABLE")
        return intent, now, decision["estimated_notional"], quote

    def _unanswered(self, exc: Exception, record: dict) -> bool:
        """Keep an order whose answer does not say what became of it for settle(), and the session with it."""
        ref = record["ref"]
        if not any(row["ref"] == ref and row["state"] == "submitting" for row in self.ledger.unresolved(self.scope.account_number)):
            return False  # The answer was good, and the records failed after it.
        answer = exc if isinstance(exc, PlacementUnanswered) else PlacementUnanswered("")
        with self.audit.transaction():
            self.ledger.mark_unknown(ref)
            self.ledger.note_unanswered(ref, approval_id=answer.approval_id, refused=int(answer.refused), kind=answer.kind)
            # If the order is found, its reason and its cost are known as after a normal answer.
            self.audit.receipt("mixed_order", "Order sent; its answer did not say what became of it",
                               record | {"error": type(exc).__name__}, "warning")
        self.said = answer.said
        return True

    async def cycle(self, research_request: dict, theses: dict):
        """At most one ticket per cycle; always reconcile before considering another."""
        if self._lock.locked():
            return {"status": "BUSY", "submitted": False}
        async with self._lock:
            ref = None
            reserving = attempted = sent = False
            lapses = self._lease_lapses
            watcher = asyncio.create_task(self._watch(asyncio.current_task(), lambda: reserving))
            try:
                self._check()
                # The first read of a long order history may take a minute; each broker call has its own shorter limit.
                async with asyncio.timeout(120) as limit:
                    initial = await self._snapshot()
                    before, self.unsold = self.unsold, {position.symbol: "" for position in initial[2]}  # Until this check gets as far as their prices.
                    self._plan(research_request, theses, initial)
                    # Freshness checks and allocation must survive a second broker snapshot.
                    snapshot = await self._snapshot()
                    allocation = self._plan(research_request, theses, snapshot)
                    self.spare_cash = self.cash_beyond_limits(snapshot[1])
                    account, _, positions, quotes, _ = snapshot
                    self.unsold = {p.symbol: "QUOTE_NOT_EXECUTABLE" for p in positions if not self._can_mark([p], quotes)
                                   and (p.symbol not in quotes or p.quantity*quotes[p.symbol].mid > RESIDUE_USD)}
                    reviews = [r for r in allocation["rebalance_reviews"] if r["review_rebalance"] and abs(r["delta_usd"]) > RESIDUE_USD]
                    reviews.sort(key=lambda r: r["symbol"])
                    sells = [r for r in reviews if r["delta_usd"] < 0]
                    sells.sort(key=lambda r: self._exit_turns.get(r["symbol"], 0))
                    # A due sale that this check does not get to keeps its cause until it is tried again.
                    self.unsold = {r["symbol"]: before[r["symbol"]] for r in sells if before.get(r["symbol"])} | self.unsold
                    blocked = [f"{symbol}: no usable quote" for symbol in _without_quote(positions, quotes)]
                    if blocked and not sells:
                        return {"status": "WAITING_ON_DATA", "submitted": False, "reasons": blocked}
                    if not reviews and allocation["held_without_data"]:
                        return {"status": "HOLDING_WITHOUT_DATA", "submitted": False, "reasons": [
                            f"{symbol}: {int(minutes)} of {blind_hold_limit(research_request, symbol, minutes)} minutes"
                            for symbol, minutes in allocation["held_without_data"].items()]}
                    if not reviews:
                        return {"status": "NO_TICKET", "submitted": False,
                                "reasons": [f"{symbol}: quote too wide to buy on" for symbol in allocation["wide_quotes"]]}
                    failed = self.failures() or {"again": {}}
                    waiting = {what for what, at in failed["again"].items() if _time(at, "next try") > utc_now()}
                    self.unsold |= {r["symbol"]: "LAST_ORDER_FAILED" for r in sells if r["symbol"] in waiting}
                    due = [r for r in sells if r["symbol"] not in waiting]
                    if not due and (sells or "buy" in waiting):
                        return {"status": "WAITING_TO_RETRY", "submitted": False, "reasons": [why_failed(failed | {"said": self.said})]}
                    for selected in (sells := due) or reviews:
                        symbol = selected["symbol"]
                        first = bool(sells) and selected is sells[0]
                        turn = self._exit_turns.get(symbol, 0)
                        if first:
                            # Only the first exit is sure of fresh quotes when reads are slow, so being first uses
                            # up its turn, sent or not. Every due exit is therefore first within a few cycles.
                            self._exit_turns[symbol] = next(self._next_turn)
                        try:
                            intent, now, notional, quote = await self._approved_ticket(
                                selected, snapshot, research_request, theses)
                            self.unsold.pop(symbol, None)
                            break
                        except TicketRefused as refusal:
                            blocked.append(f"{symbol}: {refusal}")  # The next exit, or the next buy, may still go.
                            reasons = [refusal]
                        except _NotSent as outcome:
                            reasons = outcome.result["reasons"] or [outcome.result["status"]]
                            # A blocked exit gives way only to another exit, and a buy only for a reason of its own.
                            if not sells and not OWN_BUY_BLOCKS.issuperset(reasons):
                                outcome.result["reasons"][:0] = blocked  # Name the purchases that gave way, too.
                                raise
                            blocked += [f"{symbol}: {reason}" for reason in reasons]
                            if sells and "ORDER_RATE_LIMIT" in reasons:
                                # The limit holds every exit back, so this one keeps its turn until it lifts.
                                if first:
                                    self._exit_turns[symbol] = turn
                                return {"status": "RISK_BLOCKED", "submitted": False, "reasons": blocked}
                        if sells:
                            self.unsold[symbol] = "; ".join(map(str, reasons))
                    else:
                        return {"status": "RISK_BLOCKED", "submitted": False, "reasons": blocked}
                    ref = intent.ref_id
                    self._check()
                    if self._lease_lapses != lapses:
                        raise _NotSent("WAITING_ON_DATA", "The computer slept while the account was being read")
                    reserving = True
                    self.ledger.reserve(account.account_number, self.authority_id, intent)
                    self._check(sending=True)
                    self.ledger.mark_submitting(ref, submitted_at=now, notional=notional)
                    # Named before it goes out: a lost answer or a STOP meanwhile must not hide it.
                    self.last_order = {"ref": ref, "text": f"{intent.side} {intent.symbol}, about ${notional:,.2f}", "at": now.isoformat()}
                    attempted = True
                    if intent.side == "sell":
                        self._exit_turns[intent.symbol] = next(self._next_turn)
                    self._check(sending=True)
                    reasons = [selected["exit_reason"]] if selected["exit_reason"] else []
                    # The quote is kept so that the cost of the fill can be measured later.
                    record = {"ref": ref, "reasons": reasons, "bid": quote.bid, "ask": quote.ask}
                    sent = True
                    limit.reschedule(None)  # The broker call has its own limit, and cut off from here it could not be looked for.
                    order = await self.broker.place_order(account.account_number, intent)
                    self._observe(ref, order)
                    self.said = ""
                    self.audit.receipt("mixed_order", "Stock-capable order response recorded", record, "warning")
                    return {"status": "RESPONSE_RECORDED", "submitted": True, "ref": ref, "reasons": reasons}
            except _NotSent as outcome:
                return outcome.result
            except BaseException as exc:
                # Nothing was reserved yet, so nothing can have been sent.
                if not reserving and is_transient_read_error(exc):
                    self.audit.receipt("mixed_read_wait", "Broker read unavailable before an order was reserved",
                                       {}, "warning")
                    return {"status": "READ_UNAVAILABLE", "submitted": False}
                if sent and isinstance(exc, Exception) and self._unanswered(exc, record):
                    return {"status": "SETTLING", "submitted": False, "reasons": []}
                self.stop()
                if ref is not None:
                    if attempted:
                        # Keep any terminal/open binding already written; otherwise mark unknown.
                        pending = self.ledger.unresolved(self.scope.account_number)
                        if any(r["ref"] == ref and r["state"] == "submitting" for r in pending):
                            self.ledger.mark_unknown(ref)
                    else:
                        pending = self.ledger.unresolved(self.scope.account_number)
                        if any(r["ref"] == ref and r["state"] == "reserved" for r in pending):
                            self.ledger.abandon_reserved(ref)
                self.audit.receipt("mixed_failure", "Mixed execution stopped; inspect unresolved orders",
                                   {"ref": ref, "error": type(exc).__name__}, "critical")
                raise
            finally:
                watcher.cancel()
                await asyncio.gather(watcher, return_exceptions=True)  # Its own end is no news, but a STOP at this moment is.
