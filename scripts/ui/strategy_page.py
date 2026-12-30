"""The page Strategy: choose a rule by its picture, move its sliders, and see on a real day when it would have bought and sold.

Python judges and words all of it (execution/strategy_look.py, strategy/choices.py), in a thread of its own, so that the window never waits.
This page only asks and draws. It shows an answer only while it belongs to the rule, the day and the numbers on screen.
"""

from __future__ import annotations

import html
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from datetime import datetime
from functools import partial
from typing import Any

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAccessible, QAccessibleAnnouncementEvent, QIcon
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from grande_alpha.execution.check_words import TEST_RULES
from grande_alpha.execution.situation import clock
from grande_alpha.execution.strategy_look import EXAMPLE, look, recorded_days
from grande_alpha.interfaces.phone_view import least_confidence, rules
from grande_alpha.strategy import choices
from grande_alpha.strategy.base import SETTINGS
from grande_alpha.strategy.past_years import NO_EDGE
from grande_alpha.strategy.registry import StrategyProfile, parse_strategy, strategy_profile
from grande_alpha.ui.file_window import ask_file
from grande_alpha.ui.icons import icon
from grande_alpha.ui.page import CONTENT, Facts, Page, Row, Sign, button, label, scrolling, theme_of
from grande_alpha.ui.popup import Popup
from grande_alpha.ui.rule_row import JSON, read_rule, save_profile
from grande_alpha.ui.strategy_parts import GAP, Amount, Cards, Chip, Flow, Slide, Trouble, Way
from grande_alpha.ui.strategy_plot import Plot, pale
from grande_alpha.ui.themes import FACES, grown

CARD = 186  # How wide a card is where the cards stand beside the picture.
MORE = {"label": "More in Practice", "few": "Play money", "what": "Rules that only play money may use", "profile": {"name": "bend"}}


def count(number: int, thing: str) -> str:
    return f"{number} {thing}{'' if number == 1 else 's'}"


def buys_of(spot: dict[str, Any]) -> str:
    """How often it buys in the picture. What was bought before the opening is not counted."""
    return count(sum(mark["buys"] and mark["at"] >= 0 for mark in spot["marks"]), "buy")


class _Symbol(QPushButton):
    """A small button with a sign alone."""

    def __init__(self, sign: str, name: str, action: Callable[[], object]) -> None:
        super().__init__()
        self._sign = sign
        self.setObjectName("symbol")
        self.setAutoDefault(False)
        self.setAccessibleName(name)
        self.setToolTip(name)
        self.clicked.connect(lambda: action())

    def draw(self) -> None:
        shades, size = theme_of(self), grown(22)
        self.setIconSize(QSize(size, size))
        self.setIcon(QIcon(icon(self._sign, shades["ink" if self.isEnabled() else "edge"], size, self.devicePixelRatioF())))


