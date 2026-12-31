"""The market day as a picture: a sky over a mountain of numbers. Real money is light, play money is a print."""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache
from itertools import pairwise

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QRadialGradient,
    QTransform,
)

from grande_alpha.ui.themes import COLORS

PAPER, INK, DYED = COLORS["light"]["paper"], COLORS["light"]["ink"], COLORS["dark"]["paper"]
MODE = QPainter.CompositionMode
OVER = MODE.CompositionMode_SourceOver
# Skies: seven colours from the zenith to the horizon for a time of the day; 0 is the opening and 1 the close.
STEPS = (0, .28, .48, .66, .80, .92, 1)
LIVE = (
    (-.30, "#040817 #081027 #0c1836 #122346 #1a3055 #243d62 #2c4869"),
    (-.03, "#0b1433 #16254d #2b3f6d #5b6488 #a58a95 #dfaa93 #f4cfa0"),
    (.12, "#0d2f6b #1a4d92 #3f7ab3 #86adc6 #c5cfc9 #eed9b6 #f8e0b0"),
    (.50, "#08286a #0f3f90 #2262ae #4f93c8 #92c0d9 #cbe0e0 #eef0dc"),
    (.70, "#0a2862 #143f87 #2f69a6 #6a9abd #b1c0c0 #e5cfae #f5dba8"),
    (1.0, "#0c1638 #182b58 #354a76 #6f6a83 #b77e78 #e3a072 #f5c98a"),
    (1.25, "#040817 #071028 #0c1b3b #152d55 #26496f #456f92 #7299b0"),
)
PRINT = (
    (-.05, "#12305c #1c4470 #4e7790 #93a9ac #d6b9a6 #e9c3a6 #f0dcc4"),
    (.12, "#10366a #1b4c7e #3f7698 #8fb3b8 #cfd3c4 #ecd3b4 #f1e2cb"),
    (.50, "#0e3a73 #17508a #4687ac #79adbf #9fc3c8 #d3dccf #eee9d8"),
    (.80, "#12346a #1c4a7c #3f7094 #8aa9ae #d5c3aa #ecb893 #f2d3b3"),
    (1.05, "#141f47 #24386a #4a5a80 #8c7c8a #cf8f7c #eba67e #f3cda2"),
)
WARM = "#0d2458 #1c3a78 #4d6d9c #a99f9e #eabf8f #f8d79c #fbe4b2".split()
HAZE = "#262f3b #3b444f #5c6167 #86827d #a89c8c #bfae97 #c9b89f".split()
FOG = "#141b26 #212b38 #354250 #52616f #74838f #95a2ab #a9b4bb".split()
ECLIPSE = "#04060b #070a12 #0c131e #172432 #2f4555 #83979d #f4dbb0".split()  # Dark at every hour, with a day all around behind the land.
NIGHT = 1.25


def _clamp(value, low=0.0, high=1.0):
    return min(high, max(low, value))


def _smooth(low, high, value):
    value = _clamp((value - low) / (high - low))
    return value * value * (3 - 2 * value)


@lru_cache(4096)
def _lab(color):
    red, green, blue = (v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4
                        for v in (int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)))
    long = math.cbrt(.4122214708 * red + .5363325363 * green + .0514459929 * blue)
    middle = math.cbrt(.2119034982 * red + .6806995451 * green + .1073969566 * blue)
    short = math.cbrt(.0883024619 * red + .2817188376 * green + .6299787005 * blue)
    return (.2104542553 * long + .793617785 * middle - .0040720468 * short,
            1.9779984951 * long - 2.428592205 * middle + .4505937099 * short,
            .0259040371 * long + .7827717662 * middle - .808675766 * short)


@lru_cache(4096)
def _mix(first, second, share):
    """A colour between two others, mixed in OKLab so that blue meets orange without turning grey or green."""
    light, a, b = (one + (two - one) * share for one, two in zip(_lab(first), _lab(second), strict=True))
    long = (light + .3963377774 * a + .2158037573 * b) ** 3
    middle = (light - .1055613458 * a - .0638541728 * b) ** 3
    short = (light - .0894841775 * a - 1.291485548 * b) ** 3
    linear = (4.0767416621 * long - 3.3077115913 * middle + .2309699292 * short,
              -1.2684380046 * long + 2.6097574011 * middle - .3413193965 * short,
              -.0041960863 * long - .7034186147 * middle + 1.707614701 * short)
    return "#" + "".join(f"{round(255 * _clamp(12.92 * v if v <= .0031308 else 1.055 * v ** (1 / 2.4) - .055)):02x}" for v in linear)


def _color(name, alpha=1.0):
    color = QColor(name)
    color.setAlphaF(_clamp(alpha))
    return color


def _sky(keys, time):
    """The seven colours at a time of the day."""
    index = 0
    while index < len(keys) - 2 and time > keys[index + 1][0]:
        index += 1
    (start, first), (end, second) = keys[index:index + 2]
    share = _smooth(0, 1, (time - start) / (end - start))
    return [_mix(one, two, share) for one, two in zip(first.split(), second.split(), strict=True)]


def _random(seed):
    """The generator of the page's painter, so that both draw the same hills."""
    while True:
        seed = (seed + 0x6D2B79F5) & 0xFFFFFFFF
        value = (seed ^ seed >> 15) * (1 | seed) & 0xFFFFFFFF
        value = value + ((value ^ value >> 7) * (61 | value) & 0xFFFFFFFF) & 0xFFFFFFFF ^ value
        yield (value ^ value >> 14) / 4294967296


def _randoms(seed, count):
    """The same numbers as an array."""
    seeds = np.uint32(seed) + np.arange(1, count + 1, dtype=np.uint32) * np.uint32(0x6D2B79F5)
    value = (seeds ^ seeds >> 15) * (seeds | 1)
    value = value + (value ^ value >> 7) * (value | 61) ^ value
    return (value ^ value >> 14) / 4294967296


@lru_cache(32)
def _hills(seed, count, rough):
    """Heights between -1 and 1 of a natural line: halve every stretch and move its middle by less each time."""
    chance, heights, reach = _random(seed), [0.0, 0.0], 1.0
    while len(heights) < count:
        middles = [(a + b) / 2 + (next(chance) - .5) * reach for a, b in pairwise(heights)]
        heights = [v for pair in zip(heights, middles, strict=False) for v in pair] + heights[-1:]
        reach *= rough
    return heights


def _grey(values):
    values = np.clip(values, 0, 255).astype(np.uint8)
    height, width = values.shape
    return QImage(values.tobytes(), width, height, width, QImage.Format.Format_Grayscale8).convertToFormat(
        QImage.Format.Format_ARGB32_Premultiplied)


@lru_cache(1)
def _grain():
    return _grey(_randoms(7, 320 * 320 * 3).reshape(320, 320, 3).sum(axis=2) * 85)


@lru_cache(1)
def _wood():
    """The grain of the printing block: long, slightly wavy streaks."""
    width, height = 900, 700
    chance = _randoms(11, 4096 + width * height)
    y, x = np.mgrid[0:height, 0:width]

    def streaks(at):
        whole = np.floor(at).astype(int)
        part = at - whole
        part = part * part * (3 - 2 * part)
        return chance[whole & 4095] * (1 - part) + chance[whole + 1 & 4095] * part

    y = y + 7 * np.sin(x / 210 + y / 160) + 4 * np.sin(x / 90 + 2)
    value = .5 * streaks(y * .55 + 300) + .3 * streaks(y * .17 + 900) + .2 * streaks(y * 1.3 + x * .004)
    return _grey((value * .85 + .15 * chance[4096:].reshape(height, width)) * 255)


VIEW = {"kind": "live", "light": "none", "at": None, "seen": (), "held": (), "curve": (), "start": None, "until": None,
        "months": (), "lamps": (), "night": False, "dark": False, "wide": False, "head": 0, "top": 0, "land": 0, "name": 0, "pulse": None}


@dataclass(frozen=True)
class _Frame:
    """Where things stand, in pixels of the window."""
    width: float
    height: float
    scale: float
    box: QRectF     # The picture: the printed plate, or the whole window.
    left: float     # The opening on the horizon.
    right: float    # The close.
    base: float     # The horizon.
    rise: float     # Height of the arc.
    shore: float    # Where the land ends and the water, or the near land, begins.
    land: float     # The lower edge of the picture; the controls lie below it.
    crest: float    # The highest value of a curve.
    words: QRectF   # The free room for the large words.

    def at(self, time):
        side = 2 * time - 1
        lift = math.sqrt(1 - side * side) if abs(side) < 1 else -1.2 * math.sqrt(side * side - 1)
        return QPointF(self.left + (self.right - self.left) * time, self.base - self.rise * lift)


