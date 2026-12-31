"""The trading day and the days before it as GRANDE recorded them, for the phone and the desktop. Robinhood's own records prevail.

Everything here only reads. A missing file is an answer without its part and is never created.
"""

from __future__ import annotations

import json
import math
import sqlite3
from collections import defaultdict
from contextlib import closing, suppress
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

from grande_alpha.configuration.json_inputs import load_json
from grande_alpha.data.earnings_feed import MAX_PRICE_SPREAD_BPS
from grande_alpha.domain.clock import utc_now
from grande_alpha.domain.policy import (
    EASTERN,
    market_stretch,
    next_opening,
    session_bounds,
    trading_date,
    trading_day_began,
)
from grande_alpha.execution.candidate_profile import validate_candidate
from grande_alpha.execution.equity_ledger import (
    Holding,
    counted_dollars,
    for_the_night,
    night_order_ends,
    night_orders,
    replay_fills,
    used_up,
)
from grande_alpha.execution.mixed_engine import NIGHT_ORDER_LIFE, mixed_candidate_digest
from grande_alpha.strategy.mixed_portfolio import ETFS, RESIDUE_USD

PRICE_STEP = 180  # Seconds. A regular day of 6.5 hours then has at most 130 prices, and a night of 17.5 hours 350.
CLOSING = timedelta(minutes=10)  # A price this shortly before the regular close stands for the closing price.
OLDER_ORDERS = 50  # How many a look at earlier days brings at once.


def open_records(directory: Path, name: str = "grande_alpha.db") -> closing[sqlite3.Connection]:
    """GRANDE's own records, only for reading."""
    db = sqlite3.connect(f"{(directory / name).resolve().as_uri()}?mode=ro", uri=True, timeout=5)
    db.row_factory = sqlite3.Row
    return closing(db)


def day_began() -> str:
    """When this trading day began, as the records write a time."""
    return trading_day_began(utc_now()).astimezone(UTC).isoformat()


def shown_since(day: dict) -> str:
    """From when on the orders and checks of a day are shown. A night begins before its trading day does, and its picture needs them all."""
    return min(day["began_at"], day["starts_at"] or day["began_at"])


def loss_stop(db: sqlite3.Connection, account: str, shown: date | None = None) -> dict | None:
    """What the last loss stop still holds back: all buying of its day, then buying until its pause ends or is cleared.

    `today` is the trading day of this moment, or the one that is `shown` when that is an earlier one."""
    row = db.execute("SELECT loss_day,paused_at,eligible_at,cleared_at FROM loss_recovery WHERE account_number=?", (account,)).fetchone()
    if row is None:
        return None
    day, at, until, cleared_at = row
    now = utc_now()
    today = day == (shown or trading_date(now, "all_day_hours")).isoformat()
    paused = cleared_at is None and (until is None or datetime.fromisoformat(until) > now)
    return {"at": at, "today": today, "paused": paused, "until": until} if today or paused else None


def _utc(at: datetime) -> str:
    """A time as the records write it."""
    return at.astimezone(UTC).isoformat()


def _date(began: str) -> date:
    """The date of the trading day that began then."""
    return trading_date(datetime.fromisoformat(began), "all_day_hours")


def _prices(directory: Path, starts_at: datetime, ends_at: datetime) -> tuple[list[list[float]], float | None]:
    """QQQ as GRANDE read it in this part of the market: [seconds since its start, price], the last one of every three minutes.
    Beside them the price at the regular close before it, from which its percentage counts, if GRANDE read one."""
    before = market_stretch(starts_at - timedelta(seconds=1), False)[0]
    closed = before.ends_at if before.kind == "day" else before.starts_at
    with open_records(directory, "market_v1.db") as db:
        prices = [[seconds, round(price, 4)] for seconds, price, _last in db.execute(
            "SELECT strftime('%s',quote_at)-strftime('%s',?1) AS seconds,mid,MAX(quote_at) FROM quote_samples "
            "WHERE symbol='QQQ' AND quote_at>=?1 AND quote_at<?2 AND spread_bps<=?3 "
            f"GROUP BY seconds/{PRICE_STEP} ORDER BY seconds",  # Beside MAX, SQLite takes the other columns from the same row.
            (_utc(starts_at), _utc(ends_at), MAX_PRICE_SPREAD_BPS))]
        base = db.execute("SELECT mid FROM quote_samples WHERE symbol='QQQ' AND quote_at>=? AND quote_at<? AND spread_bps<=? "
                          "ORDER BY quote_at DESC LIMIT 1", (_utc(closed - CLOSING), _utc(closed), MAX_PRICE_SPREAD_BPS)).fetchone()
    return prices, base and round(base["mid"], 4)


