"""The choice of an ETF rule for paper, for a comparison and for the broker setup: one row, and a window behind it."""

from __future__ import annotations

import json
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDialog,
    QFormLayout,
    QGridLayout,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QWidget,
)

from grande_alpha.configuration.atomic_files import write_text_atomic
from grande_alpha.execution.candidate_profile import check_live_rule
from grande_alpha.strategy.base import SETTINGS
from grande_alpha.strategy.mixed_portfolio import ETFS, approval_evidence
from grande_alpha.strategy.registry import (
    OUTDATED,
    STRATEGIES,
    StrategyProfile,
    load_strategy,
    parse_strategy,
    strategy_catalog,
    strategy_profile,
)
from grande_alpha.ui.file_window import ask_file, not_saved
from grande_alpha.ui.picture_window import PictureWindow, bring_up, quiet
from grande_alpha.ui.themes import fit_screen, level_labels

JSON = "JSON files (*.json)"
CHOOSE = "Choose a rule"


def rule_title(profile: StrategyProfile) -> str:
    return f"{profile.rule.label}, changed" if profile.changed else profile.rule.label


def evidence(profile: StrategyProfile) -> str:
    """What past prices say about this rule in a broker session, and from which move it buys there."""
    told = approval_evidence(ETFS, profile).removesuffix(approval_evidence((), profile)).strip()
    return f"{told} {profile.rule.buying}".strip()


def save_profile(window: PictureWindow, profile: StrategyProfile, tell: Callable[[str], None], then: str = "") -> None:
    """Write the rule into a file, and tell the window what came of it."""
    def write(path: Path, overwrite: bool) -> None:
        try:
            write_text_atomic(path, json.dumps(profile.as_dict(), indent=2, allow_nan=False) + "\n", overwrite=overwrite)
        except OSError as error:
            tell(not_saved(error))
        else:
            tell(f"Saved {path.name}. {then}".strip())

    ask_file(window, "Save this rule", window.owner.data_dir / f"{profile.name}.json", JSON, write, save=True)