def _frame(view, width, height):
    printed, wide = view["kind"] == "print", view["wide"]
    top, land = view["top"], view["land"]
    room = max(60.0, land - top)
    if wide:
        scale = _clamp(min(width / 1440, room / 724), .4, 2)
        box = QRectF(36, top, width - 72, room) if printed else QRectF(0, 0, width, height)
        left, right = box.x() + box.width() * .045, box.x() + box.width() * .955
        base, shore = top + room * .63, top + room * .718
        rise = min(room * .569, (right - left) * .5)
        words = QRectF(width / 2 - width * .24, top + room * .169, width * .48, room * .235)
        return _Frame(width, height, scale, box, left, right, base, rise, shore, land, base - room * (.235 if printed else .215), words)
    scale = _clamp(min(width / 390, room / 418), .4, 1.6)
    box = QRectF(18, view["head"], width - 36, land - view["head"]) if printed else QRectF(0, 0, width, height)
    inset = .07 if printed else .05
    left, right = box.x() + box.width() * inset, box.x() + box.width() * (1 - inset)
    base, shore = land - (128 if printed else 70) * scale, land - (62 if printed else 0) * scale
    rise = max(30.0, min((right - left) * .61, base - top - (56 if printed else 78) * scale))
    words = QRectF(box.x() + 20, 0, box.width() - 40, top)
    return _Frame(width, height, scale, box, left, right, base, rise, shore, land, base - min(125 * scale, rise * .62), words)


def _far(view, frame):
    """Where the far mountain stands, and its least size. The light goes down behind it."""
    return frame.box.x() + frame.box.width() * .8, (90 if view["wide"] else 62) * frame.scale


def _runs(view, frame):
    """The curve as one or more runs of points, the height of the start and the size of the far mountain, which grows with it.
    Live, a run ends where nothing was checked."""
    crest, least = _far(view, frame)
    now = 1 if view["at"] is None else view["at"]
    curve = [(time, value) for time, value in view["curve"] if value is not None and 0 <= time <= min(1, now) + .004]
    if not curve:
        return [], None, least
    start = view["start"] if view["kind"] == "print" else None
    values = [value for _, value in curve] + ([start] if start is not None else [])
    low, foot = min(values), frame.base - 8 * frame.scale
    # A quiet day stays low, and a short time never makes a tall needle.
    span, tall = max(max(values) - low, abs(low) * (.002 if start is not None else .006), 1e-9), foot - frame.crest
    tall *= _clamp((curve[-1][0] - curve[0][0]) * (frame.right - frame.left) / (tall * .9), .12, 1)

    def room(time, size):  # The far mountain is the landmark: the near one stays below its snow.
        return max(4, size * .8 + max(0, abs(frame.at(time).x() - crest) - size * .7) * 1.5 - 8 * frame.scale)

    need = max((value - low) / span * tall / room(time, least) for time, value in curve)
    size = max(least, min(least * need, least * 1.5, frame.rise * .42))
    tall = min(tall, *(room(time, size) * span / max(1e-9, value - low) for time, value in curve))
    runs = [[]]
    for index, (time, value) in enumerate(curve):
        before = curve[index - 1][0]
        checked = any(a <= before + .001 and time <= b + .001 for a, b in view["seen"]) if view["seen"] else time - before < .04
        if index and not checked and view["kind"] == "live":
            runs.append([])
        runs[-1].append(QPointF(frame.at(time).x(), foot - (value - low) / span * tall))
    return runs, None if start is None else foot - (start - low) / span * tall, size


def place(view, width, height):
    """Where the page can set words: positions in pixels of the window."""
    view = VIEW | view
    frame = _frame(view, width, height)
    runs, level, _ = _runs(view, frame)
    lake = view["kind"] == "lake"
    shore = _lake_shore(frame) if lake else frame.shore
    dark = shore + (frame.land - shore) * .66 if level is None else max(level, *(point.y() for point in runs[0][:2]))  # Never across an edge.
    light = None if view["at"] is None else frame.at(_clamp(view["at"]))
    return {"curve": [(point.x(), point.y()) for run in runs for point in run], "light": light and (light.x(), light.y(), 16 * frame.scale),
            "start": (frame.box.x() + 20 * frame.scale, dark + 3), "shore": shore, "words": frame.words.getRect(),
            "lamps": [(lamp.x(), lamp.y()) for lamp in _lamps(view, frame)], "names": shore + (frame.land - shore) * (.86 if lake else .775),
            "months": _month_row(frame, len(view["months"]))[0]}


def _lake_shore(frame):
    top = frame.words.bottom()
    return top + (frame.land - top) * .44


def _month_row(frame, count):
    """The middles of the months on the lake, and the room of each. Where the words leave no room for mountains there are none."""
    width, scale = frame.width, _clamp(min(frame.width / 390, frame.height / 844), .6, 1.6)
    if _lake_shore(frame) - frame.words.bottom() < 36 * scale:
        count = 0
    step = min((width - 2 * max(20.0, width * .05)) / max(1, count), 140 * scale)
    return [width / 2 + step * (index + .5 - count / 2) for index in range(count)], step


def _lamps(view, frame):
    """The foot of every lantern on the water."""
    count, water = len(view["lamps"]) if view["wide"] and view["kind"] in ("live", "print") else 0, frame.land - frame.shore
    step = frame.box.width() * min(.1415, .85 / max(1, count))
    return [QPointF(frame.box.center().x() + (index - (count - 1) / 2) * step,
                    frame.shore + water * (.627 + (0, .05, -.025, .04, -.015, .035)[index % 6])) for index in range(count)]


# ---------------------------------------------------------------------------------------------- tools of the painter
def _layer(width, height, ratio):
    image = QImage(math.ceil(width * ratio), math.ceil(height * ratio), QImage.Format.Format_ARGB32_Premultiplied)
    image.setDevicePixelRatio(ratio)
    image.fill(0)
    painter = QPainter(image)
    painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    return image, painter


def _stops(gradient, stops):
    for position, color in stops:
        gradient.setColorAt(position, color if isinstance(color, QColor) else QColor(color))
    return gradient


def _down(top, bottom, *stops):
    return _stops(QLinearGradient(0, top, 0, bottom), stops)


def _sky_down(top, bottom, colors, words=None):
    """The seven colours as a soft gradient; Qt alone would mix the steps in RGB. Down to the end of the words it stays deep."""
    deep = 1 if words is None else max(1, math.log(.3) / math.log(_clamp((words - top) / (bottom - top), .1, .95)))

    def at(share):
        share **= deep
        index = 0
        while index < len(STEPS) - 2 and share > STEPS[index + 1]:
            index += 1
        part = _clamp((share - STEPS[index]) / (STEPS[index + 1] - STEPS[index]))
        return _mix(colors[index], colors[index + 1], (_smooth(0, 1, part) + part) / 2)
    return _down(top, bottom, *((step / 36, at(step / 36)) for step in range(37)))


def _line(painter, points, color, width, dash=None):
    pen = QPen(color if isinstance(color, QColor) else QBrush(color), width)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    pen.setCapStyle(Qt.PenCapStyle.FlatCap if dash else Qt.PenCapStyle.RoundCap)
    if dash:
        pen.setDashPattern([length / width for length in dash])
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPolyline(QPolygonF(points))


def _fill(painter, points, brush):
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(brush)
    painter.drawPolygon(QPolygonF(points))


def _ground(points, bottom):
    return [*points, QPointF(points[-1].x(), bottom), QPointF(points[0].x(), bottom)]


def _dot(painter, point, radius, color):
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color if isinstance(color, QColor) else QColor(color))
    painter.drawEllipse(point, radius, radius)


def _glow(painter, point, radius, stops):
    painter.fillRect(QRectF(point.x() - radius, point.y() - radius, 2 * radius, 2 * radius),
                     _stops(QRadialGradient(point, radius), stops))


def _texture(painter, rect, image, mode, strength):
    """Grain in the pixels of the screen, so that it stays equally fine everywhere."""
    ratio = painter.device().devicePixelRatio()
    brush = QBrush(image)
    brush.setTransform(QTransform.fromScale(1 / ratio, 1 / ratio))
    painter.save()
    painter.setCompositionMode(mode)
    painter.setOpacity(strength)
    painter.fillRect(rect, brush)
    painter.restore()


