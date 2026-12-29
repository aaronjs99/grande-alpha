"""Parts of the desk's Details: lines, the six helpers and the exact chart; no trading or network actions."""

from __future__ import annotations

import math
from datetime import datetime

import pyqtgraph as pg
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import (
    QButtonGroup,
    QGridLayout,
    QHBoxLayout,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from grande_alpha.domain.policy import EASTERN
from grande_alpha.ui import scene
from grande_alpha.ui.picture_window import quiet
from grande_alpha.ui.research_desk import TEAM
from grande_alpha.ui.themes import color


class ClockAxis(pg.AxisItem):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Tick strings already show wall-clock time, not scaled epoch numbers.
        self.enableAutoSIPrefix(False)
        self.zone = None  # That of this computer; a demo has the market's.
        self.begins = None  # The start of a short demo: its own clock says nothing, so it counts minutes.

    def tickSpacing(self, minVal, maxVal, size):
        """Steps that clock labels show exactly; the usual ones fall between whole minutes."""
        steps = (1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 14400, 21600, 43200, 86400, 172800, 345600, 604800,
                 1209600, 2419200)
        wanted = (maxVal - minVal) * 70 / max(size, 1)
        return [(next((step for step in steps if step >= wanted), steps[-1]), 0)]

    def tickStrings(self, values, scale, spacing):
        if self.begins is not None:
            return [f"{(value - self.begins) / 60:g}" for value in values]
        result = []
        several_days = self.range[1] - self.range[0] > 100_000  # The 1D view with its margins stays below this.
        for value in values:
            try:
                at = datetime.fromtimestamp(value, self.zone)
                result.append(at.strftime("%m/%d\n%I:%M %p" if several_days else
                                          "%I:%M:%S" if spacing < 60 else "%I:%M %p"))
            except (ValueError, OverflowError, OSError):
                result.append("")
        return result


class DollarAxis(pg.AxisItem):
    def tickSpacing(self, minVal, maxVal, size):
        """One kind of step only; labels of two kinds would mix $1,000 with $1,000.50."""
        wanted = max((maxVal - minVal) * 26 / max(size, 1), 1e-9)
        power = 10.0 ** math.floor(math.log10(wanted))
        return [(next((step * power for step in (1, 2, 5) if step * power >= wanted), 10 * power), 0)]

    def tickStrings(self, values, scale, spacing):
        digits = 0 if spacing >= 1 else max(2, math.ceil(-math.log10(spacing)))
        return [f"${value:,.{digits}f}" for value in values]


class Facts(QWidget):
    """Lines with a name at the left and its value at the right; below one with a share, a thin line shows how much is used."""

    def __init__(self) -> None:
        super().__init__()
        self._lines = []
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(24)
        self._grid.setVerticalSpacing(9)
        self._grid.setColumnStretch(1, 1)
        self.hide()

    def show_lines(self, lines: list[tuple]) -> None:
        """Lines without a value are left out."""
        lines = [line for line in lines if line[1]]
        if lines == self._lines:
            return
        while self._grid.count():
            part = self._grid.takeAt(0).widget()
            part.hide()
            part.deleteLater()
        for row, (name, value, *share) in enumerate(lines):
            for column, side in enumerate((Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignRight)):
                label = quiet(value if column else name, "" if column else "factName")
                label.setWordWrap(bool(column))
                label.setAlignment(side | Qt.AlignmentFlag.AlignTop)
                self._grid.addWidget(label, 2 * row, column)
            if share:
                used = QProgressBar()
                used.setTextVisible(False)
                used.setValue(round(100 * min(1, share[0])))
                self._grid.addWidget(used, 2 * row + 1, 0, 1, 2)
        self._lines = lines
        self.setVisible(bool(lines))


class Team(QWidget):
    """The six helpers in one row, each with its name and its part; awake while the play money works."""

    def __init__(self) -> None:
        super().__init__()
        self._awake = set()
        self.setAccessibleName(", ".join(f"{name} {part}" for name, part in TEAM.items()))

    def show_team(self, awake: set[str]) -> None:
        self._awake = awake
        self.setFixedHeight(60 + 2 * self.fontMetrics().height())
        self.update()

    def paintEvent(self, event) -> None:
        painter, step = QPainter(self), self.width() / len(TEAM)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        small, high = QFont(self.font()), self.fontMetrics().height()
        small.setPixelSize(max(12, round(high * .62)))
        painter.setFont(small)
        for index, names in enumerate(TEAM.items()):
            scene.lantern(painter, QPointF(step * (index + .5), 44), 34, index, names[0] in self._awake, 0)
            painter.setPen(self.palette().windowText().color())
            for row, text in enumerate(names):
                room = QRectF(step * index, 56 + row * high * .8, step, high)
                painter.drawText(room, Qt.AlignmentFlag.AlignCenter, painter.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, int(step) - 2))


