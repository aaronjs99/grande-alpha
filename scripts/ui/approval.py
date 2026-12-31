"""The approval of real money: every limit in a few words, the exact terms one step away, and one word to type."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QValidator
from PySide6.QtWidgets import QBoxLayout, QGridLayout, QLabel, QLineEdit, QPushButton, QWidget

from grande_alpha.execution.situation import clock, instant, rule_name
from grande_alpha.strategy.choices import in_words
from grande_alpha.strategy.registry import parse_strategy
from grande_alpha.ui.candidate_editor import FUNDS
from grande_alpha.ui.picture_window import ON_PICTURE, PictureWindow, quiet, scrolled, words
from grande_alpha.ui.session_components import review_text, time_of_day, usd
from grande_alpha.ui.themes import COLORS, fit_screen, large_font, text_scale

NIGHT = COLORS["night"]


def _when(at: datetime, now: datetime) -> str:
    """The time on this PC's clock; the exact terms show it as it was approved."""
    at, days = at.astimezone(), (at.astimezone().date() - now.astimezone().date()).days
    day = "today" if days == 0 else "tomorrow" if days == 1 else f"{at:%A}" if 1 < days < 7 else f"{at:%b} {at.day}"
    return f"{day}{'' if at.year == now.astimezone().year or 0 <= days < 7 else f', {at.year}'}\n{clock(at)}"


class TypedWord(QLineEdit):
    """The word stands there pale and fills with light; only its next letter can be typed."""

    def __init__(self, word: str) -> None:
        super().__init__()
        self._word = word
        self.setAccessibleName(f"Type {word}")
        self.setValidator(_NextLetter(word, self))
        self.setAttribute(Qt.WidgetAttribute.WA_MacShowFocusRect, False)

    def fit(self, room: int) -> None:
        """As large as the text of this PC, or smaller where the word would not fit."""
        size = round(26 * text_scale())
        while size > 14:
            self.setStyleSheet(f"QLineEdit {{ background: transparent; border: none; font-size: {size}px; }}")
            self.ensurePolished()
            if self.fontMetrics().horizontalAdvance(self._word) + 4 * len(self._word) + 2 <= room:
                break
            size -= 1
        self.setFixedSize(room, round(size * 1.77))

    @property
    def complete(self) -> bool:
        return self.text() == self._word

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        lit, pale = QColor(NIGHT["gold"]), QColor(NIGHT["quiet"])
        x, high = 0.0, self.fontMetrics().ascent()
        line = self.height() - round(high * .6)
        for index, letter in enumerate(self._word):
            if index == len(self.text()) and self.hasFocus():
                painter.setPen(QPen(lit, 1.5))
                painter.drawLine(QPointF(x, line - high * .95), QPointF(x, line + high * .17))
            painter.setPen(lit if index < len(self.text()) else pale)
            painter.drawText(QPointF(x + 2, line), letter)
            x += self.fontMetrics().horizontalAdvance(letter) + 4
        painter.setPen(QPen(lit if self.hasFocus() or self.complete else pale, 2 if self.hasFocus() else 1))
        painter.drawLine(QPointF(0, self.height() - 1), QPointF(x, self.height() - 1))


class _NextLetter(QValidator):
    def __init__(self, word: str, parent) -> None:
        super().__init__(parent)
        self._word = word

    def validate(self, text: str, position: int):
        text = text.upper()
        state = (QValidator.State.Acceptable if text == self._word else
                 QValidator.State.Intermediate if self._word.startswith(text) else QValidator.State.Invalid)
        return state, text, position