def _fills(db: sqlite3.Connection, account: str, before: str = "9999") -> tuple[list[dict], dict[str, float]]:
    """What the recorded fills leave, or left before a time, with its cost and whether a night order bought it. And what each
    sale brought after costs, beyond the average cost of its shares; not a number if more was sold than was recorded as bought."""
    held: dict[str, Holding] = {}
    results: dict[str, float] = defaultdict(float)
    for fill, was, now in replay_fills(db, account, before):
        held[fill["symbol"]] = now
        if fill["side"] == "sell":
            quantity = fill["quantity"]
            results[fill["ref"]] += quantity * fill["price"] - fill["fee"] - (was.cost * quantity / was.shares if quantity <= was.shares + 1e-6 else math.nan)
    return [{"symbol": symbol, "quantity": now.shares, "cost": now.cost, "at_night": now.at_night, "opened_at": now.opened_at}
            for symbol, now in sorted(held.items()) if round(now.shares, 6)], results


def _result(db: sqlite3.Connection, account: str, began: str) -> dict | None:
    """GRANDE's own result of the trading day that began then, from the table of the loss stop. None until a check has marked the holdings on it.

    `last_pnl` is all that the recorded fills have brought until its last mark, with the holdings at their bid. So no deposit and
    no changed setup moves it, and what happens between two marks counts to the day of the later one, as for the loss stop.
    `since` names the day of the earlier mark if GRANDE missed whole trading days with a holding: the result is then of all of them.
    `unsure` says that the day may only have been carried over, because what was held overnight had no usable price yet.
    """
    today = _date(began)
    days = db.execute("SELECT et_date,last_pnl FROM mixed_daily_pnl WHERE account_number=? AND et_date<=? "
                      "ORDER BY et_date DESC LIMIT 2", (account, today.isoformat())).fetchall()
    if not days or days[0]["et_date"] != today.isoformat():
        return None
    if len(days) == 1:  # The first day ever began at 0. Older fills without the row of their day would all count to today.
        older = db.execute("SELECT 1 FROM equity_v1_fills WHERE account=? AND executed_at<?", (account, began)).fetchone()
        return None if older else {"usd": days[0]["last_pnl"], "since": None, "unsure": False}
    before, usd = days[1]["et_date"], days[0]["last_pnl"] - days[1]["last_pnl"]
    held = any(item["cost"] > RESIDUE_USD for item in _fills(db, account, began)[0])
    next_day = next_opening(datetime.combine(date.fromisoformat(before), time(20), tzinfo=EASTERN)).date()
    return {"usd": usd, "since": before if held and next_day < today else None, "unsure": held and usd == 0}


def _lost(db: sqlite3.Connection, account: str, began: str) -> float | None:
    """What the loss stop has counted on that day, from its highest point. None until a check has marked it."""
    row = db.execute("SELECT peak_pnl-last_pnl FROM mixed_daily_pnl WHERE account_number=? AND et_date=?",
                     (account, _date(began).isoformat())).fetchone()
    return row and row[0]


