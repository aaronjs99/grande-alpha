"""Answers for the page of the phone app, which runs the same worker inside its own process.

The Android shell passes each request of its page to `PhoneApp.answer`. Names that begin with "app_" are answered
here: `app_now` with what the worker says and what that means, the others from this phone's files. Every other name goes to
the worker unchanged, over the same local channel that the desktop uses. The shell itself answers what only Android knows,
such as battery and notification settings. In return it offers `serve`, `show`, `alert`, `notice` and `rest` for Android's visible
service and its notifications, of which an alert may also come without a sound, `hindrance` for a setting of Android that no live
session may run under, and `read`, `write` and `remove` for the encrypted store.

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
from grande_alpha.configuration.json_inputs import load_json
from grande_alpha.data.earnings_feed import EarningsObservationStore
from grande_alpha.domain.clock import utc_now
from grande_alpha.domain.policy import market_stretch, next_opening
from grande_alpha.execution.candidate_profile import (
    AMOUNT_PRESETS,
    SESSION_FIELDS,
    app_settings,
    check_candidate_entries,
    check_candidate_shape,
    example_candidate,
    first_candidate,
    keep_app_settings,
    save_candidate_document,
    validate_candidate,
    wanted_night,
    with_night,
)
from grande_alpha.execution.check_words import said, why
from grande_alpha.execution.continuation import (
    LASTING,
    count_try,
    forget_tries,
    hold_reason,
    last_sign,
)
from grande_alpha.execution.day_records import (
    blank_day,
    loss_stop,
    older_orders,
    open_records,
    read_day,
    shown_since,
)
from grande_alpha.execution.session_worker import EXIT_ANSWER_SECONDS
from grande_alpha.execution.situation import (
    CHECK_GAP,
    Trouble,
    clock,
    end_trouble,
    filled_trouble,
    find_troubles,
    holdings,
    instant,
    rests,
    shares,
    situation,
    trades_night,
)
from grande_alpha.execution.strategy_look import account_value, look, recorded_days
from grande_alpha.execution.worker_control import check_poll
from grande_alpha.execution.worker_ipc import CONNECTION_LOST, LocalControlClient
from grande_alpha.execution.worker_process import (
    end_night_orders,
    keep_log,
    launch_worker,
    run_worker,
)
from grande_alpha.execution.worker_status import (
    continuing_status,
    disconnected_worker_status,
    leftover_text,
    saved_live_session,
    session_end,
    stop_existing_worker,
)
from grande_alpha.interfaces.phone_view import for_phone, least_confidence, rules, view
from grande_alpha.strategy.choices import ORDER, values
from grande_alpha.strategy.registry import parse_strategy

LAUNCHING = {"connect", "research_paper_start", "revoke", "recovery_ack", "resolve_order"}  # All that needs no session.
STARTING, ENDING = {"start", "app_resume"}, {"stop", "shutdown", "revoke", "app_stop_fallback"}
EXIT_SECONDS = 15
WATCH_SECONDS = 5
BREATH = .02  # Seconds between two positions of a rule, in which a running session gets its turn.
LATE = 10  # Seconds. One late answer of the engine is no trouble yet.
# How many minutes a trouble lasts before the owner is called, the worst first. An order counts as open after its first minute,
# and missing prices are a trouble only after five.
ALARMS = {"approve": 1, "open": 4, "unlisted": 0, "failing": 0, "sell": 0, "loss": 0, "checks": 0, "broker": 0, "prices": 0, "clock": 2, "refused": 0}
# Of these troubles and those of a night order and of a failed sale only four wake the owner in the night market, and a request for his yes
# only while it holds back a sale. The others are judged afresh at the opening.
NIGHT_ALARMS = {"loss", "cancel", "unsold", "approve"}
NIGHT_YES = 10  # Minutes that a request may hold back a sale at night.
WAVE = 90  # Seconds without a further order, after which what was bought and sold is told in one message. A minute lies between two pieces.
NOT_CANCELLED = Trouble("cancel", "Night order may be open", "It was not cancelled within 10 minutes",
                        text="It can still fill. Cancel it in the Robinhood app.")
SELL_BY_HAND = "You can sell it in the Robinhood app."
IDLE_EXIT = 1800  # Seconds. A connection that nobody uses should not keep the phone awake.
SECONDS = {"status": 3, "stop": 8, "connect": SIGN_IN_SECONDS, "review": 300, "resolve_order": 90, "shutdown": EXIT_ANSWER_SECONDS}
START_SECONDS = 80  # A phone that has just started is slow, and the page waits a little longer than this.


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


def _explained(orders: list[dict]) -> list[dict]:
    """Each order with its reasons in words."""
    return [order | {"reasons": why(order["reasons"])} for order in orders]


def _told(at: datetime) -> str:
    """The time, with its day if that was not today."""
    at = at.astimezone()
    return clock(at) + ("" if at.date() == utc_now().astimezone().date() else f" on {at:%A}")


class _Watch(threading.Thread):
    """Keep the notification true, record the checks for the day's line, and call the owner when it matters."""

    def __init__(self, app: PhoneApp, worker: _Worker) -> None:
        super().__init__(name="grande-watch", daemon=True)
        self.app, self.shell, self.worker = app, app.shell, worker
        self.status: dict = {}  # The worker's last answer.
        self.troubles: dict[str, tuple[float | None, Trouble]] = {}  # When each one began, or None once the owner was told.
        self.refused = 0.0, None  # When Robinhood last refused an order, and when the last one before it was sent.
        self.approval: dict | None = None  # When the approval of the running session begins and ends.
        self.nights = False  # Whether that session trades in the night market, as last known. As long as nobody knows, every alarm rings.
        self.untold: Trouble | None = None  # The end of a session that came without a sound in the night and rings at the opening.
        self.left: list[str] | None = None  # What was held when a session left an order open. None: it left none.
        self.began: float | None = _elapsed()  # None once this engine has gone on for long enough.
        self.asked_night: datetime | None = None  # The beginning of the last night in which the owner was told that his yes is needed.
        self.wave = "", 0.0  # The last order whose end he has not heard of, and when that was first seen.
        self.known: set[str] = set()  # The times of the orders and loss stops that are no news to the owner.
        with suppress(Exception):  # Damaged records must not keep the watch from starting.
            day = app.app_day()
            # An order that went out just before Android ended the app was not told yet: since its last check, or without one since it
            # began. One whose end was not known is told once it is, however old it is.
            until = app.continued is not None and (app.continued or app.began_at) or utc_now().isoformat()
            self.known = {past["at"] for past in (*day["orders"], day["loss"])
                          if past and past["at"] <= until and past.get("state") not in {"unknown", "open"}}

    @property
    def night(self) -> bool:
        """Whether it is night for that session at this moment, so that hardly anything may ring."""
        return market_stretch(utc_now(), self.nights)[0].kind == "night"

    def run(self) -> None:
        try:
            while self.worker.is_alive():
                try:
                    self.look()
                except Exception:  # One failure must not end the alarms.
                    logging.exception("The watch over the worker missed a round")
                self.worker.join(WATCH_SECONDS)
            if self.status.get("running") and not self.app.ended:  # It did not get as far as telling how the session ended.
                self.untold = self.away(absent=True)["interrupted"]
            if self.untold and not self.app.ended:  # Nobody is left who could tell it at the opening.
                self.call(self.untold)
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
            if before:
                status = self.app.unanswered()
                self.tell_moment(status, self.app.recorded(status))
            return
        day = self.app.recorded(status)
        for key in ("silent", "saved"):
            self.trouble(key, None)
        cycle, running = status["last_cycle"], status["running"]
        checked = cycle.get("at") != (before.get("last_cycle") or {}).get("at")
        if running:
            self.left = None
            self.find_troubles(status)
        else:
            for key in (*ALARMS, "android"):
                self.trouble(key, None)
            self.approval = self.app.continued = None
            # A session may also begin and end between two looks. Then only its reason tells of it.
            if (before.get("running") or session_end(status) not in {"", session_end(before)}) and status["phase"] != "Stopped" and not self.app.ended:
                self.tell_end(end_trouble(status, holdings(status, before), utc_now()), status)
            self.tell_left(status, before, day)
        if self.app.ended or not session_end(status):  # The owner has done something since, so he knows.
            self.untold = None
        elif self.untold and not self.night:
            self.call(self.untold)
            self.untold = None
        if running and self.app.continued is not None:
            self.tell_continued(status)
        if running and self.began is not None and _elapsed() - self.began >= LASTING:
            with suppress(OSError, sqlite3.Error):  # Else at the next look.
                forget_tries(self.app.directory)
                self.began = None
        self.tell_orders(status, day)
        if running and checked and "at" in cycle:
            self.app.record_check(cycle)
        if running or (status["research"] or {}).get("running") or status.get("order_look"):  # The engine still looks after an order.
            self.app.used = _elapsed()
        elif _elapsed() - self.app.used > IDLE_EXIT and not self.untold:
            self.app.client.request("shutdown", {}, timeout_seconds=EXIT_ANSWER_SECONDS)
        self.tell_moment(status, day)  # Last, so that a failure here holds up no alarm.

    def tell_moment(self, status: dict, day: dict) -> None:
        """The lasting notification has the two lines of the page's bar. Without a bar nothing runs, and it says what the page says."""
        told = self.app.moment(status, day=day)["told"]
        order, bar = told["night_order"], told["bar"]
        # The status knows it also of another account than that of the day. Where neither can be read, nobody knows, and that ends no count.
        # Without a session, also one without a number, which the day does not name. What waits for his yes is not at the market.
        unnamed = status.get("night_open") is True and not status.get("running") and status.get("order_look") != "WAITING_FOR_YES"
        open_order = status.get("night_order") or order and order["state"] != "waiting" or unnamed
        if open_order or not day["unread"]:
            self.trouble("cancel", NOT_CANCELLED if open_order else None, minutes=10)
        if not day["unread"]:
            unsold = next((trouble for trouble in told["troubles"] if trouble["key"] == "unsold"), None)
            self.trouble("unsold", unsold and Trouble("unsold", unsold["words"], unsold["line"].rstrip("."), text=SELL_BY_HAND))
        lines = (bar["line1"], bar["line2"]) if bar else (told["words"], ". ".join(told["lines"]))
        self.shell.show(*map(for_phone, lines), bool(bar) and not bar["play"])

    def tell_end(self, trouble: Trouble, status: dict) -> None:
        """A session has ended without STOP. At night only a lost connection that leaves nothing in the records waits for the opening. After any
        other end something may be at Robinhood that the records do not have, or a new approval is needed."""
        quiet = self.night and status["error"] == CONNECTION_LOST and not situation(status, now=utc_now()).left
        self.untold = trouble if quiet else None
        self.call(trouble, quiet=quiet)

    def tell_left(self, status: dict, before: dict, day: dict) -> None:
        """An order that a session left open may still fill, and that changes what is held without a session that would tell. Or nobody but
        the owner can say what became of it."""
        if status.get("order_unclear") and before.get("order_unclear") is False and not session_end(status):
            self.call(next(trouble for trouble in find_troubles(status, {}, None, None, now=utc_now()) if trouble.key == "order"))
        if status.get("order_unresolved"):
            self.left = status.get("held") if self.left is None else self.left
        else:
            if self.left not in (None, status.get("held")):
                self.call(filled_trouble(holdings(status, {})), quiet=self.night)
                self.known |= {order["at"] for order in day["orders"]}  # That was the news of it.
            self.left = None

    def call(self, trouble: Trouble, *, quiet: bool = False) -> None:
        line = f"{trouble.line[:1].upper()}{trouble.line[1:]}."
        self.shell.alert(for_phone(trouble.words), for_phone(f"{line} {trouble.text}".strip()), quiet)

    def trouble(self, key: str, trouble: Trouble | None, *, minutes: int = 0) -> None:
        """Tell the owner once, when it has lasted that long. Without a trouble it is over."""
        if trouble is None or self.night and key not in NIGHT_ALARMS:
            self.troubles.pop(key, None)
            return
        since = self.troubles.get(key, (_elapsed(), trouble))[0]
        if due := since is not None and _elapsed() - since >= minutes * 60:
            since = None
        self.troubles[key] = since, trouble
        if due:
            self.call(trouble)

    def find_troubles(self, status: dict) -> None:
        cycle, loss, held, unread = status["last_cycle"], None, None, False
        try:
            with open_records(self.app.directory) as db:
                loss = loss_stop(db, status["account"])
        except sqlite3.Error:
            unread = True
        news = loss and loss["today"] and loss["at"] not in self.known
        if not self.approval or news and "loss" not in self.troubles:  # The alarm of a loss stop says whether what is held can be sold now.
            with suppress(sqlite3.Error):
                day = read_day(self.app.directory)
                self.approval, held = day["approval"], day["held"]
        if (nights := trades_night(status, {"approval": self.approval})) is not None:
            self.nights = nights
        found = {trouble.key: trouble for trouble in find_troubles(
            status, {}, {"loss": loss, "approval": self.approval, "held": held}, holdings(status, {}), now=utc_now(), unchecked=self.app.unchecked())}
        if status["phase"] != "Running":  # What the last check found is no news while nothing is checked.
            found = {key: trouble for key, trouble in found.items() if key in {"loss", "broker"}}
        if not news:
            found.pop("loss", None)
        if hindrance := self.shell.hindrance():
            hindrance = Trouble("android", "Android holds GRANDE back", hindrance.rstrip("."))
        self.trouble("android", hindrance or None)
        order = cycle.get("order") or {}
        if "refused" in found:
            self.refused = _elapsed(), order.get("at")
        minutes = ALARMS
        if self.night and "approve" in found:
            found, minutes = self.ask_at_night(status, found), minutes | {"approve": NIGHT_YES}
        for key in ALARMS:
            if key == "loss" and unread or key == "refused" and key not in found and not (
                    # A check that asked for no order says nothing about it. So it is over once an order went out, or after a while.
                    order.get("at") != self.refused[1] or _elapsed() - self.refused[0] > CHECK_GAP):
                continue
            self.trouble(key, found.get(key), minutes=minutes[key])

    def ask_at_night(self, status: dict, found: dict[str, Trouble]) -> dict[str, Trouble]:
        """The first request of a night is told without a sound. It rings only while it holds back the sale of something."""
        if self.asked_night != (began := market_stretch(utc_now(), self.nights)[0].starts_at):
            self.asked_night = began
            self.call(found["approve"], quiet=True)
        held, day = holdings(status, {}), None
        with suppress(sqlite3.Error):
            day = read_day(self.app.directory)
        waits = held is None or held.keys() - rests(status, day, utc_now()).keys()
        return found if waits else {key: trouble for key, trouble in found.items() if key != "approve"}

    def tell_continued(self, status: dict) -> None:
        """Quietly, once the session really goes on: the owner need not do anything, but may ask what happened meanwhile."""
        at = instant(status["last_cycle"].get("at")) if status["phase"] == "Running" else None
        if not at and status["phase"] != "Waiting for market":
            return
        before, self.app.continued = instant(self.app.continued), None
        gap = [_told(moment) for moment in (before, at) if moment]
        self.shell.notice("Continued by itself", "Android had ended GRANDE." if not before else
                          f"The last check was at {gap[0]}. The market is closed now." if not at else
                          f"No checks from {gap[0]} to {gap[1]}." if gap[0] != gap[1] else f"Android had ended GRANDE at {gap[0]}.")

    def tell_orders(self, status: dict, day: dict) -> None:
        """One message for all that was bought and sold since the last one, once its end is known and no further piece follows. A night
        order that nobody took is no news."""
        last = status["last_cycle"].get("order")
        if day["unread"]:  # Nobody here knows how an order ends.
            if last and last.get("taken", True) and last["at"] not in self.known:
                self.known.add(last["at"])
                self.shell.alert("Order sent", f"{last['text'][:1].upper()}{last['text'][1:]}. Check the fill in the Robinhood app.", self.night)
            return
        news = [order for order in day["orders"] if order["at"] not in self.known and (order["state"] == "filled" or order["state"] == "ended" and not order["night"])]
        if not news:
            return
        if self.wave[0] != news[-1]["at"]:
            self.wave = news[-1]["at"], _elapsed()
        if status.get("running") and _elapsed() - self.wave[1] < WAVE:
            return
        self.known |= {order["at"] for order in news}
        traded: dict[tuple[str, str], tuple[float, float]] = {}
        for order in news:
            if order["state"] == "filled":
                quantity, dollars = traded.pop(what := (order["side"], order["symbol"]), (0, 0))
                traded[what] = quantity + order["quantity"], dollars + order["dollars"]
        told = [f"{'Bought' if side == 'buy' else 'Sold'} {shares({symbol: quantity})} for ${dollars:,.2f}" for (side, symbol), (quantity, dollars) in traded.items()]
        told += [f"{order['side'].capitalize()} {order['symbol']} did not fill" for order in news if order["state"] == "ended"]
        self.shell.alert("Order filled" if traded else "Order not filled", f"{'. '.join(told)}.", self.night)


