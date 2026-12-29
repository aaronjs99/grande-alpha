"""The widget that shows a view of the scene and lets only the small parts move that live."""

from __future__ import annotations

import logging

from PySide6.QtCore import QElapsedTimer, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QPainter, QPixmap, QRegion
from PySide6.QtWidgets import QWidget

from grande_alpha.ui import scene


def less_movement():
    """Whether the system asks for less movement; Qt before 6.11 cannot say it."""
    hints = getattr(QGuiApplication.styleHints(), "accessibility", None)
    motion = getattr(hints(), "motionPreference", None) if hints else None
    return motion is not None and motion() == Qt.MotionPreference.ReducedMotion


class SceneView(QWidget):
    """Paints the still picture when the view or the size changes. Its owner sets the accessible name, which says it in words."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self._view, self._checked = dict(scene.VIEW), None
        self._still, self._drawn = QPixmap(), None
        self._moved = []
        self._clock = QElapsedTimer()
        self._clock.start()
        self._steps = QTimer(self, interval=60)
        self._steps.timeout.connect(self._step)
        self._settled = QTimer(self, interval=120, singleShot=True)
        self._settled.timeout.connect(self.update)

    def set_view(self, view) -> None:
        """Show this view (scene.VIEW names its keys)."""
        self._view = scene.VIEW | view
        self.update()
        self._watch()

    def place(self) -> dict:
        return scene.place(self._view, self.width(), self.height())

    def ring(self) -> None:
        """One ring from the light: something was checked now."""
        self._checked = self._seconds()

    def _seconds(self):
        return self._clock.elapsed() / 1000

    def _now(self):
        return self._view | {"pulse": None if self._checked is None else self._seconds() - self._checked}

    def _watch(self) -> None:
        """Move only what can be seen."""
        seen = self.isVisible() and not self.window().isMinimized() and not less_movement()
        self._moved = scene.moving(self._now(), self.width(), self.height()) if seen else []
        if not self._moved:
            self._steps.stop()
        elif not self._steps.isActive():
            self._steps.start()

    def _step(self) -> None:
        region = QRegion()
        before = self._moved
        self._watch()
        for part in (*before, *self._moved):
            region += part.toAlignedRect()
        self.update(region)

    def paintEvent(self, event) -> None:
        still = {key: value for key, value in self._view.items() if key != "lamps"}
        wanted = self.size(), self.devicePixelRatioF(), still
        if self._drawn != wanted and (self._still.isNull() or not self._settled.isActive()):
            self._drawn = wanted
            try:
                self._still = QPixmap.fromImage(scene.still(self.width(), self.height(), self.devicePixelRatioF(), self._view))
            except Exception:  # The words and STOP stand on it, and must not go down with it.
                logging.getLogger(__name__).exception("The picture could not be painted")
                self._still = QPixmap(self.size())
                self._still.fill(scene.INK)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.drawPixmap(self.rect(), self._still)
        calm = less_movement()
        view = self._view | {"pulse": None} if calm else self._now()
        scene.move(painter, self.width(), self.height(), view, 0 if calm else self._seconds())

    def resizeEvent(self, event) -> None:
        """While the window is being pulled the last picture is stretched; the sharp one follows when it rests."""
        super().resizeEvent(event)
        if not self._still.isNull():
            self._settled.start()
        self._watch()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._watch()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._steps.stop()