def _orders(db: sqlite3.Connection, account: str, with_reasons: bool) -> tuple[list[sqlite3.Row], dict[str, list]]:
    """Every order that was sent, the oldest first, and why each went out."""
    why = {order["ref"]: order["reasons"] for (order,) in (
        (json.loads(payload),) for (payload,) in db.execute(
            "SELECT payload_json FROM receipts WHERE category='mixed_order'"))} if with_reasons else {}
    return db.execute(
        "SELECT i.ref,i.state,i.payload,d.submitted_at,d.notional,TOTAL(f.quantity) AS filled,"
        "TOTAL(f.quantity*f.price) AS paid FROM equity_v1_dispatch d JOIN equity_v1_intents i ON i.ref=d.ref "
        "LEFT JOIN equity_v1_fills f ON f.ref=d.ref WHERE i.account=? AND i.state NOT IN ('reserved','abandoned') "
        "GROUP BY d.ref ORDER BY d.submitted_at", (account,)).fetchall(), why


def _sells_by(holding: dict, days: float) -> str:
    """When the rule sells a fund even if QQQ does not turn, as long as the market is open then: at the opening after the night that
    bought it, or when its longest time is over."""
    opened = datetime.fromisoformat(holding["opened_at"])
    if holding["at_night"]:
        return _utc(next_opening(opened))
    due = opened + timedelta(days=days)
    return _utc(due if market_stretch(due, False)[0].kind == "day" else next_opening(due))


def _told(order: sqlite3.Row, results: dict[str, float], why: dict[str, list]) -> dict:
    """An order as the screens show it. `asked` are the shares of the whole order and `limit` its price at most or at least; an order in
    dollars has neither. `dollars` are those of the whole order until it has ended, then those it traded, while `quantity` and `price`
    are always those of its fills. Only a sale has a `result`, in dollars after costs. A night order is "over" when its trading day has
    ended, for then Robinhood has ended it, but nobody has seen how."""
    ticket, filled, result = json.loads(order["payload"]), order["filled"], results.get(order["ref"])
    state = {"terminal": "filled" if filled else "ended", "unknown": "unknown", "resolved_absent": "absent"}.get(order["state"], "open")
    if state == "open" and for_the_night(ticket) and night_order_ends(datetime.fromisoformat(order["submitted_at"])) <= utc_now():
        state = "over"
    return {"at": order["submitted_at"], "side": ticket["side"], "symbol": ticket["symbol"], "asked": ticket.get("quantity"), "limit": ticket.get("limit_price"),
            "dollars": order["paid"] if state == "filled" else order["notional"], "quantity": filled or None, "price": order["paid"] / filled if filled else None,
            "state": state, "result": None if result is None or math.isnan(result) else result, "night": for_the_night(ticket), "reasons": why.get(order["ref"], [])}


def _counted(sent) -> list[float]:
    """What each of these orders counts toward the limits of its day; a night order that ended unfilled is left out."""
    return [dollars for order in sent if (dollars := counted_dollars(order)) is not None]


def buying_is_over(directory: Path, scope) -> bool:
    """Whether today's orders or a loss stop leave this account nothing to buy with before the limits renew."""
    try:
        with open_records(directory) as db:
            sent, began, loss = _orders(db, scope.account_number, False)[0], day_began(), loss_stop(db, scope.account_number)
    except sqlite3.Error:  # Nothing was traded yet.
        return False
    sent = _counted(order for order in sent if order["submitted_at"] >= began)
    return (used_up(len(sent), sum(sent), scope.max_orders, scope.max_daily_notional_usd) or loss is not None and (
        loss["today"] or loss["until"] is None or datetime.fromisoformat(loss["until"]) >= scope.expires_at))


def _hours(now: datetime, night: bool) -> dict:
    """The trading day that is shown, and the part of the market that is drawn and that `prices`, `checks` and `orders` cover: the regular session,
    or the night while it is traded. Who trades by day only sees a finished day until midnight, although its limits have renewed at 8 PM."""
    noon = datetime.combine(trading_date(now, "all_day_hours" if night else "regular_hours"), time(12), tzinfo=EASTERN)
    opens_at, closes_at = session_bounds(noon, "regular_hours")
    current = market_stretch(now, night)[0]
    starts_at, ends_at = (current.starts_at, current.ends_at) if current.kind == "night" else (opens_at, closes_at)
    hours = {"opens_at": opens_at.isoformat(), "closes_at": closes_at.isoformat(), "starts_at": _utc(starts_at), "ends_at": _utc(ends_at)}
    return {"began_at": _utc(trading_day_began(noon)), **(hours if opens_at < closes_at else dict.fromkeys(hours))}


