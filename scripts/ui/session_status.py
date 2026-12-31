"""Worker-state projection, control availability, and desktop activity display."""

from __future__ import annotations

import asyncio
import sqlite3
from contextlib import suppress
from datetime import datetime, timedelta
from functools import partial
from html import escape
from pathlib import Path
from time import monotonic
from typing import Any

from PySide6.QtCore import Qt

from grande_alpha.domain.clock import utc_now
from grande_alpha.execution.check_words import said
from grande_alpha.execution.day_records import approved_setup, blank_day, read_day
from grande_alpha.execution.equity_execution import CASH_FUND_YIELD
from grande_alpha.execution.situation import (
    UNJUDGED,
    Bar,
    Situation,
    can_connect,
    clock,
    dollars,
    holdings,
    idle,
    instant,
    may_trade,
    night_note,
    play_money,
    rule_waits,
    sentence,
    share_prices,
    shares,
    situation,
    span,
    trades_night,
    when,
)
from grande_alpha.execution.worker_ipc import WorkerNotRunning
from grande_alpha.execution.worker_status import (
    disconnected_worker_status,
    outdated_worker,
    refused_order,
    session_end,
)
from grande_alpha.interfaces.phone_view import view
from grande_alpha.ui.candidate_editor import LIMITS
from grande_alpha.ui.file_window import close_files
from grande_alpha.ui.home import QUIET, REMEDIES
from grande_alpha.ui.page import button, side_by_side
from grande_alpha.ui.picture_window import bring_up, quiet
from grande_alpha.ui.research_desk import moments, paper_view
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
BROKEN = Situation("broken", "GRANDE Alpha", "Picture failed", "Look at your account in the Robinhood app", bar=Bar("question", "May still trade", "Picture failed"))


