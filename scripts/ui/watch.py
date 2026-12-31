"""What the rule waits for, as on the phone: a ring while time must pass, a line while QQQ decides, and the window that says what is watched.

execution/situation.py has judged all of it. This only draws it, and no word promises an order."""

from __future__ import annotations

import math
from collections.abc import Callable
from datetime import datetime
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from grande_alpha.execution.situation import clock, dollars, instant, when
from grande_alpha.strategy.mixed_portfolio import ETFS
from grande_alpha.ui.page import Facts, Press, Row, Sign, empty, label, named, theme_of
from grande_alpha.ui.popup import Popup
from grande_alpha.ui.themes import grown

WHITE, MIST, WARM, GLOW = "#ffffff", (190, 215, 255), "#fff3d0", (255, 214, 130)  # The light of the picture, and the one of a holding.
LINE = 24  # Where the light moves: the height between the words above and those below.


# ---------- The words ----------
def figure(unit: str, value: float, way: int) -> str:
    """A figure of the rule, a move or a price, rounded down (`way` -1) or up (1), so that what is not reached yet does not look reached."""
    steps = value * (100 if unit == "price" else 1e4)
    cut = (math.floor(steps + 1e-6) if way < 0 else math.ceil(steps - 1e-6)) / 100
    return dollars(cut) if unit == "price" else f"{'−' if cut < 0 else '+' if cut > 0 else ''}{abs(cut):.2f}%"


def counted(watch: dict[str, Any], now: datetime) -> str:
    """From when on the rule counts the move."""
    gauge = watch["gauge"]
    return "" if gauge["unit"] == "price" else "since the opening" if watch["rule"] == "close_momentum" else f"since {when(instant(gauge['first_at']), now)}"


def _turning(watch: dict[str, Any]) -> str:
    """Where QQQ makes the rule sell. At the price itself it still holds."""
    return f"{'above' if watch['fund'] == 'SQQQ' else 'below'} QQQ {dollars(watch['gauge']['turn'])}"


def scale(watch: dict[str, Any]) -> tuple[float, str, list[tuple]]:
    """A line with its places from 0 to 100: falling prices and SQQQ on the left, rising ones and TQQQ on the right.

    While nothing is held, its golden ends are where the rule buys, always as far from the middle; a fund that cannot be bought has none. A holding
    has gold from the price at which it is sold up to QQQ, one percent at most. Returned are the place of QQQ, its figure and the zones of the line."""
    gauge = watch["gauge"]
    unit, value, band = gauge["unit"], gauge["value"], gauge["range"]
    if not gauge["buys"]:
        side = -1 if watch["fund"] == "SQQQ" else 1
        begins = 50 - 38 * side
        at = begins + 76 * side * max(-.1, min(1, side * (gauge["price"] / gauge["turn"] - 1) * 100))
        return at, dollars(gauge["price"]), [("gold", min(begins, at), max(begins, at)), ("edge", begins, begins)]
    falls, rises = gauge["buys"]["SQQQ"], gauge["buys"]["TQQQ"]
    middle = sum(band) / 2 if band else 0
    far = max(abs(edge - middle) for edge in (falls, rises) if edge is not None)

    def place(price: float) -> float:
        return min(98.0, max(2.0, 50 + 30 * (price - middle) / far))

    zones = [("band", *map(place, band)) if band else None, ("gold", 0, place(falls)) if falls is not None else None, ("gold", place(rises), 100) if rises is not None else None]
    return place(value), figure(unit, value, 1 if value < middle else -1), [zone for zone in zones if zone]


def _many(count: float, noun: str) -> str:
    return f"{count:g} {noun}{'s' * (count != 1)}"


def _plain(sign: str, name: str, small: str = "") -> dict[str, Any]:
    return {"sign": sign, "name": name, "small": small, "spoken": ", ".join(filter(None, (name, small)))}


