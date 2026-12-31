"""What the phone is told: the session bar in every state, every trouble as a card, the night, and the orders of earlier days."""

from __future__ import annotations

import contextlib
import json
import re
import sqlite3
import uuid
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from grande_alpha.data.live_data import LiveDataService
from grande_alpha.execution import day_records
from grande_alpha.execution.check_words import why
from grande_alpha.execution.equity_execution import EquityOrderIntent
from grande_alpha.execution.equity_ledger import EquityLedger
from grande_alpha.execution.session_worker import SessionWorker
from grande_alpha.execution.situation import (
    clock,
    instant,
    loss_trouble,
    meters,
    money,
    night_order,
    rests,
    share_prices,
    situation,
)
from grande_alpha.execution.worker_control import WorkerControlStore
from grande_alpha.interfaces.phone import ALARMS, PhoneApp
from grande_alpha.interfaces.phone_view import draw, for_phone, view
from grande_alpha.persistence.store import AuditStore

from .common import record_order, require
from .desk import (
    AWAY,
    DAY,
    HELD,
    LAST,
    LEFT,
    NEXT_DAY,
    NOW,
    PAPER_SILENT,
    READY,
    RULE,
    SPENT,
    STOPPED,
    failed,
    lacks,
    live,
    paper,
)
from .night import ACCOUNT, _at, _NightDesk, _ticket
from .phone import _Shell, ask_day

NOON, NIGHT, WEEKEND = NOW, _at("12-28 22:00"), _at("12-26 12:00")  # Monday 12:50 PM and 10 PM, and the Saturday before.
TWO = {"TQQQ": 1.5, "SQQQ": 2.0}
NOTHING = {"orders": [], "more": False}
STRAY = "Robinhood lists an open order that is not in GRANDE's records (TQQQ buy). Let it finish or cancel it in the Robinhood app, then start again"
NEARLY = {"used": {"orders": 8, "traded": 360}, "limits": {"max_orders": 10, "max_order_usd": 50, "max_daily_notional_usd": 400}}


def _day(*held, night=False, unsold=False, **more) -> dict:
    """The records of a day: symbols that are held, with a star when a night order bought them."""
    return {"account": None, "held": [{"symbol": item.strip("*"), "quantity": (TWO | HELD)[item.strip("*")], "cost": 20.0, "at_night": item.endswith("*"), "unsold": unsold} for item in held],
            "orders": [], "loss": None, "approval": {"starts_at": None, "expires_at": None, "night": night}, "night_order": None, **more}


def _at_night(now=NIGHT, code="NO_TICKET", *reasons, held=None, phase="Running", **more) -> dict:
    """The status of a session with the night, whose last check is of this moment."""
    return live(code, *reasons, held=held, phase=phase, at=now.isoformat(), **more) | {"market": {"night": True}}


def _waiting(asked=False) -> dict:
    """An order of 9:59:30 PM; at 10 PM half of its minute is over."""
    return {"side": "buy", "symbol": "SQQQ", "shares": 4.0, "price": 20.01, "at": _at("12-28 21:59:30").isoformat(), "asked": _at("12-28 21:59:55").isoformat() if asked else None,
            "waits_until": _at("12-28 22:00:30").isoformat(), "until": _at("12-29 20:00").isoformat()}


def _listed(state) -> dict:
    """The same order in the list of the day."""
    return {name: _waiting()[name] for name in ("at", "side", "symbol")} | {"quantity": 4.0, "state": state}


def _sent(side) -> dict:
    """An order of 12:49 PM that has filled."""
    return {"at": _at("12-28 12:49").isoformat(), "side": side, "symbol": "TQQQ", "quantity": .3282, "state": "filled"}


def _told(status, known, now) -> dict:
    """What the page gets, after making sure that the desktop's window gets the same bar."""
    known, day = dict(known), known.get("day")
    moment, failed = known.pop("moment", ""), known.pop("stop_failed", False)
    records = {name: known[name] for name in ("last", "day", "seen", "unchecked", "stop_requested") if name in known}
    judged = situation(status, now=now, moment=moment, stop_failed=failed, **records)
    if moment or failed:  # The page itself knows that STOP is on its way or failed, and says so in the words of these lines.
        return {"bar": judged.bar and asdict(judged.bar), "light": judged.light, "troubles": [asdict(trouble) for trouble in judged.troubles]}
    empty = {**day_records.blank_day(), "unread": None if day else known.get("unread")}
    told = view(status, known.get("last") or {}, json.loads(json.dumps(empty | (day or {}))), known.get("device") or {}, now=now, stopped=known.get("stop_requested", False),
                seen=known.get("seen"), unchecked=known.get("unchecked", 0))["told"]
    require(told["bar"] == (judged.bar and asdict(judged.bar)) or "unread" in known, f"The phone says {told['bar']}, the desktop {judged.bar}")
    return told


def _said(line: str, now: datetime) -> str:
    """The expected words; a time in braces, as of New York, becomes that of this computer, with its day when that is another."""
    def shown(found) -> str:
        at = _at(found[1]).astimezone()
        days = (at.date() - now.astimezone().date()).days
        return f"{'tomorrow ' if days == 1 else f'{at:%b} {at.day}, ' if abs(days) > 6 else f'{at:%a} ' if days else ''}{clock(at)}"
    return re.sub(r"\{(.+?)\}", shown, line)


