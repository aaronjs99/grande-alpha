"""A live session that Android ended goes on by itself, within what the owner approved, never after he or a fault ended it, and
never beside another device."""

from __future__ import annotations

import asyncio
import contextlib
import copy
import json
import sqlite3
import sys
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from grande_alpha.domain import clock as engine_clock
from grande_alpha.domain.clock import utc_now
from grande_alpha.domain.policy import EASTERN
from grande_alpha.execution.candidate_profile import (
    candidate_template,
    save_candidate_document,
    validate_candidate,
)
from grande_alpha.execution.continuation import TRIES, WITHIN, forget_tries
from grande_alpha.execution.equity_ledger import LEASE_SECONDS, EquityLedger
from grande_alpha.execution.mixed_engine import MixedExecutionEngine
from grande_alpha.execution.process_lock import ProcessLock
from grande_alpha.execution.session_runtime import BrokerSessionRuntime, mixed_candidate_digest
from grande_alpha.execution.session_worker import SessionWorker
from grande_alpha.execution.worker_control import WorkerControlStore, WorkerPermission
from grande_alpha.execution.worker_ipc import LocalControlServer
from grande_alpha.execution.worker_status import left_behind, saved_live_session
from grande_alpha.interfaces import phone as phone_module
from grande_alpha.interfaces.phone import PhoneApp
from grande_alpha.persistence.store import AuditStore

from .common import before_the_night, record_order, require
from .night import _ticket
from .night_settling import NIGHT_TOOLS, _NightRobinhood
from .phone import _Shell
from .settling import _Adapter, _Robinhood

ACCOUNT = "FIXTURE-ACCOUNT"
AGAIN = "Android ended it again and again"


class _Phone:
    """One phone with an approved session. Each `start` is a new process, and `kill` ends one as Android does: without a word."""

    def __init__(self, directory: Path) -> None:
        directory.mkdir()
        self.directory, self.shell, self.checks, self.fault, self.call = directory, _Shell(), 0, None, None
        self.at = lambda _step: None  # What happens at each step of the continuation.
        self.paths = {"candidate_path": str(directory / "session-candidate.json"), "authorization_path": str(directory / "permit.json"),
                      "earnings_database": str(directory / "earnings.db"), "poll_seconds": 5}
        self.save()
        self.generation = asyncio.run(self.approve())
        self.start()

    def save(self, *, old: bool = False, **changes) -> str:
        """Write the setup, and return what an approval of it names. `old`: as version 0.30 saved it, without the night."""
        document = candidate_template()
        document["scope"].update(account_number=ACCOUNT, allowed_symbols=["TQQQ"], starts_at="2026-01-05T09:30:00-05:00", max_order_usd=10,
                                 max_exposure_usd=100, max_daily_notional_usd=100, max_daily_loss_usd=5, max_orders=5, max_orders_per_minute=1,
                                 max_quote_age_seconds=5, max_spread_bps=10, **changes)
        document["earnings_thresholds"] = dict.fromkeys(document["earnings_thresholds"], 1)
        document = before_the_night(document) if old else document
        save_candidate_document(Path(self.paths["candidate_path"]), document, overwrite=True)
        return mixed_candidate_digest(*validate_candidate(document))

    async def approve(self, **changes) -> int:
        digest = self.save(**changes)
        with contextlib.closing(WorkerControlStore(self.directory / "grande_alpha.db")) as control:
            worker = SessionWorker(control, BrokerSessionRuntime(self.directory, control=control))
            control.stop()
            control.review(account=ACCOUNT, scope_digest=digest, **self.paths)
            await worker.handle("authorize", {"phrase": f"AUTHORIZE {digest}", "withdraw_earlier": True})
            return control.start(digest).generation

    def start(self) -> None:
        self.app = PhoneApp(self.directory, self.shell)

    def ask(self, operation: str, **payload):
        return json.loads(self.app.answer(operation, json.dumps(payload)))

    def go_on(self, **asked) -> str:
        """Ask as the shell does after a restart. Returns the reason that the owner would hear."""
        try:
            answer = self.ask("app_continue", **asked)
        except RuntimeError as error:
            return str(error)
        if call := answer.get("call"):
            self.call = call
            return call["text"].split(". Nothing is checked")[0]
        return "" if answer["continued"] else "nothing to continue"

    def until(self, condition, message: str) -> None:
        deadline = time.monotonic() + 10
        while not condition():
            require(time.monotonic() < deadline, f"{message}: {self.shell.shown[-1:]} {self.shell.alerts} {self.shell.text}")
            time.sleep(.01)

    def kill(self, last: datetime | None = None, *, alive: bool = True) -> None:
        """End the engine, then put back the records that a killed process leaves. `last` is the time of its last check, and its
        hold on the account was renewed until then, or until now; without `alive` nothing tells how long it lived."""
        if self.app.working():
            self.ask("shutdown")
            self.until(lambda: not self.app.working() and not self.shell.services, "The engine did not end")
        with contextlib.closing(AuditStore(self.directory / "grande_alpha.db")) as audit:
            EquityLedger(audit)
        with contextlib.closing(sqlite3.connect(self.directory / "grande_alpha.db")) as db, db:
            db.execute("UPDATE worker_control SET running=1, generation=?", (self.generation,))
            db.execute("DELETE FROM equity_v1_engine_lease")
            if alive:
                expires = (last or utc_now()).astimezone(UTC) + timedelta(seconds=LEASE_SECONDS)
                db.execute("INSERT INTO equity_v1_engine_lease VALUES(?,'ended',?)", (ACCOUNT, expires.isoformat()))
        self.start()
        self.checks, self.call = 0, None
        self.shell.alerts.clear()
        self.shell.notices.clear()
        (self.directory / "phone-checks.db").unlink(missing_ok=True)
        if last:
            self.app.record_check({"at": last.isoformat(), "status": "NO_TICKET", "reasons": []})

    def forget(self) -> None:
        """No tries so far."""
        forget_tries(self.directory)

    @property
    def running(self) -> bool:
        return saved_live_session(self.directory)["running"]

    async def run(self, runtime: BrokerSessionRuntime, state, *, recover: bool) -> None:
        """In place of the engine: it checks, and could send an order, as often as its permission lets it."""
        require(recover, "The continuation began a new session")
        self.at("connecting")
        may = WorkerPermission(runtime.control, state.generation, lambda _digest: runtime.permit(state))
        runtime._running = True
        try:
            while may(state.scope_digest):
                self.checks += 1
                runtime.last_cycle = {"at": utc_now().isoformat(), "status": "NO_TICKET", "reasons": [], "order": None, "holdings": {}}
                if self.fault:
                    raise RuntimeError(self.fault)
                await asyncio.sleep(.01)
        finally:
            runtime._running = False


