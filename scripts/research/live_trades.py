"""GRANDE's own live fills, read from its local records for the trade-history report."""

from __future__ import annotations

import contextlib
import json
import sqlite3
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from grande_alpha.data.robinhood_activity import Activity, ActivityFile
from grande_alpha.domain.policy import EASTERN
from grande_alpha.research.trade_history import TradeHistory, match_fifo


def _records(path: Path) -> tuple[list[sqlite3.Row], dict[str, Decimal]]:
    """Every recorded fill, and the middle of the quote saved with each order."""
    if not path.is_file():
        return [], {}
    with contextlib.closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=5)) as db:
        db.row_factory = sqlite3.Row
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='equity_v1_fills'").fetchone() is None:
            return [], {}
        fills = db.execute("SELECT * FROM equity_v1_fills ORDER BY executed_at,execution_id").fetchall()
        orders = [json.loads(payload) for (payload,) in db.execute(
            "SELECT payload_json FROM receipts WHERE category='mixed_order'")]
    return fills, {order["ref"]: (Decimal(str(order["bid"])) + Decimal(str(order["ask"]))) / 2
                   for order in orders if "bid" in order}


def live_trades(path: Path) -> tuple[ActivityFile, TradeHistory, dict]:
    """Return the fills as share activity, their matched results and what trading them cost."""
    fills, middles = _records(path)
    if not fills:
        raise ValueError("GRANDE has not recorded a live trade on this PC")
    accounts: dict[str, list[Activity]] = defaultdict(list)
    traded = cost = Decimal(0)
    measured = 0
    for fill in fills:
        quantity, price, fee = (Decimal(str(fill[name])) for name in ("quantity", "price", "fee"))
        paid = 1 if fill["side"] == "buy" else -1
        day = datetime.fromisoformat(fill["executed_at"]).astimezone(EASTERN).date()
        accounts[fill["account"]].append(
            Activity(day, fill["symbol"], fill["side"], quantity, quantity * price + paid * fee))
        if fill["ref"] in middles:
            measured += 1
            traded += quantity * middles[fill["ref"]]
            cost += paid * quantity * (price - middles[fill["ref"]]) + fee

    def activity(rows: list[Activity]) -> ActivityFile:
        return ActivityFile(tuple(rows), frozenset(), {}, (), rows[0].day, rows[-1].day, 0)

    # A sale can only close shares of its own account.
    matched = [match_fifo(activity(rows)) for rows in accounts.values()]
    history = TradeHistory(*(tuple(item for part in matched for item in getattr(part, name))
                             for name in ("known", "excluded", "open", "assumed_flat")))
    everything = sorted((row for rows in accounts.values() for row in rows), key=lambda row: row.day)
    return activity(everything), history, {
        "measured_fills": measured, "unmeasured_fills": len(fills) - measured, "traded": traded, "cost": cost}