# Name, when, status, what else is known, and the bar as "icon | line 1 | line 2". The order and the names are those of the design.
BARS = (
    ("starting", NOON, {**LAST, "last_cycle": {}}, {}, "ring | Live, starting | Takes up to 3 minutes"),
    ("starting, before anything is known", NOON, {**LAST, "phase": "Connected", "last_cycle": {}}, {}, "ring | Live, starting | Takes up to 3 minutes"),
    ("starting takes too long", NOON, {**LAST, "last_cycle": {}}, {"unchecked": 200}, "ring | Live, starting | No check yet"),
    ("collecting", NOON, live(cover={"rule_state": "collecting"}), {}, "half | Live, collecting prices | Checked {12-28 12:50}"),
    ("collecting at night", NIGHT, _at_night(cover={"rule_state": "collecting"}), {}, "moon | Live, collecting prices | Checked {12-28 22:00}"),
    ("waits for its first minutes", NOON, live(cover={"rule_state": "warming", "figures": {"judges_from": _at("12-28 13:01").isoformat()}}), {}, "clock | Live, waiting | Until {12-28 13:01}"),
    ("waits for the last half hour", NOON, live(cover={"rule_state": "later", "figures": {"buys_from": _at("12-28 15:35").isoformat(), "gauge": None}}), {},
     "clock | Live, waiting | Until {12-28 15:35}"),
    ("the approval begins later", NOON, live(), {"day": _day(approval={"starts_at": _at("12-29 09:30").isoformat(), "expires_at": None, "night": False})},
     "clock | Live, waiting | Until {12-29 09:30}"),
    ("the approval begins on this weekday of the next week", NOON, live(), {"day": _day(approval={"starts_at": _at("2027-01-04 09:30").isoformat(), "expires_at": None, "night": False})},
     "clock | Live, waiting | Until {2027-01-04 09:30}"),
    ("watching", NOON, live(), {}, "half | Live, watching | Checked {12-28 12:50}"),
    ("watching at night", NIGHT, _at_night(), {"day": _day(night=True)}, "moon | Live, watching | Checked {12-28 22:00}"),
    ("the rule is out for today", NOON, live(cover={"rule_state": "not_today"}), {}, "half | Live, not buying | Checked {12-28 12:50}"),
    ("the rule holds cash", NOON, live(cover={"rule_state": "ready", "strategy": "Cash v1"}), {}, "half | Live, not buying | Checked {12-28 12:50}"),
    ("a small order still fits into the limits", NOON, live(), {"day": _day(**NEARLY)}, "half | Live, watching | Checked {12-28 12:50}"),
    ("the limits are used up", NOON, live(), {"day": _day(**SPENT)}, "half | Live, no more buys | Checked {12-28 12:50}"),
    ("holding", NOON, live(held=HELD), {"day": DAY}, "sun | Live, holds TQQQ | Checked {12-28 12:50}"),
    ("holding both funds", NOON, live(held=TWO), {"day": _day("TQQQ", "SQQQ")}, "sun | Live, holds 2 funds | Checked {12-28 12:50}"),
    ("holding a fund and a stock", NOON, live(held={"TQQQ": 1, "AAPL": 2}), {}, "sun | Live, holds 2 positions | Checked {12-28 12:50}"),
    ("holding at night what the night bought", NIGHT, _at_night(held=HELD), {"day": _day("TQQQ*", night=True)}, "moon | Live, holds TQQQ | Checked {12-28 22:00}"),
    ("holding, one of two rests", NIGHT, _at_night(held=TWO), {"day": _day("TQQQ", "SQQQ*", night=True)}, "moon | Live, holds 2 funds | Checked {12-28 22:00}"),
    ("must sell soon", NOON, live("HOLDING_WITHOUT_DATA", "TQQQ: 5 of 90 minutes", held=HELD, cover={"rule_state": "collecting"}, without=lacks(5, "signal")), {},
     "sun | Live, holds TQQQ | Sells by {12-28 14:15}"),
    ("must sell, but the approval ends first", NOON, live("HOLDING_WITHOUT_DATA", "TQQQ: 5 of 90 minutes", held=HELD, cover={"rule_state": "collecting"}, without=lacks(5, "signal")),
     {"day": _day("TQQQ", approval={"starts_at": None, "expires_at": _at("12-28 14:00").isoformat(), "night": False})}, "sun | Live, holds TQQQ | Checked {12-28 12:50}"),
    ("one of two must be sold soon", NOON, live("HOLDING_WITHOUT_DATA", "TQQQ: 6 of 90 minutes", held={"TQQQ": 1, "AAPL": 2}, cover={"rule_state": "collecting"},
     without=lacks(6, "signal")), {}, "sun | Live, holds 2 positions | Sells TQQQ by {12-28 14:14}"),
    ("both must be sold, one of them sooner", NOON, live("HOLDING_WITHOUT_DATA", "SQQQ: 9 of 90 minutes", "TQQQ: 6 of 90 minutes", held=TWO, cover={"rule_state": "collecting"},
     without=lacks(9, "signal")), {}, "sun | Live, holds 2 funds | Sells SQQQ by {12-28 14:11}"),
    ("both must be sold by one time", NOON, live("HOLDING_WITHOUT_DATA", "SQQQ: 6 of 90 minutes", "TQQQ: 6 of 90 minutes", held=TWO, cover={"rule_state": "collecting"},
     without=lacks(6, "signal")), {}, "sun | Live, holds 2 funds | Sells by {12-28 14:14}"),
    ("one rests, the other must be sold soon", NIGHT, _at_night(NIGHT, "HOLDING_WITHOUT_DATA", "SQQQ: 6 of 90 minutes", held=TWO, cover={"rule_state": "collecting"},
     without={"signal": [_at("12-28 21:54").isoformat(), ""]}), {"day": _day("TQQQ", "SQQQ*", night=True)}, "moon | Live, holds 2 funds | Sells SQQQ by {12-28 23:24}"),
    ("only sales, the limits are used up", NOON, live(held=HELD), {"day": _day("TQQQ", **SPENT)}, "sun | Live, only selling | Checked {12-28 12:50}"),
    ("only sales, loss stop", NOON, live(held=HELD), {"day": _day("TQQQ", loss={"today": True})}, "sun | Live, only selling | Loss limit reached"),
    ("only sales, loss stop and nothing held", NOON, live(), {"day": _day(loss={"today": True})}, "half | Live, only selling | Loss limit reached"),
    ("rests at night", NIGHT, _at_night(held=HELD), {"day": _day("TQQQ", night=True)}, "moon | Live, TQQQ rests | Until {12-29 09:30}"),
    ("rests, but the approval ends before the opening", NIGHT, _at_night(held=HELD),
     {"day": _day("TQQQ", approval={"starts_at": None, "expires_at": _at("12-29 08:00").isoformat(), "night": True})}, "moon | Live, TQQQ rests | Approval ends {12-29 08:00}"),
    ("both rest at night", NIGHT, _at_night(held=TWO), {"day": _day("TQQQ", "SQQQ", night=True)}, "moon | Live, 2 funds rest | Until {12-29 09:30}"),
    ("rests, although no price came", NIGHT, _at_night(NIGHT, "HOLDING_WITHOUT_DATA", held=HELD, without={"TQQQ": [_at("12-28 21:00").isoformat(), "QUOTE_NOT_EXECUTABLE"]}),
     {"day": _day("TQQQ", night=True)}, "moon | Live, TQQQ rests | Until {12-29 09:30}"),
    ("a purchase is on its way", NOON, live("RESPONSE_RECORDED", order={"at": _at("12-28 12:49").isoformat(), "text": "buy TQQQ, $10.00"}), {},
     "ring | Live, buying TQQQ | Sent {12-28 12:49}"),
    ("a sale is on its way", NOON, live("WAITING_ON_POSITION", held=HELD, order={"at": _at("12-28 12:49").isoformat(), "text": "sell TQQQ, 0.3282 shares"}), {},
     "ring | Live, selling TQQQ | Sent {12-28 12:49}"),
    ("a purchase is filled, but not yet in the account's total", NOON, live("WAITING_ON_POSITION", held=HELD, order={"at": _sent("buy")["at"], "text": "buy TQQQ, $20.00"}),
     {"day": _day("TQQQ", orders=[_sent("buy")])}, "sun | Live, holds TQQQ | Checked {12-28 12:50}"),
    ("a sale is filled, but not yet in the account's total", NOON, live("WAITING_ON_POSITION", order={"at": _sent("sell")["at"], "text": "sell TQQQ, 0.3282 shares"}),
     {"day": _day(orders=[_sent("sell")])}, "half | Live, watching | Checked {12-28 12:50}"),
    ("a night order waits", NIGHT, _at_night(NIGHT, "WAITING_ON_ORDER", order={"at": _waiting()["at"]}), {"day": _day(night=True, night_order=_waiting())},
     "moon | Live, buying SQQQ | Order waits until {12-28 22:00:30}"),
    ("a night order ends", NIGHT, _at_night(NIGHT, "WAITING_ON_ORDER", order={"at": _waiting()["at"]}), {"day": _day(night=True, night_order=_waiting(asked=True))},
     "moon | Live, buying SQQQ | Order is being cancelled"),
    ("a night order ends after its minute", _at("12-28 22:01"), _at_night(_at("12-28 22:01"), "WAITING_ON_ORDER", order={"at": _waiting()["at"]}),
     {"day": _day(night=True, night_order=_waiting())}, "moon | Live, buying SQQQ | Order is being cancelled"),
    ("a night order of the session before a restart", NIGHT, _at_night(NIGHT, "WAITING_ON_ORDER"), {"day": _day(night=True, night_order=_waiting(asked=True))},
     "moon | Live, buying SQQQ | Order is being cancelled"),
    ("a night order of the session before does not end", _at("12-28 22:05"), _at_night(_at("12-28 22:05"), "WAITING_ON_ORDER"), {"day": _day(night=True, night_order=_waiting(asked=True))},
     "triangle | Live, order open | Since {12-28 21:59:30}"),
    ("weekend with the night", WEEKEND, _at_night(_at("12-24 16:59"), phase="Waiting for market"), {"day": _day(night=True)}, "clock | Live, market closed | Opens {12-27 20:00}"),
    ("weekend, a fund held", WEEKEND, _at_night(_at("12-24 16:59"), held=HELD, phase="Waiting for market"), {"day": _day("TQQQ", night=True)},
     "clock | Live, market closed | Opens {12-27 20:00}"),
    ("weekend, by the day only", WEEKEND, live(phase="Waiting for market"), {}, "clock | Live, market closed | Opens {12-28 09:30}"),
    ("an evening, by the day only", NIGHT, live(held=HELD, phase="Waiting for market"), {}, "clock | Live, market closed | Opens {12-29 09:30}"),
    ("Robinhood is silent at night", NIGHT, _at_night(NIGHT, "READ_UNAVAILABLE", unread_since=_at("12-28 21:52").isoformat()), {"day": _day(night=True)},
     "triangle | Live, no answer | Since {12-28 21:52}"),
    ("Robinhood is silent since before the night began", _at("12-28 16:08"), _at_night(_at("12-28 16:08"), "READ_UNAVAILABLE", unread_since=_at("12-28 11:00").isoformat()),
     {"day": _day(night=True)}, "triangle | Live, no answer | Since {12-28 16:00}"),
    ("Robinhood is silent, and the night began only now", _at("12-28 16:04"), _at_night(_at("12-28 16:04"), "READ_UNAVAILABLE", unread_since=_at("12-28 11:00").isoformat()),
     {"day": _day(night=True)}, "clock | Live, waiting | For Robinhood"),
    ("no checks since the night began", _at("12-28 16:08"), _at_night(_at("12-28 11:00")), {"day": _day(night=True)}, "triangle | Live, no checks | Since {12-28 16:00}"),
    ("the last check was before the night", _at("12-28 16:05"), _at_night(_at("12-28 15:59"), cover={"rule_state": "not_today"}), {"day": _day(night=True)},
     "moon | Live, watching | Checked {12-28 15:59}"),
    ("the day had no price for a sale", _at("12-28 16:05"), _at_night(_at("12-28 15:59"), "WAITING_ON_DATA", held=HELD, without={"TQQQ": [_at("12-28 15:50").isoformat(), "x"]}),
     {"day": _day("TQQQ*", night=True)}, "moon | Live, holds TQQQ | Checked {12-28 15:59}"),
    ("interrupted", NOON, {**AWAY, **LEFT, "absent": True}, {"last": LAST | {"last_cycle": {"at": _at("12-28 12:40").isoformat()}}}, "triangle | Live, interrupted | Last check {12-28 12:40}"),
    ("interrupted, after a restart of the phone", NOON, {**AWAY, **LEFT, "absent": True}, {"day": _day("TQQQ", checks=[{"from": _at("12-28 10:00").isoformat(),
     "to": _at("12-28 12:41").isoformat(), "count": 9, "status": "NO_TICKET", "said": ""}])}, "triangle | Live, interrupted | Last check {12-28 12:41}"),
    # The engine tells the second at which it sells. Whole minutes would name another time at every second check.
    *((f"a sale without a signal, checked {second} seconds later", NOON, live("HOLDING_WITHOUT_DATA", f"TQQQ: {5 + second // 30} of 90 minutes", held=HELD, cover={"rule_state": "collecting"}, without=lacks(5, "signal"),
       outlook={"blind_until": {"TQQQ": _at("12-28 14:14:45").isoformat()}}), {}, "sun | Live, holds TQQQ | Sells by {12-28 14:14:45}") for second in (0, 30)),
    ("interrupted two weeks ago", NOON, {**AWAY, **LEFT, "absent": True}, {"last": LAST | {"last_cycle": {"at": _at("12-14 15:58").isoformat()}}},
     "triangle | Live, interrupted | Last check {12-14 15:58}"),
    ("the engine does not answer", NOON, {**AWAY, **LEFT}, {"last": LAST, "seen": _at("12-28 12:41")}, "question | May still trade | No answer since {12-28 12:41}"),
    ("the engine does not answer a new app", NOON, {**AWAY, **LEFT}, {}, "question | May still trade | No answer"),
    ("no answer and no records", NOON, {**AWAY, "control_record": "unavailable", "recorded_running": None}, {}, "question | May still trade | Records unreadable"),
    ("STOP was pressed", NOON, live(held=HELD), {"moment": "stopping"}, "ring | Stopping | Orders can still fill"),
    ("the session is ending", NOON, {**live(held=HELD), **LEFT, "running": False, "stopping": True}, {}, "ring | Stopping | Orders can still fill"),
    ("STOP ends a night order", NIGHT, _at_night(held=HELD) | {"running": False, "ending_order": True}, {"day": _day("TQQQ", night=True, night_order=_waiting())},
     "ring | Stopping | Ending the night order"),
    ("STOP failed", NOON, live(held=HELD), {"stop_failed": True}, "triangle | STOP failed | Press again"),
    ("stopped", NOON, {**READY, **LEFT, "phase": "Stopped", "stopped_at": _at("12-28 12:49:51").isoformat()}, {}, "square | Stopped | 0.3282 TQQQ still held"),
    ("stopped, nothing held", NOON, {**READY, "phase": "Stopped", "stopped_at": _at("12-28 12:49:51").isoformat()}, {}, "square | Stopped | Nothing held"),
    ("stopped, both funds held", NOON, {**READY, "held": ["1.5 TQQQ", "2 SQQQ"], "phase": "Stopped", "stopped_at": NOON.isoformat()}, {}, "square | Stopped | 2 funds still held"),
    ("stopped, but an order may fill", NOON, {**READY, "order_unresolved": True, "phase": "Stopped", "stopped_at": NOON.isoformat()}, {}, "square | Stopped | An order may be open"),
    ("stopped, but the holdings are not known", NOON, {**READY, "held": None, "phase": "Stopped", "stopped_at": NOON.isoformat()}, {"unread": "fixture"}, "square | Stopped | Holdings not known"),
    ("stopped ten seconds ago", NOON, {**READY, **LEFT, "phase": "Stopped", "stopped_at": _at("12-28 12:49:50").isoformat()}, {}, None),
    ("play money, a demo", NOON, paper(cycle=38), {}, "flask | Play money | 11 min left"),
    ("play money, the ETF demo", NOON, paper(cycle=500, equity_history=NEXT_DAY, **RULE), {}, "flask | Play money | Day 2 of 2"),
    ("play money, a demo that repeats", NOON, paper(cycle=900), {}, "flask | Play money | Until you stop it"),
    ("play money, real prices", NOON, paper(source="broker_quotes"), {}, "flask | Play money | With real prices"),
    ("play money stops", NOON, paper(), {"moment": "stopping"}, "ring | Stopping | Play money"),
    ("play money does not answer", NOON, PAPER_SILENT, {"last": paper(), "seen": _at("12-28 12:41")}, "triangle | Play money, no answer | Since {12-28 12:41}"),
    ("play money, a failed STOP", NOON, paper(), {"stop_failed": True}, "triangle | STOP failed | Press again"),
    # Whatever it is that does not answer now: these doubts are about real money.
    ("no answer to STOP after play money in an account", NOON, PAPER_SILENT, {"last": paper() | {"account": "A"}, "stop_requested": True}, "question | STOP not confirmed | Press again"),
    ("no answer beside play money and an open order", NOON, {**PAPER_SILENT, "order_unresolved": True}, {"last": paper()}, "question | STOP not confirmed | Press again"),
    ("a failed STOP after play money in an account", NOON, paper(), {"last": paper() | {"account": "A"}, "stop_failed": True}, "triangle | STOP failed | Press again"),
    ("nothing ever ran", NOON, {**AWAY, "control_record": "missing", "recorded_running": None, "idle": True}, {}, None),
    ("nothing runs", NOON, STOPPED, {}, None),
    ("connected", NOON, READY, {}, None),
    ("a fund held without a session", NOON, {**READY, **LEFT}, {}, None),
    ("play money is over", NOON, paper("Demo complete", 60), {}, None),
)
# Key, when, status, what else is known, the card as "title | sentence", the bar, and the light. The order is that of the design.
TROUBLES = (
    ("stop", NOON, live(held=HELD), {"stop_failed": True}, "STOP failed | It may still trade", "triangle | STOP failed | Press again", "unknown"),
    ("silent", NOON, {**AWAY, **LEFT}, {"last": LAST, "seen": _at("12-28 12:41")}, "May still trade | No answer since {12-28 12:41}. 0.3282 TQQQ held.",
     "question | May still trade | No answer since {12-28 12:41}", "unknown"),
    ("saved", NOON, STOPPED, {"stop_requested": True}, "STOP not confirmed | It may still trade.", "question | STOP not confirmed | Press again", "unknown"),
    ("records", NOON, {**AWAY, "control_record": "unavailable", "recorded_running": None}, {}, "Records unreadable | It may still trade. Check Robinhood.",
     "question | May still trade | Records unreadable", "unknown"),
    ("records", NOON, {**AWAY, "control_record": "unavailable", "recorded_running": None, "absent": True}, {}, "Records unreadable | Check Robinhood.",
     "question | Records unreadable | Check Robinhood", "unknown"),
    ("interrupted", NOON, {**AWAY, **LEFT, "absent": True}, {"last": live()}, "Nobody is watching | 0.3282 TQQQ still held.", "triangle | Live, interrupted | Last check {12-28 12:50}", "gone"),
    # Resume is what helps, also while an order has no answer.
    ("interrupted", NOON, {**AWAY, **LEFT, "absent": True, "order_unresolved": True}, {"last": live()}, "Nobody is watching | 0.3282 TQQQ still held.",
     "triangle | Live, interrupted | Last check {12-28 12:50}", "gone"),
    ("left", NOON, {**READY, **LEFT}, {"day": DAY}, "Nobody is watching | 0.3282 TQQQ still held. GRANDE does not sell it now.", None, "gone"),
    ("ended", NOON, {**READY, **LEFT, "phase": "Error", "error": "The approved time window has ended; review again"}, {}, "Approved time is over | Nobody manages 0.3282 TQQQ.", None, "gone"),
    ("ended", NOON, {**READY, **LEFT, "phase": "Recovery blocked", "error": "x"}, {}, "Could not continue | Nobody manages 0.3282 TQQQ.", None, "gone"),
    ("ended", NOON, {**READY, **LEFT, "phase": "Error", "error": "x"}, {}, "Ended by itself | Nobody manages 0.3282 TQQQ.", None, "gone"),
    ("differs", NOON, {**READY, **LEFT, "phase": "Error", "error": "The broker reports 0.0 TQQQ but GRANDE recorded 0.3282. It cannot trade"}, {},
     "Holdings differ | Robinhood has 0 TQQQ, GRANDE recorded 0.3282.", None, "gone"),
    ("stray", NOON, {**READY, **LEFT, "phase": "Error", "error": STRAY}, {}, "Ended by another order | Not from GRANDE: TQQQ buy. Nobody manages 0.3282 TQQQ.", None, "gone"),
    ("order", NOON, {**READY, "order_unresolved": True, "order_unclear": True}, {}, "One order has no answer | Look for it in the Robinhood app.", None, "gone"),
    ("order", NOON, {**READY, "order_unresolved": True, "order_unclear": True, "night_order": {"text": "buy 4 SQQQ at $20.01", "until": _at("12-28 12:55").isoformat()}}, {},
     "One order has no answer | Look for it in the Robinhood app.", None, "gone"),
    ("unsettled", NOON, {**READY, "order_unresolved": True}, {}, "One order has no answer | GRANDE looks for it when it runs again.", None, "gone"),
    ("unsettled", NOON, {**READY, "order_unresolved": True, "order_unclear": True, "order_elsewhere": True}, {}, "One order has no answer | In another account.", None, "gone"),
    ("remains", NOON, {**READY, "order_unresolved": True, "order_open": True}, {}, "One order was left open | Cancel it in the Robinhood app.", None, "gone"),
    ("remains", NOON, {**READY, "order_unresolved": True, "order_open": True, "order_over": True}, {}, "One night order has run out | It may have filled. Look in the Robinhood app.",
     None, "gone"),
    ("night", NOON, {**READY, "order_unresolved": True, "order_open": True, "night_order": {"text": "buy 4 SQQQ at $20.01", "until": _at("12-28 12:55").isoformat()}}, {},
     "An order may still be open | Until {12-28 12:55}. Cancel it in the Robinhood app.", None, "gone"),
    # After STOP the engine still looks for an order, and asks for the end of one by night. Only what lasts goes to the owner.
    ("looking", NOON, {**READY, "order_unresolved": True, "order_look": "SETTLING"}, {}, "Checking the last order | ", None, "gone"),
    ("looking", NIGHT, {**READY, "order_unresolved": True, "order_open": True, "order_look": "WAITING_ON_ORDER", "night_order": {"text": "buy 4 SQQQ at $20.01",
     "until": _at("12-29 20:00").isoformat(), "asked": _at("12-28 21:59:55").isoformat()}}, {}, "Cancelling the night order | ", None, "gone"),
    ("night", _at("12-28 22:05"), {**READY, "order_unresolved": True, "order_open": True, "order_look": "WAITING_ON_ORDER", "night_order": {"text": "buy 4 SQQQ at $20.01",
     "until": _at("12-28 22:30").isoformat(), "asked": _at("12-28 21:59:55").isoformat()}}, {}, "An order may still be open | Until {12-28 22:30}. Cancel it in the Robinhood app.", None, "gone"),
    ("asked", NOON, {**READY, "order_unresolved": True, "order_look": "WAITING_FOR_YES"}, {}, "One order waits for your yes | Refuse the request in the Robinhood app.", None, "gone"),
    ("elsewhere", NOON, live(held=HELD) | {"held": ["1.000000 SQQQ"], "order_unresolved": True, "order_open": True, "night_order": {"text": "buy 4 SQQQ at $20.01",
     "until": _at("12-28 12:55").isoformat()}}, {}, "Left in another account | 1 SQQQ still held. An order may still be open until {12-28 12:55}.", "sun | Live, holds TQQQ | Checked {12-28 12:50}", "warm"),
    ("elsewhere", NOON, live() | {"order_unresolved": True}, {}, "Left in another account | One order has no answer.", "half | Live, watching | Checked {12-28 12:50}", "point"),
    # A session without the night, by its approval or because Robinhood has no way to cancel now, checks nothing then. It still has the order cancelled.
    ("cancel", _at("12-28 22:05"), live(phase="Waiting for market"), {"day": _day(night_order=_waiting(asked=True))}, "Night order still open | Cancel it in the Robinhood app.",
     "triangle | Live, order open | Since {12-28 21:59:30}", "veiled"),
    ("cancel", _at("12-28 22:05"), live("NO_TICKET", phase="Waiting for market") | {"market": {"night": False}}, {"day": _day(night=True, night_order=_waiting(asked=True))},
     "Night order still open | Cancel it in the Robinhood app.", "triangle | Live, order open | Since {12-28 21:59:30}", "veiled"),
    ("open", NOON, live("WAITING_ON_ORDER", held=HELD, order={"at": _at("12-28 12:41").isoformat(), "text": "buy SQQQ, $10.00"}), {},
     "Order still open | It holds back all others, even a sale.", "triangle | Live, order open | Since {12-28 12:41}", "veiled"),
    ("unlisted", NOON, live("SETTLING", "ORDER_NOT_LISTED", order={"at": _at("12-28 12:39").isoformat(), "text": "buy SQQQ, $10.00"}), {},
     "Last order not listed | If it is open in the Robinhood app, cancel it there.", "triangle | Live, checking an order | Sent {12-28 12:39}", "veiled"),
    ("unsold", NIGHT, _at_night(held=HELD), {"day": _day("TQQQ", night=True, unsold=True)}, "TQQQ could not be sold | It rests until {12-29 09:30}.",
     "triangle | Live, TQQQ not sold | Rests until {12-29 09:30}", "warm"),
    ("unsold", NIGHT, live(held=HELD, phase="Waiting for market"), {"day": _day("TQQQ", unsold=True, approval={"starts_at": None, "expires_at": _at("12-29 08:00").isoformat(), "night": False})},
     "TQQQ could not be sold | The approval ends {12-29 08:00}, before the next try.", "triangle | Live, TQQQ not sold | Approval ends {12-29 08:00}", "none"),
    ("unsold", WEEKEND, _at_night(WEEKEND, held=HELD, phase="Waiting for market"), {"day": _day("TQQQ*", night=True, unsold=True)}, "TQQQ could not be sold | It rests until {12-27 20:00}.",
     "triangle | Live, TQQQ not sold | Rests until {12-27 20:00}", "none"),
    ("approve", NOON, live("WAITING_ON_ORDER", "TQQQ buy is pending_approval"), {}, "Order needs your yes | Say yes in the Robinhood app.",
     "triangle | Live, needs your yes | In the Robinhood app", "veiled"),
    ("approve", NOON, live("WAITING_FOR_YES", "TQQQ sell", held=HELD), {}, "Robinhood wants your yes | Answer in the Robinhood app. Until then 0.3282 TQQQ cannot be sold.",
     "triangle | Live, needs your yes | In the Robinhood app", "veiled"),
    ("failing", NOON, live("WAITING_TO_RETRY", "x", failed=failed(3)), {}, "Robinhood takes no orders | Not enough buying power.",
     f"triangle | Live, orders fail | Next try {clock(NOW + timedelta(minutes=5))}", "point"),
    ("failing", _at("12-28 15:57"), live("WAITING_TO_RETRY", "x", failed=failed(3) | {"again": {"TQQQ": _at("12-28 16:01").isoformat()}}, at=_at("12-28 15:57").isoformat()), {},
     "Robinhood takes no orders | Not enough buying power.", "triangle | Live, orders fail | Checked {12-28 15:57}", "point"),
    ("approvals", NOON, live(held=HELD) | {"approvals_required": True}, {}, "Robinhood asks you | About each order.", "sun | Live, holds TQQQ | Checked {12-28 12:50}", "warm"),
    ("approvals", NOON, {**READY, "approvals_required": True}, {}, "Robinhood asks you | About each order.", None, "none"),
    ("sell", NOON, live("WAITING_ON_DATA", held=HELD, without=lacks(5, "TQQQ")), {}, "Cannot sell | No usable price for 0.3282 TQQQ.", "triangle | Live, cannot sell | TQQQ, no price", "veiled"),
    ("loss", NOON, live(held=HELD), {"day": _day("TQQQ", loss={"today": True})}, "Loss limit reached | No more buys today. It still sells.", "sun | Live, only selling | Loss limit reached", "warm"),
    ("loss", NOON, live(held=HELD), {"day": _day("TQQQ", loss={"today": False, "paused": True})}, "Buying is paused | After the loss limit. It still sells.",
     "sun | Live, only selling | Buying is paused", "warm"),
    ("loss", NIGHT, _at_night(held=HELD), {"day": _day("TQQQ", night=True, loss={"today": True})}, "Loss limit reached | No more buys today. TQQQ rests until {12-29 09:30}.",
     "moon | Live, TQQQ rests | Until {12-29 09:30}", "warm"),
    ("loss", NIGHT, _at_night(held=TWO), {"day": _day("TQQQ", "SQQQ", loss={"today": False, "paused": True}, approval={"starts_at": None, "expires_at": _at("12-29 08:00").isoformat(), "night": True})},
     "Buying is paused | After the loss limit. The approval ends {12-29 08:00}, before any sale.", "moon | Live, 2 funds rest | Approval ends {12-29 08:00}", "warm"),
    ("loss", NIGHT, _at_night(held=TWO), {"day": _day("TQQQ", "SQQQ*", night=True, loss={"today": True})}, "Loss limit reached | No more buys today. It still sells.",
     "moon | Live, only selling | Loss limit reached", "warm"),
    ("loss", NIGHT, _at_night(NIGHT, "RISK_BLOCKED", "DAILY_LOSS_STOP", held=HELD), {}, "Loss limit reached | No more buys today.", "moon | Live, only selling | Loss limit reached", "warm"),
    ("checks", NOON, live(held=HELD), {"unchecked": 1200}, "No checks | For 20 minutes. Nothing is sold meanwhile.", "triangle | Live, no checks | Since {12-28 12:30}", "veiled"),
    ("broker", NOON, live("READ_UNAVAILABLE", held=HELD, unread_since=_at("12-28 12:42").isoformat()), {}, "Robinhood is silent | For 8 minutes. Nothing is sold meanwhile.",
     "triangle | Live, no answer | Since {12-28 12:42}", "veiled"),
    ("waiting", NOON, live("READ_UNAVAILABLE", held=HELD, phase="Waiting for Robinhood", unread_since=NOON.isoformat()), {}, "Waiting for Robinhood | ",
     "triangle | Live, waiting | For Robinhood", "veiled"),
    ("prices", NOON, live("HOLDING_WITHOUT_DATA", "TQQQ: 5 of 45 minutes", held=HELD, cover={"rule_state": "no_prices"}, without=lacks(5, "signal", "QQQ")), {},
     "No QQQ prices | No buying yet.", "triangle | Live, no prices | Checked {12-28 12:50}", "veiled"),
    ("quotes", NOON, live(cover={"rule_state": "no_prices"}, without=lacks(5, "signal", "QQQ")), {}, "No QQQ prices | No buying yet.",
     "triangle | Live, no prices | Checked {12-28 12:50}", "veiled"),
    ("judging", NOON, live("HOLDING_WITHOUT_DATA", "TQQQ: 5 of 90 minutes", held=HELD, cover={"rule_state": "collecting"}, without=lacks(5, "signal")), {},
     "Collecting prices | The rule cannot judge yet.", "sun | Live, holds TQQQ | Sells by {12-28 14:15}", "veiled"),
    ("clock", NOON, live("WAITING_ON_DATA", held=HELD, cover={"clock_slow": True}), {}, "Phone clock is slow | Set it in Android's settings. Until then nothing trades.",
     "triangle | Live, clock is slow | Nothing trades", "veiled"),
    ("day", NOON, live(), {"unread": "disk image is malformed"}, "Records unreadable | Today's orders are not shown.", "triangle | Live, watching | Records unreadable", "veiled"),
    ("refused", NOON, live("RISK_BLOCKED", "TQQQ: The broker refused to check this order", held=HELD), {}, "Order refused | By Robinhood. GRANDE asks again.",
     "triangle | Live, order refused | Asks again", "warm"),
    ("foreign", NOON, live("RISK_BLOCKED", "UNMANAGED_INVENTORY", held=HELD), {}, "Buys nothing | While a rest of another fund is held.",
     "sun | Live, not buying | Checked {12-28 12:50}", "warm"),
    ("lost", NOON, PAPER_SILENT, {"last": paper(), "seen": _at("12-28 12:41")}, "No contact | The play money run does not answer.",
     "triangle | Play money, no answer | Since {12-28 12:41}", "none"),
    ("restricted", NOON, live(), {"device": {"battery_restricted": True}}, "Battery restricted | Android may stop GRANDE.", "half | Live, watching | Checked {12-28 12:50}", "point"),
    ("battery", NOON, live(), {"device": {"battery_unrestricted": False}}, "Android may stop checks | ", "half | Live, watching | Checked {12-28 12:50}", "point"),
    ("alarms", NOON, live(), {"device": {"notifications_allowed": False}}, "Alarms are off | ", "half | Live, watching | Checked {12-28 12:50}", "point"),
    ("version", NOON, live(held=HELD) | {"version": "0.1"}, {}, "Older version | Still runs. Stop and exit, then start again.", "sun | Live, holds TQQQ | Checked {12-28 12:50}", "warm"),
)


