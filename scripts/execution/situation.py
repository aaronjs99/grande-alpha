"""The one judge of what is wrong, for the desktop, the phone and its alarms: the situation in a few words, and every trouble
that is true at the same time, the worst first.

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

from grande_alpha.domain.policy import EASTERN, next_opening, session_bounds
from grande_alpha.execution.check_words import why as worded
from grande_alpha.execution.check_words import why_failed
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
from grande_alpha.strategy.mixed_portfolio import ETFS, RESIDUE_USD

CYCLES_A_MINUTE = 2
DEMO_MINUTES = DEMO_CYCLES // CYCLES_A_MINUTE
ASKING = "GRANDE asks again until it answers, your approved time ends or you press STOP."
AGAIN = "If you cancel it, GRANDE sends it again while it is due; to prevent that, press STOP first."
ALONE = "For GRANDE to trade alone: Robinhood app, your agent, Safety Controls, Trade approvals off."
UNSETTLED = ("One order has no answer", "GRANDE looks for it when it runs again", "", "Approve again. It finds out by itself what "
             "became of the order before it sends any other.")
UNRESOLVED = ("One order has no answer", "Look for it in the Robinhood app", "", "GRANDE has looked for it and cannot tell what became of "
              "it. Until this is clear, it sends no other order in that account. Run `session resolve-order` in the command line: it shows "
              "the order that fits, or records that there is none.")
LEFT_OPEN = ("One order was left open", "To cancel it, use the Robinhood app", "", "It may have filled meanwhile. A new approval looks at it "
             "again and sends no other order before it has ended.")
ELSEWHERE = ("in another account", "", "Approve that account again. GRANDE looks for orders only in the account that you approved last, and "
             "sends no other one there before this is clear.")
CHECK_GAP = 420  # Seconds. The slowest rhythm is six minutes.
FIRST_CHECK = 180  # Seconds. The first check of a session may take two and a half minutes.
SENDING = timedelta(minutes=1)  # An order that went out this recently is news, not yet trouble.
ON_ITS_WAY = {"RESPONSE_RECORDED", "WAITING_ON_POSITION", "WAITING_ON_ORDER"}  # A check that sent an order or found the last one unsettled.
HELD_BACK = {"WAITING_ON_ORDER", "SETTLING", "WAITING_FOR_YES"}  # Nothing else is sent, and no check looks at a price.
MANY_FAILURES = 3  # So many orders in a row that Robinhood did not take are no accident.
UNKNOWN = {"stop", "records", "silent", "saved"}  # Nobody knows what GRANDE does now.
UNATTENDED = {"interrupted", "left", "ended", "differs"}  # Nobody watches.
BLIND = {"open", "sell", "broker", "waiting", "checks", "prices", "judging", "clock", "day"}  # It runs, but does not see or cannot act.


@dataclass(frozen=True)
class Trouble:
    key: str
    words: str      # As the one large thing.
    line: str       # Below its own words.
    told: str = ""  # As the quiet line below a worse trouble; empty when the words say it alone.
    text: str = ""  # What it means and what to do, for Details and for an alarm. It goes on after the words and the line.


@dataclass(frozen=True)
class Situation:
    key: str
    mark: str
    words: str = ""
    line: str = ""
    paper: bool = False  # The picture is the print of the play money, not the sky.
    troubles: tuple[Trouble, ...] = ()  # All of them, the worst first.
    left: bool = False  # Something is held or an order has no answer, or it is not known that nothing is.

    @property
    def trouble(self) -> bool:
        return bool(self.troubles)

    @property
    def light(self) -> str:
        """What the troubles do to the light: "unknown" when nobody knows what GRANDE does, "gone" when nobody watches what is
        left, and "veiled" when it waits, as before the first check."""
        keys = {trouble.key for trouble in self.troubles} | ({"checks"} if self.key == "starting" else set())
        return ("unknown" if keys & UNKNOWN else "gone" if keys & (UNATTENDED | {"order", "unsettled", "remains"}) and self.left else "veiled" if keys & BLIND else "")

    @property
    def spoken(self) -> str:
        return f"{self.mark}. {sentence(self.words, self.line)}"


def daylight(light: str, trades: bool, held: Any) -> str:
    """The light of the sky; `light` is what a trouble does to it, `trades` says that a session runs while the market is open."""
    return light or ("none" if not trades else "warm" if held else "point")


def sentence(words: str, line: str) -> str:
    """Both as one text; a line that begins small goes on where the large words end."""
    return "".join((words, "" if not line else " " if line[0].islower() else ". ", line, "."))


def clock(at: datetime) -> str:
    """A time of this computer's day. Not %p: many languages have no word for it."""
    at = at.astimezone()
    return f"{at.hour % 12 or 12}:{at:%M} {'AM' if at.hour < 12 else 'PM'}"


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


