"""The pictures of the page Strategy: the idea of a rule on its card, and a day of QQQ with what the rule does on it. Python has judged all of it."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from PySide6.QtCore import QByteArray, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QSizePolicy, QWidget

from grande_alpha.ui.page import theme_of
from grande_alpha.ui.themes import grown, text_scale

# The idea of each rule in 124 x 52, as on the phone: the price, what the rule looks at, a stretch of time, then where it buys and where it sells.
SKETCHES = {
    "qqq_momentum": ("M2 38 14 42 26 36 38 40 52 30 66 22 80 14 92 18 104 30 122 40", "M26 36H66", "M26 4H66V48H26Z", (66, 22), (104, 30)),
    "speed": ("M2 42 16 44 30 38 44 34 56 24 70 20 84 12 98 14 110 24 122 34", "M28 42 88 8", "", (58, 24), (110, 24)),
    "bend": ("M2 38 18 42 32 41 46 37 58 29 70 18 82 11 94 9 108 12 122 20", "M22 43Q58 42 78 8", "", (52, 34), (92, 9)),
    "band": ("M2 24 14 14 28 22 40 36 52 44 64 34 78 24 90 12 104 18 122 26", "M2 25H122M2 11H122M2 39H122", "", (52, 43), (78, 25)),
    "day": ("M2 34 16 40 30 32 44 20 58 12 72 14 86 16 100 26 122 40", "M2 34 40 31 70 26 122 24", "", (38, 26), (98, 25)),
    "opening_breakout": ("M2 30 10 22 20 34 30 24 40 32 52 28 64 16 78 8 92 12 106 24 122 28", "M42 20H122M42 36H122", "M2 20H42V36H2Z", (64, 16), (104, 22)),
    "close_momentum": ("M2 42 16 38 30 40 46 30 60 32 74 24 88 22 104 14 122 8", "M2 42H122", "M92 4H122V48H92Z", (96, 18)),
    "first_half_hour_momentum": ("M2 40 12 32 24 20 38 24 54 18 70 26 86 20 104 14 122 8", "M2 40 26 20", "M2 4H26V48H2Z", (100, 15)),
    "ema_momentum": ("M2 14C40 20 60 46 122 10", "M2 24C50 28 70 34 122 26", "", (92, 29)),
    "multi_horizon_trend": ("M2 44 18 38 32 40 48 28 64 30 80 18 96 20 122 8", "M8 34 104 4M44 40 114 18M80 34 120 24", "", (80, 18)),
    "cost_aware_trend": ("M2 44 24 43 44 42 56 30 68 18 80 6 100 5 122 5", "M50 48 88 6", "", (68, 18)),
    "conservative_ensemble": ("", "M20 16v20M10 26h20M48 16v20M38 26h20M68 26h20M96 26h20"),
    "cash": ("M2 26H122",),
    "all": ("", "M20 4H42V20H20ZM51 4H73V20H51ZM82 4H104V20H82ZM20 30H42V46H20ZM51 30H73V46H51ZM82 30H104V46H82Z"),  # No rule: the way to all of them.
    None: ("M4 36h12v8h12V24h12v10h12V14h12v14h12V8h12v12h12V6h10",),
}
WIDE, HIGH = 124, 64  # A sketch with the room that its triangles need.
# What a slider moves in the picture, in 28 x 24.
KEYS = {
    "band": '<path d="M5 2H23V22H5Z" fill="{line}" stroke="none"/><path d="M5 2V22M23 2V22"/>',
    "level": '<path d="M2 6H26" stroke-dasharray="2 5"/><path d="M2 20 10 16 18 18 26 7"/>',
    "line": '<path d="M2 5H26M2 19H26" stroke-dasharray="2 5"/><path d="M2 12H26"/>',
}


def _svg(drawing: str, box: tuple[int, int, int, int], stroke: str, width: float, ratio: float) -> QPixmap:
    picture = QPixmap(round(width * ratio), round(width * box[3] / box[2] * ratio))
    picture.fill(Qt.GlobalColor.transparent)
    painter = QPainter(picture)
    QSvgRenderer(QByteArray(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{" ".join(map(str, box))}" fill="none" stroke="{stroke}" stroke-width="2" '
                            f'stroke-linecap="round" stroke-linejoin="round">{drawing}</svg>'.encode())).render(painter, QRectF(picture.rect()))
    painter.end()
    picture.setDevicePixelRatio(ratio)
    return picture


@lru_cache(maxsize=128)
def _sketch(name: str | None, width: float, ratio: float, soft: str, fill: str, ink: str, edge: str, ground: str) -> QPixmap:
    price, sees, time, buy, sell = (*SKETCHES[name], "", "", "", "")[:5]
    parts = [f'<path d="{time}" fill="{edge}" stroke="none" opacity=".3"/>' if time else "", f'<path d="{sees}" stroke="{fill}"/>' if sees else "",
             f'<path d="{price}"/>' if price else "",
             f'<path d="M0-7 7 6H-7Z" transform="translate({buy[0]} {buy[1] + 13})" fill="{fill}" stroke="none"/>' if buy else "",
             f'<path d="M0 7 7-6H-7Z" transform="translate({sell[0]} {sell[1] - 9})" fill="{ground}" stroke="{ink}"/>' if sell else ""]
    return _svg("".join(parts), (0, -8, WIDE, HIGH), soft, width, ratio)


def sketch(name: str | None, shades: dict[str, str], ground: str, width: float, ratio: float) -> QPixmap:
    """The idea of a rule, for its card of this colour."""
    return _sketch(name, width, ratio, *(shades[shade] for shade in ("soft", "fill", "ink", "edge")), ground)


class Key(QWidget):
    """Beside the name of a slider: what it moves in the picture."""

    def __init__(self, draws: str) -> None:
        super().__init__()
        self._draws = draws
        self.setFixedSize(grown(24), grown(21))

    def paintEvent(self, _event) -> None:
        shades = theme_of(self)
        QPainter(self).drawPixmap(0, 0, _svg(KEYS[self._draws].format(line=shades["line"]), (0, 0, 28, 24), shades["ink"], self.width(), self.devicePixelRatioF()))


def pale(spot: dict[str, Any], at: int) -> bool:
    """What the limits would stop: purchase number `stops` + 1 and all that follows it."""
    return spot["stops"] is not None and sum(mark["buys"] for mark in spot["marks"][:at + 1]) > spot["stops"]


def _stretches(spot: dict[str, Any]) -> list[dict[str, Any]]:
    """From when to when a fund was held. What was bought or sold in several parts is one."""
    found = []
    for at, mark in enumerate(spot["marks"]):
        if not mark["buys"]:
            if found:
                found[-1]["end"] = mark
        elif not found or found[-1]["end"] or found[-1]["fund"] != mark["fund"]:
            found.append({"fund": mark["fund"], "from": mark, "end": None, "pale": pale(spot, at)})
    return found


LANE, ROOM, PRICE = 9, 22, 96  # The lane under the price, what the triangles need above and below it, and the least height of the price itself.
GAP = 300  # Seconds. A longer hole in the prices stays a hole.
NOTHING = {"marks": [], "lines": [], "curves": [], "near": None, "first": 0, "stops": None, "real": True}  # A day of which only the prices are known.


class Plot(QWidget):
    """The day: the price, when the rule holds which fund, and what it saw at the moment that is explained. A click explains the nearest moment."""

    chosen = Signal(int)

    def __init__(self) -> None:
        super().__init__()
        self._day, self._spot, self._at, self._old, self.low = None, NOTHING, 0, True, False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def tell(self, day: dict[str, Any] | None, spot: dict[str, Any] | None, at: int) -> None:
        """`day` has the prices, `spot` what the rule does with its sliders as they stand, if that is known, `at` the moment that is explained."""
        self._day, self._spot, self._at, self._old = day, spot or NOTHING, at, False
        self.update()

    def wait(self) -> None:
        """Another picture is on its way."""
        if not self._old:
            self._old = True
            self.update()

    @property
    def _em(self) -> float:
        return min(1.7, text_scale())

    def _curves(self) -> list[dict[str, Any]]:
        """In a low window only the one that names the rule."""
        return self._spot["curves"][-1 if self.low else 0:]

    def _each(self) -> int:
        return round((25 if len(self._curves()) > 1 else 34) + 9 * self._em)

    def least(self) -> int:
        """The least height at which everything can be told apart."""
        return round(PRICE + 2 * ROOM + 15 * self._em + LANE + len(self._curves()) * self._each() + 6)

    def _x(self, second: float) -> float:
        return max(0, second) / self._day["seconds"] * self.width()

    def mousePressEvent(self, event) -> None:
        self._seek(event)

    def mouseMoveEvent(self, event) -> None:
        self._seek(event)

    def _seek(self, event) -> None:
        if event.buttons() & Qt.MouseButton.LeftButton and self._day and (marks := self._spot["marks"]):
            self.chosen.emit(min(range(len(marks)), key=lambda at: abs(self._x(marks[at]["at"]) - event.position().x())))

    def paintEvent(self, _event) -> None:
        if self._day is None:
            return
        painter, shades, day, spot = QPainter(self), theme_of(self), self._day, self._spot
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        clear = .45 if self._old else 1
        painter.setOpacity(clear)
        width, line, curves, step = self.width(), 15 * self._em, self._curves(), self._each()
        lane = line + LANE
        high = self.height() - lane - len(curves) * step - 6
        known = [price for _second, price in day["prices"]] or [0]
        bottom, span = min(known), max(known) - min(known) or 1
        seen = spot["marks"][self._at] if spot["marks"] else spot["near"]
        begins, ends = (seen or {}).get("band") or (None, None)

        def y(price: float) -> float:
            return ROOM + (bottom + span - price) / span * (high - 2 * ROOM)

        def way(points: list, level=y, *, whole: bool = False) -> QPainterPath:
            path = QPainterPath()
            for index, (second, value) in enumerate(points):
                spot_at = QPointF(self._x(second), level(value))
                if index and (whole or second - points[index - 1][0] <= GAP):
                    path.lineTo(spot_at)
                else:
                    path.moveTo(spot_at)
            return path

        def draw(path: QPainterPath, shade: str, thick: float, *, dotted: bool = False) -> None:
            pen = QPen(QColor(shades[shade]), thick, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            if dotted:
                pen.setDashPattern([2 / thick, 5 / thick])
            painter.strokePath(path, pen)

        def flat(x1: float, x2: float, level: float) -> QPainterPath:
            path = QPainterPath(QPointF(x1, level))
            path.lineTo(x2, level)
            return path

        def upright(x: float) -> QPainterPath:
            path = QPainterPath(QPointF(x, 0))
            path.lineTo(x, high)
            return path

        painter.save()
        painter.setClipRect(QRectF(0, 0, width, high))
        if not spot["real"]:  # Until then the rule only collects prices.
            painter.fillRect(QRectF(0, 0, self._x(day["seconds"] if spot["first"] is None else spot["first"]), high), QColor(shades["over"]))
        if begins is not None:
            painter.setOpacity(.75 * clear)
            painter.fillRect(QRectF(self._x(begins), 0, self._x(ends) - self._x(begins), high), QColor(shades["line"]))
            painter.setOpacity(clear)
            if begins < 0:  # It began on the day before.
                draw(upright(1.5), "soft", 2, dotted=True)
            else:
                draw(upright(self._x(begins)), "edge", 1)
        if seen and seen.get("range"):
            low, top = seen["range"]
            box = QPainterPath()
            box.addRect(QRectF(self._x(begins), y(top), self._x(ends) - self._x(begins), y(low) - y(top)))
            draw(box, "ink", 2)
        for points in spot["lines"]:
            draw(way(points), "edge", 1.4)
        draw(way(day["prices"]), "soft", 1.6)
        held = _stretches(spot)
        for part in held:
            since, until = part["from"], part["end"]
            during = [[since["at"], since["price"]]] if _inside(since) else []
            during += [point for point in day["prices"] if since["at"] < point[0] and (until is None or point[0] < until["at"])]
            during += [[until["at"], until["price"]]] if _inside(until) else []
            painter.setOpacity(clear * (.38 if part["pale"] else 1))
            draw(way(during), "fill", 2.6)
        painter.setOpacity(clear)
        for price in (seen or {}).get("levels") or ():
            draw(flat(self._x(begins or 0), self._x(max(seen["at"], ends or 0)), y(price)), "ink", 1.6, dotted=True)
        if seen and seen.get("line"):
            draw(way(seen["line"], whole=True), "ground", 5)
            draw(way(seen["line"], whole=True), "ink", 2)
        painter.restore()

        bold = QFont(["Grande Bold", "Segoe UI Semibold", "Segoe UI"])
        bold.setPixelSize(round(line))
        painter.setFont(bold)
        metrics = QFontMetricsF(bold)
        left = seen is not None and self._x(seen["at"]) > width / 3  # Names stand on the side where the moment is not.

        def name(text: str, base: float) -> None:
            path = QPainterPath()
            path.addText(0 if left else width - metrics.horizontalAdvance(text) - 1, base, bold, text)
            painter.strokePath(path, QPen(QColor(shades["ground"]), 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            painter.fillPath(path, QColor(shades["soft"]))

        name("QQQ", line)
        explained = seen if spot["marks"] and _inside(seen) else None
        for at, mark in enumerate(spot["marks"]):
            if mark is not explained and _inside(mark):
                painter.setOpacity(clear * (.38 if pale(spot, at) else 1))
                _triangle(painter, shades, mark["buys"], self._x(mark["at"]), y(mark["price"]) + (13 if mark["buys"] else -13))
        painter.setOpacity(clear)
        if explained:
            at = QPointF(self._x(seen["at"]), y(seen["price"]))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(shades["fill"]))
            painter.drawEllipse(at, 3.5, 3.5)
            _triangle(painter, shades, seen["buys"], at.x(), at.y() + (17 if seen["buys"] else -17), 1.45)

        for index, curve in enumerate(curves):
            top, points, smallest = high + 6 + index * step, curve["points"], curve.get("smallest") or 0
            most = max(smallest * 1.25, *(abs(value) for _second, value in points)) or 1

            def level(value: float, top: float = top, most: float = most) -> float:
                return top + step / 2 - value / most * (step / 2 - 3)

            draw(flat(0, width, level(0)), "edge", 1)
            for value in (smallest, -smallest) if smallest else ():
                draw(flat(0, width, level(value)), "ink", 1.6, dotted=True)
            draw(way(points, level), "soft", 1.6)
            if seen:
                second, value = min(points, key=lambda point: abs(point[0] - seen["at"]))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(shades["fill"]))
                painter.drawEllipse(QPointF(self._x(second), level(value)), 4, 4)
            name(curve["name"], top + line * .8)

        for part in held:
            start = self._x(part["from"]["at"])
            wide = max(3, self._x(part["end"]["at"] if part["end"] else day["now"]) - start)
            block, bought = QRectF(start + .8, self.height() - lane + .8, wide - 1.6, lane - 1.6), part["fund"] == "TQQQ"
            painter.setOpacity(clear * (.38 if part["pale"] else 1))
            painter.setPen(QPen(QColor(shades["fill"]), 1.6))
            painter.setBrush(QColor(shades["fill" if bought else "ground"]))
            painter.drawRoundedRect(block, min(6, wide / 3), min(6, wide / 3))
            if wide > line * 3.4:
                painter.setPen(QColor(shades["on" if bought else "ink"]))
                painter.drawText(block, Qt.AlignmentFlag.AlignCenter, part["fund"])


def _inside(mark: dict[str, Any] | None) -> bool:
    """Whether a moment lies in the picture. What was bought before the opening does not, nor what was done without recorded prices."""
    return mark is not None and mark["at"] >= 0 and mark["price"] is not None


def _triangle(painter: QPainter, shades: dict[str, str], buys: bool, x: float, y: float, size: float = 1) -> None:
    """Filled and pointing up for a purchase, open and pointing down for a sale."""
    way = 1 if buys else -1
    painter.setPen(Qt.PenStyle.NoPen if buys else QPen(QColor(shades["ink"]), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.setBrush(QColor(shades["fill" if buys else "ground"]))
    painter.drawPolygon([QPointF(x, y - 7 * way * size), QPointF(x + 7 * size, y + 6 * way * size), QPointF(x - 7 * size, y + 6 * way * size)])
