"""Broker-backed mixed session used by the local worker."""

from __future__ import annotations

import asyncio
import contextlib
import json
import sqlite3
import uuid
from dataclasses import asdict
from datetime import datetime, timedelta
from pathlib import Path

from grande_alpha.broker import RobinhoodMCPBroker
from grande_alpha.broker.base import BrokerError, normalized_order_state, order_is_terminal
from grande_alpha.broker.oauth import SIGN_IN_SECONDS
from grande_alpha.configuration.config import data_dir
from grande_alpha.configuration.json_inputs import load_json
from grande_alpha.data.earnings_feed import (
    MAX_PRICE_SPREAD_BPS,
    AlphaVantageEarningsClient,
    EarningsObservationStore,
    load_api_key,
)
from grande_alpha.data.live_data import LiveDataService
from grande_alpha.domain.clock import utc_now
from grande_alpha.domain.market_models import Quote
from grande_alpha.domain.policy import (
    market_fields,
    market_stretch,
    next_opening,
    night_quiet,
    trading_day_began,
)
from grande_alpha.execution.authorization import (
    UserAuthorizationGate,
    create_authorization,
    revoke_authorization,
)
from grande_alpha.execution.candidate_profile import check_candidate_entries, validate_candidate
from grande_alpha.execution.day_records import buying_is_over
from grande_alpha.execution.equity_ledger import EquityLedger, ExecutionLeaseBusy, NightOrder, TicketDiffers
from grande_alpha.execution.mixed_engine import mixed_candidate_digest, note_money, run_cycles
from grande_alpha.execution.order_watch import OrderWatch
from grande_alpha.execution.production import build_production_engine
from grande_alpha.execution.read_retry import is_transient_read_error, read_with_backoff
from grande_alpha.execution.settling import (
    ACCEPTED_AGE,
    MINIMUM_AGE,
    OrderUnclear,
    Settling,
    approval_doubt,
    listing_age,
    look,
)
from grande_alpha.execution.standing import validate_contract
from grande_alpha.execution.worker_control import WorkerControlStore, WorkerPermission, WorkerState
from grande_alpha.execution.worker_ipc import failure_text
from grande_alpha.persistence.store import AuditStore
from grande_alpha.research.worker_research import WorkerResearch
from grande_alpha.strategy.choices import values
from grande_alpha.strategy.market import MarketHistory, market_input
from grande_alpha.strategy.mixed_portfolio import ETFS
from grande_alpha.strategy.past_years import approval_evidence

CONNECT_CLOSE_SECONDS = 12.0
CONNECT_AGAIN_SECONDS = 10.0
NIGHT_ORDER_END_SECONDS = 20.0  # How long an ending session looks for the end of its night order, and how often.
NIGHT_ORDER_LOOK_SECONDS = 2.0
NIGHT_ORDER_AGAIN = (4,)  # Seconds until the request to cancel is repeated then: it may have been lost, and there is little time.
NIGHT_ORDER_LATER_SECONDS = 60.0  # The pause between two looks after that, for as long as Robinhood may keep the order open.
ORDER_LAG = timedelta(minutes=5)  # Robinhood may list the end of a night order that ran out so much later.
ORDER_STATES = ("submitting", "unknown", "open")  # Sent, and its end is not known.
NEWER_SIGN_IN = "Another sign-in has taken over"
SETTING_SECONDS = 10.0  # So long may Robinhood take to say whether its trade approvals are on.
SETTING_READ_SECONDS = 300.0  # How soon a session sees that the owner has turned them off.


def _read_candidate(path: str, *, new: bool = False):
    """The setup of a file. A `new` one must also pass what the forms refuse; a session keeps what was once approved."""
    try:
        document = load_json(Path(path), max_bytes=65_536)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("Candidate file could not be read; check its path and that it is valid JSON") from error
    candidate = validate_candidate(document)
    if new:
        check_candidate_entries(document)
    return candidate


def _require_time_left(scope) -> None:
    if scope.expires_at is not None and scope.expires_at <= utc_now():
        raise RuntimeError("The time window of this setup has ended; set a later end")


def _reports_known(path: Path, stocks: set[str]) -> bool:
    """Whether a stock has an earnings report here, or a key with which reports come by themselves."""
    with contextlib.suppress(RuntimeError):
        return bool(load_api_key())
    if not path.is_file():
        return False
    with contextlib.closing(EarningsObservationStore(path)) as saved:
        return bool(saved.events_for_symbols(stocks))


