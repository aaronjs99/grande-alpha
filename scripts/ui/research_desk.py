"""The desk: one picture that fills the window, a few words on it, and the controls below."""

from __future__ import annotations

import math
from datetime import datetime
from itertools import pairwise

from PySide6.QtCore import QPointF, Qt, QTimer
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import QLabel, QPushButton

from grande_alpha.domain.policy import session_bounds
from grande_alpha.execution.situation import (
    CHECK_GAP,
    DEMO_CYCLES,
    DEMO_DAYS,
    DEMO_MINUTES,
    daylight,
    held_times,
    instant,
    stretches,
)
from grande_alpha.ui import scene
from grande_alpha.ui.scene_view import SceneView, less_movement
from grande_alpha.ui.stop_seal import StopSeal
from grande_alpha.ui.themes import FACES, current_theme, ink_below, large_font, stylesheet, text_scale

TEAM = {"NOVA": "stocks", "ORIN": "crypto", "VELA": "analysis", "KADE": "data checks", "RUNE": "paper fills", "ZARA": "portfolio"}
QUOTES_SPAN = 6.5 * 3600  # Seconds. A paper run with real prices has no end; its light takes a trading day to cross.
ENDLESS = .86  # Where the light then waits.


def moments(history):
    """The points of the play money as (seconds, dollars); what cannot be read is left out."""
    points = []
    for item in history or ():
        try:
            at, value = datetime.fromisoformat(item["at"].replace("Z", "+00:00")), float(item["equity"])
        except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
            continue
        if at.tzinfo and math.isfinite(value):
            points.append((at.timestamp(), value))
    return points


def trading_days(points):
    """How many trading days of an ETF demo have passed at each point, without the nights between them. It starts at an opening."""
    since = [divmod(at - points[0][0], 86400) for at, _value in points]
    days = sorted({day for day, _seconds in since})
    return [days.index(day) + min(1, seconds / QUOTES_SPAN) for day, seconds in since]


def paper_view(research: dict, *, trouble: bool = False) -> dict:
    """The print: the play money as a mountain below the time of the demo, or below the time since the start."""
    paper, cycle = research.get("paper") or {}, (research.get("desk") or {}).get("cycle") or 0
    points, start = moments(paper.get("equity_history")), moments([{"at": "1970-01-01T00:00+00:00", "equity": paper.get("initial_cash")}])
    demo = paper.get("source") == "demo"
    lasted = points[-1][0] - points[0][0] if points else 0
    if demo and paper.get("strategy_label") and points and (days := trading_days(points))[-1] <= DEMO_DAYS:
        at, curve = days[-1] / DEMO_DAYS, [(day / DEMO_DAYS, value) for day, (_time, value) in zip(days, points, strict=True)]
    elif demo and cycle <= DEMO_CYCLES:
        at = cycle / DEMO_CYCLES
        curve = [(0, start[0][1])] if start and points else []
        curve += [(at - (points[-1][0] - time) / (DEMO_MINUTES * 60), value) for time, value in points]
    else:  # A demo that repeats jumps over the nights of its own clock, so its points count, not their times.
        at = ENDLESS if demo else min(ENDLESS, lasted / QUOTES_SPAN)
        curve = [(at * (index / max(1, len(points) - 1) if demo else (time - points[0][0]) / max(1, lasted)), value)
                 for index, (time, value) in enumerate(points)]
    return {"kind": "print", "light": "veiled" if trouble else "point", "at": at, "curve": curve, "start": start[0][1] if start else None}


