"""Reusable presentation components for the local session window."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFrame,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from grande_alpha.ui.candidate_editor import EARNINGS_LABELS, POLICY_LABELS, SESSION_FIELDS
from grande_alpha.ui.strategy_picker import parameter_label
from grande_alpha.ui.themes import fit_screen


def display_value(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True)
    except (TypeError, ValueError):
        return str(value)


def _moment(value: Any, missing: str) -> str:
    try:
        at = datetime.fromisoformat(value)
        # Not %p: many languages have no word for it, and 9 in the morning would look like 9 in the evening.
        return f"{at:%a, %b %d, %Y at %I:%M:%S} {'AM' if at.hour < 12 else 'PM'}, {at.tzname()}" if at.utcoffset() is not None else value
    except (TypeError, ValueError):
        return str(value or missing)


def _named(values: Any, labels: dict[str, str]) -> list[str]:
    """The values in the order and words of the setup form; an unknown one keeps its own name."""
    values = values or {}
    return [f"  {labels.get(key, key.replace('_', ' '))}: {display_value(values[key])}"
            for key in (*(key for key in labels if key in values), *sorted(set(values) - set(labels)))]


def review_text(review: dict[str, Any]) -> str:
    """Render reviewed terms using only the masked account value."""
    lines = [
        f"Account: {review.get('account_masked') or 'Not reported'}",
        f"Symbols: {', '.join(review.get('allowed_symbols') or ()) or 'None'}",
        f"Starts: {_moment(review.get('starts_at'), 'Not reported')}",
        f"Expires: {_moment(review.get('expires_at'), 'No expiry reported')}",
        "",
        "Limits",
        *_named(review.get("limits"), {key: label for key, label, _kind in SESSION_FIELDS}),
    ]
    recovery = review.get("loss_recovery") or {}
    if recovery.get("unit") == "manual":
        recovery_text = "  Purchases stay off until you run `session recovery-ack` in the command line"
    elif recovery.get("unit"):
        recovery_text = f"  Delay: {recovery.get('delay')} {recovery.get('unit')}"
    else:
        recovery_text = "  Not reported"
    lines.extend(("", "After the daily loss stop", recovery_text))
    strategy = review.get("strategy")
    if strategy:
        params = strategy["parameters"]
        lines.extend(("", "ETF strategy", review.get("strategy_label") or strategy["name"],
                      *_named(params, {key: parameter_label(key) for key in params})))
        if strategy.get("components"):
            lines.extend(("Component versions", *_named(strategy["components"], {})))
    lines.extend(("", "Allocation and risk limits", *_named(review.get("allocation_policy"), POLICY_LABELS)))
    lines.extend(("", "Earnings reports", *_named(review.get("earnings_thresholds"), EARNINGS_LABELS)))
    lines.extend(("", f"Fingerprint of these terms: {review.get('scope_digest') or 'Missing'}"))
    return "\n".join(lines)


class StatusCard(QFrame):
    """Responsive status tile with selectable value text."""

    def __init__(self, title: str, value: str = "—") -> None:
        super().__init__()
        self.setObjectName("card")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(78)
        self.setMaximumHeight(104)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 9, 12, 10)
        layout.setSpacing(2)
        title_label = QLabel(title)
        title_label.setObjectName("cardTitle")
        self.value = QLabel(value)
        self.value.setObjectName("cardValue")
        self.value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.value.setMinimumWidth(0)
        self.value.setWordWrap(True)
        layout.addWidget(title_label)
        layout.addWidget(self.value)


class StartApprovalDialog(QDialog):
    """Request typed approval for one exact, worker-reviewed session scope."""

    def __init__(self, parent: QWidget, review: dict[str, Any]) -> None:
        super().__init__(parent)
        self.review = review
        self.phrase = f"AUTHORIZE {review['scope_digest']}"
        self.setWindowTitle("Approve this exact session")
        self.setModal(True)
        self.setMinimumSize(340, 400)
        fit_screen(self, 660, 560)
        layout = QVBoxLayout(self)

        title = QLabel("Real-money approval")
        title.setObjectName("dialogTitle")
        layout.addWidget(title)
        summary = QPlainTextEdit(review_text(review))
        summary.setReadOnly(True)
        summary.setMinimumHeight(88)
        summary.setAccessibleName("Complete worker-reviewed session terms")
        layout.addWidget(summary, 3)
        # Detailed evidence can be long. Keep the trade warning and action in sight.
        if review.get("evidence"):
            evidence = QLabel(review["evidence"])
            evidence.setTextFormat(Qt.TextFormat.PlainText)
            evidence.setWordWrap(True)
            evidence.setAlignment(Qt.AlignmentFlag.AlignTop)
            area = QScrollArea()
            area.setAccessibleName("Evidence for the selected rules")
            area.setFrameShape(QFrame.Shape.NoFrame)
            area.setWidgetResizable(True)
            area.setWidget(evidence)
            area.setMinimumHeight(56)
            layout.addWidget(area, 2)
        warning = QLabel(
            "STOP blocks new orders. Sent orders can still fill."
            + ("\nThis replaces your earlier approval." if review.get("replaces_approval") else "")
        )
        warning.setWordWrap(True)
        layout.addWidget(warning)

        prompt = QPlainTextEdit(self.phrase)
        prompt.setAccessibleName("Exact phrase to enter")
        prompt.setReadOnly(True)
        prompt.setFixedHeight(3 * prompt.fontMetrics().lineSpacing() + 18)
        layout.addWidget(prompt)
        self.entry = QLineEdit()
        self.entry.setAccessibleName("Exact session approval phrase")
        self.entry.setPlaceholderText("Enter the exact phrase above")
        layout.addWidget(self.entry)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        # An Ok button would become the default; Enter must never start real-money trading.
        self.approve_button = buttons.addButton("Approve and start", QDialogButtonBox.ButtonRole.ApplyRole)
        self.approve_button.clicked.connect(self.accept)
        for button in buttons.buttons():
            button.setAutoDefault(False)
        self.approve_button.setObjectName("primary")
        self.approve_button.setEnabled(False)
        self.entry.textChanged.connect(
            lambda text: self.approve_button.setEnabled(text.strip() == self.phrase)
        )
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
