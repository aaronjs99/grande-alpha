"""Prepare local session candidates; this dialog has no worker or broker access."""

from __future__ import annotations

import copy
import re
from datetime import datetime
from pathlib import Path

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from grande_alpha.data.earnings import _number
from grande_alpha.execution.candidate_profile import (
    SESSION_FIELDS,
    candidate_template,
    check_candidate_entries,
    check_candidate_shape,
    example_candidate,
    save_candidate_document,
)
from grande_alpha.ui.themes import fit_screen, level_labels

# A field in an accepted 64 KiB candidate must fit without silent truncation.
MAX_FIELD_CHARS = 65_536
DRAFT_NOTE = "An unfinished setup is saved as a draft. Complete it before the review."

POLICY_LABELS = {
    "max_invested_fraction": "Maximum invested fraction",
    "max_stock_fraction": "Maximum stock fraction",
    "max_etf_fraction": "Maximum ETF fraction",
    "max_single_stock_fraction": "Maximum single-stock fraction",
    "max_sector_fraction": "Maximum sector fraction",
    "max_gross_leverage_proxy": "Maximum leverage proxy",
    "volatility_floor": "Volatility floor",
    "max_daily_volatility": "Maximum daily volatility (funds: of QQQ)",
    "min_regime_confidence": "Minimum regime confidence",
    "max_spread_bps": "Maximum strategy spread (basis points)",
    "max_signal_age_seconds": "Maximum signal age (seconds)",
    "max_risk_age_days": "Maximum risk-data age (days)",
    "max_stock_holding_days": "Maximum stock holding (days)",
    "max_etf_holding_days": "Maximum ETF holding (days)",
    "rebalance_band_fraction": "Rebalance band fraction",
}

EARNINGS_LABELS = {
    "min_surprise_bps": "Minimum earnings surprise (basis points)",
    "min_momentum_bps": "Minimum post-earnings momentum (basis points)",
    "max_spread_bps": "Maximum earnings spread (basis points)",
    "max_event_age_days": "Maximum earnings age (days)",
    "max_quote_age_seconds": "Maximum earnings quote age (seconds)",
}


def _numeric(text: str, label: str, *, integer=False):
    if not text.strip():
        return None
    try:
        whole = re.fullmatch(r"[0-9]+", text.strip()) is not None
        if integer and not whole:
            raise ValueError()
        value = int(text) if whole else float(text)
        if integer:
            if value <= 0:
                raise ValueError()
        else:
            _number(value, label, positive=True)
        return value
    except (ValueError, OverflowError) as error:
        raise ValueError(
            f"{label}: enter a positive {'whole number' if integer else 'finite number'}"
        ) from error


