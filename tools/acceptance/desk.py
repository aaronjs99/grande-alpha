"""What the owner is told first, for every situation of the desk, and whether it fits the window."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import threading
from datetime import UTC, datetime, timedelta
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch

from grande_alpha import __version__
from grande_alpha.execution.situation import clock, holdings, situation

from .common import require

NOW = datetime(2026, 12, 28, 17, 50, tzinfo=UTC)  # A Monday, 12:50 in New York.
SEEN, BOUGHT = NOW - timedelta(minutes=9), datetime(2026, 12, 28, 15, 23, tzinfo=UTC)
HELD, LEFT = {"TQQQ": .3282}, {"held": ["0.328200 TQQQ"]}
READY = {"worker_reachable": True, "version": __version__, "generation": 2, "running": False, "connected": True, "phase": "Connected",
         "last_cycle": {}, "research": {}, "order_unresolved": False, "held": []}
LAST = {**READY, "running": True, "phase": "Running", "account_masked": "•••4821"}
AWAY = {"worker_reachable": False, "control_record": "available", "absent": False, "idle": False, "running": None, "connected": None,
        "recorded_running": True, "local_stop_recorded": False, "order_unresolved": False, "held": []}
STOPPED = {**AWAY, "recorded_running": False, "local_stop_recorded": True, "absent": True, "idle": True}
PAPER_SILENT = {**STOPPED, "absent": False, "idle": False}  # Its records say that no live session runs, which is a saved STOP too.
OPEN, MORNING = f"Market open until {clock(NOW.replace(hour=21, minute=0))}", clock(NOW.replace(hour=14, minute=30))
DAY = {"held": [{"symbol": "TQQQ", "quantity": .3282, "cost": 20.0}], "loss": None,
       "orders": [{"at": BOUGHT.isoformat(), "side": "buy", "symbol": "TQQQ", "quantity": .3282}]}


def live(code="NO_TICKET", *reasons, held=None, phase="Running", cover=None, **cycle) -> dict:
    return {**LAST, "phase": phase, "data_coverage": cover or {},
            "last_cycle": {"status": code, "reasons": list(reasons), "at": NOW.isoformat(), "holdings": held or {}, **cycle}}


def lacks(minutes, *names, cause="QUOTE_NOT_EXECUTABLE") -> dict:
    """What the engine has missed for so long: a way to sell a holding, the "signal" of the rule, the price of "QQQ"."""
    return {name: [(NOW - timedelta(minutes=minutes)).isoformat(), cause if name in HELD else ""] for name in names}


def failed(count, kind="buying_power", said="PRIVATE") -> dict:
    """So many orders in a row that Robinhood did not take, and when the next purchase may go out."""
    return {"count": count, "kind": kind, "at": NOW.isoformat(), "again": {"buy": (NOW + timedelta(minutes=5)).isoformat()}, "said": said}


def paper(phase="Waiting", cycle=48, *, source="demo", points=2, stage="Idle", **more) -> dict:
    active = phase in {"Starting", "Working", "Waiting"}
    history = [{"at": (NOW + timedelta(seconds=30 * index)).isoformat(), "equity": str(1000 + index)} for index in range(points)]
    return {**READY, "connected": False, "research": {"running": active, "phase": phase, "desk": {"cycle": cycle, "team_status": {"NOVA": stage}}, "paper": {
        "session_id": "x", "source": source, "active": active, "initial_cash": "1000", "equity": "999.571", "total_pnl": "-0.429",
        "equity_history": history, **more}}}


SPENT = {"used": {"orders": 5, "traded": 50}, "limits": {"max_orders": 5, "max_order_usd": 10, "max_daily_notional_usd": 200}}
RULE = {"strategy_label": "Three trends v1, 1 min bars"}
NEXT_DAY = [{"at": (NOW + timedelta(days=days)).isoformat(), "equity": "1000"} for days in (0, 1)]

# Name, status, what else is known, mark, large words, quiet line, and the keys of all troubles in their order.
TABLE = (
    ("checking", {"worker_reachable": False, "control_record": "unchecked"}, {}, "GRANDE Alpha", "", "", ""),
    ("first start", {**AWAY, "control_record": "missing", "recorded_running": None, "idle": True}, {}, "GRANDE Alpha", "Ready", OPEN, ""),
    ("next start", STOPPED, {}, "GRANDE Alpha", "Ready", OPEN, ""),
    ("before the opening", STOPPED, {"now": NOW.replace(hour=14, minute=18)}, "GRANDE Alpha", "12", "minutes until the market opens", ""),
    ("after the close", STOPPED, {"now": NOW.replace(hour=22)}, "GRANDE Alpha", "Market closed", f"Opens tomorrow {MORNING}", ""),
    ("ready", {**READY, "connected": False}, {}, "GRANDE Alpha", "Ready", OPEN, ""),
    ("sign-in", {**READY, "connected": False}, {"moment": "connecting"}, "GRANDE Alpha", "Sign in", "in your browser", ""),
    ("sign-in beside an order", {**READY, "connected": False, "order_unresolved": True}, {"moment": "connecting"}, "One order has no answer", "Sign in",
     "in your browser", "unsettled"),
    ("connected", READY, {}, "GRANDE Alpha", "Connected", "Not trading", ""),
    ("stopped", {**READY, "phase": "Stopped"}, {}, "GRANDE Alpha", "Stopped", "Not trading", ""),
    ("failed action", READY, {"error": "Could not connect"}, "GRANDE Alpha", "Connected", "Could not connect", ""),
    ("research", {**READY, "research": {"running": True}}, {}, "Research", "Reading prices", "No orders, no play money", ""),
    # Paper.
    ("paper starts", paper("Starting", 0, points=0, equity="1000"), {}, "Demo", "$1,000.00", "Starting", ""),
    ("demo", paper(), {}, "Demo", "$999.57", "24 of 30 minutes", ""),
    ("demo repeats", paper(cycle=900), {}, "Demo", "$999.57", "Repeats until you stop it", ""),
    ("ETF demo", paper(cycle=300, **RULE), {}, "Demo", "$999.57", "Three trends, day 1 of 2", ""),
    ("ETF demo, next day", paper(cycle=500, equity_history=NEXT_DAY, **RULE), {}, "Demo", "$999.57", "Three trends, day 2 of 2", ""),
    ("real prices", paper(source="broker_quotes"), {}, "Paper", "$999.57", "with real prices", ""),
    ("ETF rule, real prices", paper(source="broker_quotes", **RULE), {}, "Paper", "$999.57", "Three trends, real prices", ""),
    ("ETF rule, old prices", paper(source="broker_quotes", stale_marks=True, **RULE), {}, "Paper", "$999.57", "Prices are old", ""),
    ("old prices", paper(source="broker_quotes", stale_marks=True), {}, "Paper", "$999.57", "Prices are old", ""),
    ("no prices", paper(source="broker_quotes", stage="Unavailable"), {}, "Paper", "$999.57", "No prices right now", ""),
    ("demo over", paper("Demo complete", 60), {}, "Demo", "$999.57", "Demo over, −$0.43", ""),
    ("paper stopped", paper("Stopped", source="broker_quotes"), {}, "Paper", "$999.57", "Play money stopped, −$0.43", ""),
    ("paper disconnected", paper("Disconnected", source="broker_quotes"), {}, "Paper", "$999.57", "Robinhood disconnected, results saved", "paper-lost"),
    ("paper error", paper("Error"), {}, "Demo", "$999.57", "Stopped by an error, saved until then", "paper-error"),
    ("silent without records", {"worker_reachable": False, "phase": "Unknown"}, {}, "GRANDE Alpha", "No contact", "GRANDE does not answer", "silent"),
    ("paper silent", PAPER_SILENT, {"last": paper()}, "GRANDE Alpha", "No contact", "The play money run may have ended", "lost"),
    ("paper silent after STOP", PAPER_SILENT, {"last": paper(), "stop_requested": True}, "GRANDE Alpha", "STOP not confirmed", "No contact",
     "saved lost"),
    ("paper silent after live", PAPER_SILENT, {"last": {**paper(), "account": "4821", "account_masked": "•••4821"}}, "Account 4821",
     "STOP not confirmed", "No contact", "saved lost"),
    ("paper beside a holding", {**paper(), **LEFT}, {}, "Demo", "$999.57", "Nobody manages 0.3282 TQQQ", "left"),
    ("paper beside an order", {**paper(), "order_unresolved": True}, {}, "Demo", "$999.57", "One order has no answer", "unsettled"),
    ("paper, stop failed", paper(), {"stop_failed": True}, "GRANDE Alpha", "STOP failed", "Press it again", "stop"),
    ("paper over beside a holding", {**paper("Demo complete", 60), **LEFT}, {}, "GRANDE Alpha", "Nobody is watching", "0.3282 TQQQ still held", "left"),
    # Real money.
    ("just begun", {**LAST, "last_cycle": {}, "phase": "Connected"}, {}, "Live 4821", "Starting", "The first check is running", ""),
    ("no first check", {**LAST, "last_cycle": {}}, {"unchecked": 200}, "Live 4821", "No check yet", "for 3 minutes", ""),
    ("watching", live(), {}, "Live 4821", "Watching", "Nothing held", ""),
    ("holding", live(held=HELD), {"day": DAY}, "Live 4821", "$20.00", f"put into 0.3282 TQQQ at {clock(BOUGHT)}", ""),
    ("holding since earlier", live(held=HELD), {"day": {**DAY, "orders": []}}, "Live 4821", "$20.00", "put into 0.3282 TQQQ", ""),
    ("holding, no records", live(held=HELD), {}, "Live 4821", "0.3282 TQQQ", "held", ""),
    ("two holdings", live(held={"TQQQ": 1, "AAPL": 2.5}), {}, "Live 4821", "1 TQQQ and 2.5 AAPL", "held", ""),
    ("five holdings", live(held={"TQQQ": 1, "AAPL": 2.5, "NVDA": 1, "AMD": 1, "MU": 1}), {}, "Live 4821", "1 TQQQ, 2.5 AAPL, 1 NVDA, 1 AMD and 1 MU", "held", ""),
    ("long holdings", live(held={"TQQQ": 1234.5, "MSFT": 98765.4321, "META": 7654321.1235}), {}, "Live 4821", "3 holdings", "1,234.5 TQQQ, 98,765.4321 MSFT and 7,654,321.1235 META", ""),
    ("a rest worth nothing", live(held={"TQQQ": .000004}), {"day": {**DAY, "held": [{"symbol": "TQQQ", "quantity": .000004, "cost": .0003}]}}, "Live 4821",
     "Watching", "Nothing held", ""),
    ("holdings unknown", {**LAST, "last_cycle": {"status": "NO_TICKET", "at": NOW.isoformat()}}, {}, "Live 4821", "Watching", "Holdings not known", ""),
    ("collecting", live(cover={"rule_state": "collecting"}), {}, "Live 4821", "Collecting prices", "No buying yet", ""),
    ("collecting while holding", live("HOLDING_WITHOUT_DATA", "TQQQ: 5 of 90 minutes", held=HELD, cover={"rule_state": "collecting"}, without=lacks(5, "signal")), {}, "Live 4821",
     "Collecting prices", "The rule cannot judge yet. 0.3282 TQQQ held", "judging"),
    ("QQQ missing while holding", live("HOLDING_WITHOUT_DATA", "TQQQ: 5 of 45 minutes", held=HELD, cover={"rule_state": "no_prices"}, without=lacks(5, "signal", "QQQ")), {}, "Live 4821",
     "No QQQ prices", "The rule cannot judge yet. 0.3282 TQQQ held", "prices"),
    ("QQQ missing for a moment", live("HOLDING_WITHOUT_DATA", "TQQQ: 4 of 45 minutes", held=HELD, cover={"rule_state": "no_prices"}, without=lacks(4.9, "signal", "QQQ")), {"day": DAY},
     "Live 4821", "$20.00", "put into 0.3282 TQQQ. No QQQ prices", ""),
    ("no quote", live("WAITING_ON_DATA", held=HELD, without=lacks(5, "TQQQ")), {"day": DAY}, "Live 4821", "Cannot sell", "No usable price for 0.3282 TQQQ", "sell"),
    ("no quote for a moment", live("WAITING_ON_DATA", held=HELD, without=lacks(4.9, "TQQQ")), {"day": DAY}, "Live 4821", "$20.00",
     "put into 0.3282 TQQQ. Cannot sell TQQQ right now", ""),
    ("no quote, slow clock", live("WAITING_ON_DATA", held=HELD, cover={"clock_slow": True}, without=lacks(9, "TQQQ")), {}, "Live 4821", "PC clock is slow",
     "Set it now. Until then nothing trades. 0.3282 TQQQ held", "clock"),
    ("trading halt at a due sale", live("RISK_BLOCKED", "TQQQ: INSTRUMENT_NOT_TRADABLE", held=HELD, without=lacks(5, "TQQQ", cause="INSTRUMENT_NOT_TRADABLE")), {"day": DAY}, "Live 4821",
     "Cannot sell", "0.3282 TQQQ held", "sell"),
    ("loss stop without a quote", live("WAITING_ON_DATA", held=HELD, without=lacks(5, "TQQQ")), {"day": {**DAY, "loss": {"today": True}}}, "Live 4821", "Cannot sell",
     "Loss stop reached. 0.3282 TQQQ held", "sell loss"),
    ("loss stop, no quote for a moment", live("WAITING_ON_DATA", held=HELD, without=lacks(1, "TQQQ")), {"day": {**DAY, "loss": {"today": True}}}, "Live 4821",
     "Loss stop reached", "No more buys today. 0.3282 TQQQ held", "loss"),
    ("selling at the approved pace", live("RISK_BLOCKED", "TQQQ: ORDER_RATE_LIMIT", held=HELD), {"day": DAY}, "Live 4821", "$20.00",
     "put into 0.3282 TQQQ. Selling, one order a minute", ""),
    ("collecting, holding judged", live(held=HELD, cover={"rule_state": "collecting"}), {"day": DAY}, "Live 4821", "$20.00", "put into 0.3282 TQQQ. Collecting prices", ""),
    ("limits used up", live(held=HELD), {"day": {**DAY, **SPENT}}, "Live 4821", "$20.00", "put into 0.3282 TQQQ. No more buys today", ""),
    ("no history", live(cover={"rule_state": "no_prices"}), {}, "Live 4821", "No QQQ prices", "No buying yet", ""),
    ("no cash", live("RISK_BLOCKED", "INSUFFICIENT_SETTLED_BUYING_POWER"), {}, "Live 4821", "Watching", "Not enough settled cash", ""),
    ("held back", live("RISK_BLOCKED", "CONTROL_STATE_CHANGED"), {}, "Live 4821", "Watching", "An order was held back", ""),
    ("buying at the approved pace", live("RISK_BLOCKED", "ORDER_RATE_LIMIT"), {}, "Live 4821", "Watching", "Buying, one order a minute", ""),
    ("newer prices", live("WAITING_ON_DATA"), {}, "Live 4821", "Watching", "Waiting for newer prices", ""),
    ("closed", live(held=HELD, phase="Waiting for market"), {"now": NOW.replace(hour=14, minute=29)}, "Live 4821", "1",
     "minute until the market opens. 0.3282 TQQQ held", ""),
    ("order sent", live("RESPONSE_RECORDED"), {}, "Live 4821", "Order sent", "Not filled yet", ""),
    ("order not settled", live(), {"day": {**DAY, "held": [], "orders": [{**DAY["orders"][0], "quantity": None, "state": "unknown"}]}}, "Live 4821", "Watching",
     "One order is still open", ""),
    ("fill", live("WAITING_ON_POSITION"), {}, "Live 4821", "Order sent", "Waiting for the fill", ""),
    ("order open, new", live("WAITING_ON_ORDER", order={"at": (NOW - timedelta(seconds=30)).isoformat()}), {}, "Live 4821", "Order sent", "Not filled yet", ""),
    ("read failed", live("READ_UNAVAILABLE", unread_since=(NOW - timedelta(minutes=2)).isoformat()), {}, "Live 4821", "Asking again",
     "Robinhood did not answer", ""),
    ("order open", live("WAITING_ON_ORDER", held=HELD, order={"at": SEEN.isoformat()}), {}, "Live 4821", "Order still open",
     "It holds back all others, even a sale. 0.3282 TQQQ held", "open"),
    ("order open, sent nobody knows when", live("WAITING_ON_ORDER"), {}, "Live 4821", "Order still open", "It holds back all others, even a sale", "open"),
    ("order open at the close", live("WAITING_ON_ORDER", order={"at": SEEN.isoformat()}, phase="Waiting for market"), {"now": NOW.replace(hour=22)}, "Live 4821",
     "Order still open", "when the market closed. Look in the Robinhood app", "open"),
    ("no prices at the close", live("HOLDING_WITHOUT_DATA", held=HELD, phase="Waiting for market"), {"now": NOW.replace(hour=22)}, "Live 4821", "Market closed",
     f"Opens tomorrow {MORNING}. 0.3282 TQQQ held", ""),
    ("wants a yes", live("WAITING_ON_ORDER", "TQQQ buy is pending_approval"), {}, "Live 4821", "Order needs your yes",
     "Approve or cancel it in the Robinhood app", "approve"),
    # An order whose answer did not say what became of it, and orders that Robinhood does not take.
    ("last order looked for", live("SETTLING", "TQQQ buy"), {}, "Live 4821", "Checking the last order", "Nothing else is sent meanwhile", ""),
    ("last order looked for, held", live("SETTLING", "TQQQ sell", held=HELD), {"day": DAY}, "Live 4821", "Checking the last order", "0.3282 TQQQ held", ""),
    ("last order looked for at night", live("SETTLING", "TQQQ buy"), {"now": NOW.replace(hour=23)}, "Live 4821", "Checking the last order",
     "Nothing else is sent meanwhile", ""),
    ("last order looked for beside a loss stop", live("SETTLING", "TQQQ sell", held=HELD), {"day": {**DAY, "loss": {"today": True}}}, "Live 4821",
     "Loss stop reached", "No more buys today. 0.3282 TQQQ held", "loss"),
    ("Robinhood waits for a yes", live("WAITING_FOR_YES", "TQQQ buy") | {"approvals_required": True}, {}, "Live 4821", "Robinhood wants your yes",
     "Answer in the Robinhood app", "approve"),
    ("Robinhood waits for a yes while something is held", live("WAITING_FOR_YES", "TQQQ sell", held=HELD), {"day": DAY}, "Live 4821", "Robinhood wants your yes",
     "Answer in the Robinhood app. Until then 0.3282 TQQQ cannot be sold", "approve"),
    ("Robinhood waits for a yes, and one check failed", live("READ_UNAVAILABLE", unread_since=NOW.isoformat(), wants_yes=True), {}, "Live 4821",
     "Robinhood wants your yes", "Answer in the Robinhood app", "approve"),
    ("Robinhood asks about each order", live() | {"approvals_required": True}, {}, "Live 4821", "Watching",
     "Nothing held. Robinhood asks you about each order", "approvals"),
    ("Robinhood asks about each order, held", live(held=HELD) | {"approvals_required": True}, {"day": DAY}, "Live 4821", "$20.00",
     f"put into 0.3282 TQQQ at {clock(BOUGHT)}. Robinhood asks you about each order", "approvals"),
    ("Robinhood asks before the approval", {**READY, "approvals_required": True}, {}, "GRANDE Alpha", "Robinhood asks you", "about each order", "approvals"),
    ("one order failed", live("WAITING_TO_RETRY", "not enough buying power", failed=failed(1)), {}, "Live 4821", "Watching",
     f"Order failed. Next try {clock(NOW + timedelta(minutes=5))}", ""),
    ("one sale failed", live("WAITING_TO_RETRY", "not tradable now", held=HELD, failed=failed(1)), {"day": DAY}, "Live 4821", "$20.00",
     f"put into 0.3282 TQQQ. Order failed. Next try {clock(NOW + timedelta(minutes=5))}", ""),
    ("two orders failed", live(failed=failed(2)), {}, "Live 4821", "Watching", "Nothing held", ""),
    ("three orders failed", live("WAITING_TO_RETRY", "x", failed=failed(3)), {}, "Live 4821", "Robinhood takes no orders", "Not enough buying power", "failing"),
    ("three orders failed, in Robinhood's own words", live("WAITING_TO_RETRY", "x", failed=failed(3, "")), {}, "Live 4821", "Robinhood takes no orders",
     "See Details for what Robinhood said", "failing"),
    ("three orders failed without a word", live("WAITING_TO_RETRY", "x", failed=failed(3, "", "")), {}, "Live 4821", "Robinhood takes no orders",
     "No reason given", "failing"),
    ("three orders failed for a yes", live("WAITING_TO_RETRY", "x", held=HELD, failed=failed(3, "approval")), {}, "Live 4821", "Robinhood takes no orders",
     "It needs your approval. 0.3282 TQQQ held", "failing"),
    ("three orders failed, closed", live("WAITING_TO_RETRY", "x", failed=failed(3), phase="Waiting for market"), {"now": NOW.replace(hour=22)}, "Live 4821",
     "Market closed", f"Opens tomorrow {MORNING}", ""),
    ("loss stop", live("RISK_BLOCKED", "DAILY_LOSS_STOP", held=HELD), {}, "Live 4821", "Loss stop reached",
     "No more buys today, sales still run. 0.3282 TQQQ held", "loss"),
    ("loss stop, quiet", live(), {"day": {**DAY, "loss": {"today": True}, "held": [], "orders": []}}, "Live 4821", "Loss stop reached",
     "No more buys today, sales still run", "loss"),
    ("loss stop, closed", live("RISK_BLOCKED", "DAILY_LOSS_STOP", held=HELD, phase="Waiting for market"), {"now": NOW.replace(hour=22)}, "Live 4821",
     "Loss stop reached", "No more buys today. Market closed. 0.3282 TQQQ held", "loss"),
    ("recovery", live(), {"day": {**DAY, "loss": {"paused": True}, "held": [], "orders": []}}, "Live 4821", "Buying is paused", "since the loss stop. Sales still run", "loss"),
    ("silent broker", live("READ_UNAVAILABLE", held=HELD, unread_since=SEEN.isoformat()), {}, "Live 4821", "Robinhood is silent",
     "for 9 minutes. Nothing is sold meanwhile. 0.3282 TQQQ held", "broker"),
    ("Robinhood not reached yet", live("READ_UNAVAILABLE", held=HELD, phase="Waiting for Robinhood", unread_since=NOW.isoformat()), {}, "Live 4821",
     "Waiting for Robinhood", "Nothing is sold meanwhile. 0.3282 TQQQ held", "waiting"),
    ("Robinhood not reached at night", live("READ_UNAVAILABLE", phase="Waiting for Robinhood", unread_since=NOW.isoformat()), {"now": NOW.replace(hour=23)}, "Live 4821",
     "Asking again", "Robinhood did not answer", ""),
    ("no checks", live(), {"unchecked": 480}, "Live 4821", "No checks", "for 8 minutes. Nothing is sold meanwhile", "checks"),
    ("silent broker, then no checks", live("READ_UNAVAILABLE", unread_since=SEEN.isoformat()), {"unchecked": 480}, "Live 4821", "No checks",
     "Robinhood silent for 9 minutes", "checks broker"),
    ("last check hours ago", {**live(), "last_cycle": {"status": "NO_TICKET", "at": (NOW - timedelta(hours=3)).isoformat(), "holdings": {}}}, {}, "Live 4821",
     "No checks", "for 3 hours. Nothing is sold meanwhile", "checks"),
    ("last check yesterday", {**live(cover={"rule_state": "not_today", "rule_note": "x"}), "last_cycle": {"status": "NO_TICKET", "at": (NOW - timedelta(days=3)).isoformat(), "holdings": {}}},
     {"now": NOW.replace(hour=14, minute=35)}, "Live 4821", "Watching", "Nothing held", ""),
    ("stock without prices", live("HOLDING_WITHOUT_DATA", "AAPL: 12 of 45 minutes", held={"AAPL": 2.5}), {}, "Live 4821", "Too few prices", "for 2.5 AAPL", "judging"),
    ("clock", live("WAITING_ON_DATA", held=HELD, cover={"clock_slow": True}), {}, "Live 4821", "PC clock is slow",
     "Set it now. Until then nothing trades. 0.3282 TQQQ held", "clock"),
    ("refused", live("RISK_BLOCKED", "TQQQ: The broker refused to check this order"), {}, "Live 4821", "Order refused",
     "by Robinhood. GRANDE asks again", "refused"),
    ("foreign shares", live("RISK_BLOCKED", "UNMANAGED_INVENTORY"), {}, "Live 4821", "Nothing is bought", "while a rest of another fund is held", "foreign"),
    ("three at once", live("RISK_BLOCKED", "DAILY_LOSS_STOP", held=HELD, cover={"clock_slow": True}), {"unchecked": 480}, "Live 4821", "Loss stop reached",
     "No checks for 8 minutes, and 1 more. 0.3282 TQQQ held", "loss checks clock"),
    # After it, and without an answer.
    ("ended", {**READY, "phase": "Error", "error": "x", "account_masked": "•••4821"}, {}, "Account 4821", "Ended by itself", "Nothing is bought or sold now", "ended"),
    ("time over", {**READY, "phase": "Error", "error": "The approved time window has ended; review again"}, {}, "GRANDE Alpha", "Approved time is over",
     "Nothing is bought or sold now", "ended"),
    ("not continued", {**READY, **LEFT, "phase": "Recovery blocked", "error": "x"}, {}, "GRANDE Alpha", "Could not continue", "Nobody manages 0.3282 TQQQ", "ended"),
    ("sold by the owner", {**READY, **LEFT, "phase": "Error", "error": "The broker reports 0.0 TQQQ but GRANDE recorded 0.3282. It cannot trade"}, {}, "GRANDE Alpha",
     "Holdings differ", "Robinhood has 0 TQQQ. GRANDE recorded 0.3282", "differs"),
    ("left in another account", {**READY, **LEFT}, {"day": {**DAY, "held": [], "orders": []}}, "GRANDE Alpha", "Nobody is watching",
     "0.3282 TQQQ still held, in another account", "left"),
    ("ended with a holding", {**READY, **LEFT, "phase": "Error", "error": "x", "account_masked": "•••4821"}, {}, "Account 4821", "Ended by itself",
     "Nobody manages 0.3282 TQQQ", "ended"),
    ("order left", {**READY, **LEFT, "order_unresolved": True}, {}, "GRANDE Alpha", "One order has no answer",
     "Nobody manages 0.3282 TQQQ", "unsettled left"),
    ("order left, nothing held", {**READY, "order_unresolved": True}, {}, "GRANDE Alpha", "One order has no answer",
     "GRANDE looks for it when it runs again", "unsettled"),
    ("order that only the owner knows", {**READY, **LEFT, "order_unresolved": True, "order_unclear": True}, {}, "GRANDE Alpha", "One order has no answer",
     "Nobody manages 0.3282 TQQQ", "order left"),
    ("order left in another account", {**READY, "order_unresolved": True, "order_unclear": True, "order_elsewhere": True}, {}, "GRANDE Alpha",
     "One order has no answer", "in another account", "unsettled"),
    ("order left open in another account", {**READY, "order_unresolved": True, "order_open": True, "order_elsewhere": True}, {}, "GRANDE Alpha",
     "One order was left open", "in another account", "unsettled"),
    ("order left open", {**READY, **LEFT, "order_unresolved": True, "order_open": True}, {}, "GRANDE Alpha", "One order was left open",
     "Nobody manages 0.3282 TQQQ", "remains left"),
    ("only an order left open", {**READY, "order_unresolved": True, "order_open": True}, {}, "GRANDE Alpha", "One order was left open",
     "To cancel it, use the Robinhood app", "remains"),
    ("crash", {**AWAY, **LEFT, "absent": True}, {"last": LAST}, "Live 4821, interrupted", "Nobody is watching", "0.3282 TQQQ still held", "interrupted"),
    ("crash, nothing held", {**AWAY, "absent": True}, {"last": LAST}, "Live 4821, interrupted", "Nobody is watching", "Live was interrupted", "interrupted"),
    ("silent worker", {**AWAY, **LEFT}, {"last": LAST, "seen": SEEN}, "Live 4821", "May still trade",
     f"No answer since {clock(SEEN)}. 0.3282 TQQQ held", "silent"),
    ("silent, holdings like the time", {**AWAY, "held": ["12.000000 PM", "2.000000 M"]}, {"last": LAST, "seen": SEEN.astimezone().replace(hour=12, minute=5)},
     "Live 4821", "May still trade", "No answer since 12:05 PM. 12 PM and 2 M held", "silent"),
    ("silent, order open", {**AWAY, **LEFT, "order_unresolved": True}, {"last": LAST}, "Live 4821", "May still trade",
     "One order has no answer. 0.3282 TQQQ held", "silent unsettled"),
    ("order left, worker ended", {**STOPPED, "idle": False, "order_unresolved": True, "order_unclear": True}, {}, "GRANDE Alpha", "One order has no answer", "Look for it in the Robinhood app", "order"),
    ("records", {**AWAY, "control_record": "unavailable", "recorded_running": None}, {}, "GRANDE Alpha", "May still trade", "Its records cannot be read", "records"),
    ("stop saved", {**STOPPED, **LEFT}, {"stop_requested": True}, "GRANDE Alpha", "STOP not confirmed", "Nobody manages 0.3282 TQQQ", "saved left"),
    ("stop failed", live(held=HELD), {"stop_failed": True, "error": "x"}, "Live 4821", "STOP failed",
     "Stop your orders in the Robinhood app now. 0.3282 TQQQ held", "stop"),
    ("other version", {**READY, "version": "0.1"}, {}, "GRANDE Alpha", "Older version", "still runs. Stop and exit, then start again", "version"),
    ("stopping", live(held=HELD), {"moment": "stopping"}, "Live 4821", "Stopping", "0.3282 TQQQ held", ""),
    ("closing", READY, {"moment": "closing"}, "GRANDE Alpha", "Stopping", "then GRANDE closes", ""),
)


# The sky is an eclipse in these alone: something is held or an order is open, and nobody watches it. Fog says that nobody knows.
ECLIPSED = {"sign-in beside an order", "paper beside an order", "paper beside a holding", "paper over beside a holding", "ended with a holding", "order left", "order left, nothing held", "order that only the owner knows", "order left, worker ended", "order left open", "only an order left open", "order left in another account", "order left open in another account", "crash", "not continued", "sold by the owner",
            "left in another account"}


def _ink(part):
    """Where a label or a button really has ink; the box of large letters is much higher than they are."""
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QFontMetricsF
    from PySide6.QtWidgets import QLabel

    box, metrics, ink = QRectF(part.geometry()), QFontMetricsF(part.font()), QRectF()
    if not isinstance(part, QLabel) or part.objectName():
        return box
    if part.wordWrap():
        return box.adjusted(0, metrics.ascent() - metrics.capHeight(), 0, -metrics.descent())
    for number, line in enumerate(part.text().split("\n")):
        letters = metrics.tightBoundingRect(line).translated(box.x(), box.y() + metrics.ascent() + number * metrics.lineSpacing())
        ink = ink.united(QRectF(box.x(), letters.y(), box.width(), letters.height()))
    return ink


def _crowded(window, parts) -> list:
    """The pairs of these parts that touch, and the parts that leave the window."""
    return [(one.text(), two.text()) for index, one in enumerate(parts) for two in parts[index + 1:] if _ink(one).intersects(_ink(two))] + [
        part.text() for part in parts if not window.rect().contains(part.geometry())]


def _faint(window) -> list:
    """The words that are hard to read on the picture behind them: below 4.5 to 1, and below 3 to 1 for large letters."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QImage, QRegion
    from PySide6.QtWidgets import QLabel, QWidget

    def light(color):
        return sum(share * (part / 12.92 if part <= .04 else ((part + .055) / 1.055) ** 2.4)
                   for share, part in zip((.2126, .7152, .0722), color.getRgbF()[:3], strict=True)) + .05

    picture, sky, faint = QImage(window.size(), QImage.Format.Format_RGB32), getattr(window, "scene", window), []
    picture.fill(window.palette().window().color())
    sky._settled.stop()  # Until then the last picture is only stretched.
    sky.render(picture, QPoint(), QRegion(), QWidget.RenderFlag.DrawWindowBackground)
    for part in window.findChildren(QLabel):
        if not part.isVisible() or part.window() is not window or not part.text():
            continue
        metrics, wraps, home = part.fontMetrics(), Qt.TextFlag.TextWordWrap.value if part.wordWrap() else 0, part.mapTo(window, QPoint())
        box = metrics.boundingRect(part.rect(), part.alignment().value | wraps, part.text()).adjusted(
            0, metrics.ascent() - metrics.capHeight(), 0, -metrics.descent()).intersected(part.visibleRegion().boundingRect()).translated(home)
        if box.width() < 4 or box.height() < 4:
            continue
        words = light(part.palette().color(part.foregroundRole()))
        behind = sorted(light(picture.pixelColor(x, y)) for x in range(box.x(), box.right(), 4) for y in range(box.y(), box.bottom(), 3))
        worst = min(max(words, back) / min(words, back) for back in (behind[len(behind) // 50], behind[-1 - len(behind) // 50]))
        if worst < (3 if part.fontInfo().pixelSize() >= 24 else 4.5):
            faint.append((part.text(), round(worst, 2)))
    return faint


@contextlib.contextmanager
def _text_size(scale: float):
    """The size of the text that Windows asks for in Settings, Accessibility."""
    from grande_alpha.ui.themes import apply_application_theme

    with patch("grande_alpha.ui.themes.sys", SimpleNamespace(platform="win32")), patch("grande_alpha.ui.themes.saved_theme", lambda: "light"), \
         patch("grande_alpha.ui.themes.QSettings", lambda *_: SimpleNamespace(value=lambda *_: round(scale * 100))) as settings:
        settings.Format = SimpleNamespace(NativeFormat=0)
        apply_application_theme("light")
        yield
    apply_application_theme("light")


def check_situations() -> None:
    """The words, their order when several things are wrong, their number, and their room in windows of all sizes."""
    from PySide6.QtWidgets import QLabel

    from grande_alpha.ui import scene
    from grande_alpha.ui.research_desk import ResearchDesk, live_view, paper_view
    from grande_alpha.ui.themes import load_fonts

    load_fonts()
    desk = ResearchDesk()
    for name, status, known, *told, keys in TABLE:
        known = {"now": NOW, **known}
        found = situation(status, **known)
        require([found.mark, found.words, found.line] == told and [trouble.key for trouble in found.troubles] == keys.split(),
                f"The desk says for {name}: {found}")
        require((found.light == "gone") is (name in ECLIPSED) and (found.light == "unknown") is (keys.split()[:1] in (["stop"], ["silent"], ["saved"], ["records"])),
                f"The light of {name} is {found.light!r}")
        count = len(found.spoken.split())
        require(count <= (20 if found.trouble else 30 - len(desk.names) - 5), f"{name} needs {count} words")
        last, day = known.get("last") or {}, known.get("day")
        held = holdings(status, last, day)
        require(not held or any(symbol in found.spoken for symbol in held) or found.paper, f"{name} hides what is held")
        view = paper_view(status.get("research") or last["research"], trouble=found.trouble) if found.paper else live_view(
            day, held, known["now"], running=status.get("running") is True, light=found.light)
        for width, height in ((390, 420), (390, 780), (700, 500), (1120, 780), (2560, 1440)):
            desk.resize(width, height)
            desk.tell(found, view, team=found.paper or not found.trouble)
            shown = [part for part in (*desk.findChildren(QLabel), desk.action, desk.details, desk.trades, desk.live, desk.stop, desk.menu)
                     if not part.isHidden() and part.text() or part is desk.menu]
            shown.remove(desk.mark)  # It has the head to itself, up to the menu.
            require(not (crowded := _crowded(desk, shown)), f"{name} at {width} x {height}: {crowded}")
            require(desk.large.sizeHint().width() <= desk.large.width() and desk.mark.sizeHint().width() <= desk.mark.width(),
                    f"{name} at {width} x {height} is cut off")
        for drawn in (view, live_view(day, held, NOW - timedelta(days=1), running=False, light=found.light)):  # The other one on a Sunday.
            scene.still(390, 420, 1, drawn)
    desk.deleteLater()


@patch("grande_alpha.ui.session_status.utc_now", lambda: NOW)  # The same on an open and on a closed market.
async def check_safety(directory) -> None:
    """STOP is sent whatever the picture does and from every window, and no window calls a session harmless that may still trade."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from shiboken6 import isValid

    from grande_alpha.ui.approval import StartApprovalDialog
    from grande_alpha.ui.file_window import FileWindow
    from grande_alpha.ui.session_window import SessionWindow
    from grande_alpha.ui.strategy_comparison import StrategyComparisonDialog
    from grande_alpha.ui.trade_history import TradeHistoryDialog

    sent, status = [], {**live(), "account": "FIXTURE", "scope_digest": "a"}
    window = SessionWindow(directory, auto_probe=False)
    window.status_timer.stop()

    async def request(operation, _payload, **_options):
        sent.append(operation)
        if operation == "start":
            raise RuntimeError("Fixture answer lost")
        return status if operation == "status" else {**status, "running": False, "stopped": True}

    async def settle():
        while window._tasks:
            await asyncio.gather(*window._tasks, return_exceptions=True)

    window._request, window._complete_close = request, lambda: sent.append("closed")
    window._apply_status(status)
    window.show()
    # A start without an answer: the next look says whether it runs, and a running session is never called not started.
    window._review_result = {"scope_digest": "a", "generation": 2}
    window._status = {**window._status, "running": False}
    await window._authorize_and_start("AUTHORIZE a")
    require(sent == ["authorize", "start", "status"] and window.desk.situation.words == "Watching" and not window._failure,
            f"A session that runs is shown as not started: {window.desk.situation.spoken}")
    # Trade approvals hinder no play money, and are quiet while a session runs. What needs the owner is said in the tray, once each time it begins.
    for state, action in (({**READY, "approvals_required": True}, "Try play money"), ({**status, "approvals_required": True}, "")):
        window._apply_status(state)
        shown = "" if window.desk.action.isHidden() else window.desk.action.text()
        require("Robinhood asks you" in window.desk.situation.spoken and shown == action, f"With Trade approvals on, the desk offers {shown!r}")
    window._activity_log.clear()
    order = {"text": "buy TQQQ, about $10.00", "at": NOW.isoformat()}
    for change in (("SETTLING", False), ("WAITING_FOR_YES", False), ("WAITING_FOR_YES", False), ("NO_TICKET", False), ("WAITING_FOR_YES", False), ("NO_TICKET", True)):
        window._apply_status({**status, "last_cycle": live(change[0], order=order | {"taken": change[1]})["last_cycle"]})
    window._apply_status({**status, "last_cycle": live("WAITING_TO_RETRY", "x", failed=failed(3))["last_cycle"]})
    told = [(shade, line.split("  ", 1)[1].split(".")[0]) for shade, line in reversed(window._activity_log)]
    require(told == [("gold", "Robinhood wants your yes")] * 2 + [("ink", f"Order sent on {NOW.astimezone():%b %d} at {clock(NOW)}: buy TQQQ, about $10"),
                                                                  ("gold", "Robinhood takes no orders")], f"Activity and the tray say {told}")
    window._apply_status(status)
    window._show_error("Fixture", "Live did not start")
    window._apply_status({**status, "running": False, "phase": "Connected", "error": "Fixture of the worker"})
    require("Live did not start" in window.desk.situation.spoken, f"A failed start is no longer told: {window.desk.situation.spoken}")
    window._apply_status(status)
    require("did not start" not in window.desk.situation.spoken + window.banner.text(), "A failed start is still told while Live trades")
    # Closing, holdings and STOP while GRANDE does not answer: nothing is called over or empty.
    asked = []
    for name, away, last, wanted in (("silent", {**AWAY, "control_record": "unavailable"}, status, "May still trade"), ("crashed", {**AWAY, "absent": True}, status, "Live was interrupted"),
                                     ("order", {**STOPPED, "order_unresolved": True}, {}, "One order has no answer"),
                                     ("silent paper", PAPER_SILENT, paper(), "No contact"), ("stopped", STOPPED, {}, "Close GRANDE?")):
        window._last_worker_status, window._status_epoch = last, window._status_epoch + 1
        window._apply_disconnected_status({**away, "phase": "Unknown", "guidance": "Fixture"})
        with patch("grande_alpha.ui.session_lifecycle.ask", lambda *told, **_: asked.append(told) or told[-1]("")):
            require(not window.close() and window.isVisible() and "closed" not in sent, "Closing the question closed GRANDE")
        _owner, _title, words, line, answers, _then = asked[-1]
        require(wanted in f"{words} {line}" and ("Stop and exit" in answers) is (not away["absent"]),
                f"Closing GRANDE while {name} says {words!r}, {line!r}, {answers}")
        held = next((line[1] for line in window.facts._lines if line[0] == "Held"), "")
        require(name != "silent" or "Not known" in held, f"Details of {name} calls unknown holdings {held!r}")
    # A minimized window comes back from the menu, and GRANDE from the tray.
    window._show_details()
    for part, show in ((window, window._restore_from_tray), (window.details_dialog, window._show_details)):
        part.showMinimized()
        show()
        require(part.isVisible() and not part.isMinimized(), f"{part.windowTitle()} stays minimized")
    window.details_dialog.hide()
    # Every window has STOP and its keys, also those that ask, and none of them holds up another one.
    setup, compare = window.setup_dialog, StrategyComparisonDialog(window)
    keys, window._strategy_dialog = (Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier), compare
    for show in (None, lambda: window._show_setup("broker"), window._show_details, window._show_chat, window._show_paper_journal,
                 window._show_trade_history, window._show_strategy_comparison, window._strategy_dialog._open_download,
                 window._show_about, lambda: window._edit_candidate(new=True), window.paper_strategy.edit.click,
                 lambda: StartApprovalDialog(window, {"scope_digest": "a" * 64}).show(), window.close,
                 *((lambda opener=opener, choose=choose: (opener.show(), choose())) for opener, choose in (
                     (setup, window._choose_candidate), (setup, window._choose_authorization), (setup, window._choose_earnings_database),
                     (compare, compare._choose)))):
        for by_key in (True, False):
            window._apply_status(status)
            if show is not None:
                with patch("grande_alpha.ui.history_download.load_alpaca_credentials", return_value=("saved", "pair")):  # Never those of this PC.
                    show()
            await settle()
            opened = [part for part in QApplication.topLevelWidgets() if part.isVisible() and part.windowTitle() and part is not window]
            files = [part for part in opened if isinstance(part, FileWindow)]
            require(len(opened) == (show is not None) + len(files), f"These windows are open: {[part.windowTitle() for part in opened]}")
            require(QApplication.activeModalWidget() is None, f"{[part.windowTitle() for part in opened]} holds up the other windows")
            part = (files or opened or [window])[0]
            name, seal = part.windowTitle(), next(seal for seal in part.findChildren(type(window.stop_button)) if seal.window() is part)
            require(part.focusWidget() is not seal, f"{name} opens with STOP under the space bar")
            part.resize(370, 650)
            part.activateWindow()
            QApplication.processEvents()
            require(not (faults := _faults(part)), f"{name} at 370 wide: {faults}")
            sent.clear()
            if by_key:
                QTest.keyClick(part, *keys)
            else:
                QTest.mouseClick(seal, Qt.MouseButton.LeftButton)
            await settle()
            require("stop" in sent, f"STOP in {name} was not sent by its {'keys' if by_key else 'button'}")
            for part in opened:
                if isValid(part):
                    part.close()
    # GRANDE's own result is read anew when its window opens and after a trade; that of chosen files stays.
    window._apply_status(status)
    window._trades_dialog, looks = (trades := TradeHistoryDialog(window)), []
    trades._loaded, trades.load = object(), looks.append  # As if it had read them before.
    for trades._own in (True, False):
        trades.show()
        for held in ([], [{"symbol": "TQQQ", "quantity": 1, "cost": 60}]):
            window._day, window._day_check = {"last_order_at": None, "held": []}, "earlier"
            with patch("grande_alpha.ui.session_status.read_day", return_value={"last_order_at": None, "held": held}):
                await window._refresh_day()
        trades.hide()
    trades._own, trades._task = True, asyncio.get_running_loop().create_future()
    trades.show()  # While it loads, and then while it asks for prices, a sale has to wait.
    trades._task.set_result(None)
    await asyncio.sleep(0)
    trades._asked = True
    trades.read_own()
    trades._answer(False)
    window._trades_dialog, window._day = None, {}
    trades.deleteLater()
    require(looks == [None] * 4, f"The Trades window shows an old result, or loses that of chosen files: {looks}")
    # A picture that fails holds nothing up.
    with patch("grande_alpha.ui.session_status.situation", side_effect=RuntimeError("Fixture picture")):
        sent.clear()
        window.stop_button.click()
        await settle()
        window._begin_stop_and_exit()
        await settle()
        require(sent[0] == "stop" and "shutdown" in sent, f"A picture that cannot be drawn held STOP up: {sent}")
        require("Look at your account in the Robinhood app" in window.desk.situation.spoken, "The desk hides that its picture failed")
    if window._exit_warning_box is not None:
        window._exit_warning_box.accept()
    window._stop_requested = window._exit_in_flight = window._stop_in_flight = False
    await check_stop(directory / "first")
    check_rules(directory)
    check_limits(window)
    await check_session(window, sent)
    await check_compare(window)
    check_sums(directory)
    window._closing = True
    window.close()


async def check_stop(directory) -> None:
    """STOP with nothing to stop says so and offers play money, a real failure says that it failed, and that is over when something runs."""
    from grande_alpha.execution.worker_control import WorkerControlStore
    from grande_alpha.execution.worker_ipc import WorkerNotRunning
    from grande_alpha.execution.worker_status import disconnected_worker_status
    from grande_alpha.ui.session_window import SessionWindow

    directory.mkdir()
    window, answers = SessionWindow(directory, auto_probe=False), {"stop": WorkerNotRunning()}
    window.status_timer.stop()
    window.show()

    async def request(operation, _payload, **_options):
        if isinstance(answer := answers[operation], Exception):
            raise answer
        return answer

    async def stop(wanted, action=""):
        at = perf_counter()
        window.stop_button.click()
        await asyncio.sleep(0)
        took = perf_counter() - at
        while window._tasks:
            await asyncio.gather(*window._tasks, return_exceptions=True)
        desk = window.desk
        shown = "" if desk.action.isHidden() else desk.action.text()
        require(took < .1, f"STOP answers after {took * 1000:.0f} ms")
        require(wanted in desk.situation.spoken and (wanted == "STOP failed" or "STOP" not in desk.situation.spoken) and shown == action,
                f"STOP says {desk.situation.spoken!r} beside {shown!r}, not {wanted!r}")

    window._request = request
    window._apply_disconnected_status({"worker_reachable": False, "control_record": "missing", "idle": True, "phase": "Not started", "guidance": "Fixture"})
    for _press in range(2):
        await stop("Nothing was running", "Try play money")
    require(not any(directory.iterdir()), "STOP left something on a PC where nothing ever ran")
    with patch.object(window, "_write_durable_stop_fence", side_effect=RuntimeError("Fixture records")):
        await stop("STOP failed")
        answers |= {"research_paper_start": paper()["research"], "status": paper()}
        window._launcher = lambda *_args, **_options: SimpleNamespace(request=None)
        await window._start_paper()
        require("STOP" not in window.desk.situation.spoken, f"An old failure stands over a new run: {window.desk.situation.spoken}")
    ended = paper("Stopped")
    for number, wanted in ((3, "Play money stopped"), (4, "Nothing was running"), (6, "Play money stopped")):  # Five was a run from the phone.
        answers["stop"] = {**ended, "generation": number}
        await stop(wanted, "Again")
    # While the browser waits for the sign-in, STOP answers there. A session that was ended together with its worker is stopped for certain.
    window._busy, answers["stop"] = "connect", {**ended, "generation": 7}
    await stop("Nothing was running", "Again")
    require(not window._busy and window._can_start_paper(), "After STOP a sign-in still holds up play money")
    window._busy, window._last_worker_status, answers["stop"] = "", {}, WorkerNotRunning()
    with contextlib.closing(WorkerControlStore(directory / "grande_alpha.db")) as control:
        control.review(**dict.fromkeys(("account", "scope_digest", "candidate_path", "authorization_path", "earnings_database"), "x"), poll_seconds=5)
        control.start("x")
    # A frozen worker does not answer. STOP is on disk long before that is known, so that the worker finds it when it wakes.
    awake = asyncio.Event()

    async def frozen(*_args, **_options):
        await awake.wait()
        return ended

    window._request = frozen
    window.stop_button.click()
    with contextlib.closing(WorkerControlStore(directory / "grande_alpha.db")) as control:
        at = perf_counter()
        while control.current().running and perf_counter() - at < 10:
            await asyncio.sleep(.02)
        require(window._tasks and not control.current().running, "STOP waits for a frozen worker before it is saved")
        awake.set()
        while window._tasks:
            await asyncio.gather(*window._tasks, return_exceptions=True)
        control.start("x")
    window._request = request
    window._apply_disconnected_status(disconnected_worker_status(directory, absent=True))
    require("Nobody is watching" in window.desk.situation.spoken, f"A session whose worker is gone is told as {window.desk.situation.spoken!r}")
    await stop("Stopped", "Try play money")

    async def late(*_args, **_options):  # Windows needs half a second to know that no worker is there.
        await asyncio.sleep(.6)
        raise WorkerNotRunning

    async def slow(*_args, **_options):
        with contextlib.closing(WorkerControlStore(directory / "grande_alpha.db")) as control:
            number = control.stop().generation
        await asyncio.sleep(.6)
        return {**ended, "generation": number}

    window._request = late
    await stop("Nothing was running", "Try play money")
    with contextlib.closing(WorkerControlStore(directory / "grande_alpha.db")) as control:
        window._apply_status({**ended, "generation": control.current().generation})
    window._request = slow
    await stop("Nothing was running", "Again")
    window._closing = True
    window.close()


def _faults(window) -> list[str]:
    """What is cut, scrolls sideways or has no name for a screen reader."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QAccessible
    from PySide6.QtWidgets import QAbstractButton, QAbstractScrollArea, QLabel, QScrollBar, QWidget

    faults = []
    for part in window.findChildren(QWidget):
        if part.window() is not window or not part.isVisible():
            continue
        text = part.text() if isinstance(part, (QAbstractButton, QLabel)) else ""
        wraps = isinstance(part, QLabel) and part.wordWrap()
        low = wraps and part.height() < part.heightForWidth(part.width()) - 1
        if text not in {"", "STOP"} and (low or part.width() < part.minimumSizeHint().width() - 1):
            faults.append(f"{text!r} is cut")
        if isinstance(part, QAbstractScrollArea) and part.horizontalScrollBar().maximum() > 0:
            faults.append(f"{part.accessibleName()!r} scrolls sideways")
        if part.focusPolicy() != Qt.FocusPolicy.NoFocus and not isinstance(part, QScrollBar) and not part.objectName().startswith("qt_"):
            told = QAccessible.queryAccessibleInterface(part)
            if told is None or not told.text(QAccessible.Text.Name):
                faults.append(f"{type(part).__name__} has no name")
    return faults


def _choose_file(window, name: str = ""):
    """Type a name into the window for files that this one opened, and press its button."""
    from PySide6.QtWidgets import QApplication

    from grande_alpha.ui.file_window import FileWindow

    files = [part for part in window.findChildren(FileWindow) if part.isVisible()][0]
    if name:
        files._name.setText(name)
    files.accept()
    QApplication.processEvents()
    return files


def check_rules(directory) -> None:
    """A wrong number or file changes no rule, a draft is never lost, and only Use takes it over."""
    from PySide6.QtWidgets import QApplication

    from grande_alpha.strategy.registry import STRATEGIES, strategy_catalog
    from grande_alpha.ui import strategy_picker
    from grande_alpha.ui.file_window import ask_file
    from grande_alpha.ui.strategy_picker import StrategyPicker

    picker, path, broken, named = StrategyPicker(empty=("None", "Fixture")), directory / "rule.json", directory / "broken.json", []
    picker.data_dir = directory  # Alone, it is its own main window.
    picker.show()
    picker.edit.click()
    window = picker._editor
    require(list(window.buttons) == [None, *(name for name in STRATEGIES if name != "cash"), "cash"], "The rule window hides a rule")
    window.buttons["ema_momentum"].click()
    window.details_button.click()
    for key, wrong, told in (("fast_ema", "x", "Fast average"), ("fast_ema", "21", "Fast average"), ("trend_threshold_bps", "1,000", "use a point")):
        kept = window.fields[key].text()
        window.fields[key].setText(wrong)
        window.use_button.click()
        require(window.isVisible() and told in window.status.text() and picker.profile is None, f"{wrong} was taken for {key}: {window.status.text()!r}")
        window.fields[key].setText(kept)
    window.fields["fast_ema"].setText("7")
    window.save_button.click()
    _choose_file(window, "rule")
    require("Press Use" in window.status.text() and picker.profile is None, f"Saving a draft says {window.status.text()!r}")
    ask_file(window, "Fixture", directory / "CAPITALS.JSON", "Rule (*.json)", lambda target, _over: named.append(target.name), save=True)
    _choose_file(window)
    require(named == ["CAPITALS.JSON"], f"An ending in capitals is doubled: {named}")
    saved = path.read_bytes()
    window.fields["fast_ema"].setText("9")
    window.save_button.click()
    files = _choose_file(window, "rule.json")
    require(files.isVisible() and path.read_bytes() == saved, "A file was replaced without a question")
    files.accept()
    require(b'"fast_ema": 9' in path.read_bytes(), "Replace did not replace the file")
    path.write_bytes(saved)
    picker.hide()
    require(not window.isVisible(), "A rule window stays without its page")
    picker.show()
    require(picker._editor is window and window.isVisible() and window.fields["fast_ema"].text() == "9", "An open draft was thrown away")
    window.details_button.click()
    require("changed" in window.buttons["ema_momentum"].text(), "A changed rule looks like the one it came from")
    window.details_button.click()
    window.reset_button.click()
    require(window.fields["fast_ema"].text() == "8" and "changed" not in window.told.text(), "Defaults did not set the rule back")
    broken.write_text(saved.decode().replace('"fast_ema": 7', '"fast_ema": 7, "code": 1'))
    window.details_button.click()
    for chosen, told in ((broken, "this is not a rule of GRANDE"), (path, "not in use yet")):
        window.load_button.click()
        _choose_file(window, chosen.name)
        require(told in window.status.text() and picker.profile is None, f"Loading {chosen.name} says {window.status.text()!r}")
    require(picker.resume_edit() and "First press Use" in window.status.text(), "A start behind an open draft says nothing")
    window.use_button.click()
    require(picker.profile.config.fast_ema == 7 and picker.title_label.text() == "Two averages, changed", "Use did not take the loaded rule")
    picker.close()
    # Real money: only the rules for it, each with what past prices say about it.
    rules = [rule | {"live": rule["profile"]["name"] != "ema_momentum"} for rule in strategy_catalog()]
    with patch.object(strategy_picker, "strategy_catalog", lambda: rules):
        picker = StrategyPicker(night=True)
        picker.data_dir = directory
        picker.edit.click()
    window = picker._editor
    window.load(path)
    require("ema_momentum" not in window.buttons and "paper only" in window.status.text(), "The broker setup offers a rule that is for paper only")
    window.buttons["cash"].click()
    told = window.line_of_choice.text()
    require(strategy_picker.evidence(window._profile()) in told and "Ten years" not in told, f"The broker setup hides what past prices say: {told!r}")
    window.reject()
    QApplication.processEvents()


def check_limits(window) -> None:
    """A saved setup says only what is true for it, and one whose rule has changed opens as a draft."""
    from PySide6.QtTest import QTest

    from grande_alpha.execution.candidate_profile import example_candidate, validate_candidate
    from grande_alpha.strategy.registry import strategy_profile
    from grande_alpha.ui.session_components import review_text

    setup, path = window.setup_dialog, window.data_dir / "limits.json"
    rule = strategy_profile("qqq_momentum")

    def load(symbols, version=1, **more):
        document = example_candidate()
        document["scope"] |= {"account_number": "FIXTURE", "allowed_symbols": symbols, **more}
        document |= {"schema_version": 2, "strategy": rule.as_dict() | {"version": version}}
        path.write_text(json.dumps(document), encoding="utf-8")
        window._load_candidate(path)

    window._apply_status({**READY, "scope_digest": ""})
    setup.accounts = ["••••1234"]
    window._show_setup("broker")
    for symbols, named in ((["AAPL"], False), (["TQQQ", "AAPL"], True)):
        load(symbols)
        terms = review_text({"allowed_symbols": symbols, "strategy": rule.as_dict(), "strategy_label": rule.label})
        ended = review_text({"allowed_symbols": symbols, "can_buy": False})
        require("buys nothing before it ends" in ended and "buys nothing" not in terms, "The terms name what a session buys that buys nothing")
        require(window._candidate_ready and all((rule.rule.label in text) is named for text in (window.candidate_limits.text(), setup.note.text(), terms)),
                f"A setup for {symbols} names the wrong rule: {window.candidate_limits.text()!r}")
    # What the check would refuse is named at once, and not offered to it.
    for symbols, more, name in ((["QQQ"], {}, "Funds"), (["TQQQ"], {"max_orders": 1_000_000}, "Orders a day"), (["TQQQ"], {"expires_at": "soon"}, "Until")):
        load(symbols, **more)
        require(setup.line.text() == f"Check this value: {name}" and not window._candidate_ready, f"A setup for {symbols} with {more} says {setup.line.text()!r}")
    path.write_text("not a setup", encoding="utf-8")
    window._load_candidate(path)
    require(window.setup_banner.text() == "This is not a setup of GRANDE", f"A wrong file says {window.setup_banner.text()!r}")
    require((setup.large.text(), setup.line.text(), window.new_candidate_button.objectName()) == ("Your limits", "Setup could not be read", "primary"),
            f"A damaged file has no way out: {setup.large.text()}, {setup.line.text()}")
    load(["TQQQ"], version=0)
    require((setup.large.text(), setup.line.text()) == ("Choose a rule", "Yours has changed") and window.edit_candidate_button.isEnabled() and not window._candidate_ready,
            f"A setup with an older rule says {setup.line.text()!r}")
    window.edit_candidate_button.click()
    editor = window._candidate_editor
    editor.hide()
    window._refresh_controls()
    require(window.edit_candidate_button.isVisible() and window.edit_candidate_button.isEnabled(), "The page is stuck behind an open form")
    window.edit_candidate_button.click()
    require(window._candidate_editor is editor and editor.isVisible(), "An open form cannot be brought back")
    editor.save_button.click()
    require(editor.isVisible() and editor.status.text() == "Not saved. Rule: choose one", "An older rule was swapped without a word")
    editor.inputs["max_order_usd"].setText("$1,000")
    editor.strategy.set_profile(rule)
    editor.save_button.click()
    require(editor.status.text() == "Not saved. Per order: write it without a comma", f"1,000 is refused with {editor.status.text()!r}")
    editor.inputs["max_order_usd"].setText("$10")
    editor.inputs["account_number"].setText("4821")
    editor.save_button.click()
    require(editor.status.text() == "Not saved. Account: enter the whole number", f"Four digits are taken for an account: {editor.status.text()!r}")
    editor.inputs["account_number"].setText("FIXTURE")
    spread, kept = editor.policy_inputs["max_spread_bps"], editor.policy_inputs["max_spread_bps"].text()
    spread.setText("5000")
    editor.save_button.click()
    require(editor.status.text() == "Not saved. Rule's spread (0.01%): enter at most 1,000" and editor.focusWidget() is spread,
            f"A limit of the rule is refused with {editor.status.text()!r}")
    spread.setText(kept)
    window.setup_file.write_text("the terms of a session", encoding="utf-8")
    with patch.object(editor, "in_use", lambda: True):
        editor.save_button.click()
    require("A session uses this file" in editor.status.text() and window.setup_file.read_text() == "the terms of a session",
            f"Save replaced the limits of a running session: {editor.status.text()!r}")
    editor.save_button.click()  # It asks for no file.
    require(window._candidate_ready and window.candidate_edit.text() == str(window.setup_file) and not editor.isVisible()
            and validate_candidate(json.loads(window.setup_file.read_text()))[-1] == rule, "The setup with its new rule was not saved and opened")
    again = type(window)(window.data_dir, auto_probe=False)
    again.status_timer.stop()
    require(again._candidate_ready, "The saved limits are forgotten at the next start")
    approval = window.data_dir / "approval.json"  # Limits that Save wrote after the approval of another file are opened, older ones are not.
    approval.write_text("{}", encoding="utf-8")
    with patch("grande_alpha.ui.session_window.open_records") as records:
        records.return_value.__enter__.return_value.execute.return_value.fetchone.return_value = (path, approval)
        for later, limits in ((-9, window.setup_file), (9, path)):
            os.utime(approval, (window.setup_file.stat().st_mtime + later,) * 2)
            require(again._last_limits() == limits, f"The next start opens {again._last_limits().name}, not {limits.name}")
    again._closing = True
    again.close()
    window.setup_file.unlink()
    path.write_text(json.dumps(example_candidate()), encoding="utf-8")
    window._load_candidate(path)
    require((setup.large.text(), setup.line.text()) == ("Not complete yet", "Account and funds missing"), f"Limits that are not complete say {setup.line.text()!r}")
    before = window.poll_seconds.value()
    window.poll_seconds.selectAll()
    QTest.keyClicks(window.poll_seconds, "1,000")
    window.poll_seconds.interpretText()
    require(window.poll_seconds.value() == before, f"1,000 seconds became {window.poll_seconds.value()}")
    window._candidate_document, window._candidate_ready = None, False
    setup.hide()


async def check_session(window, sent) -> None:
    """The approved terms stay, the keyboard gets everywhere, and STOP waits for nothing."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from grande_alpha.execution.candidate_profile import example_candidate
    from grande_alpha.ui.approval import StartApprovalDialog
    from grande_alpha.ui.file_window import FileWindow

    setup, path, other = window.setup_dialog, window.data_dir / "limits.json", window.data_dir / "other.json"
    for file, most in ((path, 100), (other, 900)):
        document = example_candidate()
        document["scope"] |= {"account_number": "FIXTURE", "allowed_symbols": ["TQQQ"], "max_exposure_usd": most, "max_daily_notional_usd": 900}
        file.write_text(json.dumps(document), encoding="utf-8")
    window._apply_status({**READY, "scope_digest": ""})
    window._load_candidate(path)
    window._show_setup("broker")
    # Whoever closed the sign-in page can begin again, and nothing of the first one is told any more.
    asked: list[asyncio.Future] = []

    async def signing_in(operation, _payload, **_options):
        if operation != "connect":
            return {**READY, "scope_digest": ""}
        asked.append(asyncio.get_running_loop().create_future())
        return await asked[-1]

    window._apply_status({**READY, "connected": False, "scope_digest": ""})
    with (patch.object(window, "_request", signing_in), patch.object(window, "_launcher"), patch.object(window, "_client"),
          patch.object(window, "_show_error") as told):
        rounds = []
        for number in (1, 2):
            rounds.append(asyncio.create_task(window._connect()))
            async with asyncio.timeout(5):
                while len(asked) < number:
                    await asyncio.sleep(.01)
            require(window.connect_button.isEnabled() and window.connect_button.text() == "Sign in again", "A closed sign-in page left nothing to press")
        asked[0].set_exception(RuntimeError("fixture"))
        await rounds[0]
        require(window._busy == "connect" and not told.called, "The sign-in that was given up ended or alarmed the new one")
        asked[1].set_result({"accounts": [{"masked": "FIXTURE", "agentic_allowed": True}]})
        await rounds[1]
        require(not window._busy and not told.called and window.setup_dialog.accounts == ["FIXTURE"], "The second sign-in did not count")
        # The second one fails before it reaches the worker, and then the first page is used after all.
        first = asyncio.create_task(window._connect())
        async with asyncio.timeout(5):
            while len(asked) < 3:
                await asyncio.sleep(.01)
        shown = []
        with patch.object(window, "_launcher", side_effect=lambda *_args, **_options: (
                shown.append((window.connect_button.isEnabled(), window.connect_button.text())), 1 / 0)):
            await window._connect()
        asked[2].set_result({"accounts": []})
        await first
        require(shown == [(False, "Connecting…")], f"While the worker starts the button says {shown}")
        require(not window._busy, "A sign-in that was given up left the window busy")
        window.setup_dialog.accounts = ["FIXTURE"]
    # An open approval comes back instead of a new sign-in.
    review = {"account": "FIXTURE", "scope_digest": "a", "generation": 2, "limits": {"max_exposure_usd": 100}}
    window._review_result, window._approval_dialog = review, StartApprovalDialog(window, review)
    require({"You can lose all of it.", "STOP does not sell."} <= set(window._approval_dialog._risks), "The approval hides what can happen")
    for can_buy, told in ((True, "Buys up to $100"), (False, "Buys nothing before it ends")):
        dialog = StartApprovalDialog(window, review | {"can_buy": can_buy})
        shown = f"{dialog.lead.text()} {dialog.large.text()} {dialog.line.text()}"
        require(shown.startswith(told), f"An approval whose rule {'can' if can_buy else 'cannot'} buy in its time says {shown}")
        dialog.deleteLater()
    sent.clear()
    await window._connect()
    require(window._approval_dialog.isVisible() and "connect" not in sent, "Connect goes on behind an open approval, which then starts nothing")
    window._approval_dialog.reject()
    window._approval_dialog = None
    # No other file takes the place of the terms that run.
    window._render_review(review)
    terms = window.review_summary.toPlainText()
    window._choose_candidate()
    now = datetime.now(UTC).isoformat()
    window._apply_status(live(at=now) | {"scope_digest": "a", "account": "FIXTURE"})
    window._load_candidate(other)
    setup.show_details(True)
    require(not [part for part in setup.findChildren(FileWindow) if part.isVisible()] and window.review_summary.isVisible()
            and window.review_summary.toPlainText() == terms and not window.candidate_limits.isVisible() and window.candidate_edit.text() == str(path),
            "Another file takes the place of the terms that run")
    setup.show_details(False)
    require("wait for the next session" in setup.note.text(), f"New limits are put aside without a word: {setup.note.text()!r}")
    window._apply_status(live(at=now) | {"scope_digest": "b", "account": "FIXTURE"})
    require(not window.review_summary.toPlainText(), "The terms of an ended session stand beside another one")
    window._apply_status({**READY, "scope_digest": ""})
    require(window.candidate_edit.text() == str(other), "Limits saved while a session ran are forgotten")
    window._busy = "read"  # The end of Connect.
    window._load_candidate(path)
    window._busy = ""
    require(window.candidate_edit.text() == str(path), "Limits saved while the account is read are dropped")
    # What the rule waits for stands in Details while it waits, and never where nothing can be bought anyway.
    waits = {"rule_state": "not_today", "rule_note": "Fixture reason. Tomorrow again"}
    for cover, more, told in ((waits, {}, ("No buying today", "Fixture reason")), ({"rule_state": "ready"}, {}, ("Watching", "Nothing held")),
                              (waits, {"running": False, "phase": "Stopped"}, None)):
        window._apply_status({**live(cover=cover), "scope_digest": "a", "account": "FIXTURE", **more})
        window._day = {"approval": {"expires_at": now}}
        window._refresh_controls()
        said, shown = dict(line[:2] for line in window.facts._lines).get("Signal"), (setup.large.text(), setup.line.text())
        require(told is None or shown == told, f"The page of a running session says {shown}")
        require(("Approved until" in dict(line[:2] for line in window.facts._lines)) is (told is not None), "Details name an approval after STOP, or none before")
        require(said == (waits["rule_note"] if told and told[0] == "No buying today" else None), f"Details say of the rule {said!r} beside {shown}")
    for phase in ("Running", "Waiting for market", "Connected"):  # Then the market closes, and then comes STOP.
        window._apply_status({**live(phase=phase, cover={"signal": "Fixture signal"}), "running": phase != "Connected"})
        require(bool(window.coverage._lines) is (phase == "Running"), f"{phase}: Details show the signal {window.coverage._lines}")
    window._day = {"used": {"orders": 6, "traded": 60}, "limits": SPENT["limits"]}
    used = {name: value for name, value, *_share in window._live_facts({}, "") if name.endswith("today")}
    require(used == {"Traded today": "$60 of $200", "Orders today": "6, only sales after 5"}, f"What is used up is told as {used}")
    window._apply_status({**READY, "scope_digest": ""})
    # Tab goes round the whole page, and in the rule window it does not begin at STOP.
    window._show_setup("paper")
    window.paper_strategy.edit.click()
    rules = window.paper_strategy._editor
    seen = {}
    for part, presses in ((setup, 12), (rules, 1)):
        part.activateWindow()
        QApplication.processEvents()
        seen[part] = set()
        for _ in range(presses):
            QTest.keyClick(part.focusWidget() or part, Qt.Key.Key_Tab)
            seen[part].add(part.focusWidget())
    require({setup.amount, setup.source, setup.stop_button} <= seen[setup], "Tab does not reach everything on the Paper page")
    require(rules.stop_button not in seen[rules], "In the rule window the first Tab lands on STOP")
    rules.reject()
    setup.show_details(True)
    require(not any(part.isEnabled() for part in (setup.amount, setup.source, setup.rule.edit)), "Keys change what lies under the details")
    setup.show_details(False)
    require(setup.amount.isEnabled(), "The amount stays locked after the details")
    sent.clear()
    window.desk.menu.click()
    QTest.keyClick(window.menu, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    await asyncio.gather(*window._tasks)
    window.menu.close()
    require("stop" in sent, "An open menu keeps the keys of STOP")
    # A worker that is frozen while GRANDE exits: the stop is saved at once, and STOP still answers.
    frozen, answer, saved = asyncio.Event(), window._request, []

    async def request(operation, payload, **options):
        if operation == "shutdown":
            await frozen.wait()
        return await answer(operation, payload, **options)

    sent.clear()
    with patch.object(window, "_request", request), patch.object(window, "_write_durable_stop_fence", lambda: saved.append("stop") or {}):
        window._begin_stop_and_exit()
        await asyncio.sleep(.1)
        window.stop_button.click()
        await asyncio.sleep(.1)
        require(saved and sent == ["stop"], f"While GRANDE exits, STOP saved {saved} and sent {sent}")
        frozen.set()
        await asyncio.gather(*window._tasks)
    if window._exit_warning_box is not None:
        window._exit_warning_box.accept()
    window._stop_requested = window._exit_in_flight = window._stop_in_flight = False
    # Every thread that other work can have is taken.
    gate = threading.Event()
    held = [asyncio.create_task(asyncio.to_thread(gate.wait, 9)) for _ in range(40)]
    await asyncio.sleep(0)
    client, window._client = window._client, SimpleNamespace(request=lambda operation, _payload, **_options: {"operation": operation})
    try:
        with patch.object(window, "_write_durable_stop_fence", dict):
            for stop in (type(window)._request(window, "stop", {}), window._durable_stop_fallback()):
                await asyncio.wait_for(stop, 3)
    except TimeoutError:
        raise RuntimeError("STOP waits for the work of other windows") from None
    finally:
        gate.set()
        await asyncio.gather(*held)
    window._client, window._candidate_document, window._review_result = client, None, None
    window._candidate_ready = False
    setup.hide()


def check_sums(directory) -> None:
    """A sum is never cut, however large it is, however small the window and however large the text of Windows."""
    from PySide6.QtWidgets import QApplication

    from grande_alpha.execution.candidate_profile import example_candidate
    from grande_alpha.ui.approval import StartApprovalDialog
    from grande_alpha.ui.candidate_editor import usd
    from grande_alpha.ui.session_window import SessionWindow
    from grande_alpha.ui.trade_history import TradeHistoryDialog

    path, told = directory / "sums.json", [usd(value) for value in (.001, 99.999, 2.5, .1 + .2, 1e6)]
    require(told == ["$0.001", "$99.999", "$2.50", "$0.30", "$1,000,000"], f"Sums are rounded to {told}")
    for scale in (1, 2, 2.25):
        with _text_size(scale):
            window = SessionWindow(directory, auto_probe=False)
            window.status_timer.stop()
            window._apply_status({**READY, "scope_digest": ""})
            setup = window.setup_dialog
            setup.accounts = ["••••1234"]
            for most, at in (("25000.50", NOW), ("9999999.99", NOW.replace(hour=5))):  # In the light of noon and of midnight.
                lit = patch("grande_alpha.ui.setup_window.utc_now", return_value=at)
                lit.start()
                document = example_candidate()
                document["scope"] |= {"account_number": "FIXTURE", "allowed_symbols": ["TQQQ"], "max_exposure_usd": float(most), "max_daily_notional_usd": 1e7}
                path.write_text(json.dumps(document), encoding="utf-8")
                window._load_candidate(path)
                window.paper_initial_cash.setText(most)
                approval = StartApprovalDialog(window, {"scope_digest": "a" * 64, "limits": document["scope"], "allowed_symbols": ["TQQQ"]})
                approval.show()
                for page, part in (("", approval), ("broker", setup), ("paper", setup)):
                    if page:
                        window._show_setup(page)
                    for width in (350, 560):
                        part.resize(width, 700)
                        QApplication.processEvents()
                        shown = setup.amount if page == "paper" else part.large
                        require(shown.text().replace("$", "").replace(",", "") == most and not (faults := _faults(part) + _faint(part))
                                and shown.fontMetrics().horizontalAdvance(shown.text()) <= shown.visibleRegion().boundingRect().width(),
                                f"{shown.text()} is cut on {page or 'the approval'} at {width} with text x {scale}: {faults}")
                approval.reject()
                lit.stop()
            trades = TradeHistoryDialog(window)
            trades.show()
            for size in ((350, 650), (700, 700), (1100, 740), (1440, 900)):
                trades.resize(*size)
                trades._say("+$19,852.80", "You, from sold shares, after costs. 8 holdings still held, not counted", "+$93.48", "the same money in QQQ",
                            "Some trades are left out. Too few trades to judge", ["2025-03", "2025-04"], [(9, 1), (-3, 2)])
                trades._place()
                months = trades.month_names if trades.scene.place()["months"] else trades.details_button  # Without room there are none.
                texts = [part for part in (trades.large, trades.line, trades.other, trades.other_line) if part.isVisible()]
                require(not (crowded := [part.text() for part in texts if _ink(part).intersects(_ink(trades.note))]),
                        f"The note of Trades lies on {crowded} at {size} with text x {scale}")
                require(max(_ink(part).bottom() for part in (*texts[1:], trades.note)) <= months.y(),
                        f"The words of Trades reach the months or buttons at {size} with text x {scale}")
            trades._tell({"totals": {"sale_days": 0}, "complete": True, "open": [{"symbol": "TQQQ", "quantity": part} for part in (.125, .25)]}, [])
            require(trades.line.text() == "0.375 TQQQ still held", f"Of one fund in two accounts Trades says {trades.line.text()!r}")
            window._closing = True
            window.close()


async def check_compare(window) -> None:
    """The size of the bars comes from the prices, an edited rule is never adapted, and the result stands beside that of QQQ."""
    from PySide6.QtWidgets import QApplication

    from grande_alpha.strategy.registry import strategy_profile
    from grande_alpha.ui import strategy_comparison

    compare, asked = strategy_comparison.StrategyComparisonDialog(window), []
    compare.show()
    compare._ready(window.data_dir / "gone.json")
    compare.start()
    await compare._task
    require(compare.status.text() == compare.line.text() == "This file is gone", f"Prices that are gone say {compare.status.text()!r}")
    compare._ready(window.data_dir / "prices_1m_fixture.json")  # Its name is wrong.

    def result(_bundle, *, profile, cancelled):
        asked.append(profile)
        rows = [{"strategy": rule.name, "profile": rule.as_dict(), "return_pct": 2.97, "max_drawdown_pct": 1, "round_trips": 31,
                 "rejection_reasons": ["Fixture reason"]} for rule in (strategy_profile("cash"), profile)]
        return {"candidates": rows, "dataset": {"sessions": 60, "interval": "5m"}, "blockers": ["Fixture blocker"],
                "split": {"development_start": "2026-08-03", "development_end": "2026-08-31"}, "selected_for_holdout": profile.name,
                "holdout": {"base": {"return_pct": 2.97}, "passed": True}, "benchmarks_pct": {"holdout": {"QQQ": 8.26}}}

    with patch.object(strategy_comparison, "load_strategy_dataset", lambda _path: SimpleNamespace(interval="5m")), \
         patch.object(strategy_comparison, "compare_strategies", result):
        compare.strategy._select("ema_momentum")
        compare.start()
        await compare._task
        require(asked[-1].interval_seconds == 300, "The bars were taken from the name of the file")
        require(all(text in compare.line.text() for text in ("+2.97%", "QQQ +8.26%")) and "$1,000" in compare.note.text() and "evening" in compare.note.text(),
                f"The comparison says {compare.line.text()!r}, {compare.note.text()!r}")
        for width in (350, 560, 1100):
            compare.resize(width, 700)
            QApplication.processEvents()
            require(not (faint := _faint(compare)), f"The comparison at {width} is hard to read: {faint}")
        compare.show_details(True)
        compare.table.selectRow(1)
        require("Fixture reason" in compare.status.text(), "Why a rule failed stands only in a tooltip")
        compare.strategy.set_profile(strategy_profile("ema_momentum", interval_seconds=60, fast_ema=7))
        compare.start()
        await compare._task
        require(len(asked) == 1 and "5-minute prices, the rule uses 1-minute" in compare.line.text(), f"Wrong bars are told as {compare.line.text()!r}")
    compare.reject()


def check_text_sizes() -> None:
    """With the larger text of Windows nothing is cut, covered or hard to read, and what can be lost stands beside the word to type."""
    from PySide6.QtWidgets import QApplication, QLabel, QWidget

    from grande_alpha.ui.approval import StartApprovalDialog
    from grande_alpha.ui.research_desk import ResearchDesk, live_view, paper_view

    review = {"account_masked": "••••4821", "allowed_symbols": ["TQQQ", "SQQQ"], "scope_digest": "a" * 64, "replaces_approval": True,
              "expires_at": (datetime.now(UTC) + timedelta(days=9)).isoformat(), "limits": {
                  "max_order_usd": 10, "max_exposure_usd": 100, "max_daily_loss_usd": 5, "max_daily_notional_usd": 200, "max_orders": 5}}
    large = review | {"allowed_symbols": ["TQQQ", "SQQQ", "AAPL", "MSFT", "NVDA", "META", "GOOGL", "AMZN"], "limits": {
        name: 9999999.99 for name in review["limits"]} | {"max_orders": 500}}
    quotes = {"opens_at": NOW.replace(hour=14, minute=30).isoformat(), "prices": [(60 * minute, 600 + minute / 50) for minute in range(200)]}
    owner = QWidget()
    for scale in (1, 1.25, 1.5, 2, 2.25):
        with _text_size(scale):
            desk = ResearchDesk()
            desk.show()
            for name, status, known, *_told in TABLE[::4]:
                found = situation(status, **{"now": NOW, **known})
                view = paper_view(status.get("research") or known["last"]["research"], trouble=found.trouble) if found.paper else live_view(
                    {"orders": []} | (known.get("day") or {}) | quotes, None, NOW, running=status.get("running") is True, light=found.light)
                for size in ((round(195 + 195 * scale), 780), (700, max(500, round(210 + 210 * scale))), (1120, 780)):  # The least sizes grow too.
                    desk.resize(*size)
                    desk.tell(found, view, team=found.paper or not found.trouble and not status.get("running"))
                    require(desk.large.sizeHint().width() <= desk.large.width() and desk.mark.geometry().right() < desk.menu.x(),
                            f"{name} is cut off at {size} with text x {scale}")
                    QApplication.processEvents()
                    shown = [part for part in (*desk.names.values(), desk.first, desk.action, desk.details, desk.trades, desk.live, desk.stop) if not part.isHidden()]
                    require(not (wrong := _crowded(desk, shown) or _faint(desk)), f"{name} at {size} with text x {scale}: {wrong}")
            desk.close()
            for asked, size in ((review, (560, 760)), (review, (0, 0)), (large, (0, 0))):  # No window is smaller than its least size.
                dialog = StartApprovalDialog(owner, asked)
                dialog.show()
                dialog.resize(*size)
                QApplication.processEvents()
                below = [dialog.risk, dialog.prompt, dialog.entry, dialog.approve_button, dialog.details_button, dialog.back_button, dialog.stop_button]
                require(all(part.isVisible() for part in below) and not (wrong := _crowded(dialog, below) or _faint(dialog)), f"Approval x {scale}: {wrong}")
                risk, terms = dialog.risk, dialog.column.widget()
                require("You can lose all of it." in risk.text().replace("\xa0", " ") and risk.height() >= risk.heightForWidth(risk.width())
                        and not dialog.column.isAncestorOf(risk) and dialog.column.geometry().bottom() < risk.y() < risk.geometry().bottom() <= dialog.entry.geometry().bottom(),
                        f"What can be lost does not stand beside the word to type at {size} with text x {scale}")
                require(dialog.column.geometry().bottom() < dialog.entry.y() and dialog.column.horizontalScrollBar().maximum() == 0
                        and dialog.column.verticalScrollBar().maximum() >= terms.height() - dialog.column.viewport().height(),
                        f"Terms of the approval are out of reach at {size} with text x {scale}")
                for label in terms.findChildren(QLabel):
                    needed = label.heightForWidth(label.width()) if label.wordWrap() else label.sizeHint().height()
                    require(label.height() >= needed and label.width() >= label.minimumSizeHint().width() and terms.rect().contains(label.geometry()),
                            f"The approval cuts {label.text()!r} at {size} with text x {scale}")
                dialog.close()