AWAITED, LATE = {"order": {"at": _waiting()["at"], "text": "buy SQQQ, $80.04"}}, _at("12-28 22:02")
# Name, when, status, what else is known, the bar, and beside it "large words | quiet line". No card is due in any of them.
SAID = (
    ("an order without an answer", NOON, live("SETTLING", "TQQQ sell", held=HELD, order={"at": _sent("sell")["at"], "text": "sell TQQQ, 0.3282 shares", "taken": False}),
     {"day": _day("TQQQ")}, "ring | Live, checking an order | Sent {12-28 12:49}", "Checking the last order | 0.3282 TQQQ held"),
    ("an order without an answer at the close", _at("12-28 16:01"), live("SETTLING", "TQQQ buy", phase="Waiting for market", order={"at": _sent("buy")["at"], "text": "buy TQQQ, $20.00", "taken": False}),
     {}, "ring | Live, checking an order | Sent {12-28 12:49}", "Checking the last order | Nothing else is sent meanwhile"),
    ("a night order filled after the last check", NIGHT, _at_night(NIGHT, "WAITING_ON_ORDER", **AWAITED), {"day": _day("SQQQ*", night=True, orders=[_listed("filled")])},
     "moon | Live, holds SQQQ | Checked {12-28 22:00}", "Bought | 2 SQQQ held"),
    ("a night order of the session before filled after the last check", NIGHT, _at_night(NIGHT, "WAITING_ON_ORDER"), {"day": _day("SQQQ*", night=True, orders=[_listed("filled")])},
     "moon | Live, holds SQQQ | Checked {12-28 22:00}", "Bought | 2 SQQQ held"),
    ("a night order ended after the last check", _at("12-28 22:06"), _at_night(_at("12-28 22:05"), "WAITING_ON_ORDER", **AWAITED), {"day": _day(night=True, orders=[_listed("ended")])},
     "moon | Live, watching | Checked {12-28 22:05}", "Watching | Nothing held"),
    ("a purchase filled right after its check", NOON, live("RESPONSE_RECORDED", order={"at": _sent("buy")["at"], "text": "buy TQQQ, $20.00"}), {"day": _day("TQQQ", orders=[_sent("buy")])},
     "sun | Live, holds TQQQ | Checked {12-28 12:50}", "Bought | 0.3282 TQQQ held"),
    ("a sale filled right after its check", NOON, live("RESPONSE_RECORDED", held=HELD, order={"at": _sent("sell")["at"], "text": "sell TQQQ, 0.3282 shares"}),
     {"day": _day(orders=[_sent("sell")])}, "half | Live, watching | Checked {12-28 12:50}", "Sold | Nothing held"),
    ("a night order after its minute while Robinhood does not answer", LATE, _at_night(LATE, "READ_UNAVAILABLE", unread_since=_at("12-28 22:01").isoformat(), **AWAITED),
     {"day": _day(night=True, night_order=_waiting(), orders=[_listed("open")])}, "clock | Live, waiting | For Robinhood", "Asking again | Robinhood did not answer. One order is still open"),
    ("the night begins for what could not be sold", _at("12-28 16:00"), _at_night(_at("12-28 15:59:50"), "WAITING_ON_DATA", held=HELD, without={"TQQQ": [_at("12-28 15:58").isoformat(), "x"]}),
     {"day": _day("TQQQ", night=True)}, "moon | Live, TQQQ rests | Until {12-29 09:30}", "$20.00 | put into 0.3282 TQQQ. TQQQ rests until {12-29 09:30}"),
    ("all that may be bought is held", NOON, live("RISK_BLOCKED", "PORTFOLIO_EXPOSURE_CAP", held=HELD), {"day": _day("TQQQ")},
     "sun | Live, holds TQQQ | Checked {12-28 12:50}", "$20.00 | put into 0.3282 TQQQ"),
    ("more than the amount held a purchase back", NOON, live("RISK_BLOCKED", "PORTFOLIO_EXPOSURE_CAP", "DAILY_NOTIONAL_CAP", held=HELD), {"day": _day("TQQQ")},
     "sun | Live, holds TQQQ | Checked {12-28 12:50}", "$20.00 | put into 0.3282 TQQQ. An order was held back"),
    ("Resume before the first question", WEEKEND, {**LAST, "phase": "Waiting for Robinhood", "last_cycle": {}}, {}, "ring | Live, starting | Takes up to 3 minutes", "Starting | The first check is running"),
    ("one share costs more than the limit", NOON, live("RISK_BLOCKED", "ONE_SHARE_OVER_LIMIT"), {}, "half | Live, watching | Checked {12-28 12:50}",
     "Watching | One share costs more than your limit"),
    # The night sells what the night bought, and goes on trying after a sale that nobody took.
    ("a sale of the night that nobody took", NIGHT, _at_night(held=HELD), {"day": _day("TQQQ*", night=True, unsold=True)}, "moon | Live, holds TQQQ | Checked {12-28 22:00}", "$20.00 | put into 0.3282 TQQQ"),
    # The minutes until the owner is asked to cancel count from GRANDE's own first request, not from when the order went out.
    ("a night order that was found late", LATE, live(phase="Waiting for market"), {"day": _day(night_order=_waiting(asked=True) | {"at": _at("12-28 21:30").isoformat()})},
     "moon | Live, buying SQQQ | Order is being cancelled", "Market closed | Opens {12-29 09:30}"),
    # What is said of a last order is said by the bar, too, although the records know the order by now.
    ("a night order with a number that is not listed yet", NIGHT, _at_night(NIGHT, "SETTLING", "SQQQ buy", **AWAITED), {"day": _day(night=True, night_order=_waiting(), orders=[_listed("open")])},
     "ring | Live, checking an order | Sent {12-28 21:59:30}", "Checking the last order | Nothing else is sent meanwhile"),
    ("a night order that a session of the day ends", LATE, live(phase="Waiting for market"), {"day": _day(night_order=_waiting(asked=True))},
     "moon | Live, buying SQQQ | Order is being cancelled", "Market closed | Opens {12-29 09:30}"),
)


