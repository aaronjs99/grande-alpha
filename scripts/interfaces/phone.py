"""Answers for the page of the phone app, which runs the same worker inside its own process.

The Android shell passes each request of its page to `PhoneApp.answer`. Names that begin with "app_" are answered
from this phone's files; every other name goes to the worker unchanged, over the same local channel that the desktop
uses. The shell itself answers what only Android knows, such as battery and notification settings. In return it offers
`serve`, `show`, `alert` and `rest` for Android's visible service and its notifications, `hindrance` for a setting of
Android that no live session may run under, `browse` for the sign-in page, and `read`, `write` and `remove` for the
encrypted store.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import sqlite3
import threading
import time
import webbrowser
from collections import defaultdict
from collections.abc import Iterator
from contextlib import closing, contextmanager, suppress
from datetime import UTC, date, datetime, timedelta
from datetime import time as clock_time
from decimal import Decimal
from pathlib import Path
from typing import Any

import keyring
import keyring.backend
import keyring.errors

from grande_alpha.broker.oauth import forget_sign_in
from grande_alpha.configuration.atomic_files import write_text_atomic
from grande_alpha.configuration.json_inputs import load_json
from grande_alpha.data.earnings_feed import EarningsObservationStore
from grande_alpha.domain.policy import EASTERN, session_bounds
from grande_alpha.execution.candidate_profile import (
    SESSION_FIELDS,
    candidate_template,
    check_candidate_entries,
    example_candidate,
    save_candidate_document,
    validate_candidate,
)
from grande_alpha.execution.worker_control import MAX_POLL_SECONDS
from grande_alpha.execution.worker_ipc import LocalControlClient
from grande_alpha.execution.worker_process import keep_log, launch_worker, run_worker
from grande_alpha.execution.worker_status import (
    broker_silent,
    disconnected_worker_status,
    leftover_text,
    refused_order,
    saved_live_session,
    session_end,
    stop_existing_worker,
)
from grande_alpha.strategy.registry import strategy_catalog

LAUNCHING = {"connect", "research_paper_start", "revoke", "recovery_ack", "resolve_order"}  # All that needs no session.
STARTING, ENDING = {"start", "app_resume"}, {"stop", "shutdown", "revoke", "app_stop_fallback"}
EXIT_SECONDS = 15
WATCH_SECONDS = 5
CHECK_GAP = 7  # Minutes; the slowest allowed rhythm is six.
IDLE_EXIT = 1800  # Seconds. A connection that nobody uses should not keep the phone awake.
SECONDS = {"status": 3, "stop": 8, "connect": 300, "review": 300, "resolve_order": 90}
# What the engine's texts say for a PC, and what a phone has instead of its command line, user guide and log file.
PHONE_WORDS = (
    (r"; stop trading, then see 'session resolve-order'", ". Choose Resolve the order on the Today page"),
    (r"; see '[^']*' in the user guide|[.;] [Ss]ee worker\.log", ""),
    (r" in the app or `session stop`, or continue it with `session resume`", ", or continue it on the Today page"),
    (r"The local worker refused startup; inspect [^\"]*",
     "GRANDE's engine did not start. Try again, or restart the phone. If neither helps, GRANDE's records on this phone may be damaged"),
    (r"The local worker did not become available; inspect [^\"]*", "GRANDE's engine does not answer. Try again in a minute"),
    (r"The local worker is running; use session shutdown, then forget the sign-in",
     "GRANDE's engine has not ended yet. Try again in a moment"),
)


def _for_phone(text: str) -> str:
    for of_the_pc, of_the_phone in PHONE_WORDS:
        text = re.sub(of_the_pc, of_the_phone, text)
    return text


def _elapsed() -> float:
    """Seconds on a clock that nobody can set and that, where the system has one, also counts sleep."""
    return time.clock_gettime(time.CLOCK_BOOTTIME) if hasattr(time, "CLOCK_BOOTTIME") else time.monotonic()


class PhoneKeyring(keyring.backend.KeyringBackend):
    """Keep the sign-in in the shell's store, which encrypts it with a key that never leaves Android's own keystore."""

    priority = 1

    def __init__(self, store: Any) -> None:
        super().__init__()
        self.store = store

    def get_password(self, service: str, username: str) -> str | None:
        return self.store.read(f"{service}\n{username}")

    def set_password(self, service: str, username: str, password: str) -> None:
        self.store.write(f"{service}\n{username}", password)

    def delete_password(self, service: str, username: str) -> None:
        if not self.store.remove(f"{service}\n{username}"):
            raise keyring.errors.PasswordDeleteError("No such record")


class PhoneBrowser(webbrowser.BaseBrowser):
    """Open the sign-in page in the phone's own browser."""

    def __init__(self, shell: Any) -> None:
        super().__init__()
        self.shell = shell

    def open(self, url: str, new: int = 0, autoraise: bool = True) -> bool:
        return bool(self.shell.browse(url))


