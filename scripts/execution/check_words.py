"""One wording for what the engine's checks and refusals say in codes, for the desktop and the phone."""

from __future__ import annotations

import re
from typing import Any

TEST_RULES = ("Stocks and crypto", "Rules for tests only, never used live")  # What paper runs without a rule for funds.
ANOTHER_DEVICE = "Another device has traded this account"  # The engine stops a session with these words, and the screens know them.
CHECKS = {
    "NO_TICKET": "Nothing to buy or sell",
    "THESIS_NOT_VALID": "Not bought: rule",
    "BELOW_MINIMUM": "Order too small",
    "RISK_BLOCKED": "Order held back",
    "RESPONSE_RECORDED": "Order sent",
    "WAITING_ON_ORDER": "Order still open",
    "WAITING_ON_POSITION": "Waiting after a fill",
    "WAITING_ON_DATA": "Waiting for prices",
    "HOLDING_WITHOUT_DATA": "No signal, still holding",
    "READ_UNAVAILABLE": "Robinhood did not answer",
    "SETTLING": "Checking the last order",
    "SETTLED": "Last order checked",
    "WAITING_FOR_YES": "Robinhood wants your yes",
    "WAITING_TO_RETRY": "Last order failed",
    "BUSY": "Last check still running",
}
REASONS = {
    "MOVE_TURNED_AROUND": "the move turned around",
    "RULE_WANTS_CASH": "the rule asks for cash",
    "ETF_SIGNAL_UNQUALIFIED": "QQQ too volatile, or its prices too old",
    "NO_ROOM_IN_LIMITS": "no room in your limits",
    "HOLDING_HORIZON_REACHED": "held for the longest time",
    "DATA_UNAVAILABLE": "no signal for too long",
    "QUOTE_NOT_EXECUTABLE": "quote too old or too wide",
    "INSTRUMENT_NOT_TRADABLE": "not tradable now",
    "FRACTIONAL_ELIGIBILITY_MISSING": "no part of a share can be bought now",
    "ORDER_OR_DAILY_CAP": "daily limit used up",
    "ORDER_RATE_LIMIT": "one minute's orders used up",
    "NIGHT_ORDER_STAYS_OPEN": "the night order has not ended yet, so nothing else is sent",
    "NIGHT_ORDER_WAS_NOT_TAKEN": "nobody took the last night order; waiting before the next",
    "NIGHT_MARKET_CLOSED": "the night market is closed",
    "NIGHT_PAUSE": "short pause at night",
    "BOUGHT_IN_THE_DAY": "bought in the day, so it rests until the opening",
    "BOUGHT_AT_NIGHT": "bought at night, so it is sold at the opening",
    "ONE_SHARE_OVER_LIMIT": "one share costs more than your limit",
    "LESS_THAN_ONE_SHARE": "less than one share, which can only be sold in the day",
    "PORTFOLIO_EXPOSURE_CAP": "no room for another order",
    "DAILY_LOSS_STOP": "loss limit",
    "INSUFFICIENT_SETTLED_BUYING_POWER": "not enough settled cash; SGOV, BIL and unsettled money do not count",
    "OPPOSING_LEVERAGED_POSITION": "opposite fund still held",
    "UNMANAGED_INVENTORY": "a rest of another fund is held",
    "ALLOCATION_ENVELOPE": "no room in your limits",
    "HOLDING_QUOTE_NOT_EXECUTABLE": "no usable price for a holding",
    "HOLDING_WITHOUT_DATA": "waiting for prices of a holding",
    "QQQ_QUOTE_TOO_WIDE": "QQQ quote too wide",
    "WAITING_ON_POSITION": "waiting after a fill",
    "LAST_ORDER_FAILED": "the last order failed",
    "ORDER_NOT_LISTED": "Robinhood's list does not show how the last order ended",
}
# Why Robinhood does not take an order, by the kinds that broker/robinhood_contract.py tells apart.
FAILURES = {
    "approval": "it needs your approval",
    "buying_power": "not enough buying power",
    "not_tradable": "not tradable now",
    "closed": "the market is closed",
    "limits": "a limit of Robinhood",
    "rejected": "Robinhood rejected the order",
}


def why_failed(failed: dict[str, Any]) -> str:
    """Why Robinhood did not take the last order. A sentence of its own that fits no kind stands in Details, on this device only."""
    return FAILURES.get(failed.get("kind")) or ("see Details for what Robinhood said" if failed.get("said") else "no reason given")


# How Robinhood calls an order that has not ended. Every other word of it only means that it has not filled.
ORDER_STATES = {"pending_approval": "waiting for your yes", "partially_filled": "partly filled", "pending_cancelled": "being cancelled"}


def plainly(text: str) -> str:
    """A failure of a request to Robinhood without the name of that request."""
    text = re.sub(r"Robinhood [a-z]+_\w+ timed out after (\d+)s", r"no answer within \1 seconds", text)
    text = re.sub(r"Robinhood [a-z]+_\w+ ", "the connection ", text)
    return text.replace("the remote outcome is unknown", "nobody knows what became of the order")


def why(reasons: Any) -> str:
    """The reasons of a check or an order in plain words; a code without words is still named."""
    def plain(code: re.Match) -> str:
        return REASONS.get(code[0]) or f"safety check: {code[0].lower().replace('_', ' ')}"

    text = plainly("; ".join(map(str, reasons or ())))
    text = re.sub(r"\b([A-Z.]+ (?:buy|sell) is) (\w+)(?=;|$)", lambda order: f"{order[1]} {ORDER_STATES.get(order[2], 'not filled yet')}", text)
    text = re.sub(r"(\S+): \d+ of (\d+) minutes", r"\1 is sold after \2 minutes without one", text)  # It goes on after "No signal".
    if "_CAP" in text:  # Then the cash is not what is missing.
        text = re.sub(r"(; )?INSUFFICIENT_SETTLED_BUYING_POWER", "", text).removeprefix("; ")
    return re.sub(r"[A-Z]+(?:_[A-Z]+)+", plain, text)


def said(check: dict[str, Any]) -> str:
    """What a check came to, such as "Order held back: loss limit"; nothing before the first one."""
    if not check.get("status"):
        return ""
    return CHECKS.get(check["status"], "Checked") + (f": {why(check['reasons'])}" if check.get("reasons") else "")