def _check_goes_on(phone: _Phone) -> None:
    """The gap is told once and without a sound, and nothing is asked of the owner."""
    now = utc_now()
    require(" on " in phone_module._told(now - timedelta(days=1)), "A time of an earlier day is told without its day")
    for last, told in ((None, "Android had ended GRANDE."), (now - timedelta(minutes=17), "No checks from ")):
        phone.forget()
        phone.kill(last)
        require(not phone.go_on(), "The session did not go on")
        phone.until(lambda: phone.shell.notices, "The owner was not told of the gap")
        title, text = phone.shell.notices[0]
        require(title == "Continued by itself" and told in text and phone.running, f"After a last check at {last} the owner reads {title}: {text}")
        require(phone.go_on() == "nothing to continue", "A second engine was started beside the first")
        time.sleep(.2)
        require(len(phone.shell.notices) == 1 and not phone.shell.alerts, f"The owner hears {phone.shell.alerts} and reads {phone.shell.notices}")
    # An order that went out in the last moment is still told, the one before is not.
    phone.forget()
    phone.kill(now)
    orders = [{"at": (now + timedelta(seconds=seconds)).isoformat(), "side": "buy", "symbol": "TQQQ", "dollars": 10 + seconds, "quantity": .1,
               "state": "filled", "night": False} for seconds in (-9, 1)]
    day = phone.app.app_day()
    with patch.object(phone.app, "app_day", lambda *_night: day | {"orders": orders}):
        phone.go_on()
        phone.until(lambda: phone.shell.alerts, "An order that nobody was told of stayed unknown")
    require(phone.shell.alerts == ["Order filled"] and "$11.00" in phone.shell.text, f"The owner hears {phone.shell.alerts}: {phone.shell.text}")
    # The page shows a start, not an alarm, while the shell says that it is under way.
    phone.kill()
    waits = [phone.ask("app_now", device={"continuing": continuing})["told"] for continuing in (True, False)]
    require([(told["words"], told["live"]) for told in waits] == [("Starting", True), ("Nobody is watching", False)], f"The page shows {waits}")
    # An approval of version 0.30 still counts after the update, for the day.
    phone.generation = asyncio.run(phone.approve(old=True))
    phone.kill()
    require(not phone.go_on(), "An approval of an earlier version did not go on")
    phone.until(lambda: phone.checks, "An approval of an earlier version did not go on")


