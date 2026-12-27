"""Validated daily prices shared by offline research. No broker, order or authority path."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from grande_alpha import __version__
from grande_alpha.domain.clock import utc_now
from grande_alpha.domain.market_calendar import is_regular_trading_day, regular_session_times
from grande_alpha.domain.market_models import Bar
from grande_alpha.domain.policy import EASTERN, trading_date
from grande_alpha.research.agent_models import parse_symbols
from grande_alpha.research.historical import align_bars, assess_quality
from grande_alpha.research.historical_models import INTERVAL_SECONDS, DataProvenance, HistoricalBundle
from grande_alpha.research.historical_source import HistoricalDataProvider, full_history_calendar_days
from grande_alpha.research.historical_storage import load_bundle, save_bundle

SYMBOLS = ("QQQ", "TQQQ", "SQQQ")
FIELDS = ("open", "high", "low", "close")
MINIMUM_SESSIONS = 252
MAX_HISTORY_BYTES = 16 * 1024 * 1024
MAX_CSV_BYTES = 32 * 1024 * 1024
# A daily bar is final only once the closing auction has had time to print.
FINAL_BAR_DELAY = timedelta(minutes=16)
# TQQQ and SQQQ move about 3x and -3x QQQ each session. A larger gap suggests an unadjusted split.
MAX_LEVERAGE_GAP = .15
# Exchange closures the rule-based calendar cannot predict: Hurricane Sandy and two days of mourning.
UNSCHEDULED_CLOSURES = frozenset({date(2012, 10, 29), date(2012, 10, 30), date(2018, 12, 5), date(2025, 1, 9)})

SessionPrices = dict[str, dict[date, tuple[float, float]]]


@dataclass(frozen=True)
class DailyHistory:
    """Completed, consecutive sessions; ``dataset_hash`` identifies the whole input file."""

    source: str
    source_kind: str
    downloaded_at: datetime
    dataset_hash: str
    days: tuple[date, ...]
    prices: dict[str, dict[str, tuple[float, ...]]]
    dropped_session: date | None = None

    def summary(self) -> dict[str, Any]:
        return {"source": self.source, "source_kind": self.source_kind, "dataset_hash": self.dataset_hash,
                "downloaded_at": self.downloaded_at.isoformat(), "interval": "1d", "sessions": len(self.days),
                "start": self.days[0].isoformat(), "end": self.days[-1].isoformat(),
                "dropped_unfinished_session": self.dropped_session.isoformat() if self.dropped_session else None}


def session_time(day: date, *, closing: bool = False) -> datetime:
    times = regular_session_times(day)
    if times is None:
        raise ValueError(f"{day} is not a regular trading session")
    return datetime.combine(day, times[int(closing)], EASTERN)


def session_final(day: date, observed: datetime) -> bool:
    return session_time(day, closing=True) + FINAL_BAR_DELAY <= observed


def next_session(day: date) -> date:
    day += timedelta(days=1)
    while not is_regular_trading_day(day) or day in UNSCHEDULED_CLOSURES:
        day += timedelta(days=1)
    return day


def sessions_behind(last: date, now: datetime) -> int:
    """Completed sessions that are newer than the last one supplied."""
    count, day = 0, next_session(last)
    while session_final(day, now):
        count, day = count + 1, next_session(day)
    return count


def _open_history(path: Path, now: datetime) -> HistoricalBundle:
    if path.stat().st_size > MAX_HISTORY_BYTES:
        raise ValueError("History file exceeds 16 MiB")
    try:
        bundle = load_bundle(path)
    except (AttributeError, KeyError, TypeError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"{path.name} is not a GRANDE Alpha history file") from error
    if bundle.market_hours != "regular_hours" or not bundle.frames:
        raise ValueError("Use a history file with regular-hours bars")
    if bundle.downloaded_at > now:
        raise ValueError("History file says it was downloaded in the future; check the computer clock")
    return bundle


def _ordered_days(bundle: HistoricalBundle) -> list[date]:
    days: list[date] = []
    for frame in bundle.frames:
        day = trading_date(frame.start)
        if not is_regular_trading_day(day):
            raise ValueError(f"{day} is not a regular trading session")
        if days and day <= days[-1]:
            raise ValueError(f"Daily sessions are duplicated or out of order at {day}")
        days.append(day)
    return days


def _check_bar(bar: Bar, symbol: str, day: date) -> None:
    values = [getattr(bar, name) for name in FIELDS]
    if bar.symbol != symbol or trading_date(bar.start) != day:
        raise ValueError(f"{symbol} is misaligned on {day}")
    if not all(math.isfinite(value) and value > 0 for value in values):
        raise ValueError(f"{symbol} has a missing, nonfinite or nonpositive price on {day}")
    # Allow only provider float noise when checking that the range contains the open and close.
    if bar.high < max(values) * (1 - 1e-6) or bar.low > min(values) * (1 + 1e-6):
        raise ValueError(f"{symbol} open or close lies outside its high-low range on {day}")


def _check_splits(days: list[date], closes: dict[str, list[float]]) -> None:
    for index in range(1, len(days)):
        if days[index] != next_session(days[index - 1]):
            continue
        qqq, tqqq, sqqq = (closes[name][index] / closes[name][index - 1] - 1 for name in SYMBOLS)
        if abs(tqqq - 3 * qqq) > MAX_LEVERAGE_GAP or abs(sqqq + 3 * qqq) > MAX_LEVERAGE_GAP:
            raise ValueError(f"QQQ, TQQQ and SQQQ disagree on {days[index]}; possible unadjusted split")


def _daily_history(bundle: HistoricalBundle, now: datetime, minimum: int, *, gaps: bool = False) -> DailyHistory:
    if bundle.interval != "1d":
        raise ValueError(f"Daily research needs 1d bars; this file holds {bundle.interval} bars")
    days, frames, dropped = _ordered_days(bundle), list(bundle.frames), None
    # Judge completeness at download time: a mid-session bar never becomes final later.
    observed = min(bundle.downloaded_at, now)
    if not session_final(days[-1], observed):
        dropped = days.pop()
        frames.pop()
    if days and not session_final(days[-1], observed):
        raise ValueError("History contains sessions later than its download time")
    if len(days) < minimum:
        raise ValueError(f"Daily research needs at least {minimum} completed sessions; this file has {len(days)}")
    missing, expected = [], days[0]
    for day in days:
        while expected < day:
            missing.append(expected.isoformat())
            expected = next_session(expected)
        expected = next_session(day)
    if missing and not gaps:
        shown = ", ".join(missing[:5]) + (" ..." if len(missing) > 5 else "")
        raise ValueError(f"{len(missing)} trading sessions are missing: {shown}")
    series: dict[str, dict[str, list[float]]] = {name: {field: [] for field in FIELDS} for name in SYMBOLS}
    for day, frame in zip(days, frames, strict=True):
        for name, bar in zip(SYMBOLS, (frame.qqq, frame.tqqq, frame.sqqq), strict=True):
            _check_bar(bar, name, day)
            for field in FIELDS:
                series[name][field].append(getattr(bar, field))
    _check_splits(days, {name: series[name]["close"] for name in SYMBOLS})
    return DailyHistory(
        bundle.source, bundle.provenance.source_kind if bundle.provenance else "unknown", bundle.downloaded_at,
        bundle.dataset_hash, tuple(days),
        {name: {field: tuple(values) for field, values in fields.items()} for name, fields in series.items()}, dropped,
    )


def load_daily(path: Path, *, now: datetime | None = None, minimum: int = MINIMUM_SESSIONS) -> DailyHistory:
    """Load a saved daily bundle or user price CSV, or explain why its sessions cannot be used."""
    moment = now or utc_now()
    bundle = _csv_bundle(path, moment) if path.suffix.lower() == ".csv" else _open_history(path, moment)
    return _daily_history(bundle, moment, minimum)


def load_session_prices(path: Path, *, now: datetime | None = None) -> tuple[SessionPrices, str]:
    """Return each completed session's (open, close) from a daily or intraday history file."""
    moment = now or utc_now()
    bundle = _open_history(path, moment)
    if bundle.interval == "1d":
        history = _daily_history(bundle, moment, 1, gaps=True)
        return {name: dict(zip(history.days, zip(values["open"], values["close"], strict=True), strict=True))
                for name, values in history.prices.items()}, history.dataset_hash
    seconds = INTERVAL_SECONDS.get(bundle.interval)
    if seconds is None:
        raise ValueError(f"Unsupported history interval: {bundle.interval}")
    grouped: dict[date, list] = {}
    previous = None
    for frame in bundle.frames:
        day = trading_date(frame.start)
        if previous is not None and frame.start <= previous:
            raise ValueError(f"History bars are duplicated or out of order at {frame.start.isoformat()}")
        previous = frame.start
        for name, bar in zip(SYMBOLS, (frame.qqq, frame.tqqq, frame.sqqq), strict=True):
            _check_bar(bar, name, day)
        grouped.setdefault(day, []).append(frame)
    # Without the first and last bar, a session's open or close is unknown rather than approximate.
    usable = {day: rows for day, rows in grouped.items()
              if is_regular_trading_day(day) and session_final(day, min(bundle.downloaded_at, moment))
              and rows[0].start == session_time(day)
              and rows[-1].start < session_time(day, closing=True) <= rows[-1].start + timedelta(seconds=seconds)}
    prices = {name: {day: (getattr(rows[0], name.lower()).open, getattr(rows[-1], name.lower()).close)
                     for day, rows in usable.items()} for name in SYMBOLS}
    _check_splits(list(usable), {name: [close for _, close in prices[name].values()] for name in SYMBOLS})
    return prices, bundle.dataset_hash


