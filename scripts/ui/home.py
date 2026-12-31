"""Home: the real account, how it does today, what is held, and what is wrong. It shows what interfaces/phone_view.py has judged."""

from __future__ import annotations

import math
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath
from PySide6.QtWidgets import QSizePolicy, QWidget

from grande_alpha.execution.situation import clock, dollars, instant, rest_end, shares, when
from grande_alpha.ui.page import Page, Part, Row, Sign, button, card, heading, label, side_by_side
from grande_alpha.ui.scene_view import SceneView
from grande_alpha.ui.themes import PAGES, grown
from grande_alpha.ui.watch import Waits, awaited

NIGHT = PAGES["night"]
TOGETHER = timedelta(minutes=10)  # Orders of one kind that follow each other this closely are one row.
WAITS = {"open", "unknown"}
NOTHING = "Nothing held"
QUIET = {"judging", "foreign", "approvals"}  # No alarm: it stands small at the holdings and has no card.
STATES = {"open": "Sent, not filled yet", "ended": "Not filled", "absent": "Absent, still counted", "unknown": "No answer"}
SOON = timedelta(hours=1)  # Before the opening: the first page then shows the dawn.
CORNER = 16


def tone(amount: float) -> str:
    return "down" if amount < 0 else "up" if amount > 0 else "soft"


# ---------- Orders and holdings, as rows ----------
def grouped(orders: list[dict]) -> list[dict]:
    """The orders as the owner sees them, the latest first; those that wait or have no answer before all others."""
    groups: list[dict] = []
    for order in sorted(orders, key=lambda order: instant(order["at"])):
        at, paid = instant(order["at"]), order["quantity"] * order["price"] if order["state"] == "filled" else order["dollars"]
        last = groups[-1] if groups else {}
        if all(last.get(key) == order[key] for key in ("symbol", "side", "state")) and at - last["at"] <= TOGETHER:
            results = [part["result"] for part in (last, order) if part["result"] is not None]
            last |= {"at": at, "dollars": last["dollars"] + paid, "result": sum(results) if results else None,
                     "quantity": (last["quantity"] or 0) + (order["quantity"] or 0)}
        else:
            groups.append({**order, "at": at, "dollars": paid})
    return sorted(reversed(groups), key=lambda order: order["state"] not in WAITS)


def order_rows(orders: list[dict], waiting: dict | None, now: datetime) -> list[dict]:
    """What a row says of each order. `waiting` is what is known of a night order that has not ended."""
    rows = []
    for order in grouped(orders):
        state, buys, symbol, small, below = order["state"], order["side"] == "buy", order["symbol"], when(order["at"], now), STATES.get(order["state"], "")
        title = f"{'Bought' if buys else 'Sold'} {symbol}" if state == "filled" else f"{'Buying' if buys else 'Selling'} {symbol}" if state == "open" else f"{order['side'].title()} {symbol}"
        if order["night"] and state == "open" and waiting:  # It waits for one minute at its price, then GRANDE cancels it.
            title = title.replace(" ", f" {shares({'': waiting['shares']}).strip()} ")
            small, below = "Being cancelled" if waiting["state"] == "cancelling" else f"{'Can fill' if waiting['state'] == 'left' else 'Waits'} until {when(instant(waiting['until']), now)}", ""
        elif order["result"] is not None:
            below = dollars(order["result"], signed=True)
        elif state == "filled":
            below = f"{shares({'': order['quantity']}).strip()} shares"
        rows.append({"sign": order["side"], "title": title, "small": small, "value": dollars(order["dollars"]), "below": below,
                     "badge": "moon" if order["night"] else "", "tone": tone(order["result"] or 0)})
    return rows


