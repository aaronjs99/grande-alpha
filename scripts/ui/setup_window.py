"""The setup: play money and real money as two pages with one next step each; files and long texts lie behind Details."""

from __future__ import annotations

import re
from collections.abc import Callable

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QRadialGradient, QValidator
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from grande_alpha.domain.clock import utc_now
from grande_alpha.execution.candidate_profile import candidate_strategy
from grande_alpha.execution.check_words import TEST_RULES
from grande_alpha.execution.situation import play_barred
from grande_alpha.execution.worker_control import MAX_POLL_SECONDS, MIN_POLL_SECONDS
from grande_alpha.execution.worker_status import outdated_worker
from grande_alpha.ui.candidate_editor import FUNDS
from grande_alpha.ui.picture_window import HEAD, ON_PICTURE, PictureWindow, quiet, scrolled
from grande_alpha.ui.rule_row import RuleRow
from grande_alpha.ui.session_components import time_of_day, usd
from grande_alpha.ui.themes import COLORS, stylesheet, text_scale

STEPS = ("Connect", "Limits", "Approve")


class Stops(QWidget):
    """The steps to real money on one line: done, next and still to come."""

    SIDE = 10  # The glow of the first and the last reaches over the edge of the words.

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._next = 0

    def show_next(self, step: int) -> None:
        self._next = step
        self.setAccessibleName(f"Step {step + 1} of {len(STEPS)}, {STEPS[step]}" if step < len(STEPS) else "All steps are done")
        self.update()

    def paintEvent(self, event) -> None:
        painter, night = QPainter(self), COLORS["night"]
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        first, last = self.SIDE + 6.0, self.width() - self.SIDE - 6.0
        spots = [QPointF(first + (last - first) * index / (len(STEPS) - 1), 14) for index in range(len(STEPS))]
        words = self.fontMetrics()
        painter.setPen(QPen(QColor(night["faint"]), 1))
        painter.drawLine(spots[0], spots[-1])
        for index, (spot, name) in enumerate(zip(spots, STEPS, strict=True)):
            if index == self._next:
                glow, gold = QRadialGradient(spot, 14), QColor(night["gold"])
                for at, strength in ((0, .67), (.5, .3), (1, 0)):
                    gold.setAlphaF(strength)
                    glow.setColorAt(at, gold)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(glow)
                painter.drawEllipse(spot, 14, 14)
            painter.setPen(QPen(QColor(night["quiet"]), 1.4) if index > self._next else Qt.PenStyle.NoPen)
            painter.setBrush(QColor(night["gold" if index == self._next else "ink" if index < self._next else "paper"]))
            painter.drawEllipse(spot, 5, 5)
            painter.setPen(QColor(night["ink" if index == self._next else "quiet"]))
            broad = words.horizontalAdvance(name) + 2
            left = min(max(self.SIDE, spot.x() - broad / 2), self.width() - self.SIDE - broad)
            painter.drawText(QRectF(left, 26, broad, words.height() + 4), Qt.AlignmentFlag.AlignCenter, name)

    def sizeHint(self) -> QSize:
        return QSize(0, 30 + self.fontMetrics().height())


class _OptionLabel(QLabel):
    """A wrapping label that keeps its native checkbox's mouse and keyboard action."""

    def __init__(self, text: str, checkbox: QCheckBox) -> None:
        super().__init__(text)
        self.checkbox = checkbox
        self.setWordWrap(True)
        self.setMinimumWidth(0)
        policy = self.sizePolicy()
        policy.setHorizontalPolicy(QSizePolicy.Policy.Ignored)
        self.setSizePolicy(policy)
        self.setBuddy(checkbox)
        checkbox.setAccessibleName(text)
        checkbox.installEventFilter(self)
        self.setEnabled(checkbox.isEnabled())

    def eventFilter(self, watched, event):  # noqa: N802 - Qt API
        if watched is self.checkbox and event.type() == QEvent.Type.EnabledChange:
            self.setEnabled(self.checkbox.isEnabled())
        return super().eventFilter(watched, event)

    def mouseReleaseEvent(self, event):  # noqa: N802 - Qt API
        if event.button() == Qt.MouseButton.LeftButton and self.checkbox.isEnabled():
            self.checkbox.click()
            event.accept()
            return
        super().mouseReleaseEvent(event)


