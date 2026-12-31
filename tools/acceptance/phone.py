"""The phone app's answers, with Android's part replaced by a made-up shell."""

from __future__ import annotations

import ast
import asyncio
import contextlib
import json
import re
import sqlite3
import sys
import threading
import time
import webbrowser
from datetime import UTC, datetime, timedelta
from datetime import time as clock_time
from inspect import signature
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import keyring

import grande_alpha
from grande_alpha.broker.base import BrokerError
from grande_alpha.broker.oauth import SIGN_IN_SECONDS, OAuthCallbackServer
from grande_alpha.data.live_data import LiveDataService
from grande_alpha.domain.policy import EASTERN, trading_date
from grande_alpha.execution.candidate_profile import (
    SESSION_FIELDS,
    example_candidate,
    validate_candidate,
)
from grande_alpha.execution.check_words import said, why
from grande_alpha.execution.day_records import blank_day
from grande_alpha.execution.equity_ledger import EquityLedger
from grande_alpha.execution.mixed_engine import MixedExecutionEngine, mixed_candidate_digest
from grande_alpha.execution.session_runtime import BrokerSessionRuntime, can_buy
from grande_alpha.execution.session_worker import EXIT_ANSWER_SECONDS
from grande_alpha.execution.situation import _naming, clock, loss_trouble, rule_waits, situation
from grande_alpha.execution.worker_control import WorkerControlStore
from grande_alpha.execution.worker_ipc import failure_text
from grande_alpha.execution.worker_status import saved_live_session
from grande_alpha.interfaces.phone import PhoneApp, _Watch, _Worker
from grande_alpha.interfaces.phone_view import for_phone
from grande_alpha.persistence.store import AuditStore
from grande_alpha.research.paper.etf import DEMO_START, demo_quotes, demo_timestamps
from grande_alpha.strategy.base import WAITS
from grande_alpha.strategy.mixed_portfolio import AllocationPolicy
from grande_alpha.strategy.registry import OUTDATED, STRATEGIES, strategy_profile
from grande_alpha.strategy.stream import QuoteStream

from .common import PAPER, before_the_night, record_order, rejected, require
from .desk import HELD, NOW, TABLE, failed, lacks, live, paper
from .engine import _EngineFixture


class _Shell:
    """What the Android side offers: a visible service and an encrypted store."""

    def __init__(self) -> None:
        self.services, self.shown, self.alerts, self.text, self.secrets, self.hindered = 0, [], [], "", {}, ""
        self.notices: list[tuple[str, str]] = []

    def serve(self) -> None:
        self.services += 1

    def rest(self) -> None:
        self.services -= 1

    def show(self, title: str, text: str, live: bool) -> None:
        self.shown.append(f"{'LIVE ' if live else ''}{title} | {text}")

    def alert(self, title: str, text: str, quiet: bool) -> None:
        self.alerts.append(f"quiet {title}" if quiet else title)
        self.text = text

    def notice(self, title: str, text: str) -> None:
        self.notices.append((title, text))

    def hindrance(self) -> str:
        return self.hindered

    def read(self, name: str) -> str | None:
        return self.secrets.get(name)

    def write(self, name: str, value: str) -> None:
        self.secrets[name] = value

    def remove(self, name: str) -> bool:
        return self.secrets.pop(name, None) is not None


def _check_shell() -> None:
    """Python's calls fit the app's own shell, which no check here can run: an alarm with one word too many would never come."""
    offered = re.findall(r"^    fun (\w+)\((.*?)\)", (Path(__file__).resolve().parents[2] / "android/src/main/kotlin/Shell.kt").read_text(encoding="utf-8"), re.MULTILINE)
    taken = {name: [*signature(method).parameters][1:] for name, method in vars(_Shell).items() if not name.startswith("_")}
    require({name: re.findall(r"(\w+):", given) for name, given in offered} == taken, f"The app's shell offers {offered}, and the checks use {taken}")


def _trades(path: Path, account: str, now: datetime) -> None:
    """Two shares bought and one sold yesterday, and an order of a moment ago whose reply was lost."""
    ledger = EquityLedger(path)
    ledger.close()
    with contextlib.closing(sqlite3.connect(path)) as db, db:
        db.executemany("INSERT INTO receipts VALUES(NULL,'','mixed_order','','',?)", [(json.dumps({"ref": ref, "reasons": [reason]}),) for ref, reason in (("2", "MOVE_TURNED_AROUND"), ("3", "fixture"))])
        for ref, side, quantity, price, state, at in (
                ("1", "buy", 2, 80, "terminal", now - timedelta(days=1, hours=2)),
                ("2", "sell", 1, 90, "terminal", now - timedelta(days=1)), ("3", "buy", None, None, "unknown", now)):
            record_order(db, account, ref, side, quantity, price, at.isoformat(), state=state)


