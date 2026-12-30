"""Worker-state projection, control availability, and desktop activity display."""

from __future__ import annotations

import asyncio
import sqlite3
from contextlib import suppress
from datetime import datetime
from html import escape
from pathlib import Path
from time import monotonic
from typing import Any

from grande_alpha.domain.clock import utc_now
from grande_alpha.execution.check_words import said
from grande_alpha.execution.day_records import read_day
from grande_alpha.execution.equity_execution import CASH_FUND_YIELD
from grande_alpha.execution.situation import (
    UNATTENDED,
    Situation,
    can_connect,
    clock,
    dollars,
    holdings,
    idle,
    instant,
    may_trade,
    rule_waits,
    sentence,
    shares,
    situation,
    span,
)
from grande_alpha.execution.worker_ipc import WorkerNotRunning
from grande_alpha.execution.worker_status import (
    disconnected_worker_status,
    outdated_worker,
    refused_order,
    session_end,
)
from grande_alpha.ui.candidate_editor import LIMITS
from grande_alpha.ui.file_window import close_files
from grande_alpha.ui.research_desk import live_view, moments, paper_view
from grande_alpha.ui.session_components import limit_text, usd
from grande_alpha.ui.themes import COLORS, current_theme, stylesheet

FIRST_LIMITS = ("max_order_usd", "max_exposure_usd", "max_daily_notional_usd", "max_orders", "max_daily_loss_usd")
USED = {"max_daily_notional_usd": ("Traded today", "traded"), "max_orders": ("Orders today", "orders")}
# What an action that failed says, and when a later status shows that it is over.
OVERCOME = {"Live did not start": "running", "No answer to the start": "running", "Could not connect": "connected",
            "Play money did not start": "paper", "Nothing was running": "running", "Stopped": "running"}
CALLS = {"approve", "failing"}  # The owner hears of these also while the window is closed, once each time they begin.
PAPER_FAILURES = {"Write it without a comma", "Play money did not start", "Play money did not stop"}
RESEARCH_OFF = "The MCP connection for other AI programs is off. It cannot place orders and needs a connected account."
BROKEN = Situation("broken", "GRANDE Alpha", "Picture failed", "Look at your account in the Robinhood app")


