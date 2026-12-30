"""A window that is one picture with a few words; everything else lies on the sheet behind Details."""

from __future__ import annotations

import math
from itertools import pairwise

from PySide6.QtCore import QEvent, QPoint, QPointF, QPropertyAnimation, QRect, QSize, Qt
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPolygonF, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QLabel,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from grande_alpha.ui.scene_view import SceneView, less_movement
from grande_alpha.ui.stop_seal import StopSeal
from grande_alpha.ui.themes import COLORS, current_theme, ink_below, large_font, stylesheet, text_scale

EDGE, HEAD, FOOT, WIDE = 38, 64, 112, 640
ON_PICTURE = COLORS["night"]["ink"]  # A picture is dark behind its words in both themes.


def bring_up(window: QWidget) -> None:
    """Show a window before all others, also one that was minimized."""
    window.setWindowState(window.windowState() & ~Qt.WindowState.WindowMinimized)
    window.show()
    window.raise_()
    window.activateWindow()


def stop_seal(window: QWidget, owner) -> StopSeal:
    """STOP for a window, with its keys: while a window that asks is open, those of the desk are dead."""
    seal = StopSeal(window)
    seal.setAutoDefault(False)
    seal.clicked.connect(lambda: owner._spawn(owner._stop()))
    QShortcut(QKeySequence("Ctrl+Shift+S"), window, activated=seal.click)
    return seal


def words(parent: QWidget, name: str, size: int = 0) -> QLabel:
    """Words on a picture; the size is for the large ones, which grow with the window."""
    label = QLabel(parent)
    label.setObjectName(name)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setStyleSheet(f"color: {ON_PICTURE};" + (f"font-size: {size}px;" if size else ""))
    return label


def quiet(text: str = "", name: str = "settingsDescription") -> QLabel:
    """A plain text that wraps."""
    label = QLabel(text)
    label.setObjectName(name)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


def scrolled(name: str = "") -> tuple[QScrollArea, QVBoxLayout]:
    """A column that scrolls and lets the land show through. No wider than words are easy to read."""
    area, content = QScrollArea(), QWidget()
    area.setAccessibleName(name)
    area.setWidgetResizable(True)
    area.setStyleSheet("QScrollArea { background: transparent; }")
    area.setWidget(content)
    content.setAutoFillBackground(False)
    content.setMaximumWidth(round(720 * text_scale()))
    column = QVBoxLayout(content)
    column.setContentsMargins(0, 0, 0, 0)
    column.setSpacing(12)
    return area, column


class Sheet(QWidget):
    """The land that rises over the picture and holds the details."""

    def __init__(self, parent: QWidget, *, night: bool, scrolls: bool) -> None:
        super().__init__(parent)
        self._night = night
        self.frame = self.box = QVBoxLayout(self)
        self.frame.setSpacing(12)
        if scrolls:
            area, self.box = scrolled()
            area.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.frame.addWidget(area)
        self.hide()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(COLORS["night" if self._night else current_theme()]["paper"]))
        if not self._night:
            painter.drawRect(self.rect().adjusted(0, 0 if self.y() == 0 else 18, 0, 0))
            return
        ridge = [QPointF(x, 11 + 6 * math.sin(x / 97 + 1) + 3 * math.sin(x / 31)) for x in range(0, self.width() + 12, 12)]
        painter.drawPolygon(QPolygonF([*ridge, QPointF(self.width(), self.height()), QPointF(0, self.height())]))


class ReadTable(QTableWidget):
    """A table to read. The first column takes what the others leave. Numbers stand at the right.

    Where its columns do not fit, only the `narrow` ones are shown.
    """

    def __init__(self, name: str, narrow: tuple[int, ...]) -> None:
        super().__init__()
        self._widths, self._narrow = [], narrow
        self.setAccessibleName(name)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setTabKeyNavigation(False)  # Tab leaves the table; the arrow keys move inside it.
        self.setWordWrap(False)
        self.setShowGrid(False)  # Even an unseen grid would cut the lines between the rows.
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(round(30 * text_scale()))

    def show_rows(self, headers, rows, notes=None) -> None:
        """`notes` holds what each cell says when the pointer rests on it."""
        self.setColumnCount(len(headers))
        self.setRowCount(len(rows))
        for column, header in enumerate(headers):
            side = Qt.AlignmentFlag.AlignVCenter | (Qt.AlignmentFlag.AlignRight if column else Qt.AlignmentFlag.AlignLeft)
            for row, text in enumerate((header, *(values[column] for values in rows)), -1):
                item = QTableWidgetItem(f"−{text[1:]}" if text.startswith("-") else text)
                item.setTextAlignment(side)
                if row < 0:
                    self.setHorizontalHeaderItem(column, item)
                else:
                    item.setToolTip(str(notes[row][column]) if notes else text)
                    self.setItem(row, column, item)
        self.ensurePolished()
        self._widths = [max(self.sizeHintForColumn(column), self.horizontalHeader().sectionSizeHint(column)) + 12
                        for column in range(len(headers))]
        self._fit()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        widths, room = self._widths, self.viewport().width()
        shown = self._narrow if sum(widths) > room else range(len(widths))
        rest = sum(widths[column] for column in shown if column and column < len(widths))
        for column, width in enumerate(widths):
            self.setColumnHidden(column, column not in shown)
            self.setColumnWidth(column, max(width, room - rest) if column == 0 else width)


