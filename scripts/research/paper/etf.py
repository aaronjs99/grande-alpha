"""Read-only QQQ strategy adapter. Only PaperLedger can fill these proposals."""

from __future__ import annotations

import math
from datetime import UTC, date, datetime, timedelta

from grande_alpha.domain.market_calendar import regular_session_times
from grande_alpha.domain.market_models import Quote
from grande_alpha.domain.policy import EASTERN, session_bounds
from grande_alpha.research.agent_models import AgentDecision, AgentSettings, AssetClass, Instrument
from grande_alpha.research.paper.ledger import demo_price
from grande_alpha.strategy.stream import FUNDS, QuoteStream, market_direction

SYMBOLS = ("QQQ", *FUNDS.values())
DEMO_START = date(2026, 9, 23)
DEMO_DAYS = 2  # The closing rules need the close of the day before.
DEMO_MOVE = .0006  # Typical move of QQQ in a minute, 1.2% in a day
DEMO_WALK = "112 QQQ"  # Of 200 walks, the one on which all rules come closest to their average result


def demo_cycles(stream: QuoteStream) -> int:
    return DEMO_DAYS * 390 * 60 // (stream.profile.interval_seconds or 60)


def demo_timestamps(stream: QuoteStream):
    """A fresh session-local clock that advances once per cycle, including on half days."""
    step = timedelta(seconds=stream.profile.interval_seconds or 60)
    day = DEMO_START
    while True:
        if hours := regular_session_times(day):
            now, closed = (datetime.combine(day, t, EASTERN) for t in hours)
            while now < closed:
                yield now.astimezone(UTC)
                now += step
        day += timedelta(days=1)


def demo_quotes(now: datetime) -> dict[str, Quote]:
    """Made-up prices: random steps for QQQ, and three times each step for the funds."""
    opened, _ = session_bounds(now, "regular_hours")
    step = (opened.date() - DEMO_START).days * 390 + int((now - opened).total_seconds() // 60)
    prices = {name: demo_price(DEMO_WALK, step, start, DEMO_MOVE, times)
              for name, start, times in (("QQQ", 500.0, 1), ("TQQQ", 75.0, 3), ("SQQQ", 25.0, -3))}
    return {name: Quote(name, mid * .9999, mid * 1.0001, mid, now, now, now)
            for name, mid in prices.items()}


def _valid(quote: Quote | None, name: str, now: datetime, settings: AgentSettings) -> bool:
    if not isinstance(quote, Quote) or quote.symbol != name:
        return False
    try:
        quote.validate()
        opened, closed = session_bounds(now, "regular_hours")
        return (opened <= (quote.book_timestamp or quote.timestamp)
                and (quote.latest_book_timestamp or quote.timestamp) <= now < closed
                and quote.timestamp <= now
                and quote.age_seconds(now) <= settings.max_quote_age_seconds
                and math.isfinite(quote.mid) and quote.spread_bps <= settings.equity_max_spread_bps)
    except (ValueError, TypeError, OverflowError):
        return False


def etf_decisions(stream: QuoteStream, quotes: dict[str, Quote], now: datetime,
                  settings: AgentSettings, state: dict) -> list[AgentDecision]:
    qqq = quotes.get("QQQ")
    signal = None
    if _valid(qqq, "QQQ", now, settings):
        signal = stream.observe(qqq.latest_book_timestamp or qqq.timestamp, qqq.mid)
    direction, score = market_direction(signal)
    target = FUNDS.get(direction)
    reason = signal.reason if signal else "Waiting for a completed QQQ observation"
    context = {"regime": direction, "confidence": score, "strategy": stream.profile.name,
               "as_of": (signal.timestamp + stream.step).isoformat() if signal else None}
    decisions = []
    for name in FUNDS.values():
        instrument = Instrument(AssetClass.EQUITY, name,
                                source="synthetic_demo" if state["source"] == "demo" else "watchlist")
        held = instrument.key in state["positions"]
        quote = quotes.get(name)
        valid = _valid(quote, name, now, settings)
        action, status = "hold", "Data checks passed"
        if not valid:
            status = "Blocked"
        elif direction == "unavailable":
            status = "Warming up"
        elif held and target != name:
            action = "exit"
        elif not held and target == name and signal.can_enter:
            action = "buy"
        decisions.append(AgentDecision(
            instrument, quote if valid else None, action, reason if valid else f"{name} quote unavailable",
            status, analyst=stream.profile.label, strategy_context=context,
            buy_allowed=action == "buy", execution_status="Virtual only", decision_at=now,
        ))
    return decisions
