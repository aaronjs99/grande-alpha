"""STOP: the one red thing in every window."""

from __future__ import annotations

from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QPushButton, QSizePolicy


class StopSeal(QPushButton):
    """A red seal with a fine line inside. It is always 78 pixels large and always in the lower right corner."""

    def __init__(self, parent=None) -> None:
        super().__init__("STOP", parent)
        self.setObjectName("stopAgent")
        self.setAccessibleName("Stop trading and paper research")
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(255, 255, 255, 215 if self.isEnabled() else 90), 2.5 if self.hasFocus() else 1.2))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(5.5, 5.5, -5.5, -5.5), 5, 5)
