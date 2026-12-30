"""The phone app's answers, with Android's part replaced by a made-up shell."""

from __future__ import annotations

import ast
import asyncio
import contextlib
import json
import re
import sqlite3
import threading
import time
import webbrowser
from datetime import UTC, datetime, timedelta
from datetime import time as clock_time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import keyring

import grande_alpha
from grande_alpha.broker.base import BrokerError
from grande_alpha.broker.oauth import SIGN_IN_SECONDS, OAuthCallbackServer
from grande_alpha.data.live_data import LiveDataService
from grande_alpha.domain.policy import EASTERN
from grande_alpha.execution.candidate_profile import SESSION_FIELDS, example_candidate, validate_candidate
from grande_alpha.execution.check_words import said
from grande_alpha.execution.equity_ledger import EquityLedger
from grande_alpha.execution.mixed_engine import MixedExecutionEngine, mixed_candidate_digest
from grande_alpha.execution.session_runtime import BrokerSessionRuntime, can_buy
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

from .common import PAPER, rejected, require
from .desk import HELD, NOW, TABLE, failed, lacks, live, paper
from .engine import _EngineFixture


class _Shell:
    """What the Android side offers: a visible service and an encrypted store."""

    def __init__(self) -> None:
        self.services, self.shown, self.alerts, self.text, self.secrets, self.hindered = 0, [], [], "", {}, ""

    def serve(self) -> None:
        self.services += 1

    def rest(self) -> None:
        self.services -= 1

    def show(self, title: str, text: str, live: bool) -> None:
        self.shown.append(f"{'LIVE ' if live else ''}{title} | {text}")

    def alert(self, title: str, text: str) -> None:
        self.alerts.append(title)
        self.text = text

    def hindrance(self) -> str:
        return self.hindered

    def read(self, name: str) -> str | None:
        return self.secrets.get(name)

    def write(self, name: str, value: str) -> None:
        self.secrets[name] = value

    def remove(self, name: str) -> bool:
        return self.secrets.pop(name, None) is not None


def _trades(path: Path, account: str, now: datetime) -> None:
    """Two shares bought and one sold yesterday, and an order of a moment ago whose reply was lost."""
    ledger = EquityLedger(path)
    ledger.close()
    with contextlib.closing(sqlite3.connect(path)) as db, db:
        db.execute("INSERT INTO receipts VALUES(NULL,'','mixed_order','','',?)", (json.dumps({"ref": "3", "reasons": ["fixture"]}),))
        for ref, side, quantity, price, state, at in (
                ("1", "buy", 2, 80, "terminal", now - timedelta(days=1, hours=2)),
                ("2", "sell", 1, 90, "terminal", now - timedelta(days=1)), ("3", "buy", None, None, "unknown", now)):
            ticket = {"symbol": "TQQQ", "side": side, "quantity": quantity, "dollar_amount": 10, "created_at": at.isoformat()}
            db.execute("INSERT INTO equity_v1_intents VALUES(?,?,?,?,?,?)", (ref, account, "x", json.dumps(ticket), state, ref))
            db.execute("INSERT INTO equity_v1_dispatch VALUES(?,?,?)", (ref, at.isoformat(), (quantity or 0) * (price or 0) or 10))
            if quantity:
                db.execute("INSERT INTO equity_v1_fills VALUES(?,?,?,'TQQQ',?,?,?,0,?)", (account, ref, ref, side, quantity, price, at.isoformat()))


