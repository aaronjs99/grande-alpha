"""What a rule would have done on the days that GRANDE recorded, and what GRANDE did today: the answers for the page Strategy of phone and desktop.

Everything here only reads, and nothing reaches a running session. While one runs, its saved setup and its records count, and nothing that a page
sends beside them, so that a page cannot show other limits than those that hold. Before that the setup on the screen counts, as it would be saved.
"""

from __future__ import annotations

import math
import random
import sqlite3
from collections.abc import Callable
from contextlib import suppress
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from grande_alpha.domain.clock import utc_now
from grande_alpha.domain.policy import EASTERN, next_opening, session_bounds, trading_date, trading_day_began
from grande_alpha.strategy import choices, past_years, preview
from grande_alpha.strategy.base import MIN_SAMPLES, MIN_SPAN
from grande_alpha.strategy.intraday import CLOSING_MINUTES
from grande_alpha.strategy.mixed_portfolio import ETFS, AllocationPolicy
from grande_alpha.strategy.registry import StrategyProfile, parse_strategy, strategy_profile
from grande_alpha.strategy.stream import QuoteStream, previous_close

from .candidate_profile import candidate_strategy, check_live_rule, night_works, policy_of
from .day_records import filled_orders, open_records, used_between
from .equity_ledger import used_up
from .situation import clock

MAX_DAYS = 5
MAX_POSITIONS = 7
MAX_MARKS = 200
EXAMPLE = "example"  # A made-up day, for as long as none is recorded.
BEFORE = 450  # Seconds before a close: the last bar, and the prices that it may still repeat.
NOT_CHOSEN = "TQQQ and SQQQ are not in your setup"
TOO_WILD = "QQQ swung more than your setup allows"
Rows = list[tuple[datetime, float, float]]


def _today() -> date:
    """The trading day, whose limits and orders count together: from 8 PM New York time on it is the next one."""
    return trading_date(utc_now(), "all_day_hours")


def _noon(day: date) -> datetime:
    return datetime.combine(day, time(12), tzinfo=EASTERN)


def _told(key: str, day: date, last: datetime) -> dict[str, Any]:
    """`opened` is in milliseconds since 1970, as a page counts; every other time is in seconds from the opening. `now` is until when the
    prices are known: to the second today, and to the minute on a day that is over."""
    today = _today()
    opened, closed = session_bounds(_noon(day), "regular_hours")
    short, name = ("", "Made-up day") if key == EXAMPLE else ("Today",) * 2 if day == today else (f"{day:%a}", f"{day:%A, %B} {day.day}")
    return {"id": key, "short": short, "name": name, "opened": round(opened.timestamp() * 1000), "seconds": round((closed - opened).total_seconds()),
            "now": math.ceil((last - opened).total_seconds()) if key != EXAMPLE and day == today else math.ceil((last - opened).total_seconds() / 60) * 60}


def _rows(db: sqlite3.Connection, since: datetime, until: datetime) -> Rows:
    rows = [(datetime.fromisoformat(at), mid, spread) for at, mid, spread in db.execute(
        "SELECT quote_at,mid,spread_bps FROM quote_samples WHERE symbol='QQQ' AND quote_at>=? AND quote_at<? ORDER BY quote_at",
        (since.astimezone(UTC).isoformat(), until.astimezone(UTC).isoformat()))]
    if not all(at.utcoffset() is not None and 0 < mid < math.inf and 0 <= spread < math.inf for at, mid, spread in rows):
        raise ValueError("Damaged prices")
    return rows


