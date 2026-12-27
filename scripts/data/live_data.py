"""Build mixed-strategy inputs from broker quotes and locally observed earnings facts.

Price history is collected only while the user-started process runs. Missing or
stale inputs produce no candidate and are reported as unavailable; they never get
replaced with estimated facts or passed off as a neutral signal.
"""

from __future__ import annotations

import contextlib
import math
import sqlite3
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

from grande_alpha.domain.clock import utc_now
from grande_alpha.execution.read_retry import read_with_backoff

ETFS = {"TQQQ", "SQQQ"}
MAX_HISTORY_GAP_MINUTES = 15


class LiveDataService:
    def __init__(self, path: Path, broker, earnings, scope, policy, thresholds,
                 *, earnings_client=None):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        with self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS quote_samples ("
                            "symbol TEXT NOT NULL, quote_at TEXT NOT NULL, mid REAL NOT NULL, "
                            "spread_bps REAL NOT NULL, PRIMARY KEY(symbol,quote_at))")
        # Signals read the last two hours. Kept forever, three symbols add up to 400 MB a year.
        # Damage among those old rows must not keep a session from managing its holdings.
        with contextlib.suppress(sqlite3.DatabaseError), self.db:
            self.db.execute("DELETE FROM quote_samples WHERE quote_at<?",
                            ((utc_now() - timedelta(days=7)).isoformat(),))
        self.broker, self.earnings = broker, earnings
        self.scope, self.policy, self.thresholds = scope, policy, thresholds
        self.earnings_client = earnings_client

    def close(self) -> None:
        self.db.close()

    def _history(self, symbol: str, now: datetime) -> list[sqlite3.Row]:
        """Return the recent samples since the last long gap, which starts a new warm-up."""
        rows = self.db.execute(
            "SELECT quote_at,mid,spread_bps FROM quote_samples WHERE symbol=? AND quote_at>=? "
            "ORDER BY quote_at",
            (symbol, (now.astimezone(UTC) - timedelta(hours=2)).isoformat()),
        ).fetchall()
        for index in range(len(rows) - 1, 0, -1):
            gap = datetime.fromisoformat(rows[index]["quote_at"]) - datetime.fromisoformat(rows[index - 1]["quote_at"])
            if gap > timedelta(minutes=MAX_HISTORY_GAP_MINUTES):
                rows = rows[index:]
                break
        # The middle of a wide quote is not a price.
        limit = self.policy.max_spread_bps if symbol == "QQQ" else self.thresholds["max_spread_bps"]
        return [row for row in rows if row["spread_bps"] <= limit]

    def _warming_up(self, symbol: str, now: datetime) -> bool:
        """Whether samples still arrive often enough for the 30-minute history to complete."""
        rows = self._history(symbol, now)
        return bool(rows) and (now - datetime.fromisoformat(rows[-1]["quote_at"])
                               <= timedelta(minutes=MAX_HISTORY_GAP_MINUTES))

    def _volatility(self, rows: list[sqlite3.Row]) -> float | None:
        if len(rows) < 6:
            return None
        first, last = (datetime.fromisoformat(rows[index]["quote_at"]) for index in (0, -1))
        span_minutes = (last - first).total_seconds() / 60
        if span_minutes < 30:
            return None
        squared_returns = sum(math.log(right["mid"] / left["mid"]) ** 2
                              for left, right in zip(rows, rows[1:], strict=False))
        return max(self.policy.volatility_floor,
                   math.sqrt(squared_returns * 390 / span_minutes))

    async def snapshot(self) -> dict:
        symbols = sorted(set(self.scope.allowed_symbols) | {"QQQ"})
        stock_symbols = set(self.scope.allowed_symbols) - ETFS - {"QQQ"}
        # The slow earnings refresh runs first so it cannot age the quotes.
        if self.earnings_client is None:
            observation_coverage = {
                symbol: {dataset: {"status": "unconfigured", "quarterly_facts": 0}
                         for dataset in ("EARNINGS", "EARNINGS_ESTIMATES")}
                for symbol in sorted(stock_symbols)
            }
        else:
            observation_coverage = await self.earnings.refresh_observations(
                stock_symbols, self.earnings_client, now=utc_now())
        quotes = await read_with_backoff(lambda: self.broker.get_quotes(symbols))
        # Taken after the last read: a book that changed while the request was in
        # flight is current, and one stamped ahead of this clock is unusable for now.
        now = utc_now()
        fresh = {}
        clock_slow = any((quote.latest_book_timestamp or now) > now for quote in quotes.values())
        for symbol, quote in quotes.items():
            quote.validate()
            # Quotes too old for the signal rules are missing data, not a failed signal.
            signal_age = (self.policy.max_signal_age_seconds if symbol == "QQQ"
                          else self.thresholds["max_quote_age_seconds"] if symbol in stock_symbols
                          else self.scope.max_quote_age_seconds)
            if (symbol in symbols and quote.latest_book_timestamp is not None
                    and quote.latest_book_timestamp <= now
                    and quote.age_seconds(now) <= self.scope.max_quote_age_seconds
                    and (now - quote.latest_book_timestamp).total_seconds() <= signal_age):
                fresh[symbol] = quote
                with self.db:
                    self.db.execute("INSERT OR IGNORE INTO quote_samples VALUES(?,?,?,?)",
                                    (symbol, quote.latest_book_timestamp.astimezone(UTC).isoformat(),
                                     quote.mid, quote.spread_bps))
        qqq = fresh.get("QQQ")
        qqq_rows = self._history("QQQ", now) if qqq else []
        market_vol = self._volatility(qqq_rows)
        # Under a wide quote the last good price counts, as far as the current bid and ask still allow it.
        momentum = (sorted((qqq.bid, qqq_rows[-1]["mid"], qqq.ask))[1] / qqq_rows[0]["mid"] - 1
                    if market_vol is not None else 0.0)
        # The sign of the move is the regime. Only a move of 0.3 % is a reason to buy; a smaller one only keeps a held fund.
        regime = ("unavailable" if market_vol is None else "bull" if momentum > 0 else "bear" if momentum < 0 else "neutral")
        if {"bull": "TQQQ", "bear": "SQQQ"}.get(regime) in ETFS - set(self.scope.allowed_symbols):
            regime = "neutral"  # The fund for this move is not approved, so hold neither.
        confidence = min(1.0, abs(momentum) / .005) if abs(momentum) >= .003 else 0.0
        events = []
        missing = []
        theses = dict.fromkeys(self.scope.allowed_symbols, False) | dict.fromkeys(ETFS, True)
        unavailable = {}
        for event in self.earnings.events_for_symbols(stock_symbols):
            symbol = event["symbol"]
            # The thesis is the recorded event; a stale quote says nothing about it.
            theses[symbol] = True
            quote = fresh.get(symbol)
            if quote is None or quote.latest_book_timestamp <= datetime.fromisoformat(event["post_at"]):
                missing.append(symbol)
                unavailable[symbol] = 0.0
                continue
            scale = 1.0
            if quote.spread_bps > self.thresholds["max_spread_bps"] and (rows := self._history(symbol, now)):
                # As for QQQ, the last good price counts, so centre the wide quote on it.
                scale = sorted((quote.bid, rows[-1]["mid"], quote.ask))[1] / quote.mid
            refreshed = dict(event)
            refreshed.update({"bid": quote.bid * scale, "ask": quote.ask * scale,
                              "quote_at": quote.latest_book_timestamp.astimezone(UTC).isoformat(),
                              "quote_available_at": now.isoformat()})
            events.append(refreshed)
        event_symbols = {event["symbol"] for event in events}
        missing.extend(sorted(stock_symbols - event_symbols))
        risk = []
        for symbol in sorted(event_symbols):
            history = self._history(symbol, now)
            vol = self._volatility(history)
            if vol is None:
                missing.append(f"{symbol}:price_history")
                unavailable[symbol] = 0.0
                continue
            # An unknown sector shares one conservative bucket with all other
            # unclassified stocks; it cannot receive diversified-sector credit.
            risk.append({"symbol": symbol, "sector": "Unclassified", "daily_volatility": vol,
                         "available_at": fresh[symbol].latest_book_timestamp.astimezone(UTC).isoformat()})
        blind = set(unavailable) | (ETFS if market_vol is None else set())
        request = {
            "capital_usd": 1.0,  # Replaced by the reconciled broker value inside the engine.
            "policy": asdict(self.policy),
            "earnings": {"schema_version": 1, "as_of": now.isoformat(),
                         "thresholds": dict(self.thresholds), "events": events},
            "market": {"observed_at": (qqq.latest_book_timestamp if qqq else now).astimezone(UTC).isoformat(),
                       "available_at": now.isoformat(), "regime": regime,
                       "confidence": confidence, "daily_volatility": market_vol or self.policy.volatility_floor,
                       "spread_bps": qqq.spread_bps if qqq else self.policy.max_spread_bps + 1},
            "stock_risk": risk,
            "holdings": [],  # Replaced with reconciled inventory by the engine.
            "data_unavailable": unavailable,  # Minutes come from the engine's durable clock.
            "warming_up": sorted(symbol for symbol in blind
                                 if self._warming_up("QQQ" if symbol in ETFS else symbol, now)),
        }
        return {"request": request,
                "theses": theses,
                "coverage": {"market_history_ready": market_vol is not None,
                             "collecting_prices": bool(qqq and ETFS & set(request["warming_up"]) & set(self.scope.allowed_symbols)),
                             "stock_events": len(events), "stock_risk": len(risk),
                             "earnings_observations": observation_coverage,
                             "clock_slow": clock_slow, "missing": sorted(set(missing))}}