def _check_watch(app: PhoneApp, shell: _Shell) -> None:
    """What the owner reads and hears while the phone is in a pocket: each trouble once, when it has lasted long enough."""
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
                (0, status(0), [], "LIVE Live | Last check"), (1, status(1, **order), ["Order sent"], "Live |"),
                (2, status(2, **order), [], "Live |"),
                (3, status(3, **refused), ["Order refused"], "LIVE Live. Order refused | Last check"), (3.4, status(3.4, status="HOLDING_WITHOUT_DATA"), [], "refused"),
                (3.6, status(3.6), [], "refused"), (4, status(4, **refused), [], "refused"),
                (4.5, status(4.5, order={"text": "sell TQQQ, about $10", "at": moment(4.5)}), ["Order sent"], "Live |"),
                (5, status(5, status="READ_UNAVAILABLE", unread_since=moment(-1)), ["Robinhood is silent"], "is silent"),
                (6, status(6, slow=True), [], "Live |"), (8, status(8, slow=True), ["Phone clock is slow"], "clock is slow"),
                (9, status(9, status="WAITING_ON_ORDER"), [], "Live |"),
                (14, lacks(14, 4.4, "TQQQ", status="WAITING_ON_ORDER", order={"text": "sell TQQQ, about $10", "at": moment(4.5)}), ["Order still open"], "still open"),  # No check has looked at a price since.
                (15, status(15), [], "Live |"), (16, status(15), [], "Live |"),
                (23, status(15), ["No checks"], "No checks"), (24, status(24), [], "Live |"),
                (25, TimeoutError(), [], "Live |"), (26, TimeoutError(), ["May still trade"], "May still trade"),
                (27, TimeoutError(), [], "May still trade"),
                (27.5, status(27.5, **refused), ["Order refused"], "refused"), (28, status(28), [], "refused"),
                (34.9, status(34.9), [], "Live |"),
                # What is held cannot be sold, or its rule has no prices. One missed check is no trouble, and five minutes are told once.
                (39.8, lacks(39.8, 35, "TQQQ"), [], "Live |"), (40, lacks(40, 35, "TQQQ"), ["Cannot sell"], "LIVE Live. Cannot sell | Last check"),
                (41, lacks(41, 35, "TQQQ", "signal", "QQQ"), [], "Live. Cannot sell |"), (43, lacks(43, 39, "signal", "QQQ"), [], "Live |"),
                (44, lacks(44, 39, "signal", "QQQ"), ["No QQQ prices"], "Live. No QQQ prices |"), (57, lacks(57, 56, "TQQQ"), [], "Live |"), (62, lacks(62, 56, "TQQQ"), ["Cannot sell"], "Cannot sell |"),
                # The market closes at minute 360 and opens at minute 1410. What the last check found is no trouble meanwhile, nor at the opening.
                (359.8, status(359.8, status="WAITING_ON_ORDER", slow=True), [], "Live |"),
                (366, status(359.8, status="WAITING_ON_ORDER", slow=True, phase="Waiting for market"), [], "Waiting for market"),
                (367, status(359.9, **lost), [], "Live |"), (1411, status(359.9, **lost), [], "Live |"),
                (1412, status(1412, **lost), [], "Live |"), (1416, status(1416, **lost), ["Robinhood is silent"], "is silent"),
                (1500, status(28, phase="Waiting for market"), [], f" on {(start + timedelta(minutes=28)).astimezone():%A}"),
                (1501, status(1501, running=False, phase="Error", error="Fixture"), ["Ended by itself"], "Ended by itself | Nothing is bought or sold now"),
                (1501.5, {**status(1501.5, phase="Waiting for market"), "last_cycle": {}}, [], "Live. Waiting for market | \n"),
                (1502, {**status(1502), "last_cycle": {}}, [], "Live | First check is running"),
                (1503, status(1503, running=False, phase="Connected"), ["Ended by itself"], "Not trading | Connected"),
                # This session began and ended between two looks. Its end is told once.
                (1503.1, status(1503, running=False, phase="Error", error="Fixture"), ["Ended by itself"], "Ended by itself |"), (1503.2, status(1503, running=False, phase="Error", error="Fixture"), [], "Ended by itself |"),
                (1504, status(1504, running=False) | {"held": ["0.328200 TQQQ", "2.000000 SQQQ"]}, [], "Nobody is watching | 0.3282 TQQQ and 2 SQQQ still held"),
                (1505, status(1505, running=False) | {"order_unresolved": True}, [], "One order has no answer | GRANDE looks for it when it runs again"),
                (1506, status(1506, running=False) | {"order_unresolved": True, "order_unclear": True}, [], "One order has no answer | Look for it in the Robinhood app"),
                # An order is told as sent once Robinhood has it: not while its fate is unknown, while it waits for the owner's yes, or if it never arrived.
                (1507, status(1507, status="SETTLING", **sending), [], "Live | Last check"), (1507.1, status(1507.1, status="WAITING_FOR_YES", **sending), [], "Live |"),
                (1508.2, status(1508.2, status="WAITING_FOR_YES", **sending, holdings={"TQQQ": .3282}), ["Robinhood wants your yes"], "Robinhood wants your yes |"),
                (1508.4, status(1508.4, status="READ_UNAVAILABLE", unread_since=moment(1508.4), wants_yes=True, **sending), [], "Robinhood wants your yes |"),
                (1508.6, status(1508.6, status="WAITING_FOR_YES", **sending), [], "Robinhood wants your yes |"), (1508.7, status(1508.7, **sending), [], "Live |"),
                (1508.8, status(1508.8, order=sending["order"] | {"taken": True}), ["Order sent"], "Live |"),
                (1509, status(1509, status="WAITING_TO_RETRY", failed=failed(2)), [], "Live |"),
                (1510, status(1510, status="WAITING_TO_RETRY", failed=failed(3)), ["Robinhood takes no orders"], "takes no orders |")):
            answer.side_effect = [answered]
            shell.alerts.clear()
            watch.look()
            require(shell.alerts == told and line in f"{shell.shown[-1]}\n",
                    f"Minute {minute}: the owner would hear {shell.alerts} instead of {told}, and read {shell.shown[-1]}")
            require("Robinhood wants your yes" not in told or "0.3282 TQQQ cannot be sold" in shell.text, f"The alarm hides what cannot be sold: {shell.text}")
        with patch.multiple("grande_alpha.interfaces.phone", open_records=lambda _directory: contextlib.nullcontext(), loss_stop=lambda *_: None,
                            read_day=lambda _directory: {"approval": {"starts_at": None, "expires_at": moment(1530)}}):
            for minute in (1510, 1515):
                answer.side_effect = [lacks(minute, 1510, "signal", "QQQ", status="HOLDING_WITHOUT_DATA", reasons=["TQQQ: 5 of 90 minutes"])]
                watch.look()
        require("The approval may end before TQQQ is sold" in shell.text, f"The owner hears of a sale after the approval: {shell.text}")
        # What the engine says for a PC is said for a phone, in the alarm and to the page.
        account = SimpleNamespace(_unlisted=None, scope=SimpleNamespace(account_number="TEST-1"), ledger=SimpleNamespace(
            unresolved=lambda _account: [{"ref": "1", "order_id": None, "state": "unknown"}], bound_order_ids=lambda _account: set()))
        try:
            MixedExecutionEngine._require_no_open_order(account, [])
        except RuntimeError as error:
            unsettled = error
        for error, needed in ((unsettled, "Choose Resolve the order on the Today page"), (BrokerError("x"), "sign in again with Connect"),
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
        with patch.object(app, "app_day", return_value={"orders": [
                {"at": moment(at), "side": "sell", "symbol": "TQQQ", "dollars": 10, "state": state}
                for at, state in ((1, "filled"), (2, "absent"), (3, "unknown"), (1507, "open"), (1508, "filled"))], "loss": None}):
            watch = _Watch(app, None)
            watch.known -= {moment(at) for at in (2, 3, 1508)}
            for at in (1508, 1508, 1499):  # The last one was sent after the phone's clock had been set back.
                watch.tell_orders({"at": moment(at), "text": "sell"})
            require(shell.alerts[1:] == ["Order sent"] * 2, f"Two new orders were told as {shell.alerts[1:]}")
            watch.known = {moment(1)}
            watch.tell_orders({"at": moment(1508), "text": ""})
        require(shell.alerts[3:] == ["2 orders sent"], f"Two orders between two looks were told as {shell.alerts[3:]}")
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
            answer.side_effect = [status(1506, running=False, phase="Connected"), {}]
            watch.look()
            asked = [call.args[0] for call in answer.call_args_list]
            require(asked == ["status", *exits], f"After a last use at minute {used} the watch asked for {asked} at minute 1545")
        shell.alerts.clear()
        with patch.object(app, "app_day", side_effect=sqlite3.DatabaseError("fixture")):
            watch.tell_orders({"at": moment(1546), "text": "sell"})
        require(shell.alerts == ["Order sent"], "Damaged records silenced an alarm")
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
    day = now.astimezone(EASTERN).date().isoformat()
    watch = _Watch(app, None)
    with contextlib.closing(AuditStore(app.directory / "grande_alpha.db")) as audit:
        live = {"running": True, "phase": "Running", "account": "TEST-1", "last_cycle": {}}
        for result, told in ((0, []), (-5, ["Loss stop reached"]), (-5, [])):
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
    morning, last = (clock(datetime.combine(DEMO_START, at, EASTERN)) for at in (clock_time(10, 1), clock_time(15, 30)))
    late = "Collecting prices, Watching"
    first, closing = f"Collecting prices, Waiting for {morning}, Watching", f"Collecting prices, Waiting for {last}, Waiting for more prices, Watching"
    for name, began, said_first, said_next in (
            ("qqq_momentum", 0, late, late), ("qqq_momentum", 50, late, late), ("cash", 0, "Collecting prices, Buying no fund", "Collecting prices, Buying no fund"),
            ("opening_breakout", 0, first, first), ("opening_breakout", 50, "Collecting prices, No buying today", first),
            ("close_momentum", 0, closing, closing), ("close_momentum", 50, "Collecting prices, No buying today", closing),
            ("first_half_hour_momentum", 0, "Collecting prices, No buying today", f"Collecting prices, Waiting for {morning}, Waiting for {last}, Waiting for more prices, Watching")):
        profile = strategy_profile(name)
        stream, clocks, heard = QuoteStream(profile), demo_timestamps(QuoteStream(strategy_profile("qqq_momentum"))), ([], [])
        data = SimpleNamespace(stream=stream, blind_minutes=dict, policy=AllocationPolicy())
        for minute, at in enumerate(next(clocks) for _ in range(780)):
            if minute < began:
                continue
            quote = demo_quotes(at)["QQQ"]
            signal = stream.observe(at, quote.mid)
            ready = SimpleNamespace(ready=minute % 390 >= 30 + (began if minute < 390 else 0))
            state, note = LiveDataService._rule_state(data, quote, ready, signal, set())
            cover = {"rule_state": state, "rule_note": note, "warmup_minutes": max(30, profile.warmup_minutes), "signal": signal.reason if signal else "", "strategy": profile.label}
            status = live(cover=cover, at=at.astimezone(UTC).isoformat())
            found = situation(status, now=at)
            require(len(found.words.split()) <= 4 and not found.troubles, f"{name} is told as {found}")
            if [found.words] != heard[minute // 390][-1:]:
                heard[minute // 390].append(found.words)
            if found.words == "No buying today":
                require(found.line in note and "next trading day" in rule_waits(status, {}, at)[2], f"{name} says no reason: {found}")
        # The first bars of a day are only complete a minute later. Until then a rule cannot know that it came too late.
        require([", ".join(words) for words in heard] == [said_first, said_next], f"{name}, begun {began} minutes after the opening, says {heard}")
    # Something is held, and the rule gives no signal. The words are the rule's, and a sale that is due today is named with its time.
    missed = "Missed part of the opening range"
    for state, note, minutes, words, line, text in (
            ("collecting", "Collecting 30 minutes of prices", 90, "Collecting prices", "The rule cannot judge yet", "GRANDE sells after 90 minutes without a signal."),
            ("warming", "Building the opening range", 90, "Waiting for more prices", "The rule cannot judge yet", "Building the opening range. Nothing is bought meanwhile. GRANDE sells"),
            ("no_prices", "No fresh QQQ price", 45, "No QQQ prices", "The rule cannot judge yet", "GRANDE sells after 45 minutes without a signal."),
            ("no_prices", "The QQQ quote is too wide", 45, "QQQ quote too wide", "The rule cannot judge yet", "GRANDE sells after 45 minutes without a signal."),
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
    require(found.line == "1 S1, 2 S2, 3 S3, 4 S4 and 5 S5 still held", f"Five holdings are told as {found}")


def _check_can_buy(directory: Path) -> None:
    """An approval says before the word is typed when nothing can be bought until it ends."""
    def asked(starts, ends, rule="qqq_momentum", symbols=("TQQQ",), **limits):
        document, (starts, ends) = example_candidate(), (datetime(2026, 12, *at, tzinfo=EASTERN) for at in (starts, ends))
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
        for name in ("data.live_data", "execution.mixed_engine", "execution.session_runtime", "persistence.store"):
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
        return {"now": at.isoformat(), "opens_at": (at - timedelta(minutes=200)).isoformat(), "closes_at": (at + timedelta(minutes=190)).isoformat(), "checks": [dict(row) for row in checks], "orders": [fill],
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
        require(found["told"]["words"] == found["day"]["loss"]["words"] == "Loss stop reached" and "sales still run" in found["told"]["lines"][0]
                and "clear the pause." in found["day"]["loss"]["text"], f"The loss stop is told as {found}")
        paper = {"running": False, "connected": False, "research": {"paper": {"active": True, "source": "demo"}}, "held": [], "order_unresolved": False}
        require(now(status() | paper, day(held=[], orders=[]))["told"]["words"] == "No real money trades", "A paper run is told as real money")
        require(now(status() | paper | {"held": ["0.328200 TQQQ"]}, day())["told"]["words"] == "Nobody is watching", "A paper run hides a holding")
        now(status(), day())
        elapsed += 9
        require(now(TimeoutError(), day())["told"]["words"] == "$20.00", "One late answer was told as a trouble")
        elapsed += 9
        away = {"worker_reachable": False, "control_record": "available", "recorded_running": True, "local_stop_recorded": False, "absent": False, "idle": False,
                "running": None, "held": ["0.328200 TQQQ"], "order_unresolved": False}
        with patch("grande_alpha.interfaces.phone.disconnected_worker_status", return_value=away):
            told = now(TimeoutError(), day())["told"]
        require((told["words"], told["lines"], told["light"], told["live"], told["free"]) == ("May still trade", [f"No answer since {clock(at)}", "0.3282 TQQQ held"], "unknown", False, False),
                f"An engine that does not answer is told as {told}")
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
            _check_words()
            _check_prices(app)
            _check_watch(app, shell)
            _check_table()
            _check_rule_states()
            _check_can_buy(directory / "can-buy")
            asyncio.run(_check_unsold(directory))
            _check_answer(app)
            _check_sign_in(app, until)

            # The form: a draft has gaps, a contradiction is refused, and what was saved comes back.
            app.candidate.write_text("{")
            form = ask("app_setup_read")
            require(form["damaged"] and not form["ready"] and not form["document"]["scope"]["max_order_usd"], f"A damaged setup has no way out: {form}")
            document = form["example"]
            rules = {row["profile"]["name"]: row["profile"] for row in form["strategies"]}
            for row in form["strategies"][1:]:
                rule, told = STRATEGIES[row["profile"]["name"]], row["told"]
                require(row["live"] is rule.live and (told == f"For paper only: {rule.paper_only}." if not rule.live else
                        not rule.parameters or told.startswith(rule.evidence) and "have not been tested" in told and told.endswith(rule.buying)),
                        f"The page says of {rule.label}: {told}")
            document["strategy"] = rules["opening_breakout"]
            document["strategy"]["parameters"]["opening_range_minutes"] = 20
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
            range_name = next(row for row in form["strategies"][1:] if row["profile"]["name"] == "opening_breakout")["settings"]["opening_range_minutes"]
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
            app.settings.write_text("")
            require(ask("app_setup_read")["poll_seconds"] == 5, "A damaged file kept the setup shut")

            # Paper: the worker runs in this process, under the visible service, until it is asked to exit.
            require(ask("research_paper_start", **PAPER, strategy=rules["opening_breakout"])["paper"]["active"]
                    and shell.services == 1 and app.working(),
                    "The paper demo did not start the worker")
            until(lambda: "Paper | Play money" in shell.shown, "The notification does not name a paper run")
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

            # A session that Android ended: nothing starts by itself, and going on needs a valid approval.
            refused("app_resume", "No saved session")
            path, now = directory / "grande_alpha.db", datetime.now(UTC)
            _trades(path, "TEST-1", now)
            with contextlib.closing(WorkerControlStore(path)) as control:
                control.review(account="TEST-1", scope_digest="a" * 64, poll_seconds=7, **{name: ready[name] for name in (
                    "candidate_path", "authorization_path", "earnings_database")})
                control.start("a" * 64)
            day = ask_day(app)
            require(day["held"] == [{"symbol": "TQQQ", "quantity": 1, "cost": 80}] and day["used"] == {"orders": 1, "traded": 10}
                    and [(order["state"], order["dollars"], order["price"], order["reasons"]) for order in day["orders"]]
                    == [("unknown", 10, None, "fixture")] and day["poll_seconds"] == 7 and day["approval"]["expires_at"]
                    and day["limits"]["max_orders"] == 5 and day["last_order_at"] == now.isoformat() and day["account"] == "TEST-1"
                    and day["loss"] is None, f"The phone's records are wrong: {day}")
            _check_loss_stop(app, shell, now)
            refused("research_paper_start", "End it with STOP, or resume it on the Today page", **PAPER)
            saved = ask("app_now")["told"]
            require([trouble["key"] for trouble in saved["troubles"]] == ["unsettled", "interrupted"] and not saved["live"] and not saved["free"], f"The ended session is told as {saved}")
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
