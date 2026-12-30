"""Answers for the page of the phone app, which runs the same worker inside its own process.

The Android shell passes each request of its page to `PhoneApp.answer`. Names that begin with "app_" are answered
here: `app_now` with what the worker says and what that means, the others from this phone's files. Every other name goes to
the worker unchanged, over the same local channel that the desktop uses. The shell itself answers what only Android knows,
such as battery and notification settings. In return it offers `serve`, `show`, `alert` and `rest` for Android's visible
service and its notifications, `hindrance` for a setting of Android that no live session may run under, and `read`, `write`
and `remove` for the encrypted store.

Robinhood refuses its sign-in page on a phone and asks for the browser of a PC. So the owner sends the link there, signs in, and
brings back the address at which that browser ends. Only this phone can use it, once: the secret that belongs to it never leaves.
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
from collections.abc import Iterator
from concurrent.futures import Future
from contextlib import closing, contextmanager, suppress
from datetime import date, datetime, timedelta
from decimal import Decimal
from functools import partial
from http.client import HTTPConnection
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote_plus, urlencode

import keyring
import keyring.backend
import keyring.errors

from grande_alpha.broker.base import LocalBrokerError
from grande_alpha.broker.oauth import CALLBACK_PORT, SIGN_IN_SECONDS, forget_sign_in
from grande_alpha.configuration.atomic_files import write_text_atomic
from grande_alpha.configuration.json_inputs import load_json
from grande_alpha.data.earnings_feed import EarningsObservationStore
from grande_alpha.domain.clock import utc_now
from grande_alpha.execution.candidate_profile import (
    SESSION_FIELDS,
    candidate_template,
    check_candidate_entries,
    check_candidate_shape,
    example_candidate,
    save_candidate_document,
    validate_candidate,
)
from grande_alpha.execution.check_words import said, why
from grande_alpha.execution.day_records import blank_day, day_began, loss_stop, open_records, read_day
from grande_alpha.execution.situation import (
    CHECK_GAP,
    FIRST_CHECK,
    Trouble,
    clock,
    end_trouble,
    find_troubles,
    holdings,
    instant,
)
from grande_alpha.execution.worker_control import check_poll
from grande_alpha.execution.worker_ipc import LocalControlClient
from grande_alpha.execution.worker_process import keep_log, launch_worker, run_worker
from grande_alpha.execution.worker_status import (
    disconnected_worker_status,
    saved_live_session,
    session_end,
    stop_existing_worker,
)
from grande_alpha.interfaces.phone_view import for_phone, rules, view

LAUNCHING = {"connect", "research_paper_start", "revoke", "recovery_ack", "resolve_order"}  # All that needs no session.
STARTING, ENDING = {"start", "app_resume"}, {"stop", "shutdown", "revoke", "app_stop_fallback"}
EXIT_SECONDS = 15
WATCH_SECONDS = 5
LATE = 10  # Seconds. One late answer of the engine is no trouble yet.
# How many minutes a trouble lasts before the owner is called, the worst first. An order counts as open after its first minute,
# and missing prices are a trouble only after five.
ALARMS = {"approve": 1, "open": 4, "failing": 0, "sell": 0, "loss": 0, "checks": 0, "broker": 0, "prices": 0, "clock": 2, "refused": 0}
IDLE_EXIT = 1800  # Seconds. A connection that nobody uses should not keep the phone awake.
SECONDS = {"status": 3, "stop": 8, "connect": SIGN_IN_SECONDS, "review": 300, "resolve_order": 90}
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


def _sign_in_answer(text: str, state: str) -> dict:
    """What Robinhood answered to the link with this state. An answer counts only once, so an uncertain one is refused, to be corrected."""
    reason = "That is not the whole address"
    for address in re.split(r"\s*".join([*"callback", r"\?"]), text.replace("&amp;", "&"))[1:]:  # A mail may hold others, and break each.
        given: dict[str, str] = {}
        for part in re.split('[#<>"]', address)[0].split("&"):
            name, _, value = part.partition("=")
            given.setdefault("".join(name.split()), value)
        came = unquote_plus("".join(given.get("state", "").split()))
        name = next((name for name in given if name in ("code", "error") and given[name].strip()), "")
        if came and name:
            if not came.startswith(state):  # Words of the mail may follow.
                reason = "That address is cut short or from an earlier link"
            elif not given[name].isascii() or (list(given).index("state") < list(given).index(name)
                                               and not re.fullmatch(r"\s*\S*[\w%=~-]\s*", given[name], re.ASCII)):
                reason = "Paste the address alone, without spaces"  # Nothing tells a broken code from a word behind it.
            else:
                return {name: unquote_plus("".join(given[name].split())), "state": state}
    raise ValueError(reason)


class PCBrowser(webbrowser.BaseBrowser):
    """Keep the link of the sign-in for the page, which lets the owner send it to a PC."""

    def __init__(self, app: PhoneApp) -> None:
        super().__init__()
        self.app = app

    def open(self, url: str, new: int = 0, autoraise: bool = True) -> bool:
        if self.app.connecting.done():  # A review or a start has lost its connection, and nobody would bring its address back.
            raise LocalBrokerError("The Robinhood sign-in ended; connect again")
        self.app.sign_in = url
        return True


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


def _reason(error: Exception) -> str:
    """A failure's text for the owner. A file's name is private and says nothing to him, so only the system's reason is shown."""
    return getattr(error, "strerror", None) or str(error)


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
        self.troubles: dict[str, tuple[float | None, Trouble]] = {}  # When each one began, or None once the owner was told.
        self.refused = 0.0  # When Robinhood last refused an order.
        self.approval: dict | None = None  # When the approval of the running session begins and ends.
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
                self.call(self.away(absent=True)["interrupted"])
        finally:
            self.shell.rest()

    def away(self, *, absent: bool) -> dict[str, Trouble]:
        """What is wrong while the engine of a running session does not answer, or has gone."""
        status = {"worker_reachable": False, "absent": absent, "local_stop_recorded": self.app.stopped}
        return {trouble.key: trouble for trouble in find_troubles(
            status, self.status, None, holdings(status, self.status), now=utc_now(), stop_requested=self.app.stopped, seen=self.app.seen)}

    def look(self) -> None:
        before = self.status
        try:
            self.status = status = self.app.look()
        except Exception:  # Starting, ending or busy; the page says so if it lasts.
            if before.get("running"):
                found = self.away(absent=False)
                for key in ("silent", "saved"):
                    self.trouble(key, found.get(key), minutes=1)
                self.shell.show(*self.headline())
            return
        for key in ("silent", "saved"):
            self.trouble(key, None)
        cycle, running = status["last_cycle"], status["running"]
        checked = cycle.get("at") != (before.get("last_cycle") or {}).get("at")
        if running:
            self.find_troubles(status)
        else:
            self.troubles.clear()
            self.approval = None
            # A session may also begin and end between two looks. Then only its reason tells of it.
            if (before.get("running") or session_end(status) not in {"", session_end(before)}) and status["phase"] != "Stopped" and not self.app.ended:
                self.call(end_trouble(status, holdings(status, before)))
        self.shell.show(*self.headline())
        self.tell_orders(cycle.get("order"))
        if running and checked and "at" in cycle:
            self.app.record_check(cycle)
        if running or (status["research"] or {}).get("running"):
            self.app.used = _elapsed()
        elif _elapsed() - self.app.used > IDLE_EXIT:
            self.app.client.request("shutdown", {}, timeout_seconds=30)

    def headline(self) -> tuple[str, str, bool]:
        """The standing notification: the kind of moment in the page's words, one quiet line, and whether real money is at work."""
        status = self.status
        if status["running"]:
            told = {key: trouble for key, (since, trouble) in self.troubles.items() if since is None}
            state = next((told[key].words for key in ("silent", "saved", *ALARMS, "android") if key in told), status["phase"])
            title = "Live" if state in {"Running", "Connected", "Idle"} else f"Live. {for_phone(state)}"
            if not (at := instant(status["last_cycle"].get("at"))):
                if status["phase"] == "Waiting for market":
                    return title, "", True
                return title, "First check is running" if self.app.unchecked() < FIRST_CHECK else "No check yet", True
            at = at.astimezone()
            return title, f"Last check {clock(at)}" + ("" if at.date() == utc_now().astimezone().date() else f" on {at:%A}"), True
        if ((status["research"] or {}).get("paper") or {}).get("active"):
            return "Paper", "Play money", False
        for worst in find_troubles(status, {}, None, holdings(status, {}), now=utc_now()):
            return worst.words, worst.line, False
        return "Not trading", "Connected to Robinhood" if status["connected"] else "", False

    def call(self, trouble: Trouble) -> None:
        line = f"{trouble.line[:1].upper()}{trouble.line[1:]}."
        self.shell.alert(for_phone(trouble.words), for_phone(f"{line} {trouble.text}".strip()))

    def trouble(self, key: str, trouble: Trouble | None, *, minutes: int = 0) -> None:
        """Tell the owner once, when it has lasted that long. Without a trouble it is over."""
        if trouble is None:
            self.troubles.pop(key, None)
            return
        since = self.troubles.get(key, (_elapsed(), trouble))[0]
        if due := since is not None and _elapsed() - since >= minutes * 60:
            since = None
        self.troubles[key] = since, trouble
        if due:
            self.call(trouble)

    def find_troubles(self, status: dict) -> None:
        cycle, loss, unread = status["last_cycle"], None, False
        try:
            with open_records(self.app.directory) as db:
                loss = loss_stop(db, status["account"])
            self.approval = self.approval or read_day(self.app.directory)["approval"]
        except sqlite3.Error:
            unread = True
        found = {trouble.key: trouble for trouble in find_troubles(
            status, {}, {"loss": loss, "approval": self.approval}, holdings(status, {}), now=utc_now(), unchecked=self.app.unchecked())}
        if status["phase"] != "Running":  # What the last check found is no news while nothing is checked.
            found = {key: trouble for key, trouble in found.items() if key in {"loss", "broker"}}
        if not loss or not loss["today"] or loss["at"] in self.known:
            found.pop("loss", None)
        if hindrance := self.shell.hindrance():
            hindrance = Trouble("android", "Android holds GRANDE back", hindrance.rstrip("."))
        self.trouble("android", hindrance or None)
        if "refused" in found:
            self.refused = _elapsed()
        order = cycle.get("order")
        for key, minutes in ALARMS.items():
            if key == "loss" and unread or key == "refused" and key not in found and not (
                    # A check that asked for no order says nothing about it. So it is over once an order went out, or after a while.
                    self._news(order) or _elapsed() - self.refused > CHECK_GAP):
                continue
            self.trouble(key, found.get(key), minutes=minutes)

    def _news(self, last: dict | None) -> bool:
        """Whether Robinhood has a last order of which the owner has not heard."""
        return bool(last) and last.get("taken", True) and last["at"] not in self.known

    def tell_orders(self, last: dict | None) -> None:
        """One message for all orders that Robinhood took since the last look."""
        if not self._news(last):
            return
        sent = []
        with suppress(Exception):  # Without its records, the last order is told alone.
            sent = [order for order in self.app.app_day()["orders"]
                    if order["at"] not in self.known and order.get("state") not in {"unknown", "absent"}]
        self.known |= {last["at"], *(order["at"] for order in sent)}
        orders = [f"{order['side']} {order['symbol']}, about ${order['dollars']:,.2f}" for order in sent] or [last["text"]]
        text = "; ".join(orders)
        self.shell.alert("Order sent" if len(orders) == 1 else f"{len(orders)} orders sent",
                         f"{text[:1].upper()}{text[1:]}. Check the fill in the Robinhood app.")