class PaperChart(QWidget):
    """The play money exactly, with both axes; the picture of the desk only shows its shape."""

    def __init__(self) -> None:
        super().__init__()
        self._times, self._values, self._range = [], [], None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._choice = QWidget()
        ranges = QHBoxLayout(self._choice)
        ranges.setContentsMargins(0, 0, 0, 0)
        self._ranges = QButtonGroup(self)
        for text, seconds in (("Hour", 3600), ("Day", 86400), ("All", None)):
            button = QPushButton(text)
            button.setObjectName("word")
            button.setProperty("first", not self._ranges.buttons())
            button.setAutoDefault(False)
            button.setCheckable(True)
            button.setChecked(seconds is None)
            button.clicked.connect(lambda _checked=False, chosen=seconds: self._set_range(chosen))
            self._ranges.addButton(button)
            ranges.addWidget(button)
        ranges.addStretch()
        layout.addWidget(self._choice)
        self.plot = pg.PlotWidget(axisItems={"left": DollarAxis("left"), "bottom": ClockAxis("bottom")})
        self.plot.setFixedHeight(210)
        self.plot.setMinimumWidth(0)
        self.plot.setMouseEnabled(x=False, y=False)
        self.plot.setMenuEnabled(False)
        self.plot.hideButtons()
        self.plot.showGrid(x=False, y=True, alpha=.12)
        self.plot.getAxis("left").setWidth(80)
        self.plot.setAccessibleName("Play money over time")
        for part in (self.plot, self.plot.viewport()):  # There is nothing to do in it with the keys.
            part.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.curve = self.plot.plot([], [])
        layout.addWidget(self.plot)
        self.apply_theme()

    def show_points(self, points: list[tuple[float, float]], *, demo: bool) -> None:
        if points != list(zip(self._times, self._values, strict=True)):
            self._times, self._values = [at for at, _value in points], [value for _at, value in points]
            clock, long = self.plot.getAxis("bottom"), bool(points) and points[-1][0] - points[0][0] > 3600
            clock.begins = points[0][0] // 1800 * 1800 if demo and points and not long else None
            clock.zone = EASTERN if demo else None
            clock.setLabel("Demo time" if demo and long else "Minutes" if demo else "Time (local)")
            self._choice.setVisible(long)
            self._draw()
        self.setVisible(bool(points))

    def _set_range(self, seconds) -> None:
        self._range = seconds
        self._draw()

    def _draw(self) -> None:
        points = [(at, value) for at, value in zip(self._times, self._values, strict=True)
                  if self._range is None or at >= self._times[-1] - self._range]
        times, values = [at for at, _value in points], [value for _at, value in points]
        if values:
            self.curve.setFillLevel(min(values) - max(.01, (max(values) - min(values)) * .1))
            self.plot.getViewBox().setLimits(minYRange=max(.02, abs(values[-1]) * .001))  # A flat line needs no thousandths.
        self.curve.setData(times, values, symbol="o" if len(values) == 1 else None, symbolSize=5, symbolBrush=color("ink"))

    def apply_theme(self) -> None:
        self.plot.setBackground(color("paper"))
        small = QFont(["Grande Medium", "Segoe UI"])
        small.setPixelSize(13)
        for side in ("left", "bottom"):
            axis = self.plot.getAxis(side)
            axis.setPen(pg.mkPen(color("line")))
            axis.setTextPen(pg.mkPen(color("quiet")))
            axis.setStyle(tickFont=small)
            axis.label.setFont(small)
        ink = QColor(color("ink"))  # Not green: the line looks the same for a gain and a loss.
        self.curve.setPen(pg.mkPen(ink, width=2))
        ink.setAlpha(25)
        self.curve.setBrush(pg.mkBrush(ink))