def _check_watch(app: PhoneApp, shell: _Shell) -> None:
    """What the owner reads and hears while the phone is in a pocket: each trouble once, when it has lasted long enough, and at night only the worst."""
    start = datetime(2026, 12, 28, 15, tzinfo=UTC)
    minute = ahead = 0.0  # What has passed, and how far the phone's clock is ahead.

    def now(zone=None):
        return (start + timedelta(minutes=minute + ahead)).astimezone(zone)

    def moment(minute: float) -> str:
        return (start + timedelta(minutes=minute)).isoformat()

    def status(at, running=True, phase="Running", error="", slow=False, **cycle):
        return {"version": grande_alpha.__version__, "running": running, "phase": phase, "error": error, "connected": True, "research": {}, "account": "TEST-1",
                "data_coverage": {"clock_slow": slow},
                "last_cycle": {"at": moment(at), "status": "NO_TICKET", "reasons": [], "order": None, "unread_since": None} | cycle}

    refused = {"status": "RISK_BLOCKED", "reasons": ["TQQQ: The broker refused it"]}
    order = {"order": {"text": "buy TQQQ, about $10", "at": moment(1)}}
    sending = {"order": {"text": "buy TQQQ, about $10", "at": moment(1507), "taken": False}}
    lost = {"status": "READ_UNAVAILABLE", "unread_since": moment(350)}  # Ten minutes before the close.

    def lacks(at, since, *names, **cycle):
        """A check with something held, and what has been missing for how long."""
        answered = status(at, **cycle, holdings={"TQQQ": .3282}, without={name: [moment(since), "QUOTE_NOT_EXECUTABLE" if name == "TQQQ" else ""] for name in names})
        return answered | {"data_coverage": {"rule_state": "no_prices", "rule_note": "No fresh QQQ price"}}

    with (patch("grande_alpha.interfaces.phone.utc_now", lambda: now(UTC)), patch.object(app.client, "request") as answer,
          patch("grande_alpha.interfaces.phone._elapsed", lambda: minute * 60),
          patch("grande_alpha.execution.day_records.utc_now", lambda: now(UTC))):
        watch = _Watch(app, None)
        for minute, answered, told, line in (
                (0, status(0), [], "LIVE Live, watching | Checked"), (1, status(1, **order), [], "Live, watching |"),
                (2, status(2, **order), [], "Live, watching |"),
                (3, status(3, **refused), ["Order refused"], "LIVE Live, order refused | Asks again"), (3.4, status(3.4, status="HOLDING_WITHOUT_DATA"), [], "Live, watching |"),
                (3.6, status(3.6), [], "Live, watching |"), (4, status(4, **refused), [], "order refused"),
                (4.5, status(4.5, order={"text": "sell TQQQ, about $10", "at": moment(4.5)}), [], "Live, watching |"),
                (5, status(5, status="READ_UNAVAILABLE", unread_since=moment(-1)), ["Robinhood is silent"], "Live, no answer | Since"),
                (6, status(6, slow=True), [], "Live, clock is slow | Nothing trades"), (8, status(8, slow=True), ["Phone clock is slow"], "Live, clock is slow |"),
                (9, status(9, status="WAITING_ON_ORDER"), [], "Live, order open |"),
                (14, lacks(14, 4.4, "TQQQ", status="WAITING_ON_ORDER", order={"text": "sell TQQQ, about $10", "at": moment(4.5)}), ["Order still open"], "Live, order open | Since"),  # No check has looked at a price since.
                (15, status(15), [], "Live, watching |"), (16, status(15), [], "Live, watching |"),
                (23, status(15), ["No checks"], "Live, no checks | Since"), (24, status(24), [], "Live, watching |"),
                (25, TimeoutError(), [], "LIVE May still trade | No answer since"), (26, TimeoutError(), ["May still trade"], "May still trade |"),
                (27, TimeoutError(), [], "May still trade |"),
                (27.5, status(27.5, **refused), ["Order refused"], "order refused"), (28, status(28), [], "Live, watching |"),
                (34.9, status(34.9), [], "Live, watching |"),
                # What is held cannot be sold, or its rule has no prices. One missed check is no trouble, and five minutes are told once.
                (39.8, lacks(39.8, 35, "TQQQ"), [], "Live, holds TQQQ |"), (40, lacks(40, 35, "TQQQ"), ["Cannot sell"], "LIVE Live, cannot sell | TQQQ, no price"),
                (41, lacks(41, 35, "TQQQ", "signal", "QQQ"), [], "Live, cannot sell |"), (43, lacks(43, 39, "signal", "QQQ"), [], "Live, holds TQQQ |"),
                (44, lacks(44, 39, "signal", "QQQ"), ["No QQQ prices"], "Live, no prices |"), (57, lacks(57, 56, "TQQQ"), [], "Live, holds TQQQ |"), (62, lacks(62, 56, "TQQQ"), ["Cannot sell"], "Live, cannot sell |"),
                # The market closes at minute 360 and opens at minute 1410. What the last check found is no trouble meanwhile, nor at the opening.
                (359.8, status(359.8, status="WAITING_ON_ORDER", slow=True), [], "Live, order open |"),
                (366, status(359.8, status="WAITING_ON_ORDER", slow=True, phase="Waiting for market"), [], "Live, order open |"),
                (367, status(359.9, **lost), [], "Live, waiting | For Robinhood"), (1000, status(359.9, phase="Waiting for market"), [], "LIVE Live, market closed | Opens"),
                (1411, status(359.9, **lost), [], "Live, waiting |"), (1412, status(1412, **lost), [], "Live, waiting |"),
                (1416, status(1416, **lost), ["Robinhood is silent"], "Live, no answer | Since"),
                (1500, status(1500), [], "Live, watching |"),
                (1501, status(1501, running=False, phase="Error", error="Fixture"), ["Ended by itself"], "\nEnded by itself | Nothing is bought or sold now\n"),
                (1502, {**status(1502), "last_cycle": {}}, [], "Live, starting | Takes up to 3 minutes"),
                (1503, status(1503, running=False, phase="Connected"), ["Ended by itself"], "\nConnected | Not trading\n"),
                # This session began and ended between two looks. Its end is told once.
                (1503.1, status(1503, running=False, phase="Error", error="Fixture"), ["Ended by itself"], "Ended by itself |"), (1503.2, status(1503, running=False, phase="Error", error="Fixture"), [], "Ended by itself |"),
                (1504, status(1504, running=False) | {"held": ["0.328200 TQQQ", "2.000000 SQQQ"]}, [], "\nNobody is watching | 0.3282 TQQQ and 2 SQQQ still held"),
                (1505, status(1505, running=False) | {"order_unresolved": True}, [], "One order has no answer | GRANDE looks for it when it runs again\n"),
                (1506, status(1506, running=False) | {"order_unresolved": True, "order_unclear": True}, [], "One order has no answer | Look for it in the Robinhood app"),
                (1506, status(1506, running=False) | {"research": paper()["research"]}, [], "\nPlay money | 6 min left\n"),
                # That an order went out is no news. What it bought or sold is, once that is known.
                (1507, status(1507, status="SETTLING", **sending), [], "Live, checking an order |"), (1507.1, status(1507.1, status="WAITING_FOR_YES", **sending), [], "Live, needs your yes |"),
                (1508.2, status(1508.2, status="WAITING_FOR_YES", **sending, holdings={"TQQQ": .3282}), ["Robinhood wants your yes"], "Live, needs your yes | In the Robinhood app"),
                (1508.4, status(1508.4, status="READ_UNAVAILABLE", unread_since=moment(1508.4), wants_yes=True, **sending), [], "Live, needs your yes |"),
                (1508.6, status(1508.6, status="WAITING_FOR_YES", **sending), [], "Live, needs your yes |"), (1508.7, status(1508.7, **sending), [], "Live, watching |"),
                (1508.8, status(1508.8, order=sending["order"] | {"taken": True}), [], "Live, watching |"),
                (1509, status(1509, status="WAITING_TO_RETRY", failed=failed(2)), [], "Live, watching |"),
                (1510, status(1510, status="WAITING_TO_RETRY", failed=failed(3)), ["Robinhood takes no orders"], "Live, orders fail |")):
            answer.side_effect = [answered]
            shell.alerts.clear()
            watch.look()
            require(shell.alerts == told and line in f"\n{shell.shown[-1]}\n",
                    f"Minute {minute}: the owner would hear {shell.alerts} instead of {told}, and read {shell.shown[-1]}")
            require("Robinhood wants your yes" not in told or "0.3282 TQQQ cannot be sold" in shell.text, f"The alarm hides what cannot be sold: {shell.text}")
        _check_night_alarms(app, shell, status)
        _check_told_orders(app, shell, status)
        with patch.multiple("grande_alpha.interfaces.phone", open_records=lambda _directory: contextlib.nullcontext(), loss_stop=lambda *_: None,
                            read_day=lambda _directory: blank_day() | {"approval": {"starts_at": None, "expires_at": moment(1530)}}):
            for minute in (1510, 1515):
                answer.side_effect = [lacks(minute, 1510, "signal", "QQQ", status="HOLDING_WITHOUT_DATA", reasons=["TQQQ: 5 of 90 minutes"])]
                watch.look()
        require("The approval may end before TQQQ is sold" in shell.text, f"The owner hears of a sale after the approval: {shell.text}")
        # What the engine says for a PC is said for a phone, in the alarm and to the page.
        account = SimpleNamespace(scope=SimpleNamespace(account_number="TEST-1"), ledger=SimpleNamespace(
            unresolved=lambda _account: [{"ref": "1", "order_id": None, "state": "unknown"}], bound_order_ids=lambda _account: set()))
        try:
            asyncio.run(MixedExecutionEngine._require_no_open_order(account, []))
        except RuntimeError as error:
            unsettled = error
        for error, needed in ((unsettled, "Choose Resolve the order"), (BrokerError("x"), "sign in again with Connect"),
                              (KeyError("x"), "(KeyError)")):
            error = failure_text("live session", error)
            answer.side_effect = [status(1503), *[status(1503, running=False, phase="Error", error=error)] * 2]
            watch.look()
            watch.look()
            page = json.loads(app.answer("status", "{}"))["error"]
            require(needed in shell.text and needed in page and "session resolve" not in shell.text + page and "worker.log" not in shell.text + page,
                    f"A phone's owner reads: {shell.text} {page}")
        # A failure of Android's part does not end the watch, and what the owner ended himself is no alarm.
        for ended, told in ((False, ["Nobody is watching"]), (True, [])):
            app.ended, shell.services, living = ended, 1, [True, True, False]
            shell.alerts.clear()
            watch = _Watch(app, SimpleNamespace(is_alive=lambda living=living: living.pop(0), join=lambda _seconds: None))
            answer.side_effect = [status(1504), status(1505)]
            with patch.object(shell, "show", side_effect=[RuntimeError("fixture"), None]):
                watch.run()
            require(shell.alerts == told and not shell.services, f"The end was told as {shell.alerts}, with {shell.services} services left on")
        answer.side_effect = [status(1506, running=False, phase="Connected"), status(1506)]
        watch.look()
        require(not shell.alerts, f"The owner pressed STOP and connected again, but was told {shell.alerts}")
        app.ended, shell.hindered = False, "Restricted"
        watch.look()
        require(shell.alerts == ["Android holds GRANDE back"], f"Android's setting was not told: {shell.alerts}")
        shell.hindered = ""
        # The owner sets a slow clock right between two checks. That is no gap in the checks.
        shell.alerts.clear()
        for minute, ahead in ((1510, 0), (1510.5, 0), (1510.6, 10), (1510.9, 10)):
            answer.side_effect = [status(1510)]
            watch.look()
            require(not shell.alerts, f"At minute {minute}, with the clock set forward by {ahead}, the owner would hear {shell.alerts}")
        ahead = 0
        # An unused engine exits after half an hour, but not while the page is in use.
        for used, exits in ((1540, []), (1511, ["shutdown"])):
            minute = used
            app.answer("app_setup_read", "{}")
            minute = 1545
            answer.reset_mock()
            idle = status(1506, running=False, phase="Connected")
            # While the engine still looks after an order, it stays.
            answer.side_effect = [idle | {"order_look": "SETTLING"}, idle, {}]
            watch.look()
            require(answer.call_count == 1, "The engine left while it looked after an order")
            app.used -= (minute - used) * 60
            watch.look()
            asked = [call.args[0] for call in answer.call_args_list]
            require(asked == ["status", "status", *exits], f"After a last use at minute {used} the watch asked for {asked} at minute 1545")
            require(not exits or answer.call_args.kwargs["timeout_seconds"] == EXIT_ANSWER_SECONDS, "The watch does not wait until the engine has ended")
        shell.alerts.clear()
        # Without its records the phone cannot tell how an order ended, so the owner is asked to look, once.
        with patch.object(app, "app_day", side_effect=sqlite3.DatabaseError("fixture")):
            for taken in (False, True, True):
                answer.side_effect = [status(1546, order={"at": moment(1546), "text": "sell TQQQ, about $10", "taken": taken})]
                watch.look()
        require(shell.alerts == ["Order sent"] and "Check the fill" in shell.text, f"With damaged records an order is told as {shell.alerts}: {shell.text}")
        # Equal checks make one line; another result or a silence starts a new one. A damaged file is replaced.
        (app.directory / "phone-checks.db").write_bytes(b"damaged" * 999)
        require(not ask_day(app)["checks"], "A damaged line of checks was shown")
        for minutes, result in ((0, "NO_TICKET"), (6, "NO_TICKET"), (7, "RISK_BLOCKED"), (8, "NO_TICKET"), (20, "NO_TICKET")):
            app.record_check({"at": moment(minutes), "status": result, "reasons": []})
        minute = 60
        lines = [(line["status"], line["count"]) for line in ask_day(app)["checks"]]
        require(lines == [("NO_TICKET", 2), ("RISK_BLOCKED", 1), ("NO_TICKET", 1), ("NO_TICKET", 1)], f"The day's line is wrong: {lines}")
        minute = 1440
        require(not ask_day(app)["checks"], "Yesterday's checks were shown as today's")