def _bar(told, now) -> str | None:
    return told["bar"] and " | ".join(told["bar"][name] for name in ("icon", "line1", "line2"))


def _states() -> None:
    for name, now, status, known, expected in BARS:
        told = _told(status, known, now)
        require(_bar(told, now) == (expected and _said(expected, now)), f"The bar says for {name}: {told['bar']}")
        require(not (told["bar"] and told["bar"]["line1"] == "Stopping" and told["troubles"]), f"What a session leaves is told before it has ended: {name}")
        require(not told["bar"] or told["bar"]["play"] is name.startswith("play"), f"The bar takes one kind of money for the other: {name}")
    for key, now, status, known, card, bar, light in TROUBLES:
        told = _told(status, known, now)
        first = told["troubles"][0]
        require((first["key"], for_phone(f"{first['words']} | {first['line']}")) == (key, _said(card, now)), f"The card of {key} says {first}")
        require(_bar(told, now) == (bar and _said(bar, now)) and told["light"] == light, f"Beside {key} stand the bar {told['bar']} and the light {told['light']!r}")
    for name, now, status, known, bar, said in SAID:
        told, found = _told(status, known, now), situation(status, now=now, **known)
        require((_bar(told, now), f"{found.words} | {found.line}", told["troubles"]) == (_said(bar, now), _said(said, now), []),
                f"Of {name} is told: {told['bar']}, {found.words}, {found.line}, {told['troubles']}")
    # Without a price of QQQ and nothing to sell nobody is called, and what the rule waits for is said once: by itself, then by the trouble.
    require("quotes" not in ALARMS, "A phone rings although nothing is held")
    for minutes, said in ((1, "No fresh QQQ price"), (5, "")):
        status = live(cover={"rule_state": "no_prices", "rule_note": "No fresh QQQ price"}, without=lacks(minutes, "signal", "QQQ"))
        require((found := _told(status, {}, NOON)["signal"]) == said, f"After {minutes} minutes without a price the rule says {found!r}")
    # What is worse takes the bar, and what only slows GRANDE down leaves it to what is wrong.
    for name, status, known, expected in (
            ("a failed STOP during another trouble", live("READ_UNAVAILABLE", held=HELD, unread_since=_at("12-28 12:00").isoformat()), {"stop_failed": True, "moment": "stopping"}, "STOP failed"),
            ("STOP during another trouble", live(held=HELD, cover={"clock_slow": True}), {"moment": "stopping"}, "Stopping"),
            ("a loss stop without a price", live("WAITING_ON_DATA", held=HELD, without=lacks(5, "TQQQ")), {"day": _day("TQQQ", loss={"today": True})}, "Live, cannot sell"),
            ("a night order that hangs", live("WAITING_ON_ORDER", "NIGHT_ORDER_STAYS_OPEN", held=HELD, without=lacks(5, "TQQQ")),
             {"day": _day("TQQQ", night_order=_waiting(asked=True) | {"at": _at("12-28 09:20").isoformat()})}, "Live, order open")):
        told = _told(status, known, NOON)
        require(told["bar"]["line1"] == expected, f"The bar says for {name}: {told['bar']}")