def _check_stop_wins(phone: _Phone) -> None:
    """STOP at every step of a continuation: nothing goes out afterwards, nobody is alarmed, and nothing goes on later."""
    serve, permit = LocalControlServer.start, BrokerSessionRuntime.permit
    steps = ("before", "asking", "counted", "engine", "approval", "connecting", "running")

    def stop() -> None:
        phone.checks, stopped[:] = 0, [phone.ask("app_stop_fallback")["stopped"]]

    for step in steps:
        phone.forget()
        phone.kill(utc_now())
        stopped: list = []
        phone.at = lambda reached, step=step, stopped=stopped: stop() if reached == step and not stopped else None

        async def started(server) -> None:
            phone.at("engine")
            await serve(server)

        def permitted(runtime, state) -> bool:
            phone.at("approval")
            return permit(runtime, state)

        def hindrance() -> str:
            phone.at("asking")
            return ""

        def service(shell=phone.shell) -> None:
            phone.at("counted")
            type(shell).serve(shell)

        with (patch.object(LocalControlServer, "start", started), patch.object(BrokerSessionRuntime, "permit", permitted),
              patch.object(phone.shell, "hindrance", hindrance), patch.object(phone.shell, "serve", service)):
            phone.at("before")
            phone.go_on()
            if step == "running":
                phone.until(lambda: phone.checks > 2, "The session did not go on")
                stop()
            time.sleep(.2)
        require(stopped == [True] and phone.checks <= 1, f"STOP at the step '{step}' was followed by {phone.checks} checks")  # One may be on its way.
        phone.checks = 0
        phone.app.engine() and phone.ask("shutdown")
        phone.start()
        require(phone.go_on() == "nothing to continue" and not phone.checks and not phone.running and not phone.shell.alerts,
                f"After STOP at the step '{step}' the session went on later, or the owner hears {phone.shell.alerts}")
        phone.until(lambda: not phone.app.working() and not phone.shell.services, "The engine did not end")
    phone.at = lambda _step: None
    # STOP could not be saved, as on a full disk. This process at least does not go on.
    phone.forget()
    phone.kill()
    with patch("grande_alpha.interfaces.phone.stop_existing_worker", side_effect=RuntimeError("disk")), contextlib.suppress(RuntimeError):
        phone.ask("app_stop_fallback")
    require(phone.go_on() == "nothing to continue", "A session went on although the owner had pressed STOP")


def _check_never(phone: _Phone) -> None:
    """What ended the session, or took its approval away, also ends the wish to go on."""
    def blocked(name: str, reason: str) -> None:
        """The engine starts, but trades nothing, and the owner hears why."""
        phone.go_on()
        phone.until(lambda: phone.shell.alerts, f"{name}: the owner was not called")
        require(not phone.checks and not phone.running and not phone.shell.notices and phone.shell.alerts == ["Could not continue"] and reason in phone.shell.text,
                f"{name}: {phone.checks} checks, and the owner reads {phone.shell.notices} and hears {phone.shell.alerts} {phone.shell.text}")
        phone.ask("shutdown")
        phone.until(lambda: not phone.app.working(), "The engine did not end")
        phone.start()
        require(phone.go_on() == "nothing to continue", f"{name}: it was tried again")

    # It ended by itself for a fault or by the end of its time.
    for fault in ("Fixture fault", "The approved time window is over"):
        phone.forget()
        phone.kill()
        phone.fault = fault
        phone.go_on()
        phone.until(lambda: phone.shell.alerts, "The owner was not told of the end")
        phone.fault = None
        phone.ask("shutdown")
        phone.until(lambda: not phone.app.working(), "The engine did not end")
        phone.start()
        require(phone.go_on() == "nothing to continue", f"A session went on after: {fault}")

    phone.kill()
    with patch("grande_alpha.interfaces.phone.forget_sign_in", return_value={"stored_sign_in_removed": True}):  # Never the one of the computer that runs this.
        require(phone.ask("app_sign_out")["stored_sign_in_removed"], "Signing out failed")
    phone.start()
    require(phone.go_on() == "nothing to continue" and not phone.running, "A session went on after the owner had signed out")

    phone.forget()
    phone.kill()
    phone.save(expires_at=(utc_now() + timedelta(days=3)).isoformat())
    blocked("A changed setup", "changed")
    phone.save()
    phone.kill()
    with patch("grande_alpha.execution.mixed_engine.RULE_VERSION", 99):
        blocked("Another version of the rule", "changed")
    phone.kill()
    with contextlib.closing(sqlite3.connect(phone.directory / "grande_alpha.db")) as db, db:
        db.execute("UPDATE worker_control SET account='FIXTURE-OTHER'")
    blocked("Another account", "changed")
    phone.forget()
    phone.generation = asyncio.run(phone.approve())
    phone.kill()
    require(not phone.go_on(), "The same approval did not count again")
    phone.until(lambda: phone.checks, "The session did not go on")
    require(phone.ask("revoke", phrase=f"REVOKE {ACCOUNT}")["revoked"], "The approval could not be withdrawn")
    phone.ask("shutdown")
    phone.until(lambda: not phone.app.working(), "The engine did not end")
    phone.start()
    require(phone.go_on() == "nothing to continue", "A session went on after its approval was withdrawn")
    phone.kill()  # As if the phone had failed between the two halves of that withdrawal.
    blocked("A withdrawn approval", "revoked")

    phone.forget()
    phone.generation = asyncio.run(phone.approve(expires_at=(utc_now() + timedelta(seconds=1)).isoformat()))
    phone.kill()
    time.sleep(1)
    blocked("The end of the approval", "time")

    # What makes it impossible for now ends nothing. The owner is called by the shell, and can go on himself.
    phone.generation = asyncio.run(phone.approve())
    phone.forget()
    phone.kill()
    phone.shell.hindered = "Notifications are off"
    require(phone.go_on() == "Notifications are off" and phone.running, "A setting of Android was passed over")
    phone.shell.hindered = ""
    with ProcessLock(phone.directory / "app.lock"), patch("grande_alpha.interfaces.phone.START_SECONDS", .5):
        told = phone.go_on()
        require("engine does not answer" in told and phone.running and not phone.checks, f"It went on beside another engine: {told}")
    phone.until(lambda: not phone.shell.services, "The service stayed on without an engine")
    records = phone.directory / "grande_alpha.db"
    kept = records.read_bytes()
    records.write_bytes(b"damaged" * 999)
    require("could not be read" in phone.go_on() and not phone.app.working() and records.read_bytes() == b"damaged" * 999,
            "Damaged records were passed over, or repaired")
    records.write_bytes(kept)


