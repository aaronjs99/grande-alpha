"""What the pages of the window are built of: a header, one or two columns, and in them cards, rows and real buttons."""

from __future__ import annotations

from collections.abc import Callable, Iterable

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtGui import QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import (
    QBoxLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from grande_alpha.ui.icons import icon
from grande_alpha.ui.scene_view import less_movement
from grande_alpha.ui.themes import PAGES, current_theme, grown, page_sheet

CONTENT, TWO_COLUMNS = 1040, 900  # The widest a page gets, and from where its two columns stand side by side.
BADGE_ROOM = 10  # A badge begins above the empty corner of its sign and needs this much beside it.


def label(text: str = "", name: str = "", *, wraps: bool = True) -> QLabel:
    """Plain text in one of the sizes of the page."""
    found = QLabel(text)
    found.setObjectName(name)
    found.setTextFormat(Qt.TextFormat.PlainText)
    found.setWordWrap(wraps)
    return found


def button(text: str, action: Callable[[], object], kind: str = "") -> QPushButton:
    """`kind` is "filled", at most once on a page, "outlined" or nothing for a word."""
    found = QPushButton(text)
    found.setObjectName(kind)
    found.setAutoDefault(False)
    found.clicked.connect(lambda: action())
    found.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    return found


def side_by_side(*parts: QWidget) -> QWidget:
    """Buttons beside each other, from the left."""
    line = QWidget()
    layout = QHBoxLayout(line)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)
    for part in parts:
        layout.addWidget(part)
    layout.addStretch()
    return line


def empty(layout) -> None:
    """Take everything out of a layout."""
    while (item := layout.takeAt(0)) is not None:
        if (part := item.widget()) is not None:
            part.hide()
            part.deleteLater()  # When Qt comes back: it may be the button that was just pressed.


class Sign(QWidget):
    """One of the signs, in a colour of the page. A ring turns while something is under way. A badge stands beside its upper end."""

    def __init__(self, name: str = "", color: str = "ink", size: int = 24, *, badge: str = "") -> None:
        super().__init__()
        self._name, self._color, self._size, self._badge, self._angle = name, color, size, badge, 0
        self.setFixedSize(grown(size + BADGE_ROOM * bool(badge)), grown(size))
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._timer = 0

    def tell(self, name: str, color: str = "ink") -> None:
        self._name, self._color = name, color
        self._turn()
        self.update()

    def _turn(self) -> None:
        turns = self._name == "ring" and self.isVisible() and not less_movement()
        if turns and not self._timer:
            self._timer = self.startTimer(60)
        elif not turns and self._timer:
            self.killTimer(self._timer)
            self._timer = 0

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._turn()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._turn()

    def timerEvent(self, _event) -> None:
        self._angle = (self._angle + 18) % 360
        self.update()

    def paintEvent(self, _event) -> None:
        if not self._name:
            return
        shades, ratio, size = theme_of(self), self.devicePixelRatioF(), self.height()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if self._angle and self._name == "ring":
            painter.translate(size / 2, size / 2)
            painter.rotate(self._angle)
            painter.translate(-size / 2, -size / 2)
        painter.drawPixmap(0, 0, icon(self._name, shades[self._color], size, ratio))
        if self._badge:
            small = grown(14)
            painter.drawPixmap(self.width() - small, 0, icon(self._badge, shades["fill"], small, ratio))


def theme_of(part: QWidget) -> dict[str, str]:
    """The colours of the page or bar on which this stands."""
    while part is not None:
        if (theme := part.property("pageTheme")) is not None:
            return PAGES[theme]
        part = part.parentWidget()
    return PAGES[current_theme()]


def dress(part: QWidget, theme: str) -> None:
    """Give a page or bar the colours of a theme."""
    if part.property("pageTheme") != theme or part.property("grown") != grown(100):
        part.setProperty("pageTheme", theme)
        part.setProperty("grown", grown(100))
        part.setStyleSheet(page_sheet(theme))


class Press(QPushButton):
    """Something of a page that is pressed as a whole. Its height follows its width. Without an `action` it is only looked at."""

    def __init__(self, action: Callable[[], object] | None = None) -> None:
        super().__init__()
        self.setObjectName("row")
        self.setAutoDefault(False)
        if action:
            self.clicked.connect(lambda: action())
        else:
            self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        size = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)  # Fixed would keep the height of one line.
        size.setHeightForWidth(True)
        self.setSizePolicy(size)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return max(grown(56), self.layout().totalHeightForWidth(width))

    def sizeHint(self) -> QSize:
        return QSize(self.layout().sizeHint().width(), max(grown(56), self.layout().sizeHint().height()))

    def minimumSizeHint(self) -> QSize:
        return QSize(self.layout().minimumSize().width(), grown(56))


def named(name: str, small: str = "") -> QVBoxLayout:
    """A name, and below it a small line."""
    column = QVBoxLayout()
    column.setSpacing(0)
    column.addWidget(label(name, "strong"))
    if small:
        column.addWidget(label(small, "small"))
    return column