def can_buy(directory: Path, reports: Path, scope, policy, thresholds, strategy) -> bool:
    """Whether anything can still be bought before the approval ends. The rule of the funds runs ahead with the last price, minute by minute."""
    now, week, stocks = utc_now(), timedelta(days=7), set(scope.allowed_symbols) - ETFS
    # Until then the limits do not renew: at night they do at 8 PM, and without the night nothing is bought before the opening.
    renewed = trading_day_began(now) + timedelta(days=1) if scope.night else next_opening(now)
    today = scope.expires_at is not None and scope.expires_at <= renewed
    if today and buying_is_over(directory, scope):
        return False
    if stocks and not (today and not _reports_known(reports, stocks)):
        return True  # Single stocks follow their earnings reports at any time.
    if strategy.name == "cash" or not ETFS & set(scope.allowed_symbols):
        return False
    if scope.expires_at is None or scope.expires_at - max(now, scope.starts_at) > week:
        return True
    source = LiveDataService(directory / "market_v1.db", None, None, scope, policy, thresholds, strategy=strategy)
    try:
        source._restore_bars(now)
        history, at = source._history("QQQ", now), max(now, scope.starts_at - week)
        price = history.points[-1][1] if history.points else 1.0
        stretch = market_stretch(now, scope.night)[0]
        while at < scope.expires_at:
            current, coming = market_stretch(at, scope.night)
            if current.kind == "closed":
                at = coming.starts_at
                continue
            if current != stretch and scope.night:
                history = MarketHistory()  # As the session does, the day and the night each collect their own prices.
            stretch = current
            quote = Quote("QQQ", price, price, price, at, at, at)
            history.add(at, price, 0, policy.max_spread_bps)
            _market, signal = market_input(source.stream, history, quote, at, policy)
            if (at >= scope.starts_at and source._rule_state(quote, history, signal, set())[0] == "ready"
                    and not (current.kind == "night" and night_quiet(at, scope.expires_at))):
                return True
            at += timedelta(minutes=1)
        return False
    finally:
        source.close()