def awaited(told: dict[str, Any], alarms: list[dict[str, str]], now: datetime) -> dict[str, Any] | None:
    """What Home says of it: a `line`, a `ring` or a `sign`, with its words and what a screen reader says. None when one of the `alarms`, which
    have a card, has said it already."""
    watch = told["watch"]
    if not (told["live"] and watch) or watch["why"] in [trouble["words"] for trouble in alarms]:
        return None
    fund, why, line, holds = watch["fund"], watch["why"], watch["line"], watch["kind"] in ("holding", "selling")
    sells_by, until, blind_by, ends = (instant(watch[key]) for key in ("sells_by", "until", "blind_by", "ends"))
    if watch["gauge"]:
        return _measured(watch, holds, sells_by, ends, now)
    if watch["kind"] == "selling":
        return _plain("clock", "Cannot sell now", f"{why}. Tries again") if why else _plain("clock", "Selling now", line)
    if holds:
        if sells_by and sells_by <= now:
            return _plain("clock", "Sells with the next check")
        if blind_by:
            return _plain("clock", why, f"Sells by {when(blind_by, now)} if this lasts")
        if until and not (sells_by and sells_by <= until):
            return _plain("clock", why or "The rule cannot judge yet", f"Judges again from {when(until, now)}")
        if sells_by:
            return _plain("clock", f"Sells by {when(sells_by, now)}", why)
        if ends:
            return _plain("clock", f"Approval ends {when(ends, now)}", "Then nobody sells")
        return _plain("clock", why, "The rule cannot judge yet") if why else None
    if watch["kind"] == "blocked":
        return _plain("half", why, f"Can buy from {when(until, now)}" if until else line)
    if watch["kind"] == "collecting":
        done, needed, first = math.floor(watch["done"]), watch["needed"], f"First buy possible {when(until, now)}" if until else ""
        return {"ring": (watch["done"] / needed, f"{done}", f"of {needed}"), "name": "Minutes of prices", "small": first,
                "spoken": f"{done} of {needed} minutes of prices. {first}".strip()}
    left, buys = max(0, math.ceil((until - now).total_seconds() / 60)), f"Can buy {f'{fund} ' if fund else ''}from {when(until, now)}"
    hours, minutes = divmod(left, 60)
    part, inside = (until - now) / (until - instant(watch["since"])), (f"{hours} h", f"{minutes} min") if hours else (f"{minutes}", "min")
    lasts = f"{_many(hours, 'hour') + ' ' if hours else ''}{_many(minutes, 'minute')}"
    return {"ring": (part, *inside), "name": buys, "small": "", "spoken": f"{buys}, in {lasts}"}


def _measured(watch: dict[str, Any], holds: bool, sells_by: datetime | None, ends: datetime | None, now: datetime) -> dict[str, Any]:
    """The line of QQQ. `below` is what stands under its left and its right end, each a few lines of words."""
    gauge, barred, (at, said, zones) = watch["gauge"], watch["barred"], scale(watch)
    said, since = f"QQQ {said}", "" if holds else counted(watch, now)
    if holds:
        sells = [f"Sells {_turning(watch)}{f', or by {when(sells_by, now)}' if sells_by else ''}", *([f"Approval ends {when(ends, now)}, then nobody sells"] if ends else [])]
        below, spoken = {"right" if watch["fund"] == "SQQQ" else "left": [(text, "small") for text in sells]}, ". ".join(sells)
    else:
        words = {symbol: (f"Buys {symbol}", figure(gauge["unit"], gauge["buys"][symbol], way), "strong") if gauge["buys"][symbol] is not None else
                 (f"No {symbol} now", barred[symbol], "small") if barred.get(symbol) else None for symbol, way in (("SQQQ", -1), ("TQQQ", 1))}
        below = {side: [(found[0], "small"), (found[1], found[2])] if found else [] for side, found in zip(("left", "right"), words.values(), strict=True)}
        spoken = ", ".join(f"{name}{' ' if look == 'strong' else ', '}{text}" for name, text, look in filter(None, words.values()))
    return {"line": (at, zones, holds), "said": (said, since), "below": below, "spoken": f"{f'{said} {since}'.strip()}. {spoken}"}