def _way(frame, start, end):
    """Points of the arc between two times, close together also where it is steep."""
    first, last = (math.acos(1 - 2 * time) for time in (start, end))
    return [frame.at((1 - math.cos(first + (last - first) * step / 300)) / 2) for step in range(301)]


def _arc(painter, frame, start, end, color, width, dash=None):
    _line(painter, _way(frame, start, end), color, width, dash)


def _hill(frame, seed, count, base, height, rough=.5):
    box = frame.box
    return [QPointF(box.x() + index / (count - 1) * box.width(), base + value * height)
            for index, value in enumerate(_hills(seed, count, rough))]


# ------------------------------------------------------------------------------------------------------- mountains
SLOPE = ((219, 114), (293, 114), (319, 160), (331, 184), (372, 262), (384, 280), (433, 372), (452, .12), (498, .30), (572, .52),
         (688, .76), (860, 1), (-348, 1), (-176, .76), (-60, .52), (14, .30), (60, .12), (79, 372), (128, 280), (140, 262),
         (181, 184), (193, 160))
SHADE = ((256, 196), (293, 114), (331, 184), (433, 372), (498, .30), (572, .52), (688, .76), (860, 1), (330, 1), (300, .6),
         (322, .34), (286, .1), (304, 330), (272, 280), (284, 240))
SNOW_LEFT = ((221.6, 114), (290.65, 114), (196, 288), (184, 336), (176, 318), (160, 366), (154, 350), (140, 424), (130, 372),
             (118, 392), (108, 370), (90, 416), (84, 384), (66, 408), (82.3, 372))
SNOW_RIGHT = ((290.65, 114), (392, 302), (429, 372), (446, 408), (424, 384), (418, 398), (404, 362), (396, 410), (384, 366),
              (374, 376), (364, 338), (352, 352), (340, 316), (326, 304), (265.2, 196.3), (235, 216.6))
FOLD = ((290.65, 114), (326, 180), (298, 254), (265.2, 196.3), (235, 216.6))


def _peak(painter, x, foot, size, *, top, fade, left, right, shade, strength=1.0):
    """The far mountain. Its snow is the logo; the outlines stand in the units of the logo, below them in parts of the slope."""
    summit, unit = foot - size * 2.0, size / 258
    foot += 14 * size / 62
    deep = (foot - summit) / unit + 114 - 372

    def shape(points):
        return [QPointF(x + (a - 256) * unit * 1.5, summit + ((372 + deep * b if b <= 1 else b) - 114) * unit) for a, b in points]

    _fill(painter, shape(SLOPE), _down(summit, foot, (0, top), (.35, _mix(top, fade, .22)), (1, _color(_mix(top, fade, .86), .96))))
    _fill(painter, shape(SHADE), _down(summit, foot, (0, _color(shade, .55)), (.75, _color(shade, .1)), (1, _color(shade, 0))))
    snow = summit + 316 * unit
    for points, color in ((SNOW_RIGHT, right), (SNOW_LEFT, left)):
        if points is SNOW_LEFT:
            fold = QLinearGradient(x + 9 * unit, 0, x + 75 * unit, 0)
            _fill(painter, shape(FOLD), _stops(fold, ((0, _color(shade, .85 * strength)), (1, _color(shade, 0)))))
        _fill(painter, shape(points), _down(summit, snow, (0, _color(color, strength)), (.55, _color(color, .95 * strength)),
                                            (1, _color(color, .3 * strength))))


def _facets(painter, points, light, color, strength, bottom):
    """Every summit of a curve throws a shaded flank away from the light."""
    chance, count = _random(3), len(points)
    near = max(1, round(10 / max(.1, points[1].x() - points[0].x()))) if count > 1 else 1
    heights = [point.y() for point in points]
    for index in range(1, count - 1):
        around = heights[max(0, index - near):index + near + 1]
        if heights[index] > min(around) or heights[index] in heights[max(0, index - near):index]:
            continue
        step = -1 if points[index].x() < light else 1
        foot = index
        while 0 <= foot + step < count and heights[foot + step] >= heights[foot] - 2.2 and abs(foot - index) < count * .3:
            foot += step
        drop = heights[foot] - heights[index]
        if drop < 5:
            continue
        summit = points[index]
        length = min(bottom - summit.y(), drop * 1.25 + 10)
        shape = [points[at] for at in range(index, foot + step, step)] + [points[foot] + QPointF(2 * step, length * .35)]
        for tooth in range(6):
            rough = length * .055 * (.6 + next(chance)) * (0 if tooth in (0, 5) else 1 if tooth % 2 else -1)
            shape.append(QPointF(summit.x() - step * length * .1 * (1 - tooth / 5) + rough, summit.y() + length * (1 - tooth / 5)))
        _fill(painter, shape, _down(summit.y(), summit.y() + length, (0, _color(color, strength)), (1, _color(color, 0))))


def _fall(point, bottom, side):
    """Beside what was read, the ground falls away; it says nothing about what comes."""
    deep = bottom - point.y()
    return [QPointF(point.x() + side * deep * 1.5 * step / 16,
                    point.y() + deep * (step / 16) ** .9 + math.sin(step * 2.3) * 2.2 * (1 - step / 16)) for step in range(1, 17)]


def _sag(frame, first, last, share):
    """A point of the low line that joins two mountains across a gap."""
    point = first + (last - first) * share
    return point + QPointF(0, (frame.base - 14 * frame.scale - point.y()) * .42 * math.sin(math.pi * share))


def _saddle(painter, frame, before, after, color):
    """In a gap the range goes on as mist: a low saddle without an edge or a light, for nobody knows its height."""
    scale, first, last = frame.scale, before[-1], after[0]
    line = [point for point in before[:-1] if point.x() > first.x() - 60 * scale]
    line += [_sag(frame, first, last, step / 24) for step in range(25)]
    line += [point for point in after[1:] if point.x() < last.x() + 60 * scale]
    for step in range(18):
        _fill(painter, _ground([point + QPointF(0, 2 * scale * step) for point in line], frame.land), _color(color, .04 + .02 * step))


def _ridge(painter, frame, runs, index, whole, bottom, draw):
    """One run of a curve as a mountain on its own layer, thinned into mist on every side that is not known."""
    box, scale, points = frame.box, frame.scale, runs[index]
    if len(points) == 1:
        points = [points[0], points[0] + QPointF(.5, 0)]
    top = min(point.y() for point in points) - 6
    image, layer = _layer(frame.width, max(1, frame.land - top), painter.device().devicePixelRatio())
    layer.translate(0, -top)
    outline, mists = points, []
    for side, end, other in ((-1, points[0], index - 1), (1, points[-1], index + 1)):
        if 0 <= other < len(runs):  # A gap: what was read fades into the saddle.
            beyond = runs[other][-1 if side < 0 else 0]
            reach = abs(beyond.x() - end.x()) * .5
            inside = min(56 * scale, (points[-1].x() - points[0].x()) * .35)
            more, mist = [_sag(frame, end, beyond, step / 16) for step in range(1, 9)], None
            mists.append(_stops(QLinearGradient(end - QPointF(side * inside, 0), end + QPointF(side * reach, 0)),
                                ((step / 10, _color(INK, 1 - _smooth(0, 10, step))) for step in range(11))))
        elif whole if side > 0 else end.x() <= frame.left + (frame.right - frame.left) * .03:
            down = 3 * scale if side > 0 else (bottom - end.y()) * (0 if frame.box.x() else .3)
            more, mist = [QPointF(box.right() + 4 if side > 0 else box.x() - 4, end.y() + down)], None
        else:
            more, mist = _fall(end, bottom, side), QPointF(side * 78, -93) * scale
        outline = [*outline, *more] if side > 0 else [*more[::-1], *outline]
        if mist is not None:
            mists.append(_stops(QLinearGradient(end - QPointF(side, 0), end + mist), (
                (at, _color(INK, alpha)) for at, alpha in ((0, 1), (.05, .74), (.3, .4), (.62, .13), (1, 0)))))
    draw(layer, outline, points)
    layer.setCompositionMode(MODE.CompositionMode_DestinationIn)
    for mist in mists:
        layer.fillRect(QRectF(0, top, frame.width, frame.land - top), mist)
    layer.end()
    painter.drawImage(QPointF(0, top), image)