class _Worker(threading.Thread):
    """The worker in a thread of this process, with the exit code that `launch_worker` asks for."""

    def __init__(self, directory: Path, recover_existing: bool) -> None:
        super().__init__(name="grande-worker", daemon=True)
        self.directory, self.recover_existing = directory, recover_existing
        self.code: int | None = None

    def run(self) -> None:
        self.code = 1
        self.code = run_worker(self.directory, recover_existing=self.recover_existing)

    def poll(self) -> int | None:
        return None if self.is_alive() else self.code


def _plain(value: Any) -> Any:
    """Money and dates in the page's own types."""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, date):
        return value.isoformat()
    raise TypeError(f"{type(value).__name__} is not an answer")


class _Watch(threading.Thread):
    """Keep the notification true, record the checks for the day's line, and call the owner when it matters."""

    def __init__(self, app: PhoneApp, worker: _Worker) -> None:
        super().__init__(name="grande-watch", daemon=True)
        self.app, self.shell, self.worker = app, app.shell, worker
        self.status: dict = {}  # The worker's last answer.
        self.troubles: dict[str, float | None] = {}  # When each one began, or None once the owner was told.
        self.refused = 0.0  # When Robinhood last refused an order.
        self.known: set[str] = set()  # The times of the orders and loss stops that are no news to the owner.
        with suppress(Exception):  # Damaged records must not keep the watch from starting.
            day = app.app_day()
            self.known = {past["at"] for past in (*day["orders"], day["loss"]) if past}

    def run(self) -> None:
        try:
            while self.worker.is_alive():
                try:
                    self.look()
                except Exception:  # One failure must not end the alarms.
                    logging.exception("The watch over the worker missed a round")
                self.worker.join(WATCH_SECONDS)
            if self.status.get("running") and not self.app.ended:  # It did not get as far as telling how the session ended.
                self.shell.alert("GRANDE stopped", "The engine ended during a live session. Open GRANDE and check Robinhood.")
        finally:
            self.shell.rest()

    def look(self) -> None:
        before = self.status
        try:
            self.status = status = self.app.client.request("status", {}, timeout_seconds=SECONDS["status"])
        except Exception:  # Starting, ending or busy; the page says so if it lasts.
            if before.get("running"):
                self.trouble("GRANDE does not answer", "The engine has not answered for a minute during your live session, so perhaps "
                             "nothing is checked, bought or sold. Open GRANDE. If this lasts, use the Robinhood app.", minutes=1)
                self.shell.show(self.headline())
            return
        self.troubles.pop("GRANDE does not answer", None)
        cycle, running = status["last_cycle"], status["running"]
        checked = cycle.get("at") != (before.get("last_cycle") or {}).get("at")
        if running:
            self.find_troubles(status, checked)
        else:
            self.troubles.clear()
            if before.get("running") and status["phase"] != "Stopped" and not self.app.ended:
                self.shell.alert("GRANDE stopped trading", _for_phone(session_end(status)) or
                                 "The session has ended. Holdings and open orders stay at Robinhood and are no longer managed.")
        self.shell.show(self.headline())
        self.tell_orders(cycle.get("order"))
        if running and checked and "at" in cycle:
            self.app.record_check(cycle)
        if running or (status["research"] or {}).get("running"):
            self.app.used = _elapsed()
        elif _elapsed() - self.app.used > IDLE_EXIT:
            self.app.client.request("shutdown", {}, timeout_seconds=30)

    def headline(self) -> str:
        status = self.status
        if status["running"]:
            trouble = next((title for title, since in reversed(self.troubles.items()) if since is None), status["phase"])
            if not (at := status["last_cycle"].get("at")):
                return f"Real money. {trouble}"
            at = datetime.fromisoformat(at).astimezone()
            return f"Real money. {trouble}, last check {at:%H:%M}" + ("" if at.date() == datetime.now(at.tzinfo).date() else f" on {at:%A}")
        if ((status["research"] or {}).get("paper") or {}).get("active"):
            return "Paper run with virtual money"
        return leftover_text(status) or ("Connected, not trading" if status["connected"] else "Not trading")

    def trouble(self, title: str, text: str | bool | None, *, minutes: int = 0) -> None:
        """Tell the owner once, when it has lasted that long. Without a text it is over."""
        if not text:
            self.troubles.pop(title, None)
            return
        since = self.troubles.setdefault(title, _elapsed())
        if since is not None and _elapsed() - since >= minutes * 60:
            self.troubles[title] = None
            self.shell.alert(title, text)

    def find_troubles(self, status: dict, checked: bool) -> None:
        looking, cycle = status["phase"] == "Running", status["last_cycle"]
        refused, order = refused_order(status), cycle.get("order")
        self.trouble("GRANDE has stopped checking", looking and not checked and
                     "There was no check for seven minutes during your live session. Nothing is bought or sold meanwhile, not even to "
                     "limit a loss. Open GRANDE, or use the Robinhood app.", minutes=CHECK_GAP)
        self.trouble("Android holds GRANDE back", self.shell.hindrance())
        if refused:
            self.refused = _elapsed()
        # A check that asked for no order says nothing about it. So it is over once an order went out, or after a while.
        if refused or order and order["at"] not in self.known or _elapsed() - self.refused > CHECK_GAP * 60:
            self.trouble("Robinhood refuses an order", refused)
        self.trouble("Robinhood cannot be reached", broker_silent(status) and
                     "GRANDE has had no answer for five minutes. It can neither buy nor sell.")
        self.trouble("This phone's clock is slow", looking and (status.get("data_coverage") or {}).get("clock_slow") and
                     "Current quotes cannot be used, so GRANDE can neither buy nor sell. Set the clock now.", minutes=2)
        self.trouble("An order waits at Robinhood", looking and cycle.get("status") == "WAITING_ON_ORDER" and
                     "It has been open for five minutes. Until it ends, GRANDE sends no other order, not even a sale. Look at it in the "
                     "Robinhood app.", minutes=5)
        with suppress(sqlite3.Error), self.app.records() as db:
            loss = loss_stop(db, status["account"])
            self.trouble("Loss stop reached", loss and loss["today"] and loss["at"] not in self.known and
                         f"Nothing is bought for the rest of the day. GRANDE can still sell what it holds.{after_today(loss)}")

    def tell_orders(self, last: dict | None) -> None:
        """One message for all orders since the last look."""
        if not last or last["at"] in self.known:
            return
        sent = []
        with suppress(Exception):  # Without its records, the last order is told alone.
            sent = [order for order in self.app.app_day()["orders"] if order["at"] not in self.known]
        self.known |= {last["at"], *(order["at"] for order in sent)}
        orders = [f"{order['side']} {order['symbol']}, about ${order['dollars']:,.2f}" for order in sent] or [last["text"]]
        self.shell.alert("Order sent" if len(orders) == 1 else f"{len(orders)} orders sent",
                         f"{'; '.join(orders)}. Check the fill in the Robinhood app.")