def _check_night_alarms(app: PhoneApp, shell: _Shell, status) -> None:
    """In the night market only what cannot wait rings, and the rest is judged afresh at the opening."""
    began = datetime(2026, 12, 29, 6, tzinfo=UTC)  # 1 AM in New York, and minute 900 of status(). The market opens at minute 510.
    minute, sent, loss, holding = 0.0, None, None, []  # When the night order that has not ended was sent, the loss stop, and what is held.

    def now() -> datetime:
        return began + timedelta(minutes=minute)

    def checked(at, **more) -> dict:
        return status(900 + at, **more) | {"market": {"night": True}}

    def ended(error="Fixture", **left) -> dict:
        return checked(minute, running=False, phase="Error", error=error) | {"held": [], "order_unresolved": False} | left

    def recorded(*_which) -> dict:
        if sent == "unreadable":
            raise sqlite3.DatabaseError("fixture")
        waits = began + timedelta(minutes=sent or 0)
        order = {"side": "buy", "symbol": "SQQQ", "shares": 3.0, "price": 17.7, "at": waits.isoformat(), "asked": None,
                 "waits_until": (waits + timedelta(minutes=1)).isoformat(), "until": "2026-12-30T01:00:00+00:00"}
        return blank_day() | {"approval": {"starts_at": None, "expires_at": None, "night": True}, "night_order": None if sent is None else order, "held": holding}

    def order(at, side) -> dict:
        return {"order": {"text": f"{side} SQQQ, about $53", "at": (began + timedelta(minutes=at)).isoformat()}}

    refused, held = {"status": "RISK_BLOCKED", "reasons": ["TQQQ: The broker refused it"]}, ["0.328200 TQQQ"]
    kept = {"status": "WAITING_ON_ORDER", "reasons": ["NIGHT_ORDER_STAYS_OPEN"]}
    waiting, stopped = {"slow": True, "status": "WAITING_ON_ORDER"}, {"running": False, "phase": "Stopped"}
    unnumbered = {"night_open": True, "order_unresolved": True, "held": []}
    elsewhere = {"night_order": {"text": "buy 3 SQQQ at $17.70", "until": "2026-12-30T01:00:00+00:00"}, "order_unresolved": True, "order_open": True}
    with (patch.object(app.client, "request") as answer, patch("grande_alpha.interfaces.phone._elapsed", lambda: minute * 60),
          patch("grande_alpha.execution.day_records.utc_now", now),
          patch.multiple("grande_alpha.interfaces.phone", utc_now=now, read_day=recorded, open_records=lambda _directory: contextlib.nullcontext(), loss_stop=lambda *_: loss)):
        watch = _Watch(app, None)
        for minute, sent, answered, hindered, heard, line in (
                (0, None, checked(0), "", [], "LIVE Live, watching |"),
                (1, 1, checked(1, order={"text": "buy SQQQ, about $53", "at": now().isoformat()}), "", [], "Live, buying SQQQ | Order waits until"),
                (2, None, checked(2, **refused), "Restricted", [], "Live, order refused |"), (3, None, checked(3, slow=True), "Restricted", [], "Live, clock is slow |"),
                (6, None, checked(6, **waiting), "Restricted", [], "Live, order open |"), (12, None, checked(12, **waiting), "Restricted", [], "Live, order open |"),
                (13, None, TimeoutError(), "Restricted", [], "LIVE May still trade |"), (15, None, TimeoutError(), "Restricted", [], "LIVE May still trade |"),
                # An order that waits is cancelled after a minute. Only ten minutes without an end of it wake the owner, once.
                (16, 16, checked(16), "", [], "Order waits until"), (17, 16, checked(17), "", [], "LIVE Live, buying SQQQ | Order is being cancelled"),
                (26.9, 16, checked(26.9), "", [], "being cancelled"), (27, None, checked(27), "", [], "Live, watching |"),
                (30, 29, checked(30), "", [], "being cancelled"), (35, 29, checked(35, **stopped), "", [], "Stopped"),  # STOP does not end it.
                (37, "unreadable", checked(37, **stopped), "", [], "Records unreadable |"), (39, 29, TimeoutError(), "", [], ""), (40, 29, TimeoutError(), "", ["Night order may be open"], ""), (55, 29, checked(55), "", [], "being cancelled"),
                # The count goes on when the owner has reviewed another account since, of which the day tells now.
                (57, None, checked(57), "", [], "Live, watching |"), (60, 59, checked(60), "", [], "being cancelled"), (61, 59, checked(61, **stopped) | elsewhere, "", [], ""), (62, None, checked(62, running=False, phase="Reviewed") | elsewhere, "", [], ""),
                (70, None, checked(70, running=False, phase="Reviewed") | elsewhere, "", ["Night order may be open"], "An order may still be open |"),
                # A silent engine wakes nobody at night, also while the records cannot be read.
                (80, None, checked(80), "", [], "Live, watching |"), (81, "unreadable", TimeoutError(), "", [], "May still trade |"), (83, "unreadable", TimeoutError(), "", [], "May still trade |"),
                # A session that waits for Robinhood does not say whether it trades at night. While the records do not say it either, what was known last counts.
                (84, "unreadable", checked(84, **stopped), "", [], "Records unreadable |"), (85, "unreadable", checked(85, phase="Waiting for Robinhood"), "Restricted", [], "Live, waiting | Records unreadable"),
                # At the opening nothing is left of the night: what is still wrong then has to last again.
                (509.95, None, checked(509.95, slow=True, **order(509.9, "buy")), "Restricted", [], "Live, clock is slow |"),
                (510.03, None, checked(510.03, slow=True, **order(510.02, "sell")), "Restricted", ["Android holds GRANDE back"], "Live, clock is slow |"),
                (511.9, None, checked(511.9, slow=True), "Restricted", [], "Live, clock is slow |"), (512.1, None, checked(512.1, slow=True), "Restricted", ["Phone clock is slow"], "Live, clock is slow |"),
                # A night order that Robinhood keeps open by day is no order that waits for a yes: also now it rings after ten minutes, and once.
                (516, 514.9, checked(516, **kept), "", [], "Live, order open | Since"), (521, 514.9, checked(521, **kept), "", [], "Live, order open | Since"),
                (526.1, 514.9, checked(526.1, **kept), "", ["Night order may be open"], "Live, order open | Since"), (530, 514.9, checked(530, **kept), "", [], "Live, order open | Since"),
                # A night order without a number after STOP: the day does not name it, and it may rest all the same. One that
                # waits for the owner's yes is not at the market.
                (531, None, checked(531), "", [], "Live, watching |"), (532, None, checked(532, **stopped) | unnumbered, "", [], ""),
                (542.1, None, checked(542.1, **stopped) | unnumbered, "", ["Night order may be open"], ""), (543, None, checked(543), "", [], "Live, watching |"),
                (544, None, checked(544, **stopped) | unnumbered | {"order_look": "WAITING_FOR_YES"}, "", [], ""),
                (555, None, checked(555, **stopped) | unnumbered | {"order_look": "WAITING_FOR_YES"}, "", [], ""),
                # A new night begins at the close, and on the eve of New Year's Day the market closes: now everything rings as by day.
                (899.95, None, checked(899.95), "", [], "Live, watching |"), (900.03, None, checked(900.03, **order(900.02, "buy")), "", [], "Live, watching |"),
                (4019, None, checked(4019), "Restricted", [], "Live, watching |"),
                (4021, None, checked(4019, phase="Waiting for market"), "Restricted", ["Android holds GRANDE back"], "Live, market closed | Opens")):
            answer.side_effect, shell.hindered = [answered], hindered
            shell.alerts.clear()
            watch.look()
            require(shell.alerts == heard and line in shell.shown[-1], f"At {now():%a %H:%M} UTC, minute {minute}, with a night order of minute {sent}, the owner would hear {shell.alerts} instead of {heard}, and read {shell.shown[-1]}")
        shell.hindered, minute = "", 60
        answer.side_effect = [checked(60)] * 3
        watch.look()  # From now on it is night.
        loss = {"at": now().isoformat(), "today": True, "paused": False, "until": None}
        shell.alerts.clear()
        watch.look()
        watch.look()
        require(shell.alerts == ["Loss limit reached"] and "It still sells" in shell.text, f"At night a loss stop is told as {shell.alerts}: {shell.text}")
        watch, holding = _Watch(app, None), [{"symbol": "TQQQ", "quantity": .3282, "cost": 20.0, "at_night": False}]
        watch.known.clear()
        answer.side_effect = [checked(60, holdings={"TQQQ": .3282})]
        watch.look()
        require("TQQQ rests until" in shell.text and "still sells" not in shell.text, f"The owner hears of a loss stop while his fund rests: {shell.text}")
        loss, holding = None, []
        # Only a lost connection that leaves nothing ends a session without a sound. After every other end something may be at Robinhood,
        # also what GRANDE has not recorded, or a new approval is needed.
        lost = failure_text("live session", BrokerError("x"))
        over = "The approved time window has ended; review and start a setup that expires later"
        for end, heard in ((ended(lost), "quiet Ended by itself"), (ended(lost, held=held), "Ended by itself"), (ended(lost, order_unresolved=True), "Ended by itself"), (ended(lost, held=None), "Ended by itself"),
                           (ended("The broker reports 3.0 SQQQ but GRANDE recorded 0. It cannot trade this account until they match"), "Holdings differ"),
                           (ended("Robinhood lists an open order that is not in GRANDE's records (SQQQ buy). Let it finish"), "Ended by another order"),
                           (ended(over), "Approved time is over"), (ended("Authorization has been revoked"), "Ended by itself"), (ended("live session failed (KeyError); see worker.log"), "Ended by itself")):
            watch, answer.side_effect = _Watch(app, None), [checked(60), end]
            shell.alerts.clear()
            watch.look()
            watch.look()
            require(shell.alerts == [heard], f"At night the end {end['error']!r} with {end['held']} held is told as {shell.alerts}")
        # An order that may still fill is told with the end, instead of the comfort that nothing is bought any more.
        for left, line in (({}, r"Nothing is bought or sold now\. "), (elsewhere, r"An order may still be open until [\w ]*\d:\d\d [AP]M\. .*You can cancel an open order in its app\."),
                           (elsewhere | {"held": held}, r"Nobody manages 0\.3282 TQQQ\. An order may still be open until [\w ]*\d:\d\d [AP]M\. .*You can cancel an open order in its app\.")):
            watch, answer.side_effect = _Watch(app, None), [checked(60), ended(over, **left)]
            watch.look()
            watch.look()
            require(re.match(line, shell.text), f"With {left} left the end of a session is told as {shell.text}")
        # An order that a session left open and that fills later is told once, at night without a sound. Without a fill, or in a new session, it is no news.
        for at, was, now_held, between, heard, line in (
                (60, [], ["3.000000 SQQQ"], {}, ["quiet Order filled"], "Nobody manages 3 SQQQ."), (600, [], ["3.000000 SQQQ"], {}, ["Order filled"], "Nobody manages 3 SQQQ."),
                (600, held, [], {}, ["Order filled"], "Nothing is held now."), (600, held, held, {}, [], ""),
                (600, [], ["3.000000 SQQQ"], {"running": True, "phase": "Running"}, [], "")):
            watch, minute = _Watch(app, None), at
            open_still, settled = ({**stopped, "held": was} | elsewhere | {"night_order": None}), {**stopped, "held": now_held, "order_unresolved": False}
            answer.side_effect = [checked(at), *(checked(at) | more for more in (open_still, open_still, open_still | between, settled, settled))]
            shell.alerts.clear()
            for _look in range(6):
                watch.look()
            require(shell.alerts == heard and (not heard or shell.text.startswith(line)), f"From {was} to {now_held} after the end is told as {shell.alerts}: {shell.text}")
        minute = 60
        # What came without a sound rings at the opening, unless the owner has started or ended a session since. Until then the engine stays.
        for name, phase, heard in (("nothing", "Error", ["Ended by itself"]), ("a new session", "Stopped", []), ("a review", "Reviewed", []), ("STOP", "Error", [])):
            minute, watch = 60, _Watch(app, None)
            answer.side_effect, app.used, app.ended = [checked(60), ended(lost)], 60 * 60, False
            watch.look()
            watch.look()
            for minute in (100, 509.95, 510.03, 511):
                app.ended = name == "STOP"
                answer.reset_mock()
                answer.side_effect = [checked(100) if minute == 100 and name == "a new session" else ended(lost) | {"phase": phase}, {}]
                shell.alerts.clear()
                watch.look()
                asked = [call.args[0] for call in answer.call_args_list]
                require(shell.alerts == (heard if minute == 510.03 else []), f"A quiet end at 2 AM and then {name}: at minute {minute} the owner hears {shell.alerts}")
                require("shutdown" not in asked or minute > 510 or not heard, f"The engine left at minute {minute}, before the end of the session was told")
        app.ended, minute = False, 60
        # An engine that has gone leaves nobody who could tell it later, so it rings at once, unless the owner has ended it.
        for last, by_owner, heard in ((checked(60), False, ["Nobody is watching"]), (ended(lost), False, ["quiet Ended by itself", "Ended by itself"]), (ended(lost), True, ["quiet Ended by itself"])):
            living = [True, True, False]
            watch = _Watch(app, SimpleNamespace(is_alive=lambda living=living: living.pop(0), join=lambda _seconds, ends=by_owner, living=living: setattr(app, "ended", ends and len(living) == 1)))
            answer.side_effect = [checked(60), last]
            shell.alerts.clear()
            watch.run()
            shell.services += 1
            require(shell.alerts == heard, f"An engine that went at night, by the owner {by_owner}, is told as {shell.alerts}")
        app.ended = False
        # The night does not depend on the page's judgement.
        answer.side_effect, shell.hindered = [checked(60)] * 2, "Restricted"
        shell.alerts.clear()
        with patch("grande_alpha.interfaces.phone.view", side_effect=TypeError("fixture")):
            for _look in range(2):
                with contextlib.suppress(TypeError):
                    watch.look()
        require(not shell.alerts, f"Without the page's judgement the owner hears {shell.alerts} at night")
        shell.hindered = ""