def _naming(held: dict[str, float] | None, line: str, words: str = "") -> str:
    """The quiet line, and what is held of which neither it nor the large words speak."""
    said = set(re.findall(r"[\w.,]*\w", re.sub(r"\d+:\d\d [AP]M", "", f"{words} {line}")))  # AM and PM are symbols, too.
    rest = {symbol: quantity for symbol, quantity in (held or {}).items() if not {symbol, _count(quantity)} <= said}
    return f"{line}. {shares(rest)} {'' if rest == held else 'also '}held" if rest else line


def holdings(status: dict[str, Any], last: dict[str, Any], day: dict[str, Any] | None = None) -> dict[str, float] | None:
    """What GRANDE holds by its own records: of the last check while it trades, else of its saved fills. None: it is not known."""
    if (status.get("running") is not True and status.get("held") is not None
            and status.get("control_record") != "unavailable"):
        return {symbol: float(quantity) for quantity, symbol in (text.split() for text in status["held"])}
    recorded = (day or {}).get("held")
    rests = {item["symbol"] for item in recorded or () if item["cost"] <= RESIDUE_USD}  # The engine calls this little nothing.
    known = next((cycle["holdings"] for source in (status, last) if (cycle := source.get("last_cycle") or {}).get("holdings") is not None),
                 None if recorded is None else {item["symbol"]: item["quantity"] for item in recorded})
    held = {symbol: quantity for symbol, quantity in (known or {}).items() if round(quantity, 6) and symbol not in rests}
    # An old "nothing" is no knowledge: a session that does not answer may have bought since.
    return None if known is None or not held and status.get("worker_reachable") is False else held


def _coming(at: datetime, now: datetime) -> str:
    """A time ahead with its day, such as "tomorrow 9:30 AM"."""
    days = (at.astimezone().date() - now.astimezone().date()).days
    return f"{'' if days == 0 else 'tomorrow ' if days == 1 else f'{at.astimezone():%A} '}{clock(at)}"


def market(now: datetime) -> tuple[str, str]:
    """The market as large words and a line, such as "12", "minutes until the market opens"."""
    opens, closes = session_bounds(now, "regular_hours")
    if opens <= now < closes:
        return "Ready", f"Market open until {clock(closes)}"
    opens = next_opening(now)
    minutes = math.ceil((opens - now).total_seconds() / 60)
    if minutes < 60:
        return str(minutes), f"minute{'s' if minutes != 1 else ''} until the market opens"
    return "Market closed", f"Opens {_coming(opens, now)}"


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


def loss_trouble(loss: dict[str, Any], now: datetime, *, closed: bool = False, sells: bool = False) -> Trouble:
    """What the last loss stop holds back; `sells` says that nothing keeps GRANDE from selling."""
    at, until, today = instant(loss.get("at")), instant(loss.get("until")), loss.get("today")
    year = f", {until.astimezone().year}" if until and until.astimezone().year != now.astimezone().year else ""
    text = f"Reached {f'at {clock(at)}' if today else f'on {at.astimezone(EASTERN):%a, %b} {at.astimezone(EASTERN).day}'}." if at else ""
    if loss.get("paused") and until is None:
        text += f" {'After today, buying' if today else 'Buying'} stays off until you clear the pause with `session recovery-ack` in the command line."
    elif loss.get("paused") and not (today and until.astimezone(EASTERN).date() == now.astimezone(EASTERN).date()):
        text += f" Buying stays off until {until.astimezone():%a, %b} {until.astimezone().day}{year}, {clock(until)}."
    sales = ". Market closed" if closed else ", sales still run" if today and sells else ". Sales still run" if sells else ""
    words, line = ("Loss stop reached", "No more buys today") if today else ("Buying is paused", "since the loss stop")
    return Trouble("loss", words, line + sales, text=text.strip())