# ---------------------------------------------------------------------------------------------- live: light and air
def _live(painter, image, frame, view):
    box, scale, base, water = frame.box, frame.scale, frame.base, view["wide"]
    light, night, gone, lost = view["light"], view["night"], view["light"] == "gone", view["light"] == "unknown"
    time = _last(view) if gone or lost else view["at"]
    if light == "veiled":
        time = _clamp(.5 if time is None else time, .03, .97)
    open_now = time is not None and 0 <= time <= 1
    hour = NIGHT if night or view["at"] is None else view["at"]
    if light == "point" and not night and time is not None and time > .5:  # Warm sky means that something is held, so without a holding the evening comes late.
        hour = .5 + 2 * (min(time, 1) - .5) ** 2 + max(0, time - 1)
    colors, veil = ECLIPSE if gone else _sky(LIVE, hour), .9 if light in ("veiled", "unknown") else 0
    dark = _clamp(1 - _lab(colors[3])[0] * 2.1)
    if veil:
        colors = [_mix(one, two, veil - .45 * dark) for one, two in zip(colors, FOG if lost else HAZE, strict=True)]
    if light == "warm" and not night:
        colors = [_mix(one, two, part * (1 - dark)) for one, two, part in zip(colors, WARM, (.35, .45, .55, .6, .62, .7, .75), strict=True)]
    horizon, mist = colors[6], _mix(colors[3 if gone else 6], colors[4], .35)
    painter.fillRect(QRectF(0, 0, frame.width, frame.height), _sky_down(
        0, base - (24 * scale if gone else 0), colors, None if gone else frame.words.bottom()))
    if gone:  # A few, high up.
        _stars(painter, frame.width, .6 * base, 2 * max(1, scale), .85, frame.words if water else None)
    elif (night or light == "none") and dark:
        _stars(painter, frame.width, base, scale, min(1, dark + .35))
    # Dawn and dusk: the place where the light will rise, or has set.
    ember = _smooth(-.3, 0, hour) if hour < 0 else 1 - _smooth(1, NIGHT, hour) if hour > 1 else 0
    if ember and not veil and not gone:
        painter.save()
        painter.setCompositionMode(MODE.CompositionMode_Screen)
        painter.translate(frame.left + .06 * box.width() if hour < 0 else frame.right - .06 * box.width(), base + 6)
        painter.scale(1.5, 1)
        _glow(painter, QPointF(0, 0), 330 * scale, (
            (0, _color("#ffc480", .95 * ember)), (.18, _color("#ffaa70", .55 * ember)), (.5, _color("#f0826e", .18 * ember)),
            (1, _color("#c8646e", 0))))
        painter.restore()
    point = frame.at(time) if time is not None else None
    _path(painter, frame, view, veil)
    if gone:
        _eclipse(painter, point, (36 if water else 40) * scale)
    elif lost:  # Somewhere there is a light, but no disc.
        _glow(painter, point, 120 * scale, [(step / 5, _color("#eef3f5", alpha)) for step, alpha in enumerate((.66, .54, .34, .16, .05, 0))])
    elif open_now:
        _light(painter, point, "moon" if night and light != "veiled" else light, scale)
    ground = _mix({"none": "#142449", "veiled": "#2b3440", "unknown": "#2b3440", "gone": "#05080e"}.get(light, "#142449" if night else "#0d2140"), "#1a2244", .8 if light == "warm" else 0)

    def far(share):
        return _mix(ground, mist, share)

    runs, _, size = _runs(view, frame)
    air = colors[2] if gone else horizon
    _peak(painter, _far(view, frame)[0], base, size, top=far(.40 + veil * .25), fade=mist,
          left=_mix("#dcfbfa", air, .42 if gone else .18 + veil * .5), right=_mix("#96e2cf", air, .58 if gone else .28 + veil * .5),
          shade=far(.18 + veil * .35), strength=.95 * (1 - veil * .7))
    hills = _hill(frame, 5 if light != "none" else 15, 65, base - 18 * scale, (80 if water else 49) * scale, .52)
    _fill(painter, _ground(hills, frame.land), _down(base - 60 * scale, base + 60 * scale, (0, far(.56)), (1, far(.86))))
    body = .06 if light == "warm" else .10 if not veil else .22
    bottom = base + 74 * scale

    def draw(layer, outline, points):
        top = min(p.y() for p in points)
        first, last = far(body), far(body + .42)
        outline = _ground(outline, frame.land)
        _fill(layer, outline, _down(top, bottom, (0, first), (.45, _mix(first, last, .35)), (1, last)))
        layer.save()
        layer.setCompositionMode(MODE.CompositionMode_SourceAtop)
        _facets(layer, points, point.x(), _mix(first, "#040a1a", .55), .3 if veil else .5, bottom)
        if light == "warm" and not night:
            _glow(layer, point + QPointF(0, 30 * scale), 300 * scale, (
                (0, _color("#ffbe78", .3)), (.45, _color("#ffb870", .13)), (1, _color("#ffb46e", 0))))
        layer.restore()
        if not veil:
            _line(layer, points, _rim(points, view, frame), (1.7 if light == "warm" else 1.1) * scale ** .5)

    for before, after in pairwise(runs):
        _saddle(painter, frame, before, after, far(.34))
    for index in range(len(runs)):
        _ridge(painter, frame, runs, index, time is None or time >= .995, base + 104 * scale, draw)
    if runs and light in ("point", "warm") and abs(runs[-1][-1].x() - point.x()) < 6 * scale:
        _plumb(painter, frame, view, point, runs[-1][-1])
    middle = _hill(frame, 45, 129, base + 34 * scale, (56 if water else 44) * scale)
    _fill(painter, _ground(middle, frame.height), _down(base + 8 * scale, base + 86 * scale, (0, far(.4 + veil * .2)), (1, _color(far(.85), .9))))
    ends = frame.shore + 26 * scale
    painter.fillRect(QRectF(0, base, frame.width, frame.height - base), _down(
        base + 4 * scale, ends, (0, _color(mist, 0)), (.8, _color(mist, .62 + veil * .25)), (1, _color(mist, .7))))
    if veil:
        wide = 1.5 if water else 1
        for above, half, strength in ((234, 34, .42), (180, 22, .5), (114, 46, .5), (36, 40, .55), (-26, 40, .6)):
            y, half = base - above * scale * wide, half * scale * wide
            if y - half > frame.words.bottom():
                painter.fillRect(QRectF(0, y - half, frame.width, 2 * half), _down(
                    y - half, y + half, (0, _color(mist, 0)), (.5, _color(mist, strength)), (1, _color(mist, 0))))
    if lost:  # Nobody knows: a bank of fog covers half of what was read.
        top = base - 84 * scale
        painter.fillRect(QRectF(0, top, frame.width, frame.shore - top), _down(top, frame.shore, *(
            (step / 6, _color(colors[5], alpha)) for step, alpha in enumerate((0, .3, .72, .9, .94, .9, .8)))))
    if water:
        _lake_below(painter, image, frame, [colors[at] for at in (4, 3, 2, 0)] if gone else [
            _mix(colors[4], "#0d2140", .35), _mix(colors[3], "#123258", .62), _mix(colors[1], "#0d2347", .7), "#070f21"], "#dcebf6")
        if open_now and light in ("point", "warm"):
            _glitter(painter, frame, point.x(), (15 if light == "point" else 40) * scale, "#ffe7bd" if light == "warm" else "#f2f9ff")
    else:
        near = _hill(frame, 19 if light == "none" else 9, 129, frame.land + 4 * scale, 34 * scale)
        shades = (colors[2], colors[1], colors[0]) if gone else ("#26303c" if veil else "#14294a", "#0d1d38", "#070f21")
        _fill(painter, _ground(near, frame.height), _down(frame.land - 10 * scale, frame.height, *zip((0, .16, 1), shades, strict=True)))
    _texture(painter, QRectF(0, 0, frame.width, frame.height), _grain(), MODE.CompositionMode_Overlay, .10)


def _stars(painter, width, base, scale, strength, words=None):
    chance = _random(21)
    for _ in range(int(60 * (width * base) / (390 * 584) / max(1, scale))):
        x, y, size, bright = next(chance) * width, next(chance) ** 1.3 * base * .86, next(chance), next(chance)
        if words is None or not words.contains(x, y):
            _dot(painter, QPointF(x, y), .45 + size ** 6 * 1.5, _color("#eaf2ff", strength * (.25 + .75 * bright) * .9 * (1 - y / base * .8)))


def _pieces(pieces, start, end):
    return [(max(start, a), min(end, b)) for a, b in pieces if min(end, b) > max(start, a)]


def _last(view):
    """Where GRANDE was seen last; in the middle of the sky when that is not known today."""
    return _clamp(min(view["at"], max(end for _, end in view["seen"])), .03, .97) if view["seen"] and view["at"] is not None else .5


