from __future__ import annotations

import math
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs, urlparse

from grande_alpha.broker.base import BrokerError, LocalBrokerError, PlacementUnanswered, TradeApproval
from grande_alpha.domain.order_models import OrderIntent

# How Robinhood words why it does not take an order. The first that fits counts; GRANDE's words for each stand in check_words.py.
REFUSAL_KINDS = tuple((kind, re.compile(words, re.IGNORECASE)) for kind, words in (
    ("approval", r"\bapprov(?:e[sd]?|als?)\b"),
    ("buying_power", r"buying power|insufficient|not enough|unsettled"),
    ("closed", r"market (?:is |has )?(?:currently )?closed|(?:outside|after|extended).{0,20}hours|not open for trading"),
    ("not_tradable", r"trad(?:e)?able|halted|cannot be traded|not (?:available|supported|eligible)|fractional"),
    ("limits", r"limit|too many|restrict|maximum|exceed|pattern day"),
))
CLEAR_REFUSALS = {"buying_power", "closed", "not_tradable"}  # In these words no gateway tells of a failure of its own.
SAID_CHARACTERS = 160


def _refused_placement(message: str, *, answered: bool) -> PlacementUnanswered:
    """An error answer to an order. Robinhood's sentence may name an account or an amount, so its long numbers are masked."""
    said = re.sub(r"\d{4,}", "****", " ".join(message.split()))
    kind = next((kind for kind, words in REFUSAL_KINDS if words.search(message)), "")
    return PlacementUnanswered(
        "Robinhood answered the order with an error", refused=answered and kind in CLEAR_REFUSALS, kind=kind,
        said=said if len(said) <= SAID_CHARACTERS else f"{said[:SAID_CHARACTERS - 3].rstrip()}...")


def _exception_details(exc: BaseException) -> str:
    """Expose actionable leaf failures hidden by AnyIO TaskGroup wrappers."""

    if isinstance(exc, BaseExceptionGroup):
        messages: list[str] = []
        for child in exc.exceptions:
            detail = _exception_details(child)
            if detail and detail not in messages:
                messages.append(detail)
        return "; ".join(messages)
    return str(exc).strip()


def _tool_contract(item: object) -> tuple[str, dict[str, Any]]:
    """Normalize MCP tool metadata from the provider model or a protocol-compatible object.

    The MCP client returns Pydantic models today, but the broker boundary only requires a tool
    name and input schema. Accepting mapping-like metadata also keeps contract inspection usable
    with compatible client implementations and deterministic integration fakes.
    """
    if isinstance(item, Mapping):
        name = item.get("name")
        schema = item.get("inputSchema")
        metadata = dict(item)
    else:
        name = getattr(item, "name", None)
        schema = getattr(item, "inputSchema", None)
        dump = getattr(item, "model_dump", None)
        if callable(dump):
            metadata = dump(mode="json", exclude_none=True)
        else:
            try:
                attributes = vars(item)
            except TypeError:
                attributes = {}
            metadata = {
                key: value
                for key, value in attributes.items()
                if not key.startswith("_") and value is not None
            }
    if not isinstance(name, str) or not name:
        raise BrokerError("Robinhood MCP returned a tool without a valid name")
    normalized_schema = schema if isinstance(schema, dict) else {}
    metadata["name"] = name
    metadata["inputSchema"] = normalized_schema
    return name, metadata


def _datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)
    except (ValueError, OverflowError, OSError):  # "Never" is often written as year 1 or 9999, which has no place in every zone.
        return None