def _seen_today(status, now):
    """Whether the last check is one of today. The exchange opens and closes within one UTC day."""
    return str((status.get("last_cycle") or {}).get("at"))[:10] == now.astimezone(UTC).isoformat()[:10]


def _approved(day: dict[str, Any] | None, end: str) -> datetime | None:
    """When the approval of today's records "starts_at" or "expires_at"."""
    return instant(((day or {}).get("approval") or {}).get(end))


def _due(symbol: str, minutes: int, sale: str, day: dict[str, Any] | None, now: datetime) -> str:
    """The sale that comes after so many minutes, unless the approval may end before."""
    ends = _approved(day, "expires_at")
    return f"The approval may end before {symbol} is sold" if ends and ends <= now + timedelta(minutes=minutes) else sale


def rule_waits(status: dict[str, Any], held: Any, now: datetime, day: dict[str, Any] | None = None) -> tuple[str, str, str]:
    """What the rule of a running session does while it cannot buy, in at most four words, its quiet line, and why.

    All are empty while it can, while the market is closed, and before the first check of the day. `day` knows when the approval ends.
    """
    (opens, closes), coverage = session_bounds(now, "regular_hours"), status.get("data_coverage") or {}
    if status.get("running") is not True or not opens <= now < closes or not _seen_today(status, now):
        return "", "", ""
    state = coverage.get("rule_state")
    half_hour, why = timedelta(minutes=30), str(coverage.get("rule_note") or "")
    why = why.replace("10:00", clock(opens + half_hour))
    if held == {}:  # The note is older than the sale.
        why = re.sub(r"\S+ will be sold .*", WAITS, why)
    why = re.sub(r"(\S+) will be sold within (\d+) .*", lambda sale: _due(sale[1], int(sale[2]), sale[0], day, now), why)
    ends = _approved(day, "expires_at")
    if WAITS in why and ends and ends <= next_opening(now):  # For this approval there is no next trading day.
        why = why.replace(WAITS, "It buys nothing before the approval ends")

    def until(moment):
        return f"Waiting for {clock(moment)}" if now < moment else "Waiting for more prices"

    if state == "ready" and not held and str(coverage.get("strategy")).startswith("Cash "):
        return "Buying no fund", "The rule is Cash", ""
    if state == "later":
        return ("", "", "") if held else (until(closes - half_hour), "", why)
    if state == "not_today":
        return "No buying today", why.partition(". ")[0], why
    words = {"collecting": "Collecting prices", "no_prices": "QQQ quote too wide" if "wide" in why else "No QQQ prices",
             "warming": until(opens + timedelta(minutes=coverage.get("warmup_minutes") or 0))}.get(state, "")
    return words, "No buying yet" if words else "", why


def _lacking(cycle: dict[str, Any], least: timedelta | None = None) -> dict[str, str]:
    """What is missing, or has been for at least so long, and why: a way to sell a holding, a price of QQQ, a signal of the rule."""
    seen = (cycle.get("order") or {}).get("at") if cycle.get("status") in HELD_BACK else None  # Since then no check has looked at a price.
    return {name: cause for name, (since, cause) in (cycle.get("without") or {}).items() if least is None or instant(seen or cycle["at"]) - instant(since) >= least}


def _pace(cycle, day):
    """What GRANDE does while the approved pace holds its next order back. The engine names the fund only of a sale; a purchase
    may be held back by more."""
    slowed = cycle.get("status") == "RISK_BLOCKED" and re.search(r"(\S+: )ORDER_RATE_LIMIT|^ORDER_RATE_LIMIT$", " ".join(cycle.get("reasons") or ()))
    most = ((day or {}).get("limits") or {}).get("max_orders_per_minute", 1)
    return f"{'Selling' if slowed[1] else 'Buying'}, {'one order' if most == 1 else f'{most} orders'} a minute" if slowed else ""


def _cannot_sell(cycle, held, causes):
    """No quote that a sale may use, or a due sale that did not go out for another reason than the pace."""
    causes = {cause or "; ".join(map(str, cycle.get("reasons") or ())) for cause in causes}
    other = "" if causes == {"QUOTE_NOT_EXECUTABLE"} else worded(sorted(cause for cause in causes if not cause.startswith("The broker")))
    return Trouble("sell", "Cannot sell", f"No usable price for {shares(held)}" if causes == {"QUOTE_NOT_EXECUTABLE"} else f"{shares(held)} held", f"Cannot sell {shares(held)}",
                   f"{f'{other[:1].upper()}{other[1:]}. ' if other else ''}Not even to limit a loss. If this lasts, use the Robinhood app.")