class CandidateEditor(QDialog):
    def __init__(self, data_dir: Path, parent=None, *, document=None, source_path=None, example=False):
        super().__init__(parent)
        self.data_dir = Path(data_dir)
        self.source_path = Path(source_path).resolve() if source_path else None
        self.saved_path: Path | None = None
        self.original = copy.deepcopy(document if document is not None else candidate_template())
        check_candidate_shape(self.original)
        self.setWindowTitle("GRANDE · Prepare broker session")
        self.setMinimumSize(340, 440)
        fit_screen(self, 610, 730)
        layout = QVBoxLayout(self)
        note = QLabel("Set the limits here. You review and start the session afterwards.")
        note.setWordWrap(True)
        layout.addWidget(note)
        self._forms = []
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        self.inputs = {}
        form = self._page("Session")
        scope = self.original["scope"]
        for key, label, kind in SESSION_FIELDS:
            control = QLineEdit()
            control.setAccessibleName(label)
            control.setMaxLength(MAX_FIELD_CHARS)
            raw = scope[key]
            control.setText(
                ", ".join(raw)
                if kind == "symbols" and isinstance(raw, list)
                else ""
                if raw is None
                else str(raw)
            )
            control.setPlaceholderText(
                "Optional; blank means no expiry"
                if key == "expires_at"
                else "YYYY-MM-DDTHH:MM:SS±HH:MM"
                if kind == "time"
                else "Required"
            )
            control.textEdited.connect(lambda _text: self.status.setText(DRAFT_NOTE))  # An example's sums no longer hold.
            self.inputs[key] = control
            self._add_field(form, label, control)
            if key == "allowed_symbols":
                hint = QLabel("This list turns the live rules on. TQQQ and SQQQ are traded by the ETF rule, a stock only "
                              "after you enter its earnings report. Neither rule showed a clear advantage on past prices.")
                hint.setWordWrap(True)
                form.addRow(hint)
        self.recovery_unit = QComboBox()
        self.recovery_unit.wheelEvent = lambda event: event.ignore()  # Scrolling the page must not edit it.
        self.recovery_unit.addItems(("manual", "minutes", "hours", "days", "weeks", "months", "years"))
        if self.recovery_unit.findText(scope["loss_recovery_unit"]) < 0:
            raise ValueError("Unknown loss recovery unit")
        self.recovery_unit.setCurrentText(scope["loss_recovery_unit"])
        self.recovery_delay = QLineEdit(
            "" if scope["loss_recovery_delay"] is None else str(scope["loss_recovery_delay"])
        )
        self.recovery_delay.setMaxLength(MAX_FIELD_CHARS)
        self.recovery_delay.setAccessibleName("Loss recovery delay")
        self.recovery_delay.setPlaceholderText("Positive whole number for a timed delay")
        self.recovery_delay.setEnabled(self.recovery_unit.currentText() != "manual")
        self.recovery_unit.currentTextChanged.connect(
            lambda unit: self.recovery_delay.setEnabled(unit != "manual")
        )
        form.addRow("Loss recovery", self.recovery_unit)
        form.addRow("Recovery delay", self.recovery_delay)

        rules = self._page("Strategy")
        policy_note = QLabel("Existing research starting points. These are not optimized settings.")
        policy_note.setWordWrap(True)
        rules.addRow(policy_note)
        self.policy_inputs, self.earnings_inputs = {}, {}
        for group, labels, controls in (
            ("allocation_policy", POLICY_LABELS, self.policy_inputs),
            ("earnings_thresholds", EARNINGS_LABELS, self.earnings_inputs),
        ):
            if group == "earnings_thresholds":
                heading = QLabel("Earnings entry conditions")
                heading.setWordWrap(True)
                rules.addRow(heading)
            for key, label in labels.items():
                control = QLineEdit()
                raw = self.original[group][key]
                control.setText("" if raw is None else str(raw))
                control.setPlaceholderText("Required")
                control.setAccessibleName(label)
                control.setMaxLength(MAX_FIELD_CHARS)
                controls[key] = control
                self._add_field(rules, label, control)
        self.status = QLabel(DRAFT_NOTE)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        row = QHBoxLayout()
        self.example_button = QPushButton("Fill example")
        self.example_button.setAutoDefault(False)
        self.example_button.setDefault(False)
        self.example_button.clicked.connect(self.apply_example)
        row.addWidget(self.example_button)
        row.addStretch()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        self.save_button = QPushButton("Save setup…")
        self.save_button.setObjectName("primary")
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(self._choose_save)
        row.addWidget(self.save_button)
        layout.addLayout(row)
        if example:
            self.apply_example()

    def _page(self, title):
        page = QWidget()
        form = QFormLayout(page)
        form.setVerticalSpacing(10)
        form.setHorizontalSpacing(12)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self._forms.append(form)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(page)
        self.tabs.addTab(scroll, title)
        return form

    def resizeEvent(self, event):  # noqa: N802 - Qt API
        for form in getattr(self, "_forms", ()):
            form.setRowWrapPolicy(
                QFormLayout.RowWrapPolicy.WrapAllRows
                if self.width() < 480
                else QFormLayout.RowWrapPolicy.WrapLongRows
            )
            # Preserve the styled field height when rows wrap after a resize.
            for row in range(form.rowCount()):
                item = form.itemAt(row, QFormLayout.ItemRole.FieldRole)
                if item is not None and item.widget() is not None:
                    control = item.widget()
                    control.ensurePolished()
                    control.setMinimumHeight(control.sizeHint().height())
            level_labels(form, beside=self.width() >= 480)
        super().resizeEvent(event)

    @staticmethod
    def _add_field(form, text, control):
        label = QLabel(text)
        label.setWordWrap(True)
        label.setBuddy(control)
        form.addRow(label, control)

    def apply_example(self):
        """Visible illustrative values, never an account choice or an approval."""
        example = example_candidate()
        for key, value in example["scope"].items():
            if key in self.inputs and key not in {"account_number", "allowed_symbols"}:
                self.inputs[key].setText(str(value))
        for key, value in example["earnings_thresholds"].items():
            self.earnings_inputs[key].setText(str(value))
        self.recovery_unit.setCurrentText("manual")
        self.recovery_delay.clear()
        self.status.setText(
            "Example: $10 per order · $100 exposure · $5 daily loss stop · 1 hour. "
            "Choose your account and symbols, then check every setting in Review."
        )

    def _document(self):
        document = copy.deepcopy(self.original)
        scope = document["scope"]
        for key, label, kind in SESSION_FIELDS:
            text = self.inputs[key].text().strip()
            if kind in {"number", "integer"}:
                scope[key] = _numeric(text, label, integer=kind == "integer")
            elif kind == "symbols":
                scope[key] = [item.upper() for item in re.split(r"[\s,]+", text) if item]
            elif kind == "time" and text:
                try:
                    instant = datetime.fromisoformat(text)
                    if instant.tzinfo is None or instant.utcoffset() is None:
                        raise ValueError()
                    scope[key] = instant.isoformat()
                except ValueError as error:
                    raise ValueError(f"{label}: include a valid time zone offset") from error
            else:
                scope[key] = text or None
        scope["loss_recovery_unit"] = self.recovery_unit.currentText()
        scope["loss_recovery_delay"] = (
            None
            if scope["loss_recovery_unit"] == "manual"
            else _numeric(self.recovery_delay.text(), "Recovery delay", integer=True)
        )
        for group, labels, controls in (
            ("allocation_policy", POLICY_LABELS, self.policy_inputs),
            ("earnings_thresholds", EARNINGS_LABELS, self.earnings_inputs),
        ):
            document[group] = {
                key: _numeric(control.text(), labels[key]) for key, control in controls.items()
            }
        check_candidate_entries(document)
        return document

    def save_to(self, target: Path, *, overwrite=False):
        document = self._document()
        self.saved_path = save_candidate_document(
            target, document, source_path=self.source_path, overwrite=overwrite
        )

    def _choose_save(self):
        default = self.data_dir / "session-candidate.json"
        if self.source_path is not None:
            default = self.source_path.with_name(f"{self.source_path.stem}-edited.json")
        path, _ = QFileDialog.getSaveFileName(
            self, "Save session setup", str(default), "JSON files (*.json)",
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if not path:
            return
        target = Path(path)
        overwrite = False
        if target.exists() and (self.source_path is None or target.resolve() != self.source_path):
            overwrite = (
                QMessageBox.question(
                    self,
                    "Replace this setup?",
                    f"Replace {target.name}?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                == QMessageBox.StandardButton.Yes
            )
            if not overwrite:
                return
        try:
            self.save_to(target, overwrite=overwrite)
        except (OSError, TypeError, ValueError) as error:
            self.status.setText(f"Not saved: {error}")
            return
        self.accept()
