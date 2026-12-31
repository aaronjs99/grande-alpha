"""What the page Strategy is made of: cards with the idea of a rule, sliders that stand on tested steps, and a field for every number."""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from functools import partial
from typing import Any

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPen
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from grande_alpha.ui.icons import icon
from grande_alpha.ui.page import Sign, button, fitted, label, theme_of
from grande_alpha.ui.strategy_plot import HIGH, WIDE, Key, sketch
from grande_alpha.ui.themes import grown

GAP = 8  # Between two cards or chips.


class Flow(QWidget):
    """Its parts stand side by side, and go on below where a line is full."""

    def __init__(self) -> None:
        super().__init__()
        size = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        size.setHeightForWidth(True)
        self.setSizePolicy(size)
        self.parts: list[QWidget] = []

    def fill(self, parts: list[QWidget]) -> None:
        for part in self.parts:
            part.hide()
            part.deleteLater()  # When Qt comes back: it may be the one that was just pressed.
        self.parts = parts
        for part in parts:
            part.setParent(self)
            part.show()
        self._place(self.width())
        self.updateGeometry()

    def _place(self, width: int, *, move: bool = True) -> int:
        x = y = high = 0
        for part in self.parts:
            size = part.sizeHint().expandedTo(part.minimumSizeHint())
            if x and x + size.width() > width:
                x, y = 0, y + high + GAP
            if move:
                part.setGeometry(x, y, size.width(), size.height())
            x, high = x + size.width() + GAP, size.height()
        return y + high

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._place(width, move=False)

    def sizeHint(self) -> QSize:
        return QSize(sum(part.sizeHint().width() + GAP for part in self.parts), self._place(max(1, self.width()), move=False))

    def minimumSizeHint(self) -> QSize:
        return QSize(max((part.sizeHint().width() for part in self.parts), default=0), 0)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._place(self.width())

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.LayoutRequest:  # A part has another size, such as after a change of the look.
            self._place(self.width())
            self.updateGeometry()
        return super().event(event)


class _Pictured:
    """Draws a card: the sketch, the name and a few words. The chosen one is lighter and has a mark."""

    def _tell(self, rule: dict[str, Any], *, badge: str = "") -> None:
        self.rule, self._badge = rule, badge
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setAccessibleName(", ".join(filter(None, (rule["label"], rule["few"], rule.get("night") and "day and night"))))
        self.setToolTip(rule.get("what", ""))

    @staticmethod
    def height_for(width: int) -> int:
        return round((width - 2 * grown(14)) * HIGH / WIDE) + grown(20) + grown(48)

    def paintEvent(self, _event) -> None:
        shades, painter, chosen = theme_of(self), QPainter(self), self.isChecked()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        ground = shades["over" if chosen or self.underMouse() else "card"]
        thick = 3 if self.hasFocus() else 2 if chosen else 0
        painter.setPen(QPen(QColor(shades["ink" if self.hasFocus() else "fill"]), thick) if thick else Qt.PenStyle.NoPen)
        painter.setBrush(QColor(ground))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(thick / 2, thick / 2, -thick / 2, -thick / 2), 12, 12)
        edge, ratio = grown(14), self.devicePixelRatioF()
        room = self.width() - 2 * edge
        painter.drawPixmap(QPointF(edge, grown(8)), sketch(self.rule["profile"]["name"] or None, shades, ground, room, ratio))
        y = grown(8) + round(room * HIGH / WIDE) + grown(4)
        for text, face, shade in ((self.rule["label"], ["Grande Bold", "Segoe UI Semibold", "Segoe UI"], "ink"), (self.rule["few"], ["Grande Medium", "Segoe UI"], "soft")):
            night = grown(20) if self.rule.get("night") and shade == "soft" else 0
            font = fitted(text, QFont(face), grown(16), room - night, 9)
            painter.setFont(font)
            painter.setPen(QColor(shades[shade]))
            painter.drawText(QRectF(edge, y, room, grown(23)), Qt.AlignmentFlag.AlignVCenter, text)
            if night:
                painter.drawPixmap(QPointF(edge + QFontMetrics(font).horizontalAdvance(text) + grown(6), y + grown(4)), icon("moon", shades["soft"], grown(15), ratio))
            y += grown(23)
        if badge := "check" if chosen else self._badge:
            size = min(grown(22), self.width() // 6)
            place = QRectF(self.width() - size - grown(9), grown(9), size, size)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(shades["fill" if chosen else "line"]))
            painter.drawEllipse(place)
            painter.drawPixmap(place.topLeft() + QPointF(size * .18, size * .18), icon(badge, shades["on" if chosen else "ink"], round(size * .64), ratio))