def live_view(day: dict | None, held: dict | None, now: datetime, *, running: bool, light: str = "") -> dict:
    """The sky: today's hours, what QQQ cost whenever GRANDE read it, and when something was held.

    `running` says that a worker answers and trades, `light` what a trouble does to the light (situation.Situation.light).
    """
    opens, closes = session_bounds(now, "regular_hours")
    length = (closes - opens).total_seconds()
    if not length:
        return {"kind": "live", "light": light or "none", "at": None}
    if day and instant(day.get("opens_at")) != opens:
        day = None  # Records of another day.
    at = min(1.6, max(-.5, round((now - opens).total_seconds() / 60) * 60 / length))  # The light moves once a minute.
    prices = (day or {}).get("prices") or []
    looked = stretches(((seconds, seconds) for seconds, _price in prices), CHECK_GAP)
    if looked and running and at * length - looked[-1][1] <= CHECK_GAP:
        looked[-1][1] = min(1, at) * length
    return {"kind": "live", "at": at,
            "light": daylight(light, running and 0 <= at <= 1, held),
            "seen": [(first / length, last / length) for first, last in looked],
            "curve": [(seconds / length, price) for seconds, price in prices],
            "held": [((began - opens).total_seconds() / length if began else 0, (end - opens).total_seconds() / length if end else at)
                     for began, end in held_times(day, held)] if day else []}


def _halves(text):
    """The text in one line, and in two at every place where it can break."""
    words = text.split(" ")
    return [text, *(" ".join(words[:at]) + "\n" + " ".join(words[at:]) for at in range(1, len(words)))]