def _check_tries(phone: _Phone) -> None:
    """Not again and again: after three short lives within an hour only the owner continues."""
    began = datetime.now(UTC)

    def live(minutes: float) -> str:
        """Android ends it, and it is asked to go on so many minutes after the first time."""
        phone.kill()
        with patch("grande_alpha.execution.continuation.utc_now", return_value=began + timedelta(minutes=minutes)):
            told = phone.go_on()
        if not told:
            phone.until(lambda: phone.checks, "The session did not go on")
        return told

    phone.forget()
    told = [live(minutes) for minutes in (0, 20, 50, 55, 300)]
    require(told == [""] * TRIES + [AGAIN] * 2 and phone.running and not phone.checks, f"Four short lives within an hour were answered by {told}")
    require(phone.ask("app_resume")["running"], "The owner could not continue it himself")
    require(live(310) == "", "The owner's own word did not begin a new count")
    phone.forget()
    told = [live(minutes) for minutes in (0, 20, WITHIN.seconds / 60, 61)]
    require(told == [""] * 4, f"Rare ends were taken for a fault: {told}")
    told = [live(minutes) for minutes in (62, 63)]
    require(told == [AGAIN] * 2, f"Three short lives within one hour were passed over: {told}")
    phone.forget()
    with patch("grande_alpha.interfaces.phone.LASTING", .1):
        told = []
        for minutes in range(5):
            told.append(live(minutes))
            time.sleep(.4)
    require(told == [""] * 5, f"A session that had lasted was counted as a short life: {told}")
    phone.kill()
    with patch("grande_alpha.execution.continuation._write", side_effect=sqlite3.OperationalError("database or disk is full")):
        require("disk is full" in phone.go_on() and not phone.app.working(), "A try that cannot be counted was made")


