from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo

from grande_alpha.domain.market_calendar import EARLY_CLOSE, REGULAR_OPEN, regular_session_times
from grande_alpha.domain.market_models import Regime, Signal

EASTERN = ZoneInfo("America/New_York")
NIGHT_QUIET = timedelta(minutes=5)  # How far a new night order keeps from the end of the night and from a change within it.


@dataclass(frozen=True)
class PolicyConfig:
    bullish_symbol: str = "TQQQ"
    bearish_symbol: str = "SQQQ"
    hard_stop_pct: float = 0.008
    take_profit_pct: float = 0.015
    max_hold_minutes: int = 45
    no_trade_open_minutes: int = 5
    no_trade_close_minutes: int = 10
    market_hours: str = "regular_hours"


@dataclass(frozen=True)
class PolicyPosition:
    symbol: str
    entry_price: float | None
    mark_price: float | None
    held_minutes: int | None = None


@dataclass(frozen=True)
class Stretch:
    """A time in which the market does not change its kind: "day", "night" or "closed"."""

    kind: str
    starts_at: datetime
    ends_at: datetime


@dataclass(frozen=True)
class PolicyDecision:
    target_symbol: str | None
    reason: str


def trading_date(timestamp: datetime, market_hours: str = "regular_hours") -> date:
    local = timestamp.astimezone(EASTERN)
    if market_hours == "all_day_hours" and local.time() >= time(20, 0):
        return local.date() + timedelta(days=1)
    return local.date()


def trading_day_began(now: datetime) -> datetime:
    """When the day of the limits, the loss stop and the records began: at 8 PM New York time, as Robinhood's night does."""
    return datetime.combine(trading_date(now, "all_day_hours") - timedelta(days=1), time(20, 0), tzinfo=EASTERN)


def next_opening(now: datetime) -> datetime:
    """The first regular opening after this moment."""
    noon = datetime.combine(now.astimezone(EASTERN).date(), time(12), tzinfo=EASTERN)
    return next(opens for days in range(15) if (opens := (bounds := session_bounds(
        noon + timedelta(days=days), "regular_hours"))[0]) < bounds[1] and opens > now)


def session_bounds(timestamp: datetime, market_hours: str) -> tuple[datetime, datetime]:
    trade_date = trading_date(timestamp, market_hours)
    if regular_session_times(trade_date) is None:
        # TQQQ/SQQQ/QQQ have no equity session on weekends or scheduled full-day
        # exchange holidays, including for extended and overnight route labels.
        closed = datetime.combine(trade_date, REGULAR_OPEN, tzinfo=EASTERN)
        return closed, closed
    if market_hours == "regular_hours":
        session = regular_session_times(trade_date)
        assert session is not None
        opened_at, closed_at = session
        return (
            datetime.combine(trade_date, opened_at, tzinfo=EASTERN),
            datetime.combine(trade_date, closed_at, tzinfo=EASTERN),
        )
    # A half day ends early after its close, too.
    last = time(17 if regular_session_times(trade_date)[1] == EARLY_CLOSE else 20, 0)
    if market_hours == "extended_hours":
        return (
            datetime.combine(trade_date, time(7, 0), tzinfo=EASTERN),
            datetime.combine(trade_date, last, tzinfo=EASTERN),
        )
    if market_hours == "all_day_hours":
        return (
            datetime.combine(trade_date - timedelta(days=1), time(20, 0), tzinfo=EASTERN),
            datetime.combine(trade_date, last, tzinfo=EASTERN),
        )
    raise ValueError(f"Unsupported trading session: {market_hours}")


@lru_cache(maxsize=8)
def _open_stretches(around: date, night: bool) -> tuple[Stretch, ...]:
    """Every stretch in which the market is open near this date, the first one first."""
    found: list[Stretch] = []
    for days in range(-8, 15):  # Longer than any row of closed days.
        noon = datetime.combine(around + timedelta(days=days), time(12), tzinfo=EASTERN)
        opens, closes = session_bounds(noon, "regular_hours")
        if opens == closes:
            continue
        begins, ends = session_bounds(noon, "all_day_hours") if night else (opens, closes)
        if found and found[-1].ends_at == begins:  # One night, although the trading day changes within it.
            begins = found.pop().starts_at
        found += [Stretch(kind, start, end) for kind, start, end in (
            ("night", begins, opens), ("day", opens, closes), ("night", closes, ends)) if start < end]
    return tuple(found)