def blank_day() -> dict:
    """The hours of today, and nothing yet of what the records say."""
    now = utc_now()
    return {"now": now.isoformat(), **_hours(now, False), "next_opens_at": next_opening(now).isoformat(),
            "checks": [], "prices": [], "base": None, "orders": [], "held": [], "last_order_at": None, "night_order": None, "limits": None, "used": None,
            "approval": None, "poll_seconds": None, "account": None, "loss": None, "lost": None, "today": None}


def _reviewed(db: sqlite3.Connection) -> tuple[set[str], sqlite3.Row | None]:
    """The tables that exist, and what was reviewed last."""
    tables = {name for (name,) in db.execute("SELECT name FROM sqlite_master")}
    state = db.execute("SELECT * FROM worker_control WHERE id=1").fetchone() if "worker_control" in tables else None
    return tables, state if state is not None and state["account"] else None


def approved_setup(directory: Path, scope_digest: str) -> dict | None:
    """The setup of the reviewed session. None when its file is gone or no longer holds these terms: what may trade is then not known here."""
    with suppress(OSError, ValueError, KeyError, TypeError, sqlite3.Error), open_records(directory, "grande_alpha.db") as db:
        document = load_json(Path(_reviewed(db)[1]["candidate_path"]), max_bytes=65_536)
        if mixed_candidate_digest(*validate_candidate(document)) == scope_digest:
            return document
    return None


def _read_account(db: sqlite3.Connection, found: dict, night: bool | None) -> None:
    """Add to the day what the records say of the reviewed account. `night` is as for `read_day`."""
    (tables, state), now = _reviewed(db), utc_now()
    if state is None:
        return
    found["account"] = account = state["account"]
    days = None  # How long the approved rule holds a fund at most.
    with suppress(OSError, ValueError, KeyError, TypeError):  # The setup file may have been edited or removed since its review.
        setup = load_json(Path(state["candidate_path"]), max_bytes=65_536)
        scope = setup["scope"]
        found |= {"poll_seconds": state["poll_seconds"],
                  "approval": {name: scope[name] for name in ("starts_at", "expires_at")} | {"night": scope.get("night") is True},
                  "limits": {name: scope[name] for name in scope if name.startswith("max_")}}
        night = found["approval"]["night"] if night is None else night
        days = setup["allocation_policy"]["max_etf_holding_days"]
    if night:
        found |= _hours(now, True)
    if "equity_v1_fills" not in tables:
        return
    # Who trades by day only sees the finished day until midnight, and nothing of the next one, which began at 8 PM.
    began, shown = found["began_at"], _date(found["began_at"])
    ended = _utc(datetime.combine(shown, time(20), tzinfo=EASTERN))
    found |= {"loss": loss_stop(db, account, shown), "today": _result(db, account, began), "lost": _lost(db, account, began)}
    held, results = _fills(db, account)
    found["held"] = [item | {"sells_by": _sells_by(item, days) if days and item["symbol"] in ETFS else None} for item in held]
    sent, why = _orders(db, account, "receipts" in tables)
    tried = {(ticket := json.loads(order["payload"]))["symbol"]: ticket["side"] == "sell" and not order["filled"] and order["state"] in {"terminal", "resolved_absent"} for order in sent}
    for item in found["held"]:  # Whether the last order was a sale that failed.
        item["unsold"] = tried.get(item["symbol"], False)
    counted = _counted(order for order in sent if began <= order["submitted_at"] < ended)
    found |= {"last_order_at": sent[-1]["submitted_at"] if sent else None, "used": {"orders": len(counted), "traded": sum(counted)},
              "orders": [_told(order, results, why) for order in sent if shown_since(found) <= order["submitted_at"] < ended]}
    # Without a number nobody knows yet whether Robinhood has it; until then the check that looks for it says so.
    if waiting := next((order for order in night_orders(db, now, account) if order.open and order.order_id), None) if "equity_v1_night_orders" in tables else None:
        found["night_order"] = {
            "side": waiting.side, "symbol": waiting.symbol, "shares": waiting.rest, "price": waiting.limit_price, "at": _utc(waiting.submitted_at),
            # GRANDE ends it after its minute. If it cannot, Robinhood does at the end of the trading day.
            "asked": waiting.asked_at and _utc(waiting.asked_at), "waits_until": _utc(waiting.submitted_at + NIGHT_ORDER_LIFE), "until": _utc(waiting.until)}