def latest_daily(folder: Path, *, now: datetime | None = None) -> tuple[Path | None, bool]:
    """The newest file that ``download_daily`` saved, and whether every completed session is in it."""
    saved = max(folder.glob("yahoo-daily-????-??-??.json"), default=None)
    try:
        return saved, saved is not None and not sessions_behind(date.fromisoformat(saved.stem[-10:]), now or utc_now())
    except ValueError:  # Not a name that download_daily gives.
        return None, False


def _read_price_csv(path: Path, now: datetime, fields: tuple[str, ...]) -> tuple[
    dict[str, dict[date, tuple[float, ...]]], str, datetime
]:
    """Return every row's ``fields`` by symbol and session, the file digest, and when the file was last written."""
    with path.open("rb") as source:
        raw = source.read(MAX_CSV_BYTES + 1)
    if len(raw) > MAX_CSV_BYTES:
        raise ValueError("Price CSV exceeds 32 MiB")
    # A file cannot contain a close printed after it was last written.
    observed = min(now, datetime.fromtimestamp(path.stat().st_mtime, UTC))
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""))
    names = [str(name).strip().lower() for name in reader.fieldnames or []]
    if not {"date", "symbol", *fields} <= set(names) or len(names) != len(set(names)):
        raise ValueError(f"Price CSV needs unique {','.join(('date', 'symbol', *fields))} columns")
    reader.fieldnames = names
    prices: dict[str, dict[date, tuple[float, ...]]] = {}
    for row in reader:
        try:
            day = date.fromisoformat(row["date"].strip())
            (symbol,) = parse_symbols(row["symbol"])
            values = tuple(float(row[name]) for name in fields)
            if not all(math.isfinite(value) and value > 0 for value in values):
                raise ValueError("price must be finite and positive")
            if not is_regular_trading_day(day):
                raise ValueError(f"{day} is not a regular trading session")
            if day in prices.get(symbol, {}):
                raise ValueError(f"duplicate {symbol} row for {day}")
        except (AttributeError, TypeError, ValueError) as error:
            raise ValueError(f"Price CSV line {reader.line_num}: {error}") from error
        prices.setdefault(symbol, {})[day] = values
    return prices, hashlib.sha256(raw).hexdigest(), observed