def _path(painter, frame, view, veil):
    """The arc of the day: a line where checks ran, gold where something was held, nothing where nobody looked."""
    gone = view["light"] in ("gone", "unknown")
    if view["at"] is None or gone and not view["seen"]:
        return
    now, pale = _last(view) if gone else _clamp(view["at"]), .6 if veil else 1
    if view["light"] == "none" or now < 1 and not gone:  # The whole way while nothing runs, and none after the last check when nobody watches or knows.
        _arc(painter, frame, 0 if view["light"] == "none" else now, 1, _color("#ffffff", .2 * pale), 1)
    seen = _pieces(view["seen"], 0, now)
    for start, end in seen:
        _arc(painter, frame, start, max(end, start + .002), _color("#ffffff", .42 * pale), 1.1)
    for start, end in _pieces(view["held"], 0, now):
        still = view["light"] in ("warm", "veiled") and end >= now - .01
        strength = (1 if still else .42) * pale
        for a, b in [part for piece in seen for part in _pieces([piece], start, end)] if seen else [(start, end)]:
            for width, alpha in ((20, .022), (16, .025), (12, .035), (9, .05), (6.5, .07), (4.5, .13), (1.8, .95)):
                _arc(painter, frame, a, b, _color("#ffe2aa" if still else "#ffdcb0", alpha * strength), width)
        if not still:
            for time in (start, *([end] if end < now else [])):
                _dot(painter, frame.at(time), 2.6, "#ffe9c4")


def _light(painter, point, kind, scale):
    size = scale * 1.12
    painter.save()
    if kind == "warm":
        size *= .72
        painter.setCompositionMode(MODE.CompositionMode_Screen)
        _glow(painter, point, 270 * size, [(at, _color(color, alpha)) for at, color, alpha in (
            (0, "#ffca82", .66), (.14, "#ffc27c", .46), (.3, "#ffb878", .25), (.5, "#ffb278", .11), (.75, "#ffb07c", .03), (1, "#ffb07c", 0))])
        painter.setCompositionMode(OVER)
        _glow(painter, point, 72 * size, [(at, _color(color, alpha)) for at, color, alpha in (
            (0, "#fffaec", 1), (.26, "#fff7e2", .99), (.38, "#fff0ce", .93), (.5, "#ffe5b2", .72), (.63, "#ffd798", .42),
            (.78, "#ffcc8a", .16), (.9, "#ffc886", .04), (1, "#ffc882", 0))])
    elif kind == "point":
        painter.setCompositionMode(MODE.CompositionMode_Screen)
        _glow(painter, point, 62 * scale, ((0, _color("#e2f2ff", .6)), (.12, _color("#d2eaff", .3)), (.4, _color("#c8e6ff", .08)),
                                           (1, _color("#c8e6ff", 0))))
        painter.setCompositionMode(OVER)
        _dot(painter, point, 3.6 * scale ** .5, "#ffffff")
    elif kind == "moon":
        painter.setCompositionMode(MODE.CompositionMode_Screen)
        _glow(painter, point, 90 * size, [(step / 8, _color("#bcd2f2", .34 * (1 - step / 8) ** 2.4)) for step in range(9)])
        painter.setCompositionMode(OVER)
        _dot(painter, point, 13 * size, "#eef2f8")
        for x, y, wide in ((-4, -3, 4), (3, 2, 5), (-3, 7, 2.5)):
            _dot(painter, point + QPointF(x, y) * size, wide * size, _color("#aebdd3", .4))
    elif kind == "veiled":
        _glow(painter, point, 120 * scale, ((0, _color("#eccea4", .42)), (.3, _color("#e2c6a0", .2)), (1, _color("#dcc4a4", 0))))
        _glow(painter, point, 30 * scale, ((0, _color("#f6e0bc", .92)), (.72, _color("#f0d6b0", .84)), (.86, _color("#eccea6", .3)),
                                           (1, _color("#eccea6", 0))))
    painter.restore()


# The corona in radii of the disc: how far it is turned, its reach along and across, how far it is moved along, and its strength.
CORONA = ((0, 7, 7, 0, .15), (-34, 5.4, 1.5, 1, .4), (-11, 4.5, 1.2, .85, .3), (-58, 4.2, 1.2, .8, .29), (24, 4, 1.15, -.75, .27),
          (-20, 4.6, 1.2, -.95, .26), (-50, 4, 1.15, -.75, .24), (-30, 1.9, 1.9, .1, .75))


def _eclipse(painter, point, size):
    """Nobody watches: the light is covered. Its corona shines around a dark disc, more on one side."""
    painter.save()
    painter.translate(point)
    painter.setCompositionMode(MODE.CompositionMode_Screen)
    for turn, along, across, shift, strength in CORONA:
        painter.save()
        painter.rotate(turn)
        painter.scale(1, across / along)
        _glow(painter, QPointF(shift * size, 0), along * size, [
            (step / 12, _color("#d9e6f0", strength * (1 - step / 12) ** 2.4)) for step in range(13)])
        painter.restore()
    painter.setCompositionMode(OVER)
    _glow(painter, QPointF(.036, -.024) * size, 1.14 * size, (
        (0, "#fff6e4"), (.872, "#fff6e4"), (.9, _color("#ffefd2", .75)), (.94, _color("#ffe6c0", .24)), (1, _color("#ffe2b8", 0))))
    _dot(painter, QPointF(0, 0), size, "#04060b")
    painter.restore()


def _rim(points, view, frame):
    """Light on the edge of the mountain; gold from the purchase of what is held now."""
    first, last = points[0].x(), max(points[-1].x(), points[0].x() + 1)
    rim = QLinearGradient(first, 0, last, 0)
    held = [start for start, end in view["held"] if end >= (view["at"] or 0) - .01]
    if view["light"] != "warm":
        pale = .6 if view["light"] == "gone" else 1
        return _stops(rim, ((0, _color("#ffffff", .35 * pale)), (1, _color("#ffffff", .75 * pale))))
    bought = _clamp((frame.at(_clamp(held[0])).x() - first) / (last - first)) if held else 0
    return _stops(rim, ((0, _color("#ffffff", .28)), (_clamp(bought - .02), _color("#ffffff", .3)), (_clamp(bought + .02), "#ffe2aa"),
                        (1, "#ffeecc")))


def _plumb(painter, frame, view, light, end):
    """A thin line from the light to the newest number. It begins below the words when the light stands over them."""
    warm, printed = view["light"] == "warm", view["kind"] == "print"
    words = frame.words
    top = light.y() + (41 * frame.scale if printed else (38 if warm else 8) * frame.scale)
    if view["wide"] and words.left() < light.x() < words.right():
        top = max(top, words.bottom())
    color = PAPER if printed else "#ffe2b0" if warm else "#ebf6ff"
    if end.y() - 6 > top:
        brush = _color(PAPER, .8) if printed else _down(top, end.y(), (0, _color(color, 0)), (.25, _color(color, .3)), (1, _color(color, .85)))
        _line(painter, [QPointF(end.x(), top), QPointF(end.x(), end.y() - (6 if printed else 0))], brush, 1)
    _dot(painter, end, 3.2 if printed else 2.6, PAPER if printed else "#ffeecb" if warm else "#ffffff")


# --------------------------------------------------------------------------------------------------------- water
def _lake_below(painter, image, frame, colors, foam):
    """The lake in front of the mountains: what stands above the shore, darker and broken by small waves."""
    box, shore, scale = frame.box, frame.shore, frame.scale
    deep, ratio = box.bottom() - shore, image.devicePixelRatio()
    lake = QRectF(box.x() - 2, shore, box.width() + 4, deep + 2)  # A little over the rough edge of the block.
    painter.fillRect(lake, _down(shore, shore + deep, *zip((0, .16, .5, 1), colors, strict=True)))
    painter.save()
    painter.setClipRect(lake, Qt.ClipOperation.IntersectClip)
    above = image.copy(0, 0, image.width(), round(shore * ratio))
    above.setDevicePixelRatio(1)
    y, row, first = 0.0, round(1.5 * ratio + .01) / ratio, math.ceil(shore * ratio) / ratio
    lit = frame.land - shore  # Nothing shines between the controls.
    while y < lit and (source := shore - 16 * scale - y / .72) > box.y() + 2:
        painter.setOpacity(.72 * (1 - y / deep) ** .95 * (1 - _smooth(.7 * lit, lit, y)))
        wave = math.sin(y / scale * .3 + math.sin(y / scale * .05) * 2) * (.3 * scale + y * .022)
        painter.drawImage(QRectF(box.x() + wave - 7, first + y, box.width() + 14, row), above,
                          QRectF(box.x() * ratio, source * ratio, box.width() * ratio, row * ratio / .72))
        y += row
    painter.setOpacity(1)
    painter.fillRect(lake, _down(shore, shore + deep, (0, _color(colors[1], .1)), (.4, _color(colors[2], .24)), (1, _color(colors[3], .45))))
    chance = _random(77)
    for _ in range(int(70 * box.width() / 1368 / scale ** .5)):
        share = next(chance) ** .8
        y, half = shore + 4 + share * (deep - 6), (14 + next(chance) * 70) * (.4 + share) * scale
        x = box.x() + next(chance) * box.width()
        color = _color(foam if next(chance) < .6 else INK, .1 + .12 * next(chance))
        if y > frame.land - 4:  # There the water is still, for the words of the controls.
            continue
        _line(painter, [QPointF(x + half * step / 6, y + (1 - (step / 6) ** 2) * .8 * share) for step in range(-6, 7)], color, .7 + share * .7)
    painter.restore()
    _line(painter, [QPointF(box.x(), shore), QPointF(box.right(), shore)], _color(INK, .35), 1)