def _not_judged(status, waits, sale, closes, now, *, gone):
    """The rule has given no signal for a while, though its fund is held. Later comes the sale. `gone`: QQQ has had no price for as long."""
    words, line, why = waits
    text = f"Nothing is bought meanwhile. {sale and f'{sale}.'}".rstrip()
    if (state := status["data_coverage"]["rule_state"]) != "not_today":
        return Trouble("prices" if gone else "judging", words, "The rule cannot judge yet", text=f"{why}. {text}" if state == "warming" else text)
    sale, left = why.partition(". ")[2], re.search(r"within (\d+) minute", why)
    if sale:
        text = f"Nothing is bought meanwhile. {sale}."
    if left and now + timedelta(minutes=int(left[1])) < closes:
        words = f"Sale within {span(int(left[1]) * 60)}"
    return Trouble("judging", words, line, text=text)


def _live_troubles(status, day, held, unchecked, now):
    """What is wrong while real money trades."""
    cycle, coverage = status.get("last_cycle") or {}, status.get("data_coverage") or {}
    opens, closes = session_bounds(now, "regular_hours")
    unchecked = min(unchecked, (now - opens).total_seconds()) if status.get("phase") == "Running" and opens <= now < closes else 0
    code, reasons, loss = cycle.get("status"), " ".join(map(str, cycle.get("reasons") or ())), (day or {}).get("loss") or {}
    closed, silent, slow = status.get("phase") == "Waiting for market", broker_silent(status, now), coverage.get("clock_slow") is True
    waiting = status.get("phase") == "Waiting for Robinhood" and opens <= now < closes
    # With a slow clock every quote seems to come from the future; then that clock is the trouble, and nothing trades until it is set.
    lacks, lasting = (_lacking(cycle), {} if _begins(day, instant(cycle["at"]) - OUTAGE) else _lacking(cycle, OUTAGE)) if held and not closed and not slow and _seen_today(status, now) else ({}, {})
    refused, stuck = refused_order(status), {symbol: quantity for symbol, quantity in (held or {}).items() if symbol in lasting}
    failed = cycle.get("failed") or {}
    if code == "WAITING_FOR_YES" or cycle.get("wants_yes") is True:
        yield Trouble("approve", "Robinhood wants your yes", f"Answer in the Robinhood app{f'. Until then {briefly(held)} cannot be sold' if held else ''}",
                      text=f"Until then no other order is sent, not even a sale to limit a loss. {ALONE}")
    elif code == "WAITING_ON_ORDER" and "pending_approval" in reasons:
        yield Trouble("approve", "Order needs your yes", "Approve or cancel it in the Robinhood app", text=f"Until it ends, no other order is sent, not even a sale. {AGAIN}")
    elif code == "WAITING_ON_ORDER" and not _just_sent(cycle):
        yield Trouble("open", "Order still open", "when the market closed. Look in the Robinhood app" if closed else "It holds back all others, even a sale",
                      "An open order holds back all others", f"Look in the Robinhood app. {AGAIN}" if not closed else "")
    if failed.get("count", 0) >= MANY_FAILURES and not closed:
        yield _failing(failed, now)
    if stuck:
        yield _cannot_sell(cycle, stuck, {lasting[symbol] for symbol in stuck})
    if loss.get("today") or loss.get("paused") or "DAILY_LOSS_STOP" in reasons:
        yield loss_trouble(loss if loss.get("today") or loss.get("paused") else {"today": True}, now, closed=closed, sells=not (
            silent or waiting or slow or _begins(day, now) or lacks.keys() & (held or {}).keys() or unchecked >= CHECK_GAP
            or code in {"READ_UNAVAILABLE", "WAITING_TO_RETRY"} | HELD_BACK))
    if unchecked >= CHECK_GAP:
        yield Trouble("checks", "No checks", f"for {span(unchecked)}. Nothing is sold meanwhile", f"No checks for {span(unchecked)}",
                      "Not even to limit a loss. If this lasts, use the Robinhood app.")
    if silent:
        lasted = span((now - max(opens, instant(cycle["unread_since"]))).total_seconds())
        yield Trouble("broker", "Robinhood is silent", f"for {lasted}. Nothing is sold meanwhile", f"Robinhood silent for {lasted}", ASKING)
    elif waiting:
        yield Trouble("waiting", "Waiting for Robinhood", "Nothing is sold meanwhile", text=ASKING)
    sales = {symbol: _due(symbol, int(limit) - int(blind), f"GRANDE sells after {limit} minutes without {'a signal' if symbol in ETFS else 'them'}", day, now)
             for symbol, blind, limit in re.findall(r"(\S+): (\d+) of (\d+) minutes", reasons)}  # Of what the engine cannot judge.
    under_way = code in ON_ITS_WAY or _pace(cycle, day)
    if "signal" in lasting and ETFS & held.keys() - stuck.keys() and not under_way and (waits := rule_waits(status, True, now, day))[0]:
        yield _not_judged(status, waits, next((sales[fund] for fund in ETFS & sales.keys()), ""), closes, now, gone="QQQ" in lasting)
    if few := {symbol: held[symbol] for symbol in sales if symbol in (held or {}).keys() - ETFS - lacks.keys()}:
        yield Trouble("judging", "Too few prices", f"for {shares(few)}", f"Too few prices for {shares(few)}",
                      f"Nothing is bought meanwhile. {sales[next(iter(few))]}.")
    if slow:
        yield Trouble("clock", "PC clock is slow", "Set it now. Until then nothing trades")
    if refused:
        yield Trouble("refused", "Order refused", "by Robinhood. GRANDE asks again", "Robinhood refused an order", f"{refused}. If this lasts, open the Robinhood app.")
    if "UNMANAGED_INVENTORY" in reasons:
        yield Trouble("foreign", "Nothing is bought", "while a rest of another fund is held", "A rest of another fund blocks buying")
    if code != "WAITING_FOR_YES" and cycle.get("wants_yes") is not True:
        yield from _asked(status)


