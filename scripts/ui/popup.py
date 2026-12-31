"""More about one thing of a page, in a small window of its own."""

from __future__ import annotations

from collections.abc import Callable, Iterable

from PySide6.QtWidgets import QDialog, QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from grande_alpha.ui.page import Part, dress
from grande_alpha.ui.picture_window import scrolled, stop_seal
from grande_alpha.ui.themes import current_theme, stylesheet


class Popup(QDialog):
    """Beside the window and never modal, with STOP. It follows what it is told while it is open. `theme` as for a page."""

    def __init__(self, owner, title: str, make: Callable[..., Iterable[QWidget]], theme: str = "night") -> None:
        super().__init__(owner)
        self._theme, self.shown = theme, Part(make)
        self.setObjectName("popup")
        self.setWindowTitle(title)
        self.setMinimumSize(340, 430)
        if theme:
            self.setStyleSheet(stylesheet(theme))
        self.area, column = scrolled(title)
        column.setContentsMargins(16, 16, 16, 24)
        column.addWidget(self.shown)
        column.addStretch()
        close, seal = QPushButton("Close"), stop_seal(self, owner)
        close.setAutoDefault(False)
        close.clicked.connect(self.reject)
        foot = QHBoxLayout()
        foot.setContentsMargins(18, 14, 24, 17)
        for part in (close, seal):
            foot.addWidget(part)
        foot.insertStretch(1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.area, 1)
        layout.addLayout(foot)

    def tell(self, *told) -> None:
        dress(self.area, self._theme or current_theme())
        self.shown.tell(*told)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.setFocus()  # Qt would go to a button.
