"""Streamlined desktop controls for the user-owned local session worker.

The desktop process never owns a broker or a trading controller.  It only
starts (or finds) the separate worker and sends authenticated local control
messages through :class:`LocalControlClient`.
"""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from functools import partial
from pathlib import Path
from time import monotonic
from typing import Any

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QMainWindow,
    QSystemTrayIcon,
)

from grande_alpha import __version__
from grande_alpha.broker.oauth import SIGN_IN_SECONDS
from grande_alpha.domain.clock import utc_now
from grande_alpha.execution.day_records import open_records
from grande_alpha.execution.situation import Situation, may_trade, situation
from grande_alpha.execution.worker_ipc import LocalControlClient, WorkerNotRunning
from grande_alpha.execution.worker_process import launch_worker
from grande_alpha.execution.worker_status import NeverRun, disconnected_worker_status, stop_existing_worker
from grande_alpha.ui.approval import StartApprovalDialog
from grande_alpha.ui.desk_chat import DeskChatDialog
from grande_alpha.ui.frame import PLACES, Frame
from grande_alpha.ui.home import Home
from grande_alpha.ui.message_window import MessageWindow
from grande_alpha.ui.picture_window import bring_up
from grande_alpha.ui.places import Activity, Limits, Practice, Settings
from grande_alpha.ui.recovery import Resolve, Resume, SessionRecovery
from grande_alpha.ui.session_components import limit_lines, review_text
from grande_alpha.ui.session_lifecycle import SessionWindowLifecycle
from grande_alpha.ui.session_panels import SessionPanelBuilder
from grande_alpha.ui.session_setup import SessionSetup
from grande_alpha.ui.session_status import SessionStatus
from grande_alpha.ui.setup_window import SetupPages, SetupWindow
from grande_alpha.ui.strategy_page import StrategyPage
from grande_alpha.ui.themes import (
    appearance_settings,
    apply_application_theme,
    current_theme,
    fit_screen,
    level_labels,
)
from grande_alpha.ui.watch import WatchWindow

NOTHING_RAN, STOPPED = "Nothing was running", "Stopped"  # STOP says it for a moment.
STOP_TOLD = "Sends no new orders and stops play money. Check orders already sent and your holdings in the Robinhood app."


