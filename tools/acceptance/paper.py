"""Paper ledger, journal and trade history."""

from __future__ import annotations

import asyncio
import contextlib
import csv
import json
import shutil
import sqlite3
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from grande_alpha import __version__
from grande_alpha.execution.session_runtime import BrokerSessionRuntime
from grande_alpha.execution.session_worker import SessionWorker
from grande_alpha.execution.worker_control import WorkerControlStore
from grande_alpha.execution.worker_ipc import LocalControlClient, LocalControlServer
from grande_alpha.research.paper.journal import read_journal, save_journal_csv

from .common import before_the_night, labels, rejected, require
from .desk import check_safety, check_situations, check_text_sizes


def _check_themes(window, failure: str) -> None:
    """Switch to dark and back; the setup rows and the activity log must stay readable."""
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QApplication

    from grande_alpha.ui.themes import color

    saved = {}
    window._show_setup("paper")
    window.setup_dialog.resize(370, 660)
    window.setup_dialog.show_details(True)  # The checkboxes lie there.
    QApplication.processEvents()
    with patch("grande_alpha.ui.session_window.appearance_settings", return_value=SimpleNamespace(setValue=saved.__setitem__)):
        for theme in ("dark", "light"):
            window._toggle_theme()
            require(saved == {"theme": theme}, "The chosen theme was not saved")
            row = window.paper_loop_demo.parentWidget()
            # The whole panel, not the window: without fonts, as in Qt's offscreen mode on Windows, it scrolls sideways.
            corner = row.mapTo(window.paper_panel, QPoint(row.width() - 2, 1))
            require(window.paper_panel.grab().toImage().pixelColor(corner) == QColor(color("paper")), f"{theme} setup checkbox sits on its own strip")
    window._show_details()
    require(window.banner.text() == failure and window.banner.isVisible(), "Details hides a failure")
    window.log_button.click()
    window.details_dialog.resize(370, 660)
    QApplication.processEvents()
    require(" ".join(window.activity.toPlainText().split()).find(failure.strip()) > 0
            and window.activity.horizontalScrollBar().maximum() == 0, "A long activity line cannot be read in a narrow window")
    window.log_button.click()
    window.setup_dialog.hide()
    window.details_dialog.hide()


def _check_controls(window) -> None:
    """The mouse wheel scrolls a setup page without editing it, and Enter sends a chat message."""
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QLabel, QPushButton

    from grande_alpha.execution.candidate_profile import (
        AMOUNT_PRESETS,
        example_candidate,
        first_candidate,
        validate_candidate,
    )
    from grande_alpha.execution.situation import instant
    from grande_alpha.strategy.registry import strategy_profile
    from grande_alpha.ui.candidate_editor import CandidateEditor, usd
    from grande_alpha.ui.themes import fit_screen

    editor = CandidateEditor(window.data_dir, window)
    fit_screen(editor, 9999, 9999)
    room = window.screen().availableSize()
    require(all(room.expandedTo(opened.size()) == room for opened in (window, editor)), "A window opened larger than the screen")
    for control, value in ((window.poll_seconds, window.poll_seconds.value), (window.paper_source, window.paper_source.currentIndex),
                           (editor.recovery_unit, editor.recovery_unit.currentIndex)):
        before = value()
        for turn in (120, -120, -120):
            QApplication.sendEvent(control, QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(), QPoint(0, turn), Qt.MouseButton.NoButton,
                                                        Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))
            require(value() == before, "Scrolling a setup page changed a live-session setting")
    require(not editor.inputs["allowed_symbols"].text(), "A new setup turned a live rule on by itself")
    require(any("turns the live rules on" in label.text() for label in editor.findChildren(QLabel)), "The form hides what turns a rule on")
    # Three choices of amounts that fit each other. None is chosen for the owner, and each value can still be another one.
    require(editor.large.text() == "Your limits" and not any(editor.inputs[key].text() for key in AMOUNT_PRESETS[0]) and not any(part.isChecked() for part in editor.presets),
            "The form chose amounts by itself")
    for choice, amounts in zip(editor.presets, AMOUNT_PRESETS, strict=True):
        choice.click()
        scope, most = editor._document()["scope"], usd(amounts["max_exposure_usd"])
        require({key: scope[key] for key in amounts} == amounts and [part for part in editor.presets if part.isChecked()] == [choice],
                f"The choice {choice.text()} sets {scope}")
        require((choice.text(), editor.large.text(), editor.line.text()) == (most, most, f"{usd(amounts['max_order_usd'])} per order"),
                f"The choice {choice.text()} is described as {editor.large.text()}, {editor.line.text()}")
    QTest.keyClicks(editor.inputs["max_order_usd"], "1")
    require(not any(part.isChecked() for part in editor.presets), "A choice stays marked beside other values")
    editor.presets[0].click()
    require(editor.inputs["max_order_usd"].text() == "$50", "The form changed a sum of money")
    begins = instant(editor._document()["scope"]["starts_at"])
    require(0 <= (instant(example_candidate()["scope"]["starts_at"]) - begins).total_seconds() < 120, "The form shows another time than it saves")
    require(editor._document()["scope"]["expires_at"] is None, "A new setup ends without a STOP")
    editor.inputs["account_number"].setText("20261227")  # Now only the symbols are missing.
    rejected(lambda: validate_candidate(editor._document()))
    editor.inputs["allowed_symbols"].setText("QQQ")
    rejected(editor._document)  # Only watched, so such a session would never buy anything.
    editor.inputs["allowed_symbols"].clear()
    editor.funds[0].click()
    editor.recovery_unit.setCurrentText("after days")
    editor.recovery_delay.setText("2")
    validate_candidate(editor._document())
    _check_night(window, editor)
    kept = editor._document()
    require((kept["scope"]["loss_recovery_unit"], kept["scope"]["loss_recovery_delay"]) == ("days", 2), "The form changed when it buys again")
    copied = CandidateEditor(window.data_dir, window, document=kept)
    require(copied._document() == kept and copied.inputs["account_number"].text() == "20261227", "Opening and saving limits changed them")
    copied.deleteLater()
    # The night is on where the rule can trade it, also in limits from before it, and approved anew. A choice of off stays.
    old = before_the_night(kept)
    for document, night in ((kept, True), (kept | {"scope": kept["scope"] | {"night": False}}, False), (old, True),
                            (old | {"strategy": strategy_profile("opening_breakout").as_dict()}, False), (first_candidate(), True)):
        opened = CandidateEditor(window.data_dir, window, document=document)
        written = opened._document()
        require((written["schema_version"], written["scope"]["night"]) == (3, night) and opened.night.isChecked() is night,
                f"A setup of version {document['schema_version']} is opened with {written['scope']['night']} for the night")
        opened.deleteLater()
    editor.policy_inputs["max_etf_fraction"].setText("0.02")
    rejected(editor._document)  # Below the rebalance band, so the fund would never be bought.
    editor.inputs["allowed_symbols"].setText("TQQQ, AAPL")
    editor._document()  # The stock still can be, so such a setup must stay editable.
    editor.deleteLater()
    cadence = window.poll_seconds.value()
    for text in ("2.5", "2,5"):  # Either decimal sign works, whatever the computer's language.
        window.poll_seconds.selectAll()
        QTest.keyClicks(window.poll_seconds, text)
        require(window.poll_seconds.value() == 2.5, f"Typing {text} seconds set {window.poll_seconds.value()}")
    window.poll_seconds.setValue(cadence)
    chat = window._chat_dialog
    chat.show()
    require([button.text() for button in chat.findChildren(QPushButton) if button.isDefault()] == ["Send"], "Enter in chat does not send")
    chat.hide()