def _check_told_orders(app: PhoneApp, shell: _Shell, status) -> None:
    """The owner hears what was bought and sold, once for all pieces of it, and what only he can do: say yes, or sell what GRANDE could not."""
    began = datetime(2026, 12, 29, 6, tzinfo=UTC)  # As in the check of the night: 1 AM in New York.
    minute, orders, holding, watch = 0.0, [], [], None

    def now() -> datetime:
        return began + timedelta(minutes=minute)

    def order(at, state="filled", symbol="TQQQ", quantity=1.0, side="buy", night=True) -> dict:
        return {"at": (began + timedelta(minutes=at)).isoformat(), "side": side, "symbol": symbol, "quantity": quantity if state == "filled" else None,
                "dollars": 80.02 * quantity, "state": state, "night": night, "reasons": []}

    def kept(at_night, unsold=False) -> dict:
        return {"symbol": "TQQQ", "quantity": 1.0, "cost": 80.0, "at_night": at_night, "unsold": unsold}

    def look(at, *listed, held=(), more=None, **cycle) -> list[str]:
        """What a look at this minute tells, with these orders and holdings in the records."""
        nonlocal minute, orders, holding
        minute, orders, holding = at, [*listed], [*held]
        cycle = {"holdings": {item["symbol"]: item["quantity"] for item in held}} | cycle
        answer.side_effect = [status(900 + minute, **cycle) | {"market": {"night": True}} | (more or {})]
        shell.alerts.clear()
        watch.look()
        return [*shell.alerts]

    with (patch.object(app.client, "request") as answer, patch("grande_alpha.interfaces.phone._elapsed", lambda: minute * 60),
          patch("grande_alpha.execution.day_records.utc_now", now),
          patch.multiple("grande_alpha.interfaces.phone", utc_now=now, open_records=lambda _directory: contextlib.nullcontext(), loss_stop=lambda *_: None, read_day=lambda *_which: blank_day() | {
              "approval": {"starts_at": None, "expires_at": None, "night": True}, "orders": orders, "held": holding})):
        watch, stopped, pieces = _Watch(app, None), {"running": False, "phase": "Stopped"}, (order(1), order(2.1, quantity=2.0))
        by_day = order(510, side="sell", night=False)
        for at, listed, heard, more in (
                (1, [order(1, "open")], "", {}), (2, [order(1)], "", {}), (3, pieces, "", {}), (4.6, [*pieces, order(3.5, "ended")], "quiet Order filled: Bought 3 TQQQ for $240.06.", {}),
                # One that seemed never to have arrived and fills after all is told as well. One of the night that nobody took is no news.
                (6, [order(6, "unknown", "SQQQ")], "", {}), (9, [order(6, "absent", "SQQQ")], "", {}), (20, [order(6, symbol="SQQQ")], "", {}), (21.6, [order(6, symbol="SQQQ")], "quiet Order filled: Bought 1 SQQQ for $80.02.", {}),
                (510.1, [by_day | {"state": "open"}], "", {}), (512, [by_day], "", {}), (513.6, [by_day], "Order filled: Sold 1 TQQQ for $80.02.", {}),
                (514, [order(514, "ended", night=False)], "", {}), (516, [order(514, "ended", night=False)], "Order not filled: Buy TQQQ did not fill.", {}),
                (517, [order(517)], "Order filled: Bought 1 TQQQ for $80.02.", stopped), (518, [order(517)], "", stopped)):
            told = [f"{title}: {shell.text}" for title in look(at, *listed, more=more)]
            require(told == ([heard] if heard else []), f"At minute {at} the owner hears of his orders {told} instead of {heard!r}")
        # What fills after STOP is told once, by what is held now.
        watch, looks, late = _Watch(app, None), stopped | {"order_unresolved": True, "order_look": "SETTLING", "held": []}, stopped | {"order_unresolved": False, "held": ["1.000000 TQQQ"]}
        heard = look(520) + look(520.1, more=looks) + look(521, more=looks) + look(522, order(519, night=False), more=late) + look(523, order(519, night=False), more=late)
        require(heard == ["Order filled"] and shell.text.startswith("Nobody manages 1 TQQQ."), f"A late fill after STOP is told as {heard}: {shell.text}")
        # With Trade approvals the first request of a night comes without a sound. It rings only while it holds back a sale, and what rests has none.
        for name, held, expected in (("nothing", [], {}), ("what rests", [kept(False)], {}), ("a fund of the night", [kept(True)], {12: ["Robinhood wants your yes"]})):
            watch = _Watch(app, None)
            heard = {at: told for at in (0, 1, 2, 9, 12, 20, 30, 31) if (told := look(at, held=held, status="NO_TICKET" if at in {0, 30} else "WAITING_FOR_YES"))}  # A yes came before minute 30.
            require(heard == {1: ["quiet Robinhood wants your yes"], **expected}, f"While {name} is held, the requests of a night are told as {heard}")
        # A sale that failed before the close is told with a sound, once: until the opening only the owner can sell.
        watch = _Watch(app, None)
        heard = [title for at in (0, 1, 60) for title in look(at, held=[kept(False, unsold=True)])]
        require(heard == ["TQQQ could not be sold"] and re.match(r"It rests until \d+:\d\d [AP]M\. You can sell it in the Robinhood app\.$", shell.text), f"A fund that could not be sold is told as {heard}: {shell.text}")
        # An order that Robinhood took and does not list goes to the owner once.
        watch = _Watch(app, None)
        heard = [title for at in (520, 521, 522) for title in look(at, status="SETTLING", reasons=["ORDER_NOT_LISTED"] if at > 520 else [], order={"at": now().isoformat(), "text": "buy TQQQ, about $80"})]
        require(heard == ["Last order not listed"], f"An order that is not listed is told as {heard}")


def _check_words() -> None:
    """The engine's refusals name nothing that only a PC has, and the one that the page looks for keeps its beginning."""
    package = Path(grande_alpha.__file__).parent
    for path in package.rglob("*.py"):
        if {"ui", "cli", "desktop", "windows", "upgrade.py"} & set(path.relative_to(package).parts):
            continue
        for refusal in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            for part in ast.walk(refusal) if isinstance(refusal, ast.Raise) else ():
                text = for_phone(part.value) if isinstance(part, ast.Constant) and isinstance(part.value, str) else ""
                require(not re.search(r"session [a-z-]+[`']|command line|Receipts|computer|user guide", text),
                        f"{path.name}:{part.lineno if text else 0}: a phone's owner would read: {text}")
    label = next(label for key, label, _kind in SESSION_FIELDS if key == "account_number")
    try:
        asyncio.run(BrokerSessionRuntime._verify_live_account(SimpleNamespace(broker=SimpleNamespace(get_accounts=AsyncMock(return_value=[]))), "1"))
    except RuntimeError as error:
        require(str(error).startswith(f"{label}: "), f"The page does not find the field of the account number by: {error}")


def _check_prices(app: PhoneApp) -> None:
    """The day's prices of QQQ: thinned, in order, a gap left open, and nothing made up or created."""
    path, opens = app.directory / "market_v1.db", datetime(2026, 12, 28, 14, 30, tzinfo=UTC)
    require(ask_day(app)["prices"] == [] and not path.exists(), "A look at the prices created their file")
    path.write_bytes(b"damaged" * 999)
    require(ask_day(app)["prices"] == [], "Damaged prices kept the day shut")
    path.unlink()
    LiveDataService(path, None, None, None, None, None).close()
    seconds = [second for second in range(-600, 24_000, 5) if not 7_200 <= second < 9_000]
    with contextlib.closing(sqlite3.connect(path)) as db, db:
        db.executemany("INSERT INTO quote_samples VALUES(?,?,?,?)", [
            (symbol, (opens + timedelta(seconds=second, milliseconds=250)).isoformat(), price + second / 1000, spread)
            for second in seconds for symbol, price, spread in (("QQQ", 600, 60 if second == 23_395 else 1), ("TQQQ", 90, 1))])
    with patch("grande_alpha.execution.day_records.utc_now") as moved:
        found = []
        for hours in (6.6, 24):
            moved.return_value = opens + timedelta(hours=hours)
            found.append(ask_day(app)["prices"])
    times = [second for second, _price in found[0]]
    gaps = {after - before for before, after in zip(times, times[1:], strict=False)}
    require(times[0] == 175 and times[-1] == 23_390 and len(times) == 120 and gaps == {180, 175, 1980}
            and all(price == round(600 + second / 1000, 4) for second, price in found[0]) and not found[1],
            f"The prices of the day are wrong: {found}")


def _check_loss_stop(app: PhoneApp, shell: _Shell, now: datetime) -> None:
    """The loss stop is told when it is reached, and holds back buying until its day is over and its pause is cleared."""
    day = trading_date(now, "all_day_hours").isoformat()
    watch = _Watch(app, None)
    with contextlib.closing(AuditStore(app.directory / "grande_alpha.db")) as audit:
        live = {"running": True, "phase": "Running", "account": "TEST-1", "last_cycle": {}}
        for result, told in ((0, []), (-5, ["Loss limit reached"]), (-5, [])):
            audit.record_mixed_daily_pnl("TEST-1", day, result, 5, scope_digest="a" * 64, recovery_delay=None, recovery_unit="manual")
            shell.alerts.clear()
            watch.find_troubles(live)
            require(shell.alerts == told, f"The loss stop was told as {shell.alerts} instead of {told}")
        with patch("grande_alpha.interfaces.phone.open_records", side_effect=sqlite3.OperationalError("fixture")):
            watch.find_troubles(live)
        watch.find_troubles(live)
        _Watch(app, None).find_troubles(live)
        require(not shell.alerts, "A loss stop that the owner knows of was told again")
        until, reached = (now + timedelta(days=400)).astimezone(), {"at": now.isoformat(), "today": True, "paused": True}
        told = [loss_trouble(reached | {"until": end.isoformat()}, now).text for end in (now, until)]
        require(shell.text.endswith("After today, buying stays off until you clear the pause.") and told[0] == f"Reached at {clock(now)}."
                and f"stays off until {until:%a, %b} {until.day}, {until.year}, {clock(until)}." in told[1], f"The owner reads a wrong end of the pause: {told} {shell.text}")
        state = [ask_day(app)["loss"]]
        with patch("grande_alpha.execution.day_records.utc_now", return_value=now + timedelta(days=1)):
            state.append(ask_day(app)["loss"])
            audit.acknowledge_loss_recovery("TEST-1")
            state.append(ask_day(app)["loss"])
        state.append(ask_day(app)["loss"])
    require([loss and (loss["today"], loss["paused"]) for loss in state] == [(True, True), (False, True), None, (True, False)],
            f"The loss stop is shown wrongly: {state}")


def _check_table() -> None:
    """Every situation of the desktop is told on a phone, too: in few words, and naming nothing that only a PC has."""
    for name, status, known, *_told in TABLE:
        known = {"now": NOW, **known}
        found = situation(status, **known, play=False)
        told = for_phone(" ".join([found.spoken, *(f"{trouble.words} {trouble.line} {trouble.told} {trouble.text}" for trouble in found.troubles)]))
        require(len(found.spoken.split()) <= (18 if found.trouble else 14), f"{name} is told on the phone in {len(found.spoken.split())} words: {found.spoken}")
        require(not re.search(r"`|command line|\bPC\b|computer", told), f"The owner of a phone reads for {name}: {told}")
    told = _naming({"TQQQ": 2, "F": 1}, "12 TQQQ for 1 minute", "For now")
    require(told == "12 TQQQ for 1 minute. 2 TQQQ and 1 F held", f"Part of a number or a word passes for a holding: {told}")