def _doubts() -> None:
    """What an order with an unknown end may have changed is never told as known, and every answer of Robinhood has plain words."""
    day = _day(today={"usd": 0.0}) | {"account": "A"}
    for name, status, held, old in (
            ("an order without an answer", {**READY, "order_unresolved": True}, None, True),
            ("a night order that nobody watches", {**AWAY, "held": [], "absent": True, "order_unresolved": True, "order_open": True}, None, True),
            ("an order that a session still ends", {**READY, "running": False, "ending_order": True, "held": [], "order_unresolved": True}, [], False),
            ("nothing open", READY, [], False)):
        told = _told(status | {"account": "A"}, {"day": day}, NOON)
        require((told["money"]["held"], told["money"]["today_old"], told["held"]) == (held, old, "" if held == [] else None),
                f"With {name} is told: {told['held']!r} held, {told['money']}")
    for side, more in (("buy", ", maybe more"), ("sell", ", maybe less"), (None, "")):
        left = {**READY, **LEFT, "order_unresolved": True, "order_side": side}
        for status in (left, left | {"phase": "Error", "error": "x"}):
            told = [trouble["told"] for trouble in _told(status, {"day": DAY}, NOON)["troubles"]]
            require(any(f"Nobody manages 0.3282 TQQQ{more}" == line.rpartition(". ")[2] for line in told), f"Beside an open {side} the holding is told as {told}")
    for reason, said in (("TQQQ buy is queued", "TQQQ buy is not filled yet"), ("SQQQ buy is partially_filled", "SQQQ buy is partly filled"),
                         ("TQQQ sell is pending_cancelled; SQQQ buy is new", "TQQQ sell is being cancelled; SQQQ buy is not filled yet"),
                         ("SQQQ: 0 of 90 minutes", "SQQQ is sold after 90 minutes without one"),
                         ("Robinhood place_equity_order timed out after 20s; the remote outcome is unknown", "no answer within 20 seconds; nobody knows what became of the order")):
        require(why([reason]) == said, f"{reason!r} is told as {why([reason])!r}")
    for known in ({"account_masked": "4821"}, {"account_masked": "", "account": "", "money": {"account": "5550004821", "value": 1281.0}}):
        require(situation({**READY, **known}, now=NOON).mark == "Account 4821", f"A connected account is not named with {known}")