def _check_night(window, editor) -> None:
    """The night is on where the rule and the funds allow it, else it is off and says why. What the owner chose stays chosen."""
    from grande_alpha.execution.candidate_profile import validate_candidate
    from grande_alpha.strategy.registry import strategy_profile

    def told() -> tuple[bool, bool, str]:
        written = editor._document()
        require(written["schema_version"] == 3 and written["scope"]["night"] is editor.night.isChecked(), "The switch for the night shows another thing than is written")
        validate_candidate(written)
        return editor.night.isEnabled(), editor.night.isChecked(), editor.hours.text()

    usual, prices = editor.strategy.profile, {"TQQQ": (68.31, "2026-12-28T17:41:00+00:00"), "SQQQ": (14.2, "2026-12-28T17:41:00+00:00")}
    require(told()[:2] == (True, True) and "Whole shares at a fixed price. Day and night share your limits. Past prices showed no extra gain at night." in told()[2], f"The night begins as {told()}")
    with patch.object(window, "_status", {**window._status, "money": {"prices": prices}}):
        for number, dear in ((0, True), (1, False), (0, True)):
            editor.presets[number].click()
            found = editor.small.text()
            require(found.startswith("At night one TQQQ costs $68.31 (") and found.endswith("). $50 per order buys nothing then.") and "SQQQ" not in found if dear else not found,
                    f"With {editor.line.text()} the form says {found!r} of the night")
        editor.night.click()
        require(told()[:2] == (True, False) and not editor.small.text(), "The night cannot be turned off, or a cost of the night stays")
    for profile, able in ((strategy_profile("opening_breakout", interval_seconds=300), False), (usual, True)):
        editor.strategy.set_profile(profile)
        require(told()[:2] == (able, False) and (able or told()[2] == "Only with Recent move"), f"With the rule {profile.rule.label} the night is {told()}")
    editor.night.click()
    editor.inputs["allowed_symbols"].setText("AAPL")
    require(told() == (False, False, "Only with TQQQ or SQQQ"), f"Without a fund the night is {told()}")
    editor.inputs["allowed_symbols"].setText("TQQQ")
    require(told()[:2] == (True, True), "The night that was chosen does not come back")


def _shows_live(window) -> bool:
    """Whether the window says that real money trades, or may trade, and offers its STOP."""
    return window.situation.mark.startswith("Live") and window.stop_button.isVisibleTo(window) and not window.frame.bar.told.play


def _check_steps(directory: Path) -> None:
    """Every step to real money offers its own button and no other, with STOP beside it."""
    from PySide6.QtWidgets import QPushButton

    from grande_alpha.execution.candidate_profile import example_candidate
    from grande_alpha.ui.session_window import SessionWindow

    window = SessionWindow(directory, auto_probe=False)
    window.status_timer.stop()
    window._show_setup("broker")
    setup, status = window.setup_dialog, {"running": False, "phase": "Connected", "connected": True, "generation": 1, "version": __version__}

    def load(**scope):
        document = example_candidate()
        document["scope"] |= scope
        (directory / "steps.json").write_text(json.dumps(document), encoding="utf-8")
        window._load_candidate(directory / "steps.json")

    for prepare, button, words in (
            (lambda: window._apply_disconnected_status({"phase": "Unknown", "guidance": "Fixture.", "worker_reachable": False}),
             None, "GRANDE does not answer"),
            (lambda: window._apply_status({**status, "connected": False}), window.connect_button, "You sign in in your browser"),
            (lambda: (setattr(setup, "accounts", []), window._apply_status(status)), window.connect_button, "No account allows agents"),
            (lambda: (setattr(setup, "accounts", ["1234"]), window._apply_status(status)), window.new_candidate_button, "Your limits"),
            (load, window.edit_candidate_button, "Not complete yet"),
            (lambda: load(account_number="FIXTURE", allowed_symbols=["TQQQ"]), window.review_button, "$100. GRANDE buys up to this, TQQQ"),
            (lambda: window._apply_status({**status, "running": True, "scope_digest": "a"}), None, "Starting")):
        prepare()
        offered = [part for part in setup.findChildren(QPushButton) if part.objectName() == "primary" and part.isVisible() and part.isEnabled()]
        told = f"{setup.large.text()}. {setup.line.text()}".replace("\u00a0", " ")
        require(offered == [button] * bool(button) and words in told
                and setup.stop_button.isVisible() and setup.stop_button.isEnabled(),
                f"The step {words!r} offers {[part.text() for part in offered]} and says {told!r}")
    window._closing = True
    window.close()