def _check_held(phone: _Phone) -> None:
    """After a restart of the phone, a long gap or Android's own Stop it is the owner who says that this phone goes on."""
    now, began = utc_now(), phone_module._elapsed
    for name, kill, uptime, asked, reason in (
            ("A long gap", {"last": now - timedelta(hours=3)}, None, {}, "GRANDE was off for 3 hours"),
            ("A restart of the phone", {"last": now - timedelta(minutes=5)}, 60, {}, "The phone was restarted"),
            ("A clock that was set back", {"last": now + timedelta(minutes=10)}, None, {}, "The phone's clock was set back"),
            ("A life that left no sign", {"alive": False}, None, {}, "GRANDE cannot tell when it last checked"),
            ("Android's own Stop", {}, None, {"ended_by_owner": True}, "You ended GRANDE in Android's list of active apps")):
        phone.forget()
        phone.kill(**kill)
        with patch("grande_alpha.interfaces.phone._elapsed", (lambda uptime=uptime: uptime) if uptime else began):
            for _time in range(2):  # The same again when the app is opened.
                told = phone.go_on(**asked)
                require(told == reason and phone.running and not phone.checks and not phone.shell.notices, f"{name}: {told}, {phone.checks} checks")
        require("Only one device may trade an account." in phone.call["text"], f"{name}: the call says {phone.call['text']}")
        require(phone.ask("app_resume")["running"], f"{name}: one tap did not go on")
        phone.until(lambda: phone.checks, f"{name}: the session did not go on")
    # Outside the day the call rings only while money is at risk. Else it waits without a sound and rings at the next opening.
    night, noon = (datetime(2026, 11, 4, hour, tzinfo=EASTERN) for hour in (2, 12))
    for name, at, held, quiet, again in (("At night", night, False, True, 27_000), ("By day", noon, False, False, 0),
                                         ("At night, something held", night, True, False, 0)):
        phone.forget()
        phone.kill(alive=False)
        if held:
            with contextlib.closing(sqlite3.connect(phone.directory / "grande_alpha.db")) as db, db:
                record_order(db, ACCOUNT, "held", "buy", .25, 80, (utc_now() - timedelta(hours=1)).isoformat())
        with patch("grande_alpha.interfaces.phone.utc_now", new=lambda at=at: at):
            phone.go_on()
        require((phone.call["quiet"], phone.call["again"]) == (quiet, again), f"{name}: {phone.call}")
    # Records that cannot be read at that moment prove nothing, so it rings.
    phone.forget()
    phone.kill(alive=False)
    unread = {"control_record": "unavailable", "held": [], "order_unresolved": False}
    with (patch("grande_alpha.interfaces.phone.utc_now", new=lambda: night),
          patch("grande_alpha.interfaces.phone.disconnected_worker_status", return_value=unread)):
        phone.go_on()
    require(phone.call["quiet"] is False, f"Unread records were taken for nothing at risk: {phone.call}")
    with contextlib.closing(sqlite3.connect(phone.directory / "grande_alpha.db")) as db, db:
        for table in ("equity_v1_fills", "equity_v1_dispatch", "equity_v1_intents"):
            db.execute(f"DELETE FROM {table}")


def _check_slow(phone: _Phone) -> None:
    """A phone that has just started is slow. It is not told that nothing trades, and the session goes on."""
    serve = LocalControlServer.start

    async def late(server) -> None:
        await asyncio.sleep(1.5)
        await serve(server)

    phone.forget()
    phone.kill()
    with patch("grande_alpha.interfaces.phone.START_SECONDS", .3), patch.object(LocalControlServer, "start", late):
        told = phone.go_on()
        require(not told and phone.shell.notices == [("Still starting", "GRANDE may trade.")] and not phone.shell.alerts,
                f"A slow start was told as {told!r}, {phone.shell.alerts} {phone.shell.notices}")
        phone.until(lambda: phone.checks and len(phone.shell.notices) == 2, "The slow start never traded")


class _Time:
    """A New York time that runs on from there, as the list `set_clock` takes."""

    def __init__(self, at: str) -> None:
        self.start, self.began = datetime.fromisoformat(f"2026-{at}").replace(tzinfo=EASTERN), time.monotonic()

    def __getitem__(self, _index) -> datetime:
        return (self.start + timedelta(seconds=time.monotonic() - self.began)).astimezone(UTC)

    def pass_(self, **delta) -> None:
        self.start += timedelta(**delta)


@contextlib.contextmanager
def _at(clock: _Time):
    """Every module of the engine and the phone takes its time from this clock."""
    real = engine_clock.utc_now
    with contextlib.ExitStack() as patches:
        for name, module in list(sys.modules.items()):
            if name.startswith("grande_alpha.") and getattr(module, "utc_now", None) is real:
                patches.enter_context(patch(f"{name}.utc_now", new=lambda: clock[0]))
        yield