class SessionStatus:
    def _paper_only_worker(self) -> bool:
        return (
            self._status.get('worker_reachable') is True and self._status.get('connected') is False
            and self._status.get('running') is False
            and self._status.get('broker_context_seen') is False
            and not any(self._status.get(key) for key in ('account', 'scope_digest', 'last_cycle', 'last_data_at'))
        )

    def _schedule_status(self) -> None:
        if self._status_in_flight or self._closing:
            return
        self._spawn(self._poll())

    async def _poll(self) -> None:
        await self._refresh_status(show_errors=False)
        await self._refresh_day()

    async def _refresh_day(self) -> None:
        """Read today's records for the picture of real money: after a new check, else once a minute."""
        if not (may_trade(self._status, self._last_worker_status) or self._status.get("held")):
            self._day = {}
            return
        check, now = (self._status.get("last_cycle") or {}).get("at"), monotonic()
        if self._day_in_flight or self._day and check == self._day_check and now - self._day_read < 60:
            return
        self._day_in_flight, self._day_check, self._day_read = True, check, now
        try:
            before, self._day = self._day, await asyncio.to_thread(read_day, self.data_dir)
            if self._trades_dialog is not None and any(before.get(key) != self._day.get(key) for key in ("last_order_at", "held")):
                self._trades_dialog.read_own()
        except (OSError, sqlite3.Error, ValueError):
            pass  # The last picture stays; what is wrong with the records is told by the status.
        finally:
            self._day_in_flight = False
        self._refresh_controls()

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
        return idle(status, self._stop_requested)

    def _apply_disconnected_status(self, status: dict[str, Any]) -> None:
        was_reachable = self._status.get("worker_reachable") is True
        self._status_epoch += 1
        self._status = status
        self._invalidate_review("Not connected", "Not connected, nothing approved")
        age = self._age_text(self._last_status_at)
        self.connect_detail.setText(status["guidance"])
        self._render_research_status(None)
        self._update_monitor(self._last_worker_status)
        self.monitor_summary.setText(f"Last answer {age}." if age is not None else "")
        self.monitor_cycle.setText(f"Last reported: {told}" if (told := self.monitor_cycle.text()) else "")
        self.monitor_records.setText(f"Unverified. {told}" if (told := self.monitor_records.text()) else "")
        if was_reachable:
            self._log("warning", "Worker is unreachable; trading and broker state are unverified.")
        self._refresh_controls()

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
        shown = (self._review_result or self._last_worker_status).get("scope_digest")
        same = (status.get("last_cycle") or {}).get("at") == (self._status.get("last_cycle") or {}).get("at")
        if not (same and was_running and status.get("phase") == "Running"):
            self._checked_at = monotonic()
        self._status = {**status, "worker_reachable": True}
        self._last_worker_status = dict(status)
        self._last_status_at = utc_now().isoformat()
        running, connected = status.get("running") is True, status.get("connected") is True
        paper = ((status.get("research") or {}).get("paper") or {}).get("active") is True
        if {"running": running, "connected": connected, "paper": paper}.get(OVERCOME.get(self._failure)):
            self._clear_banner()  # It happened after all.
        if self._review_result is not None:
            same_scope = self._review_result.get("scope_digest") == status.get("scope_digest")
            if running and same_scope:
                self._review_result = None  # This start used it up; its terms stay on screen while the session runs.
                if self._approval_dialog is not None:
                    self._approval_dialog.reject()
            elif not same_scope or self._review_result.get("generation") != incoming_generation:
                self._invalidate_review("Worker scope or control generation changed; review again")
        if running:
            if shown != status.get("scope_digest"):  # A session that was started elsewhere.
                self._day = {}
                self._tell_terms("", "")
            self._tell_approved("A session is running under the terms you approved. STOP blocks new orders.")
        else:
            self._stop_failed = self._stop_failed and paper
            if was_running:
                self._invalidate_review("Session ended")
                self._day_check = None  # Its last order may be newer than what was read of today.
                self._spawn(self._refresh_day())
        phase = str(status.get("phase") or ("Running" if running else "Stopped"))
        account = status.get("account_masked") or ""
        if connected:
            self.connect_detail.setText(f"Connected to Robinhood{f' account {account}' if account else ''}.")
        else:
            self.connect_detail.setText("Not connected to Robinhood.")
        error = str(status.get("error") or "")
        self._render_research_status(status.get("research"))
        if (outdated := outdated_worker(status)) and not self.banner.text():
            self._show_error(outdated)
        self._update_monitor(status)
        if was_offline:
            self._log("info", "Worker status is available again. Review the session before another Start.")
        order = (status.get("last_cycle") or {}).get("order")
        if order and order != self._logged_order and order.get("taken", True):
            sent = datetime.fromisoformat(order["at"]).astimezone()
            self._log("info", f"Order sent on {sent:%b %d} at {clock(sent)}: {order['text']}. Check the fill in the Robinhood app.")
        self._logged_order = order
        if phase != previous_phase and previous_phase is not None:  # After the order: it went out before a stop.
            self._log("info", f"Status: {phase}")
        if error and error != previous_error:
            if ended := session_end(status):
                self._log("error", ended)
            else:
                self._show_error(f"Worker reported: {error}")
        refused = refused_order(status)
        day = str(status["last_cycle"].get("at"))[:10] if refused else ""
        if refused and day != self._refusal_day:  # Once a trading day; the desk goes on saying it.
            self._log("warning", f"Robinhood refused an order that is due. {refused}. GRANDE asks again at every check; "
                                 "if this lasts, look at the account in the Robinhood app.")
        self._refusal_day = day or (self._refusal_day if running else "")
        self._refresh_controls()

    def _update_monitor(self, status: dict[str, Any]) -> None:
        """The last check in one sentence and the exact records for the log. What is wrong stands in the list of troubles."""
        cycle = status.get("last_cycle") or {}
        self.monitor_idle.setText(self._idle_money(cycle.get("spare_cash")))
        self.monitor_idle.setVisible(bool(self.monitor_idle.text()))
        self.monitor_summary.clear()
        label = said(cycle)
        self.monitor_cycle.setText(f"Checked {self._age_text(cycle.get('at')) or 'before'}. {label}." if label else "")
        read = self._age_text(status.get("last_data_at"))
        held = ", ".join(f"{quantity:.6f} {symbol}" for symbol, quantity in (cycle.get("holdings") or {}).items() if round(quantity, 6))
        self.monitor_records.setText("" if self._paper_only_worker() else " ".join(filter(None, (
            f"Prices read {read}." if read else "No prices read yet.",
            f"GRANDE recorded these holdings: {held or 'none'}." if "holdings" in cycle else "",
            f"Last order: {cycle['order']['text']}." if cycle.get("order") else "",
            f"Robinhood said: {said_there}" if (said_there := (cycle.get("failed") or {}).get("said")) else "",
            "Robinhood's answer does not confirm a fill." if cycle.get("submitted") is True else "This check sent no order." if label else ""))))

    @staticmethod
    def _idle_money(spare: Any) -> str:
        if not isinstance(spare, (int, float)) or spare * CASH_FUND_YIELD < 1:
            return ""
        return (f"When GRANDE last read the account, about ${spare:,.0f} of the cash was more than the session's limits let it "
                "use at one time. Robinhood pays no interest on it without Gold; in SGOV it would earn about "
                f"${spare * CASH_FUND_YIELD:,.0f} a year at the 4 % of December 2026. See Idle money in the user guide, and buy "
                "it only while no session runs.")

    @staticmethod
    def _age_text(value: Any) -> str | None:
        if not value:
            return None
        if (at := instant(value)) is None:
            return "at an unknown time"
        seconds = (utc_now() - at).total_seconds()
        if seconds < -5:
            return "at an unknown time (this PC's clock differs)"
        return "just now" if seconds < 5 else f"{int(seconds)} seconds ago" if seconds < 60 else f"{span(seconds)} ago"

    def _unready(self) -> tuple[str, str] | None:
        """What keeps Robinhood from checking the opened setup, in a few words; nothing when it can."""
        if not self._candidate_ready:
            return self._candidate_told
        ends = instant(self._candidate_document["scope"]["expires_at"])
        why = ("Their time has ended" if ends and ends <= utc_now() else
               "Their file is gone, save them again" if not Path(self.candidate_edit.text()).is_file() else
               "Details need a file for your approval" if not self.authorization_edit.text().strip() else
               "Details need a file for earnings data" if not self.earnings_edit.text().strip() else "")
        return ("Your limits", why) if why else None

    def _can_review(self) -> bool:
        return (self._candidate_editor is None and self._candidate_document is not None and not self._unready()
                and self._status.get("connected") is True and self._status.get("worker_reachable") is True
                and not self._status.get("running") and not outdated_worker(self._status))

    def _can_connect(self) -> bool:
        return can_connect(self._status)

    def _refresh_controls(self) -> None:
        connected = self._status.get("connected") is True
        running = self._status.get("running") is True
        transition_busy = self._busy or self._stop_in_flight or self._exit_in_flight or self._paper_busy
        again = self._busy == "connect" and not (self._launch_in_progress or self._stop_in_flight or self._exit_in_flight)
        for part in (self.connect_button, self._connect_action):
            part.setEnabled((again or not transition_busy) and self._can_connect())
        self._refresh_action.setEnabled(not self._exit_in_flight)  # Not during a check: it would flicker.
        self.connect_button.setText(
            "Sign in again" if again else "Connecting…" if self._busy == "connect" else "Try again" if self._failure == "Could not connect" else "Connect")
        if self._busy == "connect" and not running:
            self.connect_detail.setText("Your browser may open the Robinhood page behind this window. Sign in there.")
        fixed = self._terms_fixed()
        if self._next_candidate and not fixed:
            self._load_candidate(self._next_candidate)
            return
        can_prepare = not fixed and not transition_busy
        if fixed:
            close_files(self.setup_dialog)  # What is chosen there would stand beside the terms of this session.
        self.limits_group.setEnabled(can_prepare)
        for part in (self.limits_group, self.candidate_limits):  # They are those of a file, and a session has its own.
            part.setHidden(may_trade(self._status, self._last_worker_status))
        self.new_candidate_button.setEnabled(can_prepare)
        self.edit_candidate_button.setEnabled(can_prepare and (self._candidate_document or self._candidate_editor) is not None)
        self.review_button.setEnabled(not transition_busy and self._can_review())
        self.research_button.setVisible(connected and bool(self._status.get("account")) and not running)
        self.research_button.setEnabled(not transition_busy and not self._research_busy)
        research = self._status.get("research") or {}
        paper_active = (research.get("paper") or {}).get("active") is True
        self.paper_strategy.setEnabled(not paper_active and not self._paper_busy)
        self.paper_start_button.setEnabled(self._can_start_paper())
        self.paper_stop_button.setEnabled(paper_active and not self._paper_busy and not transition_busy)
        # Stop remains visible and actionable even when status probing failed. It never starts a worker.
        self.stop_button.setEnabled(not self._stop_in_flight)
        self._show_situation()

    def _show_situation(self) -> None:
        """Draw what is true now. A picture that fails must never hold up STOP or the next look at the worker."""
        try:
            self._draw()
            self._undrawn = ""
        except Exception as error:
            self.desk.action.hide()
            with suppress(Exception):
                self.desk.tell(BROKEN, {"light": "unknown"})
            if self._undrawn != (told := f"The picture could not be drawn ({type(error).__name__}: {error})"):
                self._undrawn = told
                self._log("error", told)

    def _draw(self) -> None:
        """Say on the desk what is true now, paint it, and tell the rest in Details."""
        status, last, now = self._status, self._last_worker_status, utc_now()
        told = situation(
            status, last, self._day, now=now, seen=instant(self._last_status_at), error=self._failure, stop_failed=self._stop_failed,
            stop_requested=self._stop_requested, unchecked=int(monotonic() - self._checked_at),
            moment="closing" if self._exit_in_flight else "stopping" if self._stop_in_flight else "connecting" if self._busy == "connect" else "")
        source = last if status.get("worker_reachable") is False else status
        research, live, held = source.get("research") or {}, may_trade(status, last), holdings(status, last, self._day)
        team, check = research.get("desk") or {}, (status.get("last_cycle") or {}).get("at")
        self._offer(told, live)
        if status.get("worker_reachable") is not False:  # One missed answer ends no trouble.
            for trouble in told.troubles:
                if trouble.key in CALLS - self._called:
                    self._log("warning", sentence(trouble.words, trouble.line))
            self._called = {trouble.key for trouble in told.troubles}
        self.desk.tell(told, paper_view(research, trouble=told.key in {"paper-error", "paper-lost", "lost"}) if told.paper else live_view(
            self._day, held, now, running=status.get("running") is True, light=told.light),
            team=told.paper or not told.trouble and not live, checked=check if live else None)
        self.desk.follow(team.get("team_events") or [], team.get("team_status") or {}, working=told.key == "paper")
        self._tell_details(told, research, live, held)
        self.setup_dialog.refresh()

    def _offer(self, told: Situation, live: bool) -> None:
        """The slip is the one thing that is due, and never touches real money. The links go to the other places."""
        # That Robinhood asks about each order hinders no play money.
        keys, desk = {trouble.key for trouble in told.troubles} - {"approvals"}, self.desk
        active = told.key == "paper"
        self._due = ("" if told.key in {"unchecked", "connecting", "stopping", "closing", "stop"} else
                     "order" if "order" in keys and not active else
                     "approve" if keys & (UNATTENDED | {"unsettled"}) and "differs" not in keys and not active else
                     "ask" if keys and self._status.get("worker_reachable") is False and self._status.get("absent") is not True else
                     "" if live or active or keys and not told.paper else "start")
        desk.action.setText({"order": "Resolve the order", "approve": "Approve again", "ask": "Try again"}.get(
            self._due, "Again" if told.paper else "Try play money"))
        desk.action.setVisible(bool(self._due))
        desk.action.setEnabled(self._due != "start" or not (self._busy or self._paper_busy) and self._can_connect())
        desk.end.setText(f"End {told.mark.lower()}")
        desk.end.setVisible(active)
        desk.end.setEnabled(self.paper_stop_button.isEnabled())
        desk.trades.setText("Real trades" if told.paper else "Trades")
        desk.live.setText("Approve again" if active and keys & UNATTENDED and "differs" not in keys else "Limits" if live else "Go live")

    def _tell_details(self, told: Situation, research: dict[str, Any], live: bool, held: dict[str, float] | None) -> None:
        """All troubles and the facts of this kind of money; the engine's own words are in the log."""
        style = "" if told.paper else stylesheet("night")
        if self.details_dialog.styleSheet() != style:
            self.details_dialog.setStyleSheet(style)
            self._show_activity()
        paper, team, status = research.get("paper") or {}, research.get("desk") or {}, self._status
        real = not self._paper_only_worker() and (live or bool(status.get("last_cycle") or status.get("account") or told.trouble))
        self.details_mark.setText(told.mark)
        self.trouble_list.setText("".join(
            f"<p style='margin: 0 0 8px 0'><b>{escape(trouble.words)}</b>{escape(sentence(trouble.words, trouble.line)[len(trouble.words):])} {escape(trouble.text)}</p>"
            for trouble in told.troubles))
        waits = "" if any(trouble.key in {"prices", "judging"} for trouble in told.troubles) else rule_waits(status, held, utc_now(), self._day)[2]
        self.facts.show_lines([*(self._live_facts(held, waits) if real else ()), *(() if live else self._paper_facts(paper))])
        self.chart.show_points([] if live else moments(paper.get("equity_history")), demo=paper.get("source") == "demo")
        self.team.show_team({name for name, stage in (team.get("team_status") or {}).items() if told.key == "paper" and stage != "Off"})
        self.team.setVisible(bool(told.paper))
        self.team_events.setText("\n".join(
            f"{clock(at)}  {event['from']} to {event['to']}: {event['message']}"
            for event in reversed(team.get("team_events") or ()) if (at := instant(event.get("at")))))
        coverage = status.get("data_coverage") or {} if status.get("phase") == "Running" else {}  # After STOP or the close it is old.
        limits = (self._day.get("limits") or {}) if real else {}
        self.coverage.show_lines([
            ("Signal", str(coverage.get("signal") or "")), ("Stock events", str(coverage.get("stock_events", ""))), ("Missing data", ", ".join(map(str, coverage.get("missing") or ()))),
            *((name, limit_text(key, limits[key])) for key, name in LIMITS.items() if key in limits and key not in FIRST_LIMITS)])
        self.monitor_note.setVisible(real)
        for text in (self.trouble_list, self.monitor_summary, self.monitor_cycle, self.monitor_records, self.team_events):
            text.setVisible(bool(text.text()))
        self.details_empty.setHidden(any(not part.isHidden() for part in (
            self.trouble_list, self.banner, self.monitor_summary, self.facts, self.chart, self.team, self.monitor_cycle)))

    def _live_facts(self, held: dict[str, float] | None, waits: str) -> list[tuple]:
        """What is held, what the rule waits for, until when, how much of the day's limits is used up, and the other limits."""
        day, coverage = self._day, self._status.get("data_coverage") or {}
        used, limits, live = day.get("used") or {}, day.get("limits") or {}, may_trade(self._status, self._last_worker_status)
        ends = instant((day.get("approval") or {}).get("expires_at")) if live else None  # Later the file may hold what nobody approved.
        bought = {item["symbol"]: item["quantity"] for item in day.get("held") or ()}
        paid = f", {dollars(sum(item['cost'] for item in day['held']))}" if held and shares(bought) == shares(held) else ""
        lines = [("Held", "Not known, look at the Robinhood app" if held is None else f"{shares(held)}{paid}" if held else "Nothing"),
                 ("ETF rule", str(coverage.get("strategy") or "") if coverage.get("rule_state") else ""), ("Signal", waits),
                 ("Approved until", f"{ends.astimezone():%b} {ends.astimezone().day}, {clock(ends)}" if ends else "")]
        for key, name in LIMITS.items():
            if used and limits.get(key) and key in USED:
                name, spent = USED[key][0], used[USED[key][1]]
                said = f"{usd(round(spent, 2)) if key.endswith('_usd') else spent}{', only sales after' if spent > limits[key] else ' of'} {limit_text(key, limits[key])}"
                lines.append((name, said, spent / limits[key]))
            elif key in limits and key in FIRST_LIMITS:
                lines.append((name, limit_text(key, limits[key])))
        return lines

    @staticmethod
    def _paper_facts(paper: dict[str, Any]) -> list[tuple[str, str]]:
        if not paper:
            return []
        count = paper.get("position_count", 0)
        return [
            ("Rule", paper.get("strategy_label") or ""), ("Result", dollars(paper.get("total_pnl"), signed=True)), ("Trades", str(paper.get("fill_count", 0))),
            ("Closed with a gain", f"{float(paper['win_rate']):.0f} %" if dollars(paper.get("win_rate")) else "None closed yet"),
            ("Held", f"{count} holding{'' if count == 1 else 's'}" if count else "Nothing"),
            ("Prices", {"demo": "Made up", "broker_quotes": "Real"}.get(paper.get("source"), "")
             + (", old" if paper.get("stale_marks") else "")),
        ]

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
        silent, research = self._status.get("worker_reachable") is False, research if isinstance(research, dict) else {}
        enabled = not silent and research.get("enabled") is True
        if silent:
            told = ["Unverified, because the worker does not answer."]
        elif not enabled and research.get("running") is not True:
            told = [RESEARCH_OFF, research.get("error")]
        else:
            told = [f"{research.get('phase') or ('Running' if research.get('running') else 'Stopped')}. It cannot place orders.",
                    research.get("error"), research.get("bridge_path") or ("The local bridge starts." if enabled else "The MCP connection is off.")]
        self.research_status.setText("\n".join(filter(None, told)))
        self.research_button.setText("Disable research MCP" if enabled else "Enable research MCP")

    def _set_busy(self, busy: str) -> None:
        self._busy = busy
        self._refresh_controls()

    def _log(self, level: str, message: str) -> None:
        timestamp = datetime.now().strftime("%I:%M:%S %p")
        loud = level in {"warning", "error"}
        self._activity_log.appendleft(("gold" if loud else "ink", f"{timestamp}  {message}"))
        self._show_activity()
        if loud and self._tray_icon is not None and not self.isVisible():
            self._tray_icon.showMessage("GRANDE Alpha", message)

    def _show_activity(self) -> None:
        """Draw the newest-first log in the colours of Details, which are the night's for real money."""
        shades = COLORS["night" if self.details_dialog.styleSheet() else current_theme()]
        position = self.activity.verticalScrollBar().value()
        self.activity.setHtml("".join(
            f'<p style="margin: 0 0 7px 0; white-space: pre-wrap; color: {shades[shade]}">{escape(line)}</p>'
            for shade, line in self._activity_log
        ))
        self.activity.verticalScrollBar().setValue(position)

    def _failed(self, page: str) -> str:
        """What the last action could not do, for the page of the setup that it belongs to."""
        return self._failure if (self._failure in PAPER_FAILURES) is (page == "paper") else ""

    def _show_error(self, message: str, phrase: str = "") -> None:
        """Tell the whole message where there is room for it, and `phrase`, what did not work, on the desk."""
        self._failure_page = "" if not phrase else "paper" if phrase in PAPER_FAILURES else "broker"
        self._failure = phrase or self._failure  # A report of the worker does not take back what the owner's last action could not do.
        for banner in (self.banner, self.setup_banner):
            banner.setText(message)
            banner.show()
        self._log("error", message)
        self._show_situation()

    def _clear_banner(self) -> None:
        self._failure = self._failure_page = ""
        for banner in (self.banner, self.setup_banner):
            banner.clear()
            banner.hide()