async def _check_live_session(directory: Path) -> None:
    """The window explains what a live session is doing."""
    from PySide6.QtWidgets import QPushButton

    from grande_alpha.ui.session_components import review_text
    from grande_alpha.ui.session_window import SessionWindow

    window = SessionWindow(directory, auto_probe=False)
    window.status_timer.stop()
    live = {"version": __version__, "running": True, "phase": "Running", "connected": True, "account": "FIXTURE", "scope_digest": "a", "generation": 2}
    idle, texts = {**live, "running": False, "connected": False}, []

    async def sign_in(_operation, _payload, **_options):
        window._apply_status(idle)  # The timer goes on polling meanwhile.
        texts.append(window.connect_detail.text() + window.situation.spoken)
        raise RuntimeError("Fixture sign-in ended")

    window._apply_status(idle)
    window._request, window._launcher = sign_in, lambda *_args, **_options: None
    await window._connect()
    require(texts[0].count("browser") == 2, f"A waiting sign-in looked like a failed connection: {texts}")
    window._review_result = {"account_masked": "FIXTURE TERMS", "scope_digest": "a", "generation": 1}
    window._render_review(window._review_result)
    window._apply_status({**live, "last_cycle": {"status": "RISK_BLOCKED", "reasons": ["DAILY_LOSS_STOP"]}})
    require("FIXTURE TERMS" in window.review_summary.toPlainText() and "running" in window.start_summary.text()
            and window._review_result is None and not window.review_button.isEnabled(), "A started session hid its terms or looked unstarted")
    require("loss limit" in window.monitor_cycle.text() and "No more buys today" in " ".join(labels(window.trouble_list)),
            "The window hid why nothing is bought")
    for codes, told in (("INSUFFICIENT_SETTLED_BUYING_POWER", True),
                        ("ORDER_OR_DAILY_CAP; INSUFFICIENT_SETTLED_BUYING_POWER", False), ("INSUFFICIENT_SETTLED_BUYING_POWER; ORDER_OR_DAILY_CAP", False),
                        ("PORTFOLIO_EXPOSURE_CAP; INSUFFICIENT_SETTLED_BUYING_POWER", False)):
        window._apply_status({**live, "last_cycle": {"status": "RISK_BLOCKED", "reasons": [codes]}})
        require(("SGOV" in window.monitor_cycle.text()) is told, "Idle money was blamed wrongly for a missing purchase")
    for spare, year in ((850.0, "$34 a year"), (25.0, "$1 a year"), (20.0, ""), (None, "")):
        window._apply_status({**live, "last_cycle": {"status": "NO_TICKET", "reasons": [], "spare_cash": spare}})
        text = "" if window.monitor_idle.isHidden() else window.monitor_idle.text()
        needed = (f"${spare:,.0f}", year, "SGOV", "pays no interest", "only while no session runs") if year else ()
        require(bool(text) is bool(year) and all(part in text for part in needed), f"Idle cash was shown wrongly: {text}")
    held = {"status": "NO_TICKET", "reasons": [], "holdings": {"TQQQ": .163768, "SQQQ": 1e-17},
            "order": {"text": "buy TQQQ, about $10.00", "at": "2026-11-04T16:00:00+00:00"}}
    for _ in range(2):
        window._apply_status({**live, "phase": "Reading", "last_cycle": held})
    told = window.monitor_cycle.text() + window.monitor_records.text()
    require("0.163768 TQQQ" in told and "buy TQQQ" in told and " SQQQ." not in told and "0.000000" not in told
            and window.activity.toPlainText().count("Order sent on Nov 04") == 1 and not window.practice.desk.action.isEnabled(),
            f"The window hid what the session holds, ordered or waits for: {told}")
    log = window.activity.toPlainText()
    require("0.1638 TQQQ" in window.situation.spoken and _shows_live(window) and window.chart.isHidden() and "Virtual money" not in str(window.facts._lines)
            and log.index("Status: Reading") < log.index("Order sent"), "The desk showed paper figures, or an order after the stop that followed it")
    window._status_in_flight = True
    window._refresh_controls()
    require(next(part for part in window.today.findChildren(QPushButton) if part.text() == "Check now").isEnabled(), "Check now flickers at every check")
    away = {"phase": "Unknown", "guidance": "Fixture.", "worker_reachable": False}
    for stopped in (False, True):  # A worker that does not answer may still trade, unless a stop is recorded.
        window._apply_disconnected_status({**away, "local_stop_recorded": stopped})
        require(_shows_live(window) is not stopped and "Last reported" in window.monitor_cycle.text(), "The desk hid a session that may still run")
    seen, window._last_worker_status = window._last_worker_status, {}
    for recorded in (True, False):  # A window opened later knows the session only from the records.
        window._apply_disconnected_status({**away, "recorded_running": recorded})
        require(_shows_live(window) is recorded, "A new window hid a session that may still run, or invented one")
    window._last_worker_status = seen
    window._apply_status(window._last_worker_status)
    window._status_in_flight = False
    terms = review_text({"limits": {"max_daily_notional_usd": 200, "other_limit": 1}, "starts_at": "2026-12-28T09:50:23-05:00"})
    require("Traded a day: $200, then only sales" in terms and "other limit: 1" in terms and "Dec 28, 2026 at 09:50:23 AM, UTC-05:00" in terms,
            f"The review shows raw names: {terms}")
    # The last check counts, not the clock: between two checks the PC may have slept. A closed market and an earlier day do not count.
    for hour, later, minutes, phase, warned in (
            (17, 0, 1, "Running", False), (17, 0, 6, "Running", True), (17, 0, 6, "Waiting for market", False),
            (17, 0, 6, "Waiting for Robinhood", True), (7, 0, 6, "Waiting for Robinhood", False), (17, 5, 6, "Waiting for Robinhood", False),
            (17, 2, 6, "Waiting for market", False), (15, 0, 900, "Running", True), (14.55, 0, 900, "Running", False)):
        at = datetime(2026, 11, 4, tzinfo=UTC) + timedelta(hours=hour)
        with patch("grande_alpha.ui.session_status.utc_now", return_value=at + timedelta(hours=later)):
            window._apply_status({**live, "phase": phase, "last_cycle": {
                "status": "READ_UNAVAILABLE", "unread_since": (at - timedelta(minutes=minutes)).isoformat(), "at": at.isoformat()}})
        require(("Robinhood is silent" in window.situation.spoken) is warned
                and window.situation.trouble is warned, f"An outage of {minutes} minutes was shown wrongly: {window.situation.spoken}")
    shown = []
    window._tray_icon = SimpleNamespace(showMessage=lambda *text: shown.append(text))
    refusal = {"status": "RISK_BLOCKED", "reasons": ["TQQQ: The broker refused to check this order"]}
    for at, messages in (("2026-11-04T16:00", 1), ("2026-11-04T16:01", 1), ("2026-11-05T16:00", 2)):
        window._apply_status({**live, "last_cycle": {**refusal, "at": at}})
        require("refuse" in window.situation.spoken and window.situation.trouble and len(shown) == messages, f"A session whose orders are refused looked normal: {shown}")
    shown.clear()
    window._apply_status({**live, "running": False, "phase": "Error", "error": "The approved time window has ended", "generation": 3})
    require("Approved time is over" in window.situation.spoken and window.situation.trouble
            and "time window" in " ".join(labels(window.trouble_list)) and len(shown) == 1, "A session that ended by itself looked normal")
    require(not _shows_live(window), "The desk still shows a session that has ended")
    require("FIXTURE TERMS" not in window.review_summary.toPlainText(), "An ended session left its terms on screen")
    window._can_review = lambda: True
    window._render_review({"account_masked": "FIXTURE TERMS", "scope_digest": "a", "generation": 3})
    await window._review()
    require("FIXTURE TERMS" not in window.review_summary.toPlainText(), "A refused review left the earlier terms on screen")
    window._closing = True
    window.close()