def loss_stop(db: sqlite3.Connection, account: str) -> dict | None:
    """What the last loss stop still holds back: all buying of its day, then buying until its pause ends or is cleared."""
    row = db.execute("SELECT loss_day,paused_at,eligible_at,cleared_at FROM loss_recovery WHERE account_number=?", (account,)).fetchone()
    if row is None:
        return None
    day, at, until, cleared_at = row
    now = datetime.now(UTC)
    today = day == now.astimezone(EASTERN).date().isoformat()
    paused = cleared_at is None and (until is None or datetime.fromisoformat(until) > now)
    return {"at": at, "today": today, "paused": paused, "until": until} if today or paused else None


def after_today(loss: dict) -> str:
    """What today's loss stop still holds back on later days."""
    if not loss["paused"]:
        return ""
    if not loss["until"]:
        return " After today, buying stays off until you clear the pause in GRANDE."
    until = datetime.fromisoformat(loss["until"])
    if until.astimezone(EASTERN).date() <= datetime.now(EASTERN).date():
        return ""
    until = until.astimezone()
    return f" After today, buying stays off until {until:%B} {until.day}, {until:%Y at %H:%M}."


class PhoneApp:
    def __init__(self, directory: Path, shell: Any) -> None:
        self.directory, self.shell = Path(directory), shell
        self.candidate = self.directory / "session-candidate.json"
        self.settings = self.directory / "phone.json"
        self.client = LocalControlClient(self.directory)
        self.used = _elapsed()  # The last request of the page, or the last moment of a run.
        self.ended = False  # The owner has ended trading himself, so its end is no alarm.
        self._launching = threading.Lock()

    def prepare(self) -> None:
        """Connect the parts that Android provides; once, before the first answer."""
        self.directory.mkdir(parents=True, exist_ok=True)
        keep_log(self.directory)
        keyring.set_keyring(PhoneKeyring(self.shell))
        webbrowser.register("android", None, PhoneBrowser(self.shell), preferred=True)

    def answer(self, operation: str, payload: str) -> str:
        """The page's one entrance: JSON in, JSON out. A failure's text is shown to the owner."""
        request = json.loads(payload)
        self.used = _elapsed()
        if operation in STARTING | ENDING:
            self.ended = operation in ENDING
        own = getattr(self, operation, None) if operation.startswith("app_") else None
        try:
            return _for_phone(json.dumps(own(**request) if own else self.worker(operation, request), default=_plain, allow_nan=False))
        except Exception as error:  # A file's name is private and says nothing to the owner, so only the system's reason is shown.
            raise RuntimeError(_for_phone(getattr(error, "strerror", None) or str(error))) from error

    def worker(self, operation: str, payload: dict) -> dict:
        if operation in {"authorize", "start"}:
            self._require_android()
        client = self._launch(recover=False) if operation in LAUNCHING else self.client
        return client.request(operation, payload, timeout_seconds=SECONDS.get(operation, 30))

    def _launch(self, *, recover: bool) -> LocalControlClient:
        def start(directory: Path, recover_existing: bool) -> _Worker:
            if living := self.engine():
                living.join(.5)  # It may be about to end.
                if living.is_alive():
                    return living  # It is only too busy to answer at once, and a second one could not open the records.
            # Android ends an app without a visible service at will, so the service comes first.
            self.shell.serve()
            worker = _Worker(directory, recover_existing)
            watch = _Watch(self, worker)  # Before the engine, so that every order of the engine is news.
            worker.start()
            watch.start()
            return worker

        with self._launching:
            return launch_worker(self.directory, recover_existing=recover, start=start)

    def _require_android(self) -> None:
        if hindrance := self.shell.hindrance():
            raise RuntimeError(hindrance)

    @staticmethod
    def engine() -> _Worker | None:
        """The worker that lives in this process."""
        return next((thread for thread in threading.enumerate() if isinstance(thread, _Worker)), None)

    def working(self) -> bool:
        return self.engine() is not None

    @contextmanager
    def _checks(self) -> Iterator[sqlite3.Connection]:
        path = self.directory / "phone-checks.db"
        try:
            with closing(sqlite3.connect(path, timeout=5)) as db, db:
                db.execute("CREATE TABLE IF NOT EXISTS checks (began TEXT, ended TEXT, number INTEGER, status TEXT, reasons TEXT)")
                yield db
        except sqlite3.OperationalError:
            raise
        except sqlite3.DatabaseError:  # Damaged. It holds nothing but the day's line, so the next check begins a new one.
            path.unlink(missing_ok=True)
            raise

    def record_check(self, cycle: dict) -> None:
        """Equal checks in a row make one line. A longer silence starts a new line, so that a gap can be seen."""
        reasons = json.dumps(cycle["reasons"])
        with self._checks() as db:
            last = db.execute("SELECT rowid,ended,status,reasons FROM checks ORDER BY rowid DESC LIMIT 1").fetchone()
            quiet = last and datetime.fromisoformat(cycle["at"]) - datetime.fromisoformat(last[1]) > timedelta(minutes=CHECK_GAP)
            if last and not quiet and last[2:] == (cycle["status"], reasons):
                db.execute("UPDATE checks SET ended=?, number=number+1 WHERE rowid=?", (cycle["at"], last[0]))
            else:
                db.execute("INSERT INTO checks VALUES(?,?,1,?,?)", (cycle["at"], cycle["at"], cycle["status"], reasons))
                db.execute("DELETE FROM checks WHERE ended<?", ((datetime.now(UTC) - timedelta(days=7)).isoformat(),))

    # ---- Answers from this phone's files ----

    def app_saved_status(self) -> dict:
        return disconnected_worker_status(self.directory, absent=not self.working()) | {"working": self.working()}

    def app_stop_fallback(self) -> dict:
        return stop_existing_worker(self.directory)

    def app_resume(self) -> dict:
        """Continue the saved session after Android ended the app; the worker checks its approval again."""
        if not saved_live_session(self.directory)["running"]:
            raise RuntimeError("No saved session is marked running; review and start a new one")
        self._require_android()
        return self._launch(recover=True).request("status", {}, timeout_seconds=30)

    def app_sign_out(self) -> dict:
        deadline = time.monotonic() + EXIT_SECONDS
        while self.working() and time.monotonic() < deadline:  # The page has just asked the worker to exit.
            time.sleep(.05)
        return forget_sign_in()

    def _paths(self) -> dict:
        return {"candidate_path": str(self.candidate), "authorization_path": str(self.directory / "mixed-authorization.json"),
                "earnings_database": str(self.directory / "earnings.db")}

    def app_setup_read(self) -> dict:
        document = load_json(self.candidate, max_bytes=65_536) if self.candidate.is_file() else candidate_template()
        poll_seconds = 5
        with suppress(OSError, ValueError):
            poll_seconds = load_json(self.settings, max_bytes=4_096)["poll_seconds"]
        try:
            ready = check_candidate_entries(document)
        except ValueError:
            ready = False
        return {"document": document, "poll_seconds": poll_seconds, "ready": ready, "strategies": strategy_catalog(),
                "example": example_candidate(), **self._paths()}

    def app_setup_save(self, document: dict, poll_seconds: float) -> dict:
        for key, label, kind in sorted(SESSION_FIELDS, key=lambda field: field[2] == "time"):  # The order on the page.
            value = document["scope"].get(key)
            if kind in {"number", "integer"}:
                whole = kind == "integer"
                if isinstance(value, bool) or not isinstance(value, int if whole else (int, float)) or value <= 0:
                    raise ValueError(f"{label}: enter a positive {'whole ' if whole else ''}number")
            elif not value and key != "expires_at":
                raise ValueError(f"{label}: fill in this field")
        if isinstance(poll_seconds, bool) or not isinstance(poll_seconds, (int, float)) or not .25 <= poll_seconds <= MAX_POLL_SECONDS:
            raise ValueError(f"Seconds between checks: enter 0.25 to {MAX_POLL_SECONDS}")
        check_candidate_entries(document)
        _, _, _, profile = validate_candidate(document)
        profile.check_poll(poll_seconds)
        save_candidate_document(self.candidate, document, overwrite=True)
        write_text_atomic(self.settings, json.dumps({"poll_seconds": poll_seconds}), overwrite=True)
        paths = self._paths()
        EarningsObservationStore(Path(paths["earnings_database"])).close()  # Review asks for it, also without a report.
        return {"ready": True, "poll_seconds": poll_seconds, **paths}

    def records(self) -> closing[sqlite3.Connection]:
        """GRANDE's own records, only for reading."""
        db = sqlite3.connect(f"{(self.directory / 'grande_alpha.db').resolve().as_uri()}?mode=ro", uri=True, timeout=5)
        db.row_factory = sqlite3.Row
        return closing(db)

    def app_day(self) -> dict:
        """Today at the stock exchange as GRANDE recorded it; Robinhood's own records prevail."""
        now = datetime.now(UTC)
        today = now.astimezone(EASTERN).date()
        opens_at, closes_at = session_bounds(now, "regular_hours")
        following = next(bounds for days in range(1, 15) if (bounds := session_bounds(
            datetime.combine(today + timedelta(days=days), clock_time(12), tzinfo=EASTERN), "regular_hours"))[0] < bounds[1])
        opened = opens_at < closes_at
        midnight = datetime.combine(today, clock_time(), tzinfo=EASTERN).astimezone(UTC).isoformat()
        checks = []
        with suppress(sqlite3.Error), self._checks() as db:  # Orders and limits are shown also without the line.
            checks = [{"from": began, "to": ended, "count": number, "status": status, "reasons": json.loads(reasons)}
                      for began, ended, number, status, reasons in db.execute(
                          "SELECT * FROM checks WHERE ended>=? ORDER BY rowid", (midnight,))]
        found = {"now": now.isoformat(), "opens_at": opens_at.isoformat() if opened else None,
                 "closes_at": closes_at.isoformat() if opened else None,
                 "next_opens_at": (opens_at if opened and now < opens_at else following[0]).isoformat(),
                 "checks": checks, "orders": [], "held": [], "last_order_at": None, "limits": None, "used": None,
                 "approval": None, "poll_seconds": None, "account": None, "loss": None}
        if not (self.directory / "grande_alpha.db").is_file():
            return found
        with self.records() as db:
            tables = {name for (name,) in db.execute("SELECT name FROM sqlite_master")}
            state = db.execute("SELECT * FROM worker_control WHERE id=1").fetchone() if "worker_control" in tables else None
            if state is None or not state["account"]:
                return found
            found["account"] = state["account"]
            with suppress(OSError, ValueError):  # The setup file may have been edited or removed since its review.
                scope = load_json(Path(state["candidate_path"]), max_bytes=65_536)["scope"]
                found |= {"poll_seconds": state["poll_seconds"],
                          "approval": {name: scope[name] for name in ("starts_at", "expires_at")},
                          "limits": {name: scope[name] for name in scope if name.startswith("max_")}}
            if "equity_v1_fills" not in tables:
                return found
            account = state["account"]
            found["loss"] = loss_stop(db, account)
            held: dict[str, list[float]] = defaultdict(lambda: [0., 0.])
            for fill in db.execute("SELECT symbol,side,quantity,price,fee FROM equity_v1_fills WHERE account=? "
                                   "ORDER BY executed_at,execution_id", (account,)):
                shares, cost = held[fill["symbol"]]
                if fill["side"] == "buy":
                    held[fill["symbol"]] = [shares + fill["quantity"], cost + fill["quantity"] * fill["price"] + fill["fee"]]
                else:
                    left = max(0., shares - fill["quantity"])
                    held[fill["symbol"]] = [left, cost * left / shares if shares else 0.]
            found["held"] = [{"symbol": symbol, "quantity": shares, "cost": cost}
                             for symbol, (shares, cost) in sorted(held.items()) if round(shares, 6)]
            why = {order["ref"]: order["reasons"] for (order,) in (
                (json.loads(payload),) for (payload,) in db.execute(
                    "SELECT payload_json FROM receipts WHERE category='mixed_order'"))} if "receipts" in tables else {}
            sent = db.execute(
                "SELECT i.ref,i.state,i.payload,d.submitted_at,d.notional,TOTAL(f.quantity) AS filled,"
                "TOTAL(f.quantity*f.price) AS paid FROM equity_v1_dispatch d JOIN equity_v1_intents i ON i.ref=d.ref "
                "LEFT JOIN equity_v1_fills f ON f.ref=d.ref WHERE i.account=? AND i.state NOT IN ('reserved','abandoned') "
                "GROUP BY d.ref ORDER BY d.submitted_at", (account,)).fetchall()
        found["last_order_at"] = sent[-1]["submitted_at"] if sent else None
        sent = [order for order in sent if order["submitted_at"] >= midnight]
        found["used"] = {"orders": len(sent), "traded": sum(order["notional"] for order in sent)}
        for order in sent:
            ticket = json.loads(order["payload"])
            found["orders"].append({
                "at": order["submitted_at"], "side": ticket["side"], "symbol": ticket["symbol"], "dollars": order["notional"],
                "quantity": order["filled"] or None, "price": order["paid"] / order["filled"] if order["filled"] else None,
                "state": {"terminal": "filled" if order["filled"] else "ended", "unknown": "unknown",
                          "resolved_absent": "absent"}.get(order["state"], "open"),
                "reasons": why.get(order["ref"], [])})
        return found

    def app_paper_journal(self) -> dict:
        from grande_alpha.research.paper.journal import read_journal

        journal = read_journal(self.directory / "agent-paper.db")
        return {name: journal[name] for name in ("session", "fills", "fill_count")}

    def app_trade_report(self, by: str = "symbol", download: bool = False) -> dict:
        from grande_alpha.research.daily_prices import download_daily, latest_daily
        from grande_alpha.research.live_trades import live_trades
        from grande_alpha.research.trade_history import qqq_closes, report_notes, trade_report

        activity, history, costs = live_trades(self.directory / "grande_alpha.db")
        folder = self.directory / "daily_history"
        saved, _current = latest_daily(folder)
        if download:
            saved, _history = asyncio.run(download_daily(None, folder))
        report = trade_report(activity, history, by, qqq=qqq_closes(saved) if saved else None, costs=costs)
        return {"totals": report["totals"], "groups": report["groups"], "notes": report_notes(report)}
