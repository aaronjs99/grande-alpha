"""One local-only ETF profile editor for comparison, paper and broker setup."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from grande_alpha.configuration.atomic_files import write_text_atomic
from grande_alpha.strategy.registry import (
    STRATEGIES,
    StrategyProfile,
    load_strategy,
    parse_strategy,
    strategy_profile,
)
from grande_alpha.ui.themes import fit_screen


def save_profile(parent, profile: StrategyProfile) -> None:
    path, _ = QFileDialog.getSaveFileName(parent, "Save ETF strategy", f"{profile.name}.json", "JSON (*.json)")
    if not path:
        return
    try:
        write_text_atomic(Path(path), json.dumps(profile.as_dict(), indent=2, allow_nan=False) + "\n")
    except OSError as exc:
        QMessageBox.warning(parent, "Choose a new strategy file", str(exc))


def parameter_label(key: str) -> str:
    label = key.replace("_", " ").capitalize().replace("ema", "EMA").replace(" bps", " (bps)")
    return label.replace(" minutes", " (min)").replace("Warmup", "Warm-up").replace("Ensemble min votes", "Min votes")


class ProfileDialog(QDialog):
    """Work on a copy. Cancel always preserves the selected profile."""

    def __init__(self, profile: StrategyProfile, parent=None):
        super().__init__(parent)
        self.profile = profile
        self.setWindowTitle(f"{profile.rule.label} v{profile.rule.version}")
        self.setMinimumSize(310, 280)
        fit_screen(self, 440, 540)
        box = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        form = QFormLayout(body)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.interval = QComboBox()
        self.interval.wheelEvent = lambda event: event.ignore()
        self.interval.setAccessibleName("Strategy input")
        for value in profile.rule.intervals:
            self.interval.addItem(f"{value // 60}m bars" if value else "Quotes", value)
        self.interval.setCurrentIndex(self.interval.findData(profile.interval_seconds))
        self.interval.setEnabled(self.interval.count() > 1)
        form.addRow("Input", self.interval)
        self.fields = {}
        for key, value in profile.as_dict()["parameters"].items():
            control = QLineEdit(str(value))
            control.setMaxLength(32)
            control.setAccessibleName(parameter_label(key))
            self.fields[key] = control
            form.addRow(parameter_label(key), control)
        if profile.rule.components and "ensemble_min_votes" in self.fields:
            self.fields["ensemble_min_votes"].setToolTip(", ".join(STRATEGIES[key].label for key in profile.rule.components))
        scroll.setWidget(body)
        box.addWidget(scroll)
        self.message = QLabel()
        self.message.hide()
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        box.addWidget(self.message)
        actions = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        actions.accepted.connect(self.accept)
        actions.rejected.connect(self.reject)
        self.save = QPushButton("Save…")
        self.save.clicked.connect(self._save)
        actions.addButton(self.save, QDialogButtonBox.ButtonRole.ActionRole)
        box.addWidget(actions)

    def read(self) -> StrategyProfile | None:
        self.message.hide()
        doc = self.profile.as_dict()
        doc["interval_seconds"] = self.interval.currentData()
        for key, field in self.fields.items():
            try:
                doc["parameters"][key] = type(doc["parameters"][key])(field.text().strip().replace(",", "."))
            except (ValueError, OverflowError):
                self.message.setText(f"Check {parameter_label(key)}")
                self.message.show()
                field.setFocus()
                return None
        try:
            return parse_strategy(doc)
        except ValueError as exc:
            self.message.setText(str(exc))
            self.message.show()
            return None

    def accept(self):
        if profile := self.read():
            self.profile = profile
            super().accept()

    def _save(self):
        if profile := self.read():
            save_profile(self, profile)


class StrategyPicker(QWidget):
    changed = Signal()

    def __init__(self, *, empty: str | None = None, profile: StrategyProfile | None = None):
        super().__init__()
        self._profiles = {}
        self._editor = None
        self._interval = None
        self.profile = None
        self.combo = QComboBox()
        self.combo.wheelEvent = lambda event: event.ignore()
        self.combo.setAccessibleName("ETF strategy")
        self.combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.combo.setMinimumWidth(90)
        if empty is not None:
            self.combo.addItem(empty, None)
        for name in STRATEGIES:
            self.combo.addItem(strategy_profile(name).label, name)
        self.edit = QPushButton("Edit…")
        self.edit.setAccessibleName("Edit or save ETF profile")
        self.edit.clicked.connect(self._edit)
        self.load = QPushButton("Load…")
        self.load.setAccessibleName("Load ETF strategy JSON")
        self.load.clicked.connect(self._load)
        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setColumnStretch(0, 1)
        self._stacked = None
        self._arrange(False)
        self.combo.currentIndexChanged.connect(self._select)
        if profile:
            self.set_profile(profile)
        else:
            self._select()

    def _arrange(self, stacked):
        if stacked == self._stacked:
            return
        self._stacked = stacked
        layout = self.layout()
        for widget in (self.combo, self.edit, self.load):
            layout.removeWidget(widget)
        layout.addWidget(self.combo, 0, 0, 1, 3 if stacked else 1)
        layout.addWidget(self.edit, int(stacked), 1)
        layout.addWidget(self.load, int(stacked), 2)
        self.setMinimumHeight(layout.sizeHint().height())

    def resizeEvent(self, event):  # noqa: N802 - Qt API
        super().resizeEvent(event)
        self._arrange(event.size().width() < 430)

    def _default(self, name: str) -> StrategyProfile:
        seconds = self._interval if self._interval in STRATEGIES[name].intervals else None
        return strategy_profile(name, interval_seconds=seconds)

    def suggest_interval(self, seconds: int | None) -> None:
        """Adapt untouched defaults to a cache. Never rewrite an edited or imported rule."""
        self._interval = seconds
        for name in STRATEGIES:
            if name not in self._profiles:
                self.combo.setItemText(self.combo.findData(name), self._default(name).label)
        if self.combo.currentData() not in self._profiles:
            self._select()

    def _select(self):
        if self._editor is not None:
            self._editor.reject()
        name = self.combo.currentData()
        self.profile = (self._profiles.get(name) or self._default(name)) if name else None
        self.edit.setEnabled(self.profile is not None)
        self.combo.setToolTip(self.profile.label if self.profile else self.combo.currentText())
        self.changed.emit()

    def set_profile(self, profile: StrategyProfile):
        self._profiles[profile.name] = profile
        index = self.combo.findData(profile.name)
        self.combo.setItemText(index, profile.label + (" *" if profile != self._default(profile.name) else ""))
        if index == self.combo.currentIndex():
            self._select()
        else:
            self.combo.setCurrentIndex(index)

    def resume_edit(self) -> bool:
        """Keep STOP accessible, but never act on an older rule behind an open draft."""
        if self._editor is None:
            return False
        self._editor.show()
        self._editor.raise_()
        self._editor.activateWindow()
        return True

    def _edit(self):
        if self.profile is None or self.resume_edit():
            return
        self._editor = ProfileDialog(self.profile, self)
        self._editor.finished.connect(self._finished)
        self._editor.finished.connect(self._editor.deleteLater)
        self.resume_edit()

    def _finished(self, result):
        dialog, self._editor = self._editor, None
        if result == QDialog.DialogCode.Accepted and self.isEnabled():
            self.set_profile(dialog.profile)

    def hideEvent(self, event):  # noqa: N802 - Qt API
        if self._editor is not None:
            self._editor.reject()
        super().hideEvent(event)

    def _load(self):
        if self.resume_edit():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Load ETF strategy", "", "JSON (*.json)")
        if path:
            try:
                self.set_profile(load_strategy(Path(path)))
            except (OSError, ValueError, RecursionError) as exc:
                QMessageBox.warning(self, "Could not load strategy", str(exc))
