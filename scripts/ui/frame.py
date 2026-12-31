"""The window's frame: the pane with its places at the left, one page beside it, and at the foot the bar with STOP."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter
from PySide6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from grande_alpha.execution.situation import Bar
from grande_alpha.ui.icons import icon
from grande_alpha.ui.page import Page, Sign, button, dress, fitted, label, theme_of
from grande_alpha.ui.themes import current_theme, grown

PLACES = {"home": ("Home", "home"), "activity": ("Activity", "activity"), "practice": ("Practice", "flask"), "limits": ("Limits", "limits"),
          "settings": ("Settings", "gear")}
WORDS_FROM, SIGNS_FROM = 1008, 641  # The width of the window from which the pane has words, and from which it stands beside the page at all.
WITH_WORDS, SIGNS_ONLY = 240, 56
WRAPS = Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignVCenter


class _Place(QPushButton):
    """One place: its sign, and its word where the pane has room for it. A bar at the left marks where one is."""

    def __init__(self, name: str) -> None:
        super().__init__()
        word, self._sign = PLACES[name]
        self.setAccessibleName(word)
        self.setCheckable(True)
        self.setAutoDefault(False)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.words = True

    def paintEvent(self, _event) -> None:
        shades, painter, tall = theme_of(self), QPainter(self), self.height()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        chosen, box = self.isChecked(), self.rect().adjusted(4, 0, -4, 0)
        if chosen or self.underMouse():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(shades["over"]))
            painter.drawRoundedRect(box, 8, 8)
        if chosen:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(shades["fill"]))
            painter.drawRoundedRect(QRect(4, tall // 4, 3, tall - tall // 2), 1.5, 1.5)
        size = grown(24)
        painter.drawPixmap(grown(SIGNS_ONLY - 24) // 2, (tall - size) // 2,
                           icon(self._sign, shades["ink"], size, self.devicePixelRatioF(), shades["over"] if chosen else ""))
        if self.words:
            font = QFont(self.font())
            font.setBold(chosen)
            painter.setFont(font)
            painter.setPen(QColor(shades["ink"]))
            painter.drawText(self.rect().adjusted(grown(SIGNS_ONLY), 0, -8, 0), Qt.AlignmentFlag.AlignVCenter, self.accessibleName())
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QColor(shades["fill"]))
            for inset in (.5, 1.5):
                painter.drawRoundedRect(box.toRectF().adjusted(inset, inset, -inset, -inset), 8, 8)


class Pane(QWidget):
    """The places of the window. Settings stand at the foot."""

    chosen = Signal(str)

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAccessibleName("Places")
        self.places = {name: _Place(name) for name in PLACES}
        group, column = QButtonGroup(self), QVBoxLayout(self)
        column.setSpacing(4)
        for name, place in self.places.items():
            if name == "settings":
                column.addStretch()
            group.addButton(place)
            column.addWidget(place)
            place.clicked.connect(lambda _checked=False, name=name: self.chosen.emit(name))

    def arrange(self, *, words: bool) -> None:
        self.layout().setContentsMargins(0, grown(8), 0, grown(8))
        for place in self.places.values():
            place.words = words
            place.setFixedHeight(grown(40))
            place.setToolTip("" if words else place.accessibleName())
            place.update()

    def paintEvent(self, _event) -> None:
        QPainter(self).fillRect(self.rect(), QColor(theme_of(self)["nav"]))


class _Lines(QPushButton):
    """The two lines of the bar. They open the details of what runs."""

    def __init__(self) -> None:
        super().__init__()
        self.setAutoDefault(False)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumWidth(1)
        self.lines = ("", "")

    def set_in(self, width: int) -> list[tuple[str, QFont, int]]:
        """Each line as large as it fits into this width, and how high it gets. At the largest text of Windows a narrow window has little
        room beside STOP: then a line goes on below itself, because nothing of it may be cut off."""
        large, room, found = QFont(self.font()), QRect(0, 0, width - 16, 1000), []
        large.setBold(True)
        for text, face, size in zip(self.lines, (large, self.font()), (18, 16), strict=True):
            font = fitted(text, face, grown(size), room.width())
            found.append((text, font, QFontMetrics(font).boundingRect(room, WRAPS, text).height()))
        return found

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        shades, painter, lines = theme_of(self), QPainter(self), self.set_in(self.width())
        y = (self.height() - sum(height for _text, _font, height in lines)) // 2
        for (text, font, height), shade in zip(lines, ("ink", "soft"), strict=True):
            painter.setFont(font)
            painter.setPen(QColor(shades[shade]))
            painter.drawText(QRect(8, y, self.width() - 16, height), WRAPS, text)
            y += height


class SessionBar(QWidget):
    """What runs, in two lines, and STOP. It stands outside the pages, so that every one of them keeps it."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.sign, self.lines, self.stop = Sign(), _Lines(), QPushButton("STOP")
        self.stop.setObjectName("stop")
        self.stop.setAutoDefault(False)
        self.stop.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 0, 8, 0)
        layout.setSpacing(4)
        layout.addWidget(self.sign)
        layout.addWidget(self.lines, 1)
        layout.addWidget(self.stop)
        self.told: Bar | None = None
        self.hide()

    def tell(self, bar: Bar | None, *, stopping: bool = False) -> None:
        """Show these two lines; without them nothing runs for certain, and there is nothing to stop. While a STOP is on its way its
        button has a ring and can be pressed again."""
        self.told = bar
        self.setVisible(bar is not None)
        if bar is None:
            return
        dress(self, "light" if bar.play else "night")
        self.sign.tell(bar.icon)
        self.lines.lines = (bar.line1, bar.line2)
        self.lines.setAccessibleName(". ".join(filter(None, (bar.line1, bar.line2, "Open details"))))
        self.lines.update()
        self.stop.setIcon(QIcon(icon("ring", "#ffffff", grown(16), self.devicePixelRatioF())) if stopping else QIcon())
        self.stop.setIconSize(QSize(grown(16), grown(16)))
        self.stop.setVisible(bar.icon != "square")  # Stopped: said for ten seconds, with nothing left to stop.
        self.stop.setAccessibleName("STOP play money" if bar.play else "STOP. The state is not known" if bar.icon == "question" else "STOP live trading")

    def tall(self, width: int) -> int:
        """How high it has to be at this width."""
        margins, stop = self.layout().contentsMargins(), self.stop.minimumSizeHint()
        room = width - margins.left() - margins.right() - self.sign.width() - stop.width() - 2 * self.layout().spacing()
        return max(grown(64), stop.height() + 16, sum(height for _text, _font, height in self.lines.set_in(room)) + 8)

    def paintEvent(self, _event) -> None:
        shades, painter = theme_of(self), QPainter(self)
        play = self.told is not None and self.told.play
        painter.fillRect(self.rect(), QColor("#ffffff" if play else shades["over"]))
        painter.fillRect(0, 0, self.width(), 1, QColor(shades["edge" if play else "line"]))