class Card(_Pictured, QRadioButton):
    """A rule to choose. The arrow keys go on to the next one, as in every group of which one is chosen."""

    def __init__(self, rule: dict[str, Any]) -> None:
        super().__init__()
        self._tell(rule)

    def hitButton(self, _place) -> bool:
        return True


class Way(_Pictured, QPushButton):
    """A card that leads elsewhere."""

    def __init__(self, rule: dict[str, Any], badge: str = "") -> None:
        super().__init__()
        self.setObjectName("row")  # No least width as other buttons have.
        self.setAutoDefault(False)
        self._tell(rule, badge=badge)


class Cards(QWidget):
    """All rules that can be chosen here. Where they stand above the page they are folded to the chosen one and a card that shows the others."""

    chosen, unfolded = Signal(str), Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setAccessibleName("Strategies")
        self.cards: list[Card] = []
        self.more: Way | None = None
        self.all = Way({"label": "All strategies", "few": "", "profile": {"name": "all"}})
        self.all.setParent(self)
        self.all.clicked.connect(self._unfold)
        self._open, self._shape = False, (0, 2, False)

    def offer(self, rules: list[dict[str, Any]], more: Way | None = None) -> None:
        """`more` leads to other ones."""
        for card in (*self.cards, *([self.more] if self.more else [])):
            card.hide()
            card.deleteLater()
        self.cards, self.more, self._open = [Card(rule) for rule in rules], more, False
        for card in self.cards:
            card.clicked.connect(partial(self._pressed, card.rule["profile"]["name"]))
            card.installEventFilter(self)
        for card in (*self.cards, *([more] if more else [])):
            card.setParent(self)

    def checked(self) -> Card | None:
        return next((card for card in self.cards if card.isChecked()), None)

    def _pressed(self, name: str) -> None:
        self._open = False
        self.chosen.emit(name)

    def _unfold(self) -> None:
        self._open = True
        self.unfolded.emit()
        (self.checked() or self.cards[0]).setFocus()

    def choose(self, name: str | None) -> None:
        """Show this one as the chosen one, or none."""
        for card in self.cards:
            card.setAutoExclusive(name is not None)  # Of an exclusive group Qt lets none be free.
            card.setChecked(card.rule["profile"]["name"] == name)
            card.setAutoExclusive(True)
        self._open |= name is None
        first = self.checked() or self.cards[0]
        for card in self.cards:  # One stop for the Tab key, at the chosen one.
            card.setFocusPolicy(Qt.FocusPolicy.StrongFocus if card is first else Qt.FocusPolicy.ClickFocus)
        self.place(*self._shape)

    def eventFilter(self, card, event) -> bool:  # noqa: N802 - Qt API
        ways = {Qt.Key.Key_Left: -1, Qt.Key.Key_Up: -1, Qt.Key.Key_Right: 1, Qt.Key.Key_Down: 1}
        if event.type() == QEvent.Type.KeyPress and event.key() in ways:
            other = self.cards[(self.cards.index(card) + ways[event.key()]) % len(self.cards)]
            other.show()  # Folded, it was hidden.
            other.setFocus(Qt.FocusReason.TabFocusReason)
            self.chosen.emit(other.rule["profile"]["name"])
            return True
        return super().eventFilter(card, event)

    def place(self, width: int, columns: int, folds: bool) -> None:
        """Set the cards in this many columns, all within this width."""
        self._shape = width, columns, folds
        folded = folds and not self._open
        shown = [*(card for card in self.cards if card.isChecked()), self.all] if folded else [*self.cards, *([self.more] if self.more else [])]
        wide = (width - (columns - 1) * GAP) // columns
        high = _Pictured.height_for(wide)
        for card in (*self.cards, *([self.more] if self.more else []), self.all):
            card.setVisible(card in shown)
        for at, card in enumerate(shown):
            card.setGeometry(at % columns * (wide + GAP), at // columns * (high + GAP), wide, high)
        self.setFixedHeight(max(0, -(-len(shown) // columns) * (high + GAP) - GAP))


class Chip(QPushButton):
    """One of a few choices in a line. The chosen one also has a check mark."""

    def __init__(self, text: str, name: str, action: Callable[[], object]) -> None:
        super().__init__(text)
        self.setObjectName("chip")
        self.setCheckable(True)
        self.setAutoDefault(False)
        self.setAccessibleName(name)
        self.clicked.connect(lambda: action())

    def tell(self, chosen: bool) -> None:
        self.setChecked(chosen)  # Pressing it again would free it.
        self.setIconSize(QSize(grown(16), grown(16)))
        self.setIcon(QIcon(icon("check", theme_of(self)["ink"], grown(16), self.devicePixelRatioF())) if chosen else QIcon())


class Pinned(QWidget):
    """Holds the place of a part in what scrolls. The part goes with it up to the top and stays there, above all that scrolls on, so that it
    is still seen. `top` is where it stays: above the edge when only its lower half is worth the room."""

    def __init__(self, part: QWidget, area: QScrollArea) -> None:
        super().__init__()
        self.top, self._part, self._area = 0, part, area
        part.setParent(area.viewport())
        area.verticalScrollBar().valueChanged.connect(self.follow)

    def moveEvent(self, _event) -> None:
        self.follow()

    def resizeEvent(self, _event) -> None:
        self.follow()

    def follow(self) -> None:
        self._part.setGeometry(self.x(), max(self.top, self.mapTo(self._area.viewport(), QPoint()).y()), self.width(), self.height())
        self._part.raise_()

    def reveal(self, part: QWidget) -> None:
        """Scroll to this part, and not to where it lies behind the pinned one."""
        bar, room = self._area.verticalScrollBar(), 12
        if self._part.isAncestorOf(part):
            part = self
        y = part.mapTo(self._area.widget(), QPoint()).y()
        above = y - (self.top + self.height() if y > self.y() else 0)
        bar.setValue(min(max(bar.value(), y + part.height() + room - self._area.viewport().height()), above - room))


def place_of(stops: list[float], value: float) -> float:
    """Where a value stands on the slider, whose steps are evenly spaced: between two of them for a value between them."""
    at = next((at for at, stop in enumerate(stops) if stop >= value), len(stops) - 1)
    return at if stops[at] <= value or not at else at - 1 + (value - stops[at - 1]) / (stops[at] - stops[at - 1])


class Steps(QSlider):
    """A slider that stops on tested steps only. Its value is the shown number without its point, so that a screen reader says that number."""

    moved = Signal(float)

    def __init__(self, slider: dict[str, Any]) -> None:
        super().__init__(Qt.Orientation.Horizontal)
        self._stops, self._preset, self._times, self._told = slider["stops"], slider["preset"], 10 ** slider["digits"], slider["preset"]
        self.setRange(round(slider["min"] * self._times), round(slider["max"] * self._times))
        self.setAccessibleName(slider["label"])
        self.setFixedHeight(grown(40))
        self.setMinimumWidth(grown(110))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.valueChanged.connect(self._asked)

    def tell(self, value: float) -> None:
        self._told, _quiet = value, QSignalBlocker(self)  # A saved value may lie outside the steps, and nobody has asked for another one.
        self.setValue(round(value * self._times))
        self.update()

    def _asked(self, value: int) -> None:
        """A screen reader can set any value: it goes to the nearest step."""
        self._go(min(range(len(self._stops)), key=lambda at: abs(self._stops[at] * self._times - value)))

    def _go(self, at: int) -> None:
        value = self._stops[max(0, min(len(self._stops) - 1, at))]
        if value != self._told:
            self.tell(value)
            self.moved.emit(value)

    def keyPressEvent(self, event) -> None:
        at, last = place_of(self._stops, self._told), len(self._stops) - 1
        lower, higher = math.ceil(at) - 1, math.floor(at) + 1  # From between two steps to the next one in this direction.
        ways = {Qt.Key.Key_Left: lower, Qt.Key.Key_Down: lower, Qt.Key.Key_Right: higher, Qt.Key.Key_Up: higher, Qt.Key.Key_PageDown: lower - 1,
                Qt.Key.Key_PageUp: higher + 1, Qt.Key.Key_Home: 0, Qt.Key.Key_End: last}
        if event.key() in ways:
            self._go(ways[event.key()])
        else:
            event.ignore()

    def wheelEvent(self, event) -> None:
        event.ignore()  # Scrolling the page must not change a number.

    def _edge(self) -> int:
        return grown(15)

    def _x(self, at: float) -> float:
        return self._edge() + at * (self.width() - 2 * self._edge()) / (len(self._stops) - 1)

    def mousePressEvent(self, event) -> None:
        self.mouseMoveEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._go(min(range(len(self._stops)), key=lambda at: abs(self._x(at) - event.position().x())))

    def mouseReleaseEvent(self, _event) -> None:
        """Nothing is left to do: a drag has told every step."""

    def paintEvent(self, _event) -> None:
        shades, painter, y = theme_of(self), QPainter(self), self.height() / 2
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        knob, live = self._x(place_of(self._stops, self._told)), self.isEnabled()
        for start, end, shade in ((self._edge(), self.width() - self._edge(), "line"), (self._edge(), knob, "fill" if live else "edge")):
            painter.setPen(QPen(QColor(shades[shade]), grown(5), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(start, y), QPointF(end, y))
        painter.setPen(Qt.PenStyle.NoPen)
        for at in range(len(self._stops)):
            painter.setBrush(QColor(shades["on" if self._x(at) < knob else "soft"]))
            painter.drawEllipse(QPointF(self._x(at), y), grown(2), grown(2))
        painter.setPen(QPen(QColor(shades["soft"]), 2))
        home = self._x(place_of(self._stops, self._preset))
        painter.drawLine(QPointF(home, y - grown(19)), QPointF(home, y - grown(15)))
        painter.setBrush(QColor(shades["ground"]))
        painter.setPen(QPen(QColor(shades["ink" if self.hasFocus() else "fill" if live else "edge"]), 3 if self.hasFocus() else 2))
        painter.drawEllipse(QPointF(knob, y), grown(13), grown(13))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(shades["fill" if live else "edge"]))
        painter.drawEllipse(QPointF(knob, y), grown(8), grown(8))


class Amount(QLineEdit):
    """A number to type, with its unit in the field."""

    def __init__(self, unit: str) -> None:
        super().__init__()
        self._unit = unit
        self.setMaxLength(12)
        self.setAlignment(Qt.AlignmentFlag.AlignRight)

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._make_room()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._make_room()

    def _make_room(self) -> None:
        self.setTextMargins(0, 0, self.fontMetrics().horizontalAdvance(self._unit) + 5 if self._unit else 0, 0)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setFont(self.font())
        painter.setPen(QColor(theme_of(self)["soft"]))
        painter.drawText(self.rect().adjusted(0, 0, -14, 0), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, self._unit)


class Trouble(QWidget):
    """What is wrong with a number, below its field."""

    def __init__(self) -> None:
        super().__init__()
        line = QHBoxLayout(self)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(6)
        self.words = label("", "small")
        line.addWidget(Sign("triangle", "fill", 16))
        line.addWidget(self.words, 1)
        self.hide()

    def tell(self, text: str, field: QWidget) -> None:
        self.words.setText(text)
        field.setAccessibleDescription(text)
        self.setVisible(bool(text))


class Slide(QWidget):
    """A slider with its name, its field, and the way back to the preset."""

    changed, faulty = Signal(float), Signal()

    def __init__(self, slider: dict[str, Any]) -> None:
        super().__init__()
        self._slider, self._value = slider, None
        self.steps, self.field, self.trouble = Steps(slider), Amount(slider["unit"]), Trouble()
        self.field.setAccessibleName(f"{slider['label']}, {slider['spoken']}" if slider["spoken"] else slider["label"])
        self.field.setFixedWidth(grown(98))
        self.home = button("Preset", lambda: self._change(slider["preset"]), "plain")
        self.home.setAccessibleName(f"{slider['label']} back to the preset, {self._words(slider['preset'])}")
        self.home.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.steps.moved.connect(self._change)
        self.field.editingFinished.connect(self._typed)
        self._head, self._line, column = QHBoxLayout(), QHBoxLayout(), QVBoxLayout(self)
        self._head.setSpacing(8)
        self._head.addWidget(Key(slider["draws"]))
        self._head.addWidget(label(slider["label"], "strong"), 1)
        self._head.addWidget(self.home)
        self._line.setSpacing(8)
        self._line.addWidget(self.steps, 1)
        self._line.addWidget(self.field)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)
        for part in (self._head, self._line):
            column.addLayout(part)
        column.addWidget(self.trouble)
        column.addStretch(1)

    def place(self, width: int) -> None:
        """The field stands beside the slider, or below it together with the preset where that has no room."""
        beside = width >= grown(220)
        self._line.setDirection(QHBoxLayout.Direction.LeftToRight if beside else QHBoxLayout.Direction.TopToBottom)
        (self._head if beside else self._line).addWidget(self.home)
        keeps = self.home.sizePolicy()
        keeps.setRetainSizeWhenHidden(beside)  # Nothing moves when it comes.
        self.home.setSizePolicy(keeps)

    def _words(self, value: float) -> str:
        return f"{value:.{self._slider['digits']}f} {self._slider['spoken']}".strip()

    def tell(self, value: float) -> None:
        """Show this value everywhere."""
        self._value = value
        self.field.setText(f"{value:.{self._slider['digits']}f}")
        self._follow()

    def _follow(self) -> None:
        self.trouble.tell("", self.field)
        self.steps.tell(self._value)
        same = self._value == self._slider["preset"]
        self.steps.setAccessibleDescription(f"{self._words(self._value)}{', preset' if same else ''}")
        if same and self.home.hasFocus():
            self.steps.setFocus()
        self.home.setVisible(not same)

    def _change(self, value: float) -> None:
        self.tell(value)
        self.changed.emit(value)

    def _typed(self) -> None:
        """What is typed counts when it is complete, as on the phone. A comma is a point. What is no number of this range stays in the field
        and counts for nothing: the last value holds, which may be a saved one from outside of the range."""
        low, high, digits = (self._slider[key] for key in ("min", "max", "digits"))
        text = self.field.text().strip().replace(",", ".")
        value = round(float(text), digits) if re.fullmatch(r"\d*\.?\d+", text, re.ASCII) else None
        if text == f"{self._value:.{digits}f}" or value == self._value:  # Nobody changed it, so it stays exactly as it was saved.
            self._change(self._value)
        elif value is not None and low <= value <= high:
            self._change(value)
        else:
            self.trouble.tell(f"{low:.{digits}f} to {high:.{digits}f} {self._slider['spoken']}".strip(), self.field)
            self.faulty.emit()