def held_rows(told: dict, day: dict, now: datetime, *, playing: bool) -> list[dict]:
    """What is held, as far as anybody knows. A fund of which Robinhood and GRANDE have different numbers is left to the card."""
    held, troubles = told["money"]["held"], told["troubles"]
    loud = any(trouble["key"] not in QUIET for trouble in troubles)
    differs = next((trouble["text"] for trouble in troubles if trouble["key"] == "differs"), None)
    if held:
        sale = next((trouble["words"].replace("Sale", "Sells") for trouble in troubles if trouble["key"] == "judging" and trouble["words"].startswith("Sale within")), "")
        rests = {symbol: rest_end(instant(opens), day, now) for symbol, opens in told["rests"].items()}
        return [_held_row(item, rests.get(item["symbol"]), sale, now) for item in held if item["symbol"] not in (differs or "")]
    if told["held"] or told["held"] is None or held is None:
        return [] if differs else [{"sign": "question", "title": told["held"] or "Holdings not known"}]
    if told["holding"] != NOTHING:  # An order's end is not known. Its own row says so, else this one does.
        waits = any(order["state"] in {"open", "over", "unknown"} for order in day["orders"])
        return [] if waits else [{"sign": "question", "title": told["holding"]}]
    signal = "" if told["key"] == "settling" else told["signal"].split(". ")[0]
    why = ("Play money runs" if playing else signal or ("" if loud else told["words"]) if told["live"] else
           ("Not trading" if day["account"] else "Not trading yet") if told["free"] else "")
    return [{"sign": "half", "title": NOTHING, "small": why}]


def quiet_rows(told: dict) -> list[dict]:
    """A small row for each that is no alarm, unless what is held or what it waits for says it already."""
    return [{"sign": "clock", "title": trouble["words"], "small": trouble["line"].removesuffix(".")} for trouble in told["troubles"]
            if trouble["key"] in QUIET and not trouble["words"].startswith("Sale") and trouble["words"] != (told["watch"] or {}).get("why")]


def _held_row(item: dict, rests: tuple[str, str] | None, sale: str, now: datetime) -> dict:
    """Without a figure of the last check it says what was paid."""
    known = item["worth"] is not None and not item["old"]
    return {"sign": "down" if item["symbol"] == "SQQQ" else "up", "look": "fill", "title": item["symbol"],
            "small": " ".join(rests).replace("Until", "Rests until") if rests else sale or f"{shares({'': item['shares']}).strip()} shares",
            "value": dollars(item["worth"]) if known else f"paid {dollars(item['paid'])}",
            "below": dollars(item["gain"], signed=True) if known else f"at {when(instant(item['at']), now)}" if item["at"] else "",
            "tone": tone(item["gain"]) if known else "soft"}


# ---------- The picture ----------
def day_view(day: dict, told: dict, now: datetime) -> dict:
    """The stretch of the market that is drawn, by day or in the night, for scene.py: 0 is its start and 1 its end."""
    stretch = told["stretch"]
    view = {"kind": "live", "light": told["light"], "night": stretch["kind"] == "night", "at": None}
    if stretch["kind"] == "closed":
        return view | {"light": told["light"] if told["light"] in ("gone", "unknown") else "none"}
    starts, ends = instant(stretch["starts_at"]), instant(stretch["ends_at"])
    length = (ends - starts).total_seconds()

    def part(at) -> float:
        return round(min(1.0, max(0.0, (instant(at) if isinstance(at, str) else at).timestamp() - starts.timestamp()) / length), 3)

    view["at"] = part(now)  # The light moves with the clock; three digits are about half a minute.
    if instant(day["starts_at"]) != starts:  # What was read of the records is still from the stretch before this one.
        return view
    return view | {"seen": [(part(began), part(until)) for began, until in day["seen"]], "held": [(part(began), part(until)) for began, until in day["spans"]],
                   "curve": [(round(seconds / length, 4), price) for seconds, price in day["prices"]]}


def fund_of(day: dict, span: tuple) -> str:
    """The fund of a golden part: what was bought at its start or sold at its end, else what is still held."""
    return next((order["symbol"] for order in day["orders"] if order["quantity"] and instant(order["at"]) == span[order["side"] == "sell"]),
                day["held"][0]["symbol"] if day["held"] else "")