class Frame(QWidget):
    """Holds the pane, the pages, a note and the bar, and knows which page is shown."""

    def __init__(self, parent: QWidget, *, open_details: Callable[[], object]) -> None:
        super().__init__(parent)
        self.pages: dict[str, Page] = {}
        self.stack, self.pane, self.bar = QStackedWidget(self), Pane(self), SessionBar(self)
        self.note, self.scrim = QWidget(self), QPushButton(self)
        self.note.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.note.setObjectName("page")
        line = QHBoxLayout(self.note)
        line.setContentsMargins(16, 8, 8, 8)
        self.note_text, self.note_more = label("", "strong"), button("Details", open_details)
        line.addWidget(self.note_text, 1)
        line.addWidget(self.note_more)
        self.note.hide()
        self.scrim.setAccessibleName("Close the menu")
        self.scrim.setStyleSheet("background: rgba(2, 6, 16, 150); border: none; border-radius: 0;")
        self.scrim.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.scrim.clicked.connect(self.close_pane)
        self.scrim.hide()
        self.pane.chosen.connect(self.show_page)
        self.bar.lines.clicked.connect(lambda: open_details())
        self.shown, self._below, self._opened = "", [], False
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setAccessibleName("GRANDE Alpha")

    def add(self, name: str, page: Page) -> None:
        """A page; one whose name is not a place lies below another page and has a way back."""
        self.pages[name] = page
        self.stack.addWidget(page)
        page.lead.clicked.connect(self._lead)

    def show_page(self, name: str, *, over: bool = False) -> None:
        """Show a page. One that is no place lies below the place from which it was opened, or with `over` below the page that is shown now."""
        left = self.pages[self.shown] if self.shown not in ("", name) else None
        if name in PLACES:
            self.pane.places[name].setChecked(True)
            self._below = []
        elif over:
            self._below.append(self.shown)
        elif self.shown in PLACES:
            self._below = [self.shown]
        self.shown, self._opened = name, False
        self.stack.setCurrentWidget(self.pages[name])  # Before the pane goes: the focus that it had needs a page to go to.
        self.arrange()
        if left:
            left.leave()

    def go_back(self) -> None:
        """Esc: close the pane, or leave a page that lies below another one."""
        if self._opened:
            self.close_pane()
        elif self._below:
            self.show_page(self._below.pop())
            self.pages[self.shown].go_on()

    def _lead(self) -> None:
        if self._below:
            self.go_back()
        else:
            self.open_pane()

    def open_pane(self) -> None:
        """F10: into the pane, which a narrow window first has to open."""
        self._opened = self._narrow()
        self.arrange()
        next(place for place in self.pane.places.values() if place.isChecked()).setFocus()

    def close_pane(self) -> None:
        self._opened = False
        self.arrange()

    def say(self, text: str, *, more: bool = False) -> None:
        """One line above the bar: what was just done, or what did not work. `more` leads to the whole of it."""
        self.note_text.setText(text)
        self.note_more.setVisible(more)
        self.note.setVisible(bool(text))
        self.arrange()

    def dress(self) -> None:
        """The look that the owner has chosen changes the pane and the pages without real money."""
        look = current_theme()
        dress(self.pane, "light" if look == "light" else "night")
        dress(self.note, "light")
        for page in self.pages.values():
            page.dress()
        self.arrange()

    def focusNextPrevChild(self, forward: bool) -> bool:  # noqa: N802 - Qt API
        """Tab goes through the pane, the page and the bar, and past a page that an opened pane covers. Qt would put what a page has
        built again behind the bar."""
        page = self.pages[self.shown]
        parts = [part for part in (*self.pane.findChildren(QWidget), *(() if self._opened else (*page.in_order(), *self.note.findChildren(QWidget))), *self.bar.findChildren(QWidget))
                 if part.focusPolicy() & Qt.FocusPolicy.TabFocus and part.isVisibleTo(self) and part.isEnabled()]
        if not parts:  # Between two pages there may be none for a moment.
            return False
        chosen = self.focusWidget()
        at = parts.index(chosen) if chosen in parts else -1 if forward else 0
        part = parts[(at + (1 if forward else -1)) % len(parts)]
        part.setFocus(Qt.FocusReason.TabFocusReason if forward else Qt.FocusReason.BacktabFocusReason)
        page.reveal(part)
        return True

    def _narrow(self) -> bool:
        return self.width() < grown(SIGNS_FROM)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.arrange()

    def arrange(self) -> None:
        if not self.pages:
            return
        width, height, narrow = self.width(), self.height(), self._narrow()
        words = self._opened or width >= grown(WORDS_FROM)
        self._opened &= narrow
        side = grown(WITH_WORDS if words else SIGNS_ONLY)
        left, foot = 0 if narrow else side, height
        self.pane.arrange(words=words)
        if self.bar.told is not None:
            tall = self.bar.tall(width - left)
            foot -= tall
            self.bar.setGeometry(left, foot, width - left, tall)
        self.pane.setVisible(not narrow or self._opened)
        self.pane.setGeometry(0, 0, side, foot if narrow else height)  # An opened pane never covers STOP.
        page = foot
        if not self.note.isHidden():
            tall = self.note.layout().totalHeightForWidth(width - left)
            page -= tall
            self.note.setGeometry(left, page, width - left, tall)
        self.stack.setGeometry(left, 0, width - left, page)
        self.scrim.setVisible(self._opened)
        self.scrim.setGeometry(0, 0, width, foot)
        if self._opened:
            self.scrim.raise_()
            self.pane.raise_()
        for name, shown in self.pages.items():
            shown.lead_with(*("", "") if name in PLACES and not narrow else ("menu", "Menu (F10)") if name in PLACES else ("back", "Back (Esc)"))
