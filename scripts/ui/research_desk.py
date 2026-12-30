"""The page of the play money: one print that fills it, a few words on it, and what can be done below."""

from __future__ import annotations

import math
from collections.abc import Callable
from datetime import datetime

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QLabel

from grande_alpha.execution.situation import DEMO_CYCLES, DEMO_DAYS, DEMO_MINUTES
from grande_alpha.ui import scene
from grande_alpha.ui.page import button
from grande_alpha.ui.scene_view import SceneView, less_movement
from grande_alpha.ui.themes import FACES, current_theme, grown, ink_below, large_font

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


def _halves(text):
    """The text in one line, and in two at every place where it can break."""
    words = text.split(" ")
    return [text, *(" ".join(words[:at]) + "\n" + " ".join(words[at:]) for at in range(1, len(words)))]


class ResearchDesk(SceneView):
    """Shows a situation of the play money. It decides nothing and holds no numbers of its own."""

    def __init__(self, start: Callable[[], object], set_up: Callable[[], object], strategy: Callable[[], object]) -> None:
        super().__init__()
        self.situation, self._wanted, self._frame, self._team = None, {}, {}, False
        self.action, self.set_up = button("Start", start, "filled"), button("Set up", set_up, "outlined")
        self.strategy = button("Strategy", strategy, "outlined")
        for part in (self.action, self.set_up, self.strategy):
            part.setParent(self)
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

    # ---------- What it shows ----------
    def tell(self, situation, view: dict, *, team: bool = False) -> None:
        """Show these words over this picture; `team` with the six helpers."""
        self.situation, self._wanted, self._team = situation, scene.VIEW | view, team
        self.mark.setText(situation.mark)
        self.setAccessibleName(situation.spoken)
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
            self._write(label, "bold" if name == self._awake else "medium", grown(16))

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
        margin, top = (36 if wide else 18), 16 if not self.situation.mark else 64 if height >= 640 else 52
        land = height - self._place_controls(width, height, margin)
        self._name_mountain()
        self.mark.setStyleSheet(f"font-size: {grown(16)}px;")
        self.mark.adjustSize()
        self.mark.move(margin + 2, (top - self.mark.height()) // 2)
        self._frame = {"wide": wide, "top": top, "land": land, "name": self.first.width(), "dark": current_theme() == "dark"}
        if wide:
            self._words_below_arc()
        else:
            self._words_above_arc(top, land)
        self._light_up()
        place = self.place()
        self.first.move(*map(round, place["start"]))
        self.first.setVisible(not self.first.isHidden() and self.first.geometry().bottom() < place["shore"])  # Above the water, or not at all.
        for label, foot in zip(self.names.values(), place["lamps"] or [None] * len(TEAM), strict=True):
            if foot is not None:
                label.adjustSize()
                label.move(round(foot[0] - label.width() / 2), round(place["names"] + (land - place["shore"]) * .025))
            label.setVisible(foot is not None and label.geometry().bottom() < land)

    def _name_mountain(self) -> None:
        """The amount with which the run began, at its line."""
        self.first.setVisible(len(self._wanted["curve"]) > 1 and self._wanted["light"] == "point" and self._wanted["start"] is not None)
        self.first.setText(f"${self._wanted['start'] or 0:,.0f}")
        self._write(self.first, "bold", grown(16))
        self.first.adjustSize()

    def _places(self):
        return scene.place(self._wanted | self._frame, self.width(), self.height())

    def _place_controls(self, width, height, margin) -> int:
        """Set the row of buttons. Returns the height that it needs."""
        x, strip = margin, grown(72)
        for part in (self.action, self.set_up):
            if not part.isHidden():
                part.adjustSize()
                part.move(x, height - (strip + part.height()) // 2)
                x += part.width() + 12
        self.strategy.adjustSize()
        self.strategy.move(x, height - (strip + self.strategy.height()) // 2)
        self.strategy.setVisible(x + self.strategy.width() <= width)  # Without room for it, Set up leads to the same page.
        return strip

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
            if size <= 15 or height <= room and (max(widths[1:]) < width - 4 or size <= least):
                return height
            size -= 1

    def _words_below_arc(self) -> None:
        x, y, width, height = self._places()["words"]
        side = Qt.AlignmentFlag.AlignHCenter
        below = self._set_line(grown(max(15, height * .153)), x, width, side, height * .45)
        full = min(height * .73, (height - below) / 1.03)
        size, text = self._largest(self.situation.words, width, full)
        tall = self._set(self.large, text, "light", size, x, width, side)
        drop = ink_below(self.large.font(), text) + round(size * .1)
        self.large.move(self.large.x(), round(y + min((full - size) * .45 + (size - tall) / 2, height - drop - below)))
        self.line.move(self.line.x(), self.large.y() + drop)

    def _words_above_arc(self, head, land) -> None:
        side, x, room = Qt.AlignmentFlag.AlignLeft, 38, (land - head) * .46
        width = (self.width() - 2 * x) * (1 if land - head > 220 else .72)  # In a low picture the mountain stands beside them.
        below = self._set_line(grown(min(20, max(15, room * .13))), x, width, side, room * .75)
        room = max(room, min(below + 74, (land - head) * .66))
        room = max(below + 42, min(room, land - head - 100))  # The least that the arc and its mountain need.
        size, text = self._largest(self.situation.words, width, min(104, room - below - 14), lines=2)
        tall = self._set(self.large, text, "light", size, x, width, side)
        y = head + 10
        self.large.move(x - size // 24, y)  # The light letters stand a little inside their own width.
        y += tall + size // 14
        self.line.move(x, y)
        self._frame |= {"head": head, "top": y + below + 16}