class SessionWindow(SessionWindowLifecycle, SessionSetup, SessionStatus, SessionRecovery, SetupPages, SessionPanelBuilder, QMainWindow):
    """One guided UI for the independently running local worker.

    ``launcher`` is injectable so the desktop contract can be tested without a
    broker, subprocess, or network connection.
    """

    def __init__(
        self,
        runtime_data_dir: Path,
        *,
        launcher: Callable[..., LocalControlClient] = launch_worker,
        auto_probe: bool = True,
    ) -> None:
        super().__init__()
        self.data_dir = Path(runtime_data_dir)
        self.setup_file = self.data_dir / "session-candidate.json"  # The limits; Save writes them here.
        self._launcher = launcher
        self._client = LocalControlClient(self.data_dir)
        self._status: dict[str, Any] = {"worker_reachable": False, "control_record": "unchecked"}
        self._last_worker_status: dict[str, Any] = {}
        self._refusal_day = ""  # The trading day of the last reported refusal.
        self._logged_order = None  # The last order named in Activity.
        self._called: set[str] = set()  # The troubles of CALLS that Activity has named since they began.
        self._day: dict[str, Any] = {}  # Today's records. Without them `_unread` may say why.
        self._approved: dict[str, Any] | None = None  # The setup that a session was approved with, which need not be the one on screen.
        self._unread = ""
        self._day_check, self._day_read, self._day_in_flight = None, 0.0, False
        self._checked_at = monotonic()  # When the last check changed, for a check whose own time cannot be used.
        self._undrawn = ""  # Why the pages could not be drawn.
        self.situation: Situation = situation(self._status, now=utc_now())
        self._interrupted: dict[str, Any] = {}  # The saved session that the page Resume shows.
        self._found: list[dict] | None = None  # The orders without an answer, each with what a look at Robinhood says of it.
        self._failure = ""  # What the last action could not do, in a few words.
        self._failure_page = ""  # The page of the setup that the last message belongs to; without one it is for both.
        self._stop_failed = False
        self._stoppers = ThreadPoolExecutor(thread_name_prefix="stop")  # STOP never waits for a thread that other work holds.
        self._last_status_at: str | None = None
        self._status_epoch = 0
        self._review_result: dict[str, Any] | None = None
        self._candidate_document: dict[str, Any] | None = None
        self._candidate_ready = False
        self._candidate_told: tuple[str, str] | None = None  # Why the opened setup cannot be checked yet.
        self._busy = ""  # "connect", "read", "check", "start" or "ask" while that goes on.
        self._next_candidate: Path | None = None  # The setup that was saved or chosen beside the terms of a session.
        self._stop_in_flight = False
        self._stop_requested = False
        self._exit_in_flight = False
        self._sign_in: object = None
        self._research_busy = False
        self._paper_busy = ""  # "start" or "stop" while that goes on.
        self._status_in_flight = False
        self._worker_seen = False
        self._launch_in_progress = False
        self._closing = False
        self._tray_icon: QSystemTrayIcon | None = None
        self._approval_dialog: StartApprovalDialog | None = None
        self._candidate_editor: QDialog | None = None
        self._strategy_dialog: QDialog | None = None
        self._journal_dialog: QDialog | None = None
        self._trades_dialog: QDialog | None = None
        self._exit_warning_box: MessageWindow | None = None
        self._tasks: set[asyncio.Task] = set()

        self.setWindowTitle(f"GRANDE Alpha {__version__}")
        self.setMinimumSize(390, 420)
        fit_screen(self, 1280, 800)
        self._build_ui()
        self._refresh_controls()
        if (limits := self._last_limits()).is_file():
            self._load_candidate(limits)

        self.status_timer = QTimer(self)
        self.status_timer.setInterval(2500)
        self.status_timer.timeout.connect(self._schedule_status)
        self.status_timer.start()
        QTimer.singleShot(1_100, self, self._show_situation)  # An engine that has not answered for a second may trade: show its STOP.
        if auto_probe:
            QTimer.singleShot(0, self._schedule_status)

    def _last_limits(self) -> Path:
        """The file that was checked last, unless Save wrote newer limits after its approval. It can have any name."""
        with suppress(OSError, sqlite3.Error, TypeError), open_records(self.data_dir) as db:
            checked, approval = map(Path, db.execute("SELECT candidate_path, authorization_path FROM worker_control").fetchone())
            if checked.is_file() and not (self.setup_file.is_file() and self.setup_file.stat().st_mtime > approval.stat().st_mtime):
                return checked
        return self.setup_file

    # ---------- UI construction ----------
    def _build_ui(self) -> None:
        self.frame = Frame(self, open_details=self._show_details)
        self.setCentralWidget(self.frame)
        self._does = does = {name: partial(self.frame.show_page, name) for name in PLACES} | {
            "stop": lambda: self._spawn(self._stop()), "resume": self._open_resume, "resolve": self._open_resolve,
            "pause": lambda: self._spawn(self._clear_pause()), "look": self._look, "play": self._play, "compare": self._show_strategy_comparison,
            "strategy": self._open_strategy, "play strategy": self.open_practice_strategy,
            "set up": lambda: self._show_setup("paper"), "live setup": lambda: self._show_setup("broker"), "edit limits": lambda: self._edit_candidate(new=False),
            "results": self._show_trade_history, "journal": self._show_paper_journal, "details": self._show_details, "log": self._show_log,
            "watch": lambda: self._open(self.watch_window, 460, 640),
            "chat": self._show_chat, "theme": self._toggle_theme, "connect": lambda: self._spawn(self._connect()), "about": self._show_about, "exit": self.close,
            "go on": lambda: self._spawn(self._resume()), "look up": lambda: self._spawn(self._look_up()), "settle": lambda *order: self._spawn(self._settle(*order))}
        self.home, self.today, self.practice, self.limits = Home(does, self._show_details), Activity(does), Practice(does), Limits(does)
        self.settings, self.resume_page, self.resolve_page = Settings(does), Resume(does), Resolve(does)
        self.strategy_page, self.play_strategy_page = StrategyPage(self, "f"), StrategyPage(self, "paper")
        for name, page in zip((*PLACES, "resume", "resolve", "strategy", "play strategy"), (
                self.home, self.today, self.practice, self.limits, self.settings, self.resume_page, self.resolve_page, self.strategy_page, self.play_strategy_page), strict=True):
            self.frame.add(name, page)
        self.stop_button = self.frame.bar.stop
        self.stop_button.setToolTip(STOP_TOLD)
        self.stop_button.clicked.connect(does["stop"])
        keys = {"Ctrl+Shift+S": does["stop"], "Ctrl+Q": self.close, "F5": self._look, "F10": self.frame.open_pane, "Esc": self.frame.go_back,
                **{f"Ctrl+{key}": does[name] for key, name in zip("1234,", PLACES, strict=True)}}
        for key, action in keys.items():  # STOP has its keys on every page, with a bar or without one.
            entry = QAction(self, shortcut=key)
            entry.triggered.connect(lambda _checked=False, action=action: action())
            self.addAction(entry)
        self.frame.show_page("home")
        self.frame.dress()
        self.details_dialog, self.watch_window = self._build_details(), WatchWindow(self)
        self._log("info", "Nothing runs yet.")

        self._setup_forms: list[QFormLayout] = []
        self.flow_panel = self._build_flow_panel()
        self.paper_panel = self._build_paper_panel()
        self.setup_dialog = SetupWindow(self)
        self.setup_banner = self.setup_dialog.banner
        self.setup_dialog.installEventFilter(self)
        self._reflow_setup(self.setup_dialog.width())
        self._chat_dialog = DeskChatDialog(self)
        self._play_row = self.paper_strategy  # For whom the page Strategy of the play money chooses.
        self._update_paper_options()
        self.frame.setFocus()  # No button is chosen before the owner chooses one.

    def _show_setup(self, section: str = "paper") -> None:
        self.setup_dialog.tabs.setCurrentIndex({"paper": 0, "broker": 1}[section])
        self._open(self.setup_dialog, 560, 740)

    def _show_details(self) -> None:
        self._open(self.details_dialog, 620, 780)
        self.details_dialog.setFocus()  # Qt would go to STOP.

    def _show_log(self) -> None:
        self._show_details()
        if self.log_button.text() == "Log":
            self.log_button.click()

    def _show_chat(self) -> None:
        self._open(self._chat_dialog, 540, 640)

    def _open(self, dialog: QDialog, width: int, height: int) -> None:
        """Beside the window, never modal: STOP must stay within reach."""
        if not dialog.isVisible():
            fit_screen(dialog, width, height)
        bring_up(dialog)

    def _reflow_setup(self, width: int) -> None:
        for form in self._setup_forms:
            form.setRowWrapPolicy(
                QFormLayout.RowWrapPolicy.WrapAllRows if width < 480
                else QFormLayout.RowWrapPolicy.WrapLongRows
            )
            level_labels(form, beside=width >= 480)

    def eventFilter(self, watched, event):  # noqa: N802 - Qt API
        if watched is getattr(self, "setup_dialog", None) and event.type() == QEvent.Type.Resize:
            self._reflow_setup(event.size().width())
        return super().eventFilter(watched, event)

    def _toggle_theme(self) -> None:
        theme = "dark" if current_theme() == "light" else "light"
        apply_application_theme(theme)
        appearance_settings().setValue("theme", theme)
        self.frame.dress()
        self.chart.apply_theme()
        self._show_activity()
        self._show_situation()

    def _show_about(self) -> None:
        about = MessageWindow(self, "About", "GRANDE Alpha", f"Version {__version__}",
                              note="It runs on this PC and belongs to you.\nIt promises no profit, no fill and no uptime.", night=True)
        about.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        about.show()  # Not modal: STOP must stay within reach.

    def _show(self, name: str, make: Callable[[SessionWindow], QDialog]) -> None:
        """Open a window that is built when it is first needed. Not modal: STOP must stay within reach."""
        if getattr(self, name) is None:
            setattr(self, name, make(self))
        bring_up(getattr(self, name))

    def _show_paper_journal(self) -> None:
        from grande_alpha.ui.paper_journal import PaperJournalDialog

        self._show("_journal_dialog", PaperJournalDialog)

    def _show_trade_history(self) -> None:
        from grande_alpha.ui.trade_history import TradeHistoryDialog

        self._show("_trades_dialog", TradeHistoryDialog)

    def _show_strategy_comparison(self) -> None:
        from grande_alpha.ui.strategy_comparison import StrategyComparisonDialog

        self._show("_strategy_dialog", StrategyComparisonDialog)

    # ---------- Worker controls ----------
    def _look(self) -> None:
        """Look at the engine and at the records of today again."""
        self._day_check = None
        self._schedule_status()

    def _play(self) -> None:
        """Start the play money as it is set up, or show what it lacks."""
        if self._can_start_paper():
            self._spawn(self._start_paper())
        else:
            self._show_setup("paper")

    def _spawn(self, coroutine) -> asyncio.Task:
        task = asyncio.create_task(coroutine)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def _request(
        self, operation: str, payload: dict[str, Any], *, timeout_seconds: float = 10
    ) -> dict[str, Any]:
        call = partial(self._client.request, operation, payload, timeout_seconds=timeout_seconds)
        return await asyncio.get_running_loop().run_in_executor(self._stoppers if operation in {"stop", "shutdown"} else None, call)

    async def _launch(self, *, recover: bool = False) -> None:
        """Start the worker, or find the one that runs. With `recover` it goes on with the saved session."""
        self._launch_in_progress = True
        self._refresh_controls()
        try:
            self._client = await asyncio.to_thread(self._launcher, self.data_dir, recover_existing=recover)
        finally:
            self._launch_in_progress = False
            self._refresh_controls()
        self._worker_seen = True

    def _write_durable_stop_fence(self) -> dict[str, Any]:
        """Emergency local fence used only when the authenticated IPC is unavailable."""
        return stop_existing_worker(self.data_dir)

    async def _durable_stop_fallback(self) -> dict[str, Any]:
        return await asyncio.get_running_loop().run_in_executor(self._stoppers, self._write_durable_stop_fence)

    async def _connect(self) -> None:
        if (self._resume_approval() or self._busy not in ("", "connect") or self._launch_in_progress or self._paper_busy
                or self._stop_in_flight or self._exit_in_flight or not self._can_connect()):
            return
        turn = self._sign_in = object()  # A newer one, after the page of this one was closed, takes over.
        self._set_busy("connect")
        self._clear_banner()
        self._log("info", "Starting or finding the local worker…")
        try:
            await self._launch()
            result = await self._request("connect", {"authenticate": True}, timeout_seconds=SIGN_IN_SECONDS)
            if turn is not self._sign_in:
                return
            self._busy = "read"
            accounts = result.get("accounts") or []
            agentic = [item.get("masked", "") for item in accounts if item.get("agentic_allowed") is True]
            self.setup_dialog.accounts = agentic
            self.connect_detail.setText(
                "Agentic account available: " + ", ".join(filter(None, agentic))
                if agentic
                else "Connected, but no Agentic-enabled account was reported."
            )
            self._log("success", self.connect_detail.text())
            await self._refresh_status(show_errors=True)
        except Exception as error:
            if turn is self._sign_in:
                self._show_error(f"Connection did not complete: {error}", "Could not connect")
        finally:
            if turn is self._sign_in:
                self._set_busy("")

    async def _review(self) -> None:
        """Let Robinhood check the setup, then ask for the approval of exactly what was checked."""
        if self._resume_approval() or self._busy or not self._can_review():
            return
        self._stop_requested = False  # An earlier STOP does not block a later approval; one from now on does.
        self._set_busy("check")
        self._status_epoch += 1
        self._clear_banner()
        payload = {
            "candidate_path": str(Path(self.candidate_edit.text().strip()).resolve()),
            "authorization_path": str(Path(self.authorization_edit.text().strip()).resolve()),
            "earnings_database": str(Path(self.earnings_edit.text().strip()).resolve()),
            "poll_seconds": self.poll_seconds.value(),
        }
        try:
            result = await self._request("review", payload, timeout_seconds=300)
            self._worker_seen = True
            self._status_epoch += 1
            self._review_result = result
            self._render_review(result)
            self._log("success", "Exact account, symbols, window, and limits reviewed. No order was sent.")
            await self._refresh_status(show_errors=True)
        except Exception as error:
            self._invalidate_review("Review failed")
            self._show_error(f"Robinhood did not confirm this setup, nothing started: {error}", "Check failed, nothing started")
        finally:
            self._set_busy("")
        self._prompt_start()

    def _render_review(self, review: dict[str, Any]) -> None:
        self._tell_terms(review_text(review), "Checked, not approved yet:")
        self._refresh_controls()

    def _tell_terms(self, terms: str, told: str) -> None:
        """The complete reviewed terms, on the page only while there are some."""
        self.start_summary.setText(told)
        self.start_summary.setVisible(bool(told))
        if terms != self.review_summary.toPlainText():  # Setting the same text again would scroll it to its top.
            self.review_summary.setPlainText(terms)
        self.review_summary.setVisible(bool(terms))

    def _tell_approved(self, told: str) -> None:
        """The terms of a running session stay. A window that was opened later knows its limits from the records of the day."""
        self._tell_terms(self.review_summary.toPlainText() or "\n".join(limit_lines(self._day.get("limits") or {})), told)

    def _resume_approval(self) -> bool:
        """An open approval comes first: it names the terms that were checked."""
        if self._approval_dialog is None:
            return False
        bring_up(self._approval_dialog)
        return True

    def _prompt_start(self) -> None:
        if (not self._review_result or self._stop_requested or self._approval_dialog is not None or not self._can_review()
                or self._busy or self._stop_in_flight or self._exit_in_flight or self._paper_busy):
            return
        limits = self._review_result.get("limits") or {}
        note = self.night_note(self._review_result.get("allowed_symbols") or (), limits.get("max_order_usd")) if self._review_result.get("night") else ""
        dialog = StartApprovalDialog(self, self._review_result, note)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self._approval_dialog = dialog
        dialog.accepted.connect(
            lambda: self._spawn(self._authorize_and_start(dialog.authorization))
        )
        dialog.finished.connect(
            lambda _result: setattr(
                self, "_approval_dialog", None
            ) if self._approval_dialog is dialog else None
        )
        dialog.show()

    async def _authorize_and_start(self, phrase: str) -> None:
        if self._stop_in_flight or self._stop_requested or self._exit_in_flight:
            return  # STOP says so itself.
        if (self._busy or not self._review_result or self._status.get("worker_reachable") is not True
                or self._status.get("connected") is not True):
            self._show_error("Something changed while the approval was open. Nothing was approved.", "Nothing approved, check again")
            return
        scope = self._review_result.get("scope_digest")
        if not isinstance(scope, str) or phrase != f"AUTHORIZE {scope}":
            self._show_error("The exact approval phrase did not match. Nothing was authorized.", "Word differs, nothing approved")
            return
        self._set_busy("start")
        self._clear_banner()
        try:
            # The dialog said so whenever an earlier approval would be withdrawn.
            withdraw = self._review_result.get("replaces_approval") is True
            await self._request("authorize", {"phrase": phrase, "withdraw_earlier": withdraw})
            if self._stop_requested:
                self._log("warning", "Start was cancelled because Stop was pressed.")
                return
            result = await self._request("start", {
                "scope_digest": scope,
                "expected_generation": self._review_result["generation"],
            })
            if self._stop_requested:
                # Stop may race the tiny interval between the local check and
                # pipe delivery. Reapply it after Start returns so Stop wins.
                result = await self._request("stop", {}, timeout_seconds=8)
                self._apply_status(result)
                self._log("warning", "STOP was pressed while the session started, so it was stopped again.")
                return
            self._worker_seen, self._stop_failed = True, False
            self._apply_status(result)
            self._log("success", "Session started. GRANDE trades only within the terms you approved.")
        except Exception as error:
            while self._status_in_flight:
                await asyncio.sleep(.05)
            await self._refresh_status(show_errors=False)  # It may have started all the same.
            if self._status.get("worker_reachable") is not True:
                self._show_error(f"GRANDE did not confirm the start: {error}", "No answer to the start")
            elif self._status.get("running") is not True:
                self._show_error(f"Session did not start: {error}", "Live did not start")
        finally:
            self._set_busy("")

    def _starting(self) -> bool:
        """Whether something may begin that has to see a STOP. After a sign-in nothing does by itself."""
        return self._busy in ("check", "start") or self._paper_busy

    def _at_rest(self) -> int | None:
        """The number of the next change to the control records, if by the last look nothing ran and nothing was about to."""
        status = self._status
        number = 0 if status.get("control_record") == "missing" else status.get("generation")
        ran = status.get("running") is not False if status.get("worker_reachable") is True else not self._idle(status)
        if ran or self._starting() or (status.get("research") or {}).get("running") is True or type(number) is not int:
            return None
        return number + 1

    async def _stop(self) -> None:
        if self._stop_in_flight:  # Pressed again: it is sent again, and the first one goes on to tell how it ends.
            with suppress(Exception):
                await self._request("stop", {}, timeout_seconds=8)
            return
        rest = self._at_rest()
        self._stop_requested = True
        self._status_epoch += 1
        if self._approval_dialog is not None:
            self._approval_dialog.reject()
        self._stop_in_flight = True
        asked = self._spawn(self._request("stop", {}, timeout_seconds=8))  # First. Nothing that is drawn may hold it up.
        clear, answer = False, ""  # Whether STOP leaves no question open, and what it says where the bar would not show it.
        saved = 0  # The number of the stop that is saved beside a request without an answer.
        try:
            self._refresh_controls()
            self._clear_banner()
            if not (await asyncio.wait({asked}, timeout=.5))[0]:  # A frozen worker finds the stop on disk when it wakes.
                with suppress(Exception):
                    saved = (await self._durable_stop_fallback())["generation"]
                    rest = rest and rest + 1
            result = await asked
            self._worker_seen, self._stop_failed = True, False
            self._apply_status(result)
            clear, answer = True, NOTHING_RAN if max(result.get("generation") or 0, saved) == rest else STOPPED if self._busy == "connect" else ""
            if answer != NOTHING_RAN:
                self._log(*(("info", "Local worker stopped. Saved paper records remain available.") if self._paper_only_worker() else (
                    "warning", "Trading stopped. GRANDE sends no new orders. Check open orders and holdings in the Robinhood app.")))
        except Exception as error:
            try:
                fallback = await self._durable_stop_fallback()
                self._stop_failed = False
                if clear := isinstance(error, WorkerNotRunning):  # No worker is there that could still send an order.
                    answer = NOTHING_RAN if fallback.get("generation") == rest else "" if self._starting() else STOPPED
                    fallback = await asyncio.get_running_loop().run_in_executor(self._stoppers, partial(disconnected_worker_status, self.data_dir, absent=True))
                self._apply_disconnected_status(fallback)
                if answer != NOTHING_RAN:
                    self._log(
                        "warning",
                        "The background worker did not answer. The stop is saved, so it sends no new orders; check orders and "
                        "holdings in the Robinhood app.",
                    )
            except Exception as fallback_error:
                clear = isinstance(fallback_error, NeverRun) and not may_trade(self._status, self._last_worker_status)
                answer, self._stop_failed = NOTHING_RAN if clear else "", not clear
                if not clear:
                    self._show_error(
                        f"The stop could be neither confirmed ({error}) nor saved ({fallback_error}). "
                        "Stop your orders in the Robinhood app now."
                    )
        finally:
            self._stop_in_flight = False
            if self._busy == "connect" and not self._launch_in_progress:
                self._sign_in, self._busy = None, ""  # The sign-in may still end; nothing here waits for it any longer.
            if clear and not self._starting():
                self._stop_requested = False
            if answer:
                self._failure = answer
                QTimer.singleShot(10_000, self, partial(self._forget, answer))
            if answer == NOTHING_RAN:
                self._log("info", "STOP was pressed while nothing was running.")
            self._refresh_controls()

    def _say(self, answer: str) -> None:
        """Tell for a moment what was just done."""
        self._failure = answer
        QTimer.singleShot(10_000, self, partial(self._forget, answer))
        self._refresh_controls()

    def _forget(self, answer: str) -> None:
        if self._failure == answer:
            self._failure = ""
            self._refresh_controls()

    async def _toggle_research(self) -> None:
        if self._research_busy or self._exit_in_flight:
            return
        research = self._status.get("research")
        enabled = isinstance(research, dict) and research.get("enabled") is True
        operation = "research_disable" if enabled else "research_enable"
        self._status_epoch += 1
        self._research_busy = True
        self._refresh_controls()
        self._clear_banner()
        try:
            result = await self._request(operation, {}, timeout_seconds=30)
            self._status_epoch += 1
            self._status["research"] = result
            self._render_research_status(result)
            self._log(
                "info",
                "Research MCP disabled."
                if operation == "research_disable"
                else "Research MCP enabled with no order tools.",
            )
            await self._refresh_status(show_errors=False)
        except Exception as error:
            self._show_error(f"Research MCP could not be changed: {error}")
        finally:
            self._research_busy = False
            self._refresh_controls()

    async def _start_paper(self) -> None:
        if self._resume_approval() or not self._can_start_paper():
            return
        self._stop_requested = False
        self._status_epoch += 1
        initial_cash = self.paper_initial_cash.text().strip()
        trade_cash = self.paper_trade_cash.text().strip()
        if "," in initial_cash + trade_cash:
            self._show_error("Write both amounts without a comma, for example 1000 or 2.50.", "Write it without a comma")
            return
        rule = self.paper_strategy.profile
        payload = {
            "source": self.paper_source.currentData(), "initial_cash": initial_cash, "trade_cash": trade_cash,
            "loop_demo": self.paper_loop_demo.isChecked(), "news_enabled": self.paper_news.isChecked(),
            "social_enabled": self.paper_social.isChecked(), "local_ai_enabled": self.paper_local_ai.isChecked(),
            "local_ai_model": self.paper_ai_model.text().strip() if self.paper_local_ai.isChecked() else "",
        } | ({"strategy": rule.as_dict()} if rule else {})
        self._paper_busy = "start"
        self._clear_banner()
        self._refresh_controls()
        try:
            if self._status.get("worker_reachable") is not True:
                await self._launch()
            if self._stop_requested or self._exit_in_flight:
                return
            result = await self._request("research_paper_start", payload, timeout_seconds=10)
            if self._stop_requested or self._exit_in_flight:
                await self._request("stop", {}, timeout_seconds=8)
                await self._refresh_status(show_errors=False)
                return
            self._stop_failed = False  # That was before this run.
            self._status_epoch += 1
            self._status["research"] = result
            self._render_research_status(result)
            self.setup_dialog.hide()
            self._log("info", "Play money started. It sends no orders.")
            await self._refresh_status(show_errors=False)
        except Exception as error:
            self._show_error(f"Play money could not start: {error}", "Play money did not start")
        finally:
            self._paper_busy = ""
            self._refresh_controls()

    async def _stop_paper(self) -> None:
        if self._paper_busy or self._exit_in_flight:
            return
        self._paper_busy = "stop"
        self._status_epoch += 1
        self._clear_banner()
        self._refresh_controls()
        try:
            result = await self._request("research_paper_stop", {}, timeout_seconds=10)
            self._status_epoch += 1
            self._status["research"] = result
            self._render_research_status(result)
            self._log("info", "Play money stopped. Its trades and holdings stay saved.")
            await self._refresh_status(show_errors=False)
        except Exception as error:
            self._show_error(f"Play money could not stop: {error}", "Play money did not stop")
        finally:
            self._paper_busy = ""
            self._refresh_controls()

    # ---------- State and messaging ----------
    def _invalidate_review(self, reason: str, phrase: str = "Nothing approved, check again") -> None:
        if self._approval_dialog is not None:
            self._approval_dialog.reject()
            self._failure = phrase
        if self._review_result is not None:
            self._log("info", f"Previous review cleared: {reason.lower()}.")
        elif may_trade(self._status, self._last_worker_status):  # These terms are approved, and a session may still trade under them.
            self._tell_approved("It may still trade under the terms you approved.")
            return
        self._review_result = None
        self._tell_terms("", "")