def _asked(status):
    """Robinhood's Trade approvals are on, so GRANDE cannot trade alone. Only the owner may change that."""
    if status.get("approvals_required") is True:
        yield Trouble("approvals", "Robinhood asks you", "about each order", "Robinhood asks you about each order", ALONE)


def _next_try(failed, now):
    """When the next order after a failed one may go out, if that is still to come."""
    ahead = [at for at in map(instant, (failed.get("again") or {}).values()) if at and at > now]
    return clock(min(ahead)) if ahead else ""


def _failing(failed, now):
    kind, again = why_failed(failed), _next_try(failed, now)
    return Trouble("failing", "Robinhood takes no orders", f"{kind[:1].upper()}{kind[1:]}", "", " ".join(filter(None, (
        f"{failed['count']} orders in a row did not go through.", again and f"The next try is at {again}.",
        ALONE if failed.get("kind") == "approval" else "If this lasts, look at the Robinhood app."))))


def _silent_troubles(status, last, day, held, stop_requested, seen):
    """What is wrong when the worker does not answer."""
    absent, still = status.get("absent") is True, f"{shares(held)} still held" if held else ""
    _research, paper = _paper_of(status, last)
    # A worker that was only seen with play money, and that nobody told to stop, leaves no question about real money.
    lost = paper.get("active") is True
    play = lost and not (stop_requested or held or status.get("order_unresolved") or last.get("account") or last.get("broker_context_seen"))
    if status.get("control_record") == "unavailable":
        reason = f"{status['control_error']}." if status.get("control_error") else ""
        yield Trouble("records", "Records unreadable", "Look at your account in the Robinhood app", text=reason) if absent else Trouble(
            "records", "May still trade", "Its records cannot be read", text=f"{reason} Look at the Robinhood app.".strip())
    elif may_trade(status, last) and not absent:
        yield Trouble("silent", "May still trade", f"No answer since {clock(seen)}" if seen else "GRANDE does not answer",
                      text="Nobody knows what it does now. Look at the Robinhood app. STOP blocks new orders also without an answer.")
    elif status.get("local_stop_recorded") is True and (stop_requested or not absent) and not play:
        yield Trouble("saved", "STOP not confirmed", "but saved. Look at the Robinhood app", "STOP is not confirmed", "No new order goes out. Sent orders can still fill.")
    yield from _order_left(status)
    if may_trade(status, last) and absent:
        yield Trouble("interrupted", "Nobody is watching", still or "Live was interrupted",
                      f"Nobody manages {shares(held)}" if held else "Live was interrupted",
                      "GRANDE was ended while it traded. Nothing is checked, bought or sold, and open orders stay at Robinhood.")
    elif held and status.get("local_stop_recorded") is True:
        yield _left(held, day)
    if lost:
        yield Trouble("lost", "No contact", "The play money run may have ended")


