"""Tray behavior and bounded desktop shutdown for the session window."""

from __future__ import annotations

import asyncio
from typing import Any

from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from grande_alpha.execution.session_worker import EXIT_ANSWER_SECONDS
from grande_alpha.execution.situation import briefly, holdings
from grande_alpha.ui.message_window import MessageWindow, ask
from grande_alpha.ui.picture_window import bring_up

CLOSE = "Close GRANDE Alpha"


def _count(items: Any) -> int:
    return len(items) if isinstance(items, list) else 0


class SessionWindowLifecycle:
    """Handle close choices without hiding the state of the worker or broker."""

    def _ensure_tray(self) -> QSystemTrayIcon:
        if self._tray_icon is not None:
            return self._tray_icon
        tray = QSystemTrayIcon(QApplication.instance().windowIcon(), self)
        tray.setToolTip("GRANDE Alpha")
        menu = QMenu()
        restore = menu.addAction("Open")
        restore.triggered.connect(self._restore_from_tray)
        menu.addSeparator()
        stop_exit = menu.addAction("Stop and exit")
        stop_exit.triggered.connect(self._begin_stop_and_exit)
        tray.setContextMenu(menu)
        tray.activated.connect(
            lambda reason: self._restore_from_tray()
            if reason in (
                QSystemTrayIcon.ActivationReason.Trigger,
                QSystemTrayIcon.ActivationReason.DoubleClick,
            )
            else None
        )
        self._tray_icon = tray
        return tray

    def _ask_exit_action(self) -> None:
        """Say what still runs, by the same words, and ask. Only what answers can go on in the tray."""
        if (asked := next((part for part in self.findChildren(MessageWindow) if part.windowTitle() == CLOSE and part.isVisible()), None)) is not None:
            bring_up(asked)
            return
        status, told = self._status, self.situation
        held, reachable = holdings(status, self._last_worker_status, self._day), status.get("worker_reachable") is True
        live, playing = status.get("running") is True, ((status.get("research") or {}).get("paper") or {}).get("active") is True
        tray = {"Close the window only": "tray"} if (live or playing) and QSystemTrayIcon.isSystemTrayAvailable() else {}
        if live or self._busy == "start":
            words = f"Live is {'still running' if live else 'starting'}"
            line = f"{briefly(held)} stay{'s' if len(held) == 1 else ''} held. Stopping does not sell." if held else "Sent orders can still fill"
            answers = {"Stay": "cancel", **tray, "Stop and exit": "stop"}
        elif playing or self._paper_busy == "start":
            words, line = f"Play money is {'still running' if playing else 'starting'}", "Its records stay saved"
            answers = {"Stay": "cancel", **tray, "Stop and exit": "stop"}
        elif reachable or status.get("absent") is not True or self._launch_in_progress:
            words, line = (told.words, told.line) if told.trouble else ("Close GRANDE?", "Nothing trades now")
            answers = {"Close" if reachable else "Stop and exit": "stop", "Back": "cancel"}
        else:  # No worker runs. What is wrong stays so, whether this window is open or not.
            worst = told.troubles[0] if told.troubles else None
            words, line = (worst.told or worst.words, "Closing GRANDE changes nothing") if worst else ("Close GRANDE?", "Nothing runs now")
            answers = {"Close": "close", "Back": "cancel"}
        ask(self, CLOSE, words, line, tuple(answers), lambda answer: self._leave(answers.get(answer, "cancel")), night=not told.paper)

    def _leave(self, choice: str) -> None:
        if choice == "close":
            self._complete_close()
        elif choice == "tray":
            QApplication.instance().setQuitOnLastWindowClosed(False)
            tray = self._ensure_tray()
            tray.show()
            tray.showMessage("GRANDE Alpha", "Still running in the tray" if self._status.get("worker_reachable") is True else "May still trade")
            self.hide()
        elif choice == "stop":
            self._begin_stop_and_exit()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt API
        if self._closing:
            event.accept()
            return
        if not self._worker_seen and not self._launch_in_progress and self._idle(self._status):
            self.status_timer.stop()
            event.accept()
            return
        event.ignore()  # Until the answer: a question that is waited for would hold STOP up.
        self._ask_exit_action()

    def _begin_stop_and_exit(self) -> None:
        if self._closing or self._exit_in_flight:
            if self._exit_warning_box is not None:
                bring_up(self._exit_warning_box)
            return
        bring_up(self)
        self._spawn(self._shutdown_then_close())

    async def _shutdown_then_close(self) -> None:
        self._stop_requested = True
        self._status_epoch += 1
        if self._approval_dialog is not None:
            self._approval_dialog.reject()
        self._exit_in_flight = True
        saving = asyncio.gather(self._durable_stop_fallback(), return_exceptions=True)  # Beside the request, which a frozen worker never answers.
        result: dict[str, Any] = {}
        warning = ""
        try:
            self._refresh_controls()
            self._clear_banner()
            if self._launch_in_progress:  # Else what it starts would go on without a window.
                deadline = asyncio.get_running_loop().time() + 31  # Just past the launch limit.
                while self._launch_in_progress and asyncio.get_running_loop().time() < deadline:
                    await asyncio.sleep(0.05)
                if self._launch_in_progress:
                    raise RuntimeError("The local worker is still starting")
            if self._worker_seen or self._status.get("control_record") != "missing":
                # A night order gets the time to end. Without one, a worker that is silent for so long will not answer any more.
                night = (self._status.get("market") or {}).get("night") or self._status.get("night_order")
                result = await self._request("shutdown", {}, timeout_seconds=EXIT_ANSWER_SECONDS if night else 8)
                if result.get("stopped") is not True:
                    raise RuntimeError("The worker did not confirm its stop fence")
        except Exception as error:
            [saved] = await saving
            try:
                fallback = saved if isinstance(saved, dict) else await self._durable_stop_fallback()
                result = {"stopped": True, **fallback}
                warning = f"The worker did not answer ({error}). STOP is saved on this PC, but Robinhood was not checked."
            except Exception as fallback_error:
                self._stop_failed = True
                warning = f"The worker did not answer ({error}), and STOP could not be saved ({fallback_error})."

        warning = warning or self._cleanup_warning(result)
        if warning:
            # Stay in the exiting state until the operator acknowledges the warning.
            self._refresh_controls()
            self._show_exit_warning_then_close(warning, stop_confirmed=result.get("stopped") is True)
            return
        self._exit_in_flight = False
        self._refresh_controls()
        self._complete_close()

    @staticmethod
    def _cleanup_warning(result: dict[str, Any]) -> str:
        if not result:
            return ""
        open_orders = result.get("open_order_ids")
        positions = result.get("positions")
        unresolved = result.get("local_unresolved_references")
        paper_only = (
            result.get('broker_check_required') is False
            and result.get('stopped') is True and result.get('process_exiting') is True
            and all(isinstance(items, list) and not items for items in (open_orders, positions, unresolved))
        )
        parts = []
        for count, one, many in ((_count(positions), "1 holding remains", "{} holdings remain"),
                                 (_count(open_orders), "1 order is open", "{} orders are open"),
                                 (_count(unresolved), "1 order has no answer", "{} orders have no answer")):
            if count:
                parts.append(one if count == 1 else many.format(count))
        if result.get("broker_verified") is not True and not paper_only:
            parts.append("Robinhood was not checked")
        if result.get('local_records_verified') is False:
            parts.append("the records on this PC were not checked")
        return ", ".join(parts)

    def _show_exit_warning_then_close(self, message: str, *, stop_confirmed: bool = True) -> None:
        self._log("warning", f"Check Robinhood: {message}")
        unanswered = message.endswith(".")  # The engine's own words, for Details.
        box = MessageWindow(self, "Check Robinhood", "Check Robinhood" if stop_confirmed else self.situation.words,
                            "GRANDE may still trade. Check Robinhood now." if not stop_confirmed else
                            "STOP is saved, but GRANDE did not answer" if unanswered else message,
                            more=message if unanswered else "", answers=("Close GRANDE",), night=True, stop=False)
        box.finished.connect(lambda _result: self._complete_close())
        self._exit_warning_box = box
        box.show()

    def _complete_close(self) -> None:
        if self._closing:
            return
        self._closing = True
        self.status_timer.stop()
        if self._tray_icon is not None:
            self._tray_icon.hide()
        QApplication.instance().setQuitOnLastWindowClosed(True)
        self.close()
        QApplication.instance().quit()

    def _restore_from_tray(self) -> None:
        QApplication.instance().setQuitOnLastWindowClosed(True)
        bring_up(self)