class RuleWindow(PictureWindow):
    """Works on copies: until "Use" everything stays as it was. Not modal, so STOP stays within reach."""

    strip, tall = 170, .4

    def __init__(self, picker: StrategyPicker) -> None:
        super().__init__(picker.window(), "Rule", night=picker.night, page=True)
        self._picker = picker
        self.drafts = dict(picker.profiles)
        self.name = picker.profile.name if picker.profile else None
        self.fields = {}
        self.setMinimumSize(340, 440)
        fit_screen(self, 600, 820)
        self._list, self._settings = QWidget(), QWidget()
        rows = QGridLayout(self._list)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setVerticalSpacing(10)
        self._choices = QButtonGroup(self)
        self.buttons, self.line_of_choice = {}, quiet()  # Only the chosen one says what it does.
        self.line_of_choice.setContentsMargins(28, 0, 0, 6)
        self._offered = [rule["profile"]["name"] for rule in strategy_catalog() if not self._night or rule["live"]]
        for index, name in enumerate((*((None,) if picker.empty and not self._night else ()), *self._offered)):
            self.buttons[name] = button = QRadioButton()
            button.clicked.connect(lambda _checked=False, name=name: self._choose(name))
            self._choices.addButton(button)
            rows.addWidget(button, 2 * index, 0)
        self._form = QFormLayout(self._settings)
        self._form.setContentsMargins(0, 0, 0, 0)
        self._form.setVerticalSpacing(6)
        self._form.setHorizontalSpacing(20)
        self._form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.told, self.status = quiet(name=""), quiet()
        self.sheet.frame.insertWidget(0, self.told)
        self.sheet.box.addWidget(self._list)
        self.sheet.box.addWidget(self._settings)
        self.reset_button = QPushButton("Defaults")
        self.reset_button.setProperty("first", True)  # In line with the names of the settings.
        self.reset_button.setAutoDefault(False)
        self.reset_button.clicked.connect(self._reset)
        self.sheet.box.addWidget(self.reset_button, 0, Qt.AlignmentFlag.AlignLeft)
        self.sheet.box.addStretch()
        self.sheet.frame.addWidget(self.status)
        self.use_button, self.load_button, self.save_button = map(QPushButton, ("Use", "Load…", "Save…"))
        self.use_button.setObjectName("primary")
        self.use_button.clicked.connect(self.accept)
        self.load_button.clicked.connect(self._load)
        self.save_button.clicked.connect(self._save)
        self.set_actions(self.use_button, self.details_button, self.load_button, self.save_button)
        self._settings.hide()
        self._choose(self.name)

    def showEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        self._show_choice()
        self._begin()

    def _begin(self) -> None:
        """At the marked rule, or at the first setting. Qt would begin at STOP."""
        chosen = self.buttons.get(self.name) or next(iter(self.buttons.values()))
        parts = (chosen,) if self._settings.isHidden() else (self.interval, *self.fields.values(), self.details_button)
        next(part for part in parts if part.isEnabled()).setFocus()

    def _show_choice(self) -> None:
        if self.name in self.buttons:
            self.sheet.findChild(QScrollArea).ensureWidgetVisible(self.line_of_choice, 0, 40)

    def _profile(self) -> StrategyProfile | None:
        return self.drafts.get(self.name) or strategy_profile(self.name) if self.name else None

    def _choose(self, name: str | None) -> None:
        self.name = name
        self.status.clear()
        for index, (key, button) in enumerate(self.buttons.items()):
            title, line = self._picker.words(key, self.drafts.get(key))
            button.setText(title)
            button.setToolTip(line)
            button.setAccessibleDescription(line)
            if key == name:
                button.setChecked(True)
                self.line_of_choice.setText(f"{line}. {evidence(self._profile())}" if self._night else line)
                self._list.layout().addWidget(self.line_of_choice, 2 * index + 1, 0)
        self.line_of_choice.setVisible(name in self.buttons)
        self._tell()

    def _tell(self) -> None:
        """The list, or the settings of the chosen rule. A page has its own sheet, so its Details are the settings."""
        opened = self.name is not None and not self._settings.isHidden()
        self.large.setText("Settings" if opened else "Rule")
        self.told.setText(". ".join(self._picker.words(self.name, self.drafts.get(self.name))) if opened else
                          "QQQ up buys TQQQ, QQQ down buys SQQQ")
        self.reset_button.setVisible(opened and bool(self.fields))
        self.details_button.setText("Back" if opened else "Settings")
        self.offer(self.use_button, *([self.details_button] if self.name else ()),
                   self.save_button if opened else self.load_button)
        self.show_view({"kind": "live", "at": None} if self._night else {"kind": "print", "light": "none"},
                       f"{self.large.text()}. {self.told.text()}")

    def show_details(self, shown: bool) -> None:
        opened = self._settings.isHidden()
        if opened:
            self._fill()
        elif not self._take():
            return
        self._settings.setVisible(opened)
        self._list.setVisible(not opened)
        self._choose(self.name)
        self._begin()

    def _fill(self) -> None:
        while self._form.rowCount():
            self._form.removeRow(0)
        profile = self._profile()
        self.interval = QComboBox()
        self.interval.wheelEvent = lambda event: event.ignore()  # Scrolling the page must not edit it.
        for seconds in profile.rule.intervals:
            self.interval.addItem(f"{seconds // 60}-minute bars" if seconds else "Every price", seconds)
        self.interval.setCurrentIndex(self.interval.findData(profile.interval_seconds))
        self.interval.setEnabled(self.interval.count() > 1)
        self._form.addRow("Reads QQQ by", self.interval)
        self.fields = {}
        for key, value in profile.as_dict()["parameters"].items():
            self.fields[key] = field = QLineEdit(str(value))
            field.setMaxLength(32)
            self._form.addRow(SETTINGS[key], field)
        for before, after in pairwise((self.buttons[self.name], self.interval, *self.fields.values())):
            self.setTabOrder(before, after)  # Before Defaults, which was there first.
        for row in range(self._form.rowCount()):
            label, field = (self._form.itemAt(row, role).widget() for role in (QFormLayout.ItemRole.LabelRole, QFormLayout.ItemRole.FieldRole))
            field.setAccessibleName(label.text())
        if profile.rule.components:
            self._form.addRow(quiet(f"Voting: {', '.join(STRATEGIES[key].label for key in profile.rule.components)}"))
        level_labels(self._form, beside=True)

    def _reset(self) -> None:
        """Back to the settings that the rule came with; the size of the bars stays."""
        self.drafts[self.name] = strategy_profile(self.name, interval_seconds=self.interval.currentData())
        self._fill()
        self._choose(self.name)

    def read(self) -> StrategyProfile | None:
        """The settings as they stand in the fields, or nothing and what is wrong with them."""
        document = self._profile().as_dict()
        document["interval_seconds"] = self.interval.currentData()
        self.status.clear()
        for key, field in self.fields.items():
            text, kind = field.text().strip(), type(document["parameters"][key])
            try:
                document["parameters"][key] = kind(text)
            except (ValueError, OverflowError):  # A comma is refused: "1,000" would be read as 1.
                self.status.setText(f"{SETTINGS[key]}: " + ("enter a whole number" if kind is int else
                                                            "use a point, for example 1.5" if "," in text else "enter a number"))
                field.setFocus()
                return None
        try:
            return parse_strategy(document)
        except ValueError as error:
            self.status.setText(str(error))
            return None

    def _take(self) -> bool:
        """Keep what stands in the open settings; false while it is not valid."""
        if self._settings.isHidden():
            return True
        if (profile := self.read()) is None:
            return False
        if profile != self._profile():
            self.drafts[self.name] = profile
        return True

    def accept(self) -> None:
        if not self._picker.isEnabled():
            self.status.setText("Not now: it runs with the older rule")
        elif self.name not in self.buttons:
            self.status.setText(CHOOSE)
        elif self._take():
            try:
                if self._night:
                    check_live_rule(self._profile())
            except ValueError as error:
                self.status.setText(str(error))
            else:
                super().accept()

    def _save(self) -> None:
        if self._take():
            self._choose(self.name)
            save_profile(self, self._profile(), self.status.setText, "Press Use to take it.")

    def _load(self) -> None:
        ask_file(self, "Load a rule", self.owner.data_dir, JSON, self.load)

    def load(self, path: Path) -> None:
        self.status.setToolTip("")
        try:
            profile = load_strategy(path)
        except (OSError, ValueError, RecursionError) as error:
            told = "it was saved by another version" if str(error) == OUTDATED else "this is not a rule of GRANDE"
            self.status.setText(f"Not loaded: {told}")
            self.status.setToolTip(str(error))
            return
        if profile.name not in self._offered:
            self.status.setText(f"Not loaded: {profile.rule.label} is for paper only")
            return
        self.drafts[profile.name] = profile
        self._choose(profile.name)
        self._show_choice()
        self.status.setText(f"Loaded {path.name}, not in use yet")


