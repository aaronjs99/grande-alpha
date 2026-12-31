"""Mixed-strategy dispatch, closed by default without an exact user permit.

The foreground CLI activates this engine through separate authorization, broker,
data, and risk checks. Source availability does not imply provider acceptance.
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import hashlib
import itertools
import json
import math
import uuid
from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime, timedelta
from decimal import ROUND_DOWN, ROUND_UP, Decimal

from grande_alpha.broker.base import (
    BrokerError,
    LocalBrokerError,
    PlacementUnanswered,
    TicketRefused,
    order_is_terminal,
)
from grande_alpha.data.earnings import _number, _time
from grande_alpha.domain.clock import utc_now
from grande_alpha.domain.order_models import CLOCKS_DIFFER
from grande_alpha.domain.policy import market_stretch, night_quiet, trading_date
from grande_alpha.execution.candidate_profile import check_live_rule
from grande_alpha.execution.check_words import ANOTHER_DEVICE, why_failed
from grande_alpha.execution.equity_execution import (
    NIGHT_ROUTE,
    EquityOrderIntent,
    EquityScope,
    assess_ticket,
    night_refusal,
    quote_executable,
    without_cash_funds,
)
from grande_alpha.execution.equity_ledger import NightOrder
from grande_alpha.execution.order_watch import OrderWatch
from grande_alpha.execution.read_retry import is_transient_read_error, read_with_backoff
from grande_alpha.execution.settling import HINT, Settling, agent_made, failure_wait
from grande_alpha.execution.standing import night_possible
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
from grande_alpha.strategy.stream import FUNDS

# No exit can run while an order is open, so a slow one is reported once.
OPEN_ORDER_WARNING = timedelta(minutes=5)
# Broker positions and the account total may trail a fill, and the order list an order's state, for this long.
POSITION_LAG_GRACE = timedelta(seconds=30)
NIGHT_ORDER_LIFE = timedelta(seconds=60)  # So long a night order gets to fill.
# No new night order goes out in the last five minutes of a stretch, so what is open now had its time already.
NIGHT_END_MARGIN = timedelta(minutes=4)
# The shortest pause between two checks at night, except beside an open order, and in the day the longest one while
# something that the night bought waits for its sale.
NIGHT_CHECK_SECONDS = 30
OPEN_ORDER_SECONDS = 5  # The longest pause between two looks at an order whose fate or end is not known: a due sale may wait for it.
CENT = Decimal(".01")
# These concern one purchase only, so the next one may still go.
OWN_BUY_BLOCKS = {"ALLOCATION_ENVELOPE", "QUOTE_NOT_EXECUTABLE", "INSTRUMENT_NOT_TRADABLE", "FRACTIONAL_ELIGIBILITY_MISSING"}

# Raise this when the live rule changes: an approval holds only for the rule it was given for.
RULE_VERSION = 4


def mixed_candidate_digest(scope: EquityScope, policy: AllocationPolicy, earnings_thresholds: dict,
                           strategy: StrategyProfile = DEFAULT_LIVE_STRATEGY) -> str:
    """Canonical identity shared by offline checks and the live engine."""
    scope.validate()
    policy.validate()
    limits = asdict(scope)
    if not scope.night:
        del limits["night"]  # An approval from before the night existed stays the same approval.
    raw = json.dumps(
        {"rule": RULE_VERSION, "scope": limits, "policy": asdict(policy),
         "earnings_thresholds": earnings_thresholds, "strategy": strategy.as_dict()},
        sort_keys=True, default=str, allow_nan=False,
    )
    return hashlib.sha256(raw.encode()).hexdigest()


class _NotSent(Exception):
    """An expected outcome in which this cycle sends nothing and the session keeps polling."""

    def __init__(self, status: str, *reasons: str) -> None:
        super().__init__(status)
        self.result = {"status": status, "submitted": False, "reasons": list(reasons)}


def note_money(kept: dict, account: str, *, portfolio=None, quotes=(), marked=False) -> None:
    """Keep the account value, the middle prices and the last mark of the day's result for the screens, each with its time.

    No decision reads them, and nothing here may end a check. What was read for another account goes, but a price is the same for all.
    """
    with contextlib.suppress(Exception):
        if kept.get("account") != account:
            prices = kept.get("prices", {})
            kept.clear()
            kept.update(account=account, prices=prices)
        now = utc_now().isoformat()
        # Robinhood's answer can lack the value, which then arrives as 0. The screens write it in dollars.
        if portfolio is not None and 0 < portfolio.total_value < math.inf and portfolio.currency == "USD":
            kept.update(value=portfolio.total_value, value_at=now)
        kept["prices"].update((quote.symbol, [quote.mid, (quote.book_timestamp or quote.timestamp).isoformat()]) for quote in quotes)
        if marked:
            kept["marked_at"] = now


def check_pause(poll_seconds: float, kind: str, *, order_open: bool = False, unsold: bool = False) -> float:
    """Seconds between two checks in this kind of stretch, beside an open order, and while something that the night bought is held."""
    if order_open:
        return min(poll_seconds, OPEN_ORDER_SECONDS)
    if kind == "night":
        return max(poll_seconds, NIGHT_CHECK_SECONDS)
    return min(poll_seconds, NIGHT_CHECK_SECONDS) if kind == "day" and unsold else poll_seconds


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

    async def idle():
        """Observe revocation while waiting for the next check, too, without launching another process."""
        now = utc_now()
        current = market_stretch(now, engine.night)[0]
        unsold = engine.ledger.bought_at_night(engine.scope.account_number)
        pause = check_pause(poll_seconds, current.kind, order_open=bool(engine.ledger.unresolved(engine.scope.account_number)), unsold=bool(unsold))
        if engine.night or unsold:
            # What the night bought is sold right at the opening. A check that ran into it is followed by the next one at once.
            pause = min(pause, (current.ends_at-now).total_seconds()) if current == stretch else 0
        loop = asyncio.get_running_loop()
        until = loop.time() + pause
        renewal = loop.time()
        while loop.time() < until:
            engine._check()
            if loop.time() >= renewal:
                engine.heartbeat()
                renewal = loop.time() + 5
            await asyncio.sleep(min(.1, max(0, until-loop.time())))

    async def attended(work, seconds: float):
        """Wait for a read, but no longer than that, while the lease is kept and a withdrawn approval ends the wait."""
        task = asyncio.create_task(work)
        try:
            async with asyncio.timeout(seconds):
                while not task.done():
                    await asyncio.sleep(.1)
                    engine.heartbeat()
                return await task
        except BaseException:
            task.cancel()
            # Awaiting the failed task again would discard the lines that raised its error.
            await asyncio.gather(task, return_exceptions=True)
            raise

    try:
        while True:
            engine.heartbeat()
            engine.look_at_night()
            stretch = market_stretch(utc_now(), engine.night)[0]
            # First and at any hour: nothing may be sent beside an order whose fate is unknown, and it can still fill.
            if (looked := await engine.settle()) is not None:
                settling = True
                if cycle_reporter is not None:
                    cycle_reporter(looked | {"unsold": engine.unsold})
                await idle()
                continue
            snapshot = None
            try:
                # An open night order comes next, in closed hours too: no failing read below may keep it open for longer.
                # The first read of a long order history may take a minute.
                if engine.night_order():
                    await attended(engine.settle_night_order(), 120)
                # Standing authorization is valid independently of exchange hours.
                # Keep the process and lease alive, but do not request a strategy
                # snapshot or construct an order while the market is closed.
                if stretch.kind != "closed":
                    snapshot = await attended(source(), 30)
                elif settling and cycle_reporter is not None:  # No check follows soon that would tell what the look has found.
                    still = engine.ledger.unresolved(engine.scope.account_number)
                    cycle_reporter({"status": "WAITING_ON_ORDER" if still else "SETTLED", "submitted": False, "unsold": engine.unsold})
                    settling = engine.night_order() is not None  # Its end is looked for at any hour, too.
            except Exception as exc:
                if not is_transient_read_error(exc):
                    raise
                engine.audit.receipt("mixed_data_wait", "Read-only market data unavailable; no order submitted",
                                     {}, "warning")
                if cycle_reporter is not None:
                    cycle_reporter(engine.unread())
            if snapshot is None:
                await idle()
                continue
            engine._check()
            result = await engine.cycle(snapshot["request"], snapshot["theses"])
            if stretch.kind == "night":
                engine.unsold = {}  # What the night bought is sold at the opening, so only the day can call it unsellable.
            if cycle_reporter is not None:
                cycle_reporter(result | {"unsold": engine.unsold, "outlook": engine.outlook()})
            settling = result["status"] == "SETTLING"
            count += 1
            if max_cycles is not None and count >= max_cycles:
                return count
            await idle()
    finally:
        engine.shutdown()


class MixedExecutionEngine:
    def __init__(self, broker, ledger, audit, scope: EquityScope, policy: AllocationPolicy,
                 earnings_thresholds: dict, *, eligibility, authorization_gate=_closed_gate,
                 research_verifier=None, strategy: StrategyProfile = DEFAULT_LIVE_STRATEGY):
        scope.validate()
        policy.validate()
        check_live_rule(strategy)  # Whatever brought the setup here: a rule for paper only never gets an engine that can order.
        if scope.night and (why := night_refusal(scope.allowed_symbols, strategy)):
            raise ValueError(why)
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
        self.money: dict = {}  # What note_money keeps. Only the status reads it.
        self._judged: tuple | None = None  # The plan of the last check and what it was made from. Only the outlook reads it.
        self._loss: dict | None = None  # What the loss stop said at the last mark. Only the outlook reads it.
        self._sent: str | None = None  # The last order that this session sent itself.
        self.night = scope.night  # Whether the night is worked now. Beside this session only the status reads it.
        # Set for a session that goes on after its process ended: from then on no other agent may have traded the account.
        self.alone_since: datetime | None = None
        self.watch = OrderWatch(broker, ledger, audit, scope.account_number, due=self._night_order_is_over)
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
            self.ledger.looked(self.scope.account_number)  # A new approval begins with the account as it is.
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
        """Revoke writes, then record which orders have no known end. A night order is cancelled after this, on the way out."""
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

    def look_at_night(self) -> None:
        """Let the whole night rest while Robinhood lacks something an order at night needs. The day goes on."""
        if not self.scope.night:
            return
        with contextlib.suppress(BrokerError):  # Nobody can tell while the connection is lost. The next read opens it again.
            if (possible := night_possible(self.broker)) is not self.night:
                self.night = possible
                self.audit.receipt("mixed_night", "Trading at night goes on" if possible else
                                   "Robinhood's tools no longer allow a safe order at night; GRANDE trades only in the day", {}, "warning")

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
        return self.last_order and {"text": self.last_order["text"], **self.ledger.sent(self.last_order["ref"])}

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
                if found and (self.last_order is None or self.ledger.sent(self.last_order["ref"])["at"] < self.ledger.sent(found["ref"])["at"]):
                    self.last_order = found
                return looked
            except BaseException as exc:
                if is_transient_read_error(exc):
                    return self.unread()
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

    def night_order(self) -> NightOrder | None:
        return self.watch.night_order()

    async def settle_night_order(self) -> None:
        """Look after an open night order, before anything else is read."""
        await self.watch.settle()
        self._refuse_strays()

    def _night_order_is_over(self, order: NightOrder, now: datetime) -> bool:
        """Whether its end is to be asked for: after its minute, with the stretch and with the approval, and when an earlier session sent it."""
        stretch = market_stretch(now, True)[0]
        ends_at = min(stretch.ends_at, self.scope.expires_at or stretch.ends_at)
        return (self.authority_id is None or order.ref != self._sent
                or not timedelta(0) <= now-order.submitted_at < NIGHT_ORDER_LIFE
                or order.submitted_at < stretch.starts_at or ends_at-now <= NIGHT_END_MARGIN)

    def _refuse_strays(self) -> None:
        for order in self.watch.strays.values():
            raise LocalBrokerError(f"Robinhood lists one more open order to {order.text} than GRANDE sent. GRANDE asks to cancel it and "
                                   "stops. Check in the Robinhood app that it has ended")

    def unread(self) -> dict:
        """The result of a check without an answer. It names an open night order, whose state nobody can see meanwhile."""
        order = self.night_order()
        return {"status": "READ_UNAVAILABLE", "submitted": False,
                **({"reasons": [f"The night order to {order.text} may still be open"]} if order else {})}

    def next_night_try(self, what: str = "buy") -> datetime | None:
        """Until when no night order goes out for `what`, "buy" or the symbol to sell, after tries of it in this stretch that nobody
        took; None when it may go at once. Tries to buy say nothing about a sale, and a sale waits no longer than after a failure."""
        stretch, in_vain = market_stretch(utc_now(), True)[0], []
        for order in self.ledger.night_orders(self.scope.account_number, stretch.starts_at):
            if order.submitted_at < stretch.starts_at or order.filled:
                break
            if order.state == "terminal" and not order.rejected and what in {order.side, order.symbol if order.side == "sell" else ""}:
                in_vain.append(order.ended_at)  # For a rejected one `failures` says when the next may go.
        return in_vain[0] + failure_wait("buy" if what == "buy" else "sell", len(in_vain)) if in_vain else None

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
        orders = await self.watch.read()
        self._refuse_strays()
        self._require_none_back(orders, {})
        self._require_alone(orders)
        await self._require_no_open_order(orders)
        portfolio = await read_with_backoff(lambda: self.broker.get_portfolio(self.scope.account_number))
        portfolio.validate()
        note_money(self.money, self.scope.account_number, portfolio=portfolio)
        positions = await read_with_backoff(lambda: self.broker.get_positions(self.scope.account_number))
        inventory = self.ledger.inventory(self.scope.account_number)
        if len({p.symbol for p in positions}) != len(positions):
            raise RuntimeError("Duplicate position symbols")
        positions = without_cash_funds(positions, inventory)
        actual = {p.symbol: p.quantity for p in positions}
        self._require_matching_positions(inventory, actual, orders)
        wanted = set(self.scope.allowed_symbols)
        if market_stretch(utc_now(), self.scope.night)[0].kind == "night":
            wanted &= ETFS  # Of the stocks only those that are held count, in the limits.
        quotes = await read_with_backoff(lambda: self.broker.get_quotes(sorted(wanted | set(actual))))
        # Also of what is not held yet, so that a purchase has its worth at once. A price that no sale may use is no worth either.
        note_money(self.money, self.scope.account_number, quotes=(
            quote for quote in quotes.values() if quote_executable(quote, self.scope, utc_now())))
        self._check()
        now = utc_now()
        day = trading_date(now, "all_day_hours").isoformat()
        ordered = self.ledger.prepared_on(self.scope.account_number, day)
        if not self._can_mark(positions, quotes):
            self.audit.carry_mixed_daily_pnl(self.scope.account_number, day, self.scope.max_daily_loss_usd,
                                             require_existing=ordered)
            return accounts[0], portfolio, positions, quotes, started
        pnl = self.ledger.mark_to_market_pnl(self.scope.account_number, quotes)
        self._loss = self.audit.record_mixed_daily_pnl(
            self.scope.account_number, day, pnl["total_usd"], self.scope.max_daily_loss_usd,
            require_existing=ordered,
            carry_previous_observation=True, scope_digest=self._digest,
            recovery_delay=self.scope.loss_recovery_delay,
            recovery_unit=self.scope.loss_recovery_unit,
        )
        note_money(self.money, self.scope.account_number, marked=True)
        return accounts[0], portfolio, positions, quotes, started

    def _can_mark(self, positions, quotes) -> bool:
        """A stale or wide quote is no observed loss. It bars every buy until a usable one is marked."""
        return all(p.symbol in quotes and quote_executable(quotes[p.symbol], self.scope, utc_now()) for p in positions)

    async def _require_no_open_order(self, orders) -> None:
        """Wait for a known order, also while the list lacks it; only one that is not ours ends the session."""
        pending = self.ledger.unresolved(self.scope.account_number)
        live = {order.order_id: order for order in orders if not order_is_terminal(order)}
        if not pending and not live:
            return
        if all(row["state"] == "open" for row in pending) and {row["order_id"] for row in pending} == set(live):
            for row in pending:
                order = live[row["order_id"]]
                if row["ref"] not in self._reported_open and utc_now()-order.created_at >= OPEN_ORDER_WARNING:
                    self._reported_open.add(row["ref"])
                    self.audit.receipt("mixed_order_open", "An order is still open; no other order or exit can run until it ends",
                                       {"ref": row["ref"], "symbol": order.symbol, "side": order.side}, "warning")
            # The day sends no night order, so one that is open there keeps all from being sold, and it should have ended by now.
            stays = ["NIGHT_ORDER_STAYS_OPEN"] if self.night_order() and market_stretch(utc_now(), False)[0].kind == "day" else []
            raise _NotSent("WAITING_ON_ORDER", *stays, *(f"{o.symbol} {o.side} is {o.state}" for o in live.values()))
        account, since, bound = self.scope.account_number, utc_now()-POSITION_LAG_GRACE, self.ledger.bound_order_ids(self.scope.account_number)
        if all(row["state"] == "open" for row in pending) and set(live) <= bound:
            if (self.ledger.orders_since(account, since) or self.ledger.recent_fill_quantities(account, since)
                    or set(live) & {order.order_id for order in self.watch.just_ended()}):
                raise _NotSent("WAITING_ON_ORDER", "The broker's order list does not show the last order's current state yet")
            if (told := await self._settling.unlisted(orders)) is not None:
                raise _NotSent(told["status"], *told["reasons"])
            return  # The holdings have shown its fill.
        if unknown := sorted(f"{order.symbol} {order.side}" for key, order in live.items() if key not in bound):
            raise RuntimeError(f"Robinhood lists an open order that is not in GRANDE's records ({', '.join(unknown)}). "
                               "Let it finish or cancel it in the Robinhood app, then start again")
        raise RuntimeError(f"One order has no known end{HINT}")

    def _require_alone(self, orders: list) -> None:
        """A session that goes on after its process ended stops once another device has traded the account meanwhile, or does now."""
        if self.alone_since is None:
            return
        account = self.scope.account_number
        bound, known = self.ledger.bound_order_ids(account), self.ledger.references(account)
        if any(agent_made(order) and order.order_id not in bound and str(order.raw.get("ref_id")) not in known
               and order.created_at > self.alone_since - CLOCKS_DIFFER for order in orders):
            raise RuntimeError(f"{ANOTHER_DEVICE}. GRANDE sends nothing beside it")
        self.ledger.looked(account)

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
        rests = {(order.symbol, order.side): order.rest for order in self.watch.just_ended()}
        for symbol in differing:
            # The broker may still lack shares just bought, or still show shares just sold. A night order may also have filled
            # while it was being cancelled, before its list says so.
            current, (bought, sold) = inventory.get(symbol, 0), recent.get(symbol, (0, 0))
            least, most, shown = current-bought-1e-8, current+sold+1e-8, actual.get(symbol, 0)
            if not (least <= shown <= most or self.ledger.record_late_fills(
                    self.scope.account_number, symbol, shown, orders, observed_at=utc_now())
                    or least-rests.get((symbol, "sell"), 0) <= shown <= most+rests.get((symbol, "buy"), 0)):
                self._require_none_back(orders, {symbol: shown-current})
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
        as_of = _time(data["earnings"]["as_of"], "as_of")
        stretch = market_stretch(as_of, self.scope.night)[0]
        if self.scope.night and (stretch.kind == "closed" or stretch != market_stretch(utc_now(), True)[0]):
            # What the night says is no reason for an order of the day, nor the reverse.
            raise _NotSent("WAITING_ON_DATA", "The market opened or closed while the account was being read")
        night = stretch.kind == "night"
        opened = self.ledger.holdings_opened(self.scope.account_number)
        from_night = {symbol for symbol, (_, bought_at_night) in opened.items() if bought_at_night}
        # Missing data sells nothing at night, and what the day has counted of it waits for the opening.
        data["data_unavailable"] = (dict.fromkeys(data.get("data_unavailable", {}), 0.0)
                                    | ({} if night else self._blind_minutes(data, positions, quotes)))
        data["holdings"] = []
        # A stock outside the setup has no thesis status, so even a residue of it must be named here.
        held = {p.symbol for p in positions if p.symbol not in theses or p.symbol not in quotes
                or p.quantity*quotes[p.symbol].mid > RESIDUE_USD}
        if outside := sorted(held - set(self.scope.allowed_symbols)):
            raise RuntimeError(f"GRANDE still holds {', '.join(outside)}, which this setup does not allow. "
                               "Add it to the allowed symbols so that it can be managed and sold")
        if night and (resting := sorted((held & ETFS) - from_night)):
            raise _NotSent("NO_TICKET", *(f"{symbol}: BOUGHT_IN_THE_DAY" for symbol in resting))
        for position in positions:
            if position.symbol not in theses or position.symbol not in opened:
                raise RuntimeError("Holding thesis or opening provenance is missing")
            if position.symbol not in quotes or night and position.symbol not in ETFS:
                continue
            data["holdings"].append({"symbol": position.symbol, "market_value": position.quantity*quotes[position.symbol].mid,
                                     "opened_at": opened[position.symbol][0],
                                     # The day keeps nothing that the night bought, whatever the rule says.
                                     "thesis_valid": theses[position.symbol] and (night or position.symbol not in from_night)})
        # Quotes are newer than the broker's total, so without spare cash the holdings can look worth more than it.
        data["capital_usd"] = max(portfolio.total_value, sum(row["market_value"] for row in data["holdings"]))
        age = (utc_now()-as_of).total_seconds()
        if age > self.scope.max_quote_age_seconds:
            raise _NotSent("WAITING_ON_DATA", "Reading the account took longer than the quote age limit")
        if age < 0 or any(_time(at, "opened_at") > as_of for at, _ in opened.values()):
            # A corrected clock, or a fill newer than the research: the next poll brings a current one.
            raise _NotSent("WAITING_ON_DATA", "The market snapshot is older than the account data")
        result = plan(data)
        if not set(result["targets_usd"]) <= set(self.scope.allowed_symbols):
            raise RuntimeError("Allocation proposes an asset outside the exact scope")
        for row in result["rebalance_reviews"]:
            symbol = row["symbol"]
            if not night and symbol in from_night and row["exit_reason"]:
                row["exit_reason"] = "BOUGHT_AT_NIGHT"
            elif night and row["target_usd"] and symbol in held and symbol in quotes and abs(row["delta_usd"]) < quotes[symbol].ask:
                row["review_rebalance"] = False  # The night trades whole shares, and the holding is off by less than one.
        return result | {"night": night, "payload": data}

    def outlook(self) -> dict:
        """What the last check leaves of the next purchase and sale, for the screens. `held_until` is when a fund has been held for the longest
        time. The rest only a check has that got as far as a plan: why each fund could not be bought right now if the rule asked for it (empty
        if it could), from when a purchase may be tried again after one in vain, which holdings are to be sold wherever QQQ goes, and when what the rule
        cannot judge is sold, unless it can before.

        No decision reads it, and nothing here may end a check. Whether Robinhood takes an order is only known when it is asked.
        """
        with contextlib.suppress(Exception):
            # From the records, because they have a purchase of this check already.
            held = {symbol: opened for symbol, (opened, _at_night) in self.ledger.holdings_opened(self.scope.account_number).items() if symbol in ETFS}
            found = {"held_until": {symbol: (_time(opened, "opened_at") + timedelta(days=self.policy.max_etf_holding_days)).isoformat() for symbol, opened in held.items()}}
            if self._judged is None:
                return found
            planned = self._judged[0]
            payload, night = planned["payload"], planned["night"]
            holds = any(row["symbol"] in ETFS and row["market_value"] > RESIDUE_USD for row in payload["holdings"])
            again = max(filter(None, (self.next_night_try() if night else None, self._next_purchase())), default=None)
            return found | {
                "barred": {} if holds else {fund: self._barred(regime, fund) for regime, fund in FUNDS.items() if fund in self.scope.allowed_symbols},
                "again_at": again and again.isoformat(), "due": sorted(row["symbol"] for row in planned["rebalance_reviews"] if row["exit_reason"]),
                "blind_until": {} if night else {symbol: (self._data_checked_at[symbol] + timedelta(minutes=blind_hold_limit(payload, symbol, minutes) - minutes)).isoformat()
                                                 for symbol, minutes in planned["held_without_data"].items()}}
        return {}

    def _barred(self, regime: str, fund: str) -> str:
        """Why the last check would not have bought this fund, had the rule just asked for it. It is told by the plan and the limits themselves."""
        allocation, snapshot, theses = self._judged
        payload, night, (account, portfolio, positions, quotes, reconciled_at) = allocation["payload"], allocation["night"], snapshot
        planned = plan(payload | {"market": payload["market"] | {"regime": regime, "confidence": self.policy.min_regime_confidence}})
        selected = next((row for row in planned["rebalance_reviews"] if row["symbol"] == fund and row["review_rebalance"] and row["delta_usd"] > RESIDUE_USD), None)
        if selected is None:
            why = planned["exclusions"].get(fund, "NO_ROOM_IN_LIMITS")
            # Of the fund the data is there, so what lacks it is a stock that is held.
            return "QQQ_QUOTE_TOO_WIDE" if "QQQ" in planned["wide_quotes"] else "HOLDING_WITHOUT_DATA" if why == "DATA_UNAVAILABLE" else why
        try:
            intent = self._ticket(selected, snapshot, theses, night)
        except _NotSent as outcome:
            return "; ".join(outcome.result["reasons"] or [outcome.result["status"]])
        if not night and (why := self._projected_caps(intent, snapshot, payload)):
            return why
        if not self._can_mark(positions, quotes):
            return "HOLDING_QUOTE_NOT_EXECUTABLE"
        now = utc_now()
        orders, traded = self._used_today(now)
        reasons = assess_ticket(
            intent, self.scope, account=account, portfolio=portfolio, positions=positions, quotes=quotes, now=now, reconciled_at=reconciled_at,
            tradable=True, fractional=True, daily_notional=traded, daily_orders=orders,
            daily_loss_latched=self._loss["loss_latched"] or self._loss["recovery_blocked"],
            orders_last_minute=self.ledger.orders_since(account.account_number, now - timedelta(minutes=1)))["reasons"]
        if not reasons and self.ledger.recent_fill_quantities(account.account_number, now-POSITION_LAG_GRACE):
            return "WAITING_ON_POSITION"
        # Last what ends by itself.
        return "; ".join(reasons) or self._held_back(night) or ("LAST_ORDER_FAILED" if (again := self._next_purchase()) and again > now else "")

    def _next_purchase(self) -> datetime | None:
        """When a purchase may go out again after one that Robinhood did not take. The time may be over."""
        again = (self.failures() or {"again": {}})["again"].get("buy")
        return again and _time(again, "next try")

    def _used_today(self, now: datetime) -> tuple[int, float]:
        """The orders and dollars of this trading day, those of the version before the ledger included."""
        account, day = self.scope.account_number, trading_date(now, "all_day_hours").isoformat()
        usage, legacy = self.ledger.daily_usage(account, day), self.audit.live_daily_usage(account, day)
        return usage["orders"]+legacy["submitted_orders"], usage["notional"]+legacy["daily_notional"]

    def _night_ticket(self, selected, snapshot) -> EquityOrderIntent:
        """Whole shares at a price in whole cents: as many as every limit allows at that price."""
        _, portfolio, positions, quotes, _ = snapshot
        symbol, buys = selected["symbol"], selected["delta_usd"] > 0
        if symbol not in quotes:
            raise _NotSent("WAITING_ON_DATA", f"{symbol}: no usable quote")
        # Rounded against us, so that the order can still be taken at the price that was seen.
        price = (Decimal(str(quotes[symbol].ask)).quantize(CENT, ROUND_UP) if buys else
                 Decimal(str(quotes[symbol].bid)).quantize(CENT, ROUND_DOWN))
        if price <= 0:
            raise _NotSent("BELOW_MINIMUM")
        room = {"ONE_SHARE_OVER_LIMIT": self.scope.max_order_usd if selected["target_usd"] == 0
                else min(abs(selected["delta_usd"]), self.scope.max_order_usd)}
        if buys:
            values = {p.symbol: p.quantity*quotes[p.symbol].mid for p in positions}
            funds, total, policy = sum(v for s, v in values.items() if s in ETFS), portfolio.total_value, self.policy
            stocks = sum(values.values())-funds
            room |= {
                # The plan of the night does not know the stocks that are held.
                "ALLOCATION_ENVELOPE": min(total*policy.max_invested_fraction-stocks-funds, total*policy.max_etf_fraction-funds,
                                           (total*policy.max_gross_leverage_proxy-stocks)/3-funds),
                "PORTFOLIO_EXPOSURE_CAP": self.scope.max_exposure_usd-sum(p.quantity*quotes[p.symbol].ask for p in positions),
                "ORDER_OR_DAILY_CAP": self.scope.max_daily_notional_usd-self._used_today(utc_now())[1],
                "INSUFFICIENT_SETTLED_BUYING_POWER": min(portfolio.cash, portfolio.buying_power),
            }
        # Rounded because 900 - 819.99 is a hair less than the 80.01 that one share may cost.
        shares = {reason: Decimal(str(round(dollars, 8)))/price for reason, dollars in room.items()}
        if not buys:
            shares["LESS_THAN_ONE_SHARE"] = Decimal(str(next(p for p in positions if p.symbol == symbol).sellable_quantity))
        least = min(shares, key=shares.get)
        if shares[least] < 1:
            raise _NotSent("RISK_BLOCKED", least)
        kind, hours, lasts = NIGHT_ROUTE
        return EquityOrderIntent(str(uuid.uuid4()), symbol, "buy" if buys else "sell", "mixed allocation" if buys else "mixed allocation exit",
                                 quantity=float(int(shares[least])), order_type=kind, limit_price=float(price), time_in_force=lasts,
                                 market_hours=hours, created_at=utc_now())

    def _held_back(self, night: bool, what: str = "buy") -> str | None:
        """Why no order of the night, or of the day, for `what` may go out at this very moment."""
        now = utc_now()
        if market_stretch(now, self.scope.night)[0].kind != ("night" if night else "day"):
            return "NIGHT_MARKET_CLOSED" if night else "REGULAR_SESSION_CLOSED"
        if night and night_quiet(now, self.scope.expires_at):
            return "NIGHT_PAUSE"
        return "NIGHT_ORDER_WAS_NOT_TAKEN" if night and (until := self.next_night_try(what)) is not None and now < until else None

    def _ticket(self, selected, snapshot, theses, night: bool) -> EquityOrderIntent:
        _, _, positions, quotes, _ = snapshot
        symbol, ref = selected["symbol"], str(uuid.uuid4())
        if selected["delta_usd"] > 0 and theses.get(symbol) is not True:
            raise _NotSent("THESIS_NOT_VALID")
        if night:
            return self._night_ticket(selected, snapshot)
        amount = min(abs(selected["delta_usd"]), self.scope.max_order_usd)
        if selected["delta_usd"] > 0:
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

    async def _approved_ticket(self, selected, snapshot, request, theses, night: bool):
        """Build one ticket and run every check that precedes its reservation, or raise _NotSent or TicketRefused."""
        account, portfolio, positions, quotes, reconciled_at = snapshot
        if selected["target_usd"] > 0 and self.ledger.recent_fill_quantities(
                account.account_number, utc_now()-POSITION_LAG_GRACE):
            # This size follows from the broker's account total, which may trail the fill. A full exit does not need it.
            raise _NotSent("WAITING_ON_POSITION", "The account total may not include the last fill yet")
        if night and (why := self._held_back(night, "buy" if selected["delta_usd"] > 0 else selected["symbol"])):
            raise _NotSent("RISK_BLOCKED", why)
        intent = self._ticket(selected, snapshot, theses, night)
        if not night and (blocked := self._projected_caps(intent, snapshot, request)) is not None:  # The night was sized by them.
            raise _NotSent("RISK_BLOCKED", blocked)
        tradable, fractional, latest = await self.eligibility(account.account_number, intent)
        now = utc_now()
        orders, traded = self._used_today(now)
        recent_orders = self.ledger.orders_since(account.account_number, now - timedelta(minutes=1))
        loss_stopped = True  # Unknown while a holding cannot be marked; only buys depend on it.
        if self._can_mark(positions, quotes):
            pnl = self.ledger.mark_to_market_pnl(account.account_number, quotes)
            loss = self.audit.record_mixed_daily_pnl(
                account.account_number, trading_date(now, "all_day_hours").isoformat(), pnl["total_usd"], self.scope.max_daily_loss_usd,
                require_existing=orders > 0,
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
                                 daily_notional=traded, daily_orders=orders,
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
            reserving = sent = False
            lapses = self._lease_lapses
            self._judged = None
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
                    self._judged = allocation, snapshot, theses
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
                            symbol if allocation["night"] else  # It is not sold for that at night, so nothing is counted.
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
                                selected, snapshot, research_request, theses, allocation["night"])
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
                    if why := self._held_back(intent.night, "buy" if intent.side == "buy" else symbol):  # Nothing is awaited from here to the order.
                        raise _NotSent("RISK_BLOCKED", why)
                    reserving = True
                    self.ledger.reserve(account.account_number, self.authority_id, intent)
                    self._check(sending=True)
                    self.ledger.mark_submitting(ref, submitted_at=now, notional=notional)
                    self._check(sending=True)
                    # Named before it goes out: a lost answer or a STOP meanwhile must not hide it.
                    self.last_order = {"ref": ref, "text": f"{intent.side} {intent.symbol}, about ${notional:,.2f}"}
                    if intent.side == "sell":
                        self._exit_turns[intent.symbol] = next(self._next_turn)
                    reasons = [selected["exit_reason"]] if selected["exit_reason"] else []
                    # The quote is kept so that the cost of the fill can be measured later.
                    record = {"ref": ref, "reasons": reasons, "bid": quote.bid, "ask": quote.ask}
                    limit.reschedule(None)  # The broker call has its own limit, and cut off from here it could not be looked for.
                    self._sent, sent = ref, True
                    order = await self.broker.place_order(account.account_number, intent)
                    self.watch.observe(ref, order)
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
                    return self.unread()
                if sent and isinstance(exc, Exception) and self._unanswered(exc, record):
                    return {"status": "SETTLING", "submitted": False, "reasons": []}
                self.stop()
                # Any terminal or open binding already written is kept.
                state = next((row["state"] for row in self.ledger.unresolved(self.scope.account_number) if row["ref"] == ref), None)
                if sent and state == "submitting":
                    self.ledger.mark_unknown(ref)
                elif not sent and state is not None:
                    self.ledger.abandon_reserved(ref, unsent=True)
                self.audit.receipt("mixed_failure", "Mixed execution stopped; inspect unresolved orders",
                                   {"ref": ref, "error": type(exc).__name__}, "critical")
                raise
            finally:
                watcher.cancel()
                await asyncio.gather(watcher, return_exceptions=True)  # Its own end is no news, but a STOP at this moment is.