def _last_sales() -> None:
    """When a fund is sold even if QQQ does not turn."""
    for opened, at_night, expected in (("11-04 10:00", False, "11-06 10:00"), ("11-04 15:59", False, "11-06 15:59"), ("11-05 15:00", False, "11-09 09:30"), ("11-06 10:00", False, "11-09 09:30"),
                                       ("11-04 22:00", True, "11-05 09:30"), ("11-06 17:00", True, "11-09 09:30")):
        found = day_records._sells_by({"opened_at": _at(opened).astimezone(UTC).isoformat(), "at_night": at_night}, 2)
        require(instant(found) == _at(expected), f"What was bought at {opened} is sold by {found}, not by {expected}")


def _unsettled() -> None:
    """Nobody can say that nothing is held while the end of an order is not known. An order in another account changes nothing here."""
    for status, known, line in (
            (live(), {"day": _day()}, "Nothing held"), (live("SETTLING"), {"day": _day(orders=[_listed("unknown")])}, "One order is still open"),
            ({**READY, "order_unresolved": True, "order_look": "SETTLING"}, {"day": _day()}, "Holdings not known"), ({**READY, "order_unresolved": True}, {"day": _day()}, "Holdings not known"),
            (live() | {"order_unresolved": True}, {"day": _day()}, "Nothing held"), (live(held=HELD), {"day": _day("TQQQ", orders=[_listed("open")])}, "0.3282 TQQQ held"),
            ({**READY, "held": None}, {"unread": "fixture"}, "Holdings not known")):
        require((found := _told(status, known, NOON)["holding"]) == line, f"What is held is told as {found!r} instead of {line!r}")
    require(why(["TQQQ buy is partially_filled"]) == "TQQQ buy is partly filled", "A part of an order is told in Robinhood's own word")