def recorded_days(directory: Path, running: bool = False) -> list[dict[str, Any]]:
    """Up to five days with at least half an hour of QQQ prices, the newest first. While a session is `running`, today is one of them also without."""
    today, found = _today(), []
    with suppress(sqlite3.Error), open_records(directory, "market_v1.db") as db:  # Nothing was recorded yet.
        for back in range(10):  # Prices are kept for a week.
            opened, closed = session_bounds(_noon(today - timedelta(days=back)), "regular_hours")
            first, last, count = db.execute(
                "SELECT MIN(quote_at),MAX(quote_at),COUNT(*) FROM quote_samples WHERE symbol='QQQ' AND quote_at>=? AND quote_at<? AND spread_bps<=?",
                (opened.astimezone(UTC).isoformat(), closed.astimezone(UTC).isoformat(), AllocationPolicy().max_spread_bps)).fetchone()
            with suppress(TypeError, ValueError):  # A damaged time takes away its own day, not the others.
                if count >= MIN_SAMPLES and (last := datetime.fromisoformat(last)) - datetime.fromisoformat(first) >= MIN_SPAN and len(found) < MAX_DAYS:
                    found.append(_told(opened.date().isoformat(), opened.date(), last))
    opened, closed = session_bounds(_noon(today), "regular_hours")
    if running and opened < closed and today.isoformat() not in [day["id"] for day in found]:
        found.insert(0, _told(today.isoformat(), today, opened))
    return found[:MAX_DAYS]


def _walk(seed: int, day: date, start: float, swing: float, *, returns: bool) -> Rows:
    """A price every five seconds of a day. With `returns` it ends where it began, so that the day has no trend."""
    chance, (opened, closed) = random.Random(seed), session_bounds(_noon(day), "regular_hours")
    steps, at, count = [], 0.0, int((closed - opened).total_seconds()) // 5
    for _ in range(count):
        at += chance.gauss(0, swing / math.sqrt(count))
        steps.append(at)
    return [(opened + timedelta(seconds=i * 5 + 2, milliseconds=chance.randrange(900)), start * math.exp(value - steps[-1] * i / count * returns),
             .4 + chance.random() * .5) for i, value in enumerate(steps)]


def example_day() -> tuple[date, Rows, Rows]:
    """The day, its prices and those of the last minutes before it. It was picked so that no rule gains on it, and a check keeps it so."""
    day = date(2026, 12, 28)
    rows = _walk(4, day, 609.5, .0052, returns=True)
    return day, rows, [(at, mid * rows[0][1] / 612, spread) for at, mid, spread in _walk(1, date(2026, 12, 24), 612.0, .009, returns=False)[-30:]]


def _read(directory: Path, key: str, running: bool) -> tuple[date, Rows, Rows]:
    """The day, its prices and those of the last minutes before it. Only today may have none yet, while a session is `running`."""
    if key == EXAMPLE:
        return example_day()
    try:
        day = date.fromisoformat(key)
        opened, closed = session_bounds(_noon(day), "regular_hours")
        before = previous_close(opened)
    except (OverflowError, TypeError, ValueError):
        raise ValueError("GRANDE has no prices of this day") from None
    rows, last = [], []
    try:
        with suppress(sqlite3.Error), open_records(directory, "market_v1.db") as db:
            rows = _rows(db, opened, closed)
            with suppress(TypeError, ValueError):  # Only Morning move needs the day before, and says so when it is missing.
                last = _rows(db, before - timedelta(seconds=BEFORE), before)
    except (TypeError, ValueError):
        raise ValueError("The prices of this day cannot be read") from None
    if not rows and not (running and day == _today() and opened < closed):
        raise ValueError("GRANDE has no prices of this day")
    return day, rows, last


def stops_after(marks: list[preview.Mark], limits: dict[str, Any], most: float | None, used: tuple[int, float] = (0, 0.0)) -> int | None:
    """After how many purchases of this day the limits may stop the next one, or None when they stop none. `most` is what the rule puts into a
    fund at most. While nobody knows that, only what the night has used up is told. `used` are the orders and dollars that it took.

    As a session counts: purchases and sales both use up the traded amount and the orders, and only purchases are refused. A purchase often
    ends below the largest amount, because its last order is refused once the fund has risen. Then more of them fit in than this says, never
    fewer. That it is settled money is not checked.
    """
    (orders, traded), bought, held, least = used, 0, 0.0, limits["max_order_usd"]
    for mark in marks:
        if mark.buys:
            if used_up(orders, traded, limits["max_orders"], limits["max_daily_notional_usd"]):
                return bought
            if most is None:
                return None
            held = min(limits["max_exposure_usd"], most, limits["max_daily_notional_usd"] - traded, (limits["max_orders"] - orders) * least)
            bought += 1
        traded, orders = traded + held, orders + math.ceil(held / least - 1e-9)
    return None