def check_journal(directory: Path, paper: dict) -> dict:
    path = directory / "agent-paper.db"
    journal = read_journal(path, session_id=paper["session_id"], limit=7)
    require(journal["fill_count"] == 12 and len(journal["fills"]) == 7, "Saved fill pagination failed")
    older = read_journal(path, session_id=paper["session_id"], before=journal["next_before"], limit=7)
    require(len(older["fills"]) == 5 and older["next_before"] is None, "Older fills are missing")
    require(journal["session"]["equity"] == paper["equity"], "Saved equity differs from the desk")
    target = directory / "fills.csv"
    save_journal_csv(journal, target)
    with target.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    require(len(rows) == 7, "Export included fills outside the loaded page")
    for row, fill in zip(rows, journal["fills"], strict=True):
        require(all(row[key] == fill[key] for key in ("quantity", "price", "realized_pnl")), "CSV rounded saved decimals")
    original = target.read_bytes()
    rejected(lambda: save_journal_csv(journal, target))
    rejected(lambda: save_journal_csv(journal, path, overwrite=True))
    with patch("grande_alpha.configuration.atomic_files.os.replace", side_effect=OSError("Interrupted export")):
        rejected(lambda: save_journal_csv(journal, target, overwrite=True), (OSError,))
    require(target.read_bytes() == original, "Interrupted export destroyed the prior file")
    saved = read_journal(path, session_id=paper["session_id"])
    empty = directory / "empty.db"
    empty.touch()
    require(read_journal(empty)["session"] is None, "A journal that is just being created counts as damaged")
    # A program that is killed in the middle of a save leaves half of it in the file, and SQLite's note how to undo it.
    writing, killed = directory / "writing.db", directory / "killed.db"
    shutil.copy(path, writing)
    with contextlib.closing(sqlite3.connect(writing)) as db:
        db.execute("PRAGMA cache_size=1")
        db.execute("UPDATE paper_fills SET payload='half a save'")
        db.executemany("INSERT INTO paper_fills VALUES ('x',?,?)", ((number, "x" * 4000) for number in range(50)))
        shutil.copy(writing, killed)
        shutil.copy(f"{writing}-journal", f"{killed}-journal")
        db.rollback()
    require(killed.stat().st_size > path.stat().st_size, "The interrupted save left nothing behind")
    require(read_journal(killed, session_id=paper["session_id"])["fills"] == saved["fills"], "A killed save made the saved run unreadable")
    return saved


def _check_demo_prices() -> None:
    """The ETF demo is a coin toss with costs: no rule may live on the shape of its prices."""
    from itertools import pairwise

    from grande_alpha.research.agent_models import AgentSettings
    from grande_alpha.research.paper.etf import demo_cycles, demo_quotes, demo_timestamps, etf_decisions
    from grande_alpha.research.paper.ledger import PaperLedger
    from grande_alpha.strategy.registry import STRATEGIES, strategy_profile
    from grande_alpha.strategy.stream import QuoteStream

    settings, results = AgentSettings(), {}
    with patch.object(PaperLedger, "_save", lambda book, state: setattr(book, "state", state)):
        for profile in (strategy_profile(name, interval_seconds=step) for name, rule in STRATEGIES.items() for step in rule.intervals):
            stream, book = QuoteStream(profile), PaperLedger()
            book.start("demo", 1000, 100)
            clock = demo_timestamps(stream)
            tape = [(now, demo_quotes(now)) for now in (next(clock) for _ in range(demo_cycles(stream)))]
            for now, quotes in tape:
                book.consume(etf_decisions(stream, quotes, now, settings, book.state), now, settings.max_quote_age_seconds)
                book.state["equity_history"] = []
            results[profile.label] = float(book.summary()["total_pnl"])
            book.close()
            if profile.interval_seconds == 60:
                for (_, before), (_, after) in pairwise(tape):
                    moves = [after[name].last / before[name].last - 1 for name in ("QQQ", "TQQQ", "SQQQ")]
                    require(abs(moves[1] - 3 * moves[0]) < 1e-9 > abs(moves[2] + 3 * moves[0]), f"A demo fund left QQQ: {moves}")
    require(max(results.values()) < 5 and sum(results.values()) < 0, f"The demo prices favor a rule: {results}")
    require(demo_quotes(tape[0][0]) == tape[0][1], "Two demos show different prices")


async def _check_paper_handoff(window, comparison):
    """A rule goes from the comparison to paper with its settings, but starts nothing, and only Done takes over what is moved on the page Strategy."""
    from grande_alpha.strategy.registry import strategy_profile

    comparison.show()
    require(comparison.strategy.isEnabled(), "Closing a running comparison locked the choice of the rule")
    rule = strategy_profile("ema_momentum", interval_seconds=300, fast_ema=7, trend_threshold_bps=4.75)
    comparison.render({
        "candidates": [{"strategy": rule.name, "label": rule.rule.label, "profile": rule.as_dict(), "return_pct": -1,
                        "max_drawdown_pct": 1, "round_trips": 3, "cost_stress": {"3": {"return_pct": -2}},
                        "worst_block_return_pct": -2, "rejection_reasons": ["Fixture"]}],
        "dataset": {"sessions": 30, "interval": "5m"}, "selected_for_holdout": "cash",
        "split": {"development_start": "2026-08-03", "development_end": "2026-08-31"},
        "holdout": {"base": {"return_pct": 0}, "passed": False}, "blockers": [],
    })
    require((comparison.large.text(), comparison.line.text()) == ("Keep cash", "Two averages, changed, failed the test"), "The comparison hides its result")
    comparison.show_details(True)
    require(not comparison.paper.isVisible(), "A paper action appeared without a selected rule")
    comparison.table.selectRow(0)
    require(comparison.paper.isVisible() and comparison.save_rule.isVisible(), "A compared rule cannot be used")
    window.paper_source.setCurrentIndex(window.paper_source.findData("broker_quotes"))
    comparison.paper.click()
    require(window.paper_strategy.profile == rule and window.paper_source.currentData() == "demo"
            and window.setup_dialog.isVisible() and window.setup_dialog.tabs.currentIndex() == 0 and not window.paper_loop_demo.isChecked()
            and not window.review_button.isEnabled() and not window._status["research"]["paper"]["active"],
            "The selected result did not reach a one-pass unstarted demo")
    window.paper_strategy.edit.click()
    page = window.play_strategy_page
    require(page.isVisibleTo(window) and page.profile() == rule and not window.setup_dialog.isVisible(), "The page Strategy does not begin with the rule of the play money")
    page.slides[0].steps.setValue(12)
    require(page.profile() != rule, "A slider moves nothing")
    window.frame.go_back()
    require(window.paper_strategy.profile == rule and window.setup_dialog.isVisible(), "Going back changed the rule, or lost the window behind")
    return rule