def explained(told: dict[str, Any] | None, now: datetime) -> tuple[str, list[dict[str, str]], list[tuple[str, Any]], str]:
    """What the window says of it: why nothing can be bought, what is watched and what is not, the figures, and what a sale can mean."""
    watch = told and told["watch"]
    if not watch:
        return "Right now it waits for no price.", [], [], ""
    gauge, fund, kind, why, line, barred = (watch[key] for key in ("gauge", "fund", "kind", "why", "line", "barred"))
    holds, (sells_by, until, ends) = kind in ("holding", "selling"), (instant(watch[key]) for key in ("sells_by", "until", "ends"))
    sells, blocked = _turning(watch) if holds and gauge else "", kind == "blocked"

    def does(symbol: str, way: int) -> str:
        """What the rule can do with a fund now."""
        if holds and symbol != fund:
            return f"Not while {fund} is held"
        if holds:
            return (f"Cannot sell now: {why}" if why else f"Selling now. {line}") if kind == "selling" else line or (f"Sold {sells}" if sells else "Held")
        return (f"Not now: {barred[symbol]}" if barred.get(symbol) else f"Bought from QQQ {figure(gauge['unit'], gauge['buys'][symbol], way)}" if gauge else
                "Not today" if fund and fund != symbol else f"Not before {when(until, now)}" if until and not blocked else "Not now")

    def quoted(sign: str, symbol: str, small: str, priced: list | None) -> dict[str, str]:
        return {"sign": sign, "title": symbol, "small": small, **({"value": dollars(priced[0]), "below": clock(instant(priced[1]))} if priced else {})}

    rows = [quoted("half", "QQQ", "Its price decides", watch["qqq"]),
            *(quoted(sign, symbol, does(symbol, way), told["share_prices"].get(symbol)) for symbol, sign, way in (("TQQQ", "up", 1), ("SQQQ", "down", -1)) if symbol in watch["trades"]),
            {"sign": "not", "title": "Not watched", "small": f"News{', other stocks' if ETFS.issuperset(watch['trades']) else ''}"}]
    first, first_at, band = (gauge[key] for key in ("first", "first_at", "range")) if gauge else (None, None, None)
    return ". ".join(filter(None, (why, line))) if blocked else "", rows, [
        ("Checks", watch["every"] and f"every {_many(watch['every'], 'second')}"),
        ("Collected", watch["needed"] and f"{math.floor(watch['done'])} of {watch['needed']} minutes"),
        ("QQQ moved", gauge and not holds and gauge["unit"] == "move" and f"{scale(watch)[1]} {counted(watch, now)}"),
        ("Compared with", first and f"{dollars(first)}{f' at {clock(instant(first_at))}' if first_at else ''}"),
        ("Opening range", band and " to ".join(map(dollars, band))),
        ("Can buy from", until and not holds and when(until, now)), ("Judges again", until and holds and f"from {when(until, now)}"), ("Sells", sells),
        ("At the latest", sells_by and when(sells_by, now)), ("Approval ends", ends and f"{when(ends, now)}, then nobody sells")
    ], f"This can be a loss.{' The price moves with time.' if first_at else ''}" if sells else ""