def read_day(directory: Path, night: bool | None = None) -> dict:
    """The hours, prices, orders, holdings, limits, loss stop and result. Only the phone keeps a line of its checks and adds it.

    `night` is what the engine says of the night market once it is at work; without it, the approval decides which hours are drawn."""
    found = blank_day()
    if (directory / "grande_alpha.db").is_file():
        with open_records(directory) as db:
            _read_account(db, found, night)
    if found["starts_at"]:
        with suppress(sqlite3.Error):  # Orders and limits are shown also without prices.
            found["prices"], found["base"] = _prices(directory, *map(datetime.fromisoformat, (found["starts_at"], found["ends_at"])))
    return found


def older_orders(directory: Path, before: str) -> dict:
    """Up to 50 orders that were sent before a time, as those of the day but the latest first, and whether there are `more`."""
    until = _utc(datetime.fromisoformat(before))
    if not (directory / "grande_alpha.db").is_file():
        return {"orders": [], "more": False}
    with open_records(directory) as db:
        tables, state = _reviewed(db)
        if state is None or "equity_v1_fills" not in tables:
            return {"orders": [], "more": False}
        (sent, why), results = _orders(db, state["account"], "receipts" in tables), _fills(db, state["account"])[1]
    older = [order for order in reversed(sent) if order["submitted_at"] < until]
    return {"orders": [_told(order, results, why) for order in older[:OLDER_ORDERS]], "more": len(older) > OLDER_ORDERS}


def used_between(directory: Path, since: datetime, until: datetime) -> tuple[int, float]:
    """How many orders and dollars count toward the daily limits of the reviewed account for this time."""
    with suppress(sqlite3.Error), open_records(directory) as db:  # Nothing was traded yet.
        tables, state = _reviewed(db)
        if state is not None and "equity_v1_fills" in tables:
            sent = _counted(order for order in _orders(db, state["account"], False)[0] if _utc(since) <= order["submitted_at"] < _utc(until))
            return len(sent), sum(sent)
    return 0, 0.0


def filled_orders(directory: Path, since: datetime, until: datetime) -> list[dict]:
    """What was really bought and sold in this time, the oldest first. Before it comes the last purchase of whatever was held when it began.

    A purchase often takes several orders. Those of one kind that follow each other within ten minutes are one here, with the time of the first,
    as in the list of the app (`grouped` in state.js), so that both count alike.
    """
    began, ended = _utc(since), _utc(until)
    with open_records(directory) as db:
        tables, state = _reviewed(db)
        if state is None or "equity_v1_fills" not in tables:
            return []
        account = state["account"]
        sent, held, results = _orders(db, account, False)[0], _fills(db, account, began)[0], _fills(db, account)[1]
    found, before, last = [], None, None
    for order in (_told(order, results, {}) for order in sent):
        at, kind = datetime.fromisoformat(order["at"]), (order["symbol"], order["side"], bool(order["quantity"]))
        if kind == before and at - last <= timedelta(minutes=10):
            found[-1]["dollars"] += order["dollars"]
        else:
            found.append({key: order[key] for key in ("at", "symbol", "side", "dollars", "quantity")})
        before, last = kind, at
    filled = [order for order in found if order.pop("quantity")]
    bought = {order["symbol"]: order for order in filled if order["at"] < began and order["side"] == "buy"}
    return [*(bought[item["symbol"]] | {"dollars": item["cost"]} for item in held if item["cost"] > RESIDUE_USD and item["symbol"] in bought),
            *(order for order in filled if began <= order["at"] < ended)]