def _number(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _invalid(field: str, requirement: str) -> BrokerError:
    """Name an unusable field. The text is GRANDE's own only for plain words after at most one ticker."""
    own_words = re.fullmatch(r"(?:[A-Z][A-Z0-9.\-]{0,9} )?[a-z_; \-]+", field) is not None
    return (LocalBrokerError if own_words else BrokerError)(f"Robinhood {field} must be {requirement}")


def _required_number(value: Any, *, field: str) -> float:
    if isinstance(value, bool):
        raise _invalid(field, "numeric")
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise _invalid(field, "numeric") from exc
    if not math.isfinite(parsed):
        raise _invalid(field, "finite")
    return parsed


def _required_datetime(value: Any, *, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _invalid(field, "a timezone-aware timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise _invalid(field, "a timezone-aware timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _invalid(field, "a timezone-aware timestamp")
    return parsed.astimezone(UTC)


def _required_text(value: Any, *, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _invalid(field, "a nonempty string")
    return value.strip()


def _required_bool(value: Any, *, field: str) -> bool:
    if not isinstance(value, bool):
        raise _invalid(field, "a boolean")
    return value


def _night_tradable(row: dict[str, Any], now: datetime) -> bool:
    """Whether the 24 Hour Market takes this symbol now. Anything unclear counts as no, and none of it disturbs the day."""
    if row.get("all_day_tradability") != "tradable":
        return False
    halt = [row.get(f"internal_halt_{name}") for name in ("reason", "details", "start_time", "end_time", "sessions")]
    if not any(halt):
        return True
    *_, ends_at, sessions = halt
    over = _datetime(ends_at) if isinstance(ends_at, str) else None
    return not sessions and over is not None and over <= now


def _next_cursor(data: dict[str, Any], *, resource: str) -> str | None:
    """The value that asks for the next page: Robinhood gives it as it is, or inside a link."""
    if any(data.get(key) for key in ("next_page_token", "next_cursor", "cursor")):
        raise LocalBrokerError(
            f"Robinhood returned a paginated {resource} set without its exact continuation"
        )
    continuation = data.get("next")
    if continuation is None or continuation == "":
        if data.get("has_more") is True:
            raise LocalBrokerError(f"Robinhood {resource} pagination claimed more data without a continuation")
        return None
    if not isinstance(continuation, str) or not continuation.strip():
        raise LocalBrokerError(f"Robinhood {resource} pagination continuation must be text")
    link = urlparse(continuation)
    if link.scheme not in {"http", "https"}:
        return continuation.strip()  # The cursor itself: the trading tools name it so, other lists give a URL with it.
    values = parse_qs(link.query, keep_blank_values=True).get("cursor", [])
    if len(values) != 1 or not values[0].strip():
        raise LocalBrokerError(
            f"Robinhood {resource} pagination continuation omitted one exact cursor"
        )
    return values[0].strip()


def _require_order_identity(echo: dict[str, Any], intent: OrderIntent, *, context: str, terms: bool = True) -> None:
    for key, expected in (
        ("symbol", intent.symbol),
        ("side", intent.side),
        *([("type", intent.order_type)] if terms else ()),
    ):
        if str(echo.get(key, "")).strip().lower() != str(expected).strip().lower():
            raise LocalBrokerError(f"Robinhood {context} echoed a different {key}")


def _require_review_echo(data: dict[str, Any], intent: OrderIntent) -> None:
    """Bind a review using fields declared by the review tool response schema."""

    _require_order_identity(data, intent, context="review")
    if intent.quantity is not None:
        actual = _required_number(data.get("quantity"), field="review quantity")
        if not math.isclose(actual, float(intent.quantity), rel_tol=1e-9, abs_tol=1e-9):
            raise LocalBrokerError("Robinhood review echoed a different quantity")
    if intent.dollar_amount is not None:
        actual = _required_number(data.get("dollar_amount"), field="review dollar amount")
        if not math.isclose(actual, float(intent.dollar_amount), rel_tol=1e-9, abs_tol=0.005):
            raise LocalBrokerError("Robinhood review echoed a different dollar amount")
    if intent.limit_price is not None:
        actual = _required_number(data.get("limit_price"), field="review limit price")
        if not math.isclose(actual, float(intent.limit_price), rel_tol=1e-9, abs_tol=0.005):
            raise LocalBrokerError("Robinhood review echoed a different limit price")


def _require_placement_echo(row: dict[str, Any], intent: OrderIntent) -> None:
    """Bind a placed order using fields declared by the order response schema.

    A night order waits at Robinhood. With other terms than ours it has to be cancelled by its number, so it goes on to
    the ledger, which compares them too, but records the number first.
    """

    _require_order_identity(row, intent, context="placement", terms=not intent.night)
    if intent.night:
        return
    for key, expected in (
        ("market_hours", intent.market_hours),
        ("time_in_force", intent.time_in_force),
    ):
        if str(row.get(key, "")).strip().lower() != str(expected).strip().lower():
            raise LocalBrokerError(f"Robinhood placement echoed a different {key}")
    if intent.quantity is not None:
        actual = _required_number(row.get("quantity"), field="placement quantity")
        if not math.isclose(actual, float(intent.quantity), rel_tol=1e-9, abs_tol=1e-9):
            raise LocalBrokerError("Robinhood placement echoed a different quantity")
    if intent.dollar_amount is not None:
        raw_dollars = row.get("dollar_based_amount")
        if isinstance(raw_dollars, dict):
            raw_dollars = raw_dollars.get("amount")
        actual = _required_number(raw_dollars, field="placement dollar amount")
        if not math.isclose(actual, float(intent.dollar_amount), rel_tol=1e-9, abs_tol=0.005):
            raise LocalBrokerError("Robinhood placement echoed a different dollar amount")
    if intent.limit_price is not None:
        actual = _required_number(row.get("price"), field="placement price")
        if not math.isclose(actual, float(intent.limit_price), rel_tol=1e-9, abs_tol=0.005):
            raise LocalBrokerError("Robinhood placement echoed a different price")


APPROVAL_STATES = {"pending": "pending", "approved": "approved", "autoapproved": "approved", "declined": "declined",
                   "rejected": "declined", "cancelled": "declined", "canceled": "declined", "expired": "expired"}


def _approval_id(data: dict[str, Any]) -> str:
    """The id of the request that a placement answer names in place of an order, or besides it."""
    for value in (data.get("approval_id"), *(
            row.get(key) for name in ("approval", "trade_approval") if isinstance(row := data.get(name), dict)
            for key in ("approval_id", "id"))):
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _trade_approval(row: dict[str, Any], *, state: str) -> TradeApproval:
    """Only the name of the id is documented. A field that is missing or reads differently stays empty, which makes the
    engine wait and look again, never send. `state` is that of a row without a state, or with one that nobody has seen."""
    details = [row, *(value for value in row.values() if isinstance(value, dict))]

    def first(*names: str) -> Any:
        return next((part[name] for name in names for part in details if part.get(name) not in (None, "", {})), None)

    def amount(value: Any) -> float | None:
        number = _number(value.get("amount") if isinstance(value, dict) else value)
        return number if math.isfinite(number) and number > 0 else None

    told = first("state", "status", "approval_state")
    if told is not None:
        plain = re.sub(r"[^a-z]", "", str(told).lower())
        state = APPROVAL_STATES.get(re.sub(r"^(?:trade)?(?:approval)?(?:state|status)", "", plain), state)
    created = first("created_at")
    return TradeApproval(
        approval_id=_approval_id({"approval": row}), state=state, symbol=str(first("symbol") or "").strip().upper(),
        side=str(first("side") or "").strip().lower(), dollar_amount=amount(first("dollar_based_amount", "dollar_amount")),
        quantity=amount(first("quantity")), created_at=_datetime(created) if isinstance(created, str) else None)