def new_start(directory: Path, policy: AllocationPolicy) -> tuple[datetime, list[preview.Check] | None]:
    """When a session that is started now sees the first prices of a day, and those that it finds here, or None when they cannot be read."""
    now, rows = utc_now(), []
    opened, closed = session_bounds(now, "regular_hours")
    begins = now if opened <= now < closed else next_opening(now)
    opened, before = session_bounds(begins, "regular_hours")[0], previous_close(begins)
    try:
        with suppress(sqlite3.Error), open_records(directory, "market_v1.db") as db:  # Nothing was recorded yet.
            rows = _rows(db, before - timedelta(seconds=BEFORE), before) + _rows(db, opened, begins)
    except (TypeError, ValueError):
        return begins, None
    return begins, preview.prepare(rows, policy)


def _too_late(profile: StrategyProfile, begins: datetime, checks: list[preview.Check] | None) -> bool:
    """Whether a session that begins then buys nothing on that day. The rule itself says so, after these prices."""
    if checks is None:
        return False  # Nobody knows, so nothing is promised.
    stream, price = QuoteStream(profile), 1.0
    for check in checks:
        if check.price:
            price = check.price
            stream.observe(check.at, price, check.priced)
    for bar in range(3):  # A rule judges when a bar is complete.
        stream.observe(begins + bar * stream.step, price)
    return stream.signal is None or bool(stream.rule.waits)


def costs(profile: StrategyProfile, start: tuple[datetime, list[preview.Check] | None], symbols: list[str], night: bool, wanted: bool) -> list[str]:
    """What this choice costs, each sentence only when it is true. `start` is a new session's, `night` says whether the setup trades at night
    now, and `wanted` whether its owner chose that: a rule for the day alone switches the night off without a choice of his."""
    found, misses, works = [], choices.CHOICES[profile.name].misses, night_works(symbols, profile)
    if night and not (works and wanted):
        found.append("Turns off night trading." if works or profile.name == "cash" else "Day only. Turns off night trading.")
    elif works and wanted and not night:
        found.append("Turns on night trading.")
    if misses is not None:
        begins = start[0]
        latest = session_bounds(begins, "regular_hours")[0] + timedelta(minutes=misses)
        if _too_late(profile, *start):
            coming = next_opening(begins)
            tomorrow = coming.date() == utc_now().astimezone(EASTERN).date() + timedelta(days=1)
            found.append(f"Buys from {'tomorrow' if tomorrow else f'{coming:%A}'}.")
        elif begins <= latest:
            found.append(f"Start before {clock(latest)}.")
    return found


def _done(directory: Path, prices: list[list[float]], opened: datetime, closed: datetime) -> dict[str, Any]:
    """What GRANDE bought and sold on this trading day, from the records that Activity shows, beside the price of QQQ at that time.

    `marks` belong to the picture: what was done until the close, and before it the last purchase of whatever was held at the opening. `others`
    are the other orders of the night before and of the evening after, which `night` counts in words.
    """
    began = trading_day_began(opened)

    def told(order: dict[str, Any], *, held: bool) -> dict[str, Any]:
        sent = datetime.fromisoformat(order["at"])
        at, since = round((sent - opened).total_seconds()), "from the night" if sent >= began else f"since {sent.astimezone(EASTERN):%A}"
        return {"at": at, "price": min(prices, key=lambda point: abs(point[0] - at))[1] if prices else None, "buys": order["side"] == "buy",
                "fund": order["symbol"], "why": f"${order['dollars']:,.2f}{f', held {since}' if held and at < 0 else ''}"}

    shown = [order for order in filled_orders(directory, opened, closed) if order["symbol"] in ETFS]
    outside = [order for order in filled_orders(directory, began, began + timedelta(days=1)) if order["symbol"] in ETFS
               and began <= (sent := datetime.fromisoformat(order["at"])) and not opened <= sent < closed]
    sides = [(sum(order["side"] == side for order in outside), noun) for side, noun in (("buy", "buy"), ("sell", "sale"))]
    counted = " and ".join(f"{number} {noun}{'' if number == 1 else 's'}" for number, noun in sides if number)
    return {"marks": [told(order, held=True) for order in shown], "night": f"{counted} at night" if counted else "",
            "others": [told(order, held=False) for order in outside if order["at"] not in {order["at"] for order in shown}]}