class BrokerSessionRuntime:
    """Own the one broker transport used for review and autonomous execution."""

    def __init__(
        self, runtime_data_dir: Path | None = None, *,
        control: WorkerControlStore | None = None,
        broker_factory=None, contract_validator=validate_contract,
    ) -> None:
        self.data_dir = runtime_data_dir or data_dir()
        self.control = control
        self._broker_factory = broker_factory or (
            lambda interactive: RobinhoodMCPBroker(allow_interactive_auth=interactive)
        )
        self._contract_validator = contract_validator
        self.broker = None
        self._broker_context_seen = False
        self._broker_unavailable = False
        self.account_masked = ""
        self.approvals_required = False  # Robinhood asks the owner about each order.
        self._approvals_read = 0.0
        self._approvals_of: tuple[str, ...] = ()
        self._approvals_task: asyncio.Task | None = None
        self.coverage: dict = {}
        self.last_data_at: str | None = None
        self.last_cycle: dict = {}
        self.money: dict = {}  # What note_money keeps, by a Connect or by a session.
        self.research: WorkerResearch | None = None
        self._research_revision = 0
        self._running = False
        self._engine = None  # The engine of the last session.
        self._waiting = False
        self._order_watch: asyncio.Task | None = None  # It looks after the orders that are open while no session does.
        self.order_look = ""  # What that finds, in the words of a check, such as "SETTLING". Empty while nothing is looked for.
        self.ending_order = False  # No session runs and a night order is being cancelled, for the first seconds of that.
        self.orders_cancelled = False  # Night orders were left, and Robinhood's list then showed every one of them cancelled.
        self._connect_lock = asyncio.Lock()
        self._connect_task: asyncio.Task | None = None
        self._sign_in: object = None
        self._closing = False
        self._research_enable_lock = asyncio.Lock()

    @property
    def broker_context_seen(self) -> bool:
        return self._broker_context_seen or self.broker is not None

    @property
    def connected(self) -> bool:
        return bool(not self._closing and not self._broker_unavailable
                    and self.broker is not None and self.broker.connected)

    @property
    def market(self) -> dict:
        """The market as this session trades it. This is the one place that says whether it is day, night or closed, and until when."""
        return market_fields(utc_now(), self._running and self._engine.night)

    @property
    def phase(self) -> str:
        if self._running:
            return "Waiting for market" if self.market["kind"] == "closed" else "Running"
        if self.ending_order:
            return "Cancelling the night order"
        return "Waiting for Robinhood" if self._waiting else "Connected" if self.connected else "Idle"

    async def connect(self, authenticate: bool = True) -> dict:
        if self._closing:
            raise RuntimeError("The broker runtime is closing")
        mine = None
        if authenticate:  # Whoever asks again while a sign-in page is open has closed it, so its answer is not waited for.
            if getattr(self.broker, "sign_in_page_open", False) and self._connect_task and not self._connect_task.cancelling():
                self._connect_task.cancel()
            mine = self._sign_in = object()
        async with self._connect_lock:
            if self._closing:
                raise RuntimeError("The broker runtime is closing")
            if mine not in (None, self._sign_in):
                raise RuntimeError(NEWER_SIGN_IN)
            self._connect_task = asyncio.create_task(self._connect_once(authenticate))
            try:
                result = await self._connect_task
                if self._closing:
                    with contextlib.suppress(Exception):
                        await self._disconnect_broker()
                    raise RuntimeError("The broker runtime is closing")
                return result
            except asyncio.CancelledError:
                if mine in (None, self._sign_in) or asyncio.current_task().cancelling():
                    raise
                raise RuntimeError(NEWER_SIGN_IN) from None
            finally:
                self._connect_task = None

    def allow_reopen(self, allowed: bool) -> None:
        """Stop forbids reopening a lost connection until the next command that uses the broker."""
        if self.broker is not None:
            self.broker.allow_reopen(allowed)

    async def _connect_once(self, authenticate: bool) -> dict:
        if not self._running:
            self.allow_reopen(False)  # A lost connection gets a full connect, which may ask to sign in.
        if self.connected:
            self.allow_reopen(True)
            return {"connected": True, "accounts": await self._accounts(authenticate)}
        if self._running:
            raise RuntimeError("The live session is ending; connect again once it has stopped")
        await self._close_research()
        await self._disconnect_broker()
        self._broker_context_seen = True
        self.broker = self._broker_factory(authenticate)
        self._broker_unavailable = True
        try:
            await self._open(authenticate)
            accounts = await self._accounts(authenticate)
            self._broker_unavailable = False
            return {"connected": True, "accounts": accounts}
        except BaseException:
            with contextlib.suppress(Exception):
                await self._disconnect_broker()
            raise

    async def _open(self, authenticate: bool) -> None:
        """Open the connection, or open it again after a request that ended it. One that stands stays."""
        async with asyncio.timeout(SIGN_IN_SECONDS if authenticate else 30):
            await self.broker.connect()
        self._contract_validator(self.broker)

    async def _disconnect_broker(self) -> None:
        if self.broker is None:
            return
        self._broker_context_seen = True
        self._broker_unavailable = True
        async with asyncio.timeout(8):
            await self.broker.disconnect()
        # Retain this identity if teardown raises: its transport still owns cleanup.
        self.broker = None
        self._broker_unavailable = False

    async def _accounts(self, authenticate: bool) -> list[dict]:
        accounts = await read_with_backoff(self.broker.get_accounts)
        tradable = [account.account_number for account in accounts if account.agentic_allowed is True]
        # Each alone, as none needs what another one reads.
        for read in (lambda: self._read_approvals(*tradable), lambda: self._read_value(accounts), self._read_prices):
            try:
                # A session reads them at its first check, and a night order that is to be cancelled cannot wait, also after the first seconds.
                answered = self.control.current().running or self.order_look and self.control.left_behind().get("night_open") or await read()
            except Exception:
                answered = False
            if answered is False:  # Connect works without them, but a refusal, or no answer within the broker's limit, has ended the connection.
                await self._open(authenticate)
        return [{"masked": account.masked, "agentic_allowed": account.agentic_allowed is True}
                for account in accounts]

    async def _read_approvals(self, *accounts: str) -> bool:
        """Read whether Robinhood asks the owner about each order. That GRANDE does not know it holds nothing up, so False only
        says that an answer is missing."""
        broker, answers, self._approvals_of = self.broker, [], accounts
        for account in accounts:
            with contextlib.suppress(BrokerError, OSError):
                async with asyncio.timeout(SETTING_SECONDS):
                    answers.append(await broker.approvals_required(account))
        if {True, False} & {*answers}:  # Without an answer, what was read before still holds.
            self.approvals_required = True in answers
        self._approvals_read = asyncio.get_running_loop().time()
        return len(answers) == len(accounts)

    def approvals_due(self) -> bool:
        """Whether it is time to see if the owner has turned them off."""
        return self.approvals_required and self.connected and asyncio.get_running_loop().time() - self._approvals_read >= SETTING_READ_SECONDS

    def recheck_approvals(self) -> None:
        """Each status asks for this. While a session may send orders, only its own checks read the setting, between two orders."""
        if self.phase != "Running" and self.approvals_due() and (self._approvals_task is None or self._approvals_task.done()):
            self._approvals_task = asyncio.create_task(self._read_approvals(*self._approvals_of))

    async def _read_value(self, accounts: list) -> None:
        """The value of the reviewed account, or of the only one GRANDE could trade in, for the screens."""
        reviewed = self.control.current().account
        meant = [account.account_number for account in accounts
                 if (account.account_number == reviewed if reviewed else account.agentic_allowed is True)]
        account = meant[0] if len(meant) == 1 else ""
        note_money(self.money, account)  # What was read of another one goes, also if this one cannot be read.
        if account:
            note_money(self.money, account, portfolio=await self.broker.get_portfolio(account))

    async def _read_prices(self) -> None:
        """What a share of each fund costs, for the screens. It is the same for every account."""
        quotes = await self.broker.get_quotes(sorted(ETFS))
        note_money(self.money, self.money.get("account", ""),
                   quotes=(quote for quote in quotes.values() if quote.spread_bps <= MAX_PRICE_SPREAD_BPS))

    async def _verify_live_account(self, account_number: str) -> None:
        """Refuse an account that the order checks would refuse, before anything is approved for it."""
        accounts = [account for account in await read_with_backoff(self.broker.get_accounts)
                    if account.account_number == account_number]
        if len(accounts) != 1 or accounts[0].agentic_allowed is not True:
            # The name of the field comes first, as in the refusals of the setup, so that the phone's page finds it.
            raise RuntimeError("Robinhood account number: none of your accounts that allow Agentic trading has this number; check it")
        if accounts[0].state != "active" or accounts[0].account_type.lower() != "cash":
            raise RuntimeError("Live sessions need an active cash account. Robinhood reports this one as inactive or "
                               "of another type, such as margin, so every order would be blocked")
        self.account_masked = accounts[0].masked
        await self._read_approvals(account_number)

    async def review(self, payload: dict) -> dict:
        scope, policy, thresholds, strategy = _read_candidate(payload["candidate_path"], new=True)
        _require_time_left(scope)
        strategy.check_poll(payload.get("poll_seconds", 5))
        if not self.connected:
            await self.connect(True)
        await self._verify_live_account(scope.account_number)
        return {
            "account": scope.account_number,
            "account_masked": self.account_masked,
            "scope_digest": mixed_candidate_digest(scope, policy, thresholds, strategy),
            "allowed_symbols": list(scope.allowed_symbols),
            "limits": {key: value for key, value in asdict(scope).items()
                       if key.startswith("max_")},
            "allocation_policy": asdict(policy),
            "earnings_thresholds": thresholds,
            "loss_recovery": {"unit": scope.loss_recovery_unit, "delay": scope.loss_recovery_delay},
            "starts_at": scope.starts_at.isoformat(),
            "expires_at": scope.expires_at.isoformat() if scope.expires_at else None,
            "replaces_approval": self._holds_other_approval(
                Path(payload["authorization_path"]), mixed_candidate_digest(scope, policy, thresholds, strategy)),
            "approvals_required": self.approvals_required,
            "can_buy": can_buy(self.data_dir, Path(payload["earnings_database"]), scope, policy, thresholds, strategy),
            "night": scope.night,
            "evidence": approval_evidence(scope.allowed_symbols, strategy, policy, night=scope.night),
            "strategy": strategy.as_dict(),
            "strategy_label": strategy.label,
            "strategy_values": values(strategy, policy.min_regime_confidence),  # As its sliders show them.
            "orders_submitted": False,
        }

    @staticmethod
    def _holds_other_approval(path: Path, scope_digest: str) -> bool:
        """Whether the permit file still approves other limits, dates or another account."""
        try:
            saved = load_json(path, max_bytes=32_768)
        except (OSError, ValueError):
            return False  # Approval reports a permit file that cannot be read.
        return (isinstance(saved, dict) and saved.get("schema_version") == 2
                and saved.get("revoked_at") is None and saved.get("scope_digest") != scope_digest)

    def _check_reviewed_candidate(self, state: WorkerState):
        scope, policy, thresholds, strategy = _read_candidate(state.candidate_path)
        if scope.account_number != state.account or mixed_candidate_digest(scope, policy, thresholds, strategy) != state.scope_digest:
            raise RuntimeError("The setup, the account or GRANDE's trading rule changed after the review; review and approve again")
        _require_time_left(scope)
        strategy.check_poll(state.poll_seconds)
        return scope, policy, thresholds, strategy

    def permit(self, state: WorkerState) -> bool:
        self._check_reviewed_candidate(state)
        try:
            return UserAuthorizationGate(Path(state.authorization_path), state.account)(state.scope_digest)
        except FileNotFoundError:
            raise RuntimeError("No saved approval was found; review and authorize this session first") from None

    def authorize(self, state: WorkerState, *, withdraw_earlier: bool = False) -> dict:
        """Record an approval whose exact phrase the caller has already verified."""
        self._check_reviewed_candidate(state)
        if withdraw_earlier and self._holds_other_approval(Path(state.authorization_path), state.scope_digest):
            revoke_authorization(Path(state.authorization_path))
        try:
            saved = load_json(Path(state.authorization_path), max_bytes=32_768)
        except (FileNotFoundError, ValueError):
            saved = None
        # A damaged permit, a revoked one, or one from version 0.17, which lasted at most seven days, is
        # spent whatever it covered: create_authorization retains it as a backup. Every other mismatch,
        # such as an active permit for another scope, stays fatal.
        spent = not isinstance(saved, dict) or (
            saved.get("schema_version") == 1 and "terms" in saved
            or saved.get("schema_version") == 2 and saved.get("revoked_at") is not None)
        if not spent and self.permit(state) is True:
            return {"authorized": True, "scope_digest": state.scope_digest,
                    "already_approved": True}
        create_authorization(Path(state.authorization_path), state.account, state.scope_digest)
        self.permit(state)
        return {"authorized": True, "scope_digest": state.scope_digest,
                "already_approved": False}

    def revoke(self, state: WorkerState) -> None:
        if not state.account:
            raise RuntimeError("No reviewed account to revoke")
        revoke_authorization(Path(state.authorization_path))

    def research_status(self) -> dict:
        return self.research.status() if self.research is not None else {
            "enabled": False, "running": False, "phase": "Off",
            "bridge_path": None, "orders_available": False, "paper": None,
        }

    async def enable_research(self, state: WorkerState) -> dict:
        async with self._research_enable_lock:
            return await self._enable_research_once(state)

    async def _enable_research_once(self, state: WorkerState) -> dict:
        if self._running or bool(self.control and self.control.current().running):
            raise RuntimeError("Research connections are unavailable during a live trading session")
        if not state.account or not self.connected:
            raise RuntimeError("Review a connected Agentic account before enabling research")
        return await self._research_service().enable(state.account)

    def _research_service(self) -> WorkerResearch:
        if self.research is None:
            def record(summary: str, severity: str = "info", category: str = "agent_research",
                       payload=None) -> None:
                audit = AuditStore(self.data_dir / "grande_alpha.db")
                try:
                    audit.receipt(category, summary, payload, severity)
                finally:
                    audit.close()

            self.research = WorkerResearch(
                self.broker, self.data_dir / "agent-mcp.db", log=record,
                execution_active=lambda: self._running or bool(self.control and self.control.current().running),
            )
        return self.research

    async def start_paper_research(self, state: WorkerState, payload: dict) -> dict:
        current = self.control.current() if self.control is not None else state
        if self._running or current.running:
            raise RuntimeError("Paper research cannot run alongside the live trading session")
        if current.generation != state.generation:
            raise RuntimeError("Worker control changed before paper research could start")
        research = self._research_service()
        research.check_paper_start()
        if payload["source"] == "demo":
            research.prepare(None)
            return research.start_paper(payload)
        if not self.connected:
            raise RuntimeError("Connect an account before using broker quotes")
        broker = self.broker
        revision = (self._research_revision, research._revision)
        available = await read_with_backoff(broker.get_accounts)
        accounts = ([account for account in available if account.account_number == state.account]
                    if state.account else [account for account in available if account.agentic_allowed is True])
        current = self.control.current() if self.control is not None else state
        if (current.generation != state.generation or current.running or self._running
                or research is not self.research or broker is not self.broker or not self.connected
                or revision != (self._research_revision, research._revision)):
            raise RuntimeError("Paper research start was cancelled because the worker or research state changed")
        if len(accounts) != 1:
            raise RuntimeError("Broker-quote paper needs one unambiguous eligible account; check broker setup")
        research.check_paper_start()
        research.prepare(accounts[0])
        return research.start_paper(payload)

    async def stop_paper_research(self) -> dict:
        self._research_revision += 1
        return await self.research.stop_agent() if self.research is not None else self.research_status()

    def disable_research(self) -> dict:
        self._research_revision += 1
        return self.research.disable() if self.research is not None else self.research_status()

    async def stop_research(self) -> dict:
        self._research_revision += 1
        return await self.research.stop() if self.research is not None else self.research_status()

    async def _close_research(self) -> None:
        self._research_revision += 1
        research, self.research = self.research, None
        if research is not None:
            await research.close()

    def recovery_ack(self, state: WorkerState) -> dict:
        if not state.account:
            raise RuntimeError("No reviewed account")
        audit = AuditStore(self.data_dir / "grande_alpha.db")
        try:
            changed = audit.acknowledge_loss_recovery(state.account)
        finally:
            audit.close()
        return {"recovery_pause_cleared": changed, "daily_loss_reset": False}

    def unresolved_orders(self, state: WorkerState) -> list[dict]:
        if not state.account:
            raise RuntimeError("No reviewed account")
        audit = AuditStore(self.data_dir / "grande_alpha.db")
        try:
            return EquityLedger(audit).unresolved_tickets(state.account)
        finally:
            audit.close()

    async def resolve_order(self, state: WorkerState, ref: str, *, absent: bool = True, order_id: str = "") -> dict:
        """Record an uncertain order as absent only when nothing at the broker could be it, or as the order with that id.

        The caller has verified that trading is stopped and that a person typed the
        exact phrase. A provider may omit our reference, so its absence proves nothing.
        Without `absent` and an id it changes nothing and tells which order the owner may recognise.
        """
        if not self.connected:
            raise RuntimeError("Connect the broker before resolving an order")
        ticket = next((row for row in self.unresolved_orders(state) if row["ref"] == ref), None)
        if ticket is None:
            raise ValueError("No unresolved order has that reference")
        if ticket["state"] == "reserved":
            raise ValueError("That order does not need this; the next session releases it")
        age = utc_now() - datetime.fromisoformat(ticket["submitted_at"])
        if ticket["order_id"] is not None and age < ACCEPTED_AGE:
            return {"resolved": False, "ref": ref, "reasons": [
                "The broker accepted this order, so it may still appear or fill; start trading again, "
                "or try this a day after it was sent"]}
        if age < MINIMUM_AGE:
            return {"resolved": False, "ref": ref, "reasons": [
                "The attempt is under a minute old and may not be listed by the broker yet"]}
        audit = AuditStore(self.data_dir / "grande_alpha.db")
        owner = f"resolve-{uuid.uuid4()}"
        try:
            ledger = EquityLedger(audit)
            # The lease keeps an engine from starting while the evidence is read.
            ledger.acquire_lease(state.account, owner, now=utc_now(), ttl_seconds=120)
            try:
                try:
                    async with asyncio.timeout(60):
                        found = await look(self.broker, ledger, ticket, state.account)
                except (ConnectionError, TimeoutError, OSError, BrokerError):
                    return {"resolved": False, "ref": ref, "reasons": ["Broker orders and holdings could not be read"]}
                doubt, offered = approval_doubt(ticket, found.approval), found.offered
                reasons = [*found.reasons, *(["The broker has this order; start trading to reconcile it"] if found.own else []),
                           *(["Robinhood still waits for your answer to this order; its app shows it"] if found.approval == "pending" else []),
                           *([f"{doubt}; try this again a day after it was sent"] if doubt and age < ACCEPTED_AGE else []),
                           *(["An order at night may rest for hours; try this again 15 minutes after it was sent"] if age < listing_age(ticket) else [])]
                if order_id and (offered is None or offered.order_id != order_id):
                    return {"resolved": False, "ref": ref, "reasons": ["That order no longer fits; look it up again"]}
                if not order_id and (reasons or not absent):
                    return {"resolved": False, "ref": ref, "reasons": reasons, "offer": offered and {
                        "order_id": offered.order_id, "symbol": offered.symbol, "side": offered.side, "state": offered.state,
                        "dollar_amount": ticket["dollar_amount"], "quantity": offered.cumulative_quantity or offered.quantity,
                        "created_at": offered.created_at.isoformat()}}
                current = self.control.current()
                if (current.running or current.generation != state.generation
                        or not ledger.lease_active(state.account, owner, now=utc_now())):
                    raise RuntimeError("Worker control changed while the order was checked; try again")
                evidence = {**ticket, "orders_checked": found.orders, "positions_checked": found.positions, "doubt": doubt}
                with audit.transaction():
                    if order_id:
                        with contextlib.suppress(TicketDiffers):  # A night order is taken over with any terms, to be cancelled.
                            ledger.observe(state.account, ref, offered, observed_at=utc_now(), ours=True)
                        audit.receipt("mixed_order_resolved", "User recognised an order at the broker as the uncertain one", evidence, "warning")
                    else:
                        ledger.resolve_absent(state.account, ref)
                        audit.receipt("mixed_order_resolved", "User recorded an uncertain order as absent at the broker", evidence, "warning")
            finally:
                ledger.release_lease(state.account, owner)
        finally:
            audit.close()
        await self._drop_order_watch()  # A look that began before knows nothing of this answer,
        self.look_after_orders()  # and a night order that was recognised may still be open.
        return {"resolved": True, "ref": ref, "state": "taken_over" if order_id else "resolved_absent", "doubt": doubt,
                "counts_toward_daily_limits": True}

    async def cleanup_report(self, state: WorkerState) -> dict:
        """Report what is still known after a stop. It claims a cancellation only if the order list showed it."""
        report = {
            "broker_verified": False,
            "local_records_verified": None,
            "broker_check_required": bool(
                state.account or state.scope_digest or state.candidate_path or state.authorization_path
                or state.earnings_database or state.running or self._running or self.broker_context_seen
            ),
            "orders_cancelled": self.orders_cancelled,
            "open_order_ids": [],
            "positions": [],
            "local_unresolved_references": [],
            "warning": "Broker orders and holdings require direct confirmation",
        }
        if not report['broker_check_required']:
            # No reviewed scope or broker transport existed for this worker.
            # This says nothing about external accounts or historical holdings.
            report['warning'] = ''
            return report
        if not state.account:
            return report
        try:
            audit = AuditStore(self.data_dir / "grande_alpha.db")
            try:
                ledger = EquityLedger(audit)
                report["local_unresolved_references"] = [
                    row["ref"] for row in ledger.unresolved(state.account)
                ]
            finally:
                audit.close()
            report['local_records_verified'] = True
        except (OSError, RuntimeError, ValueError) as error:
            report['local_records_verified'] = False
            report["warning"] = f"Local execution records need review: {error}"
        if not self.connected:
            return report
        try:
            async with asyncio.timeout(6):
                orders = await self.broker.get_orders(state.account)
                positions = await self.broker.get_positions(state.account)
            report["open_order_ids"] = [order.order_id for order in orders if not order_is_terminal(order)]
            report["positions"] = [
                {"symbol": position.symbol, "quantity": position.quantity}
                for position in positions if position.quantity > 0
            ]
            report["broker_verified"] = True
            report["warning"] = (
                "Open orders or holdings remain at the broker" if report["open_order_ids"] or report["positions"]
                else "No open orders or holdings were observed at the broker"
            )
        except (ConnectionError, TimeoutError, OSError, RuntimeError, ValueError):
            pass
        return report

    async def _recover_engine(self, engine, authority_id: str, state: WorkerState) -> None:
        """Wait out only the stale lease left by a prior process crash."""
        deadline = asyncio.get_running_loop().time() + 35
        while True:
            current = self.control.current()
            if not current.running or current.generation != state.generation:
                raise RuntimeError("Recovery was stopped before the old lease expired")
            self.permit(current)
            try:
                engine.recover(authority_id)
                return
            except ExecutionLeaseBusy:
                if asyncio.get_running_loop().time() >= deadline:
                    raise RuntimeError("Account lease did not expire during recovery") from None
                await asyncio.sleep(0.5)

    async def _connect_again(self, state: WorkerState) -> None:
        """Connect a resumed session and check its account. It waits out an outage as a running one does, until Stop or
        until its approval or approved time ends."""
        since = utc_now().isoformat()
        self._waiting = True
        try:
            while True:
                current = self.control.current()
                if not current.running or current.generation != state.generation:
                    raise RuntimeError("The session was stopped before Robinhood could be reached")
                self.permit(state)
                try:
                    await self.connect(False)
                    await self._verify_live_account(state.account)
                    return
                except Exception as error:
                    if not is_transient_read_error(error):
                        raise
                self.last_cycle = {"status": "READ_UNAVAILABLE", "submitted": False, "reasons": [],
                                   "at": utc_now().isoformat(), "unread_since": since}
                await asyncio.sleep(CONNECT_AGAIN_SECONDS)
        finally:
            self._waiting = False

    async def run(self, state: WorkerState, *, recover: bool) -> None:
        if self.control is None:
            raise RuntimeError("The worker runtime requires a durable control store")
        await self._drop_order_watch()  # From here on the session looks after a night order, as soon as it stands.
        self.orders_cancelled, self._engine = False, None
        try:
            await self._run(state, recover=recover)
        finally:  # Also of a session that never began: an earlier one may have left a night order.
            self.look_after_orders()
            while self.ending_order:
                await asyncio.sleep(.05)

    async def _run(self, state: WorkerState, *, recover: bool) -> None:
        await self.stop_research()
        if recover:
            await self._connect_again(state)
        else:
            if not self.connected:
                await self.connect()
            await self._verify_live_account(state.account)
        self.permit(state)
        scope, policy, thresholds, strategy = self._check_reviewed_candidate(state)
        with contextlib.ExitStack() as resources:
            audit = AuditStore(self.data_dir / "grande_alpha.db")
            resources.callback(audit.close)
            ledger = EquityLedger(audit)
            resources.callback(ledger.close)
            earnings = EarningsObservationStore(Path(state.earnings_database))
            resources.callback(earnings.close)
            try:
                key, _storage = load_api_key()
            except RuntimeError:
                earnings_client = None
            else:
                earnings_client = AlphaVantageEarningsClient(key, timeout_seconds=10)
            source = LiveDataService(
                self.data_dir / "market_v1.db", self.broker, earnings, scope, policy,
                thresholds, earnings_client=earnings_client, strategy=strategy,
                blind_minutes=lambda: ledger.blind_minutes(scope.account_number),
            )
            resources.callback(source.close)
            engine = build_production_engine(
                self.broker, ledger, audit, scope, policy, thresholds,
                authorization_permit=Path(state.authorization_path), earnings_store=earnings, strategy=strategy,
            )
            engine.authorization_gate = WorkerPermission(
                self.control, state.generation, engine.authorization_gate,
            )
            engine.money = self.money
            authority_id = audit.active_standing_for_scope(state.scope_digest)
            if recover:
                if authority_id is None:
                    raise RuntimeError("Previously running authority is unavailable for recovery")
                engine.alone_since = ledger.away_since(scope.account_number)  # Read before this process takes the lease.
                await self._recover_engine(engine, authority_id, state)
            else:
                if authority_id is not None:
                    audit.stop_standing(authority_id)
                engine.arm()
            self.coverage = {}
            self.last_data_at = None
            self.last_cycle = {}
            self._engine, self._running = engine, True
            try:
                async def observed_snapshot() -> dict:
                    if self.approvals_due():
                        await self._read_approvals(scope.account_number)
                    snapshot = await source.snapshot()
                    self.coverage = snapshot["coverage"]
                    self.last_data_at = utc_now().isoformat()
                    return snapshot

                def record_cycle(result: dict) -> None:
                    now, before, unread = utc_now().isoformat(), self.last_cycle, result.get("status") == "READ_UNAVAILABLE"
                    if before and market_stretch(datetime.fromisoformat(before["at"]), scope.night)[1].starts_at <= utc_now():
                        before = {}  # Only an outage of the same day, or of the same night, goes on.
                    without, state = before.get("without") or {}, self.coverage.get("rule_state") or "ready"
                    failed = engine.failures()
                    lacks = result.get("unsold", {}) | dict.fromkeys(() if state in {"ready", "later"} else ("signal", "QQQ") if state == "no_prices" else ("signal",), "")
                    self.last_cycle = {
                        "status": str(result.get("status", "COMPLETED")),
                        "submitted": result.get("submitted") is True,
                        "reasons": [str(reason) for reason in result.get("reasons", [])],
                        "at": now,
                        "spare_cash": engine.spare_cash,
                        # Kept until the next order, so that a desktop that asks rarely still sees it.
                        "order": engine.order_told(),
                        # The request goes on waiting while a check cannot read it.
                        "wants_yes": result.get("status") == "WAITING_FOR_YES" or unread and before.get("wants_yes") is True,
                        "holdings": ledger.inventory(scope.account_number),
                        # Only Details on this device show what Robinhood itself said; interfaces/cli leaves it out.
                        "failed": failed and failed | {"said": engine.said},
                        "unread_since": (before.get("unread_since") or now) if unread else None,
                        "outlook": result.get("outlook") or {},
                        # What has been missing, since when and why: a way to sell a holding, a price of QQQ, a signal of the rule.
                        "without": without if unread else {name: [without.get(name, [now])[0], cause] for name, cause in lacks.items()},
                    }

                await run_cycles(
                    engine,
                    observed_snapshot,
                    poll_seconds=state.poll_seconds,
                    cycle_reporter=record_cycle,
                )
            finally:
                self._running = False
                if engine.last_order is not None:  # Also one that was still on its way when the session ended.
                    self.last_cycle = {**self.last_cycle, "order": engine.order_told()}

    def look_after_orders(self) -> None:
        """Begin to look after the orders without a known end while no session runs, unless that is under way. Without one, nothing happens."""
        try:
            if self._order_watch is not None and not self._order_watch.done():
                return
            strays, left = self._engine.watch.strays if self._engine is not None else {}, self.control.left_behind()
            self.ending_order = bool(strays or left.get("night_open"))
            if self.ending_order or left["order_unresolved"]:
                self.order_look = "SETTLING"
                self._order_watch = asyncio.create_task(self._watch_orders(dict(strays)))
        except Exception as error:  # It must not hide why the session ended.
            failure_text("end of the last order", error)  # It writes worker.log.

    async def _watch_orders(self, strays: dict[str, NightOrder]) -> None:
        """Look after every order without a known end, as a session does: one without an answer is found or proves absent, one of the
        night is cancelled, and one of the day is only read. Every few seconds at first, then every minute, until the end is known,
        only the owner can tell it, or nothing can change any more. `ending_order` is set while a night order may end in the first
        seconds.

        The stop is saved and no engine may trade any more. A connection that is missing is opened for this, without asking anybody
        to sign in.
        """
        clock = asyncio.get_running_loop().time
        try:
            with contextlib.ExitStack() as resources:
                audit = AuditStore(self.data_dir / "grande_alpha.db")
                resources.callback(audit.close)
                ledger = EquityLedger(audit)
                # Each account has one at most, because no other order goes out beside it.
                nights = {order.account: order for order in (*strays.values(), *(order for order in reversed(ledger.night_orders(None, utc_now())) if order.open))}
                # The day's order only where the owner has approved the account, last or now.
                approved = {self.control.current().account, self._engine.scope.account_number if self._engine is not None else ""}
                looks = {account: (OrderWatch(self.broker, ledger, audit, account, again=NIGHT_ORDER_AGAIN), Settling(self.broker, ledger, audit, account))
                         for account in dict.fromkeys((*nights, *(account for account in approved if ledger.unresolved_tickets(account, ORDER_STATES))))}
                for order_id, order in strays.items():
                    looks[order.account][0].strays[order_id] = order
                deadline, cancelled, told = clock() + NIGHT_ORDER_END_SECONDS, [], dict.fromkeys(looks, "SETTLING")
                while looks:
                    for index, (account, (watch, settling)) in enumerate([*looks.items()]):
                        over = False
                        try:  # Whatever fails is tried again at the next look.
                            async with asyncio.timeout((deadline-clock())/(len(looks)-index) if self.ending_order else NIGHT_ORDER_LATER_SECONDS):
                                told[account] = await self._look_after(watch, settling)
                        except OrderUnclear:  # It is noted, and the owner is told.
                            over = True
                        except Exception:
                            pass
                        order, ended = nights.get(account), watch.night_order() is None and not watch.strays
                        if over or self._is_over(ledger, watch, settling, told[account]):
                            del looks[account]
                        if order is not None and (ended or account not in looks or self.ending_order and clock() >= deadline):
                            left = self._note_end(audit, ledger, order, ended)
                            if ended or account not in looks:
                                del nights[account]
                                cancelled.append(ended and left.rest > 0 and "cancel" in normalized_order_state(watch.last_state))
                    if self.ending_order and clock() > deadline + 5:  # The computer slept, so nothing was tried in that time.
                        deadline = clock() + NIGHT_ORDER_END_SECONDS
                    # What waits for the owner's yes is not at the market, so there is nothing to end.
                    self.ending_order = self.ending_order and clock() < deadline and any(told[account] != "WAITING_FOR_YES" for account in nights)
                    self.orders_cancelled = not nights and bool(cancelled) and all(cancelled)
                    self.order_look = next((state for state in ("WAITING_FOR_YES", "SETTLING", "WAITING_ON_ORDER") if state in {told[account] for account in looks}), "")
                    if looks:
                        await asyncio.sleep(min(NIGHT_ORDER_LOOK_SECONDS, deadline-clock()) if clock() < deadline else NIGHT_ORDER_LATER_SECONDS)
                if strays:  # Their end is known, so another STOP does not look for it again.
                    self._engine.watch.strays = {}
        except Exception as error:
            failure_text("end of the last order", error)
        finally:
            self.ending_order, self.order_look = False, ""

    @staticmethod
    def _is_over(ledger: EquityLedger, watch: OrderWatch, settling: Settling, told: str) -> bool:
        """Whether nothing is left to look for in this account, or nothing can change any more."""
        ticket, night, now = next(iter(ledger.unresolved_tickets(watch.account, ORDER_STATES)), None), watch.night_order(), utc_now()
        if ticket is None:
            return not watch.strays or now >= max(order.until for order in watch.strays.values()) + ORDER_LAG
        if night is not None and night.order_id is not None:
            return now >= night.until + ORDER_LAG
        return told != "WAITING_FOR_YES" and now >= settling.out_since(ticket) + ACCEPTED_AGE

    @staticmethod
    def _note_end(audit: AuditStore, ledger: EquityLedger, order: NightOrder, ended: bool) -> NightOrder:
        """Write down how a night order stands at the end of the first seconds, or when its end is known."""
        left = next(row for row in ledger.night_orders(order.account, order.submitted_at) if row.ref == order.ref)
        if left.state == "resolved_absent":
            return left  # Its absence has a receipt of its own.
        with contextlib.suppress(sqlite3.Error):  # A full disk must not keep another order open.
            audit.receipt("mixed_night_end", f"The night order to {left.text} "
                          + ("has ended" if ended else f"may still be open at the broker until {left.until.isoformat()}"),
                          {"ref": left.ref, "state": left.state, "filled": left.filled}, "warning" if ended else "critical")
        return left

    async def _look_after(self, watch: OrderWatch, settling: Settling) -> str:
        """Look once, as a session does before it trades, and tell in its words how the order stands."""
        if not self.connected and not self.research_status()["running"]:  # A new connection would end a paper run.
            await self.connect(False)
            self.allow_reopen(False)
        if not self.connected:
            raise ConnectionError("Robinhood is not connected")
        watch.broker = settling.broker = self.broker  # A Connect meanwhile replaces it, too.
        looked = None
        with contextlib.suppress(TicketDiffers):  # Its number is known now, and that is all that it takes to cancel it.
            looked = await settling.step()
        if looked is None or watch.strays:
            await settling.unlisted(await watch.settle())
        return looked["status"] if looked else "WAITING_ON_ORDER"

    async def _drop_order_watch(self) -> None:
        task, self._order_watch = self._order_watch, None
        if task is not None and not task.done():
            task.cancel()
            await asyncio.wait({task})

    async def close(self) -> None:
        self._closing = True
        await self._drop_order_watch()
        if self._approvals_task is not None:
            self._approvals_task.cancel()
        task = self._connect_task
        if task is not None and not task.done():
            task.cancel()
            done, _ = await asyncio.wait({task}, timeout=CONNECT_CLOSE_SECONDS)
            if not done:
                # Keep the same owner fenced until its cancelled Connect unwinds.
                raise RuntimeError("The broker connection is still closing; retry cleanup shortly")
        async with asyncio.timeout(CONNECT_CLOSE_SECONDS), self._connect_lock:
            await self._close_research()
            with contextlib.suppress(Exception):
                await self._disconnect_broker()