def _order_left(status):
    """An order of an earlier session that has not ended for all GRANDE knows: Robinhood never answered it, or it was still open."""
    if status.get("order_unresolved") is True:
        yield (Trouble("unsettled", (LEFT_OPEN if status.get("order_open") is True else UNSETTLED)[0], *ELSEWHERE) if status.get("order_elsewhere") is True else
               Trouble("remains", *LEFT_OPEN) if status.get("order_open") is True else
               Trouble("order", *UNRESOLVED) if status.get("order_unclear") is True else Trouble("unsettled", *UNSETTLED))


def _just_sent(cycle):
    sent, checked = instant((cycle.get("order") or {}).get("at")), instant(cycle.get("at"))
    return bool(sent and checked and checked - sent < SENDING)


def _left(held, day):
    """Something is held, and no session sells it."""
    here = {item["symbol"] for item in (day or {}).get("held") or () if item["cost"] > RESIDUE_USD}
    away = "" if not day or held.keys() <= here else ", partly in another account" if held.keys() & here else ", in another account"
    return Trouble("left", "Nobody is watching", f"{shares(held)} still held{away}", f"Nobody manages {shares(held)}",
                   f"A new approval {'of that account ' if away else ''}manages it again. If you sell it yourself, GRANDE cannot trade that account "
                   "until Robinhood holds the recorded number again.")


def end_trouble(status: dict[str, Any], held: dict[str, float] | None) -> Trouble:
    """Why a session ended without STOP."""
    error = str(status.get("error") or "")
    if differs := re.search(r"reports (\S+) (\w+) but GRANDE recorded (\d[\d.e-]*\d|\d)", error):  # No approval helps against that.
        there, symbol, here = float(differs[1]), differs[2], float(differs[3])
        lines, rest = (f"Robinhood has {_count(there)} {symbol}", f"GRANDE recorded {_count(here)}"), error.partition(". ")[2]
        return Trouble("differs", "Holdings differ", ". ".join(lines), text=f"{rest if rest and _count(there) != _count(here) else error}.")
    words = ("Approved time is over" if error.startswith("The approved time window has ended") else
             "Could not continue" if status.get("phase") == "Recovery blocked" else "Ended by itself")
    return Trouble("ended", words, f"Nobody manages {shares(held)}" if held else "Nothing is bought or sold now",
                   f"{words}. Nobody manages {shares(held)}" if held else "" if words != "Ended by itself" else "Trading ended by itself",
                   " ".join(filter(None, (f"{error}." if error else "", "Holdings and open orders stay at Robinhood."))))


def find_troubles(status, last, day, held, *, now, stop_failed=False, stop_requested=False, unchecked=0, seen=None):
    """Everything that is wrong now, the worst first."""
    found = []
    if stop_failed:
        play = _paper_of(status, last)[1].get("active") is True and status.get("running") is False and not last.get("account")
        found.append(Trouble("stop", "STOP failed", "Press it again" if play else "Stop your orders in the Robinhood app now"))
    if status.get("worker_reachable") is False:
        found += _silent_troubles(status, last, day, held, stop_requested, seen)
        if not found and not idle(status, stop_requested):
            found.append(Trouble("silent", "No contact", "GRANDE does not answer"))
    elif status.get("running") is True:
        found += _live_troubles(status, day, held, unchecked, now)
    else:
        found += _order_left(status)
        if session_end(status):
            found.append(end_trouble(status, held))
        elif held:
            found.append(_left(held, day))
        if status.get("connected") is True and _paper_of(status, last)[1].get("active") is not True:
            found += _asked(status)
    if status.get("worker_reachable") is not False and outdated_worker(status):
        found.append(Trouble("version", "Older version", "still runs. Stop and exit, then start again", "An older version still runs"))
    return tuple(found)