def _hours() -> None:
    """The market as the setup trades it, and the figures beside it."""
    for name, now, status, night, kind, begins, ends, following, words, light in (
            ("a day", NOON, live(held=HELD) | {"market": {"night": True}}, True, "day", "12-28 09:30", "12-28 16:00", ("night", "12-28 16:00"), "open until ", "warm"),
            ("a night", NIGHT, _at_night(), True, "night", "12-28 16:00", "12-29 09:30", ("day", "12-29 09:30"), "open at night until ", "point"),
            ("a night before the session", NIGHT, READY, True, "night", "12-28 16:00", "12-29 09:30", ("day", "12-29 09:30"), "open at night until ", "none"),
            ("an evening without the night", NIGHT, READY, False, "closed", "12-28 16:00", "12-29 09:30", ("day", "12-29 09:30"), "closed. Opens ", "none"),
            ("a weekend", WEEKEND, READY, True, "closed", "12-24 17:00", "12-27 20:00", ("night", "12-27 20:00"), "closed. Opens ", "none")):
        told = _told(status, {"day": _day(night=night)}, now)
        found = told["stretch"]
        utc = [_at(text).astimezone(UTC).isoformat() for text in (begins, ends, following[1])]
        require(found == {"kind": kind, "starts_at": utc[0], "ends_at": utc[1], "next": {"kind": following[0], "starts_at": utc[2]}, "night": night},
                f"{name} is told as {found}")
        require(told["market"].startswith(words) and told["light"] == light, f"{name} is told as {told['market']!r} in the light {told['light']!r}")
    limits = {"max_exposure_usd": 100, "max_daily_notional_usd": 400, "max_orders": 10, "max_daily_loss_usd": 5}
    used = {"limits": limits, "used": {"traded": 80.004, "orders": 2}, "lost": 4.2}
    for held, exposure in (([{"worth": 60.5, "old": False}, {"worth": 20.0, "old": False}], 80.5), ([], 0), ([{"worth": 60.5, "old": False}, {"worth": None, "old": False}], None),
                           ([{"worth": 60.5, "old": False}, {"worth": 20.0, "old": True}], None), (None, None)):
        found = meters(used, {"held": held})
        require(found == {"exposure": [exposure, 100], "traded": [80.0, 400], "orders": [2, 10], "loss": [4.2, 5]}, f"With {held} the limits are told as {found}")
    require(meters(used | {"lost": None}, {"held": []})["loss"] == [None, 5], "A loss that no check has counted is told as 0")
    require(meters(None, {"held": []}) is meters({"limits": None}, {"held": []}) is None, "Limits are told that nobody has set")
    prices = {"TQQQ": [61.5, NOON.isoformat()], "AAPL": [200, NOON.isoformat()]}
    figures = money({"account": "B", "money": {"account": "A", "value": 500.0, "value_at": NOON.isoformat(), "prices": prices}}, {}, _day("TQQQ") | {"account": "B"}, NOON)
    require(figures["value"] is None and figures["held"][0]["worth"] == 20.18, f"After a change of the account the figures are {figures}")
    require(share_prices({"money": {"prices": prices}}, {}) == {"TQQQ": prices["TQQQ"]} and share_prices(AWAY, {}) == {}, "The prices of a share are told wrongly")
    # A trading day ends at 8 PM New York time, and so does what the loss stop holds back for the rest of the day.
    for until, said in (("12-28 19:59", False), ("12-28 20:00", True)):
        text = loss_trouble({"at": NOON.isoformat(), "today": True, "paused": True, "until": _at(until).isoformat()}, NOON).text
        require(("Buying stays off until" in text) is said, f"A pause until {until} is told as {text!r}")
    # A last check in the night leaves the whole morning unwatched. Without any check today nothing is known, and no gap is drawn.
    opens, noon = _at("12-28 09:30"), _at("12-28 12:00")
    for checks, seen, gaps in ((("09:20", "09:28"), [], [(opens, None)]), (("09:20", "09:31"), [[opens, _at("12-28 09:31")]], [(_at("12-28 09:31"), None)]), ((), [], [])):
        day = day_records.blank_day() | {"now": noon.isoformat(), "starts_at": opens.isoformat(), "ends_at": _at("12-28 16:00").isoformat(),
                                         "checks": [dict(zip(("from", "to"), (_at(f"12-28 {at}").isoformat() for at in checks), strict=True))] if checks else []}
        draw(day, running=False)
        require((day["seen"], day["gaps"]) == (seen, gaps), f"At noon, with checks from {checks}, the picture has the checks {day['seen']} and the gaps {day['gaps']}")


def _review(directory: Path, account=ACCOUNT, **scope) -> None:
    """The owner's yes, as the records keep it."""
    candidate = directory / "setup.json"
    candidate.write_text(json.dumps({"scope": {"starts_at": None, "expires_at": None, "max_orders": 5, **scope}}), encoding="utf-8")
    with contextlib.closing(WorkerControlStore(directory / "grande_alpha.db")) as control:
        control.review(account=account, scope_digest="x", candidate_path=str(candidate), authorization_path="x", earnings_database="x", poll_seconds=5)


def _earlier(directory: Path) -> None:
    """The orders of other days: fifty at a time and the latest first, each sale with what it brought after costs."""
    directory.mkdir()
    until, path = "2026-11-05T09:30:00-05:00", directory / "grande_alpha.db"
    require(day_records.older_orders(directory, until) == NOTHING and not path.exists(), "A look at earlier days made records")
    EquityLedger(path).close()
    require(day_records.older_orders(directory, until) == NOTHING, "Orders are told without an account")
    _review(directory, night=True)
    began = _at("11-02 10:00").astimezone(UTC)
    with contextlib.closing(sqlite3.connect(path)) as db, db:
        for number, (side, quantity, price, more) in enumerate((
                ("buy", 2, 80, {"fee": .02}), ("sell", 1, 81, {"fee": .01}), ("buy", 1, 84, {}), ("sell", 1, 80, {}), ("sell", 1, 80, {}),
                ("buy", 3, 20, {"symbol": "SQQQ", "night": True}), ("sell", None, None, {"symbol": "SQQQ"}), *[("buy", 1, 10, {"symbol": "SQQQ"})] * 46)):
            record_order(db, ACCOUNT, f"{number:02}", side, quantity, price, (began + timedelta(minutes=number)).isoformat(), **more)
        record_order(db, "FIXTURE-5678", "other", "buy", 1, 80, began.isoformat())
        # The fourth order was filled in two parts, and the fifth sold a share that GRANDE has not recorded as bought.
        db.execute("INSERT INTO equity_v1_fills VALUES(?,'part','03','TQQQ','sell',1,80,0,?)", (ACCOUNT, (began + timedelta(minutes=3)).isoformat()))
    latest = day_records.older_orders(directory, until)
    rest = day_records.older_orders(directory, latest["orders"][-1]["at"])
    orders = [*latest["orders"], *rest["orders"]]
    require((len(latest["orders"]), latest["more"], len(rest["orders"]), rest["more"]) == (50, True, 3, False)
            and [order["at"] for order in orders] == [(began + timedelta(minutes=number)).isoformat() for number in reversed(range(53))], "Orders of earlier days are missing, twice there or in disorder")
    told = [(order["side"], None if order["result"] is None else round(order["result"], 6), order["night"], order["state"]) for order in reversed(orders)][:7]
    require(told == [("buy", None, False, "filled"), ("sell", .98, False, "filled"), ("buy", None, False, "filled"), ("sell", -4.01, False, "filled"),
                     ("sell", None, False, "filled"), ("buy", None, True, "filled"), ("sell", None, False, "ended")], f"The orders of earlier days are told as {told}")
    # The first order of the hour that is asked for in New York time belongs to the later ones.
    require(len(day_records.older_orders(directory, "2026-11-02T10:05:00-05:00")["orders"]) == 5, "A time of another zone was compared as text")
    with contextlib.closing(AuditStore(path)) as audit, patch("grande_alpha.execution.day_records.utc_now", lambda: _at("11-04 21:00")):
        for result in (3.0, -1.2):
            audit.record_mixed_daily_pnl(ACCOUNT, "2026-11-05", result, 50, scope_digest="a" * 64, recovery_delay=None, recovery_unit="manual")
        require(round(day_records.read_day(directory)["lost"], 6) == 4.2, "The loss is not counted from the highest point of the day")