class _Real(_Phone):
    """One phone with the real engine, records and adapter against a synthetic Robinhood, in a session that has checked."""

    def __init__(self, directory: Path, server: _Robinhood, clock: _Time, **limits) -> None:
        directory.mkdir()
        self.directory, self.shell, self.server, self.clock, self.call = directory, _Shell(), server, clock, None
        self.start()
        self.market(0.0)
        document = candidate_template()
        document["scope"].update(account_number="FIXTURE-1234", allowed_symbols=["TQQQ", "SQQQ"], starts_at="2026-01-05T09:30:00-05:00",
                                 max_order_usd=200, max_exposure_usd=400, max_daily_notional_usd=1000, max_daily_loss_usd=50, max_orders=9,
                                 max_orders_per_minute=5, max_quote_age_seconds=10, max_spread_bps=20, **limits)
        document["earnings_thresholds"] = dict.fromkeys(document["earnings_thresholds"], 10)
        self.ask("app_setup_save", document=document, poll_seconds=.25)
        self.ask("connect")
        review = self.ask("review", **self.app._paths(), poll_seconds=.25)
        self.ask("authorize", phrase=f"AUTHORIZE {review['scope_digest']}", withdraw_earlier=True)
        self.ask("start", scope_digest=review["scope_digest"], expected_generation=review["generation"])

    def market(self, change: float) -> None:
        """QQQ has run steadily up, down or nowhere for the last hour and a half; `change` is that of an hour."""
        mid = sum(self.server.prices["QQQ"]) / 2
        with contextlib.closing(sqlite3.connect(self.directory / "market_v1.db")) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS quote_samples (symbol TEXT NOT NULL, quote_at TEXT NOT NULL, mid REAL NOT NULL, "
                       "spread_bps REAL NOT NULL, PRIMARY KEY(symbol,quote_at))")
            db.execute("DELETE FROM quote_samples")
            db.executemany("INSERT INTO quote_samples VALUES('QQQ',?,?,1)", [
                ((self.clock[0] - timedelta(minutes=minute, seconds=2)).isoformat(), mid / (1 + change * minute / 60)) for minute in range(90, 0, -1)])

    def status(self) -> dict:
        return self.ask("status") if self.app.working() else {}

    def checked(self, *results: str) -> None:
        """Wait for a check with one of these results, or any, and for the phone to record it."""
        def seen() -> bool:
            with contextlib.suppress(RuntimeError):
                status = (self.status().get("last_cycle") or {}).get("status")
                return status in results if results else bool(status)
            return False

        self.until(seen, f"No check said {results}: {self.shell.shown[-1:]} {self.shell.text}")
        time.sleep(.2)

    def kill(self, *, dead: int = 40, at_once: Callable[[], None] = lambda: None) -> None:
        """Android ends it: the records and Robinhood stay as they are at this moment, and so many seconds pass."""
        records = self.directory / "grande_alpha.db"
        with contextlib.closing(sqlite3.connect(records)) as db, contextlib.closing(sqlite3.connect(":memory:")) as kept:
            db.backup(kept)
            broker = copy.deepcopy((self.server.orders, self.server.positions, self.server.cash, self.server.approvals))
            if self.app.working():
                self.ask("shutdown")  # What a killed process never does is undone below.
                self.until(lambda: not self.app.working() and not self.shell.services, "The engine did not end")
            kept.backup(db)
        self.server.orders, self.server.positions, self.server.cash, self.server.approvals = broker
        self.clock.pass_(seconds=dead)
        self.start()
        self.shell.alerts.clear()
        self.shell.notices.clear()
        at_once()

    def another(self, *, placed_by: str = "agentic", fills: bool = True) -> None:
        """Somebody else places an order in this account. The owner's own one ends without a fill here."""
        kept, self.server.fills = self.server.fills, fills and placed_by != "user"
        row = self.server.book("of-another", {"symbol": "TQQQ", "side": "buy", "type": "market", "dollar_amount": "20.00",
                                              "time_in_force": "gfd", "market_hours": "regular_hours"}, placed_by=placed_by)
        self.server.fills = kept
        if placed_by == "user":
            row |= {"agent_initiated": False, "state": "cancelled"}

    def stopped_for_another(self, sent: int, when: str) -> None:
        self.until(lambda: self.shell.alerts, f"{when}: nobody was called")
        require(self.shell.alerts == ["Another device has traded this account"] and not self.running and len(self.server.placed) == sent,
                f"{when}: the owner hears {self.shell.alerts} {self.shell.text}, running {self.running}, orders {self.server.placed}")
        self.ask("shutdown")
        self.until(lambda: not self.app.working(), "The engine did not end")
        require(self.go_on() == "nothing to continue" and len(self.server.placed) == sent, f"{when}: it went on")


@contextlib.contextmanager
def _robinhood(server: _Robinhood):
    with patch("grande_alpha.execution.session_runtime.RobinhoodMCPBroker", lambda **_options: server.adapter()):
        try:
            yield
        finally:
            for app in (server.phones or []):
                with contextlib.suppress(Exception):
                    app.ask("shutdown")
                    app.until(lambda app=app: not app.app.working(), "The engine did not end")


def _server(clock: _Time, kind: type[_Robinhood] = _Robinhood) -> _Robinhood:
    server = kind(clock)
    server.phones = []

    def adapter() -> _Adapter:
        made = _Adapter(server)
        if kind is _NightRobinhood:
            made.offered |= NIGHT_TOOLS
        return made

    server.adapter = adapter
    return server