class StartApprovalDialog(PictureWindow):
    """Request typed approval for one exact, worker-reviewed session scope.

    The words and the terms are one column over the picture, which gets the room between them. Where that is not enough,
    the column scrolls; what can happen, the word to type, the buttons and STOP always stand below it.
    """

    def __init__(self, owner, review: dict[str, Any], note: str = "") -> None:
        """`note` says which fund costs too much for one order at night."""
        super().__init__(owner, "Approve real money", night=True)
        self.review, self.phrase = review, "AUTHORIZE"
        self.setMinimumSize(340, 440)
        fit_screen(self, 560, 760)
        limits, now = review.get("limits") or {}, datetime.now().astimezone()
        self.mark.setText(f"Account {(review.get('account_masked') or '?').lstrip('•')}")
        self.lead = words(self, "line")
        late = review.get("can_buy") is False  # The rule cannot buy before this approval ends, or never does.
        self.lead.setText("Buys" if late else "Buys up to")
        self.large.setText("nothing" if late else usd(limits.get("max_exposure_usd")))
        allowed, rule = set(review.get("allowed_symbols") or ()), _strategy(review)
        by = f", {'fund ' if allowed - set(FUNDS) else ''}strategy {rule}" if rule and allowed & set(FUNDS) else ""
        self.line.setText(("before it ends" if late else f"{usd(limits.get('max_order_usd'))} per order") + by)
        orders, most = limits.get("max_orders", "?"), usd(limits.get("max_daily_notional_usd"))
        starts, self.ends = instant(review.get("starts_at")), instant(review.get("expires_at"))
        self.start = f"from {_when(starts, now)}\n" if starts and starts > now else ""
        self.term = self._fact("")
        self.facts = [self._fact(_symbols(review.get("allowed_symbols") or ())), self.term,
                      self._fact(f"loss limit\n{usd(limits.get('max_daily_loss_usd'))}"),
                      self._fact(f"{most} daily\n{orders} order{'' if orders == 1 else 's'}")]
        self._risks = (*(("Replaces your earlier approval.",) if review.get("replaces_approval") else ()),
                       *(("Robinhood asks you about each order.",) if review.get("approvals_required") else ()),
                       "You can lose all of it.", "No proven edge.", "STOP does not sell.", "The loss limit only stops buying.",
                       "Day and night." if review.get("night") else "Only in the day.", "One device only.")
        self.risk, self.nightly = self._fact(""), self._fact("" if not review.get("night") else " ".join(filter(None, (
            "At night whole shares at a fixed price; past prices showed no extra gain.",
            "If GRANDE is cut off, a night order can stay open until 8 PM New York.", note))))
        self.nightly.setVisible(bool(self.nightly.text()))
        self.column, column = scrolled("What you approve")
        self.column.setParent(self)
        self.head, self.grid, self._columns = QBoxLayout(QBoxLayout.Direction.TopToBottom), QGridLayout(), 0
        self.head.setSpacing(0)
        self.grid.setSpacing(16)
        for part in (self.lead, self.large):
            self.head.addWidget(part)
        column.setSpacing(0)
        column.addLayout(self.head)
        column.addWidget(self.line)
        column.addStretch(1)
        column.addLayout(self.grid)
        column.addSpacing(16)
        column.addWidget(self.nightly)
        self.prompt = words(self, "line")
        self.prompt.setText("Type")
        self.entry = TypedWord(self.phrase)
        self.entry.setParent(self)
        self.entry.textChanged.connect(self._typed)
        self.approve_button, self.back_button = QPushButton("Approve"), QPushButton("Back")
        self.approve_button.setObjectName("primary")
        self.approve_button.clicked.connect(self.accept)
        self.back_button.clicked.connect(self.reject)
        self._typed()
        self._build_terms(review)
        self.set_actions(self.approve_button, self.details_button, self.back_button)
        QWidget.setTabOrder(self.entry, self.approve_button)
        self.show_details(False)
        until = time_of_day(self.ends, now) if self.ends else None
        self.show_view({"kind": "note", "at": time_of_day(now, now) or 0, "until": 2 if self.ends and until is None else until},
                       f"{self.mark.text()}. {self.lead.text()} {self.large.text()}, {self.line.text()}, {self.term.text()}".replace("\n", " "))

    def _fact(self, text: str) -> QLabel:
        fact = words(self, "", round(18 * text_scale()))
        fact.setText(text)
        fact.setWordWrap(True)
        fact.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        return fact

    @property
    def authorization(self) -> str:
        """What the worker gets: the typed word for the terms that this window shows, never for a newer review."""
        return f"{self.entry.text()} {self.review['scope_digest']}"

    def _build_terms(self, review: dict[str, Any]) -> None:
        area, box = scrolled("Complete worker-reviewed session terms")
        box.setContentsMargins(0, 0, 12, 0)
        box.setSpacing(16)
        digest = review["scope_digest"]
        for text in (review.get("evidence") or "", review_text(review).replace(
                digest, "\u200b".join(digest[at:at + 8] for at in range(0, len(digest), 8))),  # It may wrap there.
                     "Before every order GRANDE checks the account, this setup, your approval, the market hours and these "
                     "limits again. STOP prevents new orders; an order already sent can still fill.",
                     "Approving also withdraws your earlier approval, which was for another setup, account or trading rule."
                     if review.get("replaces_approval") else ""):
            if text:
                label = quiet(text, "")
                label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                box.addWidget(label)
        self.sheet.box.addWidget(area)

    def show_details(self, shown: bool) -> None:
        super().show_details(shown)
        self.details_button.setText("Close terms" if shown else "Terms")
        self._place()

    def _typed(self) -> None:
        """Approve needs the whole word and a time that has not ended meanwhile."""
        now = datetime.now().astimezone()
        ended = self.ends is not None and self.ends <= now
        self.term.setText("has ended" if ended else self.start + (
            f"until {_when(self.ends, now)}" if self.ends else "no end date" if self.review.get("expires_at") is None else "until ?"))
        self.approve_button.setEnabled(self.entry.complete and not ended)

    def accept(self) -> None:
        self._typed()
        if self.approve_button.isEnabled():
            super().accept()

    def keyPressEvent(self, event) -> None:
        if event.key() not in (Qt.Key.Key_Return, Qt.Key.Key_Enter):  # Enter must never start real-money trading.
            super().keyPressEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.entry.setFocus()

    def _place(self) -> None:
        super()._place()
        margins = self.sheet.frame.contentsMargins()
        margins.setBottom(self.height() - self.risk.y() + 12)
        self.sheet.frame.setContentsMargins(margins)
        self.column.stackUnder(self.sheet)
        for part in (self.risk, self.prompt, self.entry):
            part.raise_()

    def _land(self, foot: int) -> int:
        """Below stand what can happen, the word to type and the buttons; the column has the rest. Returns where its terms begin."""
        edge, room, scale = self.edge, self.width() - 2 * self.edge, text_scale()
        self.prompt.adjustSize()
        beside = self.prompt.width() + 12
        self.entry.fit(room - beside)
        y = self.height() - foot - self.entry.height() + 6
        self.entry.move(edge + beside, y)
        self.prompt.move(edge, y + (self.entry.height() - self.prompt.height()) // 2 - 2)
        content = self.column.widget()
        for size in range(round(18 * scale), 13, -1):  # In a low window all of it becomes smaller, and then what can happen alone, so that the limits keep room.
            for label in (*self.facts, self.nightly, self.risk):
                label.setStyleSheet(f"color: {ON_PICTURE}; font-size: {size if label is self.risk else max(size, round(14 * scale))}px;")
                label.ensurePolished()
            high = self._write_risk(room)
            self.column.setGeometry(edge, self._head, room + 8, y - high - 20 - self._head)  # Its bar takes 8 pixels, never of the words.
            self._fit(room, low=self.column.height() < 440 * scale)
            self._set_columns(room)
            content.layout().activate()
            if (needed := content.layout().heightForWidth(room)) <= self.column.height() or size <= 14 * scale and self.column.height() >= 170:
                break
        self.risk.setGeometry(edge, y - high - 6, room, high)
        content.resize(room + 8 * (needed <= self.column.height()), max(needed, self.column.height()))  # Before it is shown its viewport has no size.
        content.layout().activate()
        return self._head + self.facts[0].y() - 16

    def _set_columns(self, room: int) -> None:
        columns = next(count for count, least in ((4, 440), (2, 250), (1, 0)) if room >= least * text_scale() and (count == 1 or room >= sum(
            max(fact.minimumSizeHint().width() for fact in self.facts[at::count]) + 16 for at in range(count)) - 16))
        if columns != self._columns:
            self._columns = columns
            for column in range(4):
                self.grid.setColumnStretch(column, (5, 6, 4, 5)[column] if columns == 4 else column < columns)
            for index, fact in enumerate(self.facts):
                self.grid.addWidget(fact, index // columns, index % columns)

    def _write_risk(self, room: int) -> int:
        """What can happen is always seen whole. No sentence is torn apart, unless that saves a line. Returns its height."""
        high = {}
        if max(map(self.risk.fontMetrics().horizontalAdvance, self._risks)) <= room:
            self.risk.setText(whole := " ".join(risk.replace(" ", "\u00a0") for risk in self._risks))
            high[whole] = self.risk.heightForWidth(room)
        self.risk.setText(text := " ".join(self._risks))
        high[text] = self.risk.heightForWidth(room)
        self.risk.setText(min(high, key=high.get))
        return min(high.values())

    def _fit(self, room: int, *, low: bool) -> None:
        """No sum is ever cut: it becomes smaller. In a low window it stands beside its words, unless it would be smaller than they are."""
        scale, words, text = text_scale(), self.lead.sizeHint().width() + 12, self.large.text()
        beside = low and large_font(text, room - words).pixelSize() >= 26 * scale
        size = min(round((40 if low else 84) * scale), large_font(text, room - words if beside else room).pixelSize())
        self.head.setDirection(QBoxLayout.Direction.LeftToRight if beside else QBoxLayout.Direction.TopToBottom)
        self.head.setSpacing(12 if beside else 0)
        self.head.setStretch(1, 1)
        self.large.setStyleSheet(f"color: {ON_PICTURE}; font-size: {size}px;")
        self.line.setStyleSheet(f"color: {ON_PICTURE}; font-size: {round((19 if low else 26) * scale)}px;")

    def _place_words(self, land: int) -> int:
        self.mark.adjustSize()
        self.mark.move(self.edge, 22)
        return self._head + self.line.geometry().bottom() + 24


def _strategy(review: dict[str, Any]) -> str:
    """The strategy with the numbers of its sliders, as the phone names it: what is approved is never only a name."""
    if not (profile := review.get("strategy")):
        return rule_name(review.get("strategy_label") or "")
    return in_words(parse_strategy(profile), review["allocation_policy"]["min_regime_confidence"])


def _symbols(symbols) -> str:
    shown = ("\n" if len(symbols) < 3 else " ").join(symbols[:6])
    return f"{shown} and {len(symbols) - 6} more" if len(symbols) > 6 else shown or "no symbols"