# ---------- What is drawn ----------
class _Ring(QWidget):
    """How much of a time has passed or is left, with its figure inside."""

    def __init__(self, part: float, large: str, small: str) -> None:
        super().__init__()
        self._part, self._lines = min(1.0, max(0.0, part)), ((large, min(grown(19), 30), True), (small, min(grown(15), 24), False))
        self.setFixedSize(min(grown(84), 126), min(grown(84), 126))

    def paintEvent(self, _event) -> None:
        shades, painter, middle, unit = theme_of(self), QPainter(self), self.width() / 2, self.width() / 77
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        circle, turn = QRectF(self.rect()).adjusted(6.5 * unit, 6.5 * unit, -6.5 * unit, -6.5 * unit), 2 * math.pi * self._part
        painter.setPen(QPen(QColor(shades["line"]), 4 * unit))
        painter.drawEllipse(circle)
        painter.setPen(QPen(QColor(WHITE), 4 * unit, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        painter.drawArc(circle, 90 * 16, -round(360 * 16 * self._part))
        painter.setPen(Qt.PenStyle.NoPen)
        light = QPointF(middle + 32 * unit * math.sin(turn), middle - 32 * unit * math.cos(turn))
        for color, radius in ((QColor(*MIST, 90), 6.5), (QColor(WHITE), 4)):
            painter.setBrush(color)
            painter.drawEllipse(light, radius * unit, radius * unit)
        tall = [size * 1.15 for _text, size, _bold in self._lines]
        y = middle - sum(tall) / 2
        painter.setPen(QColor(shades["ink"]))
        for (text, size, bold), height in zip(self._lines, tall, strict=True):
            font = QFont(self.font())
            font.setPixelSize(size)
            font.setBold(bold)
            painter.setFont(font)
            painter.drawText(QRectF(0, y, self.width(), height), Qt.AlignmentFlag.AlignCenter, text)
            y += height


class _Said(QWidget):
    """The words above the light. The further out it is, the more of them stand on its inner side, so that none is cut off."""

    def __init__(self, at: float, said: str, since: str) -> None:
        super().__init__()
        self._at, self._gap = at / 100, grown(5)
        self._parts = [label(text, name, wraps=False) for text, name in ((said, "strong"), (since, "")) if text]
        for part in self._parts:
            part.setParent(self)

    def _lines(self, width: int) -> list[list[QWidget]]:
        beside = sum(part.sizeHint().width() + self._gap for part in self._parts) - self._gap <= width
        return [self._parts] if beside else [[part] for part in self._parts]

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return sum(max(part.sizeHint().height() for part in line) for line in self._lines(width))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        y = 0
        for line in self._lines(self.width()):
            sizes = [part.sizeHint() for part in line]
            x = max(0, round(self._at * (self.width() - sum(size.width() + self._gap for size in sizes) + self._gap)))
            for part, size in zip(line, sizes, strict=True):
                part.setGeometry(x, y, size.width(), size.height())
                x += size.width() + self._gap
            y += max(size.height() for size in sizes)


class _Line(QWidget):
    """The line on which QQQ is a light, as in the picture of the day."""

    def __init__(self, line: tuple[float, list[tuple], bool], said: tuple[str, str], words: dict[str, list[tuple[str, str]]]) -> None:
        super().__init__()
        self._at, self._zones, self._held = line
        column, below = QVBoxLayout(self), QHBoxLayout()
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self._words = _Said(self._at, *said)
        column.addWidget(self._words)
        column.addSpacing(LINE + 2)
        column.addLayout(below)
        for side, lines in words.items():
            place = QVBoxLayout()
            place.setSpacing(0)
            for text, name in lines:
                place.addWidget(part := label(text, name))
                part.setAlignment(Qt.AlignmentFlag.AlignLeft if side == "left" else Qt.AlignmentFlag.AlignRight)
            place.addStretch()
            below.addLayout(place, 1)

    def paintEvent(self, _event) -> None:
        shades, painter, wide, middle = theme_of(self), QPainter(self), self.width(), self._words.geometry().bottom() + 3 + LINE / 2
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        looks = {"line": (shades["line"], 4), "gold": (shades["fill"], 4), "band": (QColor(*MIST, 71), 10), "edge": (shades["fill"], 16)}
        for look, begins, ends in (("line", 0, 100), *self._zones):
            color, tall = looks[look]
            box = QRectF(begins / 100 * wide, middle - tall / 2, (ends - begins) / 100 * wide, tall)
            painter.setBrush(QColor(color))
            painter.drawRoundedRect(box.adjusted(-2, 0, 2, 0) if look == "edge" else box, min(5, tall / 2), min(5, tall / 2))
        light = QPointF(self._at / 100 * wide, middle)
        glow = QRadialGradient(light, 22)
        glow.setColorAt(.35, QColor(*(GLOW if self._held else MIST), 130))
        glow.setColorAt(1, QColor(*(GLOW if self._held else MIST), 0))
        for brush, radius in ((glow, 22), (QColor(WARM if self._held else WHITE), 8)):
            painter.setBrush(brush)
            painter.drawEllipse(light, radius, radius)


class Waits(Press):
    """How far the next purchase or sale is. The button stays while what is in it changes with every check, so a click or the focus is never lost."""

    def __init__(self, action: Callable[[], object]) -> None:
        super().__init__(action)
        self._told = None
        column = QVBoxLayout(self)
        column.setContentsMargins(4, 8, 4, 8)
        self.hide()

    def tell(self, found: dict[str, Any] | None) -> None:
        """Show what `awaited` has found."""
        self.setVisible(found is not None)
        if found is None or found == self._told:
            return
        self._told = found
        self.setAccessibleName(found["spoken"])
        empty(self.layout())
        inside = _Line(found["line"], found["said"], found["below"]) if "line" in found else self._listed(found)
        inside.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.layout().addWidget(inside)
        inside.show()  # Else it has no size before Qt comes back, and Home makes no room for it.
        self.updateGeometry()

    @staticmethod
    def _listed(found: dict[str, Any]) -> QWidget:
        """A ring or a sign with its words, as in a row."""
        line = QWidget()
        layout = QHBoxLayout(line)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        mark = _Ring(*found["ring"]) if "ring" in found else Sign(found["sign"], "soft")
        layout.addWidget(mark)
        layout.addSpacing(16 if "ring" in found else grown(38) - mark.width())
        words = named(found["name"], found["small"])
        words.insertStretch(0)  # A ring is higher than they are.
        words.addStretch()
        layout.addLayout(words, 1)
        layout.addSpacing(12)
        layout.addWidget(Sign("go", "soft", 20))
        return line


class WatchWindow(Popup):
    """What it watches. It follows every check while it is open."""

    def __init__(self, owner) -> None:
        super().__init__(owner, "What it watches", self._make)

    def tell(self, told: dict[str, Any] | None, now: datetime) -> None:
        super().tell(*explained(told, now))

    @staticmethod
    def _make(why: str, rows: list[dict[str, str]], facts: list[tuple[str, Any]], foot: str) -> list[QWidget]:
        reason, figures, last = label(why), Facts(facts), label(foot, "small")
        reason.setContentsMargins(4, 0, 4, 8)
        figures.layout().setContentsMargins(4, 12, 4, 0)
        last.setContentsMargins(4, 0, 4, 0)
        return [*([reason] if why else []), *(Row(**row) for row in rows), *([figures] if facts else []), *([last] if foot else [])]