def _check_rule_states() -> None:
    """What the desktop and the phone say of a rule through two days of the demo, asked of the real rules and the real data service."""
    morning, last = (clock(datetime.combine(DEMO_START, at, EASTERN)) for at in (clock_time(10, 1), clock_time(15, 31)))  # When their bar is complete.
    late = "Collecting prices, Watching"
    first, closing = f"Collecting prices, Waiting for {morning}, Watching", f"Collecting prices, Waiting for {last}, Watching"
    for name, began, said_first, said_next in (
            ("qqq_momentum", 0, late, late), ("qqq_momentum", 50, late, late), ("cash", 0, "Collecting prices, Buying no fund", "Collecting prices, Buying no fund"),
            ("opening_breakout", 0, first, first), ("opening_breakout", 50, "Collecting prices, No buying today", first),
            ("close_momentum", 0, closing, closing), ("close_momentum", 50, "Collecting prices, No buying today", closing),
            ("first_half_hour_momentum", 0, "Collecting prices, No buying today", f"Collecting prices, Waiting for {morning}, No buying today")):  # QQQ moves too little.
        profile = strategy_profile(name)
        stream, clocks, heard = QuoteStream(profile), demo_timestamps(QuoteStream(strategy_profile("qqq_momentum"))), ([], [])
        data = SimpleNamespace(stream=stream, blind_minutes=dict, policy=AllocationPolicy(), strategy=profile, scope=SimpleNamespace(allowed_symbols=("TQQQ", "SQQQ"), night=False))
        for minute, at in enumerate(next(clocks) for _ in range(780)):
            if minute < began:
                continue
            quote = demo_quotes(at)["QQQ"]
            signal = stream.observe(at, quote.mid)
            history = SimpleNamespace(ready=minute % 390 >= 30 + (began if minute < 390 else 0), points=[(at, quote.mid)])
            state, note = LiveDataService._rule_state(data, quote, history, signal, set())
            figures = LiveDataService._figures(data, quote, history, signal, {"regime": "neutral", "confidence": 0}, at)
            cover = {"rule_state": state, "rule_note": note, "figures": figures, "signal": signal.reason if signal else "", "strategy": profile.label}
            status = live(cover=cover, at=at.astimezone(UTC).isoformat())
            found = situation(status, now=at)
            require(len(found.words.split()) <= 4 and not found.troubles, f"{name} is told as {found}")
            if [found.words] != heard[minute // 390][-1:]:
                heard[minute // 390].append(found.words)
            if found.words == "No buying today":
                why = rule_waits(status, {}, at)[2]
                require(found.line in why and "next trading day" in why, f"{name} says no reason: {found}")
        # The first bars of a day are only complete a minute later. Until then a rule cannot know that it came too late.
        require([", ".join(words) for words in heard] == [said_first, said_next], f"{name}, begun {began} minutes after the opening, says {heard}")
    # Something is held, and the rule gives no signal. The words are the rule's, and a sale that is due today is named with its time.
    missed = "Missed part of the opening range"
    for state, note, minutes, words, line, text in (
            ("collecting", "Collecting 30 minutes of prices", 90, "Collecting prices", "The rule cannot judge yet", "GRANDE sells after 90 minutes without a signal."),
            ("warming", "Building the opening range", 90, "Waiting for more prices", "The rule cannot judge yet", "Building the opening range. Nothing is bought meanwhile. GRANDE sells"),
            ("no_prices", "No fresh QQQ price", 45, "No QQQ prices", "No buying yet", "GRANDE sells after 45 minutes without a signal."),
            ("no_prices", "The QQQ quote is too wide", 45, "QQQ quote too wide", "No buying yet", "GRANDE sells after 45 minutes without a signal."),
            ("not_today", f"{missed}. TQQQ will be sold within 53 minutes without a signal", 90, "Sale within 53 minutes", missed, "TQQQ will be sold within 53 minutes without a signal."),
            ("not_today", f"{missed}. TQQQ will be sold within 1 minute without a signal", 90, "Sale within 1 minute", missed, "TQQQ will be sold within 1 minute without a signal."),
            ("not_today", f"{missed}. TQQQ will be sold now", 45, "No buying today", missed, "TQQQ will be sold now.")):
        cover, missing = {"rule_state": state, "rule_note": note, "warmup_minutes": 31}, ("signal", *(("QQQ",) if state == "no_prices" else ()))
        found = situation(live("HOLDING_WITHOUT_DATA", f"TQQQ: 12 of {minutes} minutes", held=HELD, cover=cover, without=lacks(12, *missing)), now=NOW)
        require((found.words, found.key) == (words, "prices" if state == "no_prices" else "judging") and found.line.startswith(line) and "0.3282 TQQQ" in found.line
                and text in found.troubles[0].text, f"A holding without a signal is told as {found}")
    require(rule_waits(live(cover={"rule_state": "not_today", "rule_note": f"{missed}. TQQQ will be sold now"}), {}, NOW)[2] == f"{missed}. This rule waits for the next trading day",
            "What is sold already is still going to be sold")
    ends = {"approval": {"expires_at": NOW.replace(hour=21).isoformat()}}
    require("before the approval ends" in rule_waits(live(cover={"rule_state": "not_today", "rule_note": f"{missed}. {WAITS}"}), {}, NOW, ends)[2], "The rule waits for a day after its approval")
    evening, cover = NOW.replace(hour=20), {"rule_state": "not_today", "rule_note": f"{missed}. TQQQ will be sold within 85 minutes without a signal"}
    evening = situation(live("HOLDING_WITHOUT_DATA", "TQQQ: 5 of 90 minutes", held=HELD, cover=cover, at=evening.isoformat(), without=lacks(0, "signal")), now=evening)
    require(evening.words == "No buying today" and "within 85 minutes" in evening.troubles[0].text, f"A sale after the close is told as {evening}")
    # An approval that ends before the sale says so, and until it begins nothing is missing, nor for five minutes after.
    unjudged = live("HOLDING_WITHOUT_DATA", "TQQQ: 5 of 90 minutes", held=HELD, cover=cover, without=lacks(12, "signal"))
    for approved, words, text in ((None, "Sale within 85 minutes", "TQQQ will be sold within 85 minutes"), (85, "No buying today", "The approval may end before TQQQ is sold."), (86, "Sale within 85 minutes", "")):
        found = situation(unjudged, day={"approval": approved and {"starts_at": None, "expires_at": (NOW + timedelta(minutes=approved)).isoformat()}}, now=NOW)
        require(found.words == words and text in found.troubles[0].text, f"A sale beside an approval of {approved} minutes is told as {found}")
    for reasons, paced in (("AAPL: QUOTE_NOT_EXECUTABLE", "TQQQ: ORDER_RATE_LIMIT"), True), (("QUOTE_NOT_EXECUTABLE", "ORDER_RATE_LIMIT"), False):
        found = situation(live("RISK_BLOCKED", *reasons), now=NOW)
        require(("one order a minute" in found.line) is paced, f"An order that waits beside another reason is told as {found}")
    unsold = live("RISK_BLOCKED", "scope expired or not started", held=HELD, without=lacks(40, "TQQQ"))
    for minutes, words, line in ((40, f"Begins {clock(NOW + timedelta(minutes=40))}", "Nothing is sold before. 0.3282 TQQQ held"), (-4, "0.3282 TQQQ", "Cannot sell TQQQ right now"), (-6, "Cannot sell", "No usable price")):
        found = situation(unsold, day={"approval": {"starts_at": (NOW + timedelta(minutes=minutes)).isoformat(), "expires_at": None}}, now=NOW)
        require(found.words == words and found.line.startswith(line), f"An approval that begins in {minutes} minutes is told as {found}")
    # The last check was before the begin: it knows nothing of a sale. What is stuck is named once, and what else is held beside it.
    unsold["last_cycle"]["at"] = (NOW - timedelta(minutes=5.9)).isoformat()
    found = situation(unsold, day={"approval": {"starts_at": (NOW - timedelta(minutes=5.8)).isoformat(), "expires_at": None}}, now=NOW)
    require((found.words, found.line) == ("0.3282 TQQQ", "An order was held back"), f"An approval that began after the last check is told as {found}")
    found = situation(live("RISK_BLOCKED", "AAPL: QUOTE_NOT_EXECUTABLE", held={"AAPL": 1.5, **HELD}, without=lacks(12, "AAPL")), now=NOW)
    require(found.line == "1.5 AAPL held. 0.3282 TQQQ also held", f"One of two holdings that cannot be sold is told as {found}")
    # An order is "sent" until the records of the day hold its fill. Only what Robinhood does not list yet is told so, not the pause after every fill.
    pause, late = "The account total may not include the last fill yet", "TQQQ fill is not in the broker's positions yet"
    sent = {"at": NOW.isoformat(), "side": "buy", "symbol": "TQQQ", "quantity": .3282, "price": 60, "dollars": 20, "reasons": []}
    for code, reason, state, words, line in (("RESPONSE_RECORDED", "", "open", "Order sent", "Not filled yet"), ("WAITING_ON_POSITION", late, "open", "Order sent", "Waiting for the fill"),
                                             ("RESPONSE_RECORDED", "", "filled", "Bought", "0.3282 TQQQ held"), ("WAITING_ON_POSITION", pause, "filled", "Bought", "0.3282 TQQQ held"),
                                             ("WAITING_ON_POSITION", late, "filled", "Bought", "Robinhood does not list it yet")):
        found = situation(checked := live(code, reason, held=HELD, order={"at": NOW.isoformat()}), day={"orders": [sent | {"state": state}]}, now=NOW)
        require(found.words == words and found.line.startswith(line) and "listed" not in said(checked["last_cycle"]), f"An order that is {state} is told as {found}")
    # Play money runs beside what real money left behind. The first screen names all of it.
    for held, line in ({"held": ["0.328200 TQQQ"]}, "One order has no answer. 0.3282 TQQQ held"), ({"held": []}, "One order has no answer"):
        found = situation({**paper(), **held, "order_unresolved": True}, now=NOW)
        require((found.words, found.line) == ("$999.57", line), f"Play money beside a holding is told as {found}")
    found = situation({**paper("Demo complete", 60), "held": [f"{number}.000000 S{number}" for number in range(1, 6)]}, now=NOW)
    require(found.line == "1 S1, 2 S2, 3 S3, 4 S4 and 5 S5 still held. GRANDE does not sell them now", f"Five holdings are told as {found}")


def _check_can_buy(directory: Path) -> None:
    """An approval says before the word is typed when nothing can be bought until it ends."""
    def asked(starts, ends, rule="qqq_momentum", symbols=("TQQQ",), **limits):
        document, (starts, ends) = before_the_night(example_candidate()), (datetime(2026, 12, *at, tzinfo=EASTERN) for at in (starts, ends))
        document["strategy"] = strategy_profile(rule).as_dict()
        document["scope"] |= {"account_number": "TEST-1", "allowed_symbols": [*symbols], "starts_at": starts.isoformat(), "expires_at": ends.isoformat(), **limits}
        with contextlib.ExitStack() as patches:
            for name in ("execution.session_runtime", "execution.day_records", "data.live_data"):
                patches.enter_context(patch(f"grande_alpha.{name}.utc_now", return_value=starts))
            return can_buy(directory, directory / "earnings.db", *validate_candidate(document))

    directory.mkdir()
    # What a form refuses, a review of a file refuses too, and asks nobody before.
    document, written = example_candidate(), directory / "written.json"
    document["scope"] |= {"account_number": "TEST-1", "allowed_symbols": ["TQQQ"], "max_quote_age_seconds": .001}
    written.write_text(json.dumps(document))
    rejected(lambda: asyncio.run(BrokerSessionRuntime.review(None, {"candidate_path": str(written)})))
    for rule, starts, ends, can in (("opening_breakout", (28, 9, 20), (28, 16), True), ("opening_breakout", (28, 10, 20), (28, 16), False), ("opening_breakout", (28, 10, 20), (29, 16), True),
                                    ("close_momentum", (28, 10, 20), (28, 16), False), ("close_momentum", (28, 9, 20), (28, 16), True), ("first_half_hour_momentum", (28, 9, 20), (28, 16), False),
                                    ("qqq_momentum", (28, 10, 20), (28, 16), True), ("qqq_momentum", (28, 15, 40), (28, 16), False), ("cash", (28, 10, 20), (28, 16), False)):
        require(asked(starts, ends, rule) is can, f"{rule}, approved from {starts} to {ends}, can{'not' if can else ''} buy")
    # A stock is bought after its earnings report only, which needs a key or was entered on a computer.
    today, tomorrow = ((28, 10, 20), (28, 16)), ((28, 10, 20), (29, 16))
    for key, times, can in ((RuntimeError("fixture"), today, False), (RuntimeError("fixture"), tomorrow, True), (None, today, True)):
        with patch("grande_alpha.execution.session_runtime.load_api_key", side_effect=key, return_value=("fixture", "")):
            require(asked(*times, symbols=["AAPL"]) is can, f"A stock, {'without' if key else 'with'} a key, approved for {times}, can{'not' if can else ''} be bought")
    # Today's orders and a loss stop count for a new approval, too.
    AuditStore(directory / "grande_alpha.db").close()
    _trades(directory / "grande_alpha.db", "TEST-1", datetime(2026, 12, 28, 10, 10, tzinfo=EASTERN))
    for times, limits, can in ((today, {"max_orders": 2}, True), (today, {"max_orders": 1}, False), (tomorrow, {"max_orders": 1}, True),
                               (today, {"max_daily_notional_usd": 10}, False), (today, {"max_daily_notional_usd": 11}, True)):
        require(asked(*times, **limits) is can, f"With one order of $10 today and {limits}, approved for {times}, GRANDE can{'not' if can else ''} buy")
    with contextlib.closing(sqlite3.connect(directory / "grande_alpha.db")) as db, db:
        db.execute("INSERT INTO loss_recovery(account_number,scope_digest,loss_day,paused_at) VALUES('TEST-1','','2026-12-28','2026-12-28T15:15:00+00:00')")
    require(not asked(*today) and not asked((29, 10, 20), (29, 16)) and asked(*tomorrow), "A loss stop and its pause are not known before the approval")


async def _check_unsold(directory: Path) -> None:
    """What the real engine cannot sell: after five minutes the first screen says so, and with the first usable price no more."""
    clock, control, held = [NOW], WorkerControlStore(directory / "grande_alpha.db"), "2.4997 TQQQ"
    no_quote, too_old, halted, price = {"unquoted": {"TQQQ"}}, {"lags": {"TQQQ": 90}}, {"halted": {"TQQQ"}}, f"No usable price for {held}"
    calm, soon = (held, "held"), (held, "Cannot sell TQQQ right now")
    steps = [  # Minutes since the last check, the move of QQQ, what is wrong at the broker, and what the owner reads after this check.
        (0, .006, {}, "Order sent", f"Not filled yet. {held} held"), (1, .006, {}, *calm),
        (1, .006, no_quote, *soon), (4.9, .006, no_quote, *soon), (.1, .006, no_quote, "Cannot sell", price), (1, .006, {}, *calm),
        (1, -.006, too_old, *soon), (5, -.006, too_old, "Cannot sell", price), (1, .006, {}, *calm),
        (1, -.006, halted, *soon), (5, -.006, halted, "Cannot sell", f"{held} held")]
    expected = ()

    async def checks():
        nonlocal expected
        found = situation(live() | {"last_cycle": runtime.last_cycle, "data_coverage": runtime.coverage}, now=clock[0])
        require(not expected or (found.words, found.line) == expected, f"A holding that cannot be sold is told as {found} instead of {expected}")
        minutes, move, wrong, *expected = steps.pop(0)
        expected, broker = tuple(expected), desk.broker
        broker.unquoted, broker.lags, broker.halted = (wrong.get(name, empty) for name, empty in (("unquoted", set()), ("lags", {}), ("halted", set())))
        desk.advance(minutes=minutes)
        desk.trend(move)
        return await snapshot()

    draft, candidate = example_candidate(), directory / "unsold.json"
    draft["scope"].update(account_number="FIXTURE-1234", allowed_symbols=["TQQQ"], starts_at=NOW.isoformat(), expires_at=None)
    candidate.write_text(json.dumps(draft))
    control.review(account="FIXTURE-1234", candidate_path=str(candidate), scope_digest=mixed_candidate_digest(*validate_candidate(draft)),
                   poll_seconds=.25, authorization_path=str(directory / "unused.json"), earnings_database=str(directory / "unused.db"))
    with contextlib.ExitStack() as patches:
        for name in ("data.live_data", "execution.mixed_engine", "execution.order_watch", "execution.session_runtime", "persistence.store"):
            patches.enter_context(patch(f"grande_alpha.{name}.utc_now", new=lambda: clock[0]))
        desk, runtime = _EngineFixture(directory / "unsold", clock), BrokerSessionRuntime(directory, control=control)
        snapshot, desk.source.snapshot = desk.source.snapshot, checks
        with patch.multiple("grande_alpha.execution.session_runtime", LiveDataService=lambda *_args, **_options: desk.source, EquityLedger=lambda _audit: desk.ledger,
                            build_production_engine=lambda *_args, **_options: desk.engine, WorkerPermission=lambda *_args: lambda _digest: True), \
             patch.multiple(runtime, connect=AsyncMock(), permit=MagicMock(), _verify_live_account=AsyncMock()), patch.object(desk.engine, "arm"), \
             contextlib.suppress(IndexError):  # After the last step.
            await runtime.run(control.current(), recover=False)
    desk.close()
    control.close()
    require(not steps, f"The session ended {len(steps)} checks too early")
    require(set(runtime.last_cycle["outlook"]["held_until"]) == {"TQQQ"}, f"The session does not hand on what is ahead of its holding: {runtime.last_cycle}")


def _check_sign_in(app: PhoneApp, until) -> None:
    """The link goes to a PC, and what comes back from there ends the sign-in: only the right address, and only once."""
    servers: list[OAuthCallbackServer] = []
    ports: list[int] = []

    def connect(_operation: str, _payload: dict, **_options) -> dict:  # As the engine does, up to its answer.
        servers.append(server := OAuthCallbackServer(0))
        server.start()
        ports.append(server._server.server_port)
        server.state = f"STATE-{len(servers)}"
        require(app.sign_in == "", "The link of an older sign-in is still offered")
        webbrowser.open(f"https://example.com/?state={server.state}", 2)
        try:
            return {"connected": True, "accounts": [server.wait(10)[0]]}
        finally:
            server.stop()

    def begin() -> threading.Thread:
        outcomes.append({})
        thread = threading.Thread(target=lambda mine=outcomes[-1]: mine.update(_outcome(lambda: app.worker("connect", {}))))
        number = len(servers) + 1
        thread.start()
        until(lambda: app.sign_in == f"https://example.com/?state=STATE-{number}", "The link of the sign-in is not offered")
        require(app.app_now()["sign_in"] == app.sign_in, "The page is not told of the link")
        return thread

    def bring(address: str) -> dict:
        with patch("grande_alpha.interfaces.phone.CALLBACK_PORT", ports[-1]):
            return _outcome(lambda: app.app_signed_in(address))

    outcomes: list[dict] = []
    with patch.object(app, "_launch", return_value=SimpleNamespace(request=connect)):
        first = begin()
        for wrong, reason in (("", "not the whole address"), ("https://example.com/?state=STATE-1", "not the whole address"), ("localhost/callback?code=1", "not the whole address"),
                              ("callback?code= &state=STATE-1", "not the whole address"), ("http://localhost:37654/callback?code=1&state=STATE-0", "an earlier link"),
                              ("callback?code=\u00e9&state=\u00e9", "an earlier link"), ("callback?state=STATE-1&code=A\n\nSent from my PC", "the address alone"),
                              ("callback?state=STATE-1&code=A.", "the address alone"), ("callback?code=A\u200bB&state=STATE-1", "the address alone")):
            require(reason in str(bring(wrong).get("error")) and first.is_alive(), f"{wrong!r} was not refused: {outcomes}")
        # A mail may break the line, write & as &amp;, quote other links or put words around it, and a browser an anchor. The answer is the connection's own.
        answer = {"connected": True, "accounts": ["A+B/1"]}
        require(bring("https://example.com/?code=SALE&utm=1\nlocalhost:37654/callback?code=OLD&state=STATE-0\nSign-in #2: <localhost:37654/call\nback?code=A%2BB\n%2F1"
                      "&amp;state=STATE-1>. Did it work?\n> https://example.com/?response_type=code&state=STATE-0 #_ ") == answer, "The right address did not end the sign-in")
        first.join(5)
        require(outcomes[0] == answer and app.app_now()["sign_in"] == "", f"The sign-in did not end: {outcomes}")
        require("is over" in str(bring("localhost/callback?code=1&state=STATE-1").get("error")), "A finished sign-in took another address")
        # A newer link takes over, and the end of the older one leaves it alone. Then the owner cancels at Robinhood.
        older, newer = begin(), begin()
        servers[1].stop()
        older.join(5)
        require("error" in outcomes[1] and app.sign_in.endswith("STATE-3"), f"The end of an older sign-in took the newer link away: {outcomes}")
        cancelled = bring("<http://localhost:37654/callback?state=STA\nTE-3&error=access_denied>\n\nSent from my PC. A & B")
        newer.join(5)
        require("cancelled on Robinhood's page" in str(cancelled["error"]) and not app.sign_in, f"A cancelled sign-in is told as {cancelled}")
        unasked = _outcome(lambda: webbrowser.open("https://example.com/", 2))  # By a review or a start, which no address would reach.
        require("sign-in ended" in str(unasked["error"]) and not app.sign_in, f"A link that nobody waits for was offered: {unasked}")
        require(SIGN_IN_SECONDS >= 900, "The way to a PC and back needs its time")


def _outcome(job) -> dict:
    try:
        return job()
    except Exception as error:
        return {"error": error}


def _check_answer(app: PhoneApp) -> None:
    """What the page draws comes ready from here: the words of the desktop, in a phone's words, and only what is true now."""
    at = datetime(2026, 12, 28, 17, 50, tzinfo=UTC)
    check = {"status": "NO_TICKET", "reasons": [], "order": None, "unread_since": None, "holdings": {"TQQQ": .3282}}
    fill = {"at": (at - timedelta(minutes=70)).isoformat(), "side": "buy", "symbol": "TQQQ", "quantity": .3282, "price": 60.9, "dollars": 20, "state": "filled", "reasons": []}
    checks = [{"from": (at - timedelta(minutes=start)).isoformat(), "to": (at - timedelta(minutes=end)).isoformat(), "count": 9, "status": "NO_TICKET", "said": ""}
              for start, end in ((190, 100), (99, 60), (20, 1))]
    elapsed = 100.0

    def status(minutes=0, **more):
        return {"version": grande_alpha.__version__, "running": True, "phase": "Running", "error": "", "connected": True, "research": {}, "account": "TEST-1",
                "account_masked": "\u2022\u2022\u2022\u20224821", "data_coverage": {},
                "last_cycle": check | {"at": (at - timedelta(minutes=minutes)).isoformat()} | more.pop("cycle", {})} | more

    def now(answer, day=None, device=None, **past):
        with patch.object(app.client, "request", side_effect=[answer]), patch.object(app, "app_day", side_effect=None if day else sqlite3.DatabaseError("fixture"), return_value=day):
            return json.loads(app.answer("app_now", json.dumps({"device": device or {}})))

    def day(**more):
        return {"now": at.isoformat(), "starts_at": (at - timedelta(minutes=200)).isoformat(), "ends_at": (at + timedelta(minutes=190)).isoformat(), "checks": [dict(row) for row in checks], "orders": [fill],
                "held": [{"symbol": "TQQQ", "quantity": .3282, "cost": 20}, {"symbol": "SQQQ", "quantity": .00001, "cost": .001}], "loss": None, "limits": None, "used": None, "account": "TEST-1"} | more

    with (patch("grande_alpha.interfaces.phone.utc_now", lambda: at),
          patch("grande_alpha.interfaces.phone._elapsed", lambda: elapsed), patch.object(app, "working", return_value=True)):
        found = now(status(), day())
        told, shown = found["told"], found["day"]
        require((told["mark"], told["words"], told["lines"], told["held"], told["live"], told["free"], told["check"], told["troubles"])
                == ("Live 4821", "$20.00", [f"put into 0.3282 TQQQ at {clock(at - timedelta(minutes=70))}"], "0.3282 TQQQ", True, False, "Nothing to buy or sell", []),
                f"A holding is told as {told}")
        spans = [[(at - datetime.fromisoformat(end)).total_seconds() / 60 for end in span] for span in shown["seen"] + shown["spans"]]
        require(spans == [[190, 60], [20, 0], [70, 0]] and [datetime.fromisoformat(end) for end in shown["gaps"][1]] == [at - timedelta(minutes=60), at - timedelta(minutes=20)]
                and len(shown["gaps"]) == 2 and shown["since"] == fill["at"] and [item["symbol"] for item in shown["held"]] == ["TQQQ"], f"The day is drawn as {shown}")
        found = now(status(cycle={"status": "WAITING_ON_DATA"}, data_coverage={"clock_slow": True}), day(), {"battery_unrestricted": False, "notifications_allowed": False})
        require((found["told"]["words"], found["told"]["lines"]) == ("Phone clock is slow", ["Android may stop checks, and 1 more", "0.3282 TQQQ held"])
                and [trouble["key"] for trouble in found["android"]] == ["battery", "alarms"], f"Android's own limits are told as {found['told']}")
        # The figures come ready, a price of nine minutes ago with its time, and what the records do not say is not 0.
        before = (at - timedelta(minutes=9)).isoformat()
        kept = {"account": "TEST-1", "value": 1004.1, "value_at": at.isoformat(), "prices": {"TQQQ": [61.5, before]}, "marked_at": before}
        whole = {"value": 1004.1, "value_at": at.isoformat(), "value_old": False}
        unknown = {"today": None, "today_at": None, "today_old": False, "today_since": None, "held": None}
        result = {"usd": -1.204, "since": None, "unsure": False}
        for records, more in ((day(today=result), unknown | {"today": -1.2, "today_at": before, "today_old": True, "held": [{"symbol": "TQQQ", "shares": .3282, "paid": 20, "worth": 20.18, "gain": .18,
                                                                            "at": before, "old": True}]}), (None, unknown)):
            require((found := now(status(money=kept), records)["told"]["money"]) == whole | more, f"The figures are told as {found}")
        # Without today's records the page still has the hours, the light is veiled, and nobody is told that nothing is held.
        for answered, words in ((status(), "0.3282 TQQQ held"), (status(cycle={"holdings": None}), "Today's orders are not shown")):
            found = now(answered)
            require(found["day"]["now"] and found["day"]["unread"] == "fixture" and (found["told"]["words"], found["told"]["lines"][-1], found["told"]["light"]) == ("Records unreadable", words, "veiled"),
                    f"Without its records the phone says {found}")
        found = now(status(cycle={"holdings": {}}), day(orders=[fill | {"state": "open", "quantity": None}], held=[]))["told"]
        require((found["words"], found["lines"]) == ("Watching", ["One order is still open"]), f"An order without an answer is told as {found}")
        # Loss stop, paper beside a holding, and one late answer; then nobody knows, and at last a STOP that nobody has confirmed.
        loss = {"at": at.isoformat(), "today": True, "paused": True, "until": None}
        found = now(status(), day(loss=loss))
        require(found["told"]["words"] == found["day"]["loss"]["words"] == "Loss limit reached" and found["told"]["lines"][1] == "It still sells"
                and "clear the pause." in found["day"]["loss"]["text"], f"The loss stop is told as {found}")
        paper = {"running": False, "connected": False, "research": {"paper": {"active": True, "source": "demo"}}, "held": [], "order_unresolved": False}
        require(now(status() | paper, day(held=[], orders=[]))["told"]["words"] == "No real money trades", "A paper run is told as real money")
        require(now(status() | paper | {"held": ["0.328200 TQQQ"]}, day())["told"]["words"] == "Nobody is watching", "A paper run hides a holding")
        now(status(money=kept), day())
        elapsed += 9
        require(now(TimeoutError(), day())["told"]["words"] == "$20.00", "One late answer was told as a trouble")
        elapsed += 9
        away = {"worker_reachable": False, "control_record": "available", "recorded_running": True, "local_stop_recorded": False, "absent": False, "idle": False,
                "running": None, "held": ["0.328200 TQQQ"], "order_unresolved": False}
        with patch("grande_alpha.interfaces.phone.disconnected_worker_status", return_value=away):
            told, blind = now(TimeoutError(), day())["told"], now(TimeoutError())["told"]
        require((told["words"], told["lines"], told["light"], told["live"], told["free"]) == ("May still trade", [f"No answer since {clock(at)}", "0.3282 TQQQ held"], "unknown", False, False),
                f"An engine that does not answer is told as {told}")
        require(told["money"]["value"] == 1004.1, "The last known value went with the engine")
        require(blind["money"]["held"] is None, "Unreadable records are told as holding nothing")
        saved = away | {"recorded_running": False, "local_stop_recorded": True}
        with patch("grande_alpha.interfaces.phone.disconnected_worker_status", return_value=saved), patch("grande_alpha.interfaces.phone.stop_existing_worker", return_value=saved):
            app.answer("app_stop_fallback", "{}")
            told = now(TimeoutError(), day())["told"]
        require(told["words"] == "STOP not confirmed" and told["free"], f"A STOP that nobody confirmed is told as {told}")
        now(status(running=False, phase="Stopped", held=[], order_unresolved=False), day(held=[], orders=[]))
        require(not app.stopped, "A STOP that the engine confirmed is still called unconfirmed")
        app.last, app.ended = {}, False
        elapsed = 9e5  # The phone has been on for days, and the app has just started: a session without a first check is no gap.
        fresh = PhoneApp(app.directory, app.shell)
        with patch.object(fresh.client, "request", return_value=status() | {"last_cycle": {}}), patch.object(fresh, "app_day", return_value=day()):
            told = json.loads(fresh.answer("app_now", "{}"))["told"]
            elapsed += 200
            late = json.loads(fresh.answer("app_now", "{}"))["told"]
        require((told["words"], told["light"], late["words"], late["lines"][0], late["light"]) == ("Starting", "veiled", "No check yet", "for 3 minutes", "veiled"), f"A session without a check is told as {told}, then {late}")


@contextlib.contextmanager
def _before_eight():
    """From 8 PM to midnight the limits count for the next day while the screens still show this one. What needs both on one day runs
    with GRANDE's clock set back to before 8 PM. Gives the time."""
    local, real = datetime.now(EASTERN), sys.modules["grande_alpha.domain.clock"].utc_now
    shift = timedelta(hours=local.hour - 19, minutes=local.minute) if local.hour >= 20 else timedelta()
    with contextlib.ExitStack() as patches:
        for name, module in list(sys.modules.items()) if shift else ():
            if name.startswith("grande_alpha") and getattr(module, "utc_now", None) is real:
                patches.enter_context(patch.object(module, "utc_now", lambda: real() - shift))
        yield datetime.now(UTC) - shift


def ask_day(app: PhoneApp) -> dict:
    return json.loads(app.answer("app_day", "{}"))


def check_phone(directory: Path) -> None:
    shell, before = _Shell(), keyring.get_keyring()
    app = PhoneApp(directory, shell)

    def ask(operation: str, **payload):
        return json.loads(app.answer(operation, json.dumps(payload)))

    def refused(operation: str, reason: str, **payload) -> None:
        try:
            ask(operation, **payload)
        except (ValueError, RuntimeError) as error:
            require(reason in str(error), f"{operation} was refused for another reason: {error}")
            return
        raise AssertionError(f"{operation} was accepted, although: {reason}")

    def until(condition, message: str) -> None:
        deadline = time.monotonic() + 10
        while not condition():
            require(time.monotonic() < deadline, message)
            time.sleep(.02)

    with patch("grande_alpha.interfaces.phone.WATCH_SECONDS", .05), patch.dict("webbrowser._browsers"), patch.object(webbrowser, "_tryorder", None), \
         patch("grande_alpha.broker.oauth.data_dir", return_value=directory), \
         patch("grande_alpha.interfaces.phone.keep_log"):  # Never attach this temporary file to the host logger.
        try:
            app.prepare()
            keyring.set_password("service", "name", "secret")
            require(shell.secrets == {"service\nname": "secret"} and keyring.get_password("service", "other") is None,
                    "The sign-in did not go to Android's store")
            keyring.delete_password("service", "name")
            rejected(lambda: keyring.delete_password("service", "name"), (keyring.errors.PasswordDeleteError,))

            rejected(lambda: ask("status"))
            saved = ask("app_now")
            require(saved["status"]["idle"] and saved["status"]["control_record"] == "missing" and not saved["told"]["troubles"] and saved["told"]["free"] and not shell.services,
                    f"A look at the phone started something, or found a trouble: {saved}")
            with patch("grande_alpha.execution.day_records.utc_now") as moved:
                for now, closes, opens in (("24T14:00", "24T13:00", "24T09:30"), ("24T18:01", "24T13:00", "28T09:30"),
                                           ("26T18:00", None, "28T09:30"), ("28T15:00", "28T16:00", "29T09:30")):
                    moved.return_value = datetime.fromisoformat(f"2026-12-{now}:00+00:00")
                    day = ask_day(app)
                    require((closes or "None") in str(day["closes_at"]) and opens in day["next_opens_at"], f"{now} UTC is wrong: {day}")
            _check_shell()
            _check_words()
            _check_prices(app)
            _check_watch(app, shell)
            _check_table()
            _check_rule_states()
            _check_can_buy(directory / "can-buy")
            asyncio.run(_check_unsold(directory))
            _check_answer(app)
            _check_sign_in(app, until)

            # The form begins with an approval from now until STOP. It offers amounts that fit each other, and chooses none.
            form = ask("app_setup_read")
            first, example = form["document"]["scope"], form["example"]["scope"]
            for scope in (first, example):
                require(abs(datetime.fromisoformat(scope["starts_at"]) - datetime.now(UTC)) < timedelta(minutes=2) and scope["expires_at"] is None,
                        f"The form begins with another time than from now until STOP: {scope}")
            require(not first["allowed_symbols"] and not form["ready"] and all(first[name] is None for name in first if name not in {"starts_at", "allowed_symbols", "loss_recovery_unit", "night"}),
                    f"The form chose something for the owner: {first}")
            require(form["document"]["schema_version"] == 3 and first["night"] is True, f"The form begins without the night: {first}")
            require([preset["max_exposure_usd"] for preset in form["amount_presets"]] == [100, 250, 500], f"The form offers {form['amount_presets']}")
            for preset in form["amount_presets"]:
                most = preset["max_exposure_usd"]
                require(preset == {"max_exposure_usd": most, "max_order_usd": most / 2, "max_daily_notional_usd": 4 * most, "max_orders": 10, "max_daily_loss_usd": most / 20},
                        f"Up to ${most} brings other limits than agreed: {preset}")
                filled = form["document"] | {"earnings_thresholds": form["example"]["earnings_thresholds"], "scope": first | {name: example[name] for name in example if name.startswith("max_")} | preset | {"account_number": "TEST-1", "allowed_symbols": ["TQQQ"]}}
                require(validate_candidate(filled)[0].night, f"The first setup, filled in, does not cover the night: {filled}")

            # A draft has gaps, a contradiction is refused, and what was saved comes back.
            app.candidate.write_text("{")
            form = ask("app_setup_read")
            require(form["damaged"] and not form["ready"] and not form["document"]["scope"]["max_order_usd"], f"A damaged setup has no way out: {form}")
            document = form["example"]
            rules = {row["profile"]["name"]: row["profile"] for row in form["strategies"]}
            for row in form["strategies"][1:]:
                require(row["live"] is STRATEGIES[row["profile"]["name"]].live, f"The page offers {row['label']} elsewhere")
            document["strategy"] = rules["opening_breakout"]
            document["strategy"]["parameters"]["opening_range_minutes"] = 20
            document["scope"]["night"] = False  # This rule follows bars of the regular session.
            document["scope"]["expires_at"] = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
            require(not form["ready"] and document["scope"]["account_number"] is None and not document["scope"]["allowed_symbols"],
                    "The example chose an account or a symbol")
            for changes, reason in (({}, "account number: fill in"), ({"account_number": "TEST-1"}, "symbols: fill in"),
                                    ({"allowed_symbols": ["TQQQ"], "max_orders": 2.5}, "Orders per day, then only sales: enter a positive whole"),
                                    ({"max_orders": 5, "max_order_usd": 500}, "Per-order limit"),
                                    ({"max_order_usd": .001}, "enter at least 0.01"), ({"max_order_usd": 10, "max_spread_bps": 100_000}, "enter at most 1,000"),
                                    ({"max_spread_bps": .1}, "(basis points): enter at least 1"), ({"max_spread_bps": 25, "max_quote_age_seconds": 9999}, "enter at most 300"),
                                    ({"max_quote_age_seconds": .9}, "(seconds): enter at least 1"), ({"max_quote_age_seconds": 8, "max_orders": 10**19}, "then only sales: enter at most 10,000"),
                                    ({"max_orders": 5, "account_number": "4821"}, "Robinhood account number: enter the whole number"), ({"account_number": "TEST-1", "allowed_symbols": ["QQQ"]}, "only watches QQQ")):
                document["scope"] |= changes
                refused("app_setup_save", reason, document=document, poll_seconds=5)
            document["scope"]["allowed_symbols"] = ["TQQQ", "SQQQ"]
            for seconds in (1000, .24, None):
                refused("app_setup_save", "0.25 to 360", document=document, poll_seconds=seconds)
            for changes, reason in (({"max_stock_holding_days": 1e300}, "max_stock_holding_days: enter at most 10,000"), ({"max_signal_age_seconds": .5}, "max_signal_age_seconds: enter at least 1")):
                refused("app_setup_save", reason, document=document | {"allocation_policy": document["allocation_policy"] | changes}, poll_seconds=5)
            refused("app_setup_save", "Seconds between checks: enter at most 30", document=document, poll_seconds=90)
            # What a rule may not have is refused at its field, and a rule that may not trade real money is refused by its name.
            range_name = next(row for row in form["strategies"][1:] if row["profile"]["name"] == "opening_breakout")["settings"]["opening_range_minutes"][0]
            for name, changes, reason in (
                    ("opening_breakout", {"parameters": {"opening_range_minutes": 89, "breakout_buffer_bps": 3.0}}, f"{range_name}: enter at most 88. A fund held overnight"),
                    ("opening_breakout", {"interval_seconds": 300, "parameters": {"opening_range_minutes": 85, "breakout_buffer_bps": 3.0}}, f"{range_name}: enter at most 80. "),
                    ("ema_momentum", {}, "Two averages is for paper and comparison only: "), ("opening_breakout", {"version": 1}, OUTDATED)):
                refused("app_setup_save", reason, document=document | {"strategy": rules[name] | changes}, poll_seconds=7)
            ready = ask("app_setup_save", document=document, poll_seconds=7)
            form = ask("app_setup_read")
            require(form["ready"] and not form["damaged"] and form["document"] == document and form["poll_seconds"] == 7
                    and Path(ready["earnings_database"]).is_file(), f"The saved setup did not come back: {form}")
            for saved in (rules["ema_momentum"], rules["opening_breakout"] | {"version": 1}):  # As an older version left it.
                kept = app.candidate.read_text()
                app.candidate.write_text(json.dumps(document | {"strategy": saved}))
                form = ask("app_setup_read")
                require(not form["ready"] and form["document"]["strategy"] == saved, f"A rule that may not trade was offered for approval, or swapped: {form}")
                app.candidate.write_text(kept)
            # Limits from before the night open with it, to be saved and approved again; those of a session that may still go on stay as they were approved.
            require({row["profile"]["name"]: row["night"] for row in form["strategies"][1:] if row["live"]}
                    == {"cash": False, "qqq_momentum": True, "day": False, "opening_breakout": False, "close_momentum": False, "first_half_hour_momentum": False}, "A rule is offered for the night that cannot trade it")
            quotes = document | {"strategy": rules["qqq_momentum"]}
            for saved, night, ready_now in ((before_the_night(quotes), True, False), (before_the_night(document), False, True), (quotes, False, True)):
                app.candidate.write_text(json.dumps(saved))
                form = ask("app_setup_read")
                require((form["document"]["schema_version"], form["document"]["scope"]["night"], form["ready"]) == (3, night, ready_now), f"Limits of version {saved['schema_version']} open as {form}")
            for odd in (5, [["TQQQ"]]):  # As somebody may have typed it into the file. The form has to open, so that it can be corrected.
                app.candidate.write_text(json.dumps(before_the_night(quotes | {"scope": quotes["scope"] | {"allowed_symbols": odd}})))
                form = ask("app_setup_read")
                require(form["document"]["scope"]["allowed_symbols"] == odd and not form["ready"], f"With the symbols {odd!r} the form opens as {form}")
            app.candidate.write_text(json.dumps(before_the_night(quotes)))
            with patch("grande_alpha.interfaces.phone.saved_live_session", return_value={"running": True}):
                form = ask("app_setup_read")
                require(form["document"] == before_the_night(quotes) and form["ready"], f"The form changed the limits of a session that can be resumed: {form}")
            app.candidate.write_text(kept)
            (app.directory / "phone.json").write_text("")
            require(ask("app_setup_read")["poll_seconds"] == 5, "A damaged file kept the setup shut")

            # Paper: the worker runs in this process, under the visible service, until it is asked to exit.
            require(ask("research_paper_start", **PAPER, strategy=rules["opening_breakout"])["paper"]["active"]
                    and shell.services == 1 and app.working(),
                    "The paper demo did not start the worker")
            until(lambda: any(line.startswith("Play money | ") for line in shell.shown), "The lasting notification does not follow a paper run")
            with patch("grande_alpha.execution.worker_process.current_worker_status", side_effect=[OSError(), {}]):
                app._launch(recover=False)  # As if the worker had been too busy to answer.
            with (patch("grande_alpha.execution.worker_process.current_worker_status", side_effect=OSError()),
                  patch("grande_alpha.execution.worker_process.time", SimpleNamespace(monotonic=iter((0, 31)).__next__))):
                refused("recovery_ack", "engine does not answer")
            require(shell.services == 1 and [thread.name for thread in threading.enumerate()].count("grande-watch") == 1,
                    "A second worker was started beside a busy one, so its end would be told as the end of the session")
            require(ask("status")["research"]["paper"]["active"] and not ask("research_paper_stop")["running"],
                    "The paper demo did not stop")
            saved = ask("app_paper_journal")["session"]
            require(saved["source"] == "demo" and saved["strategy_profile"] == rules["opening_breakout"]
                    and ask("app_setup_read")["document"]["strategy"] == document["strategy"],
                    "The phone lost a paper profile or changed the broker setup")
            with patch("grande_alpha.interfaces.phone.EXIT_SECONDS", .1):
                refused("app_sign_out", "has not ended yet")
            shell.write("grande-alpha-test", "kept")
            require(ask("shutdown")["stopped"] and not ask("app_sign_out")["stored_sign_in_removed"] and not app.working(), "The worker did not exit")
            until(lambda: not shell.services, "Android's visible service stayed on after the worker")

            # A session that Android ended: until it goes on, nothing else starts, and going on needs a valid approval.
            refused("app_resume", "No saved session")
            with _before_eight() as now:
                path = directory / "grande_alpha.db"
                _trades(path, "TEST-1", now)
                with contextlib.closing(WorkerControlStore(path)) as control:
                    control.review(account="TEST-1", scope_digest="a" * 64, poll_seconds=7, **{name: ready[name] for name in (
                        "candidate_path", "authorization_path", "earnings_database")})
                    control.start("a" * 64)
                day = ask_day(app)
                (held,) = day["held"]
                require((held["symbol"], held["quantity"], held["cost"], held["at_night"], held["unsold"]) == ("TQQQ", 1, 80, False, False) and datetime.fromisoformat(held["sells_by"]) > now and day["used"] == {"orders": 1, "traded": 10}
                        and [(order["state"], order["dollars"], order["price"], order["reasons"]) for order in day["orders"]]
                        == [("unknown", 10, None, "fixture")] and day["poll_seconds"] == 7 and day["approval"]["expires_at"]
                        and day["limits"]["max_orders"] == 5 and day["last_order_at"] == now.isoformat() and day["account"] == "TEST-1"
                        and day["loss"] is None, f"The phone's records are wrong: {day}")
                older = ask("app_orders", before=now.isoformat())
                require([(order["side"], order["result"], order["reasons"]) for order in older["orders"]] == [("sell", 10, why(["MOVE_TURNED_AROUND"])), ("buy", None, "")] and older["more"] is False,
                        f"The orders of yesterday are told as {older}")
                _check_loss_stop(app, shell, now)
            refused("research_paper_start", "End it with STOP, or resume it on Home", **PAPER)
            saved = ask("app_now")["told"]
            require([trouble["key"] for trouble in saved["troubles"]] == ["interrupted", "unsettled"] and not saved["live"] and not saved["free"], f"The ended session is told as {saved}")
            refused("app_setup_save", "press STOP first", document=document, poll_seconds=7)
            shell.hindered = "Notifications are off"
            refused("app_resume", "Notifications are off")
            refused("authorize", "Notifications are off", phrase="AUTHORIZE")
            shell.hindered = ""
            require(ask("app_resume")["phase"] == "Recovery blocked" and not app.ended, "A session went on without its approval")
            require(ask("shutdown")["stopped"] and app.ended, "An end that the owner asked for would be an alarm")
            until(lambda: not app.working(), "The worker did not exit")
            ending = _Worker(directory, False)
            ending.code, ending.run = 0, lambda: time.sleep(.2)
            ending.start()  # The old engine in its last moment.
            require(not ask("recovery_ack")["recovery_pause_cleared"] and app.working(), "The loss pause could not be looked at without a connection")
            ask("shutdown")
            report = ask("app_trade_report", by="symbol")
            require(report["totals"]["realized_pnl"] == 10 and report["groups"][0]["group"] == "TQQQ" and report["notes"],
                    f"The trade report is wrong: {report}")
            until(lambda: not app.working(), "The worker did not exit")

            def stuck(*_args, **_options):  # STOP is on disk long before it is known that a stuck engine does not answer.
                at = time.monotonic()
                while saved_live_session(directory)["running"] and time.monotonic() - at < 8:
                    time.sleep(.02)
                return {"trades_on": saved_live_session(directory)["running"]}

            with contextlib.closing(WorkerControlStore(path)) as control:
                control.start("a" * 64)
                with patch.object(app.client, "request", stuck):
                    require(ask("stop") == {"trades_on": False}, "STOP waits for a stuck engine before it is saved")
                control.start("a" * 64)
            require(ask("app_stop_fallback")["stopped"] and not ask("app_now")["status"]["recorded_running"], "STOP without a worker was lost")
            broken = directory / "broken"
            broken.mkdir()
            (broken / "grande_alpha.db").write_bytes(b"damaged" * 999)
            try:
                PhoneApp(broken, shell).answer("recovery_ack", "{}")
            except RuntimeError as error:
                require("engine did not start" in str(error) and str(broken) not in str(error), f"A failed start was explained wrongly: {error}")
        finally:
            with contextlib.suppress(Exception):
                ask("shutdown")
            keyring.set_keyring(before)