def _glitter(painter, frame, x, size, color):
    """The path of the light on the water."""
    chance, deep = _random(8), frame.land - frame.shore
    painter.save()
    painter.setClipRect(QRectF(frame.box.x(), frame.shore, frame.box.width(), deep), Qt.ClipOperation.IntersectClip)
    for step in range(16):
        half = size * (1.15 - step * .045) * (.55 + .6 * next(chance))
        left = x - half + (next(chance) - .5) * 10
        y = frame.shore + (8 + step * step * .55 + step * 3.2) * min(1, deep / 204)
        painter.fillRect(QRectF(left, y, half * 2, 1.2 + step * .09), _color(color, .68 * (1 - step / 17)))
    painter.restore()


# ------------------------------------------------------------------------------- print: flat ink, a key line, bare paper
def _sheet(painter, width, height, dark):
    """The paper with its fibres; in the dark it is dyed."""
    whole = QRectF(0, 0, width, height)
    painter.fillRect(whole, QColor(DYED if dark else PAPER))
    chance = _random(4)
    for _ in range(int(width * height / 3800)):
        x, y, turn, length = next(chance) * width, next(chance) * height, next(chance) * 6.3, 5 + next(chance) * 16
        pale = next(chance) < .5
        color = _color("#ffffff" if pale else "#78828c", (.05 if dark else .55) if pale else .1)
        fibre = QPainterPath(QPointF(x, y))
        fibre.quadTo(x + math.cos(turn) * length * .5 + 2, y + math.sin(turn) * length * .5 - 2,
                     x + math.cos(turn + .5) * length, y + math.sin(turn + .5) * length)
        painter.strokePath(fibre, QPen(color, .6))
    _texture(painter, whole, _grain(), MODE.CompositionMode_Multiply, .05)


def _plate(box):
    """The edge of the printing block, not quite straight."""
    chance, edge = _random(31), []

    def steps(start, end):
        count = max(2, int(abs(end - start) / 9))
        return [(start + (end - start) * step / count, (next(chance) - .5) * .7) for step in range(count)]

    edge += [QPointF(x, box.y() + rough) for x, rough in steps(box.x(), box.right())]
    edge += [QPointF(box.right() + rough, y) for y, rough in steps(box.y(), box.bottom())]
    edge += [QPointF(x, box.bottom() + rough) for x, rough in steps(box.right(), box.x())]
    edge += [QPointF(box.x() + rough, y) for y, rough in steps(box.bottom(), box.y())]
    return QPolygonF(edge)


def _print(paper, image, frame, view):
    box, scale, base, shore, wide = frame.box, frame.scale, frame.base, frame.shore, view["wide"]
    time = _clamp(view["at"] or 0)
    image, painter = _layer(frame.width, box.bottom() + 2, image.devicePixelRatio())  # Cut out once, so that no ink shines at the edge.
    colors = _sky(PRINT, time)
    horizon = colors[5]
    painter.fillRect(box.adjusted(-2, -2, 2, 2), _sky_down(box.y(), base, colors, frame.words.bottom()))
    light, size = frame.at(time), (26 if wide else 22) * scale
    if time < 1:
        _arc(painter, frame, time, 1, _color(PAPER, .38), 1, (1.2, 4.5))
    for start, end in _pieces(view["seen"] or ((0, time),), 0, time):
        _arc(painter, frame, start, end, _color(PAPER, .85), 1.1)
    runs, level, tall = _runs(view, frame)
    _dot(painter, light, size, PAPER)
    painter.setPen(QPen(_color("#d98f6c", .35), 1))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawEllipse(light, size + .4, size + .4)
    _peak(painter, _far(view, frame)[0], base, tall,
          top=_mix("#2a5878", colors[3], .22), fade=_mix("#2d5a7c", horizon, .6), left=_mix("#dcfbf8", PAPER, .4),
          right=_mix("#8adfc9", PAPER, .15), shade="#1d4566")
    far = _hill(frame, 15, 65, base - 20 * scale, (88 if wide else 48) * scale)
    _fill(painter, _ground(far, box.bottom() + 2), _down(base - 60 * scale, base + 30 * scale, (0, _mix("#3f6d8b", horizon, .35)),
                                                         (1, _mix("#3f6d8b", horizon, .85))))
    _line(painter, far, _color(INK, .28), .8)
    done = time >= .995

    def draw(layer, outline, points):
        top = min(p.y() for p in points)
        bottom = max(shore + 10 * scale, top + 1)
        _fill(layer, _ground(outline, frame.land), _down(top, bottom, (0, "#183a5e"), (.42, "#2b5877"), (1, _mix("#2b5877", horizon, .4))))
        layer.save()
        layer.setCompositionMode(MODE.CompositionMode_SourceAtop)
        _facets(layer, points, light.x(), INK, .62, bottom)
        layer.restore()
        _line(layer, outline if done else [QPointF(box.x() - 2, points[0].y()), *points], QColor(INK), 1.5)

    for index in range(len(runs)):
        _ridge(painter, frame, runs, index, done, shore + 30 * scale, draw)
    middle = _hill(frame, 55, 129, base + 26 * scale, (64 if wide else 32) * scale)
    _fill(painter, _ground(middle, box.bottom() + 2), _down(base, shore, (0, _mix("#2f5f7c", horizon, .2)), (1, _mix("#356580", horizon, .9))))
    _line(painter, middle, _color(INK, .45), .9)
    if runs and not done:
        _plumb(painter, frame, view, light, runs[-1][-1])
    bare = _mix(PAPER, horizon, .35)
    painter.fillRect(QRectF(box.x() - 2, base, box.width() + 4, box.bottom() - base), _down(
        base + 8 * scale, shore + 14 * scale, (0, _color(PAPER, 0)), (.75, _color(bare, .92)), (1, _color(bare, .95))))
    if level is not None and level + 30 > base:  # A dark shore in the mist, for the name at the start of the dotted line.
        edge, deep = QPointF(box.x() + 20 * scale + view["name"] + 18, level + 2), shore - level
        slope = [edge + QPointF(deep * 2.6 * step / 12, deep * (step / 12) ** .6 + (step % 3 - 1) * 1.6 * scale) for step in range(1, 12)]
        _fill(painter, _ground([QPointF(box.x() - 2, level), edge, *slope, edge + QPointF(deep * 2.8, deep)], shore + 2),
              _down(level, shore, (0, "#1d4062"), (1, "#2b5877")))
    _lake_below(painter, image, frame, ("#8fb2ba", "#4d83a0", "#1f5078", "#122f58"), PAPER)
    _glitter(painter, frame, light.x(), size, PAPER)
    if level is not None:
        _line(painter, [QPointF(box.x(), level), QPointF(box.right(), level)], _color(PAPER, .75), 1, (1.5, 4))
    if view["light"] == "veiled":  # Trouble: the inks are drained and haze lies over the land.
        painter.fillRect(box.adjusted(-2, -2, 2, 2), _down(
            box.y(), box.bottom(), (0, _color(HAZE[0], .6)), (.35, _color(HAZE[2], .62)), (.62, _color(HAZE[4], .66)), (1, _color(HAZE[1], .62))))
    painter.setCompositionMode(MODE.CompositionMode_SoftLight)
    painter.setOpacity(.16)
    painter.drawImage(QRectF(box.x(), box.y(), max(900, box.width()), max(700, box.height())), _wood())
    painter.setOpacity(1)
    _texture(painter, box.adjusted(-2, -2, 2, 2), _grain(), MODE.CompositionMode_Overlay, .13)
    if view["dark"]:
        painter.setCompositionMode(MODE.CompositionMode_Multiply)
        moon = _mix("#bec6da", "#fbf6e8", _smooth(0, 3 * size, base - 2 * size - light.y()))
        reach = 5 * size
        halo = QRadialGradient(light, reach)
        painter.fillRect(box.adjusted(-2, -2, 2, 2), _stops(halo, (
            (0, moon), (.2, moon), (.21, _mix("#bec6da", moon, .35)), (.55, _mix("#bec6da", moon, .1)), (1, "#bec6da"))))
    painter.end()
    _sheet(paper, frame.width, frame.height, view["dark"])
    block, plate = _plate(box), QPainterPath()
    plate.addPolygon(block)
    plate.closeSubpath()
    paper.setClipPath(plate)
    paper.drawImage(QPointF(0, 0), image)
    paper.setClipping(False)
    _line(paper, [*block, block[0]], _color(INK, .45), .8)