class _Finer(QWidget):
    """The settings of a rule that have no slider, for play money."""

    changed, faulty = Signal(object), Signal()

    def __init__(self, rule: dict[str, Any], profile: StrategyProfile, *buttons: QPushButton) -> None:
        super().__init__()
        self._begins, self._fields = profile, {}
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(8)
        if len(rule["intervals"]) > 1:
            column.addWidget(label("One step", "strong"))
            column.addWidget(steps := Flow())
            chips = {seconds: Chip(count(seconds // 60, "minute"), f"One step is {count(seconds // 60, 'minute')}", partial(self._step, seconds)) for seconds in rule["intervals"]}
            steps.fill(list(chips.values()))
            self._chips = chips
            self._show_step()
        slides = {slider.key for slider in choices.CHOICES[profile.name].sliders}
        for key, value in profile.as_dict()["parameters"].items():
            if key in slides:
                continue
            name, unit = re.fullmatch(r"(.*?)(?: \((.*)\))?", SETTINGS[key].label).groups()
            field, trouble, line, words = Amount(unit or ""), Trouble(), QHBoxLayout(), QVBoxLayout()
            field.setText(str(SETTINGS[key].shown(value)))
            field.setAccessibleName(SETTINGS[key].label)
            field.setFixedWidth(grown(140))
            field.textEdited.connect(self._read)
            words.setSpacing(0)
            words.addWidget(label(name, "strong"))
            words.addWidget(label(SETTINGS[key].help, "small"))
            line.setSpacing(12)
            line.addLayout(words, 1)
            line.addWidget(field)
            column.addLayout(line)
            column.addWidget(trouble)
            self._fields[key] = field, trouble
        foot = Flow()
        foot.fill(list(buttons))
        column.addWidget(foot)

    def _show_step(self) -> None:
        for seconds, chip in self._chips.items():
            chip.tell(seconds == self._begins.interval_seconds)

    def _step(self, seconds: int) -> None:
        self._begins = parse_strategy(self._begins.as_dict() | {"interval_seconds": seconds})
        self._show_step()
        self._read()

    def _read(self, _text: str = "") -> None:
        """The rule with the settings as they stand in the fields, or what is wrong with them."""
        document, wrong = self._begins.as_dict(), {}
        for key, (field, _trouble) in self._fields.items():
            text, kind = field.text().strip(), type(document["parameters"][key])
            if text == str(SETTINGS[key].shown(document["parameters"][key])):
                continue  # Nobody touched it, so it stays exactly as it was saved.
            try:
                document["parameters"][key] = SETTINGS[key].kept(kind(text))
            except (ValueError, OverflowError):  # A comma is refused: "1,000" would be read as 1.
                wrong[key] = ("Enter a whole number" if kind is int else "Use a point, for example 1.5" if "," in text else "Enter a number")
        if not wrong:
            try:
                profile = parse_strategy(document)
            except ValueError as error:
                place = next((key for key in self._fields if str(error).startswith((SETTINGS[key].label, key))), next(iter(self._fields), ""))
                wrong[place] = str(error)
        for key, (field, trouble) in self._fields.items():
            trouble.tell(wrong.get(key, ""), field)
        if wrong:
            self.faulty.emit()
        else:
            self.changed.emit(profile)


class StrategyPage(Page):
    """`mode` is "f" for real money and "paper" for play money, as in look()."""

    _answered = Signal(int, object, object)

    def __init__(self, owner, mode: str) -> None:
        self.owner, self.mode, self._night = owner, mode, mode == "f"  # A window that asks for a file here wants the first and the last.
        self.theme = "night" if self._night else ""
        super().__init__("Strategy", button("Open file…", self._open_file))
        self._pool = ThreadPoolExecutor(1, "strategy")
        self._ticket, self._asked, self._days, self._shown, self._error, self._at = 0, "", [], None, "", 0
        self._begins: dict[str, StrategyProfile] = {}
        self._values: dict[str, list[float]] = {}
        self._name: str | None = None
        self._use, self._word, self._asker, self._empty, self._saved = None, "", None, None, None
        self._document, self._at_night, self._running, self._keeps, self._busy = {}, None, False, "", False
        self._moments = Popup(owner, "Moments", self._make_moments, self.theme)
        self._past = Popup(owner, "Past ten years", self._make_past, self.theme)
        self._answered.connect(self._show)
        self._slow = QTimer(self, singleShot=True, interval=150)  # An answer that comes at once changes the picture without a flicker.
        self._slow.timeout.connect(self._wait)
        self._again = QTimer(self, interval=60_000)  # A day that goes on.
        self._again.timeout.connect(lambda: self.isVisible() and self._ask())
        self._rest = QTimer(self, singleShot=True, interval=500)
        self._rest.timeout.connect(self._speak)

    # ---------- What it is made of ----------
    def _build(self) -> None:
        self.cards = Cards()
        self.cards.chosen.connect(self._choose)
        self.cards.unfolded.connect(self.arrange)
        side, trial = QWidget(), QWidget()
        self.list, self.area = scrolling(side), scrolling(trial)
        self._beside = QVBoxLayout(side)
        self._beside.setContentsMargins(0, 0, 0, 0)
        self._beside.addStretch(1)
        self._trial = QVBoxLayout(trial)
        self.area.verticalScrollBar().rangeChanged.connect(self._leave_room)
        self._trial.setSpacing(6)
        self._earlier, self._later = _Symbol("earlier", "Earlier moment", partial(self._go, -1)), _Symbol("go", "Later moment", partial(self._go, 1))
        self._sign, self._title, self._why = Sign(size=20), label("", "group"), label("", "small")
        for part in (self._title, self._why):
            part.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        head, words, named = QHBoxLayout(), QVBoxLayout(), QHBoxLayout()
        named.setSpacing(6)
        named.addStretch(1)
        named.addWidget(self._sign)
        named.addWidget(self._title)
        named.addStretch(1)
        words.setSpacing(0)
        words.addLayout(named)
        words.addWidget(self._why)
        head.addWidget(self._earlier)
        head.addLayout(words, 1)
        head.addWidget(self._later)
        self.plot = Plot()
        self.plot.chosen.connect(self._explain)
        self._scale = scale = QGridLayout()
        scale.setVerticalSpacing(0)
        self._opens, self._until, self._closes = label("", "small", wraps=False), label("", "strong"), label("", "small", wraps=False)
        self._until.setAlignment(Qt.AlignmentFlag.AlignCenter)
        scale.addWidget(self._opens, 0, 0)
        scale.addWidget(self._closes, 0, 2, Qt.AlignmentFlag.AlignRight)
        scale.setColumnStretch(1, 1)
        self._limit, self._nights = label("", "small"), button("", self._open_moments)
        past = QHBoxLayout()
        self._line, self._info = label("", "small"), _Symbol("info", "Past ten years", self._open_past)
        self._line.setTextFormat(Qt.TextFormat.RichText)
        past.addWidget(self._line, 1)
        past.addWidget(self._info)
        days = QHBoxLayout()
        self._chips, self._count = Flow(), button("", self._open_moments, "plain")
        self._chips.setAccessibleName("Day")
        self._day_chips: dict[str, Chip] = {}
        self._made_up = label("A made-up day. None is recorded yet.", "small")
        days.addWidget(self._chips, 1)
        days.addWidget(self._made_up, 1)
        days.addWidget(self._count, 0, Qt.AlignmentFlag.AlignTop)
        self._slides_box, self.slides = QWidget(), []
        self._slides_line = QHBoxLayout(self._slides_box)
        self._slides_line.setContentsMargins(0, 0, 0, 0)
        self._slides_line.setSpacing(16)
        self._from = label("", "small")
        self._more = button("More settings", self._press_more)
        self._more.setCheckable(True)
        self._finer_box, self.finer = QVBoxLayout(), None
        for part in (head, self.plot, scale, self._limit, self._nights, past, days, self._slides_box, self._from, self._more, self._finer_box):
            if isinstance(part, QWidget):
                self._trial.addWidget(part, 0, Qt.AlignmentFlag.AlignLeft if part in (self._nights, self._more) else Qt.AlignmentFlag(0))
            else:
                self._trial.addLayout(part)
        self._trial.addStretch(1)
        self._cost, self.done = label("", "small"), button("", self._press, "filled")
        self.done.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._body, right, self._foot = QHBoxLayout(), QVBoxLayout(), QVBoxLayout()
        self._foot.setSpacing(6)
        self._foot.addWidget(self._cost)
        self._foot.addWidget(self.done)
        right.setSpacing(0)
        right.addWidget(self.area, 1)
        right.addLayout(self._foot)
        self._body.setSpacing(24)
        self._body.addWidget(self.list)
        self._body.addLayout(right, 1)
        self.frame.addLayout(self._body, 1)

    def dress(self) -> None:
        super().dress()
        if self._word:
            self._draw()

    def arrange(self) -> None:
        """Wide, the cards stand at the left in two columns or one. In a narrow window they stand above the picture, folded to one row."""
        side, width = self._arrange_head(), self.width()
        columns = 2 if width >= grown(900) else 1 if width >= grown(600) else 0
        outside = max(0, width - grown(CONTENT) - 2 * side) // 2 + side
        self._body.setContentsMargins(outside, 0, outside - 12, 0)  # The bar for scrolling stands in the room beside the page.
        room = width - 2 * outside
        self.list.setVisible(bool(columns))
        if columns:
            wide = columns * grown(CARD) + (columns - 1) * GAP
            self._beside.insertWidget(0, self.cards)
            self.list.setFixedWidth(wide + 12)
            room -= wide + 12 + 24
        else:
            self._trial.insertWidget(0, self.cards)
            wide, columns = room, max(2, (room + GAP) // (grown(150) + GAP))  # The chosen one and the way to the others.
        self.cards.place(wide, columns, self.list.isHidden())
        self._leave_room()
        self._foot.setContentsMargins(0, 8, 12, 12)
        beside = room >= grown(448)
        self._slides_line.setDirection(QHBoxLayout.Direction.LeftToRight if beside else QHBoxLayout.Direction.TopToBottom)
        for slide in self.slides:
            slide.place((room - 16) // 2 if beside else room)
        # Qt gives a text that may wrap too little room beside a sign.
        most = room - self._earlier.sizeHint().width() - self._later.sizeHint().width() - self._sign.width() - 24
        self._title.setMinimumWidth(min(most, self._title.fontMetrics().horizontalAdvance(self._title.text()) + 4))
        until = self._until.fontMetrics().horizontalAdvance(self._until.text()) + self._opens.sizeHint().width() + self._closes.sizeHint().width() + 24
        self._scale.addWidget(self._until, *((0, 1) if until < room else (1, 0, 1, 3)))
        self.plot.low = self.height() < 560
        # The picture takes what the other parts leave. What is opened below them may scroll.
        for layout in (self.frame, self._trial):
            layout.activate()  # Otherwise Qt answers with the heights of the last words.
        opened = self.finer.heightForWidth(room) if self.finer and self.finer.hasHeightForWidth() else self.finer.sizeHint().height() if self.finer else 0
        foot = max(self._foot.totalSizeHint().height(), self._foot.totalHeightForWidth(room + 12))
        others = self._trial.totalHeightForWidth(room + 12) - (0 if self.plot.isHidden() else self.plot.minimumHeight()) - opened
        free = self.height() - self.head.sizeHint().height() - foot - others
        self.plot.setFixedHeight(max(self.plot.least(), min(free, 300 if room < 560 else max(440, room * 6 // 10))))
        self._foot.setContentsMargins(0, 8, 12, 12 + max(0, free - opened - self.plot.height()))  # In a large window the button stays with the rest.

    def _leave_room(self) -> None:
        """The bar for scrolling takes its place from the room that is left for it, not from the page."""
        self._trial.setContentsMargins(0, 0, 4 if self.area.verticalScrollBar().maximum() else 12, 12)

    # ---------- Beginning and end ----------
    def begin(self, profile: StrategyProfile | None, use: Callable[[StrategyProfile | None], object], word: str, *, empty: tuple[str, str] | None = None,
              asker: QWidget | None = None, document: dict[str, Any] | None = None, night: bool | None = None, saved: StrategyProfile | None = None) -> None:
        """Choose for someone: `profile` is in use there, and `use` gets the chosen one when the button with this `word` is pressed.

        `empty` is the name and the line of a choice without any of these rules, `asker` a window that waits behind this page. For real money
        `document` is the setup, `night` what its owner wants at night, and `saved` the rule of a complete setup, whose change needs an approval.
        """
        self._use, self._word, self._empty, self._asker = use, word, empty, asker
        self._document, self._at_night, self._saved = document or {}, night, saved
        offered = {rule["profile"]["name"]: rule for rule in rules(self._document)}
        self._rules = {name: offered[name] for name in choices.ORDER[self.mode]}
        if not self._night:
            words, line = empty or TEST_RULES
            self._rules[""] = offered[""] | {"label": words, "what": line} | ({} if words == TEST_RULES[0] else {"few": "Side by side"})
        self._begins = {name: profile if profile and profile.name == name else strategy_profile(name) for name in self._rules if name}
        self._values = {name: choices.values(begins, least_confidence(self._document)) for name, begins in self._begins.items()}
        self._name = profile.name if profile else None if self._night else ""
        self._more.setChecked(False)
        more = Way(MORE, "flask") if self._night and not asker else None  # A window that waits would come back over the other page.
        if more:
            more.clicked.connect(lambda: self.owner.open_practice_strategy())
        self.cards.offer(list(self._rules.values()), more)
        self._shown, self._asked, self._at = None, "", 0
        self._begin_rule()
        if asker:
            asker.hide()
        self._again.start()

    def leave(self) -> None:
        """Whoever asked comes back, also when nothing was chosen."""
        self._ticket += 1  # Nobody waits for the last answer any more.
        for timer in (self._again, self._slow, self._rest):
            timer.stop()
        for popup in (self._moments, self._past):
            popup.close()
        asker, self._asker = self._asker, None
        with suppress(RuntimeError):  # It may be gone.
            if asker:
                asker.show()
                asker.raise_()
                asker.activateWindow()

    def follow(self, *, running: bool, keeps: str, busy: bool) -> None:
        """What the engine does meanwhile. `keeps` says which rule a session has; then nothing can be saved."""
        if (running, keeps, busy) != (self._running, self._keeps, self._busy):
            other, self._running, self._keeps, self._busy = running != self._running, running, keeps, busy
            if self._word and self.isVisible():
                self._ask() if other else self._draw()

    def _press(self) -> None:
        if self._keeps:
            self.owner.frame.go_back()
            return
        profile = self.profile()
        self._word = ""  # Whatever comes back now, nobody has asked for it.
        use = self._use
        self.owner.frame.go_back()
        use(profile)

    def profile(self) -> StrategyProfile | None:
        """The rule with the numbers on screen, as Python builds it for the picture too."""
        return choices.chosen(self._begins[self._name], self._values[self._name], least_confidence(self._document)) if self._name else None

    def _open_file(self) -> None:
        ask_file(self, "Open a rule", self.owner.data_dir, JSON, self.open_rule)

    def open_rule(self, path) -> None:
        try:
            profile = read_rule(path, live=self._night)
        except ValueError as error:
            self.owner.frame.say(str(error))
            return
        self.owner.frame.say("")
        self._begins[profile.name], self._name = profile, profile.name
        self._values[profile.name] = choices.values(profile, least_confidence(self._document))
        self._begin_rule()

    # ---------- What the owner does ----------
    def _choose(self, name: str) -> None:
        if name == self._name:
            self.arrange()  # The cards may fold again.
        else:
            self._name, self._at, self._asked = name, 0, ""
            self._begin_rule()

    def _begin_rule(self) -> None:
        """Set the parts of another rule."""
        self.cards.choose(self._name)
        for slide in self.slides:
            slide.hide()
            slide.deleteLater()
        rule = self._rules.get(self._name) or {"sliders": [], "intervals": []}
        self.slides = [Slide(slider) for slider in rule["sliders"]]
        for at, slide in enumerate(self.slides):
            slide.tell(self._values[self._name][at])
            slide.changed.connect(partial(self._slid, at))
            slide.faulty.connect(partial(self._refuse, slide))
            self._slides_line.addWidget(slide, 1)
        self._slides_box.setVisible(bool(self.slides))
        self._more.setVisible(not self._night and bool(self._name))
        self._unfold_finer()
        self._ask()

    def _slid(self, at: int, value: float) -> None:
        values = [*self._values[self._name]]
        values[at] = value
        if values != self._values[self._name]:
            self._values[self._name] = values
            self._ask()
        self._allow()

    def _refuse(self, slide: Slide) -> None:
        self._allow()
        self.arrange()
        self._reveal(slide.trouble)

    def _reveal(self, part: QWidget) -> None:
        """Scroll to this part as soon as Qt has given it its place."""
        QTimer.singleShot(0, part, lambda: self.area.ensureWidgetVisible(part, 0, 12))

    def _press_more(self) -> None:
        self._unfold_finer()
        if self.finer:
            self._reveal(self.finer)

    def _unfold_finer(self) -> None:
        if self.finer:
            self.finer.hide()
            self.finer.deleteLater()
            self.finer = None
        if self._more.isChecked() and not self._more.isHidden():
            self.finer = _Finer(self._rules[self._name], self._begins[self._name], button("Save file…", self._save_file, "outlined"))
            self.finer.changed.connect(self._refined)
            self.finer.faulty.connect(self._allow)
            self._finer_box.addWidget(self.finer)
            self.finer.show()
        self._allow()
        self.arrange()

    def _refined(self, profile: StrategyProfile) -> None:
        self._begins[self._name] = profile
        self._allow()
        self._ask()

    def _save_file(self) -> None:
        save_profile(self, self.profile(), self.owner.frame.say)

    def _pick_day(self, day: str) -> None:
        self._asked, self._at = day, 0
        self._ask()

    def _go(self, way: int) -> None:
        self._explain(self._at + way)

    def _explain(self, at: int) -> None:
        if at != self._at:
            self._at = at
            self._draw()

    # ---------- Asking ----------
    def _ask(self) -> None:
        """Ask for the moments of this rule on this day, and forget every earlier question."""
        self._ticket += 1
        if not self._name:
            self._shown, self._error = None, ""
            self._draw()
            return
        question = partial(look, self.owner.data_dir, self._name, mode=self.mode, positions=[self._values[self._name]], document=self._document,
                           running=self._running, night=self._at_night, prices=True, rule=None if self._night else self._begins[self._name].as_dict())
        self._slow.start()
        self._pool.submit(self._look, self._ticket, (self._name, self._asked), question)

    def _look(self, ticket: int, about: tuple[str, str], question: Callable[..., dict[str, Any]]) -> None:
        """In the thread. Of several questions that wait only the last one is answered."""
        days, answer = [], None
        if ticket != self._ticket:
            return
        try:
            days = recorded_days(self.owner.data_dir, self._running)
            answer = question(day=self._usual(days, about[1]))
        except Exception as error:  # A page that waited for ever would say less than this.
            answer = error
        with suppress(RuntimeError):  # The window may be gone.
            self._answered.emit(ticket, days, answer)

    def _usual(self, days: list[dict[str, Any]], wanted: str) -> str:
        """The day that was chosen, or else the last one that is over. While a session runs it is today."""
        if wanted in [day["id"] for day in days]:
            return wanted
        over = [day for day in days if day["now"] > day["seconds"] - 900]
        return (days if self._running else [*over, *days])[0]["id"] if days else EXAMPLE

    def _show(self, ticket: int, days: list[dict[str, Any]], answer: dict[str, Any] | Exception) -> None:
        if ticket != self._ticket:
            return
        self._slow.stop()
        self._days, before = days, self._shown
        if isinstance(answer, Exception):
            self._error = str(answer) if isinstance(answer, ValueError) else "The log says why"
            if not isinstance(answer, ValueError):
                self.owner._log("error", f"Strategy: {type(answer).__name__}: {answer}")
            self._shown = None
        else:
            spot = answer["positions"][0]
            self._error, self._shown = spot["error"], {"name": self._name, "day": answer["day"] | {"prices": answer["prices"]}, "spot": spot, "cost": answer["cost"]}
            self._at = self._same_moment(before, self._shown)
        self._draw()
        self._rest.start()

    def _same_moment(self, before: dict[str, Any] | None, after: dict[str, Any]) -> int:
        """After a slider has moved, the first moment that it has changed, or else the one that was explained. Of a real day the last one."""
        marks = after["spot"]["marks"]
        at = self._at
        if before is None or (before["name"], before["day"]["id"]) != (after["name"], after["day"]["id"]):
            at = len(marks) - 1 if after["spot"]["real"] else 0
        elif before["spot"]["values"] != after["spot"]["values"]:
            old, new = ([(mark["at"], mark["fund"], mark["buys"]) for mark in found["spot"]["marks"]] for found in (before, after))
            at = next((index for index, pair in enumerate(zip(old, new, strict=False)) if pair[0] != pair[1]), at)
        return max(0, min(at, len(marks) - 1))

    # ---------- Drawing ----------
    def _wait(self) -> None:
        self.plot.wait()
        if self._shown is None or self._shown["name"] != self._name:
            self._sign.tell("ring", "fill")
            self._title.setText("")
            self._why.setText("")

    def _hour(self, second: float) -> str:
        return clock(datetime.fromtimestamp(self._shown["day"]["opened"] / 1000 + second).astimezone())

    def _headline(self) -> tuple[str, str, str]:
        """The sign, the moment that is explained, and why."""
        if self._error:
            return "", "Cannot be shown", self._error
        spot, day = self._shown["spot"], self._shown["day"]
        if spot["marks"]:
            mark, real = spot["marks"][self._at], spot["real"]
            did = ("Bought" if mark["buys"] else "Sold") if real else f"Would {'buy' if mark['buys'] else 'sell'}"
            return "buys" if mark["buys"] else "sells", f"{did} {mark['fund']}, {self._hour(mark['at'])}", mark["why"]
        if spot["real"]:
            return "", "Nothing bought or sold", ""
        if spot["waits"]:
            return "", "Cannot buy this day", spot["waits"].split(". ")[0]
        return "", "No buy yet" if day["now"] < day["seconds"] else "No buy this day", spot["near"]["why"] if spot["near"] else spot["later"]

    def _middle(self) -> str:
        """Between the times of the day: until when it only collects prices."""
        spot = self._shown["spot"]
        return ("What GRANDE did" if spot["real"] else "Cannot buy" if spot["waits"] else f"Can buy from {self._hour(spot['closing'])}" if spot["closing"] is not None else
                "Collects prices" if spot["first"] is None else f"Collects prices until {self._hour(spot['first'])}" if spot["first"] > 0 else "")

    def _draw(self) -> None:
        shown = self._shown if self._shown and self._shown["name"] == self._name else None
        spot, rule = shown and not self._error and shown["spot"], self._rules.get(self._name)
        if not self._name:
            told = ("", "Nothing to show" if rule else (self._empty or ("Choose a strategy",))[0], rule["what"] if rule else (self._empty or ("", ""))[1])
        else:
            told = self._headline() if shown or self._error else ("ring", "", "")
        self._sign.tell(told[0], "ink" if told[0] == "sells" else "fill")
        self._sign.setVisible(bool(told[0]))
        self._title.setText(told[1])
        self._why.setText(told[2])
        marks = spot["marks"] if spot else []
        for part, able in ((self._earlier, self._at > 0), (self._later, self._at < len(marks) - 1)):
            part.setEnabled(able)
            part.setVisible(len(marks) > 1)
            part.draw()
        for part in (self.plot, self._opens, self._until, self._closes):
            part.setVisible(bool(self._name) and (part is self.plot or bool(shown)))
        if shown:
            self.plot.tell(shown["day"], spot or None, self._at)
            self._opens.setText(self._hour(0))
            self._closes.setText(self._hour(shown["day"]["seconds"]))
            self._until.setText(self._middle() if spot else "")
        self._limit.setText(spot["limit"] if spot else "")
        self._nights.setText(spot["night"] if spot else "")
        self._from.setText(spot["from"] if spot else "")
        for part in (self._limit, self._nights, self._from):
            part.setVisible(bool(part.text()))
        self._line.setText(f"<span style=\"color: {theme_of(self)['ink']}; font-family: {FACES['bold']}\">{NO_EDGE}</span> {html.escape(spot['past']['line'] if spot else '')}")
        self._info.draw()
        self._info.setVisible(bool(spot))
        self._draw_days(shown)
        self._count.setText(buys_of(spot) if spot else "")
        self._count.setVisible(bool(spot))
        self._count.setEnabled(bool(marks or spot and spot["others"]))
        self._draw_foot(shown)
        if spot:
            self._tell_popups()
        self.arrange()

    def _draw_days(self, shown: dict[str, Any] | None) -> None:
        if [day["id"] for day in self._days] != list(self._day_chips):
            self._day_chips = {day["id"]: Chip(day["short"], day["name"], partial(self._pick_day, day["id"])) for day in self._days}
            self._chips.fill(list(self._day_chips.values()))
        for key, chip in self._day_chips.items():
            chip.tell(bool(shown) and shown["day"]["id"] == key)
        self._chips.setVisible(bool(self._name and self._days))
        self._made_up.setVisible(bool(self._name and not self._days and shown))

    def _draw_foot(self, shown: dict[str, Any] | None) -> None:
        """What this choice costs, and the one button."""
        if self._keeps:
            lines = [self._keeps]
        else:
            lines = [*(shown["cost"] if shown else ())]
            if self._saved and self._name and self.profile() != self._saved:
                lines.append("Needs your approval.")
        self._cost.setText(" ".join(lines))
        self._cost.setVisible(bool(lines))
        self.done.setText("Done" if self._keeps else self._word)
        self._allow()

    def _allow(self) -> None:
        """Nothing can be used while a field holds something else than what counts."""
        wrong = [*self.slides, *([self.finer] if self.finer else [])]
        faulty = any(not trouble.isHidden() for part in wrong for trouble in part.findChildren(Trouble))
        self.done.setEnabled(bool(self._keeps) or not faulty and not self._busy and self._name is not None)

    # ---------- One tap away ----------
    def _tell_popups(self) -> None:
        shown, spot = self._shown, self._shown["spot"]
        nights = f", {spot['night']}" if spot["night"] else ""
        self._moments.setWindowTitle(f"{shown['day']['name']}{f', {buys_of(spot)}' if spot['marks'] or not nights else ''}{nights}")
        rows = [(mark["at"], "buys" if mark["buys"] else "sells", mark["fund"], mark["why"] if spot["real"] or not pale(spot, at) else "Your limits stop this",
                 self._hour(mark["at"]), mark["buys"]) for at, mark in enumerate([*spot["marks"], *spot["others"]])]
        self._moments.tell(sorted(rows), spot["real"])
        self._past.tell(spot["past"])

    @staticmethod
    def _make_moments(rows: list[tuple], real: bool) -> list[QWidget]:
        words = ("Bought", "Sold") if real else ("Would buy", "Would sell")
        return [*(Row(sign, f"{words[not buys]} {fund}", why, hour, look="fill" if buys else "ink") for _at, sign, fund, why, hour, buys in rows),
                label("From GRANDE's own records." if real else "The rule alone, from the prices of this day. Each day starts with nothing held.", "small")]

    @staticmethod
    def _make_past(past: dict[str, Any]) -> list[QWidget]:
        return [*([Facts(past["facts"])] if past["facts"] else []), *(label(sentence, "small") for sentence in past["words"])]

    def _open_moments(self) -> None:
        self.owner._open(self._moments, 460, 640)

    def _open_past(self) -> None:
        self.owner._open(self._past, 460, 640)

    def _speak(self) -> None:
        """For a screen reader, which cannot see that the picture has changed: once, when the slider rests."""
        if QAccessible.isActive() and self._shown and not self._error:
            told = [self._shown["day"]["name"], buys_of(self._shown["spot"]), *self._headline()[1:]]
            QAccessible.updateAccessibility(QAccessibleAnnouncementEvent(self, ". ".join(filter(None, told))))