class PictureWindow(QDialog):
    """One large thing, one quiet line and at most three actions over a picture of the scene.

    A window sets ``large``, ``line``, ``mark`` and ``note``, gives its picture to ``show_view`` and its buttons to
    ``set_actions``. What it puts into ``sheet.box`` rises when the owner chooses Details. A ``page`` is for filling in:
    its sheet always lies below a low picture.
    """

    tall = .34  # The height of the large words against that of the picture in the tall form.
    strip = 200  # The height of the low picture of a page.

    def __init__(self, owner, title: str, *, night: bool = False, page: bool = False, scrolls: bool | None = None,
                 stop: bool = True) -> None:
        super().__init__(owner)
        self.owner = owner.owner if isinstance(owner, PictureWindow) else owner  # A window may ask above another one.
        self._night, self._page, self._view = night, page, {}
        self.setWindowTitle(title)
        self.scene = SceneView(self)
        self.mark = QLabel(self)
        self.mark.setObjectName("mark")
        self.note = QLabel(self)
        self.large, self.line = words(self, "large"), words(self, "line")
        self.line.setWordWrap(True)
        for label in (self.mark, self.note):
            label.setTextFormat(Qt.TextFormat.PlainText)
        self.sheet = Sheet(self, night=night, scrolls=page if scrolls is None else scrolls)
        self._rise = QPropertyAnimation(self.sheet, b"pos", self)
        self._rise.setDuration(240)
        self.details_button = QPushButton("Details", self)
        self.details_button.setAutoDefault(False)
        self.details_button.clicked.connect(lambda: self.show_details(self.sheet.isHidden()))
        self._actions = [self.details_button]
        self.stop_button = stop_seal(self, self.owner)
        self.stop_button.setVisible(stop)
        self.sheet.setVisible(page)
        if night:
            self.setStyleSheet(stylesheet("night"))

    def set_actions(self, *parts: QPushButton | QLabel) -> None:
        """The buttons at the foot, in this order, and a question above them; a hidden one leaves no gap."""
        self._actions = list(parts)
        buttons = [part for part in parts if isinstance(part, QPushButton)]
        for part in parts:
            part.setParent(self)
        for button in buttons:
            button.setAutoDefault(False)
        for before, after in pairwise((*buttons, self.stop_button)):
            QWidget.setTabOrder(before, after)

    def offer(self, *parts: QPushButton | QLabel) -> None:
        """Show only these of the actions. The focus never moves on to STOP by itself."""
        kept = self.focusWidget()
        for part in self._actions:
            part.setVisible(part in parts)
        if kept is not None and kept.isHidden():
            self.setFocus()
        self._place()

    def show_view(self, view: dict, told: str) -> None:
        """Change the picture; `told` says the same to a screen reader."""
        self._view = view
        self.scene.setAccessibleName(told)
        self._place()

    def show_details(self, shown: bool) -> None:
        self.details_button.setText("Back" if shown else "Details")
        self._rise.stop()
        self.sheet.setVisible(shown)
        self._place()
        if shown and self.isVisible() and not less_movement():
            home = self.sheet.pos()
            self._rise.setStartValue(home + QPoint(0, self.sheet.height() // 3))
            self._rise.setEndValue(home)
            self._rise.start()

    def keyPressEvent(self, event) -> None:
        """Escape closes the sheet first and then the window."""
        if event.key() == Qt.Key.Key_Escape and not (self._page or self.sheet.isHidden() or self.details_button.isHidden()):
            self.show_details(False)
        else:
            super().keyPressEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.setFocus()  # Nothing is chosen before the first Tab.

    def focusNextPrevChild(self, forward: bool) -> bool:
        """The first Tab goes to the first action; Qt would go to what was built first, which can be STOP."""
        first = next((part for part in self._starts() if part.isVisible() and part.isEnabled()), None)
        if not forward or self._page or first is None or self.focusWidget() not in (None, self):
            return super().focusNextPrevChild(forward)
        first.setFocus(Qt.FocusReason.TabFocusReason)
        return True

    def _starts(self) -> list[QWidget]:
        return self._actions

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._place()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and self._view:  # The other theme has other paper.
            self._place()

    @property
    def wide(self) -> bool:
        return self.width() >= WIDE

    @property
    def _arched(self) -> bool:
        """The words stand in the middle under the way of the light."""
        return self.width() >= WIDE * text_scale() and self.height() >= 600 and not self._page and self._view.get("kind") in ("print", "live")

    @property
    def edge(self) -> int:
        return EDGE if self._arched or self.wide and self._view.get("kind") == "lake" else 20  # A print in the tall form is broad.

    @property
    def _head(self) -> int:
        if self._page or self.stop_button.isHidden() and not self.mark.text():
            return 18
        return max(HEAD, 32 + self.mark.sizeHint().height())

    def _place(self) -> None:
        width, height, edge = self.width(), self.height(), self.edge
        self.scene.setGeometry(self.rect())
        foot = self._place_actions()
        land = self._land(foot)
        words = self._place_words(land)
        self.scene.set_view(self._view | {"wide": self._arched, "dark": current_theme() == "dark", "head": self._head, "top": words, "land": land})
        hidden = land // 3 if height < 560 else 0  # In a low window the fields rise over the foot of the picture, but not over its words.
        top = max(land - 12 - hidden, words - 36) if self._page else HEAD - 12 if self._night else 0
        self.sheet.setGeometry(0, top, width, height - top)
        self.sheet.frame.setContentsMargins(edge, 30 if self._night or self._page else HEAD, edge, foot)
        for part in (self.sheet, *self._actions, self.stop_button, self.mark):
            part.raise_()

    def _land(self, foot: int) -> int:
        """Where the picture ends below."""
        return min(self.strip, int(self.height() * .32)) if self._page else self.height() - foot

    def _place_actions(self) -> int:
        """Lay the actions out beside the seal, in as many rows as they need. Returns the height of the foot."""
        edge, gap = self.edge, 18 if self.wide else 10
        room = self.width() - 2 * edge - (0 if self.stop_button.isHidden() else 78 + gap)
        rows, x = [[]], 0
        for part in (part for part in self._actions if not part.isHidden()):
            size, question = part.sizeHint(), isinstance(part, QLabel)
            if question:
                size = QSize(room, part.heightForWidth(room))
            if rows[-1] and x + size.width() > room:
                rows.append([])
                x = 0
            if x == 0 and not question and part.objectName() != "primary":
                x = -6  # A quiet button has this much room at the left of its words.
            rows[-1].append((part, edge + x, size))
            x += size.width() + gap
        if not rows[0] and self.stop_button.isHidden():
            return 20
        tall = [max((size.height() for _, _, size in row), default=0) for row in rows]
        foot = max(FOOT, sum(tall) + 10 * len(rows) + 30)
        y = self.height() - (foot + sum(tall) + 10 * (len(rows) - 1)) // 2
        for row, high in zip(rows, tall, strict=True):
            for button, at, size in row:
                button.setGeometry(QRect(QPoint(at, y + (high - size.height()) // 2), size))
            y += high + 10
        self.stop_button.setGeometry(self.width() - edge - 78, self.height() - 95, 78, 78)
        return foot

    def _place_words(self, land: int) -> int:
        """Set the words; returns the upper edge of the picture, which in the tall form is where they end."""
        width, edge = self.width(), self.edge
        self.mark.adjustSize()
        self.mark.move(edge, 22)
        self.note.setWordWrap(not self._arched)
        shade = "" if self._arched and not self._night else f"color: {ON_PICTURE};"  # On paper, or on the picture.
        if shade != self.note.styleSheet():
            self.note.setStyleSheet(shade)
        self.note.adjustSize()
        side = Qt.AlignmentFlag.AlignHCenter if self._arched else Qt.AlignmentFlag.AlignLeft
        for label in (self.large, self.line):
            label.setAlignment(side | Qt.AlignmentFlag.AlignTop)
        self.line.setStyleSheet(plain := f"color: {ON_PICTURE};")
        if self._arched:
            self.note.move(width - edge - self.note.width(), 24)
            self.scene.set_view(self._view | {"wide": True, "top": self._head, "land": land})
            x, y, room, high = self.scene.place()["words"]
            self.line.ensurePolished()
            if (part := room / max(1, self.line.fontMetrics().horizontalAdvance(self.line.text()) + 2)) < 1:  # Smaller, but in one line if it can.
                self.line.setStyleSheet(f"{plain} font-size: {int(self.line.fontInfo().pixelSize() * max(.7, part))}px;")
            below = self.line.heightForWidth(int(room))
            drop = self._set_large(room, high - below)
            y += (high - below - drop) * .3
            self.large.setGeometry(int(x), int(y), int(room), self.large.sizeHint().height())
            self.line.setGeometry(int(x), int(y + drop), int(room), below)
            return self._head
        inset = edge + (18 if self._view.get("kind") == "print" else 0)
        room = width - 2 * inset
        y = self._head + (10 if self._view.get("kind") == "print" else 0)
        drop = self._set_large(room * (.5 if self._page else 1), min(110, (land - self._head) * self.tall))
        self.large.setGeometry(inset - self.large.font().pixelSize() // 24, y, room, self.large.sizeHint().height())
        y += drop
        for label in (self.line, self.note):
            if label.text() and not label.isHidden():
                label.setGeometry(inset, y, room, label.heightForWidth(room))
                y += label.height() + 4
        return y + 24

    def _set_large(self, width: float, height: float) -> int:
        """Write the large words into this room; returns how far below their top the quiet line stands."""
        font = large_font(self.large.text(), width, height)
        self.large.setStyleSheet(f"color: {ON_PICTURE}; font-size: {font.pixelSize()}px;")
        self.large.ensurePolished()
        return ink_below(font, self.large.text()) + round(font.pixelSize() * .1)