class Row(Press):
    """One thing of a list: sign, name and a small line at the left, a value and what is below it at the right.

    With an `action` it is a button and shows an arrow. `tone` colours what is below the value.
    """

    def __init__(self, sign: str, title: str, small: str = "", value: str = "", below: str = "", *, action: Callable[[], object] | None = None,
                 look: str = "soft", tone: str = "soft", badge: str = "") -> None:
        super().__init__(action)
        self.setAccessibleName(", ".join(filter(None, (title, small, value, below))))
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 8, 4, 8)
        layout.setSpacing(0)
        if sign:  # The words of all rows begin at one line; a badge stands in the gap before them.
            layout.addWidget(mark := Sign(sign, look, badge=badge))
            layout.addSpacing(grown(38) - mark.width())
        layout.addLayout(named(title, small), 1)
        layout.addSpacing(12)
        right = QVBoxLayout()
        right.setSpacing(0)
        for text, name in ((value, "strong"), (below, "small")):
            if text:
                part = label(text, name, wraps=False)
                part.setAlignment(Qt.AlignmentFlag.AlignRight)
                part.setProperty("tone", tone if text is below else "")
                right.addWidget(part)
        layout.addLayout(right)
        self._tone = tone if below else ""
        if action:
            layout.addSpacing(12)
            layout.addWidget(Sign("go", "soft", 20))
        for part in self.findChildren(QLabel):
            part.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.Polish and self._tone in ("up", "down"):
            for part in self.findChildren(QLabel):
                if part.property("tone"):
                    part.setStyleSheet(f"color: {theme_of(self)[self._tone]};")
        return super().event(event)


class Facts(QWidget):
    """Names and values at both edges, a used limit with its bar. A value that would break beside its name stands below it."""

    def __init__(self, facts: Iterable[tuple]) -> None:
        super().__init__()
        self._rows: list[tuple[QBoxLayout, QLabel, QLabel]] = []
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(10)
        for name, value, *part in facts:
            if not value:
                continue
            row, name, value = QHBoxLayout(), label(name, "small", wraps=False), label(value, "strong")
            value.setAlignment(Qt.AlignmentFlag.AlignRight)
            row.addWidget(name)
            row.addWidget(value, 1)
            self._rows.append((row, name, value))
            column.addLayout(row)
            if part:
                column.addWidget(_Used(part[0]))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        for row, name, value in self._rows:
            line = value.fontMetrics().horizontalAdvance(value.text()) + 4
            below = name.sizeHint().width() + 24 + line > self.width() >= line
            row.setDirection(QBoxLayout.Direction.TopToBottom if below else QBoxLayout.Direction.LeftToRight)
            row.setSpacing(0 if below else 24)


class _Used(QWidget):
    """How much of a limit is used up."""

    def __init__(self, part: float) -> None:
        super().__init__()
        self._part = max(0.0, min(1.0, part))
        self.setFixedHeight(4)

    def paintEvent(self, _event) -> None:
        shades, painter = theme_of(self), QPainter(self)
        painter.fillRect(self.rect(), shades["line"])
        painter.fillRect(0, 0, round(self.width() * self._part), self.height(), shades["ink"])


def fitted(text: str, face: QFont, size: int, width: int, least: int = 15) -> QFont:
    """This face at this size, or smaller where the text would not fit into the width."""
    font = QFont(face)
    font.setPixelSize(size)
    while font.pixelSize() > least and QFontMetrics(font).horizontalAdvance(text) > width:
        font.setPixelSize(font.pixelSize() - 1)
    return font


def scrolling(content: QWidget) -> QScrollArea:
    """Lets this part of a page scroll up and down."""
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setAlignment(Qt.AlignmentFlag.AlignHCenter)
    area.setWidget(content)
    content.setAutoFillBackground(False)
    return area


