"""The one judge of what is wrong, for the desktop, the phone and its alarms: the situation in a few words, and every trouble
that is true at the same time, the worst first. The session bar beside STOP and the lasting notification of a phone say the same in
two short lines, and the figures that stand beside them come from here, too.

It only judges what it is given. The engine's own words stand in Details. Texts are written for a PC; interfaces/phone_view.py
replaces what a phone does not have.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any

from grande_alpha.domain.policy import (
    Stretch,
    market_stretch,
    next_opening,
    night_order_possible,
    night_quiet,
    trading_date,
)
from grande_alpha.execution.check_words import ANOTHER_DEVICE, CHECKS, plainly, why_failed
from grande_alpha.execution.check_words import why as worded
from grande_alpha.execution.equity_ledger import used_up
from grande_alpha.execution.mixed_engine import check_pause
from grande_alpha.execution.worker_status import (
    OUTAGE,
    broker_silent,
    outdated_worker,
    refused_order,
    session_end,
)
from grande_alpha.research.paper.etf import DEMO_DAYS
from grande_alpha.research.paper.ledger import DEMO_CYCLES
from grande_alpha.strategy.base import WAITS
from grande_alpha.strategy.intraday import CLOSING_MINUTES
from grande_alpha.strategy.mixed_portfolio import ETFS, RESIDUE_USD

CYCLES_A_MINUTE = 2
DEMO_MINUTES = DEMO_CYCLES // CYCLES_A_MINUTE
ASKING = "GRANDE asks again until it answers, your approved time ends or you press STOP."
AGAIN = "If you cancel it, GRANDE sends it again while it is due; to prevent that, press STOP first."
ALONE = "For GRANDE to trade alone: Robinhood app, your agent, Safety Controls, Trade approvals off."
UNSETTLED = ("One order has no answer", "GRANDE looks for it when it runs again", "", "Resume or approve again. It finds out by itself what "
             "became of the order before it sends any other.")
LOOKING = ("Checking the last order", "", "", "Robinhood has not said yet what became of it. GRANDE looks for it every minute and trades nothing. "
           "What it finds stands here.")
ASKED = ("One order waits for your yes", "Refuse the request in the Robinhood app", "", "Trading has stopped. If you say yes after all, the order goes "
         "out, and nobody manages what it buys.")
UNRESOLVED = ("One order has no answer", "Look for it in the Robinhood app", "", "GRANDE has looked for it and cannot tell what became of "
              "it. Until this is clear, it sends no other order in that account. Choose Resolve the order: it shows the order that fits, or "
              "records that there is none.")
LEFT_OPEN = ("One order was left open", "Cancel it in the Robinhood app", "", "It may have filled meanwhile. A new approval looks at it "
             "again and sends no other order before it has ended.")
RUN_OUT = ("One night order has run out", "It may have filled. Look in the Robinhood app", "", "Robinhood ends a night order with its trading day. "
           "A new approval looks at it again and sends no other order before its end is known.")
IN_ANOTHER = ("in another account", "", "Approve that account again. GRANDE looks for orders only in the account that you approved last, and "
              "sends no other one there before this is clear.")
SOLD_BY_HAND = "If you sell it yourself, GRANDE cannot trade that account until Robinhood holds the recorded number again."
CHECK_GAP = 420  # Seconds. The slowest rhythm is six minutes.
FIRST_CHECK = 180  # Seconds. The first check of a session may take two and a half minutes.
STARTING = "Takes up to 3 minutes"
SENDING = timedelta(minutes=1)  # An order that went out this recently is news, not yet trouble.
STOPPED = timedelta(seconds=10)  # How long the bar still says that trading was stopped.
ON_ITS_WAY = {"RESPONSE_RECORDED", "WAITING_ON_POSITION", "WAITING_ON_ORDER"}  # A check that sent an order or found the last one unsettled.
HELD_BACK = {"WAITING_ON_ORDER", "SETTLING", "WAITING_FOR_YES"}  # Nothing else is sent, and no check looks at a price.
MANY_FAILURES = 3  # So many orders in a row that Robinhood did not take are no accident.
UNKNOWN = {"stop", "records", "silent", "saved"}  # Nobody knows what GRANDE does now.
UNATTENDED = {"interrupted", "left", "ended", "differs", "stray"}  # Nobody watches.
RENEWED = UNATTENDED - {"differs", "stray"}  # What a new approval ends. Before the others end, the owner has something to do at Robinhood.
LEFT_ORDER = {"order", "unsettled", "looking", "asked", "remains", "night"}  # An earlier session left it, and it may still fill.
BLIND = {"approve", "open", "unlisted", "cancel", "sell", "broker", "waiting", "checks", "prices", "quotes", "judging", "clock", "day"}  # It runs, but does not see or cannot act.
UNJUDGED = {"prices", "quotes", "judging"}  # They say themselves what the rule waits for.
CALM = {"loss", "judging", "foreign"}  # The bar tells these as what GRANDE does, not as a trouble.
UNWATCHED = UNKNOWN | UNATTENDED | BLIND - {"judging", "quotes"}  # Beside these nobody is told how far the next purchase or sale is.
# These bar every purchase for longer than the wait for prices or for the rule's time, so that wait leads to none.
LASTING = {"DAILY_LOSS_STOP", "ORDER_OR_DAILY_CAP", "PORTFOLIO_EXPOSURE_CAP", "ALLOCATION_ENVELOPE", "NO_ROOM_IN_LIMITS", "ONE_SHARE_OVER_LIMIT",
           "INSUFFICIENT_SETTLED_BUYING_POWER", "UNMANAGED_INVENTORY", "BELOW_MINIMUM"}
IN_VAIN = {"NIGHT_ORDER_WAS_NOT_TAKEN", "LAST_ORDER_FAILED"}  # The next try has its time.
UNTIL = {"NIGHT_PAUSE"} | IN_VAIN  # These end at a time that is known.
BRIEF = {"ORDER_RATE_LIMIT", "WAITING_ON_POSITION"}  # These end within a minute, before anybody has read them.
UNPLANNED = {"WAITING_ON_DATA", "BELOW_MINIMUM"}  # Such a check may end before it knows the limits.
OVER = {"No buying today", "Buying no fund"}  # The rule waits for nothing any more.


@dataclass(frozen=True)
class Trouble:
    key: str
    words: str      # As the one large thing.
    line: str       # Below its own words.
    told: str = ""  # As the quiet line below a worse trouble; empty when the words say it alone.
    text: str = ""  # What it means and what to do, for Details and for an alarm. It goes on after the words and the line.
    bar: tuple[str, str] | None = None  # Its lines in the session bar; an empty second one is the last check. Without them the bar keeps to what GRANDE does.
    play: bool = False  # It is about play money alone, so the bar must not speak of real money.


@dataclass(frozen=True)
class Bar:
    """What stands beside STOP, and in the lasting notification."""
    icon: str  # "ring", "half", "moon", "sun", "clock", "triangle", "question", "square" or "flask".
    line1: str
    line2: str = ""
    play: bool = False  # Play money, not real money.


@dataclass(frozen=True)
class Situation:
    key: str
    mark: str
    words: str = ""
    line: str = ""
    paper: bool = False  # The picture is the print of the play money, not the sky.
    troubles: tuple[Trouble, ...] = ()  # All of them, the worst first.
    left: bool = False  # Something is held or an order has no answer, or it is not known that nothing is.
    bar: Bar | None = None  # None: nothing runs for certain, or nobody has looked yet.
    watch: dict[str, Any] | None = None  # How far the next purchase or sale is, as `watched` tells it. None: that is not the question now.

    @property
    def trouble(self) -> bool:
        return bool(self.troubles)

    @property
    def light(self) -> str:
        """What the troubles do to the light: "unknown" when nobody knows what GRANDE does, "gone" when nobody watches what is
        left, and "veiled" when it waits, as before the first check and after STOP."""
        keys = {trouble.key for trouble in self.troubles}
        return ("unknown" if keys & UNKNOWN else "gone" if keys & (UNATTENDED | LEFT_ORDER) and self.left else
                "veiled" if keys & BLIND or self.key in {"starting", "stopping", "closing"} else "")

    @property
    def spoken(self) -> str:
        return f"{self.mark}. {sentence(self.words, self.line)}"


def daylight(light: str, trades: bool, held: Any) -> str:
    """The light of the sky; `light` is what a trouble does to it, `trades` says that a session runs while the market is open."""
    return light or ("none" if not trades else "warm" if held else "point")


def sentence(words: str, line: str) -> str:
    """Both as one text; a line that begins small goes on where the large words end."""
    return "".join((words, "" if not line else " " if line[0].islower() else ". ", line, "."))


def _capital(text: str) -> str:
    return f"{text[:1].upper()}{text[1:]}"


def clock(at: datetime) -> str:
    """A time of this computer's day. Not %p: many languages have no word for it."""
    at = at.astimezone()
    return f"{at.hour % 12 or 12}:{at:%M} {'AM' if at.hour < 12 else 'PM'}"


def when(at: datetime, now: datetime) -> str:
    """A time in a few letters, such as "10:31 AM", "Sun 5:00 PM", or "Jan 11, 9:30 AM" where the weekday alone could mean two days."""
    day, days = at.astimezone(), _days(at, now)
    return f"{'' if not days else f'{day:%a} ' if abs(days) < 7 else f'{day:%b} {day.day}, '}{clock(at)}"


def _days(at: datetime, now: datetime) -> int:
    """How many days of this computer's calendar a time is ahead."""
    return (at.astimezone().date() - now.astimezone().date()).days


def stretches(spans: Iterable[tuple[Any, Any]], gap: Any) -> list[list[Any]]:
    """Join the spans that follow each other within `gap`; what is left between two of them is a real gap."""
    joined: list[list[Any]] = []
    for began, end in spans:
        if joined and began - joined[-1][1] <= gap:
            joined[-1][1] = max(end, joined[-1][1])
        else:
            joined.append([began, end])
    return joined


def rule_name(label: str) -> str:
    """The rule without its version and its input, which stand in Details."""
    return label.rpartition(" v")[0] or label


def dollars(value: Any, *, signed: bool = False) -> str:
    """A real minus, never -$0.00, and nothing for what is no number."""
    try:
        number = round(float(value), 2)
    except (TypeError, ValueError, OverflowError):
        return ""
    if not math.isfinite(number):
        return ""
    return f"{'−' if number < 0 else '+' if signed and number > 0 else ''}${abs(number):,.2f}"


def instant(value: Any) -> datetime | None:
    """A recorded time; None when it cannot be read or names no time zone."""
    try:
        at = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return at if at.utcoffset() is not None else None