# ------------------------------------------------------------------- note: the approval, engraved in lines like a banknote
def _note(painter, image, frame, view):
    width, scale, base = frame.width, frame.scale, frame.base
    end = min(frame.height, frame.land + 112 * scale)
    painter.fillRect(QRectF(0, 0, width, frame.height), QColor("#071230"))
    _glow(painter, QPointF(width / 2, base), width * 1.1, ((0, "#123058"), (1, _color("#071230", 0))))
    # First the picture in grey, then one line of ink for every three pixels, as thick as the grey is light.
    grey, layer = _layer(width, end, 1)
    layer.fillRect(QRectF(0, 0, width, end), _down(0, base, (0, "#000000"), (.35, "#070707"), (.75, "#4a4a4a"), (1, "#a8a8a8")))
    now = _clamp(view["at"] or 0)
    light = frame.at(now)
    layer.setCompositionMode(MODE.CompositionMode_Screen)
    _glow(layer, light, 150 * scale, ((0, "#bbbbbb"), (.3, "#555555"), (1, "#000000")))
    layer.setCompositionMode(OVER)
    _glow(layer, light, 34 * scale, ((0, "#ffffff"), (.8, "#ffffff"), (1, _color("#ffffff", 0))))
    _peak(layer, width * .56, base, 64 * scale, top="#1c1c1c", fade="#6a6a6a", left="#ffffff", right="#c4c4c4", shade="#111111")
    hills = _hill(frame, 12, 65, base - 6 * scale, 64 * scale)
    _fill(layer, _ground(hills, end), _down(base - 40 * scale, base + 70 * scale, (0, "#262626"), (1, "#727272")))
    _facets(layer, hills, light.x(), "#000000", .8, base + 60 * scale)
    layer.fillRect(QRectF(0, base + 30 * scale, width, end), _down(base + 36 * scale, end, (0, _color("#000000", 0)), (1, "#000000")))
    layer.end()
    tone = np.frombuffer(grey.constBits(), np.uint8).reshape(grey.height(), grey.bytesPerLine())[:, 1::4].astype(np.float32) / 255
    tone *= frame.land - frame.words.bottom() > 60 * scale  # Without this room only its fine lines are left.
    ratio, gap = image.devicePixelRatio(), 3.1
    y, x = np.mgrid[0:int(end * ratio), 0:int(width * ratio)].astype(np.float32) / ratio

    def middle(line):
        return line * gap + np.sin(x * .021 + line * .11) * 2.4 + np.sin(x * .0075 - line * .05) * 5

    line = np.rint(y / gap)
    for _ in range(3):
        line = np.rint(line + (y - middle(line)) / gap)
    center = middle(line)
    value = tone[np.clip(center, 0, grey.height() - 1).astype(int), np.clip(x, 0, grey.width() - 1).astype(int)]
    words = frame.words  # The ink is thinner behind the large words.
    value *= 1 - .72 * _soft(words.right() * .62, words.right() * .42, x) * _soft(40, 80, y) * _soft(words.bottom(), words.bottom() - 24, y)
    half, pixel = .05 + value ** .9 * 1.25, .5 / ratio
    cover = np.clip(np.minimum(y - center + half, pixel) - np.maximum(y - center - half, -pixel), 0, None) * ratio * 255
    first = int(line.min())
    inks = [_mix(_mix("#3f7fc4", "#9fdcea", _smooth(.2, .85, at * gap / base)), "#f6dcae", _smooth(.72, 1.05, at * gap / base) * .85)
            for at in range(first, int(line.max()) + 1)]
    inks = np.array([[int(ink[i:i + 2], 16) / 255 for i in (5, 3, 1)] + [1] for ink in inks], np.float32)
    ink = (inks[line.astype(int) - first] * cover[..., None]).astype(np.uint8)
    engraving = QImage(ink.tobytes(), ink.shape[1], ink.shape[0], ink.shape[1] * 4, QImage.Format.Format_ARGB32_Premultiplied)
    engraving.setDevicePixelRatio(ratio)
    painter.drawImage(QPointF(0, 0), engraving)
    # The approved time in gold: to its end, to the horizon when it lasts for days, and fading when it has no end.
    until = view["until"]
    stop = 1 if until is None else _clamp(until, now, 1)
    if frame.rise > 40:  # Without this room it would cross the words, which tell the time too.
        _arc(painter, frame, 0, 1, _color("#fff0d4", .35), 1)
        gold = QLinearGradient(light, frame.at(1))
        _stops(gold, ((0, "#ffe9bf"), (.45, "#ffe9bf"), (1, _color("#ffe9bf", 1 if until is not None else 0))))
        _arc(painter, frame, now, stop, _color("#ffecc4", .16 if until is not None else .08), 7)
        _line(painter, _way(frame, now, stop), gold, 2)
        if until is not None:
            _dot(painter, frame.at(stop), 3.2, "#ffe9bf")
    painter.fillRect(QRectF(0, frame.land - 88 * scale, width, frame.height), _down(
        frame.land - 88 * scale, frame.land + 32 * scale, (0, _color("#070f21", 0)), (1, "#070f21")))
    _texture(painter, QRectF(0, 0, width, frame.height), _grain(), MODE.CompositionMode_Overlay, .08)


def _soft(low, high, values):
    part = np.clip((values - low) / (high - low), 0, 1)
    return part * part * (3 - 2 * part)