class PhoneApp:
    def __init__(self, directory: Path, shell: Any) -> None:
        self.directory, self.shell = Path(directory), shell
        self.candidate = self.directory / "session-candidate.json"
        self.client = LocalControlClient(self.directory)
        self.used = _elapsed()  # The last request of the page, or the last moment of a run.
        self.ended = False  # The owner has ended trading himself, so its end is no alarm.
        self.stopped = False  # STOP was saved here, but no engine has confirmed it yet.
        self.continued: str | None = None  # The last check before a session that goes on by itself, or "", until the owner is told.
        self.began_at = ""  # When that session began.
        self.sign_in = ""  # The link of the sign-in that waits for a PC.
        self.connecting: Future = Future()  # What becomes of the newest connection.
        self.connecting.cancel()
        self.last: dict = {}  # The engine's last answer, and when it came.
        self.seen: datetime | None = None
        self._answered, self._check, self._checked = 0.0, "", 0.0
        self._launching = threading.Lock()
        self.looking, self.asked = threading.Lock(), 0  # One picture at a time, and the number of the newest question.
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

        if operation == "start":
            self._note_start()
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
                return launch_worker(self.directory, timeout_seconds=START_SECONDS if recover else 30, recover_existing=recover, start=start)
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
                db.execute("CREATE TABLE IF NOT EXISTS session (began TEXT)")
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

    def _note_start(self) -> None:
        """A new session begins, and the checks of earlier ones say nothing about it."""
        with suppress(OSError, sqlite3.Error), self._checks() as db:
            db.execute("DELETE FROM session")
            db.execute("INSERT INTO session VALUES(?)", (utc_now().isoformat(),))

    def _last_check(self) -> tuple[str, str]:
        """The last check of the saved session, "" without one, and when that session began."""
        with suppress(sqlite3.Error), self._checks() as db:
            began = db.execute("SELECT MAX(began) FROM session").fetchone()[0] or ""
            return db.execute("SELECT MAX(ended) FROM checks WHERE ended>=?", (began,)).fetchone()[0] or "", began
        return "", ""

    # ---- Answers from this phone's files ----

    def app_now(self, device: dict | None = None) -> dict:
        """All that the page draws: the engine's status or what is saved, the day, and what both mean, ready to show.

        `device` is what only Android knows. The page itself judges only whether this answer came.
        """
        try:
            status = self.look()
        except Exception:
            status = self.unanswered((device or {}).get("continuing"))
        return self.moment(status, device) | {"sign_in": self.sign_in}

    def unanswered(self, continuing: bool = False) -> dict:
        """What to go by without a new answer: the last one while the engine is only late, else what is saved."""
        if self.last and not self.stopped and self.working() and _elapsed() - self._answered < LATE:
            return self.last
        return (continuing and continuing_status(self.directory)
                or disconnected_worker_status(self.directory, absent=not self.working() or self._quiet))

    def recorded(self, status: dict) -> dict:
        """The day, or why it cannot be read: what the engine does is told also without it."""
        try:
            return self.app_day(trades_night(status, None)) | {"unread": ""}
        except (OSError, sqlite3.Error, ValueError, KeyError, TypeError) as error:
            return blank_day() | {"unread": _reason(error) or type(error).__name__}

    def moment(self, status: dict, device: dict | None = None, day: dict | None = None) -> dict:
        """The status, the day and what both mean, for the page and for the lasting notification."""
        return view(status, self.last, day or self.recorded(status), device or {}, now=utc_now(), stopped=self.stopped and self.working(), seen=self.seen,
                    unchecked=self.unchecked() if status is self.last and status["running"] else 0)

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

    def app_continue(self, ended_by_owner: bool = False) -> dict:
        """Go on with the saved session by itself after Android ended the app. The approval that the owner typed is enough; the
        worker checks it again. Where it does not go on, `call` is what he is told.

        STOP wins at every moment: before this it leaves nothing to continue, and after it the worker finds the session ended.
        """
        if self.working():
            return {"continued": False}
        if self.ended or not saved_live_session(self.directory)["running"]:
            self._end_night_order()  # Android may have ended the app while it was being cancelled.
            left = disconnected_worker_status(self.directory)
            return {"continued": False} | ({"call": {"title": "Night order may be open", "text": for_phone(leftover_text(left)),
                                                     "quiet": False, "again": 0}} if left.get("night_open") else {})
        self.continued, self.began_at = self._last_check()
        try:
            if ended_by_owner:
                raise RuntimeError("You ended GRANDE in Android's list of active apps")
            seen = max(filter(None, (last_sign(self.directory), instant(self.continued))), default=None)
            if why := hold_reason(seen, utc_now(), _elapsed()):
                raise RuntimeError(why)
            self._require_android()
            count_try(self.directory)
            self._launch(recover=True)
        except Exception as error:
            if living := self.engine():
                living.join(.5)  # One that found another worker ends at once.
                if living.is_alive():  # It is only slow to start. It may trade, and the watch speaks for it.
                    self.shell.notice("Still starting", "GRANDE may trade.")
                    return {"continued": True}
            self.continued = None
            self._end_night_order()
            return {"continued": False, "call": self._interrupted(_reason(error))}
        return {"continued": True}

    def _end_night_order(self) -> None:
        """Have a night order cancelled that nobody watches, as STOP would. Where that fails, the call names it."""
        try:
            if disconnected_worker_status(self.directory).get("night_open"):
                asyncio.run(end_night_orders(self.directory))
        except Exception:
            logging.exception("The night order could not be cancelled")

    def _interrupted(self, reason: str) -> dict:
        """What the owner reads where a session does not go on by itself. Outside the day it rings only while money is at risk, a
        holding or an order; else it waits without a sound, and rings `again` seconds later, at the next opening."""
        left, now = disconnected_worker_status(self.directory), utc_now()
        orders = leftover_text(left) if left.get("night_order") else "Check your orders in the Robinhood app."
        nothing = left["control_record"] == "available" and not (left["held"] or left["order_unresolved"])  # Unread records prove nothing.
        quiet = nothing and market_stretch(now, True)[0].kind != "day"
        return {"title": "Live session interrupted", "quiet": quiet, "again": int((next_opening(now) - now).total_seconds()) if quiet else 0,
                "text": for_phone(f"{reason.rstrip('.')}. Nothing is checked, bought or sold until you open GRANDE and resume. "
                                  f"{orders} Only one device may trade an account.")}

    def app_resume(self) -> dict:
        """The same at the owner's own tap, where it did not go on by itself."""
        if not saved_live_session(self.directory)["running"]:
            raise RuntimeError("No saved session is marked running; review and start a new one")
        self._require_android()
        forget_tries(self.directory)
        self.continued = None
        return self._launch(recover=True).request("status", {}, timeout_seconds=30)

    def app_sign_out(self) -> dict:
        with suppress(RuntimeError):  # Without an engine nobody else ends a session that Android has interrupted, and it would go on.
            stop_existing_worker(self.directory)
        deadline = time.monotonic() + EXIT_SECONDS
        while self.working() and time.monotonic() < deadline:  # The page has just asked the worker to exit.
            time.sleep(.05)
        return forget_sign_in()

    def _paths(self) -> dict:
        return {"candidate_path": str(self.candidate), "authorization_path": str(self.directory / "mixed-authorization.json"),
                "earnings_database": str(self.directory / "earnings.db")}

    def _setup(self) -> tuple[dict, bool, dict, bool]:
        """The setup as a form shows it, whether a session uses it, the setup as it was saved, and whether that file was damaged."""
        damaged = False
        try:
            saved = load_json(self.candidate, max_bytes=65_536) if self.candidate.is_file() else first_candidate()
            check_candidate_shape(saved)
        except (OSError, ValueError):  # The owner sets his limits again, and saving replaces the file.
            saved, damaged = first_candidate(), True
        running = True
        with suppress(RuntimeError):  # Without its records nobody knows whether a session still uses these limits.
            running = saved_live_session(self.directory)["running"]
        return saved if running else with_night(saved), running, saved, damaged

    def app_setup_read(self) -> dict:
        document, _running, saved, damaged = self._setup()
        try:
            # A night that only the form adds has to be saved before it can be approved.
            ready = check_candidate_entries(document) and document["scope"].get("night", False) is saved["scope"].get("night", False)
        except (TypeError, ValueError):
            ready = False
        return {"document": document, "poll_seconds": app_settings(self.directory)["poll_seconds"], "night": wanted_night(self.directory, document), "ready": ready, "damaged": damaged, "strategies": rules(document), "order": ORDER,
                "amount_presets": AMOUNT_PRESETS, "example": example_candidate(), **self._paths()}

    def app_strategy_days(self) -> dict:
        """The days whose prices GRANDE recorded, the newest first. Without one the page asks for the day "example"."""
        return {"days": recorded_days(self.directory, self._setup()[1])}

    def app_strategy_look(self, name: str, day: str, mode: str, positions: list, ticket: int, prices: bool = False, rule: dict | None = None,
                          night: bool | None = None, form: dict | None = None) -> dict:
        """The moments of a rule on one day. Each question has its own number, and a newer one ends the work on those before it. `form` is the
        setup as it stands on the screen and not saved yet. While a session runs, only the setup that it uses counts."""
        self.asked = ticket

        def going() -> bool:
            time.sleep(BREATH)
            return self.asked == ticket

        with self.looking:  # A page that moves on asks again before the last answer is there.
            if self.asked != ticket:
                return {"dropped": True}
            _form, running, saved, _damaged = self._setup()
            if running:
                form = None
            elif form is not None:
                check_candidate_shape(form)
            return look(self.directory, name, day, mode, positions, document=saved, form=form, value=account_value(self.last.get("money"), (form or saved)["scope"]),
                        running=running, night=night, prices=prices, rule=rule, going=going)

    def app_setup_save(self, document: dict, poll_seconds: float, night: bool | None = None) -> dict:
        """`night` is the owner's own choice where the rule cannot follow it."""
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
        keep_app_settings(self.directory, poll_seconds=poll_seconds, night=document["scope"].get("night", False) if night is None else night)
        paths = self._paths()
        EarningsObservationStore(Path(paths["earnings_database"])).close()  # Review asks for it, also without a report.
        return {"ready": True, "damaged": False, "poll_seconds": poll_seconds, **paths}

    def app_day(self, night: bool | None = None) -> dict:
        day = read_day(self.directory, night)
        with suppress(sqlite3.Error), self._checks() as db:  # Orders and limits are shown also without the line.
            day["checks"] = [{"from": began, "to": ended, "count": number, "status": status,
                              "said": said({"status": status, "reasons": json.loads(reasons)})}
                             for began, ended, number, status, reasons in db.execute(
                                 "SELECT * FROM checks WHERE ended>=? ORDER BY rowid", (shown_since(day),))]
        return day | {"orders": _explained(day["orders"])}

    def app_orders(self, before: str) -> dict:
        """The orders of earlier days, the latest first, and whether there are `more`. `before` is the oldest time that the page has."""
        found = older_orders(self.directory, before)
        return {"orders": _explained(found["orders"]), "more": found["more"]}

    def app_paper_journal(self) -> dict:
        from grande_alpha.research.paper.journal import read_journal

        journal = read_journal(self.directory / "agent-paper.db")
        found = {name: journal[name] for name in ("session", "fills", "fill_count")}
        with suppress(KeyError, TypeError, ValueError):  # Without a run, with GRANDE's own tests, or with a rule of an earlier version.
            found["values"] = values(parse_strategy(journal["session"]["strategy_profile"]), least_confidence(self._setup()[0]))
        return found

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