def _newer(research, status):
    """Whether the paper run that is over was the last thing that happened, not a live session after it."""
    events, checked = (research.get("desk") or {}).get("team_events") or (), (status.get("last_cycle") or {}).get("at")
    return not checked or bool(events) and str(events[-1].get("at")) > checked


def _paper_situation(research, paper, troubles, held):
    """The play money. A trouble of real money takes the line, so that a demo never hides it."""
    demo, phase, amount = paper.get("source") == "demo", research.get("phase"), dollars(paper.get("equity")) or "Paper"
    result, active = dollars(paper.get("total_pnl"), signed=True), paper.get("active") is True
    key, name = "paper", "Demo" if demo else "Paper"
    if active:
        minutes = (research.get("desk") or {}).get("cycle") or 0
        minutes //= CYCLES_A_MINUTE
        stages = ((research.get("desk") or {}).get("team_status") or {}).values()
        times = [at for at in (instant(point.get("at")) for point in paper.get("equity_history") or ()) if at]
        rule = f"{rule_name(paper['strategy_label'])}, " if paper.get("strategy_label") else ""
        line = ("Starting" if not times else
                f"{rule}day {min(DEMO_DAYS, (times[-1] - times[0]).days + 1)} of {DEMO_DAYS}"
                if demo and rule and not research.get("loop_demo") else
                f"{minutes} of {DEMO_MINUTES} minutes" if demo and minutes <= DEMO_MINUTES and not research.get("loop_demo") else
                "Repeats until you stop it" if demo else
                "No prices right now" if "Unavailable" in stages else
                "Prices are old" if paper.get("stale_marks") else f"{rule}real prices" if rule else "with real prices")
        if troubles:
            line = _naming(held, troubles[0].told or troubles[0].words)
    elif phase in {"Error", "Disconnected"}:
        key = "paper-error" if phase == "Error" else "paper-lost"
        line = "Stopped by an error, saved until then" if phase == "Error" else "Robinhood disconnected, results saved"
        troubles = (Trouble(key, amount, line), *troubles)
    else:
        key = "paper-over"
        line = f"{'Demo over' if phase == 'Demo complete' else 'Play money stopped'}, {result or 'saved'}"
    return Situation(key, name, amount, line, paper=True, troubles=troubles)


def _used_up(day):
    """Whether the day's limits leave no room for another purchase."""
    used, most = (day or {}).get("used"), (day or {}).get("limits")
    return bool(used and most) and (used["orders"] >= most["max_orders"] or used["traded"] + most["max_order_usd"] > most["max_daily_notional_usd"])


def _begins(day, now):
    """When an approval begins that has not begun yet. Until then nothing is bought or sold, as the owner chose."""
    begins = _approved(day, "starts_at")
    return begins if begins and begins > now else None