def scale_line(day: dict, told: dict, now: datetime, *, first: bool, counted: bool) -> list[str]:
    """What stands below the picture: its start, how far QQQ has moved, unless a move of QQQ is `counted` beside it, and its end."""
    stretch, prices = told["stretch"], day["prices"]
    if stretch["kind"] == "closed":
        opens = instant(stretch["next"]["starts_at"])
        minutes = math.ceil((opens - now).total_seconds() / 60)
        return ["Market closed", f"Opens {f'in {minutes} minute' + 's' * (minutes != 1) if minutes < 60 else when(opens, now)}"]
    if first:
        return ["Market open", f"Until {clock(instant(stretch['ends_at']))}"]
    moved = (prices[-1][1] / day["base"] - 1) * 100 if prices and day["base"] and instant(day["starts_at"]) == instant(stretch["starts_at"]) else None
    return [clock(instant(stretch["starts_at"])), "" if moved is None or counted else f"QQQ {'−' if moved < 0 else '+'}{abs(moved):.2f}%", clock(instant(stretch["ends_at"]))]


class DayPicture(SceneView):
    """The account over the day: its value, what GRANDE made of it today, and the market with what was held."""

    def __init__(self) -> None:
        super().__init__()
        self.value, self.result, self.at = label("", "value", wraps=False), label("", "result", wraps=False), label(wraps=False)
        self.hero, self.risk = label("", "hero"), label()
        self.scale = [label("", "small", wraps=False) for _ in range(3)]
        self.arrow = Sign(size=20)
        for part in (self.value, self.result, self.at, self.hero, self.risk, self.arrow, *self.scale):
            part.setParent(self)
            part.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        size = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        size.setHeightForWidth(True)
        self.setSizePolicy(size)
        self._shown, self._first, self._funds, self._notes = {}, False, (), ()
        self.room = 1000  # The most that it may take of the height of its page, with its words.

    def tell(self, seen: dict | None, now: datetime, *, first: bool = False, counted: bool = False) -> None:
        """Show this view of phone_view.py. Before there is one, only the sky stands here. `counted` as for scale_line()."""
        money = seen["told"]["money"] if seen else {}
        value, today, whose, at = money.get("value"), None, "", ""
        if seen:
            known = money["today"] is not None and (money["today_at"] or not money["today_old"])
            today, since = money["today"] if known else None, instant(money["today_since"])
            whose = f"GRANDE {f'since {since.astimezone(UTC):%b} {since.astimezone(UTC).day}' if since else 'today'}" if known else ""
            old = money["today_at"] if known and money["today_old"] else money["value_at"] if money["value_old"] else None
            at = f"at {when(instant(old), now)}" if old and (known or value is not None) else ""
        self.value.setText("" if value is None else dollars(value))
        self.value.setAccessibleName(f"Account value {dollars(value)}" if value is not None else "")
        self.result.setText("" if today is None else f"{dollars(today, signed=True)}  {whose}")
        self.arrow.tell("" if not today else tone(today), tone(today or 0))
        self.at.setText(at)
        self.hero.setText("Trades TQQQ and SQQQ by itself" if first else "")
        self.risk.setText("No proven edge. You can lose all of it." if first else "")
        self._first = first
        scale = scale_line(seen["day"], seen["told"], now, first=first, counted=counted) if seen else []
        for part, text in zip(self.scale, [scale[0], *(scale[1:-1] or [""]), scale[-1]] if scale else ["", "", ""], strict=True):
            part.setText(text)
        self._shown = day_view(seen["day"], seen["told"], now) if seen else {"light": "none"}
        if first:
            closed = seen["told"]["stretch"]["kind"] == "closed"
            soon = instant(seen["told"]["stretch"]["next"]["starts_at"]) - now < SOON
            self._shown = {"kind": "live", "light": "none", "at": None if closed and not soon else -.03, "night": closed and not soon}
        self._funds = [fund_of(seen["day"], span) for span in seen["day"]["spans"]] if self._shown.get("held") else ()
        self.setAccessibleName("" if not seen else self._words(seen))
        self.updateGeometry()
        self.arrange()

    @staticmethod
    def _words(seen: dict) -> str:
        """The picture for those who cannot see it."""
        day, told = seen["day"], seen["told"]
        spans = [f"{fund_of(day, span)} held from {clock(span[0])} to {clock(span[1])}." for span in day["spans"]]
        gaps = [f"No checks from {clock(began)} to {clock(until) if until else 'now'}." for began, until in day["gaps"]]
        prices = [f"QQQ, as GRANDE read it, from {dollars(day['prices'][0][1])} to {dollars(day['prices'][-1][1])}."] if len(day["prices"]) > 1 else []
        return " ".join((f"Market {told['market']}.", *spans, *gaps, *prices))

    # ---------- Where it stands ----------
    def hasHeightForWidth(self) -> bool:
        return True

    def _tops(self, width: int) -> tuple[int, int]:
        """Where the words end and where the picture does. It takes no more than a third of a usual page, and in one column it leaves
        room for the first row below it."""
        room, y = width - 2 * CORNER, 14
        for part in (self.value, self.hero):
            if part.text():
                y += part.heightForWidth(room) if part.wordWrap() else part.sizeHint().height()
        if self.risk.text():
            y += self.risk.heightForWidth(room) + 4
        if self.result.text() or self.at.text():
            y += self.result.sizeHint().height()
            if self._breaks(room):
                y += self.at.sizeHint().height()
        tall = min(300, width * (.62 if self._first else .5), self.room - y - self._foot())
        return y, round(y + max(130, tall))

    def _breaks(self, room: int) -> bool:
        """Whether the time of an old figure needs a line of its own."""
        return bool(self.result.text() and self.at.text()) and self.arrow.width() + self.result.sizeHint().width() + self.at.sizeHint().width() + 16 > room

    def heightForWidth(self, width: int) -> int:
        return self._tops(width)[1] + self._foot()

    def _foot(self) -> int:
        return self.scale[0].sizeHint().height() + 20

    def sizeHint(self) -> QSize:
        return QSize(320, self.heightForWidth(320))

    def minimumSizeHint(self) -> QSize:
        return QSize(200, 200)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.arrange()

    def arrange(self) -> None:
        width, room, x, y = self.width(), self.width() - 2 * CORNER, CORNER, 14
        top, land = self._tops(width)
        for part in (self.value, self.hero, self.risk):
            tall = part.heightForWidth(room) if part.wordWrap() else part.sizeHint().height()
            part.setVisible(bool(part.text()))
            if part.text():
                part.setGeometry(x, y, room, tall)
                y += tall + 4 * (part is self.hero)
        arrow = self.arrow.width() + 4 if self.arrow._name else 0
        self.result.adjustSize()
        self.at.adjustSize()
        self.arrow.move(x, y + (self.result.height() - self.arrow.height()) // 2)
        self.result.move(x + arrow, y)
        beside = self.result.text() and not self._breaks(room)
        self.at.move(x + (arrow + self.result.width() + 8 if beside else 0),
                     y + (self.result.height() - self.at.height() if beside or not self.result.text() else self.result.height()))
        for part in (self.result, self.at):
            part.setVisible(bool(part.text()))
        for part, place in zip(self.scale, (0, .5, 1), strict=True):
            part.adjustSize()
            part.move(round(x + (room - part.width()) * place), land + 8)
        self.scale[1].setVisible(sum(part.width() + 8 for part in self.scale) < room)
        self.set_view(self._shown | {"top": top, "land": land})
        self._place_notes(top, land)

    def _place_notes(self, top: int, land: int) -> None:
        """The labels in the picture: the last price, the fund below its golden line, the highest and the lowest price.
        What finds no free place is left out, so the lowest comes last, and the highest before it."""
        self._notes, place, prices = [], self.place(), [price for _part, price in self._shown.get("curve", ())]
        curve, light = place["curve"], place["light"]
        if len(curve) < 2 or len(curve) != len(prices):
            return
        font = QFont(self.font())
        font.setBold(True)
        font.setPixelSize(grown(15))
        metrics, tall = QFontMetrics(font), grown(15) * 1.3
        taken = [QRectF(light[0] - light[2], light[1] - light[2], 2 * light[2], 2 * light[2])] if light else []

        def put(text: str, *middles: tuple[float, float], gold: bool = False) -> None:
            wide = metrics.horizontalAdvance(text) + tall
            free = []
            for x, y in middles:
                box = QRectF(min(max(x - wide / 2, 8), self.width() - 8 - wide), y - tall / 2, wide, tall)
                if box.top() > top and box.bottom() < land and not any(box.adjusted(-5, -4, 5, 4).intersects(other) for other in taken):
                    free.append(box)
            clear = [box for box in free if not any(box.contains(*point) for point in curve)]
            if free:
                taken.append((clear or free)[0])
                self._notes.append((taken[-1], text, gold))

        def beside(index: int, *sides: tuple[int, int]) -> None:
            text, (x, y) = f"{prices[index]:,.2f}", curve[index]
            wide = metrics.horizontalAdvance(text) + tall
            if text not in [note[1] for note in self._notes]:
                put(text, *((x + right * (wide / 2 + 10), y + below * (tall / 2 + 8)) for right, below in sides))

        beside(-1, (1, 0), (-1, 0), (0, 1), (0, -1))
        parts = [part for part, _price in self._shown["curve"]]
        for (began, until), fund in zip(self._shown.get("held", ()), self._funds, strict=True):
            inside = [point for point, part in zip(curve, parts, strict=True) if began <= part <= until]
            inside = inside[len(inside) // 5:len(inside) - len(inside) // 5]
            wide = metrics.horizontalAdvance(fund) + tall
            below = [(x, max(b for a, b in curve if abs(a - x) < wide / 2 + 6) + tall / 2 + 7) for x, _y in inside]
            put(fund, *sorted(below, key=lambda point: point[1]), gold=True)
        beside(prices.index(max(prices)), (0, -1), (1, 0), (-1, 0))
        beside(prices.index(min(prices)), (0, 1), (1, 0), (-1, 0))

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        font = QFont(self.font())
        font.setBold(True)
        font.setPixelSize(grown(15))
        painter.setFont(font)
        for box, text, gold in self._notes:  # Each on a dark plate, so that no sky and no snow makes it hard to read.
            painter.setBrush(QColor(10, 21, 48, 191))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(box, box.height() / 2, box.height() / 2)
            painter.setPen(QColor(NIGHT["fill" if gold else "ink"]))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
        whole, inside = QPainterPath(), QPainterPath()
        whole.addRect(QRectF(self.rect()))
        inside.addRoundedRect(QRectF(self.rect()), CORNER, CORNER)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(NIGHT["ground"]))
        painter.drawPath(whole - inside)


# ---------- The page ----------
# What the button of a trouble says, by the name of what it does.
REMEDIES = {"stop": "STOP again", "resume": "Resume", "limits": "Approve again", "resolve": "Resolve the order", "pause": "Clear pause", "look": "Try again"}


class Home(Page):
    """`does` holds what the buttons do, by name: "practice", "limits", "activity", "watch", "stop", "resume", "resolve", "pause" and "look"."""

    def __init__(self, does: dict[str, Callable[[], object]], open_details: Callable[[], object]) -> None:
        super().__init__("GRANDE Alpha")
        self._does, self._details = does, open_details
        self.picture = DayPicture()
        self.start = side_by_side(button("Try play money", does["practice"], "filled"), button("Use real money", does["limits"], "outlined"))
        self.trouble, self.held, self.orders, self.next = Part(self._make_trouble), Part(self._make_held), Part(self._make_orders), Part(self._make_next)
        self.waits, self.quiet, self._bare = Waits(does["watch"]), Part(lambda rows: [Row(**row) for row in rows]), False
        for part in (self.picture, self.start):
            self.first.addWidget(part)
        for part in (self.trouble, self.held, self.waits, self.quiet, self.orders, self.next):
            self.second.addWidget(part)

    def arrange(self) -> None:
        super().arrange()
        first = self.second if self.is_wide() else self.first  # In one column what is wrong comes before all else.
        if first.itemAt(0).widget() is not self.trouble:
            for column in (self.first, self.second):
                column.removeWidget(self.trouble)
            first.insertWidget(0, self.trouble)
        below = grown(80) + (self.waits.sizeHint().height() if self._bare else grown(56))  # A heading and what stands first under it.
        self.picture.room = 1000 if self.is_wide() else self.area.viewport().height() - below
        self.picture.updateGeometry()

    def tell(self, seen: dict | None, now: datetime, *, remedies: dict[str, str] | None = None, ready: bool = False) -> None:
        """Show this view of phone_view.py; `remedies` names the button of each trouble, `ready` says that limits are set."""
        if seen is None:  # Nobody has looked yet.
            self.start.hide()
            for part in (self.trouble, self.held, self.waits, self.quiet, self.orders, self.next):
                part.hide()
            self.picture.tell(None, now)
            self.arrange()
            return
        day, told, status = seen["day"], seen["told"], seen["status"]
        playing = ((status.get("research") or {}).get("paper") or {}).get("active") is True
        first = told["free"] and status.get("connected") is not True and not day["account"] and not playing
        self.title.setText("GRANDE Alpha" if told["key"].startswith(("paper", "lost")) else told["mark"].partition(",")[0])
        self.start.setVisible(first)
        loud = [trouble for trouble in told["troubles"] if trouble["key"] not in QUIET]
        self.trouble.tell(*((loud[0]["words"], loud[0]["line"], (remedies or {}).get(loud[0]["key"], ""), [trouble["told"] for trouble in loud[1:3]]) if loud else ("", "", "", [])))
        waits = awaited(told, loud, now)
        self.picture.tell(seen, now, first=first, counted=bool(waits) and waits.get("said", ("",))[0].endswith("%"))
        rows = [] if first else held_rows(told, day, now, playing=playing)
        self._bare = bool(waits and rows and rows[0]["title"] == NOTHING)  # Then what it waits for says more than the row.
        self.held.tell(NOTHING if self._bare else "You have", [] if self._bare else rows)
        self.waits.tell(waits)
        self.quiet.tell([] if first else quiet_rows(told))
        self.orders.tell([] if first else order_rows(day["orders"], told["night_order"], now)[:8 if self.is_wide() else 3])
        self.next.tell("" if first or loud or not told["free"] or playing else "Set limits" if status.get("connected") is True and not ready else "Use real money")
        self.arrange()

    def _make_trouble(self, words: str, line: str, remedy: str, others: list[str]) -> list[QWidget]:
        if not words:
            return []
        kind = "stop" if remedy == "stop" else "filled"
        head = side_by_side(Sign("triangle", "fill"), label(words, "group"))
        head.layout().setStretch(1, 1)
        buttons = ([button(REMEDIES[remedy], self._does[remedy], kind)] if remedy else []) + [button("Details", self._details, "outlined")]
        return [card(head, *([label(line)] if line else []), *(label(other, "small") for other in others), side_by_side(*buttons), name="trouble")]

    def _make_held(self, name: str, rows: list[dict]) -> list[QWidget]:
        return [heading(name), *(Row(**row) for row in rows)] if rows or name == NOTHING else []

    def _make_orders(self, rows: list[dict]) -> list[QWidget]:
        return [heading("Orders", button("All activity", self._does["activity"])), *(Row(**row) for row in rows)] if rows else []

    def _make_next(self, words: str) -> list[QWidget]:
        return [side_by_side(button(words, self._does["limits"], "filled"))] if words else []