def market_stretch(now: datetime, night: bool) -> tuple[Stretch, Stretch]:
    """The stretch this moment lies in, and the next one in which the market is open.

    Without `night`, which says that the approval covers the 24 Hour Market, all but the regular session is closed.
    """
    stretches = _open_stretches(now.astimezone(EASTERN).date(), night)
    following = next(index for index, stretch in enumerate(stretches) if now < stretch.starts_at)
    last, coming = stretches[following - 1], stretches[following]
    return last if now < last.ends_at else Stretch("closed", last.ends_at, coming.starts_at), coming


def night_quiet(now: datetime, expires_at: datetime | None) -> bool:
    """Whether no new night order goes out now.

    That is so shortly before the night or the approval ends, and around 8 PM and 4 AM New York time, when Robinhood cancels
    night orders and sends them another way.
    """
    ends_at = min(filter(None, (market_stretch(now, True)[0].ends_at, expires_at)))
    local = now.astimezone(EASTERN)
    return ends_at - now < NIGHT_QUIET or any(
        abs(local - local.replace(hour=hour, minute=0, second=0, microsecond=0)) < NIGHT_QUIET for hour in (4, 20))


def night_order_possible(at: datetime, expires_at: datetime | None) -> datetime | None:
    """The first moment from this one on at which a new night order may go out, or None if the night or the approval ends before."""
    local = at.astimezone(EASTERN)
    for hour in (4, 20):
        change = local.replace(hour=hour, minute=0, second=0, microsecond=0)
        if abs(local - change) < NIGHT_QUIET:
            at = change + NIGHT_QUIET
    return None if market_stretch(at, True)[0].kind != "night" or night_quiet(at, expires_at) else at


def market_fields(now: datetime, night: bool) -> dict:
    """The stretch of this moment, the next one in which the market is open, and whether the night is traded, for the status."""
    current, coming = ({"kind": stretch.kind, "starts_at": stretch.starts_at.isoformat(), "ends_at": stretch.ends_at.isoformat()}
                       for stretch in market_stretch(now, night))
    return current | {"next": coming, "night": night}


def market_session_allowed(
    timestamp: datetime,
    no_trade_open_minutes: int,
    no_trade_close_minutes: int,
    market_hours: str = "regular_hours",
) -> bool:
    local = timestamp.astimezone(EASTERN)
    trade_date = trading_date(timestamp, market_hours)
    if regular_session_times(trade_date) is None:
        return False
    opened, closed = session_bounds(timestamp, market_hours)
    start = opened.timestamp() + no_trade_open_minutes * 60
    end = closed.timestamp() - no_trade_close_minutes * 60
    return start <= local.timestamp() <= end


def session_key(timestamp: datetime, market_hours: str = "regular_hours") -> str:
    return trading_date(timestamp, market_hours).isoformat()


def session_minutes(market_hours: str) -> int:
    return {"regular_hours": 390, "extended_hours": 780, "all_day_hours": 1440}[market_hours]


class DecisionPolicy:
    """What the replay of past prices and the paper decisions do with a signal. Live trading plans in mixed_portfolio."""

    def __init__(self, config: PolicyConfig) -> None:
        self.config = config

    def decide(
        self,
        signal: Signal,
        timestamp: datetime,
        position: PolicyPosition | None = None,
    ) -> PolicyDecision:
        target = {
            Regime.BULLISH: self.config.bullish_symbol,
            Regime.BEARISH: self.config.bearish_symbol,
            Regime.FLAT: None,
        }[signal.regime]
        if not signal.ready:
            target = position.symbol if position else None
        elif not signal.can_enter and (position is None or position.symbol != target):
            target = None
        reason = signal.reason
        local = timestamp.astimezone(EASTERN)
        _, closed = session_bounds(timestamp, self.config.market_hours)
        if local.timestamp() >= closed.timestamp() - self.config.no_trade_close_minutes * 60:
            target, reason = None, "Scheduled trading-session flatten window"
        if position is not None:
            if (
                position.entry_price is not None
                and position.entry_price > 0
                and position.mark_price is not None
            ):
                change = position.mark_price / position.entry_price - 1.0
                if change <= -self.config.hard_stop_pct:
                    target, reason = None, f"Hard stop reached at {change:.2%}"
                elif change >= self.config.take_profit_pct:
                    target, reason = None, f"Take-profit reached at {change:.2%}"
            if position.held_minutes is not None and position.held_minutes >= self.config.max_hold_minutes:
                target, reason = None, f"Maximum hold reached at {position.held_minutes} minutes"
        return PolicyDecision(target, reason)

    def trading_window_allowed(self, timestamp: datetime) -> bool:
        return market_session_allowed(
            timestamp,
            self.config.no_trade_open_minutes,
            self.config.no_trade_close_minutes,
            self.config.market_hours,
        )

    def exit_window_allowed(self, timestamp: datetime) -> bool:
        return market_session_allowed(timestamp, 0, 0, self.config.market_hours)