async def check_paper(directory: Path) -> None:
    from PySide6.QtWidgets import QApplication

    from grande_alpha.app import main as start_desktop
    from grande_alpha.domain.policy import EASTERN
    from grande_alpha.execution.situation import rule_name
    from grande_alpha.ui.paper_journal import PaperJournalDialog
    from grande_alpha.ui.session_window import SessionWindow

    app = QApplication.instance() or QApplication([])
    with patch("sys.argv", ["grande-alpha"]), patch("PySide6.QtWidgets.QApplication"), \
         patch("PySide6.QtWidgets.QMessageBox.critical") as shown, \
         patch("grande_alpha.configuration.config.ensure_data_dir", side_effect=PermissionError("Fixture folder")):
        require(start_desktop() == 1 and "Fixture folder" in str(shown.call_args), "An unwritable data folder closed the app without a word")
    check_situations()
    check_text_sizes()
    _check_demo_prices()
    (safe := directory / "safety").mkdir()
    await check_safety(safe)
    control = WorkerControlStore(directory / "grande_alpha.db")

    def no_external(*_args, **_kwargs):
        raise AssertionError("Paper acceptance attempted another worker or broker connection")

    runtime = BrokerSessionRuntime(directory, control=control, broker_factory=no_external)
    worker = SessionWorker(control, runtime)
    server = LocalControlServer(directory, worker.handle)
    # The fixture server is owned here; a failed probe must not spawn another worker.
    window = SessionWindow(directory, auto_probe=False, launcher=no_external)
    window.status_timer.stop()
    with patch("grande_alpha.execution.worker_ipc._token", return_value="d" * 64), \
         patch("grande_alpha.research.agent_runtime.DEMO_INTERVAL_SECONDS", .005):
        try:
            await server.start()
            window._client = LocalControlClient(directory)
            await window._refresh_status(show_errors=False)
            failure = "Fixture failure from an earlier attempt that is too long for one narrow line. " * 3
            window._show_error(failure)
            _check_themes(window, failure)
            require(window.setup_banner.text() == failure and not window.setup_banner.isHidden(), "Setup hid a failure started there")
            _check_controls(window)
            _check_steps(directory)
            await _check_live_session(directory)
            await window._start_paper()
            require(window.banner.isHidden() and not window.banner.text(), "A new paper start kept an old error on screen")
            await asyncio.wait_for(runtime.research.agent._task, timeout=8)
            await window._refresh_status(show_errors=False)
            paper = window._status["research"]["paper"]
            window._show_setup("paper")
            require(window.paper_stop_button.isHidden() and window.paper_start_button.isVisible(), "The paper page offers no new start after a demo")
            window.setup_dialog.hide()
            require((paper["fill_count"], paper["closed_trades"], paper["wins"], paper["losses"]) == (12, 6, 2, 4),
                    f"The demo did not trade as usual: {paper}")
            require(len(window.chart.curve.getData()[0]) > 1 and len(window.practice.desk._wanted["curve"]) > 1, "Paper equity chart did not update")
            clock, dollars = (window.chart.plot.getAxis(side) for side in ("bottom", "left"))
            require(clock.tickStrings([clock.begins, clock.begins + 1200], 1, 600) == ["0", "20"], "The chart of a demo does not count its minutes")
            clock.begins = None
            for minutes in (1, 7, 29, 40, 390, 1500, 2880, 9000):
                [(step, _offset)] = clock.tickSpacing(0, minutes * 60, 250)
                require(minutes * 60 / step > 1.8, f"A narrow chart of {minutes} minutes has no time labels")
                marks = [index * step for index in range(1 + 86400 // step)]
                with patch.object(clock, "range", [0, minutes * 60]):
                    texts = clock.tickStrings(marks, 1, step)
                require(all(("/" in text) is (minutes > 1500) for text in texts), f"The day is wrong on a chart of {minutes} minutes")
                shown = [text.split("\n")[-1] for text in texts]
                read = [datetime.strptime(text, "%I:%M:%S" if step < 60 else "%I:%M %p").time() for text in shown]
                require(all(moment.second == mark % 60 and moment.minute == mark // 60 % 60 for moment, mark in zip(read, marks, strict=True)),
                        f"The chart shows other times than those of its marks: {step} s")
            for span in (.02, .5, 2, 70, 900_000):
                require(len(levels := dollars.tickSpacing(0, span, 150)) == 1 and 2 < span / levels[0][0] < 6, f"A money axis over ${span} has {levels}")
            require(dollars.tickStrings([999_998, 1_000_000], 1, 2) == ["$999,998", "$1,000,000"]
                    and dollars.tickStrings([1000, 1000.001], 1, .001) == ["$1,000.000", "$1,000.001"], "The money axis is not exact")
            require(not runtime.connected and not control.current().running, "Paper granted broker authority")
            failed = {**window._status["research"], "phase": "Error", "error": "Could not save session results. Check disk space."}
            window._apply_status({**window._status, "research": failed})
            require("error" in window.situation.spoken and window.situation.trouble and "disk space" in window.research_status.text(),
                    "Paper save failure looked like normal completion")
            window._apply_status({**window._status, "research": {**failed, "phase": "Disconnected", "error": ""}})
            require("disconnected" in window.situation.spoken and window.situation.trouble, "Disconnected paper looked successfully saved")
            from grande_alpha.ui.strategy_comparison import StrategyComparisonDialog

            with patch("pathlib.Path.glob", side_effect=PermissionError("Fixture cache unavailable")):
                comparison = StrategyComparisonDialog(window)
            require(comparison.path is None and comparison.choose.isEnabled(), "Unavailable cache blocked manual history choice")
            window._strategy_dialog = comparison
            window._show_strategy_comparison()
            with patch("grande_alpha.ui.history_download.load_alpaca_credentials", side_effect=RuntimeError("None saved")):
                comparison._open_download()  # Never with the keys of this PC.
            window._show_about()
            window._show_chat()
            window._show_setup("broker")
            window._show_details()
            require(QApplication.activeModalWidget() is None and window.details_dialog.isVisible(), "An open window blocks STOP")
            window.details_dialog.close()
            download = comparison._download_dialog
            require(download.interval.currentData() == "5m" and download.days.value() == 60,
                    "History download did not default to a bounded window")
            require(download._task is None and download.isVisible(), "Opening history setup started a download")
            require(download.key.isVisible(), "Without saved keys there is no field for them")
            require(download.secret.echoMode().name == "Password", "History setup exposed its secret field")
            import httpx

            from grande_alpha.domain.policy import EASTERN
            from grande_alpha.research.alpaca_history import AlpacaHistoricalDataProvider, history_window

            day = history_window(60)[1].astimezone(EASTERN).date()
            stamp = datetime(day.year, day.month, day.day, 9, 30, tzinfo=EASTERN)
            rows = [{"t": stamp.isoformat(), "o": 100, "h": 101, "l": 99, "c": 100, "v": 500}]
            transport = httpx.MockTransport(lambda _request: httpx.Response(
                200, json={"bars": {symbol: rows for symbol in ("QQQ", "TQQQ", "SQQQ")}, "next_page_token": None}))

            def provider(**kwargs):
                return AlpacaHistoricalDataProvider(transport=transport, **kwargs)

            download.key.setText("fixture")
            download.secret.setText("PRIVATE_SECRET")
            download.remember.setChecked(False)
            with patch("grande_alpha.ui.history_download.AlpacaHistoricalDataProvider", side_effect=provider):
                download.download_button.click()
                await download._task
            require(comparison.path is not None and comparison.path.is_file() and comparison.run_button.isEnabled(),
                    "Downloaded history did not reach Compare")
            require(not download.key.text() and not download.secret.text(), "Completed download retained typed keys")
            comparing = asyncio.Event()

            async def compare(_function):
                comparing.set()
                await asyncio.Event().wait()

            with patch("grande_alpha.ui.strategy_comparison.asyncio.to_thread", new=compare):
                comparison.start()
                await comparing.wait()
                comparison.reject()
                require("cancelled" in comparison.status.text().lower(), "Closed comparison still looked active")
                comparison._task.cancel()
                await asyncio.gather(comparison._task, return_exceptions=True)
            journal = check_journal(directory, paper)
            dialog = PaperJournalDialog(window)
            dialog._render(journal)
            dialog._set_busy(False)
            require(dialog.table.rowCount() == 12 and dialog.export_button.isEnabled(), "Saved journal did not render")
            price = dialog.table.item(0, 5)
            require(price.toolTip() == journal["fills"][0]["price"] and price.text().startswith("$") and len(price.text()) < 14,
                    "The journal lost the exact fill or shows all of its digits")
            require(dialog.table.horizontalHeaderItem(1).text() == "Demo time"
                    and dialog.table.item(0, 1).text().split()[1].startswith("11:")
                    and window.chart.plot.getAxis("bottom").zone is EASTERN, "The journal and the chart do not show a demo in the time of the market")
            dialog.reject()
            selected = await _check_paper_handoff(window, comparison)
            await window._start_paper()
            require(rule_name(selected.label) in window.situation.spoken and ("Strategy", selected.label) in [line[:2] for line in window.facts._lines],
                    f"The desk or its Details lost the active ETF rule: {window.situation.spoken}, {window.facts._lines}")
            require(not window.paper_strategy.isEnabled() and window.stop_button.isVisibleTo(window) and window.frame.bar.told.play, "Active paper controls did not switch to Stop")
            window._show_setup("paper")
            require(window.paper_start_button.isHidden() and window.paper_stop_button.isVisible(), "The paper page did not switch to Stop")
            window.setup_dialog.hide()
            await asyncio.sleep(.025)
            await window._stop()
            require(not runtime.research.agent.snapshot.running and not control.current().running, "STOP left paper running")
        finally:
            await server.close()
            await worker.close()
            control.close()
            window._closing = True
            window.close()
            app.processEvents()


async def check_trades(directory: Path) -> None:
    import contextlib
    import io

    from PySide6.QtWidgets import QApplication

    from grande_alpha.cli import main as cli
    from grande_alpha.data.robinhood_activity import read_activity
    from grande_alpha.research.daily_prices import next_session
    from grande_alpha.research.trade_history import match_fifo, save_closed_lots
    from grande_alpha.ui.session_window import SessionWindow

    header = "Activity Date,Process Date,Settle Date,Instrument,Description,Trans Code,Quantity,Price,Amount\n"

    def row(day, symbol, code, quantity, price="", amount=""):
        return f'{day},{day},{day},{symbol},"{symbol}\nCUSIP: 0",{code},{quantity},"{price}","{amount}"\n'

    def export(name, *oldest_first):  # real exports are newest first and end with a disclaimer row
        path = directory / name
        path.write_text(header + "".join(oldest_first[::-1]) + '\n"","","","","","","","","","Disclaimer"\n',
                        encoding="utf-8-sig")
        return path

    path = export(
        "activity.csv",
        # A 10:1 split keeps its cost; a sale uses the net amount, not quantity times price.
        row("6/3/2024", "NVDA", "Buy", "10", "$1,000.00", "($10,000.00)"),
        row("6/10/2024", "NVDA", "SPL", "90"),
        row("6/12/2024", "NVDA", "Sell", "100", "$120.00", "$12,000.00"),
        row("7/1/2024", "FEE", "Buy", "10", "$9.00", "($90.00)"),
        row("7/2/2024", "FEE", "Sell", "10", "$10.00", "$99.90"),
        # Identical fills around a dearer one must stay in order: 10 + 20 is sold first.
        row("7/1/2024", "SAME", "Buy", "1", "$10.00", "($10.00)"),
        row("7/1/2024", "SAME", "Buy", "1", "$20.00", "($20.00)"),
        row("7/1/2024", "SAME", "Buy", "1", "$10.00", "($10.00)"),
        row("7/2/2024", "SAME", "Sell", "2", "$20.00", "$40.00"),
        # Split rows are rounded to four decimals while shares keep six.
        row("7/1/2024", "PART", "Buy", "12.345678", "$1.00", "($12.35)"),
        row("7/2/2024", "PART", "SPR", "12.3457S"),
        row("7/2/2024", "PART", "SPR", "1.2346"),
        row("7/3/2024", "PART", "Sell", "1.234567", "$10.00", "$12.35"),
        # Selling 8 of 3 recorded shares proves that every earlier sale would have used unrecorded shares.
        row("6/3/2024", "OLD", "Buy", "1", "$10.00", "($10.00)"),
        row("6/4/2024", "OLD", "Sell", "1", "$30.00", "$30.00"),
        row("8/1/2024", "OLD", "Buy", "5", "$10.00", "($50.00)"),
        row("8/2/2024", "OLD", "Sell", "2", "$20.00", "$40.00"),
        row("8/5/2024", "OLD", "Sell", "8", "$20.00", "$160.00"),
        row("9/2/2024", "OLD", "Buy", "1", "$10.00", "($10.00)"),
        row("9/3/2024", "OLD", "Sell", "1", "$12.00", "$12.00"),
        row("8/1/2024", "MOVED", "ACATI", "5"),
        row("8/2/2024", "MOVED", "Sell", "5", "$20.00", "$100.00"),
        # Robinhood corrects a fill by cancelling it and adding it again at the right price.
        row("7/1/2024", "FIXED", "Buy", "2", "$10.10", "($20.20)"),
        row("7/1/2024", "FIXED", "BCXL", "2", "$10.10", "$20.20"),
        row("7/1/2024", "FIXED", "Buy", "2", "$10.00", "($20.00)"),
        row("7/2/2024", "FIXED", "Sell", "2", "$11.00", "$22.00"),
        row("unknown", "DAMAGED", "Buy", "1", "$5.00", "($5.00)"),
        row("8/1/2024", "DAMAGED", "Buy", "1", "$10.00", "($10.00)"),
        row("8/2/2024", "DAMAGED", "Sell", "1", "$20.00", "$20.00"),
    )
    original, files = path.read_bytes(), sorted(directory.iterdir())
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        require(cli(["records", "trades", str(path), str(path), "--json"]) == 0, "Trade history command failed")
    report = json.loads(output.getvalue())
    results = {group["group"]: group["realized_pnl"] for group in report["groups"]}
    require(results == {"NVDA": "2000.00", "SAME": "10.00", "FEE": "9.90", "OLD": "2.00", "PART": "0.00", "FIXED": "2.00"},
            f"Realized results are wrong: {results}")
    require(report["totals"]["realized_pnl"] == "2023.90" and report["duplicate_rows"] == 29,
            "Overlapping exports changed the results")
    excluded = {symbol: entry["sale_days"] for symbol, entry in report["excluded"]["symbols"].items()}
    require(excluded == {"OLD": 3, "MOVED": 1, "DAMAGED": 1} and not report["complete"],
            f"Sales with an unknown cost were not excluded: {excluded}")
    require(report["open"] == [{"symbol": "SAME", "quantity": "1", "cost": "10.00"}],
            f"Remaining shares are wrong: {report['open']}")
    require(report["assumed_flat"] == ["OLD"] and len(report["problems"]) == 1, "Uncertain history was not disclosed")
    require(path.read_bytes() == original and sorted(directory.iterdir()) == files,
            "Reading trade history changed or created files")

    history = match_fifo(read_activity([path]))
    target = directory / "lots.csv"
    require(save_closed_lots(history, target) == 7, "Closed lots are missing from the export")
    saved, files = target.read_bytes(), sorted(directory.iterdir())
    rejected(lambda: save_closed_lots(history, target), (FileExistsError,))
    require(target.read_bytes() == saved and sorted(directory.iterdir()) == files, "Closed-lot export replaced or left a file")
    wrong, unclosed = directory / "wrong.csv", directory / "unclosed.csv"
    wrong.write_text("Date,Symbol\n1,2\n", encoding="utf-8")
    unclosed.write_text(header + '1/2/2024,"' + row("1/1/2024", "SPY", "Buy", "1", "$1.00", "($1.00)"), encoding="utf-8")
    for damaged in (wrong, unclosed):
        rejected(lambda path=damaged: read_activity([path]))

    def trades(*arguments, code=0):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
            require(cli(["records", "trades", *map(str, arguments)]) == code, "Trade history exit code is wrong")
        return output.getvalue()

    # A row whose text or number format changed between exports is still the same fill.
    first = export("first.csv", row("3/1/2024", "ACME", "Buy", "10", "$100.00", "($1,000.00)"),
                   row("3/4/2024", "ACME", "Sell", "10", "$110.00", "$1,100.00"))
    text, second = first.read_text(encoding="utf-8-sig"), directory / "second.csv"
    for old, new in (("\n", "\r\n"), ('"ACME\n', '"Acme Holdings\n'), ("3/1/2024", "03/01/2024"), ("1,000", "1000")):
        second.write_bytes(text.replace(old, new).encode())
        report = json.loads(trades(first, second, "--json"))
        require(report["totals"]["realized_pnl"] == "100.00" and report["duplicate_rows"] == 2 and report["complete"],
                f"A reformatted overlap changed the results: {new!r}")

    def known(*paths):
        report = json.loads(trades(*paths, "--json"))
        return {group["group"]: group["realized_pnl"] for group in report["groups"]}, report["complete"]

    def fills(symbol, *events):
        return [row(day, symbol, *event) for day, *event in events]

    # 5.00 bought and sold as 1.00 + 4.00 leaves a tiny division residue, which is neither a win nor a loss.
    even = export("even.csv", *fills("EVEN", ("1/2/2024", "Buy", "1", "$10.00", "($10.00)"), ("1/3/2024", "Sell", "1", "$12.00", "$12.00"),
                                     ("1/4/2024", "Buy", "0.010647", "$469.63", "($5.00)"), ("1/5/2024", "Sell", "0.002129", "$469.63", "$1.00"),
                                     ("1/5/2024", "Sell", "0.008518", "$469.63", "$4.00")))
    require(known(even) == ({"EVEN": "2.00"}, True), "A break-even sale of a fraction broke the report")
    # A correction posted after the older export keeps its place in the day, whichever file comes first.
    day = fills("LATE", ("3/1/2024", "Buy", "10", "$10.10", "($101.00)"), ("3/1/2024", "BCXL", "10", "$10.10", "$101.00"),
                ("3/1/2024", "Buy", "10", "$10.00", "($100.00)"), ("3/1/2024", "Buy", "10", "$12.00", "($120.00)"),
                ("3/4/2024", "Sell", "10", "$11.00", "$110.00"))
    older, newer = export("older.csv", day[0], day[3]), export("newer.csv", *day)
    require(known(older, newer) == known(newer, older) == ({"LATE": "10.00"}, True), "The order of the files changed the results")
    # Shares that arrive or leave later say nothing about an earlier sale; a spin-off's parent is flagged.
    earned = (("6/1/2022", "Buy", "10", "$10.00", "($100.00)"), ("6/2/2022", "Sell", "5", "$30.00", "$150.00"))
    moved = export("moved.csv", *fills("GIFT", *earned, ("6/1/2023", "REC", "1"), ("6/2/2023", "Sell", "6", "$10.00", "$60.00")),
                   *fills("LEFT", *earned, ("6/1/2023", "ACATO", "4"), ("6/2/2023", "Sell", "1", "$10.00", "$10.00")))
    require(known(moved) == ({"GIFT": "100.00", "LEFT": "100.00"}, False), "A later share movement hid an earlier result")
    require(known(export("spun.csv", *fills("PARENT", *earned), *fills("CHILD", ("6/1/2022", "SOFF", "1")))) == ({"PARENT": "100.00"}, False),
            "A spin-off's parent looked fully known")
    # Each file has a row the other lacks, so a repeated fill and a separate one look the same.
    second.write_text(text.replace("1,000.00", "1,000.02"), encoding="utf-8")
    # A later export repeats every earlier row in the dates they share, so a missing one is a conflict too.
    buys = [row(f"5/{day}/2024", "GONE", "Buy", "1", "$10.00", "($10.00)") for day in (1, 2, 3)]
    sale = row("5/6/2024", "GONE", "Sell", "1", "$12.00", "$12.00")
    earlier, later = export("earlier.csv", *buys[:2]), export("later.csv", buys[0], sale)
    unclear = {"ACME": (first, second), "GONE": (later, earlier)}
    require(json.loads(trades(earlier, export("whole.csv", *buys, sale), "--json"))["complete"],
            "An older export of the same dates made a full history unknown")
    require(known(earlier, later, directory / "whole.csv") == ({"GONE": "2.00"}, True), "One full export did not settle a disagreement")
    unclear["AGAIN"] = (earlier, export("again.csv", *buys[:2]), later)  # A copy of one side settles nothing.
    buy = ("Buy", "100", "$10.00", "($1,000.00)"), ("Sell", "5", "$10.00", "$50.00")
    for symbol, *event in (("CASH", "MRGS", "10S", "", "$1,500.00"), ("BLANK", "SPL", ""), ("ZERO", "ACATI", "0"),
                           ("ADDED", "SPR", "5"), ("OTHER", "BCXL", "100", "$9.00", "$900.00"), ("REMOVED", "SPR", "100S")):
        unclear[symbol] = (export(f"{symbol}.csv", row("3/1/2024", symbol, *buy[0]), row("3/2/2024", symbol, *event),
                                  row("3/3/2024", symbol, *buy[0]), row("3/4/2024", symbol, *buy[1])),)
    for symbol, paths in unclear.items():
        report = json.loads(trades(*paths, "--json"))
        require(not report["groups"] and not report["complete"] and {symbol, "GONE"} & set(report["excluded"]["symbols"])
                and symbol.replace("AGAIN", "GONE") in str(report["problems"]), f"An undecidable history was reported as known: {symbol}")
    odd = export("odd.csv", row("3/1/2024", "ODD", "", "5", "", "$9.00"))
    require("code (blank) with a share quantity is not recognised" in trades(odd, "--json"),
            "An unknown code was described as a share movement")
    # QQQ rises 2% from the buying to the selling day; a same-day trade counts as zero and an older one is left out.
    session, rows = date(2024, 1, 2), ["date,symbol,open,high,low,close"]
    for _ in range(252):
        close = 102 if session >= date(2024, 3, 4) else 100
        rows += [f"{session},{name},{price},{price},{price},{price}" for name, price in (("QQQ", close), ("TQQQ", 50), ("SQQQ", 50))]
        session = next_session(session)
    prices = directory / "prices.csv"
    prices.write_text("\n".join(rows), encoding="utf-8")
    compared = export("compared.csv", *fills("PAST", ("6/1/2022", "Buy", "1", "$10.00", "($10.00)"), ("6/2/2022", "Sell", "1", "$11.00", "$11.00")),
                      *fills("ACME", ("3/1/2024", "Buy", "10", "$100.00", "($1,000.00)"), ("3/4/2024", "Sell", "10", "$110.00", "$1,100.00")),
                      *fills("DAY", ("3/5/2024", "Buy", "1", "$50.00", "($50.00)"), ("3/5/2024", "Sell", "1", "$45.00", "$45.00")))
    for by in ("symbol", "holding"):
        totals = json.loads(trades(compared, "--prices", prices, "--by", by, "--json"))["totals"]
        require((totals["realized_pnl"], totals["qqq_pnl"], totals["difference"], totals["compared_lots"], totals["uncompared_lots"])
                == ("96.00", "20.00", "75.00", 2, 1), f"The comparison with QQQ is wrong: {totals}")
    shown = trades(compared, "--prices", prices, "--width", "2000")
    require("would have made +$20.00, a difference of +$75.00" in shown and "+$75.00*" in shown and "+$80.00*" not in shown
            and "qqq" not in trades(compared, "--json"), "The comparison with QQQ is unclear or appears without prices")
    # A redirected Windows console cannot show every character in a path.
    with contextlib.redirect_stdout(io.TextIOWrapper(io.BytesIO(), encoding="cp1252")):
        require(cli(["records", "trades", str(first), "--lots-csv", str(directory / "\u682a.csv")]) == 0,
                "A saved file was reported as a failure")
    lots = directory / "none.csv"
    require("REMOVED" in trades(*paths, "--lots-csv", lots, code=2) and not lots.exists()
            and "+$100.00" in trades(first, "--lots-csv", target, code=2) and target.read_bytes() == saved,
            "A failed closed-lot export hid the report")

    app = QApplication.instance() or QApplication([])
    window = SessionWindow(directory, auto_probe=False)
    window.status_timer.stop()
    try:
        window._show_trade_history()
        dialog = window._trades_dialog
        await dialog._task
        require("has not recorded a live trade" in dialog.status.text() and dialog.large.text() == "No trades yet"
                and not dialog.export_button.isEnabled(), "Trades does not say that there are none")
        dialog.load([wrong])
        await dialog._task
        require("missing columns" in dialog.status.text() and dialog.choose_button.isEnabled(),
                "A malformed export did not leave a usable dialog")
        dialog.load([path])
        await dialog._task
        require(dialog.table.item(dialog.table.rowCount() - 1, 2).text() == "+$2,023.90"
                and "MOVED" in dialog.notes.toPlainText(), "Trade history did not show results and exclusions")
        require("1 SAME still held, not counted" in dialog.line.text() and "not counted" in dialog.scene.accessibleName(),
                f"The result hides that shares are still held: {dialog.line.text()}")
        await dialog._load_prices(prices, directory, dialog._epoch)
        require(dialog.table.horizontalHeaderItem(3).text() == "QQQ" and dialog.compare_button.isEnabled()
                and "Compared with QQQ" in dialog.notes.toPlainText(), "Trade history did not compare the trades with QQQ")
        await dialog._load_prices(wrong, directory, dialog._epoch)
        failed = dialog._task
        with patch("grande_alpha.ui.trade_history.latest_daily", lambda _folder: (wrong, True)):
            dialog.compare_button.click()
        require(dialog.question.isVisible() and dialog.yes_button.isVisible() and app.activeModalWidget() is None
                and dialog.stop_button.isVisible() and dialog.stop_button.isEnabled(),
                "Unusable prices were not offered for replacement, or the question hid STOP")
        dialog.reject()  # Answers no and closes.
        require(dialog._task in (failed, None) and dialog.table.rowCount() and dialog.export_button.isEnabled(),
                "Closing the question downloaded prices or lost the trades")
        dialog.load(None)
        await dialog._task
        require("has not recorded a live trade" in dialog.status.text() and dialog.own_button.isEnabled(),
                "Missing live trades did not leave a usable dialog")
        dialog.reject()
    finally:
        window._closing = True
        window.close()
        app.processEvents()