def _limit(stops: int | None, shared: bool) -> str:
    """The line below a picture in which the limits may stop a purchase. `shared`: the night takes from them too, and nobody knows how much."""
    if stops is None:
        return ""
    if not stops:
        return "The night used up your limits."
    return f"Limits may stop after {stops} buy{'' if stops == 1 else 's'}{', sooner after night trades' if shared else ''}."


def _amounts(scope: dict[str, Any]) -> dict[str, Any] | None:
    """The limits that stop purchases, as long as they are complete and do not contradict each other."""
    limits = {key: scope.get(key) for key in ("max_order_usd", "max_exposure_usd", "max_daily_notional_usd", "max_orders")}
    whole = all(type(value) in (int, float) and value > 0 for value in limits.values())
    return limits if whole and limits["max_order_usd"] <= min(limits["max_exposure_usd"], limits["max_daily_notional_usd"]) else None


def account_value(money: dict[str, Any] | None, scope: dict[str, Any]) -> float | None:
    """The last known value of the account of these limits."""
    account = scope.get("account_number")
    return (money or {}).get("value") if account and (money or {}).get("account") == account else None


def look(directory: Path, name: str, day: str, mode: str, positions: list[list[float]], *, document: dict[str, Any], form: dict[str, Any] | None = None,
         value: float | None = None, running: bool = False, night: bool | None = None, prices: bool = False, rule: dict | None = None,
         going: Callable[[], bool] = lambda: True) -> dict[str, Any]:
    """The moments of a rule on one day, for each position of its sliders.

    `document` is the saved setup, or the one that a form begins with, and `running` whether a session uses it. `form` is that setup with what
    its owner has changed on the screen, `night` whether he wants the night there, and `value` the last known value of the account. In Practice
    (`paper`) none of them plays a part. `rule` may be a whole rule whose other settings are kept, such as one from a file. `going` is asked
    between two positions whether anyone still waits.
    """
    if mode not in ("f", "paper") or not isinstance(positions, list) or not 1 <= len(positions) <= MAX_POSITIONS:
        raise ValueError(f"Ask for 1 to {MAX_POSITIONS} positions of a rule")
    # The sliders show their numbers for the confidence that is saved, also in Practice, where there is none that buys.
    begins, confidence, policy, saved, terms = strategy_profile(name), policy_of(document).min_regime_confidence, AllocationPolicy(), None, preview.PRACTICE
    if mode == "f":
        check_live_rule(begins)
        with suppress(KeyError, TypeError, ValueError):  # An outdated rule has to be chosen again.
            saved = candidate_strategy(document)
        scope, policy = (form or document)["scope"], policy_of(form or document)
        symbols = scope.get("allowed_symbols") or []
        # As long as nothing is chosen, nothing is ruled out.
        terms = preview.Terms(policy.min_regime_confidence, ETFS & set(symbols) if symbols else ETFS)
        begins = saved if saved and saved.name == name else begins
    if rule is not None:
        begins = parse_strategy(rule)
        if begins.name != name:
            raise ValueError("This is another rule")
        if mode == "f":
            check_live_rule(begins)
    chosen = [choices.chosen(begins, values, confidence) for values in positions]
    date_shown, rows, before = _read(directory, day, running)
    opened, closed = session_bounds(_noon(date_shown), "regular_hours")
    checks, last = preview.prepare(rows, policy), preview.prepare(before, policy)
    minutes = {round((check.at - opened).total_seconds()) // 60: check.price for check in checks if check.good}
    today = day != EXAMPLE and date_shown == _today()
    first = next((check for check in checks if check.good), None)
    if first is None and not (running and today):
        raise ValueError("GRANDE has no prices of this day")
    told = _told(day, date_shown, rows[-1][0] if rows else opened)
    points = [[minute * 60 + 60, round(price, 2)] for minute, price in minutes.items()]
    if first:
        points[-1][0] = min(points[-1][0], told["now"])  # The minute that is not over ends now.
        points.insert(0, [round((first.at - opened).total_seconds()) // 60 * 60, round(first.price, 2)])
    limits, most, used, shared, start, answer = None, None, (0, 0.0), False, None, []
    if mode == "f":
        # Before anything is saved, a choice changes only the form.
        nights, limits = document["scope"].get("night") is True, _amounts(scope)
        wanted = nights if night is None else night
        nights = nights if _amounts(document["scope"]) else wanted
        # Stocks share the limits, and nobody knows how much of them they would take.
        most = policy.fund_fraction * value if value and set(symbols) <= ETFS | {"QQQ"} else None
        used = used_between(directory, trading_day_began(opened), opened) if today else used
        shared = not today and wanted and night_works(symbols, begins)
        start = new_start(directory, policy) if choices.CHOICES[name].misses is not None else None
    for index, (values, profile) in enumerate(zip(positions, chosen, strict=True)):
        if index and not going():
            return {"dropped": True}
        if real := running and today and mode == "f" and profile == saved:
            found = {"profile": profile.as_dict(), "first": 0, "closing": None, "waits": "", "later": "", "stops": None, "limit": "", "from": "",
                     "real": real, "error": "", "near": None, "lines": [], "curves": []} | _done(directory, points, opened, closed)
        else:
            found = _position(profile, checks, last, opened, closed, confidence, terms)
            marks = found.pop("found")
            stops = stops_after(marks, limits, most, used) if limits else None
            found |= {"stops": stops, "limit": _limit(stops, shared)}
        answer.append({"values": values} | found | {"cost": costs(profile, start, symbols, nights, wanted) if mode == "f" else [],
                                                    "past": past_years.past(profile, terms.funds, policy)})
    return {"day": told, "prices": points if prices else None, "positions": answer}


def _position(profile: StrategyProfile, checks: list[preview.Check], before: list[preview.Check], opened: datetime, closed: datetime,
              confidence: float, terms: preview.Terms) -> dict[str, Any]:
    """`confidence` is the one for which the sliders show their numbers. `found` are all moments, also those that are too many to draw."""
    stream = QuoteStream(profile)
    found = preview.moments(stream, checks, terms, before)
    sketch = preview.Sketch(profile, lambda at: round((at - opened).total_seconds()), terms.confidence)
    waits = ("Cash buys nothing" if profile.name == "cash" else NOT_CHOSEN if not terms.funds else "" if found.marks
             else stream.rule.waits or (TOO_WILD if found.wild else ""))
    later, many = getattr(stream.rule, "later", None), len(found.marks) > MAX_MARKS
    # Near the close the first bar of the last half hour has to be complete.
    closing = None if later is None or waits else round((closed - opened).total_seconds()) - CLOSING_MINUTES * 60 + profile.interval_seconds
    return {"profile": profile.as_dict(), "first": sketch.second(found.first) if found.first and not waits else None, "closing": closing, "waits": waits,
            "later": "" if found.marks else later or "", "found": found.marks,
            "from": choices.buys_from(profile, terms.confidence, confidence), "real": False, "error": "Too many to show" if many else "", "night": "", "others": [],
            "marks": [] if many else [sketch.mark(mark) for mark in found.marks],
            "near": sketch.mark(found.nearest, largest=True) if found.nearest and found.first and not found.marks and not waits else None,
            "lines": sketch.lines(found), "curves": sketch.curves(found)}
