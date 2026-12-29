"""Candidate, limit, and local authorization-file setup for the desktop."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt

from grande_alpha.configuration.json_inputs import load_json
from grande_alpha.execution.candidate_profile import check_candidate_entries, validate_candidate
from grande_alpha.execution.situation import may_trade
from grande_alpha.strategy.mixed_portfolio import ETFS
from grande_alpha.ui.candidate_editor import CandidateEditor, read_setup, why_unfinished
from grande_alpha.ui.file_window import ask_file, not_read
from grande_alpha.ui.picture_window import bring_up
from grande_alpha.ui.session_components import limit_lines
from grande_alpha.ui.strategy_picker import CHOOSE, JSON, rule_title


class SessionSetup:
    def _resume_limits(self) -> bool:
        """An open form of the limits comes first: what is chosen beside it would be lost with its Save."""
        if self._candidate_editor is None:
            return False
        bring_up(self._candidate_editor)
        return True

    def _edit_candidate(self, *, new: bool) -> None:
        if self._resume_limits():
            return
        try:
            dialog = CandidateEditor(self.setup_file, self, document=None if new else self._candidate_document, example=new, in_use=self._terms_fixed)
        except (TypeError, ValueError) as error:
            self._log("info", f"{self.candidate_edit.text()}: {error}")
            self._candidate_document, self._candidate_ready = None, False
            self._show_error("This file cannot be edited, set new limits", "Setup could not be read")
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
        dialog.show()  # Not modal: STOP must stay within reach.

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
                state = f"For {', '.join(allowed.allowed_symbols)}, {buys}."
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
            self._show_error(not_read(error) if isinstance(error, OSError) else "This is not a setup of GRANDE", "Setup could not be read")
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