class Seconds(QDoubleSpinBox):
    """The time between two checks. Either decimal sign works: Qt drops the other one, which turned 2.5 into 25 on a German PC.

    Three digits behind the sign mean thousands. Such a number is refused, and the field takes back what it held before.
    """

    def __init__(self) -> None:
        super().__init__()
        self.setAccessibleName("Seconds between checks")
        self.setToolTip(f"{MIN_POLL_SECONDS} to {MAX_POLL_SECONDS} seconds")
        self.setRange(MIN_POLL_SECONDS, MAX_POLL_SECONDS)
        self.setDecimals(2)
        self.setValue(5)
        self.setSuffix(" s")
        self._kept = self.value()

    def wheelEvent(self, event) -> None:
        event.ignore()  # Scrolling the page must not edit it.

    def focusInEvent(self, event) -> None:
        self._kept = self.value()
        super().focusInEvent(event)

    def validate(self, text: str, at: int):
        if re.search(r"[.,]\d{3}", text):
            return QValidator.State.Intermediate, text, at
        point = self.locale().decimalPoint()
        return super().validate(text.replace(",", point).replace(".", point), at)

    def fixup(self, text: str) -> str:
        return f"{self.textFromValue(self._kept)}{self.suffix()}"


def _column() -> tuple[QWidget, QVBoxLayout]:
    panel = QWidget()
    column = QVBoxLayout(panel)
    column.setContentsMargins(0, 0, 0, 0)
    column.setSpacing(16)
    return panel, column


