"""Shared assertions and settings for the local acceptance scenarios."""

from __future__ import annotations

PAPER = {"source": "demo", "initial_cash": "1000", "trade_cash": "100", "loop_demo": False,
         "news_enabled": False, "social_enabled": False, "local_ai_enabled": False, "local_ai_model": ""}


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def rejected(action, errors=(ValueError, RuntimeError)) -> None:
    try:
        action()
    except errors:
        return
    raise AssertionError("Invalid or unsafe operation was accepted")