class PhoneApp:
    def __init__(self, directory: Path, shell: Any) -> None:
        self.directory, self.shell = Path(directory), shell
        self.candidate = self.directory / "session-candidate.json"
        self.settings = self.directory / "phone.json"
        self.client = LocalControlClient(self.directory)
        self.used = _elapsed()  # The last request of the page, or the last moment of a run.
        self.ended = False  # The owner has ended trading himself, so its end is no alarm.
        self.stopped = False  # STOP was saved here, but no engine has confirmed it yet.
        self.sign_in = ""  # The link of the sign-in that waits for a PC.
        self.connecting: Future = Future()  # What becomes of the newest connection.
        self.connecting.cancel()
        self.last: dict = {}  # The engine's last answer, and when it came.
        self.seen: datetime | None = None
        self._answered, self._check, self._checked = 0.0, "", 0.0
        self._launching = threading.Lock()
        self._quiet = False  # An engine that has not answered yet or has confirmed its end trades nothing.

    def prepare(self) -> None:
        """Connect the parts that Android provides; once, before the first answer."""
        self.directory.mkdir(parents=True, exist_ok=True)
        keep_log(self.directory)
        keyring.set_keyring(PhoneKeyring(self.shell))
        webbrowser.register("pc", None, PCBrowser(self), preferred=True)

    def answer(self, operation: str, payload: str) -> str:
        """The page's one entrance: JSON in, JSON out. A failure's text is shown to the owner."""
        request = json.loads(payload)
        self.used = _elapsed()
        if operation in STARTING | ENDING:
            self.ended = operation in ENDING
        own = getattr(self, operation, None) if operation.startswith("app_") else None
        try:
            return for_phone(json.dumps(own(**request) if own else self.worker(operation, request), default=_plain, allow_nan=False))
        except Exception as error:
            raise RuntimeError(for_phone(_reason(error))) from error

    def worker(self, operation: str, payload: dict) -> dict:
        if operation in {"authorize", "start"}:
            self._require_android()
        client = self._launch(recover=False) if operation in LAUNCHING else self.client
        if operation in ENDING:
            self._answered = -LATE  # An answer from before says nothing about now, also when this one does not come.

        def save() -> None:
            with suppress(Exception):  # Without an answer the page asks for it again, and says whether it worked.
                stop_existing_worker(self.directory)

        beside = threading.Timer(.5, save)  # An engine that is stuck finds the stop on disk when it goes on.
        if operation == "stop":
            beside.start()
        try:
            ask = partial(self._connect, client) if operation == "connect" else client.request
            answer = ask(operation, payload, timeout_seconds=SECONDS.get(operation, 30))
        finally:
            beside.cancel()
        if operation == "shutdown":
            self.last, self.stopped, self._quiet = {}, False, True
        return answer

    def _connect(self, client: LocalControlClient, *request: Any, **options: Any) -> dict:
        """A newer connection takes over from one that still waits for its sign-in."""
        self.sign_in, self.connecting = "", (mine := Future())
        try:
            mine.set_result(client.request(*request, **options))
        except Exception as error:
            mine.set_exception(error)
        if self.connecting is mine:
            self.sign_in = ""
        return mine.result()

    def look(self) -> dict:
        """Ask the engine what it does, and note when it answered and when it last checked."""
        status = self.client.request("status", {}, timeout_seconds=SECONDS["status"])
        check = (status.get("last_cycle") or {}).get("at")
        if check != self._check or status["phase"] != "Running":
            self._check, self._checked = check, _elapsed()
        self.last, self.seen, self._answered, self.stopped = status, utc_now(), _elapsed(), False
        return status

    def unchecked(self) -> float:
        """Seconds without a new check, counted here: a clock that is set right in between is no gap."""
        return _elapsed() - self._checked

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
            self._quiet, self._check = not recover_existing, ""  # Its first answer begins the count of the seconds without a check.
            worker.start()
            watch.start()
            return worker

        with self._launching:
            try:
                return launch_worker(self.directory, recover_existing=recover, start=start)
            finally:
                self._quiet = False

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
            quiet = last and datetime.fromisoformat(cycle["at"]) - datetime.fromisoformat(last[1]) > timedelta(seconds=CHECK_GAP)
            if last and not quiet and last[2:] == (cycle["status"], reasons):
                db.execute("UPDATE checks SET ended=?, number=number+1 WHERE rowid=?", (cycle["at"], last[0]))
            else:
                db.execute("INSERT INTO checks VALUES(?,?,1,?,?)", (cycle["at"], cycle["at"], cycle["status"], reasons))
                db.execute("DELETE FROM checks WHERE ended<?", ((utc_now() - timedelta(days=7)).isoformat(),))

    # ---- Answers from this phone's files ----

    def app_now(self, device: dict | None = None) -> dict:
        """All that the page draws: the engine's status or what is saved, the day, and what both mean, ready to show.

        `device` is what only Android knows. The page itself judges only whether this answer came.
        """
        try:
            status = self.look()
        except Exception:
            late = self.last and not self.stopped and self.working() and _elapsed() - self._answered < LATE
            status = self.last if late else disconnected_worker_status(self.directory, absent=not self.working() or self._quiet)
        try:
            day = self.app_day() | {"unread": ""}
        except (OSError, sqlite3.Error, ValueError, KeyError, TypeError) as error:  # What the engine does is told also without them.
            day = blank_day() | {"unread": _reason(error) or type(error).__name__}
        return view(status, self.last, day, device or {}, now=utc_now(), stopped=self.stopped and self.working(), seen=self.seen,
                    unchecked=self.unchecked() if status["running"] else 0) | {"sign_in": self.sign_in}

    def app_signed_in(self, address: str) -> dict:
        """Take the address at which the PC's browser ended to the server that waits for it here, and wait for the connection."""
        if not (link := self.sign_in):
            raise RuntimeError("This sign-in is over; connect again")
        answer = _sign_in_answer(address, parse_qs(link.partition("?")[2])["state"][0])
        with closing(HTTPConnection("127.0.0.1", CALLBACK_PORT, timeout=10)) as waiting:
            waiting.request("GET", f"/callback?{urlencode(answer)}")
            if waiting.getresponse().status == 404:  # Another link has just taken over.
                raise RuntimeError("This sign-in is over; connect again")
        return self.connecting.result()

    def app_stop_fallback(self) -> dict:
        saved = stop_existing_worker(self.directory)
        self.stopped = True
        return saved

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
        damaged = False
        try:
            document = load_json(self.candidate, max_bytes=65_536) if self.candidate.is_file() else candidate_template()
            check_candidate_shape(document)
        except (OSError, ValueError):  # The owner sets his limits again, and saving replaces the file.
            document, damaged = candidate_template(), True
        poll_seconds = 5
        with suppress(OSError, ValueError):
            poll_seconds = load_json(self.settings, max_bytes=4_096)["poll_seconds"]
        try:
            ready = check_candidate_entries(document)
        except (TypeError, ValueError):
            ready = False
        return {"document": document, "poll_seconds": poll_seconds, "ready": ready, "damaged": damaged, "strategies": rules(),
                "example": example_candidate(), **self._paths()}

    def app_setup_save(self, document: dict, poll_seconds: float) -> dict:
        if saved_live_session(self.directory)["running"]:  # Resume compares this file with what was approved.
            raise RuntimeError("Not saved. A session still uses these limits, press STOP first")
        for key, label, kind in sorted(SESSION_FIELDS, key=lambda field: field[2] == "time"):  # The order on the page.
            value = document["scope"].get(key)
            if kind in {"number", "integer"}:
                whole = kind == "integer"
                if isinstance(value, bool) or not isinstance(value, int if whole else (int, float)) or value <= 0:
                    raise ValueError(f"{label}: enter a positive {'whole ' if whole else ''}number")
            elif not value and key != "expires_at":
                raise ValueError(f"{label}: fill in this field")
        check_poll(poll_seconds)
        check_candidate_entries(document)
        _, _, _, profile = validate_candidate(document)
        profile.check_poll(poll_seconds)
        save_candidate_document(self.candidate, document, overwrite=True)
        write_text_atomic(self.settings, json.dumps({"poll_seconds": poll_seconds}), overwrite=True)
        paths = self._paths()
        EarningsObservationStore(Path(paths["earnings_database"])).close()  # Review asks for it, also without a report.
        return {"ready": True, "damaged": False, "poll_seconds": poll_seconds, **paths}

    def app_day(self) -> dict:
        day = read_day(self.directory)
        with suppress(sqlite3.Error), self._checks() as db:  # Orders and limits are shown also without the line.
            day["checks"] = [{"from": began, "to": ended, "count": number, "status": status,
                              "said": said({"status": status, "reasons": json.loads(reasons)})}
                             for began, ended, number, status, reasons in db.execute(
                                 "SELECT * FROM checks WHERE ended>=? ORDER BY rowid", (day_began(),))]
        for order in day["orders"]:
            order["reasons"] = why(order["reasons"])
        return day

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
