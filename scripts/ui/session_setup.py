"""Candidate, limit, and local authorization-file setup for the desktop."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import suppress
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget

from grande_alpha.configuration.json_inputs import load_json
from grande_alpha.execution.candidate_profile import (
    candidate_strategy,
    check_candidate_entries,
    first_candidate,
    validate_candidate,
    wanted_night,
    with_night,
)
from grande_alpha.execution.situation import may_trade
from grande_alpha.interfaces.phone_view import least_confidence
from grande_alpha.strategy.choices import in_words
from grande_alpha.strategy.mixed_portfolio import ETFS
from grande_alpha.strategy.registry import StrategyProfile
from grande_alpha.ui.candidate_editor import CandidateEditor, read_setup, why_unfinished
from grande_alpha.ui.file_window import ask_file, not_read
from grande_alpha.ui.picture_window import bring_up
from grande_alpha.ui.rule_row import CHOOSE, JSON, RuleRow, rule_title
from grande_alpha.ui.session_components import limit_lines


class SessionSetup:
    def _resume_limits(self) -> bool:
        """An open form of the limits comes first: what is chosen beside it would be lost with its Save."""
        if self._candidate_editor is None:
            return False
        bring_up(self._candidate_editor)
        return True

    def _edit_candidate(self, *, new: bool, strategy: StrategyProfile | None = None) -> None:
        """Open the form of the limits. With a `strategy` that is already in it, and complete limits are saved at once."""
        if self._resume_limits():
            return
        try:
            dialog = CandidateEditor(self.setup_file, self, document=None if new else self._candidate_document, in_use=self._terms_fixed)
        except (TypeError, ValueError) as error:
            self._log("info", f"{self.candidate_edit.text()}: {error}")
            self._candidate_document, self._candidate_ready = None, False
            self._show_error("This file cannot be edited, set new limits", "Setup cannot be read")
            return
        self._candidate_editor = dialog
        self._invalidate_review("Editing limits")  # What was checked may change now.
        self._refresh_controls()
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.accepted.connect(lambda: self._load_candidate(dialog.saved_path) if dialog.saved_path else None)
        def finished(_result):
            if self._candidate_editor is dialog:
                self._candidate_editor = None
                self._refresh_controls()
        dialog.finished.connect(finished)
        if strategy is not None:
            dialog.strategy.set_profile(strategy)
            if not new:
                dialog.save()
                if dialog.saved_path is not None:
                    dialog.deleteLater()
                    return
        dialog.show()  # Not modal: STOP must stay within reach.

    def _open_strategy(self) -> None:
        """The strategy for real money. What is chosen goes into the form that is open, or into the saved limits, which then need another approval."""
        if self._candidate_editor is not None:
            self._candidate_editor.choose_strategy()
            return
        document = self._candidate_document or first_candidate()
        rule, why = read_setup(document)
        complete = self._candidate_document is not None and (self._candidate_ready or (self._candidate_told or ("",))[0] == CHOOSE)

        def use(chosen: StrategyProfile) -> None:
            if not complete or chosen != rule:  # Saving the same limits again would only cost their approval.
                self._edit_candidate(new=self._candidate_document is None, strategy=chosen)

        self.open_live_strategy(rule, use,
                                "Save" if complete else "Next", document, empty=(CHOOSE, why) if why else None, night=wanted_night(self.data_dir, with_night(document)))

    def open_live_strategy(self, rule: StrategyProfile | None, use: Callable, word: str, document: dict, **more) -> None:
        saved = candidate_strategy(self._candidate_document) if self._candidate_ready else None
        self.strategy_page.begin(rule, use, word, document=document, saved=saved, **more)
        self.frame.show_page("strategy")

    def open_practice_strategy(self, row: RuleRow | None = None, asker: QWidget | None = None, *, over: bool = False) -> None:
        """The strategy for the play money, or for another `row` such as that of the comparison. With `over` the way back leads to the page
        that is shown, as it is, and Done to Practice."""
        self._play_row = row or self.paper_strategy
        self._follow_strategy()
        self.play_strategy_page.begin(self._play_row.profile, self._play_row.set_profile, "Done", empty=self._play_row.empty, asker=asker,
                                      leads_to="practice" if over else "")
        self.frame.show_page("play strategy", over=over)

    def _follow_strategy(self) -> None:
        """Tell both pages what the engine does. A session keeps the rule that was approved, and the play money the one with which it began."""
        status, live = self._status, may_trade(self._status, self._last_worker_status)
        rule = self.strategy_words()
        self.strategy_page.follow(running=live, busy=self._terms_fixed(), approved=self._approved if live else None,
                                  keeps="" if not live else "Live keeps what you approved." if not rule else f"Live keeps {rule}." if status.get("running") is True else f"Approved: {rule}.")
        plays = self._play_row is self.paper_strategy and not self.paper_strategy.isEnabled()
        self.play_strategy_page.follow(running=False, busy=False, keeps="It plays with the strategy of its start." if plays else "")

    def strategy_words(self) -> str:
        """The strategy of the limits on screen: "Recent move, 120 min, 0.30%". Before there are any it is the one with which a form begins.
        While a session may trade it is the one that was approved, or none when that is not known: its setup need not be the one on screen."""
        document = self._approved if may_trade(self._status, self._last_worker_status) else self._candidate_document or first_candidate()
        if document is None:
            return ""
        with suppress(KeyError, TypeError, ValueError):
            return in_words(candidate_strategy(document), least_confidence(document)) if ETFS & set(document["scope"]["allowed_symbols"] or ETFS) else ""
        return CHOOSE

    def _choose_candidate(self) -> None:
        if not self._resume_limits():
            ask_file(self.setup_dialog, "Choose a session setup", self.data_dir, JSON, self._load_candidate)

    def _terms_fixed(self) -> bool:
        """Whether a setup is being checked or started, or its session may trade. Its terms stay on screen, and a new one waits."""
        return self._busy in ("check", "start") or may_trade(self._status, self._last_worker_status)

    def _load_candidate(self, path: Path) -> None:
        fixed = self._terms_fixed()
        self._next_candidate = path if fixed else None
        if fixed:
            self._log("info", f"{path.name} waits for the next session.")
            self._refresh_controls()
            return
        self._invalidate_review("Setup changed")
        self._candidate_ready, self._candidate_told = False, None
        self.candidate_edit.setText(str(path))
        try:
            document = load_json(path, max_bytes=65_536)
            _rule, again = read_setup(document)
            scope = document["scope"]
            self._candidate_document = document
            self.candidate_edit.setText(str(path.resolve()))
            try:
                if again:
                    raise ValueError(again)
                allowed, *_, strategy = validate_candidate(document)
                check_candidate_entries(document)
                self._candidate_ready = True
                buys = f"rule {rule_title(strategy)}" if ETFS & set(allowed.allowed_symbols) else "after earnings reports"
                state = f"For {', '.join(allowed.allowed_symbols)}, {buys}, {'day and night' if allowed.night else 'only in the day'}."
            except ValueError as error:
                why = again or why_unfinished(document, error)
                self._candidate_told = (CHOOSE, again) if again and ETFS & set(scope["allowed_symbols"] or ()) else (
                    "Not complete yet" if why.endswith(" missing") else "Your limits",
                    "Save them again, their rule has changed" if again else why.split(". ")[0])  # Their form shows no rule.
                state = f"Not complete yet. {why}"
            self.candidate_limits.setText("\n".join((state, *limit_lines(
                {key: value for key, value in scope.items() if key.startswith("max_")}))))
            self._invalidate_review("Setup loaded")
            if self._failure_page == "broker":
                self._clear_banner()
        except (OSError, TypeError, ValueError, OverflowError, RecursionError) as error:
            self._candidate_document = None
            self._candidate_ready = False
            self.candidate_limits.setText("The limits could not be read.")
            self._log("info", f"{path}: {error}")
            self._show_error(not_read(error) if isinstance(error, OSError) else "This is not a setup of GRANDE", "Setup cannot be read")
        finally:
            self._refresh_controls()

    def _review_input_changed(self, *_args) -> None:
        self._invalidate_review("Session inputs changed")
        self._refresh_controls()

    def _choose_authorization(self) -> None:
        ask_file(self.setup_dialog, "Choose where your approval is saved",
                 Path(self.authorization_edit.text().strip() or self.data_dir / "mixed-authorization.json"), JSON,
                 lambda path, _overwrite: self.authorization_edit.setText(str(path)), save=True)

    def _choose_earnings_database(self) -> None:
        ask_file(self.setup_dialog, "Choose earnings observations", Path(self.earnings_edit.text().strip() or self.data_dir),
                 "SQLite databases (*.db *.sqlite);;All files (*)", lambda path: self.earnings_edit.setText(str(path)))