class StrategyPicker(QWidget):
    """The rule in use. `empty` is the name and the line of a choice without any of these rules.

    At night it is that of the broker setup: only the rules for real money, and one of them has to be chosen.
    """

    changed = Signal()

    def __init__(self, *, empty: tuple[str, str] | None = None, profile: StrategyProfile | None = None, night: bool = False) -> None:
        super().__init__()
        self.empty, self.night, self.profile = empty, night, None
        self.profiles: dict[str, StrategyProfile] = {}  # Edited or loaded ones; every other rule has its defaults.
        self._editor = None
        self.title_label, self.what = quiet(name="ruleName"), quiet()
        self.title_label.setWordWrap(False)
        self.edit = QPushButton("Change")
        self.edit.setAccessibleName("Change the rule")
        self.edit.setAutoDefault(False)
        self.edit.clicked.connect(self._edit)
        self.setFocusProxy(self.edit)
        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setHorizontalSpacing(14)
        layout.setVerticalSpacing(2)
        layout.setColumnStretch(2, 1)
        layout.addWidget(self.title_label, 0, 0)
        layout.addWidget(self.what, 1, 0, 1, 3)
        self._place_edit()
        if profile:
            self.set_profile(profile)
        else:
            self._select(None if empty else next(iter(STRATEGIES)))

    def _place_edit(self) -> None:
        """Beside the name, or below everything where that has no room."""
        beside = self.title_label.sizeHint().width() + self.edit.sizeHint().width() + 2 * 14 <= self.width()
        self.layout().addWidget(self.edit, *((0, 1) if beside else (2, 0, 1, 2)), Qt.AlignmentFlag.AlignLeft)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        self._place_edit()

    def words(self, name: str | None, profile: StrategyProfile | None) -> tuple[str, str]:
        """The name of a rule, with a word when its settings are not the ones it came with, and what it does."""
        if name is None:
            return self.empty
        rule, profile = STRATEGIES[name], profile or strategy_profile(name)
        bars = f". {profile.interval_seconds // 60}-minute bars" if profile.interval_seconds > 60 else ""
        return rule_title(profile), rule.what + bars

    def for_bars(self, seconds: int) -> StrategyProfile | None:
        """The rule for prices in bars of this size. An edited or loaded rule is never adapted to them."""
        profile = self.profile
        if profile is None or profile.interval_seconds in (0, seconds):
            return profile
        if profile.name in self.profiles:
            raise ValueError(f"These are {seconds // 60}-minute prices, the rule uses {profile.interval_seconds // 60}-minute bars")
        return strategy_profile(profile.name, interval_seconds=seconds)

    def _select(self, name: str | None) -> None:
        self.profile = (self.profiles.get(name) or strategy_profile(name)) if name else None
        for label, text in zip((self.title_label, self.what), self.words(name, self.profile), strict=True):
            label.setText(text)
        self.what.setVisible(bool(self.what.text()) and not (self.night and name))  # The window behind Change says more.
        self.setToolTip(self.profile.label if self.profile else "")
        self._place_edit()
        self.changed.emit()

    def set_profile(self, profile: StrategyProfile) -> None:
        self.profiles[profile.name] = profile
        self._select(profile.name)

    def resume_edit(self, told: str = "First press Use, or close this window") -> bool:
        """Never act on an older rule behind an open draft: show the draft instead, and say what it waits for."""
        if self._editor is None:
            return False
        self._editor.status.setText(told)
        bring_up(self._editor)
        return True

    def _edit(self) -> None:
        if self.resume_edit(""):
            return
        self._editor = RuleWindow(self)
        self._editor.finished.connect(self._finished)
        self._editor.finished.connect(self._editor.deleteLater)
        self.resume_edit("")

    def _finished(self, result: int) -> None:
        window, self._editor = self._editor, None
        if result == QDialog.DialogCode.Accepted:
            self.profiles = window.drafts
            self._select(window.name)

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt API
        """An open draft goes with its page and comes back with it."""
        if self._editor is not None and not event.spontaneous():
            self._editor.hide()
        super().hideEvent(event)

    def showEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        if self._editor is not None:
            self._editor.show()
