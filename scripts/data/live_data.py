"""Build mixed-strategy inputs from broker quotes and locally observed earnings facts.

Price history is collected only while the user-started process runs. Missing or
stale inputs produce no candidate and are reported as unavailable; they never get
replaced with estimated facts or passed off as a neutral signal.
"""

from __future__ import annotations

import contextlib
import sqlite3
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

from grande_alpha.domain.clock import utc_now
from grande_alpha.domain.policy import market_stretch, session_bounds
from grande_alpha.execution.read_retry import read_with_backoff
from grande_alpha.strategy.base import MAX_SAMPLES, MIN_SAMPLES, MIN_SPAN, RISK_WINDOW, WAITS
from grande_alpha.strategy.intraday import CLOSING_MINUTES
from grande_alpha.strategy.market import MarketHistory, market_input
from grande_alpha.strategy.mixed_portfolio import ETFS, MAX_BLIND_HOLD_MINUTES, MAX_WARMING_HOLD_MINUTES
from grande_alpha.strategy.registry import DEFAULT_LIVE_STRATEGY, StrategyProfile
from grande_alpha.strategy.stream import FUNDS, QuoteStream, previous_close


class LiveDataService:
    def __init__(self, path: Path, broker, earnings, scope, policy, thresholds,
                 *, earnings_client=None, strategy: StrategyProfile = DEFAULT_LIVE_STRATEGY,
                 blind_minutes: Callable[[], dict[str, float]] = dict):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        with self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS quote_samples ("
                            "symbol TEXT NOT NULL, quote_at TEXT NOT NULL, mid REAL NOT NULL, "
                            "spread_bps REAL NOT NULL, PRIMARY KEY(symbol,quote_at))")
        # Keep a prior closing mark across weekends and scheduled holidays. Kept forever, three symbols add up to 400 MB a year.
        # Damage among those old rows must not keep a session from managing its holdings.
        with contextlib.suppress(sqlite3.DatabaseError), self.db:
            self.db.execute("DELETE FROM quote_samples WHERE quote_at<?",
                            ((utc_now() - timedelta(days=7)).isoformat(),))
        self.broker, self.earnings = broker, earnings
        self.scope, self.policy, self.thresholds = scope, policy, thresholds
        self.earnings_client = earnings_client
        self.strategy = strategy
        self.blind_minutes = blind_minutes  # What the engine holds without a signal, and for how long.
        self.stream = QuoteStream(strategy)
        # From the open to the first signal: the price history takes half an hour for every rule.
        self.warmup_minutes = max(int(MIN_SPAN.total_seconds() // 60), strategy.warmup_minutes)

    def close(self) -> None:
        self.db.close()

    def _history(self, symbol: str, now: datetime) -> MarketHistory:
        """Read bounded observations in order. Never include a future sample, nor one of the night in the day or the reverse."""
        limit = self.policy.max_spread_bps if symbol == "QQQ" else self.thresholds["max_spread_bps"]
        stretch, since = market_stretch(now, self.scope.night)[0], now - RISK_WINDOW
        if stretch.kind != "closed":
            # The first check of a day may still get a quote from just before the opening. With the night that is one of the night.
            since = max(since, stretch.starts_at - (timedelta(0) if self.scope.night else self._oldest_quote()))
        history = MarketHistory()
        for at, mid, spread in self.db.execute(
            "SELECT * FROM (SELECT quote_at,mid,spread_bps FROM quote_samples WHERE symbol=? "
            "AND quote_at BETWEEN ? AND ? ORDER BY quote_at DESC LIMIT ?) ORDER BY quote_at",
            (symbol, since.astimezone(UTC).isoformat(), now.astimezone(UTC).isoformat(), MAX_SAMPLES),
        ):
            history.add(datetime.fromisoformat(at), mid, spread, limit)
        return history

    def _oldest_quote(self) -> timedelta:
        return timedelta(seconds=self.scope.max_quote_age_seconds)

    def _restore_bars(self, at: datetime) -> None:
        # Stream only the preceding closing bar, the prices it may still repeat, and today's observations. The stream itself
        # leaves out prices after the bell, but a wide quote of the morning could still repeat one of the night before it.
        # Previously running with a different profile cannot transfer indicator state.
        closed, opens = previous_close(at), session_bounds(at, "regular_hours")[0] - self._oldest_quote()
        history = MarketHistory()
        for stamp, mid, spread in self.db.execute(
            "SELECT quote_at,mid,spread_bps FROM quote_samples WHERE symbol='QQQ' AND quote_at>=? AND quote_at<? "
            "AND NOT (quote_at>=? AND quote_at<?) ORDER BY quote_at",
            [time.astimezone(UTC).isoformat() for time in (closed - self.stream.step - self.stream.oldest, at, closed, opens)],
        ):
            seen = datetime.fromisoformat(stamp)
            history.add(seen, mid, spread, self.policy.max_spread_bps)
            if history.points:
                priced_at, good = history.points[-1]
                self.stream.observe(seen, good, priced_at)

    def _rule_state(self, qqq, history: MarketHistory, signal, warming: set[str]) -> tuple[str, str]:
        """What the owner has to know when the rule gives no signal or cannot buy yet, and why."""
        if qqq is None:
            return "no_prices", "No fresh QQQ price"
        if waits := self.stream.waits(qqq.latest_book_timestamp):
            blind = self.blind_minutes()
            for symbol in ETFS & blind.keys():
                left = (MAX_WARMING_HOLD_MINUTES if symbol in warming else MAX_BLIND_HOLD_MINUTES) - int(blind[symbol])
                when = f"within {left} minute{'s' if left > 1 else ''} without a signal" if left > 0 else "now"
                waits = waits.replace(WAITS, f"{symbol} will be sold {when}")
            return "not_today", waits
        if qqq.spread_bps > self.policy.max_spread_bps and (
                signal is None if history.ready else not history.collecting(qqq.latest_book_timestamp)):
            return "no_prices", "The QQQ quote is too wide"
        if not history.ready:
            return "collecting", "Collecting 30 minutes of prices"
        if signal is None or not signal.ready:
            return "warming", signal.reason if signal else "Waiting for the next complete bar"
        later = getattr(self.stream.rule, "later", "")
        return "later" if later else "ready", later

    def _figures(self, qqq, history: MarketHistory, signal, market: dict, now: datetime) -> dict:
        """What the rule looks at in this check, as plain values for the screens. No decision reads them."""
        funds = {fund: side for side, fund in enumerate(("SQQQ", "TQQQ")) if fund in self.scope.allowed_symbols}
        points, needed, gauge, seen = history.points, MIN_SPAN.total_seconds() / 60, signal.gauge if signal else None, {}
        current, rule, step = market_stretch(now, self.scope.night)[0], self.stream.rule, self.stream.step
        judges, closing = current.starts_at + timedelta(minutes=self.strategy.warmup_minutes) if step else current.starts_at, hasattr(rule, "later")
        # The first bar of the last half hour has to be complete.
        buys = current.ends_at - timedelta(minutes=CLOSING_MINUTES) + step if closing else judges
        # Before its first bar a rule does not say whether it came in time, or whether it lacks the last closing price.
        known = not step or self.stream.signal or now - current.starts_at < step and getattr(rule, "previous_close", now) is not None
        hours = {"judges_from": judges.astimezone(UTC).isoformat(), "buys_from": buys.astimezone(UTC).isoformat()} if known else dict.fromkeys(("judges_from", "buys_from"))
        if market["regime"] != "unavailable" and gauge:
            by_window = self.stream.window_rule is not None
            edges = gauge.buys(self.policy.min_regime_confidence)
            seen = {"unit": "price" if gauge.band else "move", "value": gauge.value, "price": gauge.price, "settled": gauge.settled,
                    "at": (signal.timestamp if by_window else self.stream.signal_priced_at).astimezone(UTC).isoformat(),
                    "first": gauge.first, "range": gauge.band and list(gauge.band),
                    "first_at": gauge.since.isoformat() if by_window else None,
                    "buys": {fund: edges[side] for fund, side in funds.items()}, "turns": {fund: gauge.turns[side] for fund, side in funds.items()},
                    "over": FUNDS.get(market["regime"]) if market["confidence"] >= self.policy.min_regime_confidence else None}
        return {"rule": self.strategy.name, "only_at_close": closing, **hours,
                "trades": sorted(set(self.scope.allowed_symbols) - {"QQQ"}), "first_at": points[0][0].isoformat() if points else None, "needed": needed,
                # Both the time and the number of prices have to be there.
                "done": min(needed, (points[-1][0] - points[0][0]).total_seconds() / 60, needed * len(points) / MIN_SAMPLES) if points else 0.0,
                "qqq": [qqq.mid, qqq.latest_book_timestamp.astimezone(UTC).isoformat()] if qqq else [points[-1][1], points[-1][0].isoformat()] if points else None,
                "gauge": seen or None}

    async def snapshot(self) -> dict:
        stretch = market_stretch(utc_now(), self.scope.night)[0]
        stock_symbols = set(self.scope.allowed_symbols) - ETFS - {"QQQ"}
        if stretch.kind == "night":
            stock_symbols = set()  # Only the funds are traded at night.
        symbols = sorted((ETFS & set(self.scope.allowed_symbols)) | stock_symbols | {"QQQ"})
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
        current = market_stretch(now, self.scope.night)[0]
        if self.scope.night and current != stretch and current.kind != "closed":
            return await self.snapshot()  # The market opened or closed meanwhile, and the other stretch asks for other symbols.
        fresh = {}
        clock_slow = any((quote.latest_book_timestamp or now) > now for quote in quotes.values())
        for symbol, quote in quotes.items():
            quote.validate()
            # Quotes too old for the signal rules are missing data, not a failed signal.
            signal_age = (self.policy.max_signal_age_seconds if symbol == "QQQ"
                          else self.thresholds["max_quote_age_seconds"] if symbol in stock_symbols
                          else self.scope.max_quote_age_seconds)
            if (symbol in symbols and quote.symbol == symbol and quote.latest_book_timestamp is not None
                    and quote.latest_book_timestamp <= now
                    and quote.age_seconds(now) <= self.scope.max_quote_age_seconds
                    and (now - quote.latest_book_timestamp).total_seconds() <= signal_age):
                fresh[symbol] = quote
                with self.db:
                    self.db.execute("INSERT OR IGNORE INTO quote_samples VALUES(?,?,?,?)",
                                    (symbol, quote.latest_book_timestamp.astimezone(UTC).isoformat(),
                                     quote.mid, quote.spread_bps))
        qqq = fresh.get("QQQ")
        history = self._history("QQQ", now)
        if qqq and self.stream.window_rule is None and self.stream.last_at is None:
            self._restore_bars(qqq.latest_book_timestamp)
        market, signal = market_input(self.stream, history, qqq, now, self.policy)
        if FUNDS.get(market["regime"]) in ETFS - set(self.scope.allowed_symbols):
            market["regime"] = "neutral"  # The fund for this move is not approved, so hold neither.
        collecting = history.collecting(now)
        history_ready = history.ready
        funds = ETFS & set(self.scope.allowed_symbols)  # Without one, nobody waits for the rule.
        collecting_prices = bool(qqq and funds and collecting and not history_ready)
        warming = set(ETFS) if market["regime"] == "unavailable" and collecting else set()
        rule_state, rule_note = self._rule_state(qqq, history, signal, warming) if funds else ("", "")
        figures = None
        if funds:
            with contextlib.suppress(Exception):  # What is only drawn may not end a check.
                figures = self._figures(qqq, history, signal, market, now)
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
            if quote.spread_bps > self.thresholds["max_spread_bps"] and (rows := self._history(symbol, now).points):
                # As for QQQ, the last good price counts, so centre the wide quote on it.
                scale = sorted((quote.bid, rows[-1][1], quote.ask))[1] / quote.mid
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
            vol = history.volatility(self.policy.volatility_floor)
            if vol is None:
                missing.append(f"{symbol}:price_history")
                unavailable[symbol] = 0.0
                continue
            # An unknown sector shares one conservative bucket with all other
            # unclassified stocks; it cannot receive diversified-sector credit.
            risk.append({"symbol": symbol, "sector": "Unclassified", "daily_volatility": vol,
                         "available_at": fresh[symbol].latest_book_timestamp.astimezone(UTC).isoformat()})
        warming.update(s for s in unavailable if self._history(s, now).collecting(now))
        request = {
            "strategy": self.strategy.as_dict(),
            "capital_usd": 1.0,  # Replaced by the reconciled broker value inside the engine.
            "policy": asdict(self.policy),
            "earnings": {"schema_version": 1, "as_of": now.isoformat(),
                         "thresholds": dict(self.thresholds), "events": events},
            "market": market,
            "stock_risk": risk,
            "holdings": [],  # Replaced with reconciled inventory by the engine.
            "data_unavailable": unavailable,  # Minutes come from the engine's durable clock.
            "warming_up": sorted(warming),
        }
        return {"request": request,
                "theses": theses,
                "coverage": {"market_history_ready": bool(qqq and history_ready),
                             "rule_state": rule_state, "rule_note": rule_note, "warmup_minutes": self.warmup_minutes,
                             "figures": figures,
                             "strategy": self.strategy.label,
                             "strategy_fingerprint": self.strategy.fingerprint,
                             "signal": signal.reason if signal else "Waiting for fresh QQQ data",
                             "collecting_prices": collecting_prices,
                             "stock_events": len(events), "stock_risk": len(risk),
                             "earnings_observations": observation_coverage,
                             "clock_slow": clock_slow, "missing": sorted(set(missing))}}