class Page(QWidget):
    """One place of the window: its title with at most two buttons, and below it what can scroll.

    `theme` is "night" where real money is, and "" for the look that the owner has chosen.
    """

    theme = "night"

    def __init__(self, title: str, *actions: QPushButton, filled_by: QWidget | None = None) -> None:
        super().__init__()
        self.setObjectName("page")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.lead = QPushButton()  # The way back from a page below another one, or the menu of a narrow window.
        self.lead.setObjectName("symbol")
        self.title = label(title, "title", wraps=False)
        self.head = QHBoxLayout()
        self.head.setSpacing(8)
        for part in (self.lead, self.title):
            self.head.addWidget(part)
        self.head.addStretch(1)
        for action in actions:
            self.head.addWidget(action)
        self.frame = QVBoxLayout(self)
        self.frame.setContentsMargins(0, 0, 0, 0)
        self.frame.setSpacing(0)
        self.frame.addLayout(self.head)
        self.area = None
        if filled_by:
            self.frame.addWidget(filled_by, 1)
        else:
            self._build()

    def _build(self) -> None:
        """The columns, which scroll together."""
        content = QWidget()
        self.area = scrolling(content)
        self.columns = QBoxLayout(QBoxLayout.Direction.TopToBottom, content)
        self.columns.setSpacing(24)
        self.first, self.second = QVBoxLayout(), QVBoxLayout()
        for column in (self.first, self.second):
            column.setSpacing(12)
            place = QVBoxLayout()
            place.addLayout(column)
            place.addStretch(1)  # An alignment would do the same, but then Qt forgets that a narrow part gets higher.
            self.columns.addLayout(place)
        self.columns.addStretch()
        self.frame.addWidget(self.area, 1)

    def lead_with(self, sign: str, name: str) -> None:
        """The sign before the title: "back", "menu" or none."""
        self.lead.setVisible(bool(sign))
        self.lead.setAccessibleName(name)
        self.lead.setToolTip(name)
        self.lead.setProperty("sign", sign)
        self._draw_lead()

    def _draw_lead(self) -> None:
        if sign := self.lead.property("sign"):
            size = QSize(grown(24), grown(24))
            self.lead.setIconSize(size)
            self.lead.setIcon(icon(sign, theme_of(self)["ink"], size.width(), self.devicePixelRatioF()))

    def dress(self) -> None:
        dress(self, self.theme or current_theme())
        self._draw_lead()
        self.arrange()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.arrange()

    def leave(self) -> None:
        """Another page is shown now."""

    def go_on(self) -> None:
        """The way back has led here, from a page that lay below this one or below its place."""

    def in_order(self) -> list[QWidget]:
        """Its parts in the order in which the Tab key goes through them."""
        return self.findChildren(QWidget)

    def reveal(self, part: QWidget) -> None:
        """Scroll to this part."""
        if self.area is not None and self.area.isAncestorOf(part):
            self.area.ensureWidgetVisible(part)

    def arrange(self) -> None:
        side = self._arrange_head()
        if self.area is None:
            return
        room = min(self.width(), grown(CONTENT) + 2 * side)
        self.area.widget().setMaximumWidth(room)
        self.columns.setContentsMargins(side, 8, side, 24)
        beside = self.is_wide()
        self.columns.setDirection(QBoxLayout.Direction.LeftToRight if beside else QBoxLayout.Direction.TopToBottom)
        filled = any(not self.second.itemAt(index).widget().isHidden() for index in range(self.second.count()))
        for index, share in enumerate((beside, beside and filled, not beside)):  # An empty column takes no room.
            self.columns.setStretch(index, int(share))

    def _arrange_head(self) -> int:
        """Fit the title between the buttons. Returns the room that every page leaves at its sides."""
        side = 16 if self.width() < grown(641) else 24
        self.head.setContentsMargins(side, grown(6), side, grown(6))
        beside = [part for index in range(self.head.count()) if (part := self.head.itemAt(index).widget()) not in (None, self.title) and not part.isHidden()]
        room = self.width() - 2 * side - sum(part.sizeHint().width() + 8 for part in beside)
        self.title.setStyleSheet(f"font-size: {fitted(self.title.text(), self.title.font(), grown(28), room, 16).pixelSize()}px;")
        return side

    def is_wide(self) -> bool:
        return self.width() >= grown(TWO_COLUMNS)


def card(*parts: QWidget | QBoxLayout, name: str = "card") -> QFrame:
    """What belongs together, on a lighter ground."""
    found = QFrame()
    found.setObjectName(name)
    column = QVBoxLayout(found)
    column.setContentsMargins(20, 16, 20, 16)
    column.setSpacing(8)
    for part in parts:
        column.addWidget(part)
    return found


def heading(text: str, *link: QPushButton) -> QWidget:
    """The name of a list, and at its right the way to all of it."""
    line = QWidget()
    layout = QHBoxLayout(line)
    layout.setContentsMargins(4, 8, 0, 0)
    layout.addWidget(label(text, "group", wraps=False), 1)
    for part in link:
        layout.addWidget(part)
    return line


class Part(QWidget):
    """A part of a page that is built again only when what it says has changed, so that the focus and the place of the page stay."""

    def __init__(self, make: Callable[..., Iterable[QWidget]]) -> None:
        super().__init__()
        self._make, self._told = make, None
        self._column = QVBoxLayout(self)
        self._column.setContentsMargins(0, 0, 0, 0)
        self._column.setSpacing(4)

    def tell(self, *told) -> None:
        if told == self._told:
            return
        self._told, chosen = told, self.focusWidget()
        name = chosen.accessibleName() or chosen.text() if isinstance(chosen, QPushButton) and chosen.hasFocus() else ""
        empty(self._column)
        for part in (made := list(self._make(*told))):
            self._column.addWidget(part)
        for press in [press for part in made for press in part.findChildren(QPushButton)] if name else ():
            if name in (press.accessibleName(), press.text()):
                press.setFocus()
                break
        self.setVisible(bool(made))