# ----------------------------------------------- lake: what a month won stands above the water, what it lost is only in it
def _months(painter, image, frame, view):
    width, height, months, ratio = frame.width, frame.height, view["months"], image.devicePixelRatio()
    scale = _clamp(min(width / 390, height / 844), .6, 1.6)
    top, shore = frame.words.bottom(), _lake_shore(frame)
    colors = _sky(LIVE, NIGHT)
    painter.fillRect(QRectF(0, 0, width, shore + 1), _sky_down(0, shore, colors))
    _stars(painter, width, shore, scale, 1, QRectF(0, 0, width * .72, top))
    far = [QPointF(p.x(), min(p.y(), shore - 2)) for p in _hill(frame, 33, 97, shore - 7 * scale, 9 * scale, .52)]
    _fill(painter, _ground(far, shore), QColor("#2b5178"))
    painter.fillRect(QRectF(0, shore, width, height - shore), _down(
        shore, height, (0, "#6a92aa"), (.05, "#3f6b8e"), (.2, "#1f456d"), (.48, "#0f2547"), (1, "#060d1e")))
    centers, step = _month_row(frame, len(months))
    months = months[:len(centers)]
    half = step * .5
    values = [value for month in months for value in month if value is not None]
    # One measure for gains and losses, so that heights can be compared; narrow months stay mountains and do not become needles.
    unit = min(min(shore - top - 16 * scale, half * 4.4) / max([1e-9, *values]),
               min((frame.land - shore) * .72, half * 5) / max([1e-9, *(-value for value in values)])) if any(values) else 0

    def form(center, value, wide, seed):
        chance, tall = _random(seed), abs(value) * unit
        sides = []
        for side in (-1, 1):
            rough = [(next(chance) - .5) * .13 if 0 < k < 11 else 0 for k in range(12)]
            sides.append([QPointF(center + side * wide * (1 - (k / 11) ** .9 + side * -.42 * rough[k]), tall * k / 11) for k in range(12)])
        return center, tall, *sides

    def above(shape, first, last, edge_color):
        center, tall, one, two = shape
        up = [QPointF(p.x(), shore - p.y()) for p in [*one, *two[::-1]]]
        _fill(painter, up, _down(shore - tall, shore, (0, first), (1, last)))
        ridge = [QPointF(center + 3, shore), QPointF(center + 7 * half / 29, shore - tall * .3), QPointF(center - 3 * half / 29, shore - tall * .5),
                 QPointF(center + 4 * half / 29, shore - tall * .75)]
        _fill(painter, [*up[11:], *ridge], _down(shore - tall, shore, (0, _color("#061026", .62)), (1, _color("#061026", .12))))
        _line(painter, up, edge_color, 1)

    def below(shape, color, strength, depth=1.0):
        center, tall, one, two = shape
        tall *= depth
        first, row = math.ceil(shore * ratio) / ratio, max(1, round(1.5 * ratio)) / ratio  # Whole device pixels, so that no rows overlap.
        for step in range(math.ceil(tall / row)):
            y = step * row
            share = y / tall
            k, part = min(10, int(share * 11)), share * 11 - min(10, int(share * 11))
            x0, x1 = (side[k].x() + (side[k + 1].x() - side[k].x()) * part for side in (one, two))
            wave = math.sin(y * .34 + math.sin(y * .06) * 2 + center) * (.4 + y * .03) * (1 - share * .72)
            painter.fillRect(QRectF(x0 + wave, first + y, x1 - x0, row), _color(color, strength * (1 - share * .3)))
            painter.fillRect(QRectF(center + wave + 2, first + y, max(0, x1 - center - 2), row), _color("#040c1e", .34 * strength * (1 - share * .5)))

    for index, (center, month) in enumerate(zip(centers, months, strict=True)):
        alone = month[1] is None  # Then it stands over its name.
        for value, shift, wide, seed, colors, wet, strength in (
                (month[1], .22, .38, 90, ("#5b8db8", "#6c96b4", _color("#b4d8f2", .75)), "#79b2df", .6),
                (month[0], 0 if alone else -.10, .5, 50, ("#e9f3f6", "#7fa3b6", _color("#ffffff", .9)), "#eef5f7", .86)):
            if value is None:
                continue
            shape = form(center + shift * step, value, wide * step, seed + index % 24)
            if value > 0:
                above(shape, *colors)
                below(shape, colors[0], .15, .7)
            elif value < 0:
                below(shape, wet, strength)
            elif seed == 50:
                painter.fillRect(QRectF(center + shift * step - .28 * step, shore - .8, .56 * step, 1.8), QColor(wet))
    chance = _random(77)
    for _ in range(int(64 * width / 390 / scale)):
        share = next(chance) ** .9
        y, long, x = shore + 3 + share * (height - shore) * .64, (6 + next(chance) * 30) * (.5 + share) * scale, next(chance) * width
        _line(painter, [QPointF(x - long, y), QPointF(x, y + .6), QPointF(x + long, y)],
              _color("#e1f0fa", (.05 + .14 * next(chance)) * (1 - share * .6)), .6 + share * .6)
    painter.fillRect(QRectF(0, shore - .5, width, 1), _color("#e8f4fc", .75))
    _texture(painter, QRectF(0, 0, width, height), _grain(), MODE.CompositionMode_Overlay, .10)


# ----------------------------------------------------------------------------------------------- what moves, and paint
def lantern(painter, foot, size, index, awake, seconds):
    """A helper as a paper lantern on the water: light and open eyes when at work, asleep otherwise."""
    wide, tall = size * .8, size * 1.06
    painter.save()
    painter.translate(foot.x(), foot.y() + math.sin(seconds * .7 + index * 1.4) * 1.6 * size / 46)
    if awake:
        painter.setCompositionMode(MODE.CompositionMode_Screen)
        _glow(painter, QPointF(0, -tall * .7), size * 2.4, ((0, _color("#ffd696", .62)), (.3, _color("#ffcc8c", .26)),
                                                           (.55, _color("#ffc88c", .06)), (.8, _color("#ffc88c", 0))))
        painter.setCompositionMode(OVER)
    for step in range(6):
        half = wide * (1 - step * .12) / 2
        painter.fillRect(QRectF(-half + (step * 7 % 5 - 2) * .9, (8 + step * 4.4) * size / 46, half * 2, 1.6 * size / 46),
                         _color("#ffe6b4" if awake else PAPER, (.85 if awake else .34) * (1 - step / 6.5)))
    box, round_, unit = QPainterPath(QPointF(-wide / 2, 0)), size * .087, size / 46
    box.lineTo(-wide / 2, round_ - tall)
    box.quadTo(-wide / 2, -tall, round_ - wide / 2, -tall)
    box.lineTo(wide / 2 - round_, -tall)
    box.quadTo(wide / 2, -tall, wide / 2, round_ - tall)
    box.lineTo(wide / 2, 0)
    box.closeSubpath()
    shades = ((0, "#fff4d8"), (.6, "#fffdf4"), (1, "#ffe3ab")) if awake else ((0, "#c3d3d8"), (1, "#e2e8e6"))
    painter.setBrush(_down(-tall, 0, *shades))
    painter.setPen(QPen(QColor(INK), 1.3 * unit))
    painter.drawPath(box)
    _fill(painter, [QPointF(-wide * .72, -unit), QPointF(wide * .72, -unit), QPointF(wide * .62, 5 * unit), QPointF(-wide * .62, 5 * unit)],
          QColor("#0e1c38"))
    pen = QPen(QColor(INK), size * .078, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    blink = (seconds + index) % 4.2 > 4.05
    for side in (-1, 1):
        x = side * wide * .19
        if awake and not blink:
            painter.setPen(pen)
            painter.drawLine(QPointF(x, -tall * .64), QPointF(x, -tall * .47))
        else:
            pen.setWidthF(size * .05)
            lid = QPainterPath(QPointF(x - 3.6 * unit, -tall * .55))
            lid.quadTo(x, -tall * .49, x + 3.6 * unit, -tall * .55)
            painter.strokePath(lid, pen)
    pen.setWidthF(size * .045)
    painter.setPen(pen)
    painter.drawLine(QPointF(-wide * .09, -tall * .27), QPointF(wide * .09, -tall * .27))
    painter.restore()


RING, BREATH = 2.4, 210  # Seconds in which the ring of a check fades, and pixels that the breath of a warm light reaches.


def move(painter, width, height, view, seconds):
    """Draw what moves above the still picture: the lanterns, the breath of a warm light and the ring of a check."""
    view = VIEW | view
    frame = _frame(view, width, height)
    for index, foot in enumerate(_lamps(view, frame)):
        lantern(painter, foot, 46 * frame.scale, index, view["lamps"][index]["on"], seconds)
    if _breathes(view):
        painter.setCompositionMode(MODE.CompositionMode_Screen)
        _glow(painter, frame.at(view["at"]), BREATH * frame.scale, (
            (0, _color("#ffd696", .10 + .10 * math.sin(seconds * .8))), (1, _color("#ffc88c", 0))))
        painter.setCompositionMode(OVER)
    if _rings(view):
        part = view["pulse"] / RING
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(_color("#ffffff", .55 * (1 - part)), 1))
        radius = (56 if view["light"] == "warm" else 6) * frame.scale + part * 26
        painter.drawEllipse(frame.at(view["at"]), radius, radius)


def _breathes(view):
    return view["kind"] == "live" and view["light"] == "warm" and not view["night"] and 0 <= view["at"] <= 1


def _rings(view):
    return (view["kind"] == "live" and view["light"] in ("point", "warm") and 0 <= view["at"] <= 1
            and view["pulse"] is not None and 0 <= view["pulse"] < RING)


def moving(view, width, height):
    """The parts of the picture that move now; none when it stands still. Sleeping lanterns alone do not move."""
    view = VIEW | view
    frame, parts = _frame(view, width, height), []
    if any(lamp["on"] for lamp in view["lamps"]):
        reach = 125 * frame.scale
        parts += [QRectF(foot.x() - reach, foot.y() - reach * 1.2, 2 * reach, reach * 2) for foot in _lamps(view, frame)]
    if _breathes(view) or _rings(view):
        point, reach = frame.at(view["at"]), BREATH * frame.scale if _breathes(view) else 34 + 6 * frame.scale
        parts.append(QRectF(point.x() - reach, point.y() - reach, 2 * reach, 2 * reach))
    return parts


def still(width, height, ratio, view):
    """The picture without what moves, as an image for this pixel ratio."""
    view = VIEW | view
    image, painter = _layer(width, height, ratio)
    {"live": _live, "print": _print, "lake": _months, "note": _note}[view["kind"]](painter, image, _frame(view, width, height), view)
    painter.end()
    return image