def with_checks(day: dict[str, Any]) -> dict[str, Any]:
    """The day with the times of its checks, which are those at which GRANDE read a price."""
    times = [(instant(day["starts_at"]) + timedelta(seconds=seconds)).isoformat() for seconds, _price in day.get("prices") or ()]
    return day | {"checks": [{"from": at, "to": at} for at in times]}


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
        """Read today's records: after a new check, else once a minute."""
        check, now = (self._status.get("last_cycle") or {}).get("at"), monotonic()
        if self._day_in_flight or (self._day or self._unread) and check == self._day_check and now - self._day_read < 60:
            return
        self._day_in_flight, self._day_check, self._day_read = True, check, now
        scope = self._status.get("scope_digest")
        setup = await asyncio.to_thread(approved_setup, self.data_dir, scope)
        try:
            day = with_checks(await asyncio.to_thread(read_day, self.data_dir, trades_night(self._status, None)))
            if scope != self._status.get("scope_digest"):  # Meanwhile it changed; the next look reads the day of the new terms.
                return
            before, self._day, self._unread, self._approved = self._day, day, "", setup
            if self._trades_dialog is not None and any(before.get(key) != self._day.get(key) for key in ("last_order_at", "held")):
                self._trades_dialog.read_own()
        except (OSError, sqlite3.Error, ValueError) as error:
            self._day, self._unread, self._approved = {}, str(error) or type(error).__name__, setup if scope == self._status.get("scope_digest") else None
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
        other = status.get("scope_digest") not in (None, self._last_worker_status.get("scope_digest"))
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
        if other:  # What was read of the day belongs to other terms, perhaps to another account.
            self._day, self._approved = {}, None
        if other or running is not was_running:  # The last order may be newer than what was read.
            self._day_check, self._day_read = None, 0.0
            self._spawn(self._refresh_day())
        if running:
            if shown != status.get("scope_digest"):  # A session that was started elsewhere.
                self._tell_terms("", "")
            self._tell_approved("A session is running under the terms you approved. STOP blocks new orders.")
        else:
            self._stop_failed = self._stop_failed and paper
            if was_running:
                self._invalidate_review("Session ended")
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
        if refused and day != self._refusal_day:  # Once a trading day; Home goes on saying it.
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
        self.connect_button.setEnabled((again or not transition_busy) and self._can_connect())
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
        self._show_situation()

    def _show_situation(self) -> None:
        """Draw what is true now. A page that fails must never hold up STOP or the next look at the worker."""
        try:
            self._draw()
            self._undrawn = ""
        except Exception as error:
            self.situation = BROKEN
            self.frame.bar.tell(BROKEN.bar)
            with suppress(Exception):
                self.frame.say(f"{BROKEN.words}. {BROKEN.line}")
            if self._undrawn != (told := f"The window could not be drawn ({type(error).__name__}: {error})"):
                self._undrawn = told
                self._log("error", told)

    def _draw(self) -> None:
        """Judge what is true now, and tell it to the bar first, then to every page and to Details."""
        status, last, now = self._status, self._last_worker_status, utc_now()
        begins = "starting" if self._busy == "start" else "playing" if self._paper_busy == "start" else ""  # A STOP lasts until that has seen it.
        doing = {"now": now, "seen": instant(self._last_status_at), "stop_failed": self._stop_failed, "unchecked": int(monotonic() - self._checked_at), "begins": begins,
                 "moment": "closing" if self._exit_in_flight else "stopping" if self._stop_in_flight or self._stop_requested and begins else
                 "connecting" if self._busy == "connect" else begins}
        told = self.situation = situation(status, last, self._day, error=self._failure, stop_requested=self._stop_requested, unread=self._unread, **doing)
        self.frame.bar.tell(told.bar, stopping=self._stop_in_flight or told.key in ("stopping", "closing"))
        self.frame.say(self._failure, more=bool(self.banner.text()))
        research = (last if status.get("worker_reachable") is False else status).get("research") or {}
        team, live = research.get("desk") or {}, may_trade(status, last)
        play = play_money(status, last, starting=self._paper_busy == "start")
        desk = self.practice.desk
        desk.action.setText("Start again" if research.get("paper") else "Start")
        desk.action.setVisible(play.key != "paper")
        desk.action.setEnabled(not (live or self._stop_failed or self._busy or self._paper_busy) and self._can_connect())
        desk.tell(play, paper_view(research, trouble=play.trouble), team=True)
        desk.follow(team.get("team_events") or [], team.get("team_status") or {}, working=play.key == "paper")
        if status.get("worker_reachable") is not False:  # One missed answer ends no trouble.
            for trouble in told.troubles:
                if trouble.key in CALLS - self._called:
                    self._log("warning", sentence(trouble.words, trouble.line))
            self._called = {trouble.key for trouble in told.troubles}
        self._tell_pages(doing, live)
        self._tell_details(told, research, live, holdings(status, last, self._day))
        self.setup_dialog.refresh()

    def _tell_pages(self, doing: dict[str, Any], live: bool) -> None:
        """Real money: today by the same view as on the phone, the limits, and the account."""
        status, now, seen = self._status, doing["now"], None
        if (self._day or self._unread) and status.get("control_record") != "unchecked":
            seen = view(status, self._last_worker_status, blank_day() | self._day | {"unread": self._unread}, {}, stopped=self._stop_requested, **doing)
        self.home.tell(seen, now, remedies={trouble.key: self._remedy(trouble.key) for trouble in self.situation.troubles}, ready=self._candidate_ready)
        self.watch_window.tell(seen and seen["told"], now)
        self.today.tell(seen, now)
        words = ("Approved", "", None) if status.get("running") is True else ("Resume or STOP first.", "", None) if live else self.setup_dialog.next_step()[1:]
        terms = (self._candidate_document or {}).get("scope") or {}
        limits, used = (self._day.get("limits") or {}, seen and seen["told"]["meters"]) if live else (terms, None)
        approval = self._day.get("approval") or {}
        ends = instant((approval if live else terms).get("expires_at"))
        self.limits.tell(words, limits, used, ("At night", "Yes" if (approval if live else terms).get("night") is True else "No"),
                         ("Ends", when(ends, now) if ends else "When I press STOP"), rule=self.strategy_words(), can_change=self.edit_candidate_button.isEnabled())
        self._follow_strategy()
        account = str(status.get("account_masked") or "").strip("•")
        self.settings.tell(f"Account {account}" if account else "Connected" if status.get("connected") is True else "Signing in" if self._busy == "connect" else "Not connected",
                           can_connect=self.connect_button.isEnabled(), connected=status.get("connected") is True)
        if seen:
            self._tell_recovery(seen, now)

    def night_note(self, symbols, per_order: float | None) -> str:
        return night_note(share_prices(self._status, self._last_worker_status), symbols, per_order, utc_now())

    def _remedy(self, key: str) -> str:
        """Which button this trouble gets, at Home and in Details. It leads there; nothing begins by itself."""
        if key == "interrupted":  # Only what is known to be approved still can go on.
            approval = self._day.get("approval") or {}
            lasts = "expires_at" in approval and ((ends := instant(approval["expires_at"])) is None or ends > utc_now())
            return "resume" if lasts and self._candidate_document and not self._unready() else "limits"
        if key == "loss":
            loss = self._day.get("loss") or {}
            return "pause" if loss.get("paused") and not loss.get("today") else ""
        if key == "unsettled" and any(trouble.key == "interrupted" for trouble in self.situation.troubles):
            return ""  # To resume is enough.
        found = {"stop": "stop", "saved": "stop", "left": "limits", "ended": "limits", "unsettled": "limits", "order": "resolve"}.get(key, "")
        silent = self._status.get("worker_reachable") is False and self._status.get("absent") is not True and key not in QUIET
        return found or ("look" if silent else "")

    def _make_troubles(self, *troubles: tuple[str, str]):
        """Each trouble in full with its button; for STOP there is the seal of the window."""
        for text, remedy in troubles:
            told = quiet(text, "")
            told.setTextFormat(Qt.TextFormat.RichText)
            yield told
            if remedy not in ("", "stop"):
                yield side_by_side(button(REMEDIES[remedy], partial(self._mend, remedy)))

    def _mend(self, remedy: str) -> None:
        bring_up(self)
        self._does[remedy]()

    def _tell_details(self, told: Situation, research: dict[str, Any], live: bool, held: dict[str, float] | None) -> None:
        """All troubles and the facts of this kind of money; the engine's own words are in the log."""
        style = "" if told.paper else stylesheet("night")
        if self.details_dialog.styleSheet() != style:
            self.details_dialog.setStyleSheet(style)
            self._show_activity()
        paper, team, status = research.get("paper") or {}, research.get("desk") or {}, self._status
        real = not self._paper_only_worker() and (live or bool(status.get("last_cycle") or status.get("account") or told.trouble))
        self.details_mark.setText(told.mark)
        self.trouble_list.tell(*(
            (f"<b>{escape(trouble.words)}</b>{escape(sentence(trouble.words, trouble.line)[len(trouble.words):])} {escape(trouble.text)}", self._remedy(trouble.key))
            for trouble in told.troubles))
        waits = "" if any(trouble.key in UNJUDGED for trouble in told.troubles) else rule_waits(status, held, utc_now(), self._day)[2]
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
        for text in (self.monitor_summary, self.monitor_cycle, self.monitor_records, self.team_events):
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
                 ("Strategy", str(coverage.get("strategy") or "") if coverage.get("rule_state") else ""), ("Signal", waits),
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
            ("Strategy", paper.get("strategy_label") or ""), ("Result", dollars(paper.get("total_pnl"), signed=True)), ("Trades", str(paper.get("fill_count", 0))),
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
        """Tell the whole message where there is room for it, and `phrase`, what did not work, above the bar."""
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
