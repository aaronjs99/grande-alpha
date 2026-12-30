"""The strategy that something uses: one row with its name and the way to the page Strategy, where it is chosen. And the files of rules."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QGridLayout, QPushButton, QWidget

from grande_alpha.configuration.atomic_files import write_text_atomic
from grande_alpha.strategy.choices import CHOICES, CONFIDENCE, in_words
from grande_alpha.strategy.registry import OUTDATED, StrategyProfile, load_strategy, strategy_profile
from grande_alpha.ui.file_window import ask_file, not_saved
from grande_alpha.ui.picture_window import PictureWindow, quiet

JSON = "JSON files (*.json)"
CHOOSE = "Choose a strategy"


def rule_title(profile: StrategyProfile) -> str:
    return f"{profile.rule.label}, changed" if profile.changed else profile.rule.label


def save_profile(window: PictureWindow, profile: StrategyProfile, tell: Callable[[str], None]) -> None:
    """Write the rule into a file, and tell the window what came of it."""
    def write(path: Path, overwrite: bool) -> None:
        try:
            write_text_atomic(path, json.dumps(profile.as_dict(), indent=2, allow_nan=False) + "\n", overwrite=overwrite)
        except OSError as error:
            tell(not_saved(error))
        else:
            tell(f"Saved {path.name}")

    ask_file(window, "Save this rule", window.owner.data_dir / f"{profile.name}.json", JSON, write, save=True)


def read_rule(path: Path, *, live: bool) -> StrategyProfile:
    """The rule in a file. With `live` it is for real money, and only the rules that may trade it are taken."""
    try:
        profile = load_strategy(path)
    except (OSError, ValueError, RecursionError) as error:
        told = "it was saved by another version" if str(error) == OUTDATED else "this is not a rule of GRANDE"
        raise ValueError(f"Not opened: {told}") from error
    if live and not profile.rule.live:
        raise ValueError(f"Not opened: {profile.rule.label} is for paper only")
    return profile


class RuleRow(QWidget):
    """The strategy in use. `empty` is the name and the line of a choice without any of these rules. `wanted` asks for the page to change it,
    and `confidence` is that of the setup, for which the numbers are shown."""

    changed, wanted = Signal(), Signal()

    def __init__(self, *, empty: tuple[str, str] | None = None, profile: StrategyProfile | None = None, confidence: float = CONFIDENCE) -> None:
        super().__init__()
        self.empty, self.profile, self._confidence = empty, None, confidence
        self.title_label, self.what = quiet(name="ruleName"), quiet()
        self.title_label.setWordWrap(False)
        self.edit = QPushButton("Change")
        self.edit.setAccessibleName("Change the strategy")
        self.edit.setAutoDefault(False)
        self.edit.clicked.connect(lambda: self.wanted.emit())
        self.setFocusProxy(self.edit)
        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setHorizontalSpacing(14)
        layout.setVerticalSpacing(2)
        layout.setColumnStretch(2, 1)
        layout.addWidget(self.title_label, 0, 0)
        layout.addWidget(self.what, 1, 0, 1, 3)
        self._show(profile)

    def _place_edit(self) -> None:
        """Beside the name, or below everything where that has no room."""
        beside = self.title_label.sizeHint().width() + self.edit.sizeHint().width() + 2 * 14 <= self.width()
        self.layout().addWidget(self.edit, *((0, 1) if beside else (2, 0, 1, 2)), Qt.AlignmentFlag.AlignLeft)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        self._place_edit()

    def _show(self, profile: StrategyProfile | None) -> None:
        self.profile = profile
        title, line = self.empty or ("", "")
        if profile:
            bars = f"{profile.interval_seconds // 60}-minute bars" if profile.interval_seconds > 60 else ""
            title, line = rule_title(profile), ", ".join(filter(None, (CHOICES[profile.name].few, *in_words(profile, self._confidence).split(", ")[1:], bars)))
        for label, text in ((self.title_label, title), (self.what, line)):
            label.setText(text)
        self.what.setVisible(bool(line))
        self.setToolTip(profile.label if profile else "")
        self._place_edit()

    def set_profile(self, profile: StrategyProfile | None) -> None:
        if profile != self.profile:
            self._show(profile)
            self.changed.emit()

    def for_bars(self, seconds: int) -> StrategyProfile | None:
        """The rule for prices in bars of this size. One whose settings the owner has chosen is never adapted to them."""
        profile = self.profile
        if profile is None or profile.interval_seconds in (0, seconds):
            return profile
        if profile != strategy_profile(profile.name):
            raise ValueError(f"These are {seconds // 60}-minute prices, the rule uses {profile.interval_seconds // 60}-minute bars")
        return strategy_profile(profile.name, interval_seconds=seconds)