def load_price_csv(path: Path, *, now: datetime | None = None) -> tuple[SessionPrices, str, int]:
    """Load ``date,symbol,open,close`` rows; also count rows for sessions unfinished when the file was saved."""
    rows, digest, observed = _read_price_csv(path, now or utc_now(), ("open", "close"))
    prices = {symbol: finished for symbol, days in rows.items()
              if (finished := {day: values for day, values in days.items() if session_final(day, observed)})}
    if not prices:
        raise ValueError("Price CSV has no completed sessions")
    return prices, digest, sum(map(len, rows.values())) - sum(map(len, prices.values()))


def _csv_bundle(path: Path, now: datetime) -> HistoricalBundle:
    """Turn user-supplied daily rows into the bundle that a saved history file would hold."""
    rows, digest, observed = _read_price_csv(path, now, FIELDS)
    series = [rows.get(name, {}) for name in SYMBOLS]
    for day in sorted(set().union(*series)):
        absent = [name for name, days in zip(SYMBOLS, series, strict=True) if day not in days]
        if absent:
            raise ValueError(f"Price CSV has no {' or '.join(absent)} row for {day}")
    frames = align_bars(*([Bar(name, session_time(day).astimezone(UTC), *values, 1, 0.0) for day, values in days.items()]
                          for name, days in zip(SYMBOLS, series, strict=True)))
    if not frames:
        raise ValueError("Price CSV has no QQQ, TQQQ and SQQQ rows")
    quality = assess_quality(frames, "1d")
    return HistoricalBundle(
        source=f"User-supplied CSV: {path.name}", downloaded_at=observed, frames=frames, interval="1d",
        dataset_hash=quality.dataset_hash, quality=quality,
        provenance=DataProvenance(source_kind="user_supplied", bar_interval="1d", market_hours="regular_hours",
                                  csv_sha256=digest, canonical_dataset_hash=quality.dataset_hash),
    )


