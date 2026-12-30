"""Reusable presentation components for the local session window."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from grande_alpha.domain.policy import session_bounds
from grande_alpha.execution.situation import ALONE, instant
from grande_alpha.strategy.base import SETTINGS
from grande_alpha.strategy.mixed_portfolio import ETFS
from grande_alpha.strategy.registry import STRATEGY_NAMES
from grande_alpha.ui.candidate_editor import EARNINGS_LABELS, LIMITS, POLICY_LABELS, usd


def display_value(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True)
    except (TypeError, ValueError):
        return str(value)


def limit_text(key: str, value: Any) -> str:
    """The value exactly, with its unit."""
    if not isinstance(value, int | float):
        return "not set"
    if key == "max_spread_bps":
        return f"{value / 100:,.12g} %"
    return usd(value) if key.endswith("_usd") else f"{value:,.12g}{' seconds' if key.endswith('_seconds') else ''}"


def limit_lines(limits: dict[str, Any]) -> list[str]:
    """All limits as they are approved; one without a name here keeps its own."""
    return [f"{LIMITS.get(key, key.replace('_', ' '))}: {limit_text(key, limits[key])}"
            + (", then only sales" if key in {"max_daily_notional_usd", "max_orders"} else "")
            for key in (*(key for key in LIMITS if key in limits), *sorted(set(limits) - set(LIMITS)))]


def time_of_day(at: datetime, today: datetime) -> float | None:
    """A moment on the way of the light over today: 0 is the opening of the market, 1 its close. None without a session."""
    opens, closes = session_bounds(today, "regular_hours")
    length = (closes - opens).total_seconds()
    return (at - opens).total_seconds() / length if length else None


def _when(value: Any, missing: str) -> str:
    at = instant(value)
    return f"{at:%a, %b %d, %Y at %I:%M:%S} {'AM' if at.hour < 12 else 'PM'}, {at.tzname()}" if at else str(value or missing)


def _named(values: Any, labels: dict[str, str]) -> list[str]:
    """The values in the order and words of the setup form; an unknown one keeps its own name."""
    values = values or {}
    return [f"  {labels.get(key, key.replace('_', ' '))}: {display_value(values[key])}"
            for key in (*(key for key in labels if key in values), *sorted(set(values) - set(labels)))]


def review_text(review: dict[str, Any]) -> str:
    """Render reviewed terms using only the masked account value."""
    lines = [
        f"Account: {review.get('account_masked') or 'Not reported'}",
        f"Symbols: {', '.join(review.get('allowed_symbols') or ()) or 'None'}",
        f"Starts: {_when(review.get('starts_at'), 'Not reported')}",
        f"Expires: {_when(review.get('expires_at'), 'No expiry reported')}",
        f"Trades: {'day and night' if review.get('night') else 'by day only'}",
        "",
        "Limits" if review.get("can_buy") is not False else "Limits, though it buys nothing before it ends",
        *(f"  {line}" for line in limit_lines(review.get("limits") or {})),
    ]
    if review.get("approvals_required"):
        lines.extend(("", "Robinhood asks you about each order", f"  {ALONE}"))
    recovery = review.get("loss_recovery") or {}
    if recovery.get("unit") == "manual":
        recovery_text = "  Purchases stay off until you clear the pause"
    elif recovery.get("unit"):
        recovery_text = f"  Delay: {recovery.get('delay')} {recovery.get('unit')}"
    else:
        recovery_text = "  Not reported"
    lines.extend(("", "After the daily loss stop", recovery_text))
    if (strategy := review.get("strategy")) and ETFS & set(review.get("allowed_symbols") or ()):  # The rule never trades a stock.
        voters = strategy.get("components") or {}
        lines.extend(("", "Rule for TQQQ and SQQQ", f"  {review.get('strategy_label') or strategy['name']}",
                      *(f"  {SETTINGS[key].label}: {display_value(SETTINGS[key].shown(value))}" for key, value in strategy["parameters"].items())))
        if voters:
            lines.append(f"  Voting: {', '.join(f'{STRATEGY_NAMES.get(name, name)} v{version}' for name, version in voters.items())}")
    lines.extend(("", "Allocation and risk limits", *_named(review.get("allocation_policy"), POLICY_LABELS)))
    lines.extend(("", "Earnings reports", *_named(review.get("earnings_thresholds"), EARNINGS_LABELS)))
    lines.extend(("", f"Fingerprint of these terms: {review.get('scope_digest') or 'Missing'}"))
    return "\n".join(lines)