def _check_alone(directory: Path) -> None:
    """Two engines never trade one account: a session that goes on stops when another agent has traded, before it sends anything."""
    for name, meanwhile, later in (("filled", {}, False), ("open", {"fills": False}, False), ("later", {}, True)):
        clock = _Time("11-04 11:00")
        server = _server(clock)
        with _robinhood(server), _at(clock):
            phone = _Real(directory / f"alone-{name}", server, clock)
            server.phones.append(phone)
            phone.checked("NO_TICKET")
            if later:
                phone.kill()
                require(not phone.go_on(), "A flat session did not go on")
                phone.until(lambda phone=phone: phone.shell.notices, "It did not go on")
                phone.checked("NO_TICKET")
                phone.another()
                phone.market(.006)
                phone.stopped_for_another(0, "An order of another agent while the continued session runs")
            else:
                phone.kill(at_once=lambda phone=phone, meanwhile=meanwhile: (phone.another(**meanwhile), phone.market(.006)))
                require(not phone.go_on(), "It did not start")
                phone.stopped_for_another(0, f"An order of another agent, {name}, while the app was off")
    # The owner's own order, and GRANDE's own, say nothing about another device.
    clock = _Time("11-04 11:00")
    server = _server(clock)
    with _robinhood(server), _at(clock):
        phone = _Real(directory / "alone-own", server, clock)
        server.phones.append(phone)
        phone.market(.006)
        phone.until(lambda: server.placed, "The rule did not buy")
        phone.checked("NO_TICKET")
        phone.kill(at_once=lambda: phone.another(placed_by="user"))
        require(not phone.go_on(), "It did not go on")
        phone.until(lambda: phone.shell.notices, "It did not go on")
        phone.market(-.006)
        phone.until(lambda: len(server.placed) == 2, f"The holding was not sold: {phone.shell.alerts} {phone.shell.text}")
        require(phone.running and set(phone.shell.alerts) <= {"Order filled"}, f"It stopped for an order of no other device: {phone.shell.text}")


def _check_told(directory: Path) -> None:
    """An order whose answer was lost just before the end is told once it is found, like any other."""
    clock = _Time("11-04 11:00")
    server = _server(clock)
    with _robinhood(server), _at(clock):
        server.answer, server.listed = "lost", False
        phone = _Real(directory / "lost", server, clock)
        server.phones.append(phone)
        phone.market(.006)
        phone.until(lambda: server.placed, "The rule did not buy")
        phone.checked("SETTLING")
        require(not phone.shell.alerts, f"An order without an answer was told: {phone.shell.alerts}")
        phone.kill(at_once=lambda: setattr(server, "listed", True))
        require(not phone.go_on(), "It did not go on")
        phone.until(lambda: "Order filled" in phone.shell.alerts, f"The order that was found was never told: {phone.shell.alerts} {phone.shell.notices}")
        require(phone.shell.alerts == ["Order filled"] and phone.running and len(server.placed) == 1, f"The owner hears {phone.shell.alerts}")
    # A new session says nothing about the checks of an earlier one.
    clock = _Time("11-04 11:00")
    server = _server(clock)
    with _robinhood(server), _at(clock):
        phone = _Real(directory / "stale", server, clock)
        server.phones.append(phone)
        phone.checked("NO_TICKET")
        phone.ask("stop")
        phone.ask("shutdown")
        phone.until(lambda: not phone.app.working(), "The engine did not end")
        clock.pass_(days=3)  # Saturday, so the next session does not check.
        review = phone.ask("review", **phone.app._paths(), poll_seconds=.25) if phone.ask("connect") else {}
        phone.ask("authorize", phrase=f"AUTHORIZE {review['scope_digest']}", withdraw_earlier=True)
        phone.ask("start", scope_digest=review["scope_digest"], expected_generation=review["generation"])
        phone.until(lambda: phone.status().get("phase") == "Waiting for market", "The session did not start")
        time.sleep(.5)
        phone.kill()
        require(not phone.go_on(), "It did not go on")
        phone.until(lambda: phone.shell.notices, "It did not go on")
        require(phone.shell.notices == [("Continued by itself", "Android had ended GRANDE.")], f"The owner reads {phone.shell.notices}")


