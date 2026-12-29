"""Today at the stock exchange as GRANDE recorded it, for the phone and the desktop. Robinhood's own records prevail.

Everything here only reads. A missing file is an answer without its part and is never created.
"""

from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from contextlib import closing, suppress
from datetime import UTC, datetime
from datetime import time as clock_time
from pathlib import Path

from grande_alpha.configuration.json_inputs import load_json
from grande_alpha.data.earnings_feed import MAX_PRICE_SPREAD_BPS
from grande_alpha.domain.clock import utc_now
from grande_alpha.domain.policy import EASTERN, next_opening, session_bounds
from grande_alpha.strategy.mixed_portfolio import RESIDUE_USD

PRICE_STEP = 180  # Seconds. A regular day of 6.5 hours then has at most 130 prices.


def open_records(directory: Path, name: str = "grande_alpha.db") -> closing[sqlite3.Connection]:
    """GRANDE's own records, only for reading."""
    db = sqlite3.connect(f"{(directory / name).resolve().as_uri()}?mode=ro", uri=True, timeout=5)
    db.row_factory = sqlite3.Row
    return closing(db)


def day_began() -> str:
    """Midnight in New York, as the records write a time."""
    return datetime.combine(utc_now().astimezone(EASTERN).date(), clock_time(), tzinfo=EASTERN).astimezone(UTC).isoformat()


def loss_stop(db: sqlite3.Connection, account: str) -> dict | None:
    """What the last loss stop still holds back: all buying of its day, then buying until its pause ends or is cleared."""
    row = db.execute("SELECT loss_day,paused_at,eligible_at,cleared_at FROM loss_recovery WHERE account_number=?", (account,)).fetchone()
    if row is None:
        return None
    day, at, until, cleared_at = row
    now = utc_now()
    today = day == now.astimezone(EASTERN).date().isoformat()
    paused = cleared_at is None and (until is None or datetime.fromisoformat(until) > now)
    return {"at": at, "today": today, "paused": paused, "until": until} if today or paused else None


def _prices(directory: Path, opens_at: datetime, closes_at: datetime) -> list[list[float]]:
    """QQQ as GRANDE read it today: [seconds since the opening, price], the last one of every three minutes."""
    opened = opens_at.astimezone(UTC).isoformat()
    with open_records(directory, "market_v1.db") as db:
        return [[seconds, round(price, 4)] for seconds, price, _last in db.execute(
            "SELECT strftime('%s',quote_at)-strftime('%s',?1) AS seconds,mid,MAX(quote_at) FROM quote_samples "
            "WHERE symbol='QQQ' AND quote_at>=?1 AND quote_at<?2 AND spread_bps<=?3 "
            f"GROUP BY seconds/{PRICE_STEP} ORDER BY seconds",  # Beside MAX, SQLite takes the other columns from the same row.
            (opened, closes_at.astimezone(UTC).isoformat(), MAX_PRICE_SPREAD_BPS))]


def _held(db: sqlite3.Connection, account: str) -> list[dict]:
    """What the recorded fills leave, with its cost."""
    held: dict[str, list[float]] = defaultdict(lambda: [0., 0.])
    for fill in db.execute("SELECT symbol,side,quantity,price,fee FROM equity_v1_fills WHERE account=? "
                           "ORDER BY executed_at,execution_id", (account,)):
        shares, cost = held[fill["symbol"]]
        if fill["side"] == "buy":
            held[fill["symbol"]] = [shares + fill["quantity"], cost + fill["quantity"] * fill["price"] + fill["fee"]]
        else:
            left = max(0., shares - fill["quantity"])
            held[fill["symbol"]] = [left, cost * left / shares if shares else 0.]
    return [{"symbol": symbol, "quantity": shares, "cost": cost}
            for symbol, (shares, cost) in sorted(held.items()) if round(shares, 6)]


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


def buying_is_over(directory: Path, scope) -> bool:
    """Whether today's orders or a loss stop leave this account nothing to buy with until the next opening."""
    try:
        with open_records(directory) as db:
            sent, midnight, loss = _orders(db, scope.account_number, False)[0], day_began(), loss_stop(db, scope.account_number)
    except sqlite3.Error:  # Nothing was traded yet.
        return False
    sent = [order["notional"] for order in sent if order["submitted_at"] >= midnight]
    return (len(sent) >= scope.max_orders or sum(sent) + RESIDUE_USD > scope.max_daily_notional_usd or loss is not None and (
        loss["today"] or loss["until"] is None or datetime.fromisoformat(loss["until"]) >= scope.expires_at))


def blank_day() -> dict:
    """The hours of today, and nothing yet of what the records say."""
    now = utc_now()
    opens_at, closes_at = session_bounds(now, "regular_hours")
    opened = opens_at < closes_at
    return {"now": now.isoformat(), "opens_at": opens_at.isoformat() if opened else None,
            "closes_at": closes_at.isoformat() if opened else None,
            "next_opens_at": next_opening(now).isoformat(),
            "checks": [], "prices": [], "orders": [], "held": [], "last_order_at": None, "limits": None, "used": None,
            "approval": None, "poll_seconds": None, "account": None, "loss": None}


def read_day(directory: Path) -> dict:
    """The hours, prices, orders, holdings, limits and loss stop. Only the phone keeps a line of its checks and adds it."""
    found, midnight = blank_day(), day_began()
    if found["opens_at"]:
        with suppress(sqlite3.Error):  # Orders and limits are shown also without prices.
            found["prices"] = _prices(directory, datetime.fromisoformat(found["opens_at"]), datetime.fromisoformat(found["closes_at"]))
    if not (directory / "grande_alpha.db").is_file():
        return found
    with open_records(directory) as db:
        tables = {name for (name,) in db.execute("SELECT name FROM sqlite_master")}
        state = db.execute("SELECT * FROM worker_control WHERE id=1").fetchone() if "worker_control" in tables else None
        if state is None or not state["account"]:
            return found
        found["account"] = state["account"]
        with suppress(OSError, ValueError, KeyError, TypeError):  # The setup file may have been edited or removed since its review.
            scope = load_json(Path(state["candidate_path"]), max_bytes=65_536)["scope"]
            found |= {"poll_seconds": state["poll_seconds"],
                      "approval": {name: scope[name] for name in ("starts_at", "expires_at")},
                      "limits": {name: scope[name] for name in scope if name.startswith("max_")}}
        if "equity_v1_fills" not in tables:
            return found
        account = state["account"]
        found["loss"] = loss_stop(db, account)
        found["held"] = _held(db, account)
        sent, why = _orders(db, account, "receipts" in tables)
    found["last_order_at"] = sent[-1]["submitted_at"] if sent else None
    sent = [order for order in sent if order["submitted_at"] >= midnight]
    found["used"] = {"orders": len(sent), "traded": sum(order["notional"] for order in sent)}
    for order in sent:
        ticket = json.loads(order["payload"])
        found["orders"].append({
            "at": order["submitted_at"], "side": ticket["side"], "symbol": ticket["symbol"], "dollars": order["notional"],
            "quantity": order["filled"] or None, "price": order["paid"] / order["filled"] if order["filled"] else None,
            "state": {"terminal": "filled" if order["filled"] else "ended", "unknown": "unknown",
                      "resolved_absent": "absent"}.get(order["state"], "open"),
            "reasons": why.get(order["ref"], [])})
    return found