def span(seconds: float) -> str:
    """Such as "8 minutes" or "3 hours"."""
    count, unit = (int(seconds // 3600), "hour") if seconds >= 7200 else (int(seconds // 60), "minute")
    return f"{count} {unit}{'s' if count != 1 else ''}"


def _count(quantity: float) -> str:
    return f"{quantity:,.{4 if round(quantity, 4) else 6}f}".rstrip("0").rstrip(".")


def shares(held: dict[str, float] | None) -> str:
    """Such as "0.3282 TQQQ, 1.5 AAPL and 1 AMD". Every one is named, because no screen may hide a holding."""
    parts = [f"{_count(quantity)} {symbol}" for symbol, quantity in (held or {}).items()]
    return " and ".join(filter(None, (", ".join(parts[:-1]), *parts[-1:])))


def briefly(held: dict[str, float] | None) -> str:
    """The same while it is short, else their number, for words beside which the others stand."""
    return named if len(named := shares(held)) < 45 else f"{len(held)} holdings"


def _funds(symbols: Iterable[str]) -> str:
    """The one that is held, else their number, for the bar."""
    names = sorted(symbols)
    return names[0] if len(names) == 1 else f"{len(names)} {'funds' if ETFS.issuperset(names) else 'positions'}"


def _naming(held: dict[str, float] | None, line: str, words: str = "") -> str:
    """The quiet line, and what is held of which neither it nor the large words speak."""
    said = set(re.findall(r"[\w.,]*\w", re.sub(r"\d+:\d\d [AP]M", "", f"{words} {line}")))  # AM and PM are symbols, too.
    rest = {symbol: quantity for symbol, quantity in (held or {}).items() if not {symbol, _count(quantity)} <= said}
    return ". ".join(filter(None, (line, f"{shares(rest)} {'' if rest == held else 'also '}held" if rest else "")))


def _listed(texts: Iterable[str]) -> dict[str, float]:
    """The holdings that the worker names from the records, each as "0.328200 TQQQ"."""
    return {symbol: float(quantity) for quantity, symbol in map(str.split, texts)}


def _settled(cycle: dict[str, Any], day: dict[str, Any] | None) -> dict[str, Any]:
    """The order that the last check sent or found unsettled, once the records of the day have its end: {} until then.

    A check after a restart does not name it. Then it is the last one, because no other goes out beside it.
    """
    at = (cycle.get("order") or {}).get("at")
    order = next((order for order in reversed((day or {}).get("orders") or ()) if at in (None, order["at"])), {})
    return order if cycle.get("status") in ON_ITS_WAY and order.get("state") in {"filled", "ended"} else {}


def holdings(status: dict[str, Any], last: dict[str, Any], day: dict[str, Any] | None = None) -> dict[str, float] | None:
    """What GRANDE holds by its own records: of the last check while it trades, else of its saved fills. None: it is not known."""
    if (status.get("running") is not True and status.get("held") is not None
            and status.get("control_record") != "unavailable"):
        held = _listed(status["held"])
        # An order that nobody answers for may have bought since.
        return None if not held and status.get("order_unresolved") is True and not _ending(status) else held
    recorded = (day or {}).get("held")
    rests = {item["symbol"] for item in recorded or () if item["cost"] <= RESIDUE_USD}  # The engine calls this little nothing.
    checks = [cycle for source in (status, last) if (cycle := source.get("last_cycle") or {}).get("holdings") is not None]
    # A check from before the fill does not have it yet.
    known = checks[0]["holdings"] if checks and not (recorded is not None and _settled(checks[0], day)) else (
        None if recorded is None else {item["symbol"]: item["quantity"] for item in recorded})
    held = {symbol: quantity for symbol, quantity in (known or {}).items() if round(quantity, 6) and symbol not in rests}
    # An old "nothing" is no knowledge: a session that does not answer may have bought since.
    return None if known is None or not held and status.get("worker_reachable") is False else held


def _cents(amount: float | None) -> float | None:
    return None if amount is None else round(amount, 2) + 0.0  # So that a loss of less than a cent is 0 and not -0.


def money(status: dict[str, Any], last: dict[str, Any], day: dict[str, Any] | None, now: datetime) -> dict[str, Any]:
    """The figures of the screens, ready to show: the whole account, GRANDE's own result of today, and each holding.

    `at` is when a figure was read, and `old` that it is not of the last check any more, so that its time belongs beside it.
    What is not known is None, never 0. `day` and `last` may be from before the owner changed the account; then they say nothing.
    The result only grows old with a holding, or with an order since the last check. After a restart it then has no time until the
    next check. `today_since` is the earlier day from which it counts, when that is not the trading day before.
    """
    day = day or {}
    account = status.get("account") or day.get("account")
    kept = (status if "money" in status else last).get("money") or {}
    if account and kept.get("account") != account:
        kept = {"prices": kept.get("prices", {})}  # They are the same for every account.
    if day.get("account") != account:
        day = {}
    # A check may take a minute, and times are told in minutes. Only a session checks again.
    lasts = timedelta(minutes=1, seconds=day.get("poll_seconds") or 0 if status.get("running") else 0)

    def old(at: str | None) -> bool:
        return at is not None and abs(now - datetime.fromisoformat(at)) > lasts

    def holding(item: dict[str, Any]) -> dict[str, Any]:
        price, at = kept.get("prices", {}).get(item["symbol"], (None, None))
        paid, worth = _cents(item["cost"]), None if price is None else _cents(item["quantity"] * price)
        return {"symbol": item["symbol"], "shares": item["quantity"], "paid": paid, "worth": worth,
                "gain": None if worth is None else _cents(worth - paid), "at": at, "old": old(at)}  # The three add up.

    held = [holding(item) for item in day.get("held") or () if item["cost"] > RESIDUE_USD]
    known = holdings(status, last, day)
    unnamed = known is not None and known.keys() - {item["symbol"] for item in held}  # Such as those of an earlier account.
    unsure = known is None and status.get("order_unresolved") is True
    result, marked = day.get("today") or {}, kept.get("marked_at")
    if result.get("unsure") and not (marked and datetime.fromisoformat(marked) >= datetime.fromisoformat(day["began_at"])):
        result = {}
    moves = held or marked and (day.get("last_order_at") or "") >= marked
    return {"value": _cents(kept.get("value")), "value_at": kept.get("value_at"), "value_old": old(kept.get("value_at")),
            "today": _cents(result.get("usd")), "today_at": marked if result else None,
            "today_old": bool(result) and (unsure or bool(moves) and (marked is None or old(marked))), "today_since": result.get("since"),
            "held": None if "held" not in day or unnamed or unsure else held}


def share_prices(status: dict[str, Any], last: dict[str, Any]) -> dict[str, list[Any]]:
    """The last known price of one share of each fund, with its time. It is the same for every account."""
    return {symbol: price for symbol, price in ((status if "money" in status else last).get("money") or {}).get("prices", {}).items() if symbol in ETFS}


def night_note(prices: dict[str, list[Any]], symbols: Iterable[str], most: float | None, now: datetime) -> str:
    """Which of these funds cost more for one share than one order may buy: at night only whole shares are traded. Empty when none does."""
    dear = {symbol: prices[symbol] for symbol in symbols if symbol in prices and most is not None and prices[symbol][0] > most}
    if not dear:
        return ""
    costs = ", one ".join(f"{symbol} costs {dollars(price)}" for symbol, (price, _at) in dear.items())
    read = when(min(datetime.fromisoformat(at) for _price, at in dear.values()), now)
    return f"At night one {costs} ({read}). {dollars(most).removesuffix('.00')} per order buys nothing then."


def meters(day: dict[str, Any] | None, figures: dict[str, Any]) -> dict[str, list[float | None]] | None:
    """How much of the limits is used, as [used, limit]; `figures` are those of `money`. None without limits.

    The loss is what the loss stop has counted since the highest point of today, so it can be more than today's result.
    """
    if not (limits := (day or {}).get("limits")):
        return None
    used = day.get("used") or {"traded": 0, "orders": 0}
    worths = None if figures["held"] is None else [None if item["old"] else item["worth"] for item in figures["held"]]  # A bar has no room for the time of an old price.
    return {"exposure": [None if worths is None or None in worths else _cents(sum(worths)), limits.get("max_exposure_usd")],
            "traded": [_cents(used["traded"]), limits.get("max_daily_notional_usd")], "orders": [used["orders"], limits.get("max_orders")],
            "loss": [_cents(day.get("lost")), limits.get("max_daily_loss_usd")]}


def _coming(at: datetime, now: datetime) -> str:
    """A time ahead in a few letters, such as "tomorrow 9:30 AM" or "Mon 9:30 AM"."""
    return f"tomorrow {clock(at)}" if _days(at, now) == 1 else when(at, now)


def trades_night(status: dict[str, Any], day: dict[str, Any] | None) -> bool | None:
    """Whether the night market counts: as the engine says once it is at work, before as approved. None: neither is known."""
    if status.get("running") is True and status.get("phase") in {"Running", "Waiting for market"}:
        return (status.get("market") or {}).get("night") is True
    approval = (day or {}).get("approval")
    return None if approval is None else approval.get("night") is True


def stretch(status: dict[str, Any], day: dict[str, Any] | None, now: datetime) -> dict[str, Any]:
    """The market as this setup trades it: the part of now, day, night or closed, and the next one in which it is open."""
    night = trades_night(status, day)
    current, coming = market_stretch(now, night)
    return {"kind": current.kind, "starts_at": _utc(current.starts_at), "ends_at": _utc(current.ends_at),
            "next": {"kind": coming.kind, "starts_at": _utc(coming.starts_at)}, "night": bool(night)}


def _utc(at: datetime | None) -> str | None:
    return at and at.astimezone(UTC).isoformat()


def market(now: datetime, night: bool | None = False) -> tuple[str, str]:
    """The market as large words and a line, such as "12", "minutes until the market opens"."""
    current, coming = market_stretch(now, night)
    if current.kind != "closed":
        return "Ready", f"Market open {'at night ' if current.kind == 'night' else ''}until {clock(current.ends_at)}"
    minutes = math.ceil((coming.starts_at - now).total_seconds() / 60)
    if minutes < 60:
        return str(minutes), f"minute{'s' if minutes != 1 else ''} until the market opens"
    return "Market closed", f"Opens {_coming(coming.starts_at, now)}"


def rests(status: dict[str, Any], day: dict[str, Any] | None, now: datetime) -> dict[str, str]:
    """What GRANDE holds and cannot sell before a time: what it bought in the day rests from the close until the next opening."""
    if status.get("running") is not True or not trades_night(status, day) or market_stretch(now, True)[0].kind == "day":
        return {}
    return {item["symbol"]: _utc(next_opening(now)) for item in (day or {}).get("held") or () if item["cost"] > RESIDUE_USD and not item.get("at_night")}


def _managed(status, day, held, now):
    """What is held without what rests. That is not to be sold now, so nothing about it is missing."""
    resting = rests(status, day, now)
    return {symbol: quantity for symbol, quantity in (held or {}).items() if symbol not in resting}


def rest_end(opens: datetime, day: dict[str, Any] | None, now: datetime) -> tuple[str, str]:
    """What ends the rest of a holding, and when: the opening, or the approval if that ends before."""
    ends = _approved(day, "expires_at")
    return ("Approval ends", _coming(ends, now)) if ends and ends <= opens else ("Until", _coming(opens, now))


def _rest(status, day, held, now):
    """What is said while all that is held rests: that it does, until when, and both in a sentence. None while something can be sold."""
    resting = rests(status, day, now)
    if not held or not held.keys() <= resting.keys():
        return None
    what, at = rest_end(instant(next(iter(resting.values()))), day, now)
    name = f"{_funds(held)} rest{'s' if len(held) == 1 else ''}"
    return name, f"{what} {at}", f"{name} until {at}" if what == "Until" else f"The approval ends {at}, before any sale"


def night_order(status: dict[str, Any], day: dict[str, Any] | None, now: datetime) -> dict[str, Any] | None:
    """The night order that has not ended for all GRANDE knows. It waits for its minute, then GRANDE cancels it. One that is "left" no session
    answers for: an engine that runs still asks for its end every minute, but only Robinhood ends it for certain."""
    if not (order := (day or {}).get("night_order")):
        return None
    managed = status.get("running") is True or status.get("ending_order") is True
    if not managed and instant(order["until"]) <= now:
        return None
    state = ("left" if not managed else "waiting" if status.get("ending_order") is not True and not order["asked"] and now < instant(order["waits_until"]) else
             "cancelling")
    return {**{name: order[name] for name in ("side", "symbol", "shares", "price")}, "until": order["waits_until" if state == "waiting" else "until"], "state": state}


def idle(status: dict[str, Any], stop_requested: bool) -> bool:
    """Whether nothing can be running or open, which is calm. After a STOP, only a worker's answer is."""
    return status.get("control_record") == "missing" or status.get("idle") is True and not stop_requested


def can_connect(status: dict[str, Any]) -> bool:
    """Whether a new connection, a paper run or another setup may begin: nothing trades, or may still trade unseen."""
    if status.get("worker_reachable") is False:
        return status.get("control_record") == "missing" or status.get("local_stop_recorded") is True
    return status.get("running") is not True


def may_trade(status: dict[str, Any], last: dict[str, Any]) -> bool:
    """Whether real money trades, or may trade while nobody answers. A saved STOP rules it out."""
    if status.get("worker_reachable") is not False:
        return status.get("running") is True
    return status.get("local_stop_recorded") is not True and (
        last.get("running") is True or status.get("recorded_running") is True)


def _paper_of(status, last):
    source = last if status.get("worker_reachable") is False else status
    research = source.get("research") or {}
    return research, research.get("paper") or {}


def _unchecked(status, counted, now):
    """Seconds without a check: what was counted, or more by the time of the last one."""
    at = instant((status.get("last_cycle") or {}).get("at"))
    return max(counted, (now - at).total_seconds() if at else 0)


def loss_trouble(loss: dict[str, Any], now: datetime, sales: str = "") -> Trouble:
    """What the last loss stop holds back; `sales` says what becomes of the sales meanwhile, if that is known."""
    at, until, today = instant(loss.get("at")), instant(loss.get("until")), loss.get("today")
    year = f", {until.astimezone().year}" if until and until.astimezone().year != now.astimezone().year else ""
    text = f"Reached {f'at {clock(at)}' if at.astimezone().date() == now.astimezone().date() else f'on {at.astimezone():%a, %b} {at.astimezone().day}'}." if at else ""
    if loss.get("paused") and until is None:
        text += f" {'After today, buying' if today else 'Buying'} stays off until you clear the pause."
    elif loss.get("paused") and not (today and trading_date(until, "all_day_hours") == trading_date(at, "all_day_hours")):
        text += f" Buying stays off until {until.astimezone():%a, %b} {until.astimezone().day}{year}, {clock(until)}."
    words, line = ("Loss limit reached", "No more buys today") if today else ("Buying is paused", "After the loss limit")
    return Trouble("loss", words, ". ".join(filter(None, (line, sales))), text=text.strip(), bar=("Live, only selling", words))


def _seen(status, current):
    """Whether the last check is one of this day at the market, or of this night."""
    return (at := instant((status.get("last_cycle") or {}).get("at"))) is not None and at >= current.starts_at


def _approved(day: dict[str, Any] | None, end: str) -> datetime | None:
    """When the approval of today's records "starts_at" or "expires_at"."""
    return instant(((day or {}).get("approval") or {}).get(end))


def _due(symbol: str, minutes: int, sale: str, day: dict[str, Any] | None, now: datetime) -> str:
    """The sale that comes after so many minutes, unless the approval may end before."""
    ends = _approved(day, "expires_at")
    return f"The approval may end before {symbol} is sold" if ends and ends <= now + timedelta(minutes=minutes) else sale


def _rule_begins(coverage: dict[str, Any]) -> datetime | None:
    """When the rule can judge for the first time today, where that is a time and not a number of prices."""
    return instant((coverage.get("figures") or {}).get({"later": "buys_from", "warming": "judges_from"}.get(coverage.get("rule_state"))))


def _judges_again(coverage: dict[str, Any], now: datetime) -> datetime | None:
    """When a rule that lacks prices can judge what is held, if that is a time and every price comes."""
    figures = coverage.get("figures") or {}
    if coverage.get("rule_state") not in {"collecting", "warming"} or (judges := instant(figures.get("judges_from"))) is None:
        return None
    at = max(judges, _collected(figures, now) if coverage["rule_state"] == "collecting" else judges)
    return at if at > now else None


def _collected(figures: dict[str, Any], now: datetime) -> datetime:
    """When all prices are there that the rule needs. In whole seconds, or a price of 9:59:59.98 would make 9:59 of 10:00."""
    ready = (instant(figures["first_at"]) or now) + timedelta(minutes=figures["needed"], microseconds=999_999)
    return max(now, ready.replace(microsecond=0))


def _settled_move(coverage: dict[str, Any], current: Stretch) -> tuple[str | None, str] | None:
    """What a rule has decided for today that looks at QQQ only once: the fund that it buys at its hour, or None and why. None before that."""
    gauge = (coverage.get("figures") or {}).get("gauge")
    if not gauge or not gauge["settled"] or coverage["rule_state"] not in {"later", "ready"}:
        return None
    value, buys = gauge["value"], gauge["buys"]
    if fund := next((fund for fund, edge in buys.items() if (value >= edge if fund == "TQQQ" else value <= edge)), None):
        return fund, ""
    few = "only " if abs(value) < max(map(abs, buys.values())) else ""  # Else it wants the fund that the setup leaves out.
    # Rounded toward zero, so that no move looks as if it had been enough.
    return None, f"QQQ moved {few}{math.trunc(round(value * 1e4, 6)) / 100:+.2f}% by {clock(current.starts_at + timedelta(minutes=30))}".replace("-", "\u2212")


def rule_waits(status: dict[str, Any], held: Any, now: datetime, day: dict[str, Any] | None = None) -> tuple[str, str, str]:
    """What the rule of a running session does while it cannot buy, in at most four words, its quiet line, and why.

    All are empty while it can, while the market is closed, and before the first check of the day. `day` knows when the approval ends.
    """
    current, coverage = market_stretch(now, trades_night(status, day))[0], status.get("data_coverage") or {}
    if status.get("running") is not True or current.kind == "closed" or not _seen(status, current):
        return "", "", ""
    state, begins, settled = coverage.get("rule_state"), _rule_begins(coverage), _settled_move(coverage, current)
    why = str(coverage.get("rule_note") or "").replace("10:00", clock(current.starts_at + timedelta(minutes=30)))
    if held == {}:  # The note is older than the sale.
        why = re.sub(r"\S+ will be sold .*", WAITS, why)
    why = re.sub(r"(\S+) will be sold within (\d+) .*", lambda sale: _due(sale[1], int(sale[2]), sale[0], day, now), why)
    if settled and settled[1] and not held:
        state, why = "not_today", f"{settled[1]}. {WAITS}"
    ends = _approved(day, "expires_at")
    if WAITS in why and ends and ends <= next_opening(now):  # For this approval there is no next trading day.
        why = why.replace(WAITS, "It buys nothing before the approval ends")

    later = f"Waiting for {clock(begins)}" if begins and now < begins else "Waiting for more prices"
    if state == "ready" and not held and str(coverage.get("strategy")).startswith("Cash "):
        return "Buying no fund", "The rule is Cash", ""
    if state == "later":
        return ("", "", "") if held else (later, "", why)
    if state == "not_today":
        return "No buying today", why.partition(". ")[0], why
    words = {"collecting": "Collecting prices", "no_prices": "QQQ quote too wide" if "wide" in why else "No QQQ prices",
             "warming": later}.get(state, "")
    return words, "No buying yet" if words else "", why


def _lacking(cycle: dict[str, Any], least: timedelta | None = None) -> dict[str, str]:
    """What is missing, or has been for at least so long, and why: a way to sell a holding, a price of QQQ, a signal of the rule."""
    seen = (cycle.get("order") or {}).get("at") if cycle.get("status") in HELD_BACK else None  # Since then no check has looked at a price.
    return {name: cause for name, (since, cause) in (cycle.get("without") or {}).items() if least is None or instant(seen or cycle["at"]) - instant(since) >= least}


def _pace(cycle, day):
    """What GRANDE does while the approved pace holds its next order back. The engine names the fund only of a sale; a purchase
    may be held back by more."""
    slowed = cycle.get("status") == "RISK_BLOCKED" and re.search(r"(\S+: )ORDER_RATE_LIMIT|^ORDER_RATE_LIMIT$", " ".join(cycle.get("reasons") or ()))
    return f"{'Selling' if slowed[1] else 'Buying'}, {_approved_pace(day)}" if slowed else ""


def _approved_pace(day):
    most = ((day or {}).get("limits") or {}).get("max_orders_per_minute", 1)
    return f"{'one order' if most == 1 else f'{most} orders'} a minute"


def _cannot_sell(cycle, held, causes):
    """No quote that a sale may use, or a due sale that did not go out for another reason than the pace."""
    causes = {cause or "; ".join(map(str, cycle.get("reasons") or ())) for cause in causes}
    unpriced = causes == {"QUOTE_NOT_EXECUTABLE"}
    other = "" if unpriced else worded(sorted(cause for cause in causes if not cause.startswith("The broker")))
    return Trouble("sell", "Cannot sell", f"No usable price for {shares(held)}" if unpriced else f"{shares(held)} held", f"Cannot sell {shares(held)}",
                   f"{f'{_capital(other)}. ' if other else ''}The loss can grow. If this lasts, use the Robinhood app.",
                   ("Live, cannot sell", f"{_funds(held)}{', no price' if unpriced else ' still held'}"))


def _not_judged(status, waits, sale, sells_by, current, now, *, gone):
    """The rule has given no signal for a while, though its fund is held. Later comes the sale. `gone`: QQQ has had no price for as long."""
    words, line, why = waits
    text = f"Nothing is bought meanwhile. {sale and f'{sale}.'}".rstrip()
    if (state := status["data_coverage"]["rule_state"]) != "not_today":
        text = f"{why}. {text}" if state == "warming" else text
        return Trouble("prices", words, "No buying yet", text=text, bar=("Live, no prices", "")) if gone else Trouble(
            "judging", words, "The rule cannot judge yet", text=text, bar=sells_by)
    sale, left = why.partition(". ")[2], re.search(r"within (\d+) minute", why)
    if sale:
        text = f"Nothing is bought meanwhile. {sale}."
    if left and now + timedelta(minutes=int(left[1])) < current.ends_at:
        words = f"Sale within {span(int(left[1]) * 60)}"
    return Trouble("judging", words, line, text=text, bar=sells_by)


def _blind_until(status, day, current, now):
    """When the engine sells each holding because it cannot judge it, where the market and the approval last until then and the rule cannot judge
    the fund before."""
    left, again = (status["last_cycle"].get("outlook") or {}).get("blind_until") or {}, _judges_again(status.get("data_coverage") or {}, now)
    until = min(filter(None, (current.ends_at, _approved(day, "expires_at"))))
    return {symbol: at for symbol, at in ((symbol, instant(at)) for symbol, at in left.items()) if at < (min(until, again) if again and symbol in ETFS else until)}


def _sells_by(status, day, held, managed, current, now):
    """The bar of what the engine sells unless it can judge it again. It names all that is held, and what is sold first unless that is all of it."""
    if not (left := {symbol: at for symbol, at in _blind_until(status, day, current, now).items() if symbol in managed}):
        return None
    at = min(left.values())
    first = {symbol for symbol, soonest in left.items() if soonest == at}
    return f"Live, holds {_funds(held)}", f"Sells {'' if first == held.keys() else f'{_funds(first)} '}by {_coming(at, now)}"


def _live_troubles(status, day, held, unchecked, now):
    """What is wrong while real money trades."""
    cycle, coverage = status.get("last_cycle") or {}, status.get("data_coverage") or {}
    current = market_stretch(now, trades_night(status, day))[0]
    trading, opened = current.kind != "closed", current.starts_at
    unchecked = min(unchecked, (now - opened).total_seconds()) if status.get("phase") == "Running" and trading else 0
    code, reasons, loss = cycle.get("status"), " ".join(map(str, cycle.get("reasons") or ())), (day or {}).get("loss") or {}
    closed, silent, slow = status.get("phase") == "Waiting for market", trading and broker_silent(status, opened), coverage.get("clock_slow") is True
    waiting = status.get("phase") == "Waiting for Robinhood" and trading
    managed = _managed(status, day, held, now)
    # With a slow clock every quote seems to come from the future; then that clock is the trouble, and nothing trades until it is set.
    lacks, lasting = (_lacking(cycle), {} if _begins(day, instant(cycle["at"]) - OUTAGE) else _lacking(cycle, OUTAGE)) if not closed and not slow and _seen(status, current) else ({}, {})
    # Once the records have its end, an order hangs no more, although the last check still waited for it.
    waits_on, order = code == "WAITING_ON_ORDER" and not _settled(cycle, day), night_order(status, day, now)
    recorded = (day or {}).get("night_order") or {}
    sent = instant((recorded or cycle.get("order") or {}).get("at"))  # Of an order that an earlier session sent only the records know when.
    refused, stuck, failed = refused_order(status), {symbol: quantity for symbol, quantity in managed.items() if symbol in lasting}, cycle.get("failed") or {}
    wants_yes = code == "WAITING_FOR_YES" or cycle.get("wants_yes") is True
    if wants_yes:
        yield Trouble("approve", "Robinhood wants your yes", f"Answer in the Robinhood app{f'. Until then {briefly(held)} cannot be sold' if held else ''}",
                      text=f"Until then no other order is sent, not even a sale to limit a loss. {ALONE}", bar=("Live, needs your yes", "In the Robinhood app"))
    elif waits_on and "pending_approval" in reasons:
        yield Trouble("approve", "Order needs your yes", "Say yes in the Robinhood app", text=f"Or cancel it there. Until it ends, no other order is sent, not even a sale. {AGAIN}",
                      bar=("Live, needs your yes", "In the Robinhood app"))
    # GRANDE itself ends a night order after its minute, also while the market is closed for it and no check runs.
    elif waits_on and "NIGHT_ORDER_STAYS_OPEN" in reasons or order and recorded.get("asked") and now - instant(recorded["asked"]) >= OUTAGE and (closed or waits_on and not waiting):
        yield Trouble("cancel", "Night order still open", "Cancel it in the Robinhood app", text="GRANDE asks Robinhood again and again to cancel it. "
                      "Until it ends, no other order is sent, not even a sale of what the night bought.", bar=("Live, order open", f"Since {when(sent, now)}" if sent else ""))
    elif waits_on and not order and not (sent and instant(cycle["at"]) - sent < SENDING):
        yield Trouble("open", "Order still open", "when the market closed. Look in the Robinhood app" if closed else "It holds back all others, even a sale",
                      "An open order holds back all others", f"Look in the Robinhood app. {AGAIN}" if not closed else "",
                      ("Live, order open", f"Since {when(sent, now)}" if sent else ""))
    elif code == "SETTLING" and "ORDER_NOT_LISTED" in reasons and not closed:
        yield Trouble("unlisted", "Last order not listed", "If it is open in the Robinhood app, cancel it there", text="Robinhood took it and does not list it. Until its end is "
                      "known, no other order is sent, not even a sale. GRANDE goes on by itself once the list or your holdings show the end, at the latest an hour after its "
                      "trading day.", bar=("Live, checking an order", f"Sent {when(sent, now)}" if sent else ""))
    yield from _unsold(status, day, held, now)
    if failed.get("count", 0) >= MANY_FAILURES and not closed:
        yield _failing(failed, now)
    if stuck:
        yield _cannot_sell(cycle, stuck, {lasting[symbol] for symbol in stuck})
    if loss.get("today") or loss.get("paused") or "DAILY_LOSS_STOP" in reasons:
        resting, unread = _rest(status, day, held, now), (held or {}).keys() - {item["symbol"] for item in (day or {}).get("held") or ()}
        blocked = (silent or waiting or slow or _begins(day, now) or lacks.keys() & managed.keys() or unchecked >= CHECK_GAP or waits_on or wants_yes
                   or code in {"READ_UNAVAILABLE", "SETTLING", "WAITING_TO_RETRY"}
                   or current.kind == "night" and unread)  # Without its record, nobody knows whether it rests.
        yield loss_trouble(loss if loss.get("today") or loss.get("paused") else {"today": True}, now,
                           "Market closed" if closed else resting[2] if resting else "" if blocked else "It still sells")
    if unchecked >= CHECK_GAP:
        yield Trouble("checks", "No checks", f"for {span(unchecked)}. Nothing is sold meanwhile", f"No checks for {span(unchecked)}",
                      "The loss can grow. If this lasts, use the Robinhood app.", ("Live, no checks", f"Since {when(now - timedelta(seconds=unchecked), now)}"))
    if silent:
        since = max(opened, instant(cycle["unread_since"]))
        lasted = span((now - since).total_seconds())
        yield Trouble("broker", "Robinhood is silent", f"for {lasted}. Nothing is sold meanwhile", f"Robinhood silent for {lasted}",
                      f"{_capital(plainly(reasons))}. {ASKING}" if reasons else ASKING,  # The reason names a night order that may still be open.
                      ("Live, no answer", f"Since {when(since, now)}"))
    elif waiting:
        yield Trouble("waiting", "Waiting for Robinhood", "", text=f"Nothing is sold meanwhile. {ASKING}", bar=("Live, waiting", "For Robinhood"))
    sales = {symbol: _due(symbol, int(limit) - int(blind), f"GRANDE sells after {limit} minutes without {'a signal' if symbol in ETFS else 'them'}", day, now)
             for symbol, blind, limit in re.findall(r"(\S+): (\d+) of (\d+) minutes", reasons)}  # Of what the engine cannot judge.
    under_way, waits = code in ON_ITS_WAY or _pace(cycle, day), rule_waits(status, bool(held), now, day)
    sells_by = _sells_by(status, day, held, managed, current, now) if managed else None
    if "signal" in lasting and ETFS & managed.keys() - stuck.keys() and not under_way and waits[0]:
        yield _not_judged(status, waits, next((sales[fund] for fund in ETFS & sales.keys()), ""), sells_by, current, now, gone="QQQ" in lasting)
    elif held == {} and "QQQ" in lasting and waits[0]:  # Its own key, because nobody has to be called for this.
        yield Trouble("quotes", waits[0], "No buying yet", bar=("Live, no prices", ""))
    if few := {symbol: managed[symbol] for symbol in sales if symbol in managed.keys() - ETFS - lacks.keys()}:
        yield Trouble("judging", "Too few prices", f"for {shares(few)}", f"Too few prices for {shares(few)}",
                      f"Nothing is bought meanwhile. {sales[next(iter(few))]}.", sells_by)
    if slow:
        yield Trouble("clock", "PC clock is slow", "Set it now. Until then nothing trades", bar=("Live, clock is slow", "Nothing trades"))
    if refused:
        yield Trouble("refused", "Order refused", "by Robinhood. GRANDE asks again", "Robinhood refused an order", f"{refused}. If this lasts, open the Robinhood app.",
                      None if closed else ("Live, order refused", "Asks again"))
    if "UNMANAGED_INVENTORY" in reasons:
        yield Trouble("foreign", "Buys nothing", "while a rest of another fund is held", "A rest of another fund blocks buying", bar=("Live, not buying", ""))
    yield from _elsewhere(status, now)
    if not wants_yes:
        yield from _asked(status)


def _unsold(status, day, held, now):
    """The last sale failed, and the market in which GRANDE may sell the fund has closed: only the day sells what the day bought."""
    night, opens = trades_night(status, day), {}
    for item in (day or {}).get("held") or ():
        if item.get("unsold") and item["symbol"] in (held or {}):
            current, coming = market_stretch(now, night and item.get("at_night"))
            if current.kind == "closed":
                opens[item["symbol"]] = coming.starts_at
    if not opens:
        return
    name, opens, ends = _funds(opens), min(opens.values()), _approved(day, "expires_at")
    line, bar = f"It rests until {_coming(opens, now)}", f"Rests until {_coming(opens, now)}"
    if ends and ends <= opens:
        line, bar = f"The approval ends {_coming(ends, now)}, before the next try", f"Approval ends {_coming(ends, now)}"
    yield Trouble("unsold", f"{name} could not be sold", line, text=f"You can sell it in the Robinhood app. {SOLD_BY_HAND}", bar=(f"Live, {name} not sold", bar))


def _asked(status):
    """Robinhood's Trade approvals are on, so GRANDE cannot trade alone. Only the owner may change that."""
    if status.get("approvals_required") is True:
        yield Trouble("approvals", "Robinhood asks you", "about each order", "Robinhood asks you about each order", ALONE)


def _next_try(failed, now):
    """When the next order after a failed one may go out, if that is still to come before the market closes or the night ends."""
    ahead = [at for at in map(instant, (failed.get("again") or {}).values()) if at and now < at < market_stretch(now, True)[0].ends_at]
    return when(min(ahead), now) if ahead else ""


def _failing(failed, now):
    kind, again = why_failed(failed), _next_try(failed, now)
    return Trouble("failing", "Robinhood takes no orders", f"{kind[:1].upper()}{kind[1:]}", "", " ".join(filter(None, (
        f"{failed['count']} orders in a row did not go through.", again and f"The next try is at {again}.",
        ALONE if failed.get("kind") == "approval" else "If this lasts, look at the Robinhood app."))), ("Live, orders fail", again and f"Next try {again}"))


def _silent_troubles(status, last, day, held, stop_requested, seen, now):
    """What is wrong when the worker does not answer."""
    absent, still = status.get("absent") is True, f"{shares(held)} still held" if held else ""
    since = when(seen, now) if seen else ""
    _research, paper = _paper_of(status, last)
    # A worker that was only seen with play money, and that nobody told to stop, leaves no question about real money.
    lost = paper.get("active") is True
    play = lost and not (stop_requested or held or status.get("order_unresolved") or last.get("account") or last.get("broker_context_seen"))
    if status.get("control_record") == "unavailable":
        reason = f"{status['control_error']}." if status.get("control_error") else ""
        yield Trouble("records", "Records unreadable", "Check Robinhood" if absent else "It may still trade. Check Robinhood", text=reason,
                      bar=("Records unreadable", "Check Robinhood") if absent else ("May still trade", "Records unreadable"))
    elif may_trade(status, last) and not absent:
        yield Trouble("silent", "May still trade", _naming(held, f"No answer since {since}" if since else "GRANDE does not answer"),
                      text="Nobody knows what it does now. Look at the Robinhood app. STOP blocks new orders also without an answer.",
                      bar=("May still trade", f"No answer since {since}" if since else "No answer"))
    elif status.get("local_stop_recorded") is True and (stop_requested or not absent) and not play:
        yield Trouble("saved", "STOP not confirmed", "It may still trade", "STOP is not confirmed",
                      "STOP is saved and blocks new orders, but orders that were sent can still fill. Look at the Robinhood app.", ("STOP not confirmed", "Press again"))
    if may_trade(status, last) and absent:  # To resume is what helps, also with an order that has no answer.
        checked = instant((last.get("last_cycle") or {}).get("at")) or instant(next((check["to"] for check in reversed((day or {}).get("checks") or ())), None))
        yield Trouble("interrupted", "Nobody is watching", still or "Live was interrupted", _unmanaged(status, held) or "Live was interrupted",
                      "GRANDE was ended while it traded. Nothing is checked, bought or sold, and open orders stay at Robinhood.",
                      ("Live, interrupted", f"Last check {when(checked, now)}" if checked else "Nobody is watching"))
    yield from _order_left(status, now)
    if held and status.get("local_stop_recorded") is True:
        yield _left(status, held, day)
    if lost:
        yield Trouble("lost", "No contact", "The play money run does not answer", text="It may have ended.", bar=("Play money, no answer", f"Since {since}" if since else "It may have ended"), play=play)


def _elsewhere(status, now):
    """What earlier sessions left in other accounts than that of this one. The light and the bar stay with the account that trades."""
    held, order = _listed(status.get("held") or ()), _order_told(status, now)
    if held or order:
        yield Trouble("elsewhere", "Left in another account", ". ".join(filter(None, (held and f"{shares(held)} still held", order))),
                      text=" ".join(filter(None, ("GRANDE does not manage it there. Press STOP here and approve that account again, or cancel an open order in the Robinhood app.",
                                                  held and SOLD_BY_HAND))))


def _order_left(status, now):
    """An order of an earlier session that has not ended for all GRANDE knows: Robinhood never answered it, or it was still open.
    `order_look` says that the engine still looks after it, and what it finds."""
    unclear, elsewhere, looks = status.get("order_unclear") is True, status.get("order_elsewhere") is True, status.get("order_look")
    if (order := status.get("night_order")) and (elsewhere or not unclear):
        if looks and not (order.get("asked") and now - instant(order["asked"]) >= OUTAGE):
            yield Trouble("looking", "Cancelling the night order", "", text=f"It is the night order to {order['text']}. What it bought before stays held.")
            return
        yield Trouble("night", "An order may still be open", f"Until {_coming(instant(order['until']), now)}. Cancel it in the Robinhood app",
                      text=f"It is the night order to {order['text']}. Until then it can fill, and what the night bought is not sold before its end is known. "
                      "After that Robinhood ends it by itself.")
    elif status.get("order_unresolved") is True:
        words = (UNRESOLVED if unclear else ASKED if looks == "WAITING_FOR_YES" else LOOKING if looks == "SETTLING" else RUN_OUT if status.get("order_over") is True else LEFT_OPEN if status.get("order_open") is True else
                 UNSETTLED)
        yield (Trouble("unsettled", words[0], *IN_ANOTHER) if elsewhere else
               Trouble({UNRESOLVED: "order", ASKED: "asked", LOOKING: "looking", UNSETTLED: "unsettled"}.get(words, "remains"), *words))


def _order_told(status, now):
    """The same in few words, for a line that has more to tell. Empty without such an order."""
    left = next(_order_left(status, now), None)
    return "" if left is None else f"An order may still be open until {_coming(instant(status['night_order']['until']), now)}" if left.key == "night" else left.words


def _unmanaged(status, held):
    """What is held without a session, as far as the records know: an order without a known end may have changed it. Empty without a holding."""
    return held and f"Nobody manages {shares(held)}{ {'buy': ', maybe more', 'sell': ', maybe less'}.get(status.get('order_side'), '')}"


def _left(status, held, day):
    """Something is held, and no session sells it."""
    here = {item["symbol"] for item in (day or {}).get("held") or () if item["cost"] > RESIDUE_USD}
    away = "" if not day or held.keys() <= here else ", partly in another account" if held.keys() & here else ", in another account"
    return Trouble("left", "Nobody is watching", f"{shares(held)} still held{away}. GRANDE does not sell {'it' if len(held) == 1 else 'them'} now", _unmanaged(status, held),
                   f"A new approval {'of that account ' if away else ''}manages it again. {SOLD_BY_HAND}")


def end_trouble(status: dict[str, Any], held: dict[str, float] | None, now: datetime) -> Trouble:
    """Why a session ended without STOP, and what it left: something held, or an order that may still fill."""
    error = _capital(plainly(str(status.get("error") or "")))
    if differs := re.search(r"reports (\S+) (\w+) but GRANDE recorded (\d[\d.e-]*\d|\d)", error):  # No approval helps against that.
        there, symbol, here = float(differs[1]), differs[2], float(differs[3])
        lines, rest = (f"Robinhood has {_count(there)} {symbol}", f"GRANDE recorded {_count(here)}"), error.partition(". ")[2]
        return Trouble("differs", "Holdings differ", ", ".join(lines), text=f"{rest if rest and _count(there) != _count(here) else error}.")
    nobody, order = _unmanaged(status, held), _order_told(status, now)
    if stray := re.search(r"an open order that is not in GRANDE's records \((.+?)\)", error):
        return Trouble("stray", "Ended by another order", ". ".join(filter(None, (f"Not from GRANDE: {stray[1]}", nobody))), "Another order ended trading",
                       "Let it finish or cancel it in the Robinhood app, then approve again. Holdings and open orders stay at Robinhood.")
    words = ("Approved time is over" if error.startswith("The approved time window has ended") else
             "Could not continue" if status.get("phase") == "Recovery blocked" else "Ended by itself")
    if error.startswith(ANOTHER_DEVICE):  # Its own words stand on top, so they are not said a second time.
        words, error = ANOTHER_DEVICE, "Only one device may trade an account. Stop the other one, then approve again"
    return Trouble("ended", words, ". ".join(filter(None, (nobody, order))) or "Nothing is bought or sold now",
                   f"{words}. {nobody}" if held else "" if words != "Ended by itself" else "Trading ended by itself",
                   " ".join(filter(None, (f"{error}." if error else "", "Holdings and open orders stay at Robinhood.", order and order != LOOKING[0] and "You can cancel an open order in its app."))))


def filled_trouble(held: dict[str, float] | None) -> Trouble:
    """An order that was left open has filled after all, and no session looks after what it bought or sold."""
    return Trouble("filled", "Order filled", f"Nobody manages {shares(held)}" if held else "Nothing is held now", text="It was still open when trading ended.")


def find_troubles(status, last, day, held, *, now, stop_failed=False, stop_requested=False, unchecked=0, seen=None):
    """Everything that is wrong now, the worst first."""
    found = []
    if stop_failed:
        play = _paper_of(status, last)[1].get("active") is True and status.get("running") is False and not last.get("account")
        found.append(Trouble("stop", "STOP failed", "Press it again", bar=("STOP failed", "Press again"), play=True) if play else Trouble(
            "stop", "STOP failed", "It may still trade", text="Press STOP again, and stop your orders in the Robinhood app now.", bar=("STOP failed", "Press again")))
    if status.get("worker_reachable") is False:
        found += _silent_troubles(status, last, day, held, stop_requested, seen, now)
        if not found and not idle(status, stop_requested):
            found.append(Trouble("silent", "No contact", "GRANDE does not answer", bar=("May still trade", "No answer")))
    elif status.get("running") is True:
        found += _live_troubles(status, day, held, unchecked, now)
    elif not _ending(status):  # What a session leaves is known when it has ended.
        found += _order_left(status, now)
        if session_end(status):
            found.append(end_trouble(status, held, now))
        elif held:
            found.append(_left(status, held, day))
        if status.get("connected") is True and _paper_of(status, last)[1].get("active") is not True:
            found += _asked(status)
    if status.get("worker_reachable") is not False and outdated_worker(status):
        found.append(Trouble("version", "Older version", "still runs. Stop and exit, then start again", "An older version still runs"))
    return tuple(found)


def _ending(status: dict[str, Any]) -> bool:
    """Whether a session is still coming to its end, after STOP or by itself."""
    return status.get("stopping") is True or status.get("ending_order") is True


def _newer(research, status):
    """Whether the paper run that is over was the last thing that happened, not a live session after it."""
    events, checked = (research.get("desk") or {}).get("team_events") or (), (status.get("last_cycle") or {}).get("at")
    return not checked or bool(events) and str(events[-1].get("at")) > checked


def _paper_runs(research, paper):
    """How far a run of play money is: as the quiet line, which may name its rule, and for the bar."""
    demo, looping, minutes = paper.get("source") == "demo", research.get("loop_demo"), ((research.get("desk") or {}).get("cycle") or 0) // CYCLES_A_MINUTE
    stages = ((research.get("desk") or {}).get("team_status") or {}).values()
    times = [at for at in (instant(point.get("at")) for point in paper.get("equity_history") or ()) if at]
    rule = f"{rule_name(paper['strategy_label'])}, " if paper.get("strategy_label") else ""
    if not times:
        return "Starting", "Starting"
    if demo and rule and not looping:
        days = f"ay {min(DEMO_DAYS, (times[-1] - times[0]).days + 1)} of {DEMO_DAYS}"
        return f"{rule}d{days}", f"D{days}"
    if demo and minutes <= DEMO_MINUTES and not looping:
        return (f"{DEMO_MINUTES - minutes} min left",) * 2
    if demo:
        return ("Until you stop it",) * 2
    if "Unavailable" in stages or paper.get("stale_marks"):
        return ("No prices right now" if "Unavailable" in stages else "Prices are old",) * 2
    return f"{rule}real prices" if rule else "with real prices", "With real prices"


def _paper_situation(research, paper, troubles, held):
    """The play money. A trouble of real money takes the line, so that a demo never hides it."""
    phase, amount = research.get("phase"), dollars(paper.get("equity")) or "Not known"
    key, result = "paper", dollars(paper.get("total_pnl"), signed=True)
    if paper.get("active") is True:
        line = _naming(held, troubles[0].told or troubles[0].words) if troubles else _paper_runs(research, paper)[0]
    elif phase in {"Error", "Disconnected"}:
        key = "paper-error" if phase == "Error" else "paper-lost"
        line = "Stopped by an error, saved until then" if phase == "Error" else "Robinhood disconnected, results saved"
        troubles = (Trouble(key, amount, line), *troubles)
    else:
        key = "paper-over"
        line = f"{'Run over' if phase == 'Demo complete' else 'Stopped'}, {result or 'saved'}"
    return Situation(key, "Play money", amount, line, paper=True, troubles=troubles)


def _used_up(day):
    """Whether the day's limits leave no room for another purchase."""
    used, most = (day or {}).get("used"), (day or {}).get("limits")
    return bool(used and most) and used_up(used["orders"], used["traded"], most["max_orders"], most["max_daily_notional_usd"])


def _begins(day, now):
    """When an approval begins that has not begun yet. Until then nothing is bought or sold, as the owner chose."""
    begins = _approved(day, "starts_at")
    return begins if begins and begins > now else None


def holding_told(status: dict[str, Any], day: dict[str, Any] | None, held: dict[str, float] | None) -> str:
    """What is held, in few words. While the end of an order is not known, nobody can say that it is nothing."""
    left = (status.get("last_cycle") or {}).get("status") in {"SETTLING", "WAITING_FOR_YES"} if status.get("running") is True else status.get("order_unresolved") is True
    unsettled = left or any(order.get("state") in {"open", "unknown", "over"} for order in (day or {}).get("orders") or ())
    return f"{shares(held)} held" if held else "Holdings not known" if held is None else "One order is still open" if unsettled else "Nothing held"


def _live_situation(status, day, held, now, mark, unchecked):
    """Real money at work, and all is well."""
    cycle = status.get("last_cycle") or {}
    code, reasons = cycle.get("status"), " ".join(map(str, cycle.get("reasons") or ()))
    holding = holding_told(status, day, held)
    unsettled = held == {} and holding != "Nothing held"
    if code == "SETTLING":
        return Situation("settling", mark, "Checking the last order", f"{shares(held)} held" if held else "Nothing else is sent meanwhile")
    if status.get("phase") == "Waiting for market" and (hours := market(now, trades_night(status, day)))[0] != "Ready":
        return Situation("closed", mark, hours[0], f"{hours[1]}. {holding}" if held else hours[1])
    if not cycle:
        words, line = ("No check yet", f"for {span(unchecked)}") if unchecked >= FIRST_CHECK else ("Starting", "The first check is running")
        return Situation("starting", mark, words, f"{line}. {holding}" if held else line)
    if code == "READ_UNAVAILABLE" or status.get("phase") == "Waiting for Robinhood":
        return Situation("asking", mark, "Asking again", f"Robinhood did not answer. {holding}" if held or unsettled else "Robinhood did not answer")
    if begins := _begins(day, now):
        return Situation("begins", mark, f"Begins {_coming(begins, now)}", f"Nothing is sold before. {holding}" if held else "Nothing is bought before")
    if code in ON_ITS_WAY and (order := _settled(cycle, day)).get("state") != "ended":
        side = order.get("side")
        line = ("Robinhood does not list it yet" if "positions yet" in reasons else "") if side else "Waiting for the fill" if code == "WAITING_ON_POSITION" else "Not filled yet"
        return Situation("sent", mark, {"buy": "Bought", "sell": "Sold"}.get(side, "Order sent"), ". ".join(filter(None, (line, holding if held or not line else ""))))
    (waits, line, _why), pace, resting = rule_waits(status, held, now, day), _pace(cycle, day), _rest(status, day, held, now)
    lacks = {} if _begins(day, instant(cycle.get("at")) or now) else _lacking(cycle)  # A check before the approval began could sell nothing.
    stuck = " and ".join(sorted(lacks.keys() & _managed(status, day, held, now).keys()))
    note = (f"Cannot sell {stuck} right now" if stuck else
            pace if pace.startswith("Selling") else
            resting[2] if resting else
            f"Order failed. Next try {again}" if code == "WAITING_TO_RETRY" and (again := _next_try(cycle.get("failed") or {}, now)) else
            waits if held and "signal" in lacks else  # It says more of a holding than that nothing more is bought.
            "No more buys today" if _used_up(day) else
            "Not enough settled cash" if "INSUFFICIENT_SETTLED_BUYING_POWER" in reasons and "_CAP" not in reasons else
            "One share costs more than your limit" if "ONE_SHARE_OVER_LIMIT" in reasons else
            pace or "An order was held back" if code == "RISK_BLOCKED" and not (held and reasons == "PORTFOLIO_EXPOSURE_CAP") else  # All that may be bought is held.
            waits or ("Waiting for newer prices" if code == "WAITING_ON_DATA" else ""))
    if not held:
        words, note = (waits, "" if held is None or unsettled else line) if waits and note == waits else ("Watching", note)
        return Situation("watching", mark, words, note or holding)
    paid = {item["symbol"]: item["cost"] for item in (day or {}).get("held", ())
            if item["symbol"] in held and round(item["quantity"], 4) == round(held[item["symbol"]], 4)}
    if paid.keys() != held.keys():
        large, named = briefly(held), shares(held)
        return Situation("holding", mark, large, ". ".join(filter(None, (named if large != named else "", note))) or "held")
    since = next((began for began, end in held_times(day, held) if end is None), None) if len(held) == 1 else None
    return Situation("holding", mark, dollars(sum(paid.values())), f"put into {shares(held)}" + (
        f". {note}" if note else f" at {clock(since)}" if since else ""))


def _live_bar(status, day, held, troubles, now, unchecked):
    """What real trading does, in two lines: the second one is the next time if there is one, else that of the last check."""
    cycle, coverage, (current, coming) = status.get("last_cycle") or {}, status.get("data_coverage") or {}, market_stretch(now, trades_night(status, day))
    icon = "moon" if current.kind == "night" else "sun" if held else "half"
    checked = f"Checked {when(instant(cycle['at']), now)}" if cycle.get("at") else "No check yet"
    closed = status.get("phase") == "Waiting for market" and current.kind == "closed"
    unread = not closed and (cycle.get("status") == "READ_UNAVAILABLE" or status.get("phase") == "Waiting for Robinhood")
    sent = instant((cycle.get("order") or {}).get("at"))
    if cycle.get("status") == "SETTLING":
        return Bar("ring", "Live, checking an order", f"Sent {when(sent, now)}" if sent else checked)
    # A session of the day looks after a night order, too. Whether one is being cancelled nobody knows without an answer.
    if (cycle or closed) and (order := night_order(status, day, now)) and not (unread and order["state"] == "cancelling"):
        return Bar("moon", f"Live, {order['side']}ing {order['symbol']}", f"Order waits until {_coming(instant(order['until']), now)}" if order["state"] == "waiting" else
                   "Order is being cancelled")
    if closed:
        return Bar("clock", "Live, market closed", f"Opens {_coming(coming.starts_at, now)}")
    if not cycle:
        return Bar("ring", "Live, starting", STARTING if unchecked < FIRST_CHECK else checked)
    if begins := _begins(day, now):
        return Bar("clock", "Live, waiting", f"Until {_coming(begins, now)}")
    if cycle.get("status") in ON_ITS_WAY and not _settled(cycle, day):
        side, _space, symbol = str((cycle.get("order") or {}).get("text") or "").partition(",")[0].partition(" ")
        return Bar("ring", f"Live, {side}ing {symbol}" if symbol else "Live, order sent", f"Sent {when(sent, now)}" if sent else checked)
    if unread:
        return Bar("clock", "Live, waiting", "For Robinhood")
    if resting := _rest(status, day, held, now):
        return Bar("moon", f"Live, {resting[0]}", resting[1])
    if calm := next((trouble.bar for trouble in sorted(troubles, key=lambda trouble: trouble.key != "judging") if trouble.bar and trouble.key in CALM), None):
        return Bar(icon, calm[0], calm[1] or checked)
    if held:
        return Bar(icon, "Live, only selling" if _used_up(day) else f"Live, holds {_funds(held)}", checked)
    if _used_up(day):
        return Bar(icon, "Live, no more buys", checked)
    if not (waits := rule_waits(status, held, now, day)[0]):
        return Bar(icon, "Live, watching", checked)
    if waits in OVER:
        return Bar(icon, "Live, not buying", checked)
    if (begins := _rule_begins(coverage)) and now < begins:
        return Bar("clock", "Live, waiting", f"Until {_coming(begins, now)}")
    return Bar(icon, "Live, no prices" if coverage.get("rule_state") == "no_prices" else "Live, collecting prices", checked)


def session_bar(status, last, day, held, troubles, *, now, moment="", begins="", unchecked=0) -> Bar | None:
    """The one place that says what runs, for the bar of the page, the lasting notification and the desktop. None: nothing runs for certain.

    A failed STOP comes first, then one that is on its way, then the worst trouble, and only then what GRANDE does.
    What is about to start needs its STOP too, and so does what nobody has told for a second.
    """
    if status.get("control_record") == "unchecked":
        return Bar("question", "May still trade", "No answer yet") if unchecked >= 1 else None
    research, paper = _paper_of(status, last)
    playing, real = paper.get("active") is True, may_trade(status, last) or _ending(status) or begins == "starting"
    play, worst = (playing or begins == "playing") and not real, next((trouble for trouble in troubles if trouble.bar and trouble.key not in CALM), None)
    if (moment in {"stopping", "closing"} and (real or play) or _ending(status)) and not (worst and worst.key == "stop"):
        return Bar("ring", "Stopping", "Play money" if play else "Ending the night order" if status.get("ending_order") is True else "Orders can still fill", play)
    if worst:
        at = instant((status.get("last_cycle") or {}).get("at"))
        return Bar("question" if worst.key in UNKNOWN - {"stop"} else "triangle", worst.bar[0], worst.bar[1] or (f"Checked {when(at, now)}" if at else "No check yet"), worst.play)
    if status.get("running") is True:
        bar = _live_bar(status, day, held, troubles, now, unchecked)
        return replace(bar, icon="triangle", line2="Records unreadable") if any(trouble.key == "day" for trouble in troubles) else bar
    if moment == "starting":
        return Bar("ring", "Live, starting", STARTING)
    if playing or moment == "playing":
        return Bar("flask", "Play money", _paper_runs(research, paper)[1] if playing else "Starting", True)
    if (stopped := instant(status.get("stopped_at"))) and timedelta(0) <= now - stopped < STOPPED:
        return Bar("square", "Stopped", "An order may be open" if status.get("order_unresolved") is True else
                   f"{shares(held) if len(held) == 1 else _funds(held)} still held" if held else "Nothing held" if held == {} else "Holdings not known")
    return None


def _possible(at, current, ends):
    """The first moment from `at` on at which an order can go out in this stretch, or None if it or the approval ends before."""
    if current.kind == "night":
        return night_order_possible(at, ends) if at < current.ends_at else None
    return at if at < min(filter(None, (current.ends_at, ends))) else None


def _lasts(reasons):
    return bool(LASTING & set(reasons.split("; ")))


def _tried(cycle, troubles, fund):
    """Why the last check did not send the order for this fund that was due, in codes. Empty if it did, or if the next one can."""
    if cycle["status"] == "WAITING_TO_RETRY":
        return "LAST_ORDER_FAILED"
    if cycle["status"] not in {"RISK_BLOCKED"} | UNPLANNED:
        return ""
    if any(trouble.key == "refused" for trouble in troubles):
        return "Order refused"
    causes = (reason.removeprefix(f"{fund}: ") for reason in map(str, cycle["reasons"]) if ": " not in reason or reason.startswith(f"{fund}: "))
    return "; ".join(cause for cause in causes if cause not in BRIEF)


def _barred(cycle, troubles, figures, ends, current, now):
    """Why each fund that the setup allows could not be bought now, although the rule asked for it. A fund without a reason could.

    The last check says it, by the plan and the limits themselves. What it really tried and could not do counts more."""
    gauge, outlook = figures["gauge"] or {}, cycle["outlook"]
    if not (barred := dict(outlook.get("barred") or {})):
        return dict.fromkeys(ETFS & set(figures["trades"]), CHECKS[cycle["status"]])
    if (over := gauge.get("over")) and not barred[over]:
        barred[over] = _tried(cycle, troubles, over)
    quiet, again = current.kind == "night" and night_quiet(now, ends), instant(outlook.get("again_at"))
    # A time that has passed since that check holds nothing back any more.
    gone = BRIEF | (set() if quiet else {"NIGHT_PAUSE"}) | (set() if again and again > now else IN_VAIN)
    barred = {fund: "; ".join(reason for reason in reasons.split("; ") if reason not in gone) for fund, reasons in barred.items()}
    return {fund: reasons if _lasts(reasons) else "NIGHT_PAUSE" for fund, reasons in barred.items()} if quiet else barred


def _latest_sale(status, day, fund, current, now):
    """The latest time at which GRANDE sells this fund whatever QQQ does, or None if that is not known. One that has passed means: with the
    next check."""
    outlook, coverage, opening = status["last_cycle"].get("outlook") or {}, status["data_coverage"], next_opening(now)
    if (latest := instant((outlook.get("held_until") or {}).get(fund))) is None:
        return None
    at_night = any(item.get("at_night") for item in (day or {}).get("held") or () if item["symbol"] == fund)
    # Only what the night bought is also sold at night, and also there only while orders may go out.
    stretch, coming = market_stretch(latest, bool(at_night and trades_night(status, day)))
    if stretch.kind == "closed":
        latest, stretch = coming.starts_at, coming
    if stretch.kind == "night":
        latest = night_order_possible(latest, None) or next_opening(latest)
    if at_night:  # The day keeps nothing of it.
        latest = min(latest, current.starts_at if current.kind == "day" else opening)
    if coverage["figures"]["only_at_close"]:  # Outside its half hour this rule holds nothing, and it says so as soon as it can judge.
        judged = now if coverage["rule_state"] == "later" else _judges_again(coverage, now)
        latest = min(latest, judged if judged and judged < current.ends_at - timedelta(minutes=CLOSING_MINUTES) else
                     opening + timedelta(minutes=coverage["warmup_minutes"]))
    if coverage["rule_state"] == "not_today" and (blind := _blind_until(status, day, current, now).get(fund)):  # No signal comes before.
        latest = min(latest, blind)
    return latest


def _shown(gauge, **sides):
    """The rule's own figures for a screen, with either the values from which it buys or QQQ's price at which it sells."""
    return {**{name: gauge[name] for name in ("unit", "value", "price", "at", "first", "first_at", "range")}, "buys": None, "turn": None, **sides}


def _passed(gauge, fund):
    """Whether QQQ has gone beyond the turn at which the rule sells this fund."""
    turn = (gauge or {"turns": {}})["turns"].get(fund)
    return turn is not None and (gauge["value"] < turn if fund == "TQQQ" else gauge["value"] > turn)


def _first_by_day(at, current, coming, figures, ends):
    """The first moment at which an order can go out from `at` on, also in the day that follows this night: that collects its own prices."""
    if (possible := _possible(at, current, ends)) or current.kind != "night" or coming.kind != "day":
        return possible
    return _possible(coming.starts_at + timedelta(minutes=figures["needed"]), coming, ends)


def _holding(status, day, fund, troubles, waits, gauge, current, now) -> dict[str, Any]:
    """What `watched` says of the fund that is held."""
    cycle, coverage, ends = status["last_cycle"], status["data_coverage"], _approved(day, "expires_at")
    due, latest = (cycle.get("outlook") or {}).get("due"), _latest_sale(status, day, fund, current, now)
    # A check that got as far as a plan says itself what is due.
    if fund in (due or ()) or _passed(gauge, fund) or due is None and latest and latest <= instant(cycle["at"]):
        refused = _capital(worded([_tried(cycle, troubles, fund)]))
        return {"kind": "selling", "why": refused, "line": "" if refused else _capital(_approved_pace(day))}
    found = {"until": _utc(_judges_again(coverage, now)), "line": _pace(cycle, day), "sells_by": _utc(latest)}
    if ends and (latest is None or ends <= latest):
        found |= {"sells_by": None, "ends": _utc(ends)}
    if gauge and not gauge["settled"] and not (latest and latest <= now):  # What is due is sold wherever QQQ stands.
        turn = gauge["turns"].get(fund)
        found["gauge"] = _shown(gauge, turn=turn if gauge["range"] or turn is None else gauge["first"] * (1 + turn))
    if waits[0] and coverage["rule_state"] != "not_today":
        found |= {"why": waits[0], "blind_by": _utc(_blind_until(status, day, current, now).get(fund))}
    return found


def watched(status, day, held, troubles, now) -> dict[str, Any] | None:
    """How far the next purchase or sale is while real money waits, as plain values. `kind` is "collecting" (prices), "time" (the rule waits for
    its hour, perhaps with the one `fund` that it has chosen), "judging" (it can buy), "holding" (it can sell), "selling" (it does, or cannot for
    the reason in `why`) or "blocked" (nothing can be bought, and `why` and the quiet `line` say the reason).

    Of a holding `sells_by` is the latest time of its sale, `blind_by` the one of a sale that only comes if no price does, and `ends` the end
    of an approval that comes before any of them: then nobody sells.

    None while something else is the question: nothing trades, the market is closed, the first order is on its way, the fate of one is unknown,
    what is held rests, or a trouble outweighs it. No value promises a purchase: `until` is the first moment at which one is possible, not one
    at which it comes.
    """
    (current, coming), coverage = market_stretch(now, trades_night(status, day)), status.get("data_coverage") or {}
    cycle = {"outlook": {}} | (status.get("last_cycle") or {})
    if (status.get("running") is not True or current.kind == "closed" or not _seen(status, current) or not (figures := coverage.get("figures"))
            or held is None or _begins(day, instant(cycle["at"])) or cycle["status"] in {"READ_UNAVAILABLE", "SETTLING"}
            or UNWATCHED & (keys := {trouble.key for trouble in troubles}) or ETFS & held.keys() & rests(status, day, now).keys()):
        return None
    fund, state, ends = min(ETFS & held.keys(), default=None), coverage["rule_state"], _approved(day, "expires_at")
    if not fund and ("failing" in keys or cycle["status"] in ON_ITS_WAY or "barred" not in cycle["outlook"] and cycle["status"] not in UNPLANNED):
        return None
    waits, gauge, poll = rule_waits(status, held, now, day), figures["gauge"] if state == "ready" else None, (day or {}).get("poll_seconds")
    unsold = any(item.get("at_night") and item["cost"] > RESIDUE_USD for item in (day or {}).get("held") or ())
    collected = _collected(figures, now) if state == "collecting" else now
    found = {"kind": "holding", "why": "", "line": "", "fund": fund, "since": None, "until": None, "done": None, "needed": None, "gauge": None, "barred": {},
             "sells_by": None, "blind_by": None, "ends": None, "rule": figures["rule"], "trades": figures["trades"], "qqq": figures["qqq"],
             "every": poll and check_pause(poll, current.kind, unsold=unsold)}
    if fund:
        return found | _holding(status, day, fund, troubles, waits, gauge, current, now)

    def blocked(why: str, until: datetime | None = None, barred: dict | None = None, line: str = "") -> dict[str, Any]:
        return found | {"kind": "blocked", "why": _capital(why), "line": line, "until": _utc(until) if until and until > now else None,
                        "barred": {side: worded([reasons]) for side, reasons in (barred or {}).items()}}

    barred = _barred(cycle, troubles, figures, ends, current, now)
    if words := next((trouble.words for trouble in troubles if trouble.key == "loss"), ""):
        loss = (day or {}).get("loss") or {}
        until = instant(loss.get("until"))  # All of its own day is held back, too, however short the pause is.
        return blocked(words, None if until and loss.get("today") and trading_date(until, "all_day_hours") == trading_date(now, "all_day_hours") else until)
    if chosen := (_settled_move(coverage, current) or (None,))[0]:  # The other fund is out for today, whatever else holds it back.
        barred = {chosen: barred.get(chosen, "")}
    if state != "ready" and all(map(_lasts, barred.values())):
        return blocked(worded(sorted(set(barred.values()))), barred=barred)
    if waits[0] in OVER:
        return blocked(waits[0], line=waits[1])
    first_prices = {"since": figures["first_at"], "done": figures["done"], "needed": figures["needed"]} if state == "collecting" else {}
    waiting = found | {"kind": "time", "since": _utc(current.starts_at), "fund": chosen}
    if state in {"collecting", "later", "warming"}:
        begins = instant(figures["buys_from"])
        if begins is None and state == "collecting":
            return found | first_prices | {"kind": "collecting"}  # Whether this rule can still buy today shows its first bar.
        if begins is None or state == "warming" and begins <= now:
            return blocked(waits[0])  # Such as after a hole in the prices. When the next bar is complete, nobody knows.
        if (until := _first_by_day(max(collected, begins), current, coming, figures, ends)) is None:
            closes = (coming if (current.kind, coming.kind) == ("night", "day") else current).ends_at
            return blocked(f"No buy before the {'approval ends' if ends and ends < closes else 'market closes'}")
        if state == "collecting" and begins <= collected and until < current.ends_at:
            return found | first_prices | {"kind": "collecting", "until": _utc(until)}
        return waiting | {"until": _utc(until)}
    if not gauge:
        return blocked(waits[0] or "Waiting for more prices")
    buys = {side: None if barred.get(side) else gauge["buys"].get(side) for side in ("SQQQ", "TQQQ")}
    if not any(buys.values()):
        ending = UNTIL & set(barred.values())
        again = max(now, instant(cycle["outlook"].get("again_at")) or now) if ending else now
        until = _first_by_day(again, current, coming, figures, ends) if ending else None
        if until and until >= current.ends_at:  # That is no pause any more.
            return waiting | {"until": _utc(until)}
        return blocked(worded(sorted(ending or set(barred.values()))), until, barred)
    if buys.get(gauge["over"]) or gauge["settled"]:
        return None  # The rule has just asked for it, so the order is about to go out.
    return found | {"kind": "judging", "barred": {side: worded([reasons]) for side, reasons in barred.items() if reasons}, "gauge": _shown(gauge, buys=buys)}


def held_times(day: dict[str, Any], held: dict[str, float] | None) -> list[tuple[datetime | None, datetime | None]]:
    """The parts of today in which something was held. No beginning: bought on an earlier day. No end: still held."""
    parts, held = [], held or {}
    for symbol in sorted({order["symbol"] for order in day["orders"]} | held.keys()):
        fills = [(datetime.fromisoformat(order["at"]), order["quantity"] * (1 if order["side"] == "buy" else -1))
                 for order in day["orders"] if order["symbol"] == symbol and order["quantity"]]
        amount = held.get(symbol, 0) - sum(quantity for _at, quantity in fills)
        holding, began = round(amount, 4) > 0, None
        for at, quantity in fills:
            amount += quantity
            if holding is not (holds := round(amount, 4) > 0):
                if holding:
                    parts.append((began, at))
                holding, began = holds, at
        if holding:
            parts.append((began, None))
    return parts


def situation(status: dict[str, Any], last: dict[str, Any] | None = None, day: dict[str, Any] | None = None, *, now: datetime,
              moment: str = "", begins: str = "", error: str = "", stop_failed: bool = False, stop_requested: bool = False, unchecked: float = 0,
              seen: datetime | None = None, play: bool = True, also: tuple[Trouble, ...] = (), unread: str = "") -> Situation:
    """Judge a status of the worker, or of the records when it does not answer.

    `last` is its last answer, `day` today's records of a live session (day_records.read_day), `moment` what the window
    is doing ("connecting", "starting", "playing", "stopping", "closing"), `begins` which of "starting" and "playing" a STOP has
    to end, `error` the short phrase of an action that just failed, `unchecked` the seconds counted without a new check, and
    `seen` the time of the last answer. Without `play` the play money has a page of its own and is only named; `also` are
    troubles of the device itself, which matter while real money trades, and `unread` says why `day` is missing.
    """
    last, day = last or {}, day or None
    if status.get("control_record") == "unchecked":
        return Situation("unchecked", "GRANDE Alpha", bar=session_bar(status, last, day, None, (), now=now, unchecked=unchecked))
    held, reachable = holdings(status, last, day), status.get("worker_reachable") is not False
    research, paper = _paper_of(status, last)
    unchecked = _unchecked(status, unchecked, now)
    troubles = find_troubles(status, last, day, held, now=now, stop_failed=stop_failed, stop_requested=stop_requested, unchecked=unchecked, seen=seen)
    if unread and status.get("control_record") != "unavailable":
        troubles += (Trouble("day", "Records unreadable", "Today's orders are not shown", text=f"{_capital(unread)}. Look at the Robinhood app."),)
    if reachable and status.get("running") is True:
        troubles += also
    read = (status if "money" in status else last).get("money") or {}  # Before the first approval only this names the account whose value is shown.
    digits = re.sub(r"\D", "", str(status.get("account_masked") or last.get("account_masked") or (day or {}).get("account") or read.get("account") or ""))[-4:]
    live = status.get("running") is True or not reachable and may_trade(status, last)
    mark = " ".join(filter(None, ("Live", digits))) if live else f"Account {digits}" if digits else "GRANDE Alpha"
    if live and any(trouble.key == "interrupted" for trouble in troubles):
        mark += ", interrupted"
    if live and all(trouble.key == "approvals" for trouble in troubles):  # Not wrong at this moment, so it is only the last quiet line.
        found = _live_situation(status, day, held, now, mark, unchecked)
        if troubles:
            found = replace(found, line=". ".join(filter(None, (found.line, troubles[0].told))), troubles=troubles)
    elif play and not stop_failed and paper and (paper.get("active") is True and reachable or not troubles and _newer(research, status)):
        found = _paper_situation(research, paper, troubles, held)
    elif troubles:
        worst, *others = troubles
        line = worst.line
        if others and worst.key != "stop":
            line = (others[0].told or others[0].words) + (f", and {len(others) - 1} more" if len(others) > 1 else "")
        found = Situation(worst.key, mark, worst.words, _naming(held, line, worst.words), paper=worst.key == "lost", troubles=troubles)
    elif paper.get("active") is True and reachable:
        found = Situation("paper", "Play money", "No real money trades")
    elif research.get("running") is True and reachable:
        found = Situation("research", "Research", "Reading prices", "No orders, no play money")
    elif reachable and status.get("connected") is True:
        found = Situation("connected", mark, "Stopped" if status.get("phase") == "Stopped" else "Connected", "Not trading")
    else:
        found = Situation("ready", mark, *market(now, trades_night(status, day)))
    found = replace(found, left=held != {} or status.get("order_unresolved") is True,
                    bar=session_bar(status, last, day, held, troubles, now=now, moment=moment, begins=begins, unchecked=unchecked),
                    watch=None if moment or stop_requested else watched(status, day, held, troubles, now))
    moment = moment or ("stopping" if _ending(status) else "")
    if moment and not (moment == "closing" and stop_failed):
        ending = "Cancelling the night order" if status.get("ending_order") is True else ""
        words, line = {"connecting": ("Sign in", error or "in your browser"), "stopping": ("Stopping", ending),
                       "starting": ("Starting", "The first check is running"), "playing": ("Starting", "Play money"),
                       "closing": ("Stopping", ending or "then GRANDE closes")}[moment]
        if held:
            line = f"{line}. {shares(held)} held" if line else f"{shares(held)} held"
        return replace(found, key=moment, mark=troubles[0].words if troubles and moment == "connecting" else found.mark, words=words, line=line,
                       troubles=troubles)
    if error and not stop_failed:
        return replace(found, line=f"{error}. {found.line}" if held or troubles else error)
    return found


def play_barred(status: dict[str, Any], last: dict[str, Any]) -> str:
    """Why play money cannot start beside real money; empty when it can."""
    return "Stop real trading first" if status.get("running") is True else "Resume or stop real trading first" if may_trade(status, last) else ""


def play_money(status: dict[str, Any], last: dict[str, Any], *, starting: bool = False) -> Situation:
    """The play money alone, for its own page while the other words are about real money. It says why it cannot start."""
    research, paper, barred = *_paper_of(status, last), play_barred(status, last)
    if starting:
        return Situation("starting", "Play money", "Starting", "No real money", paper=True)
    if status.get("worker_reachable") is False and paper.get("active") is True:
        return Situation("lost", "Play money", "No contact", "GRANDE does not answer", paper=True)
    if paper:
        found = _paper_situation(research, paper, (), None)
        return found if paper.get("active") is True or not barred else replace(found, line=f"{found.line}. {barred}")
    return Situation("none", "", "Play money", barred or "No real money", paper=True)