async def _evenings(directory: Path, clock: list) -> None:
    """Two evenings and the day between them with the real engine and ledger: what is drawn, what rests, and an order that waits."""
    desk = _NightDesk(directory, clock, "11-04 15:55")
    broker, app = desk.broker, PhoneApp(directory, _Shell())
    running = {"running": True, "phase": "Running", "market": {"night": True}}

    def send(ticket) -> None:
        desk.engine._ticket = lambda *_arguments: replace(ticket, ref_id=str(uuid.uuid4()), created_at=clock[0])

    def shown(starts: str, ends: str, prices: list, base: float | None, *orders: tuple) -> dict:
        app.record_check({"at": clock[0].isoformat(), "status": "NO_TICKET", "reasons": []})
        day = ask_day(app)
        require((day["starts_at"], day["ends_at"]) == tuple(_at(text).astimezone(UTC).isoformat() for text in (starts, ends)) and (day["prices"], day["base"]) == (prices, base)
                and [(order["symbol"], order["side"], order["night"]) for order in day["orders"]] == [*orders], f"At {clock[0]} the picture is {day}")
        return day

    try:
        _review(directory, night=True)
        LiveDataService(directory / "market_v1.db", None, None, None, None, None).close()
        with contextlib.closing(sqlite3.connect(directory / "market_v1.db")) as db, db:
            db.executemany("INSERT INTO quote_samples VALUES('QQQ',?,?,?)", [(_at(at).astimezone(UTC).isoformat(), price, spread) for at, price, spread in (
                ("11-03 15:49", 580, 1), ("11-04 15:54", 600, 1), ("11-04 15:59", 601.5, 1), ("11-04 15:59:30", 999, 60), ("11-04 16:00:10", 602, 1),
                ("11-04 20:10", 604, 1), ("11-05 09:31", 605, 1), ("11-05 15:58", 606, 1), ("11-05 16:05", 607, 1))])
        send(EquityOrderIntent("", "SQQQ", "buy", "fixture", dollar_amount=20.0))
        await desk.check("RESPONSE_RECORDED", "The order of the day was not sent")
        bought, night, day_after = ("SQQQ", "buy", False), ("11-04 16:00", "11-05 09:30", [[10, 602.0], [15000, 604.0]], 601.5), ("11-05 09:30", "11-05 16:00")
        day = shown("11-04 09:30", "11-04 16:00", [[23040, 600.0], [23340, 601.5]], None, bought)  # Yesterday's last price is too long before the close.
        require(rests(running, day, clock[0]) == {}, "A holding rests while the market is open by day")
        desk.go("11-04 16:10")
        day = shown(*night, bought)
        require(rests(running, day, clock[0]) == {"SQQQ": "2026-11-05T14:30:00+00:00"} and rests(READY, day, clock[0]) == rests(running | {"market": {"night": False}}, day, clock[0]) == {},
                "What was bought by day does not rest at night, or it does without a session or a night")
        _review(directory, night=False)
        require(ask_day(app)["starts_at"] == "2026-11-04T14:30:00+00:00", "A setup by day only shows the night")
        _review(directory, night=True)
        desk.go("11-04 21:00")
        shown(*night)

        desk.go("11-05 10:00")
        desk.wanted = _ticket("sell", 1.0)
        send(EquityOrderIntent("", "SQQQ", "sell", "fixture", quantity=day["held"][0]["quantity"]))
        broker.prices["SQQQ"] = (22.005, 22.006)
        await desk.check("RESPONSE_RECORDED", "The sale of the morning was not sent")
        day = shown(*day_after, [[60, 605.0], [23280, 606.0]], 601.5, ("SQQQ", "sell", False))
        require(abs(day["orders"][0]["result"] - 2) < .001, f"The sale of the morning is told as {day}")  # Bought for 20 dollars at 20.005.
        draw(day, running=True)
        require(day["seen"] == [[clock[0]] * 2] and day["gaps"] == [(_at("11-05 09:30"), None)], f"Checks of the night are drawn into the day: {day['seen']}, {day['gaps']}")

        desk.go("11-05 16:10")
        desk.wanted, broker.cancelling = _ticket("buy", 2.0), "late"
        send(desk.wanted)
        await desk.check("RESPONSE_RECORDED", "The night order was not sent")
        order = {"side": "buy", "symbol": "TQQQ", "shares": 2.0, "price": 80.01, "until": (clock[0] + timedelta(minutes=1)).isoformat(), "state": "waiting"}
        sold, evening, night = ("SQQQ", "sell", False), ("TQQQ", "buy", True), ("11-05 16:00", "11-06 09:30", [[300, 607.0]], 606)
        found = night_order(running, shown(*night, sold, evening), clock[0])
        require(found == order, f"A night order that waits is told as {found}")
        broker.fill_night(1.0)
        await desk.check("WAITING_ON_ORDER", "A night order that is filled in part was not waited for")
        found = night_order(running, ask_day(app), clock[0])
        require(found == order | {"shares": 1.0}, f"The rest of a night order is told as {found}")
        at_eight = _at("11-05 20:00")
        for now, state in ((clock[0], "open"), (at_eight, "over")):  # Robinhood ends it then, and nobody has seen yet how.
            with patch("grande_alpha.execution.day_records.utc_now", return_value=now):
                listed = day_records.older_orders(directory, "2026-12-01T00:00:00+00:00")["orders"][0]
            require({name: listed[name] for name in ("asked", "limit", "dollars", "quantity", "price", "state")}
                    == {"asked": 2.0, "limit": 80.01, "dollars": 160.02, "quantity": 1.0, "price": 80.0, "state": state}, f"A night order of which half is filled is listed at {now} as {listed}")
        await desk.check("WAITING_ON_ORDER", "The end of the night order was not asked for", after=60)
        day = ask_day(app)
        for name, status, now, expected in (
                ("cancelled", running, clock[0], "cancelling"), ("cancelled before its minute is over", running, instant(order["until"]) - timedelta(seconds=1), "cancelling"),
                ("cancelled after STOP", {"running": False, "ending_order": True}, clock[0], "cancelling"),
                ("left", READY, clock[0], "left"), ("left, and ended by Robinhood", READY, at_eight, None)):
            found = night_order(status, day, now)
            require(found == (expected and order | {"shares": 1.0, "until": at_eight.astimezone(UTC).isoformat(), "state": expected}), f"A night order that is {name} is told as {found}")
        broker.end()
        desk.wanted = None
        await desk.check("NO_TICKET", "The end of the night order was not seen")
        desk.go("11-05 20:15")  # A new trading day in the same night: its limits are fresh, and the picture keeps the evening.
        day = shown(*night, evening)
        require(night_order(running, day, clock[0]) is None and [(item["symbol"], item["at_night"]) for item in day["held"]] == [("TQQQ", True)]
                and rests(running, day, clock[0]) == {}, f"After the night order the day is told as {day}")
        require([(order["quantity"], order["price"], order["dollars"]) for order in day["orders"]] == [(1.0, 80.0, 80.0)], f"A night order that was filled in part is told as {day['orders']}")
        require(day["used"] == {"orders": 0, "traded": 0} and len(day["checks"]) == 2, f"After 8 PM the evening is told as {day}")
    finally:
        desk.close()


async def _accounts(directory: Path, clock: list) -> None:
    """What a session left in its account, as it is told while another one runs there, in a second account, and after the end of Robinhood's day."""
    desk, app = _NightDesk(directory, clock, "11-04 22:00"), PhoneApp(directory, _Shell())
    engine = SimpleNamespace(phase="Running", connected=True, last_cycle={"status": "NO_TICKET", "reasons": [], "at": clock[0].isoformat(), "holdings": {}})

    def told(night=True) -> dict:
        with patch("grande_alpha.interfaces.phone._elapsed", lambda: 0):  # No time has passed since the last check.
            return app.moment(worker.status() | {"market": {"night": night}})

    def cards(found: dict) -> list:
        return [(trouble["key"], trouble["line"]) for trouble in found["told"]["troubles"]]

    try:
        _review(directory, night=True, **NEARLY["limits"])
        await desk.check("RESPONSE_RECORDED", "The night order was not sent")
        desk.broker.fill_night(1.0)
        await desk.check("WAITING_ON_ORDER", "A night order that is filled in part was not waited for")
        with contextlib.closing(WorkerControlStore(directory / "grande_alpha.db")) as control:
            worker = SessionWorker(control, engine)
            for account, expected in ((ACCOUNT, []), ("FIXTURE-5678", [("elsewhere", _said("1 TQQQ still held. An order may still be open until tomorrow {11-05 20:00}.", _at("11-05 20:00")))])):
                _review(directory, account, night=True, **NEARLY["limits"])
                control.start("x")
                found = told()
                require(cards(found) == expected and found["told"]["bar"]["line1"].startswith("Live, "), f"A session of {account} tells {cards(found)} beside {found['told']['bar']}")
                # The picture is that of the market as the engine trades it, whatever is approved. By day only it is the finished day until midnight.
                for night, kind, starts in ((True, "night", "11-04 16:00"), (False, "closed", "11-04 09:30")):
                    found = told(night)
                    require((found["told"]["stretch"]["kind"], found["day"]["starts_at"]) == (kind, _at(starts).astimezone(UTC).isoformat()),
                            f"With the night {night} the market is told as {found['told']['stretch']}, but drawn from {found['day']['starts_at']}")
                control.stop()
            for now, order in (("11-05 19:59", ("night", _said("Until {11-05 20:00}. Cancel it in the Robinhood app.", _at("11-05 19:59")))),
                               ("11-05 20:00", ("unsettled", "In another account.")), ("11-06 12:00", ("unsettled", "In another account."))):
                clock[0] = _at(now)
                require((found := cards(told())) == [order, ("left", "1 TQQQ still held, in another account. GRANDE does not sell it now.")], f"At {now} an order that was left open is told as {found}")
    finally:
        desk.close()


async def check_words(directory: Path) -> None:
    _states()
    _doubts()
    _last_sales()
    _unsettled()
    _hours()
    _earlier(directory / "earlier")
    clock = [NOW]
    with contextlib.ExitStack() as patches:
        for name in ("data.live_data", "execution.day_records", "execution.mixed_engine", "execution.order_watch", "execution.worker_control", "interfaces.phone",
                     "persistence.store"):
            patches.enter_context(patch(f"grande_alpha.{name}.utc_now", new=lambda: clock[0]))
        await _evenings(directory / "evenings", clock)
        await _accounts(directory / "accounts", clock)