class MenuSymbol(QPushButton):
    """Two sliders: everything that is not needed every day."""

    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.setObjectName("symbol")
        self.setAccessibleName("Menu")
        self.setToolTip("Menu (F10)")
        self.setShortcut("F10")
        self.setFixedSize(48, 48)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(self.palette().buttonText().color(), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        for y, knob in ((19, 28), (29, 20)):
            for first, last in pairwise((14, knob - 3.6, None, knob + 3.6, 34)):
                if first is not None and last is not None:
                    painter.drawLine(QPointF(first, y), QPointF(last, y))
            painter.drawEllipse(QPointF(knob, y), 3.6, 3.6)


class ResearchDesk(SceneView):
    """Shows a situation. It decides nothing and holds no numbers of its own."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.situation, self._wanted, self._frame, self._team, self._name_size = None, {}, {}, False, 14
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)  # A reader hears the situation first; Tab goes on to the buttons.
        self.action, self.details, self.end = (QPushButton(text, self) for text in ("Try play money", "Details", "End demo"))
        self.trades, self.live = QPushButton("Trades", self), QPushButton("Go live", self)
        self.stop, self.menu = StopSeal(self), MenuSymbol(self)
        self.action.setObjectName("primary")
        self.mark, self.large, self.line, self.first = (QLabel(self) for _ in range(4))
        self.names = {name: QLabel(name, self) for name in TEAM}
        self.mark.setObjectName("mark")
        for label in (self.mark, self.large, self.line, self.first, *self.names.values()):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.line.setWordWrap(True)
        self._awake, self._steps_left, self._last_event = None, [], 0
        self._relay = QTimer(self, interval=400)
        self._relay.timeout.connect(self._pass_on)
        self._check = None

    # ---------- What it shows ----------
    def tell(self, situation, view: dict, *, team: bool = False, checked: str | None = None) -> None:
        """Show these words over this picture; `team` with the six helpers, `checked` with a ring when it is a new check."""
        self.situation, self._wanted = situation, scene.VIEW | view
        if checked != self._check:
            if checked and self._check:
                self.ring()
            self._check = checked
        self.mark.setText(situation.mark)
        self.mark.setProperty("attention", situation.paper and situation.trouble)
        self.setAccessibleName(situation.spoken)
        self._team = team
        self.apply_theme()

    def apply_theme(self) -> None:
        """Paper follows the theme, but over real money it is always night."""
        if self.situation is None:
            return
        style = "" if self.situation.paper else stylesheet("night")
        if self.styleSheet() != style:
            self.setStyleSheet(style)
        self.mark.style().polish(self.mark)
        self.arrange()

    def follow(self, events: list[dict], stages: dict, *, working: bool) -> None:
        """Wake one lantern after another, in the order in which the helpers handed over their work."""
        for name, label in self.names.items():
            label.setToolTip(f"{name}, {TEAM[name]}: {str(stages.get(name, 'Idle')).replace('<', '‹')}")  # Qt would render HTML.
        newest = max((event.get("id", 0) for event in events), default=0)
        if working and newest == self._last_event:
            return
        fresh = [event["from"] for event in events if event.get("from") in TEAM
                 and (event.get("id", 0) > self._last_event or newest < self._last_event)]
        self._steps_left = [] if not working else fresh[-1:] if self._last_event == 0 or less_movement() else fresh[-6:]
        self._last_event = newest
        if self._steps_left:
            self._relay.start()
        elif not working:
            self._relay.stop()
            self._awake = None
        self._pass_on()

    def _pass_on(self) -> None:
        if self._steps_left:
            self._awake = self._steps_left.pop(0)
        else:
            self._relay.stop()
        self._light_up()

    def _light_up(self) -> None:
        lamps = [{"on": name == self._awake} for name in TEAM] if self._lanterns() else []
        self.set_view(self._wanted | self._frame | {"lamps": lamps})
        for name, label in self.names.items():
            self._write(label, "bold" if name == self._awake else "medium", self._name_size)

    def _lanterns(self):
        return self._team and self._frame["wide"]

    # ---------- Where it stands ----------
    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.situation is not None:
            self.arrange()

    @staticmethod
    def _write(label, face, size) -> None:
        """Words on the picture are white in both themes."""
        style = f"color: #ffffff; font-family: {FACES[face]}; font-size: {size}px;"
        if label.styleSheet() != style:
            label.setStyleSheet(style)

    def arrange(self) -> None:
        """Wide, the words stand under the arc and the lake lies below; tall, they stand above it as on the phone."""
        width, height = self.width(), self.height()
        wide = width >= 700 and height >= 500 and width > height * 1.1
        margin, top = (36 if wide else 18), (64 if height >= 640 else 52)
        land = self._name_mountain(height - self._place_controls(width, height, margin), wide)
        for size in range(round(18 * text_scale()), 13, -1):  # As large as it fits beside the menu.
            self.mark.setStyleSheet(f"font-size: {size}px;")
            self.mark.adjustSize()
            if self.mark.width() <= width - 2 * margin - 56:
                break
        self.mark.move(margin + 2, (top - self.mark.height()) // 2)
        self.menu.move(width - margin - 48 + 13, (top - 48) // 2)
        self._frame = {"wide": wide, "top": top, "land": land, "name": self.first.width(), "dark": current_theme() == "dark"}
        if wide:
            self._words_below_arc()
        else:
            self._words_above_arc(top, land)
        self._name_size = round(max(14, 17 * min(width / 1440, (land - top) / 724)) * text_scale())
        self._light_up()
        place = self.place()
        if wide or self._wanted["kind"] == "print":
            x, y = place["start"]
            self.first.move(round(x) if self._wanted["kind"] == "print" else self.first.x(), round(y))
        end = land if self._wanted["kind"] == "print" else self.details.y()  # White words need the picture.
        for label, foot in zip(self.names.values(), place["lamps"] or [None] * len(TEAM), strict=True):
            if foot is not None:
                label.adjustSize()
                label.move(round(foot[0] - label.width() / 2), round(place["names"] + (land - place["shore"]) * .025))
            label.setVisible(foot is not None and label.geometry().bottom() < end)

    def _name_mountain(self, land, wide) -> int:
        """What the mountain is made of: the start amount at its line, or QQQ on the dark lake or land. The land rises for it."""
        curve, printed = self._wanted["curve"], self._wanted["kind"] == "print"
        ends = next((at for (at, _), (after, _) in pairwise(curve) if after - at > CHECK_GAP / QUOTES_SPAN), curve[-1][0]) if curve else 0
        self.first.setVisible(len(curve) > 1 and self._wanted["light"] in ("point", "warm") and (
            self._wanted["start"] is not None if printed else (ends - curve[0][0]) * self.width() > 90))
        self.first.setText(f"${self._wanted['start'] or 0:,.0f}" if printed else "QQQ")
        self._write(self.first, "bold", round(14 * text_scale()))
        self.first.adjustSize()
        self.first.move(self.details.x() + 6, self.details.y() - self.first.height() - 4)
        return land if printed or wide else min(land, self.first.y() - 8)

    def _places(self):
        return scene.place(self._wanted | self._frame, self.width(), self.height())

    def _place_controls(self, width, height, margin) -> int:
        """Set the row of controls, or two rows where one is too narrow. Returns the height of the land that they need."""
        shown = [word for word in (self.action, self.details, self.end, self.trades, self.live) if not word.isHidden()]
        for word in shown:
            word.adjustSize()
        room, between = width - 2 * margin - self.stop.minimumSizeHint().width() - 28, sum(word.width() for word in shown)
        gap = 30 if between + 30 * len(shown) + 20 <= room else 16
        strip = 112 if height >= 640 else 96
        self.stop.adjustSize()
        middle = height - strip // 2
        self.stop.move(width - margin - self.stop.width(), middle - self.stop.height() // 2)

        def row(words, x, y):
            x -= 6 if words and words[0] is not self.action else 0  # A word stands 6 pixels inside its button.
            for word in words:
                word.move(round(x), round(y - word.height() / 2))
                x += word.width() + gap

        left, right = [word for word in shown if word not in (self.trades, self.live)], [self.trades, self.live]
        if between + gap * len(shown) <= room:
            row(left, margin, middle)
            row(right, width - margin - self.stop.width() - gap - 4 - sum(word.width() for word in right) - gap, middle)
            return strip
        upper = max(self.action.height(), 50)
        row(left, margin, height - strip - upper / 2 + 12)
        row(right, margin, middle + 10)
        return strip + upper

    @staticmethod
    def _largest(text, width, height, *, lines=1):
        """How large the words can be, and where they break for it."""
        return max((int(max(14, min(height / (1 + 1.2 * broken.count("\n")),
                                    *(large_font(part, width - 4).pixelSize() for part in broken.split("\n"))))), broken)
                   for broken in (_halves(text) if lines > 1 else [text]))

    def _set(self, label, text, face, size, x, width, side) -> int:
        """Write it across this width; it finds its height, and its owner the place."""
        self._write(label, face, size)
        label.setText(text)
        label.setAlignment(side | Qt.AlignmentFlag.AlignTop)
        height = label.heightForWidth(round(width)) if label.wordWrap() else label.sizeHint().height()
        label.setGeometry(round(x), 0, round(width), height)
        return height

    def _set_line(self, size, x, width, side, room) -> int:
        """The quiet line: smaller where it needs more than this room, or where a little makes every sentence one line."""
        least, text = size * .8, self.situation.line
        while True:
            self._write(self.line, "medium", size)
            self.line.ensurePolished()
            widths = [self.line.fontMetrics().horizontalAdvance(part) for part in (text, *text.split(". "))]
            height = self._set(self.line, text if widths[0] < width else text.replace(". ", ".\n"), "medium", size, x, width, side)
            if size <= 14 or height <= room and (max(widths[1:]) < width - 4 or size <= least):
                return height
            size -= 1

    def _words_below_arc(self) -> None:
        x, y, width, height = self._places()["words"]
        side = Qt.AlignmentFlag.AlignHCenter
        below = self._set_line(round(max(15, height * .153) * text_scale()), x, width, side, height * .45)
        full = min(height * .73, (height - below) / 1.03)
        size, text = self._largest(self.situation.words, width, full)
        tall = self._set(self.large, text, "light", size, x, width, side)
        drop = ink_below(self.large.font(), text) + round(size * .1)
        self.large.move(self.large.x(), round(y + min((full - size) * .45 + (size - tall) / 2, height - drop - below)))
        self.line.move(self.line.x(), self.large.y() + drop)

    def _words_above_arc(self, head, land) -> None:
        printed, side = self._wanted["kind"] == "print", Qt.AlignmentFlag.AlignLeft
        x, room = 38 if printed else 20, (land - head) * .46
        width = self.width() - 2 * x
        below = self._set_line(round(min(20, max(15, room * .13)) * text_scale()), x, width, side, room * .75)
        room = max(room, min(below + 74, (land - head) * .66))
        size, text = self._largest(self.situation.words, width, min(104, room - below - 14), lines=2)
        tall = self._set(self.large, text, "light", size, x, width, side)
        y = head + (10 if printed else 4)
        self.large.move(x - size // 24, y)  # The light letters stand a little inside their own width.
        y += tall + size // 14
        self.line.move(x, y)
        self._frame |= {"head": head, "top": y + below + 8}