def _completed_bars(bars: list[Bar], observed: datetime) -> list[Bar]:
    """Stamp completed sessions at their open; the provider stamps the newest bar at its last trade."""
    result: dict[date, Bar] = {}
    for bar in bars:
        day = trading_date(bar.start)
        if not is_regular_trading_day(day):
            raise ValueError(f"{bar.symbol} has a bar on {day}, which is not a regular trading session")
        if not session_final(day, observed):
            continue
        prior = result.get(day)
        if prior is not None and any(getattr(prior, name) != getattr(bar, name) for name in FIELDS):
            raise ValueError(f"{bar.symbol} has conflicting bars for {day}; nothing was saved")
        result[day] = replace(bar, start=session_time(day).astimezone(UTC))
    return list(result.values())


async def download_daily(
    output: Path | None,
    default_directory: Path,
    *,
    now: Callable[[], datetime] = utc_now,
    transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[Path, DailyHistory]:
    """Request the shared QQQ/TQQQ/SQQQ daily history once, validate it, then save it."""
    if output is not None and output.exists():
        raise FileExistsError(f"{output} already exists; choose a new file name")
    provider = HistoricalDataProvider()
    observed = now()
    series = []
    async with httpx.AsyncClient(timeout=provider.timeout_seconds, transport=transport,
                                 headers={"User-Agent": f"GRANDE-Alpha/{__version__} research client"}) as client:
        for symbol in SYMBOLS:
            bars = await provider._fetch_symbol(client, symbol, full_history_calendar_days(observed), "1d", False)
            series.append(_completed_bars(bars, observed))
    frames = align_bars(*series)
    if not frames:
        raise ValueError("Yahoo returned no completed sessions shared by QQQ, TQQQ and SQQQ")
    quality = assess_quality(frames, "1d")
    bundle = HistoricalBundle(
        source="Yahoo Finance chart data (1d) — unsupported research source",
        downloaded_at=observed, frames=frames, interval="1d", dataset_hash=quality.dataset_hash, quality=quality,
        provenance=DataProvenance(
            source_kind="community_unattested", provider="Yahoo Finance",
            provider_product="Unsupported chart endpoint", acquisition_method="Public chart request",
            observed_data=True, synthetic_or_interpolated=False, construction_method="provider_native",
            source_resolution_seconds=float(INTERVAL_SECONDS["1d"]), bar_interval="1d",
            market_hours="regular_hours", canonical_dataset_hash=quality.dataset_hash,
        ),
    )
    history = _daily_history(bundle, observed, MINIMUM_SESSIONS)
    path = output or default_directory / f"yahoo-daily-{history.days[-1].isoformat()}.json"
    save_bundle(bundle, path)
    return path, history
