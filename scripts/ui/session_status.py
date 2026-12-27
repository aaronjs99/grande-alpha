"""Worker-state projection, control availability, and desktop activity display."""

from __future__ import annotations

import asyncio
import re
from datetime import UTC, datetime, timedelta
from html import escape
from pathlib import Path
from typing import Any

from grande_alpha.execution.equity_execution import CASH_FUND_YIELD
from grande_alpha.execution.worker_ipc import WorkerNotRunning
from grande_alpha.execution.worker_status import disconnected_worker_status, leftover_text, outdated_worker
from grande_alpha.ui.research_desk import money
from grande_alpha.ui.session_components import display_value
from grande_alpha.ui.session_panels import SIGN_IN_PROMPT
from grande_alpha.ui.themes import color

LOG_COLORS = {"success": "#127350", "warning": "#825a12", "error": "#a83f57"}


class SessionStatus:
    def _paper_only_worker(self) -> bool:
        return (
            self._status.get('worker_reachable') is True and self._status.get('connected') is False
            and self._status.get('running') is False
            and self._status.get('broker_context_seen') is False
            and not any(self._status.get(key) for key in ('account', 'scope_digest', 'last_cycle', 'last_data_at'))
        )

    @staticmethod
    def _session_end(status: dict[str, Any]) -> str:
        """Why the last live session ended without Stop; empty for any other state."""
        if status.get("phase") not in {"Error", "Recovery blocked"} or not status.get("error"):
            return ""
        return (f"Trading ended by itself. {status['error']}. Any holdings and open orders stay at the broker and are "
                "no longer managed; check them there.")

    @staticmethod
    def _refused_order(status: dict[str, Any]) -> str:
        """The due orders that Robinhood refused in the last check. The session goes on, so it would look healthy."""
        cycle = status.get("last_cycle")
        if status.get("running") is not True or not isinstance(cycle, dict) or cycle.get("status") != "RISK_BLOCKED":
            return ""
        return "; ".join(str(reason) for reason in cycle.get("reasons") or () if ": The broker" in str(reason))

    def _schedule_status(self) -> None:
        if self._status_in_flight or self._closing:
            return
        self._spawn(self._refresh_status(show_errors=False))

    async def _refresh_status(self, *, show_errors: bool) -> None:
        if self._status_in_flight:
            return
        self._status_in_flight = True
        epoch = self._status_epoch
        self._refresh_controls()
        try:
            status = await self._request("status", {}, timeout_seconds=3)
            if epoch != self._status_epoch:
                return
            self._worker_seen = True
            self._apply_status(status)
        except Exception as error:
            if epoch != self._status_epoch:
                return
            status = await asyncio.to_thread(disconnected_worker_status, self.data_dir, absent=isinstance(error, WorkerNotRunning))
            if epoch != self._status_epoch:
                return
            self._apply_disconnected_status(status)
            if show_errors:
                self._show_error(f"Worker status is unavailable: {error}")
        finally:
            self._status_in_flight = False
            self._refresh_controls()

    def _idle(self, status: dict[str, Any]) -> bool:
        """Whether nothing can be running or open, which is calm. After a STOP, only a worker's answer is."""
        return status.get("control_record") == "missing" or status.get("idle") is True and not self._stop_requested

    def _apply_disconnected_status(self, status: dict[str, Any]) -> None:
        was_reachable = self._status.get("worker_reachable") is True
        self._status_epoch += 1
        self._status = status
        self._invalidate_review("Worker status is unverified; review again after reconnecting")
        self.worker_card.value.setText("OFFLINE")
        phase = str(status["phase"])
        self.session_card.value.setText("Unknown" if phase.startswith("Unknown") else phase)
        self.session_card.value.setToolTip(phase)
        self.session_card.value.setAccessibleDescription(phase)
        self.account_card.value.setText("Unverified")
        self.coverage_card.value.setText("Unverified")
        self.coverage_card.setToolTip("The worker is unreachable; previous data coverage may be stale.")
        age = self._age_text(self._last_status_at)
        previous = f"Last worker response {age}. " if age is not None else ""
        guidance = previous + status["guidance"]
        first_run = self._last_status_at is None and self._idle(status) and not status.get("held")
        self._set_status_notice("○ Not started yet · open session setup to begin" if first_run else "Worker unavailable · " + (
            "an order is unresolved" if status.get("order_unresolved") is True else
            "a holding is not managed" if status.get("held") else
            "trading unverified" if status.get("local_stop_recorded") is not True else "local stop saved"
        ), attention=not first_run)
        self.status_notice.setToolTip(guidance)
        self.recovery_detail.setText(guidance)
        self.connect_detail.setText(status["guidance"])
        self._render_research_status(None)
        self._update_monitor(self._last_worker_status, str(self._last_worker_status.get("phase", "")))
        self.monitor_summary.setText(previous + status["guidance"])
        self.monitor_cycle.setText("Last reported: " + self.monitor_cycle.text())
        self.monitor_cycle_time.setText("Unverified — " + told if (told := self.monitor_cycle_time.text()) else "")
        self.monitor_data.setText("Last reported: " + self.monitor_data.text())
        self._show_live(status.get("local_stop_recorded") is not True and (  # A new window knows it only from the records.
            self._last_worker_status.get("running") is True or status.get("recorded_running") is True))
        self._apply_responsive_layout(self.width())
        if was_reachable:
            self._log("warning", "Worker is unreachable; trading and broker state are unverified.")
        self._refresh_controls()

    def _set_status_notice(self, text: str, *, attention: bool = False) -> None:
        self.status_notice.setText(text)
        if self.status_notice.property("attention") != attention:
            self.status_notice.setProperty("attention", attention)
            self.status_notice.style().unpolish(self.status_notice)
            self.status_notice.style().polish(self.status_notice)

    def _apply_status(self, status: dict[str, Any]) -> None:
        current_generation = self._status.get("generation")
        incoming_generation = status.get("generation")
        if (type(current_generation) is int and type(incoming_generation) is int
                and incoming_generation < current_generation):
            raise RuntimeError("Worker response predates the current local control record; refresh status")
        was_offline = self._status.get("worker_reachable") is False and self._last_status_at is not None
        was_running = self._status.get("running") is True
        previous_phase = self._status.get("phase")
        previous_error = self._status.get("error")
        self._status_epoch += 1
        self._status = {**status, "worker_reachable": True, "status_source": "worker"}
        self._last_worker_status = dict(status)
        self._last_status_at = datetime.now(UTC).isoformat()
        self.status_notice.setToolTip("Worker status received just now. Broker confirmations remain authoritative.")
        self.recovery_detail.setText(
            "Worker status received just now. No broker session configured."
            if self._paper_only_worker() else
            "Worker status received just now. Verify orders and holdings with the broker."
        )
        running = status.get("running") is True
        if self._review_result is not None:
            same_scope = self._review_result.get("scope_digest") == status.get("scope_digest")
            if running and same_scope:
                self._review_result = None  # This start used it up; its terms stay on screen while the session runs.
                if self._approval_dialog is not None:
                    self._approval_dialog.reject()
            elif not same_scope or self._review_result.get("generation") != incoming_generation:
                self._invalidate_review("Worker scope or control generation changed; review again")
        if running:
            self.start_summary.setText("A session is running under the terms you approved. STOP blocks new orders.")
        elif was_running:
            self._invalidate_review("Session ended")
        connected = status.get("connected") is True
        phase = str(status.get("phase") or ("Running" if running else "Stopped"))
        self.worker_card.value.setText("RUNNING" if running else "READY")
        self.session_card.value.setText(phase)
        self.session_card.value.setToolTip(phase)
        self.session_card.value.setAccessibleDescription(phase)
        account = status.get("account_masked") or ""
        if account:
            self.account_card.value.setText(str(account))
        elif connected:
            self.account_card.value.setText("Connected")
        else:
            self.account_card.value.setText("Not connected")
        if connected:
            self.connect_detail.setText(f"Connected to Robinhood{f' account {account}' if account else ''}.")
        else:
            self.connect_detail.setText("Not connected to Robinhood.")
        error = str(status.get("error") or "")
        self._render_research_status(status.get("research"))
        if outdated := outdated_worker(status):
            self._set_status_notice(f"{self.status_notice.text()} · earlier version", attention=True)
            self.status_notice.setToolTip(outdated)
            if not self.banner.text():
                self._show_error(outdated)
        coverage = status.get("data_coverage")
        if isinstance(coverage, dict) and coverage:
            market = "market ready" if coverage.get("market_history_ready") is True else "market warming"
            events = coverage.get("stock_events", 0)
            missing = coverage.get("missing")
            missing_count = len(missing) if isinstance(missing, list) else 0
            self.coverage_card.value.setText(
                f"{market} · {events} events · {missing_count} missing"
            )
            self.coverage_card.setToolTip(display_value(coverage))
        else:
            self.coverage_card.value.setText("Awaiting first cycle")
            self.coverage_card.setToolTip("The worker has not reported a completed data snapshot.")
        self._update_monitor(status, phase)
        self._show_live(running)
        if running != was_running or was_offline:
            self._apply_responsive_layout(self.width())
        if was_offline:
            self._log("info", "Worker status is available again. Review the session before another Start.")
        order = (status.get("last_cycle") or {}).get("order")
        if order and order != self._logged_order:
            sent = datetime.fromisoformat(order["at"]).astimezone().strftime("%b %d at %I:%M %p")
            self._log("info", f"Order sent on {sent}: {order['text']}. Check the fill in the Robinhood app.")
        self._logged_order = order
        if phase != previous_phase and previous_phase is not None:  # After the order: it went out before a stop.
            self._log("info", f"Status: {phase}")
        if error and error != previous_error:
            self._show_error(self._session_end(status) or f"Worker reported: {error}")
        refused = self._refused_order(status)
        day = str(status["last_cycle"].get("at"))[:10] if refused else ""
        if refused and day != self._refusal_day:  # Once a trading day; the amber notice stays.
            self._log("warning", f"Robinhood refused an order that is due. {refused}. GRANDE asks again at every check; "
                                 "if this lasts, look at the account in the Robinhood app.")
        self._refusal_day = day or (self._refusal_day if running else "")
        self._refresh_controls()

    def _show_live(self, live: bool) -> None:
        self.desk.show_live(*((self.monitor_cycle.text(), "\n\n".join(filter(None, (
            self.monitor_cycle_time.text(), self.monitor_data.text(), self.monitor_summary.text())))) if live else ()))

    def _update_monitor(self, status: dict[str, Any], phase: str) -> None:
        running = status.get("running") is True
        cycle = status.get("last_cycle")
        spare = cycle.get("spare_cash") if isinstance(cycle, dict) else None
        self.monitor_idle.setText(
            f"When GRANDE last read the account, about ${spare:,.0f} of the cash was more than the session's limits let it "
            "use at one time. Robinhood pays no interest on it without Gold; in SGOV it would earn about "
            f"${spare * CASH_FUND_YIELD:,.0f} a year at the 4 % of December 2026. See Idle money in the user guide, and buy "
            "it only while no session runs."
            if isinstance(spare, (int, float)) and spare * CASH_FUND_YIELD >= 1 else "")
        self.monitor_idle.setVisible(bool(self.monitor_idle.text()))
        if self._paper_only_worker():
            self.monitor_summary.setText("No broker session configured. Paper sessions appear on the Agent desk and in Paper journal.")
            self.monitor_cycle.setText("No broker strategy requested")
            self.monitor_cycle_time.setText("")
            self.monitor_data.setText("Broker market data not requested")
            return
        if not running:
            self.monitor_summary.setText(" ".join(filter(None, (self._session_end(status), leftover_text(status))))
                                         or ("No session is running. This was its last check." if isinstance(cycle, dict) and cycle
                                             else "Start a session to monitor it here."))
        elif phase == "Waiting for market":
            self.monitor_summary.setText(
                "The market is closed. GRANDE stays ready, but reads no prices and sends no orders until it opens."
            )
        else:
            self.monitor_summary.setText(
                "GRANDE compares new prices with the rules and limits you approved. STOP prevents new orders."
            )

        if isinstance(cycle, dict) and isinstance(cycle.get("status"), str):
            labels = {
                "NO_TICKET": "Nothing to buy or sell",
                "THESIS_NOT_VALID": "Entry skipped — research condition not met",
                "BELOW_MINIMUM": "No order — below the minimum size",
                "RISK_BLOCKED": "Risk controls blocked an order",
                "RESPONSE_RECORDED": "Broker response recorded",
                "WAITING_ON_ORDER": "Waiting for an open order to finish",
                "WAITING_ON_POSITION": "Waiting for a fill to appear in holdings",
                "WAITING_ON_DATA": "Waiting for newer market data",
                "HOLDING_WITHOUT_DATA": "Market data missing — holding, no new entries",
                "READ_UNAVAILABLE": "Broker read failed — will retry",
                "BUSY": "A strategy check is already in progress",
            }
            label = labels.get(cycle["status"], "Strategy check completed")
            if cycle["status"] in {"NO_TICKET", "HOLDING_WITHOUT_DATA"} and (
                    status.get("data_coverage") or {}).get("collecting_prices") is True:
                label = "Collecting 30 minutes of QQQ prices; no TQQQ or SQQQ is bought before that"
            self.monitor_cycle.setText(label)
            cycle_time = self._age_text(cycle.get("at"))
            reasons = "; ".join(str(reason) for reason in cycle.get("reasons") or ())
            # Codes such as TQQQ: QUOTE_NOT_EXECUTABLE become words; the symbol stays as it is.
            why = re.sub(r"[A-Z]+(?:_[A-Z]+)+", lambda code: code[0].lower(), reasons).replace("_", " ")
            self.monitor_cycle_time.setText(
                (f"Reason: {why}. " if why else "")
                + ("Nothing is bought for the rest of that day, then until the recovery delay ends or, with manual recovery, "
                   "until you run `session recovery-ack` in the command line. Sales can still run. "
                   if "DAILY_LOSS_STOP" in reasons else "")
                + ("There is not enough free cash for this purchase. Money in SGOV or BIL, or from a sale that has not "
                   "settled, cannot be used. "
                   if "INSUFFICIENT_SETTLED_BUYING_POWER" in reasons and "_CAP" not in reasons else "")
                + ("If Robinhood asks you to approve this order, approve or cancel it in the Robinhood app: until it ends, "
                   "GRANDE sends no other order, not even a sale. If you cancel it, GRANDE sends it again while it is still "
                   "due; press STOP first to prevent that. " if cycle["status"] == "WAITING_ON_ORDER" else "")
                + ("GRANDE recorded these holdings: " + (", ".join(
                    f"{quantity:.6f} {symbol}" for symbol, quantity in cycle["holdings"].items() if round(quantity, 6)) or "none")
                   + ". " if "holdings" in cycle else "")
                + (f"Last order: {cycle['order']['text']}. " if cycle.get("order") else "")
                + f"Last check {cycle_time}. "
                + (
                    "Robinhood's answer does not confirm a fill."
                    if cycle.get("submitted") is True
                    else "This check sent no order."
                )
            )
        else:
            self.monitor_cycle.setText("No check yet")
            self.monitor_cycle_time.setText("")

        data_time = self._age_text(status.get("last_data_at"))
        coverage = status.get("data_coverage")
        self.monitor_data.setText(
            "This computer's clock is slow, so current quotes cannot be used. Synchronize it now."
            if isinstance(coverage, dict) and coverage.get("clock_slow") is True
            else "No prices read yet"
            if data_time is None
            else f"Prices read {data_time}"
        )

    @staticmethod
    def _age_text(value: Any) -> str | None:
        if not isinstance(value, str) or not value:
            return None
        try:
            instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if instant.tzinfo is None:
                return "time unavailable (no timezone)"
            seconds = (datetime.now().astimezone() - instant.astimezone()).total_seconds()
        except (TypeError, ValueError, OverflowError):
            return "time unavailable"
        if seconds < -5:
            return "time unavailable (device clock differs)"
        seconds = max(0, seconds)
        if seconds < 60:
            return "just now" if seconds < 5 else f"{int(seconds)} seconds ago"
        if seconds < 3600:
            minutes = int(seconds // 60)
            return f"{minutes} minute{'s' if minutes != 1 else ''} ago"
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        return f"{hours}h {minutes}m ago" if minutes else f"{hours}h ago"

    def _can_review(self) -> bool:
        if self._candidate_document is None or not self._candidate_ready:
            return False
        candidate = Path(self.candidate_edit.text().strip()) if self.candidate_edit.text().strip() else None
        return bool(
            self._status.get("connected") is True
            and self._status.get("worker_reachable") is True
            and not self._status.get("running")
            and not outdated_worker(self._status)
            and candidate is not None
            and candidate.is_file()
            and self.authorization_edit.text().strip()
            and self.earnings_edit.text().strip()
        )

    def _can_connect(self) -> bool:
        if self._status.get("worker_reachable") is False:
            return self._status.get("control_record") == "missing" or self._status.get("local_stop_recorded") is True
        return self._status.get("running") is not True

    def _refresh_controls(self) -> None:
        connected = self._status.get("connected") is True
        running = self._status.get("running") is True
        reviewed_scope = self._review_result.get("scope_digest") if self._review_result else ""
        transition_busy = self._busy or self._stop_in_flight or self._exit_in_flight or self._paper_busy
        can_connect = not transition_busy and self._can_connect()
        self.connect_button.setEnabled(can_connect)
        if getattr(self, "_connect_action", None) is not None:
            self._connect_action.setEnabled(can_connect)
        self.refresh_status_button.setEnabled(not self._exit_in_flight)  # Not during a check: it would flicker.
        self.connect_button.setText("Connecting…" if self._connecting else "Connect again" if connected else "Connect Robinhood")
        if self.connect_button.objectName() != (name := "" if connected else "primary"):
            self.connect_button.setObjectName(name)
            self.connect_button.style().unpolish(self.connect_button)
            self.connect_button.style().polish(self.connect_button)
        if self._connecting and not running:
            self.connect_detail.setText(SIGN_IN_PROMPT)
            self._set_status_notice("○ Connecting · finish signing in to Robinhood in your browser")
        can_prepare = not running and not transition_busy
        self.limits_group.setEnabled(can_prepare)
        self.new_candidate_button.setEnabled(can_prepare)
        self.edit_candidate_button.setEnabled(can_prepare and self._candidate_document is not None)
        self.review_button.setEnabled(not transition_busy and self._can_review())
        self.start_button.setEnabled(
            bool(reviewed_scope) and connected and not running and not transition_busy
        )
        self.start_button.setText("Running" if running else "Approve and start" if reviewed_scope else "Review first")
        self.research_button.setEnabled(
            connected and bool(self._status.get("account")) and not transition_busy
            and not self._research_busy and not self._status.get("running")
        )
        research = self._status.get("research")
        paper = research.get("paper") if isinstance(research, dict) else None
        paper_active = isinstance(paper, dict) and paper.get("active") is True
        self.paper_start_button.setEnabled(self._can_start_paper())
        self.paper_stop_button.setEnabled(paper_active and not self._paper_busy and not transition_busy)
        self.desk_start_button.setEnabled(not paper_active and can_connect)
        self.desk_stop_button.setEnabled(self.paper_stop_button.isEnabled())
        # Stop remains visible and actionable even when status probing failed. It never starts a worker.
        self.stop_button.setEnabled(not self._stop_in_flight and not self._exit_in_flight)

    def _can_start_paper(self) -> bool:
        research = self._status.get("research") or {}
        paper = research.get("paper") or {}
        broker_quotes = self.paper_source.currentData() == "broker_quotes"
        account_ready = self._status.get("connected") is True
        return bool(
            (account_ready if broker_quotes else True) and not self._status.get("running")
            and self._can_connect() and not paper.get("active")
            and not (self._busy or self._stop_in_flight or self._exit_in_flight or self._paper_busy)
            and self.paper_initial_cash.text().strip() and self.paper_trade_cash.text().strip()
            and (not self.paper_local_ai.isChecked() or self.paper_ai_model.text().strip())
        )

    def _render_research_status(self, research: Any) -> None:
        reachable = self._status.get("worker_reachable") is True
        self.desk.render(research if reachable else self._last_worker_status.get("research"), reachable=reachable)
        if reachable:
            report = research if isinstance(research, dict) else {}
            paper = report.get("paper") or {}
            mode = "Paper" if paper.get("active") is True else "Research"
            trading = self._status.get("running") is True
            active = trading or report.get("running") is True
            ended = not active and bool(self._session_end(self._status))
            refused = bool(self._refused_order(self._status))
            behind = not active and bool(leftover_text(self._status))
            since = (self._status.get("last_cycle") or {}).get("unread_since")
            silent = (trading and self._status.get("phase") == "Running" and bool(since)  # Not while the market is closed.
                      and datetime.fromisoformat(self._status["last_cycle"]["at"]) - datetime.fromisoformat(since)
                      > timedelta(minutes=5))
            self._set_status_notice(
                "● Trading · Robinhood refuses an order · check session details" if refused else
                "● Trading · Robinhood cannot be reached · check session details" if silent else
                f"● Trading · {self._status.get('phase') or 'Running'}" if trading else
                # Between two checks a paper session is "Waiting", which looks like a stop.
                f"● {mode} · {'Running' if report.get('phase') in {None, '', 'Working', 'Waiting'} else report['phase']}" if report.get("running") is True else
                "○ Trading ended by itself · check session details" if ended else
                "○ Trading stopped · an order is unresolved · check session details" if behind and self._status["order_unresolved"] else
                "○ Trading stopped · a holding is not managed · check session details" if behind else
                "○ Paper error · check session details" if paper and report.get("phase") == "Error" else
                "○ Paper ended · Robinhood disconnected, results saved" if paper and report.get("phase") == "Disconnected" else
                "○ Demo complete · paper saved" if paper.get("source") == "demo" and report.get("phase") == "Demo complete" else
                "○ Paper stopped · saved" if paper.get("session_id") else
                "○ Connected · trading stopped" if self._status.get("connected") is True else
                "○ Worker ready · broker not connected",
                attention=ended or refused or silent or behind or not active and bool(paper) and report.get("phase") in {"Error", "Disconnected"},
            )
        if self._status.get("worker_reachable") is False:
            self.research_status.setText("Research and paper status unverified · worker unreachable")
            self.research_button.setText("Enable research MCP")
            return
        if not isinstance(research, dict):
            self.research_status.setText("Research MCP off · broker orders unavailable")
            self.research_button.setText("Enable research MCP")
            return
        enabled = research.get("enabled") is True
        phase = research.get("phase") or ("Running" if research.get("running") else "Stopped")
        bridge = research.get("bridge_path") or ("MCP connection off" if not enabled else "Local bridge path pending")
        paper = research.get("paper")
        paper_status = "Paper session: not started"
        if isinstance(paper, dict):
            state = "running" if paper.get("active") else "saved"
            paper_status = (
                f"Paper {state} · {paper.get('source', 'unknown source')} · "
                f"virtual equity {money(paper.get('equity'))} · "
                f"P&L {money(paper.get('total_pnl'), signed=True)} · "
                f"{paper.get('position_count', 0)} virtual holdings"
            )
        self.research_status.setText(
            f"Research: {phase} · broker orders unavailable\n"
            + (f"{research['error']}\n" if research.get("error") else "")
            + f"{paper_status}\n{bridge}"
        )
        self.research_button.setText("Disable research MCP" if enabled else "Enable research MCP")

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self._refresh_controls()

    def _log(self, level: str, message: str) -> None:
        timestamp = datetime.now().strftime("%I:%M:%S %p")
        self._activity_log.appendleft((LOG_COLORS.get(level, "#27343e"), f"{timestamp}  {message}"))
        self._show_activity()
        self.event_card.value.setText(message[:48] + ("…" if len(message) > 48 else ""))
        self.event_card.value.setToolTip(message.replace("<", "‹"))  # Qt would render HTML in a tooltip.
        self.desk.record_event({"error": "WARN", "warning": "WARN", "success": "BOOK"}.get(level, "INFO"), message)
        if level in {"warning", "error"} and self._tray_icon is not None and not self.isVisible():
            self._tray_icon.showMessage("GRANDE Alpha", message)

    def _show_activity(self) -> None:
        """Draw the newest-first log in the current theme's colours."""
        position = self.activity.verticalScrollBar().value()
        self.activity.setHtml("".join(
            f'<p style="margin: 0 0 7px 0; white-space: pre-wrap; color: {color(shade)}">{escape(line)}</p>'
            for shade, line in self._activity_log
        ))
        self.activity.verticalScrollBar().setValue(position)

    def _show_error(self, message: str) -> None:
        for banner in (self.banner, self.setup_banner):
            banner.setText(message)
            banner.setVisible(True)
        self._log("error", message)

    def _clear_banner(self) -> None:
        for banner in (self.banner, self.setup_banner):
            banner.clear()
            banner.setVisible(False)