class SetupPages:
    """The controls of both pages. The session window keeps them, because it reads and switches them."""

    def _build_paper_panel(self) -> QWidget:
        panel, column = _column()
        self.paper_source = QComboBox()
        self.paper_source.setAccessibleName("Prices")
        self.paper_source.wheelEvent = lambda event: event.ignore()
        self.paper_source.addItem("Demo prices", "demo")
        self.paper_source.addItem("Real prices", "broker_quotes")
        self.paper_initial_cash = QLineEdit("1000")
        self.paper_initial_cash.setAccessibleName("Play money to start with, in dollars")
        self.paper_strategy = RuleRow(empty=TEST_RULES)
        self.paper_start_button = QPushButton("Start")
        self.paper_start_button.clicked.connect(lambda: self._spawn(self._start_paper()))
        self.paper_stop_button = QPushButton("End")
        self.paper_stop_button.clicked.connect(lambda: self._spawn(self._stop_paper()))

        column.addWidget(quiet(
            "Demo prices are made up. Real ones need Connect and an account that allows agents, and Stocks and crypto can then read "
            "news too. Fills, costs and limits differ from a live session, so a result here promises nothing."
        ))
        form = self.paper_form = self._setup_form()
        self.paper_trade_cash = QLineEdit("100")
        self.paper_trade_cash.setAccessibleName("Play money per purchase, in dollars")
        self.paper_loop_demo, repeat_row = self._paper_option("Repeat the demo until stopped")
        self.paper_news, news_row = self._paper_option("Read public news headlines")
        self.paper_social, social_row = self._paper_option("Read public Bluesky posts, unverified")
        self.paper_local_ai, ai_row = self._paper_option("Ask a local Ollama model for advice")
        self.paper_ai_model = QLineEdit()
        self.paper_ai_model.setPlaceholderText("Name of an installed model")
        self.paper_ai_model.setAccessibleName("Ollama model")
        form.addRow("Per purchase, $", self.paper_trade_cash)
        for row in (repeat_row, news_row, social_row, ai_row, self.paper_ai_model):
            form.addRow(row)
        column.addLayout(form)
        column.addStretch()

        for field in (self.paper_initial_cash, self.paper_trade_cash, self.paper_ai_model):
            field.textChanged.connect(self._paper_changed)
        self.paper_source.currentIndexChanged.connect(self._update_paper_options)
        self.paper_strategy.changed.connect(self._update_paper_options)
        self.paper_loop_demo.toggled.connect(self._refresh_controls)
        self.paper_news.toggled.connect(self._update_paper_options)
        self.paper_local_ai.toggled.connect(self._update_paper_options)
        return panel

    def _update_paper_options(self) -> None:
        """Offer only what is possible: an ETF rule reads prices only, and made-up prices have no news."""
        real = self.paper_source.currentData() == "broker_quotes"
        advised = real and self.paper_strategy.profile is None
        for option, possible in ((self.paper_loop_demo, not real), (self.paper_news, advised),
                                 (self.paper_social, advised and self.paper_news.isChecked()), (self.paper_local_ai, advised)):
            self.paper_form.setRowVisible(option.parentWidget(), possible)
            if not possible:
                option.setChecked(False)
        self.paper_form.setRowVisible(self.paper_ai_model, self.paper_local_ai.isChecked())
        self._paper_changed()

    def _paper_changed(self) -> None:
        """A refusal is only true of what was entered before."""
        if self._failure_page == "paper":
            self._clear_banner()
        self._refresh_controls()

    def _build_flow_panel(self) -> QWidget:
        panel, column = _column()
        self.connect_button = QPushButton("Connect")
        self.connect_button.clicked.connect(lambda: self._spawn(self._connect()))
        self.new_candidate_button = QPushButton("Set limits")
        self.new_candidate_button.clicked.connect(lambda: self._edit_candidate(new=True))
        self.edit_candidate_button = QPushButton("Edit limits")
        self.edit_candidate_button.clicked.connect(lambda: self._edit_candidate(new=False))
        self.review_button = QPushButton("Check and approve")
        self.review_button.clicked.connect(lambda: self._spawn(self._review()))

        self.connect_detail = quiet("Not connected")
        column.addWidget(self.connect_detail)
        self.limits_group, limits = _column()
        form = self._setup_form()
        self.candidate_edit = QLineEdit()
        self.candidate_edit.setPlaceholderText("none yet")
        self.candidate_edit.setReadOnly(True)
        self.candidate_edit.setAccessibleName("File with your limits")
        self.authorization_edit = QLineEdit(str(self.data_dir / "mixed-authorization.json"))
        self.authorization_edit.setAccessibleName("File that holds your approval")
        self.earnings_edit = QLineEdit(str(self.data_dir / "earnings.db"))
        self.earnings_edit.setAccessibleName("File with earnings reports")
        for field in (self.candidate_edit, self.authorization_edit, self.earnings_edit):  # A long path shows its end, the name.
            field.textChanged.connect(lambda _text, field=field: field.hasFocus() or field.end(False))
            field.end(False)
        for field in (self.authorization_edit, self.earnings_edit):
            field.textChanged.connect(self._review_input_changed)
        another = QPushButton("New…")
        another.clicked.connect(lambda: self._edit_candidate(new=True))
        self.poll_seconds = Seconds()
        self.poll_seconds.valueChanged.connect(self._review_input_changed)
        for name, field in (("Limits", self._path_row(self.candidate_edit, self._choose_candidate, another)),
                            ("Your approval", self._path_row(self.authorization_edit, self._choose_authorization)),
                            ("Earnings data", self._path_row(self.earnings_edit, self._choose_earnings_database)),
                            ("Check every", self.poll_seconds)):
            form.addRow(name, field)
        limits.addLayout(form)
        column.addWidget(self.limits_group)
        self.candidate_limits = quiet("You have not set any limits yet.")
        self.review_summary = QPlainTextEdit()
        self.review_summary.setReadOnly(True)
        self.review_summary.setTabChangesFocus(True)
        self.review_summary.setAccessibleName("Complete reviewed session")
        self.review_summary.setMinimumHeight(240)
        self.review_summary.document().setDocumentMargin(0)
        self.start_summary = quiet()
        for text in (self.candidate_limits, self.start_summary):
            column.addWidget(text)
        column.addWidget(self.review_summary, 1)
        column.addStretch()
        return panel

    def _setup_form(self) -> QFormLayout:
        form = QFormLayout()
        form.setHorizontalSpacing(24)
        form.setVerticalSpacing(12)
        self._setup_forms.append(form)
        return form

    @staticmethod
    def _paper_option(text: str) -> tuple[QCheckBox, QWidget]:
        checkbox = QCheckBox()
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(7)
        layout.addWidget(checkbox, 0, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(_OptionLabel(text, checkbox), 1)
        return checkbox, row

    @staticmethod
    def _path_row(field: QLineEdit, choose: Callable[[], None], *more: QPushButton) -> QWidget:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(7)
        button = QPushButton("Choose…")
        button.clicked.connect(choose)
        layout.addWidget(field, 1)
        for part in (button, *more):
            part.setAutoDefault(False)
            layout.addWidget(part)
        return row


class SetupWindow(PictureWindow):
    """One page at a time: what comes next, in one word and one line, over the picture of its kind of money."""

    tall = .3
    _arched = False

    def __init__(self, owner) -> None:
        super().__init__(owner, "Set up", scrolls=False)
        self.accounts: list[str] | None = None  # Those that allow agents, once Robinhood has told them.
        self.setMinimumSize(340, 430)
        self.tabs = QTabBar(self)
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(False)
        self.tabs.setAccessibleName("Kind of money")
        self.banner = quiet()  # What failed, in full; the short one is behind this window.
        self.banner.hide()
        self.pages = QStackedWidget()
        for part in (self.banner, self.pages):
            self.sheet.box.addWidget(part)
        for title, panel in (("Play money", owner.paper_panel), ("Live", owner.flow_panel)):
            self.tabs.addTab(title)
            area, column = scrolled(title)
            column.setContentsMargins(0, 0, 12, 0)
            column.addWidget(panel)
            self.pages.addWidget(area)
        self.amount, self.source, self.rule = owner.paper_initial_cash, owner.paper_source, owner.paper_strategy
        for part in (self.amount, self.source, self.rule):
            part.setParent(self)
        self.rule.wanted.connect(lambda: owner.open_practice_strategy(asker=self))
        self.rule.setFocusProxy(None)  # Qt would send Tab back to its button for ever.
        self.rule.setStyleSheet(stylesheet("night") + f"QLabel#ruleName {{ font-size: {round(20 * text_scale())}px; }}")
        self.rule.what.setStyleSheet(f"color: {ON_PICTURE};")
        self.source.setStyleSheet(stylesheet("night") + f"QComboBox {{ font-size: {round(20 * text_scale())}px; }}")
        self.stops = Stops(self)
        self.set_actions(owner.paper_start_button, owner.paper_stop_button, owner.connect_button, owner.new_candidate_button,
                         owner.review_button, owner.edit_candidate_button, self.details_button)
        for before, after in ((self.tabs, self.amount), (self.amount, self.source), (self.source, self.rule.edit),
                              (self.rule.edit, owner.paper_start_button)):
            QWidget.setTabOrder(before, after)
        self.tabs.currentChanged.connect(self._turn)

    def _starts(self) -> list[QWidget]:
        return [self.tabs]

    def _turn(self, page: int) -> None:
        self._night = self.sheet._night = page == 1
        self.setStyleSheet(stylesheet("night") if self._night else "")
        self.pages.setCurrentIndex(page)
        self.show_details(False)

    def show_details(self, shown: bool) -> None:
        super().show_details(shown)
        self.refresh()

    def refresh(self) -> None:
        """Say what comes next. The session window calls it whenever a control may have changed."""
        live = self.tabs.currentIndex() == 1
        self.amount.setVisible(not live)
        self.source.setVisible(not live)
        if live:
            self.rule.hide()
        self.stops.setVisible(live)
        self.banner.setVisible(bool(self.banner.text()) and self.owner._failure_page in ("", "broker" if live else "paper"))
        (self._show_live if live else self._show_paper)()

    def _show_paper(self) -> None:
        owner, status = self.owner, self.owner._status
        active = ((status.get("research") or {}).get("paper") or {}).get("active") is True
        real = self.source.currentData() == "broker_quotes"
        self.rule.setVisible(not active)  # The one that runs may be another one; it stands on the page Practice.
        for field in (self.amount, self.source, self.rule.edit):
            field.setEnabled(not active and self.sheet.isHidden())  # Under the sheet nothing can be typed unseen.
        self.large.setText("$")
        self.line.setText(
            owner._failed("paper") or (
                "Play money is running" if active else play_barred(status, owner._last_worker_status) or (
                "Connect first, under Live" if real and status.get("connected") is not True else
                "Play money" if owner.paper_start_button.isEnabled() or owner._paper_busy else
                "Not possible now, see Live" if not owner._can_connect() else
                "Something is missing, see Details" if self.amount.text().strip() else "How much play money?")))
        self.note.setText("Says nothing about live" if self.line.text() == "Play money" else "")
        button = owner.paper_stop_button if active else owner.paper_start_button
        self._slip(None if active else button)
        self.offer(button, self.details_button)
        self.show_view({"kind": "print", "light": "none"}, f"Set up. {self.line.text()}. {self.note.text()}")

    def _show_live(self) -> None:
        owner, status, told = self.owner, self.owner._status, self.owner.situation
        step, large, line, button = self.next_step()
        self.large.setText(large)
        self.line.setText(owner._failed("broker") or line)
        review, wrong = owner._review_result or {}, told.troubles[0] if told.troubles and large != told.words else None
        account = review.get("account_masked") or status.get("account_masked") or ", ".join(self.accounts or ())
        rule = f"rule {candidate_strategy(owner._candidate_document).rule.label}" if step == 2 and set(FUNDS) & set(
            owner._candidate_document["scope"]["allowed_symbols"]) else ""
        self.note.setText(wrong.told or wrong.words if wrong else "New limits wait for the next session" if owner._next_candidate else ", ".join(filter(None, (
            f"Account {account.replace('•', '')}", rule))) if account and status.get("connected") is True else "")
        self.stops.show_next(step)
        self._slip(button)
        self.offer(*filter(None, (button, owner.edit_candidate_button if step == 2 else None, self.details_button)))
        now = utc_now()
        self.show_view({"kind": "live", "light": told.light or ("point" if step == 3 else "none"), "at": time_of_day(now, now) or 0},
                       " ".join(filter(None, (f"Live. {large}.", f"{self.line.text()}.", self.note.text()))))

    def next_step(self) -> tuple[int, str, str, QPushButton | None]:
        """Which stop is next, its words and its button. While money may trade it says what the bar says."""
        owner, status, told = self.owner, self.owner._status, self.owner.situation
        if status.get("running") is True:
            return 3, told.words, told.line, None
        if owner._busy == "connect":
            return 0, "Sign in", "in your browser", owner.connect_button
        if status.get("connected") is not True and not owner._can_connect():
            if status.get("absent") is True and status.get("recorded_running") is True:
                return 0, "Press STOP first", "Then connect and approve again", None
            return 0, told.words or "No answer", told.line or "GRANDE does not answer", None
        if status.get("connected") is not True or self.accounts == []:
            return 0, "Robinhood", "No account allows agents" if self.accounts == [] else "You sign in in your browser", owner.connect_button
        if outdated_worker(status):
            return 0, "Older version", "Stop and exit GRANDE, then open it again", None
        if owner._candidate_editor is not None:
            return 1, "Your limits", "Save or close them first", owner.edit_candidate_button
        if owner._candidate_document is None:
            return 1, "Your limits", "You decide what GRANDE may do", owner.new_candidate_button
        if unready := owner._unready():
            return 1, *unready, None if unready[1].startswith("Details") else owner.edit_candidate_button
        terms = owner._candidate_document["scope"]
        symbols = terms["allowed_symbols"]
        funds = " and ".join(symbols) if len(symbols) < 3 else f"{', '.join(symbols[:2])} and {len(symbols) - 2} more"
        buys = candidate_strategy(owner._candidate_document).name != "cash" or bool(set(symbols) - set(FUNDS))
        return 2, usd(terms["max_exposure_usd"]) if buys else "Buys nothing", {"check": "Checking with Robinhood…", "start": "Starting…"}.get(
            owner._busy, f"GRANDE buys up to this, {funds}" if buys else "This rule stays in cash"), owner.review_button

    def _slip(self, chosen: QPushButton | None) -> None:
        for button in self._actions:
            if button.objectName() != (name := "primary" if button is chosen else ""):
                button.setObjectName(name)
                button.style().unpolish(button)
                button.style().polish(button)

    def _place(self) -> None:
        super()._place()
        edge, room = self.edge, self.width() - 2 * self.edge
        self.tabs.setGeometry(edge - 2, 12, room, self.tabs.sizeHint().height())
        top = HEAD - (12 if self._night else 24)
        self.sheet.setGeometry(0, top, self.width(), self.height() - top)
        margins = self.sheet.frame.contentsMargins()
        margins.setTop(30)
        self.sheet.frame.setContentsMargins(margins)
        self.tabs.raise_()

    def _land(self, foot: int) -> int:
        """Live has its stops on the land below the picture."""
        land, high = self.height() - foot, self.stops.sizeHint().height()
        if self.tabs.currentIndex() != 1:
            return land
        self.stops.setGeometry(self.edge - Stops.SIDE, land - high, self.width() - 2 * (self.edge - Stops.SIDE), high)
        return land - high - 12

    def _place_words(self, land: int) -> int:
        live, low = self.tabs.currentIndex() == 1, self.height() < 280 * (1 + text_scale())
        self.note.setVisible(live or not low)
        end = super()._place_words(land)
        if live:
            if end + 24 > land:  # The quietest words go before they lie in the light above the stops. The approval has them too.
                self.note.hide()
                end = super()._place_words(land)
            return end
        large, size = self.large.geometry(), self.large.font().pixelSize()
        dollar = self.large.fontMetrics().horizontalAdvance("$")
        self.amount.setGeometry(large.x() + dollar, large.y(), min(
            self.amount.fontMetrics().horizontalAdvance(self.amount.text() or "0") + 14, large.width() - dollar), int(size * 1.25))
        choice = self.source.sizeHint()
        self.rule.what.setVisible(not low)
        self.rule.adjustSize()
        beside = self.line.x() + self.line.fontMetrics().horizontalAdvance(self.line.text()) + 20
        if beside + choice.width() < self.width() - self.edge - 8:
            self.source.setGeometry(beside, self.line.geometry().center().y() - choice.height() // 2, choice.width(), choice.height())
        else:
            self.source.setGeometry(self.line.x(), end - 14, choice.width(), choice.height())
            end += choice.height()
        room = self.width() - self.line.x() - self.edge - 4
        self.rule.setGeometry(self.line.x(), end - (22 if low else 8), room, max(self.rule.heightForWidth(room), self.rule.sizeHint().height()))
        return end + self.rule.height()

    def _set_large(self, width: float, height: float) -> int:
        if self.tabs.currentIndex() == 1:
            return super()._set_large(width, height)
        self.large.setText(f"${self.amount.text()}")
        drop, size = super()._set_large(width - 14, height), self.large.font().pixelSize()
        self.large.setText("$")
        self.amount.setStyleSheet(f"QLineEdit {{ color: {ON_PICTURE}; font-size: {size}px; font-family: 'Grande Light'; padding: 0;"
                                  f" border-bottom-color: {COLORS['night']['faint']}; }}")
        return drop