def _live_situation(status, day, held, now, mark, unchecked):
    """Real money at work, and all is well."""
    cycle = status.get("last_cycle") or {}
    code, reasons = cycle.get("status"), " ".join(map(str, cycle.get("reasons") or ()))
    unsettled = any(order.get("state") in {"open", "unknown"} for order in (day or {}).get("orders") or ())
    holding = f"{shares(held)} held" if held else "Holdings not known" if held is None else "One order is still open" if unsettled else "Nothing held"
    if code == "SETTLING":
        return Situation("settling", mark, "Checking the last order", f"{shares(held)} held" if held else "Nothing else is sent meanwhile")
    if status.get("phase") == "Waiting for market" and (hours := market(now))[0] != "Ready":
        return Situation("closed", mark, hours[0], f"{hours[1]}. {holding}" if held else hours[1])
    if code == "READ_UNAVAILABLE" or status.get("phase") == "Waiting for Robinhood":
        return Situation("asking", mark, "Asking again", f"Robinhood did not answer. {holding}" if held else "Robinhood did not answer")
    if not cycle:
        words, line = ("No check yet", f"for {span(unchecked)}") if unchecked >= FIRST_CHECK else ("Starting", "The first check is running")
        return Situation("starting", mark, words, f"{line}. {holding}" if held else line)
    if begins := _begins(day, now):
        return Situation("begins", mark, f"Begins {_coming(begins, now)}", f"Nothing is sold before. {holding}" if held else "Nothing is bought before")
    if code in ON_ITS_WAY:
        at, waits = (cycle.get("order") or {}).get("at"), code == "WAITING_ON_POSITION"
        side = next((order["side"] for order in (day or {}).get("orders") or () if order["at"] == at and order["state"] == "filled"), "")
        line = ("Robinhood does not list it yet" if "positions yet" in reasons else "") if side else "Waiting for the fill" if waits else "Not filled yet"
        return Situation("sent", mark, {"buy": "Bought", "sell": "Sold"}.get(side, "Order sent"), ". ".join(filter(None, (line, holding if held or not line else ""))))
    (waits, line, _why), pace = rule_waits(status, held, now), _pace(cycle, day)
    lacks = {} if _begins(day, instant(cycle.get("at")) or now) else _lacking(cycle)  # A check before the approval began could sell nothing.
    stuck = " and ".join(sorted(lacks.keys() & (held or {}).keys()))
    note = (f"Cannot sell {stuck} right now" if stuck else
            pace if pace.startswith("Selling") else
            f"Order failed. Next try {again}" if code == "WAITING_TO_RETRY" and (again := _next_try(cycle.get("failed") or {}, now)) else
            waits if held and "signal" in lacks else  # It says more of a holding than that nothing more is bought.
            "No more buys today" if _used_up(day) else
            "Not enough settled cash" if "INSUFFICIENT_SETTLED_BUYING_POWER" in reasons and "_CAP" not in reasons else
            pace or "An order was held back" if code == "RISK_BLOCKED" else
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
              moment: str = "", error: str = "", stop_failed: bool = False, stop_requested: bool = False, unchecked: float = 0,
              seen: datetime | None = None, play: bool = True, also: tuple[Trouble, ...] = (), unread: str = "") -> Situation:
    """Judge a status of the worker, or of the records when it does not answer.

    `last` is its last answer, `day` today's records of a live session (day_records.read_day), `moment` what the window
    is doing ("connecting", "stopping", "closing"), `error` the short phrase of an action that just failed, `unchecked`
    the seconds counted without a new check, and `seen` the time of the last answer. Without `play` the play money has a page
    of its own and is only named; `also` are troubles of the device itself, which matter while real money trades, and
    `unread` says why `day` is missing.
    """
    last, day = last or {}, day or None
    if status.get("control_record") == "unchecked":
        return Situation("unchecked", "GRANDE Alpha")
    held, reachable = holdings(status, last, day), status.get("worker_reachable") is not False
    research, paper = _paper_of(status, last)
    unchecked = _unchecked(status, unchecked, now)
    troubles = find_troubles(status, last, day, held, now=now, stop_failed=stop_failed, stop_requested=stop_requested, unchecked=unchecked, seen=seen)
    if unread and status.get("control_record") != "unavailable":
        troubles += (Trouble("day", "Records unreadable", "Today's orders are not shown", text=f"{unread[:1].upper()}{unread[1:]}. Look at the Robinhood app."),)
    if reachable and status.get("running") is True:
        troubles += also
    digits = re.sub(r"\D", "", str(status.get("account_masked") or last.get("account_masked") or (day or {}).get("account") or ""))[-4:]
    live = status.get("running") is True or not reachable and may_trade(status, last)
    mark = " ".join(filter(None, ("Live", digits))) if live else f"Account {digits}" if digits and troubles else "GRANDE Alpha"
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
        found = Situation("paper", "Demo" if paper.get("source") == "demo" else "Paper", "No real money trades")
    elif research.get("running") is True and reachable:
        found = Situation("research", "Research", "Reading prices", "No orders, no play money")
    elif reachable and status.get("connected") is True:
        found = Situation("connected", mark, "Stopped" if status.get("phase") == "Stopped" else "Connected", "Not trading")
    else:
        found = Situation("ready", mark, *market(now))
    found = replace(found, left=held != {} or status.get("order_unresolved") is True)
    if moment:
        words, line = {"connecting": ("Sign in", error or "in your browser"), "stopping": ("Stopping", ""),
                       "closing": ("Stopping", "then GRANDE closes")}[moment]
        if held:
            line = f"{line}. {shares(held)} held" if line else f"{shares(held)} held"
        return replace(found, key=moment, mark=troubles[0].words if troubles and moment == "connecting" else found.mark, words=words, line=line,
                       troubles=troubles)
    if error and not stop_failed:
        return replace(found, line=f"{error}. {found.line}" if held or troubles else error)
    return found
