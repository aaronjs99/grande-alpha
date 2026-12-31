"""Shared assertions and settings for the local acceptance scenarios."""

from __future__ import annotations

import json

PAPER = {"source": "demo", "initial_cash": "1000", "trade_cash": "100", "loop_demo": False,
         "news_enabled": False, "social_enabled": False, "local_ai_enabled": False, "local_ai_model": ""}


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def labels(part) -> list[str]:
    """The texts that this part of a window shows, or would show if its window were open."""
    from PySide6.QtWidgets import QApplication, QLabel

    QApplication.processEvents()  # What was just made is hidden until then.
    return [found.text() for found in part.findChildren(QLabel) if found.isVisibleTo(part)]


def record_order(db, account, ref, side, quantity, price, at, *, state="terminal", symbol="TQQQ", night=False, fee=0.0) -> None:
    """An order of a time in ISO form as the ledger keeps it, with its one fill if it has a quantity."""
    ticket = {"symbol": symbol, "side": side, "quantity": quantity, "dollar_amount": 10, "created_at": at, "order_type": "limit" if night else "market",
              "limit_price": price if night else None, "market_hours": "all_day_hours" if night else "regular_hours"}
    db.execute("INSERT INTO equity_v1_intents VALUES(?,?,?,?,?,?)", (ref, account, "x", json.dumps(ticket), state, ref))
    db.execute("INSERT INTO equity_v1_dispatch VALUES(?,?,?)", (ref, at, (quantity or 0) * (price or 0) or 10))
    if quantity:
        db.execute("INSERT INTO equity_v1_fills VALUES(?,?,?,?,?,?,?,?,?)", (account, ref, ref, symbol, side, quantity, price, fee, at))


def before_the_night(document: dict) -> dict:
    """The same setup as version 0.30 saved it: of schema version 2, which knows nothing of the night."""
    return document | {"schema_version": 2, "scope": {name: value for name, value in document["scope"].items() if name != "night"}}


def rejected(action, errors=(ValueError, RuntimeError)) -> None:
    try:
        action()
    except errors:
        return
    raise AssertionError("Invalid or unsafe operation was accepted")