def _check_resting(directory: Path) -> None:
    """A night order that rests when the app ends is cancelled, and the call says so where that fails."""
    def planned(engine, _request, _theses, _snapshot) -> dict:
        wanted = not engine.ledger.night_orders("FIXTURE-1234", engine.scope.starts_at)  # One order, once.
        return {"night": True, "held_without_data": {}, "wide_quotes": [], "rebalance_reviews": [
            {"symbol": "TQQQ", "review_rebalance": True, "delta_usd": 160.0, "target_usd": 160.0, "exit_reason": ""}] if wanted else []}

    # "unnumbered": the answer got lost, so GRANDE has no order number, and Robinhood lists the order only after the app has ended.
    for name, how, cancelling in (("continued", "go", "cancelled"), ("after a restart", "restart", "cancelled"),
                                  ("that Robinhood keeps", "restart", "error"), ("after STOP", "stop", "cancelled"),
                                  ("unnumbered after a restart", "restart", "cancelled"), ("unnumbered after STOP", "stop", "cancelled"),
                                  ("unnumbered and never listed", "stop", "unlisted")):
        clock = _Time("11-04 22:00")
        server = _server(clock, _NightRobinhood)
        if name.startswith("unnumbered"):
            server.answer, server.listed = "lost", False
        with (_robinhood(server), _at(clock), patch.object(MixedExecutionEngine, "_plan", planned),
              patch.object(MixedExecutionEngine, "_ticket", lambda *_arguments, clock=clock: replace(_ticket("buy", 2.0), created_at=clock[0])),
              patch("grande_alpha.execution.session_runtime.NIGHT_ORDER_END_SECONDS", 1.0),
              patch("grande_alpha.execution.session_runtime.NIGHT_ORDER_LOOK_SECONDS", .1),
              patch("grande_alpha.execution.session_runtime.NIGHT_ORDER_AGAIN", (.5,))):
            phone = _Real(directory / f"night-{name.replace(' ', '-')}", server, clock, night=True)
            server.phones.append(phone)
            phone.until(lambda server=server: server.resting(), f"No night order rests: {phone.status().get('last_cycle')}")
            time.sleep(.3)
            def meanwhile(server=server, cancelling=cancelling) -> None:
                server.cancelling, server.listed = cancelling, cancelling != "unlisted"

            phone.kill(at_once=meanwhile)
            server.cancels.clear()
            if how == "go":
                require(not phone.go_on(), "It did not go on")
                phone.until(lambda server=server: not server.resting(), "A continued session left the night order resting")
                require(phone.running and not phone.shell.alerts, f"The owner hears {phone.shell.alerts}")
                continue
            if how == "stop":  # The process ended while STOP was having the order cancelled.
                with contextlib.closing(sqlite3.connect(phone.directory / "grande_alpha.db")) as db, db:
                    db.execute("UPDATE worker_control SET running=0, generation=generation+1")
                told = phone.go_on()
                if cancelling == "unlisted":
                    require(phone.call and phone.call["title"] == "Night order may be open" and not phone.call["quiet"],
                            f"An order that may rest and cannot be found is told as {told}: {phone.call}")
                    continue
                require(told == "nothing to continue" and not server.resting() and server.cancels, f"{name}: it still rests: {told}")
                continue
            with patch("grande_alpha.interfaces.phone._elapsed", lambda: 1.0):
                told = phone.go_on()
            require(told == "The phone was restarted" and server.cancels, f"A resting order was not asked to end: {told}")
            open_still = "may still be open" in phone.call["text"]
            require(open_still is (cancelling == "error") is bool(server.resting()) and phone.call["quiet"] is not open_still,
                    f"{name}: {phone.call}")
            with contextlib.closing(sqlite3.connect(phone.directory / "grande_alpha.db")) as db:
                require(bool(left_behind(db)["night_order"]) is open_still, "The records and Robinhood differ")


def check_continuation(directory: Path) -> None:
    awake = phone_module._elapsed
    with (patch("grande_alpha.interfaces.phone.WATCH_SECONDS", .02), patch("grande_alpha.interfaces.phone.WAVE", 0),  # No further order is awaited.
          patch("grande_alpha.broker.oauth.data_dir", return_value=directory),
          patch("grande_alpha.interfaces.phone._elapsed", lambda: awake() + 1e7)):  # Up for long, as no restart is meant.
        phone = _Phone(directory / "phone")
        with (patch.object(BrokerSessionRuntime, "run", lambda *args, **options: phone.run(*args, **options)),
              # Without the calendar: the session is at work at any hour of any day.
              patch.object(BrokerSessionRuntime, "phase", property(lambda runtime: "Running" if runtime._running else "Idle")),
              patch.object(BrokerSessionRuntime, "market", property(lambda _runtime: {"night": False}))):
            try:
                for check in (_check_goes_on, _check_stop_wins, _check_never, _check_tries, _check_held, _check_slow):
                    phone.generation = asyncio.run(phone.approve()) if not phone.app.working() else phone.generation
                    check(phone)
            finally:
                with contextlib.suppress(Exception):
                    phone.ask("shutdown")
        for check in (_check_alone, _check_told, _check_resting):
            check(directory)
