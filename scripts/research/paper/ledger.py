"""Virtual portfolios only: no broker, account, authority, or order callbacks.

Signals fill on the next distinct eligible quote, at ask/bid plus adverse
slippage. An unusable quote cancels a pending buy; a pending exit waits up to
600 seconds for a usable one. Fractional quantities, immediate settlement, no
fees or liquidity model: this is a software simulation, not an execution forecast.
"""
from __future__ import annotations

import json
import math
import random
import sqlite3
import uuid
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from decimal import ROUND_DOWN, Decimal
from pathlib import Path

from grande_alpha.domain.market_models import Quote
from grande_alpha.research.agent_models import AgentDecision, AssetClass, Instrument

DEMO_CYCLES = 60
DEMO_STEP = 0.002  # Typical price change between two demo quotes
DEMO_EPOCH = datetime(2026, 9, 23, 15, tzinfo=UTC)


def money(value: object) -> Decimal:
    if isinstance(value, bool):
        raise ValueError("Use a finite positive virtual dollar amount")
    try:
        result = Decimal(str(value))
    except Exception as exc:
        raise ValueError("Use a finite virtual dollar amount") from exc
    if not result.is_finite():
        raise ValueError("Use a finite virtual dollar amount")
    return result


def validate_paper_settings(source: str, initial_cash: object, trade_cash: object) -> tuple[Decimal, Decimal]:
    if source not in {"demo", "broker_quotes"}:
        raise ValueError("Choose demo or broker_quotes for paper trading")
    capital, allocation = money(initial_cash), money(trade_cash)
    if not Decimal("1") <= capital <= Decimal("1000000") or not Decimal("1") <= allocation <= capital:
        raise ValueError("Virtual cash must be $1–$1,000,000; each buy must be $1 up to virtual cash")
    return capital, allocation


def demo_time(cycle: int) -> datetime:
    days, frame = divmod(cycle, 600)
    day = DEMO_EPOCH
    for _ in range(days):
        day += timedelta(days=1)
        while day.weekday() >= 5:
            day += timedelta(days=1)
    return day + timedelta(seconds=30 * frame)


_demo_marks: dict[tuple[str, int], tuple[int, float]] = {}


def demo_price(walk: str, step: int, start: float, move: float, times: int = 1) -> float:
    """Random steps, the same in every demo: no rule can predict them, so gains are luck and costs add up.

    A fund makes `times` the move of the walk in every step.
    """
    previous, price = _demo_marks.get((walk, times), (0, start))
    if step < previous:
        previous, price = 0, start
    for i in range(previous + 1, step + 1):
        price *= 1 + times * math.expm1(random.Random(f"{walk} {i}").gauss(0, move))
    _demo_marks[walk, times] = step, price
    return price


def demo_market(market: AssetClass, cycle: int) -> tuple[list[Instrument], dict[str, Quote]]:
    symbol, start = ("DEMO-STOCK", 100.0) if market == AssetClass.EQUITY else ("DEMO-USD", 200.0)
    price = demo_price(f"a {symbol}", cycle, start, DEMO_STEP)
    quote = Quote(symbol, price * 0.9999, price * 1.0001, price, demo_time(cycle))
    return [Instrument(market, symbol, source="synthetic_demo")], {symbol: quote}


class PaperLedger:
    """Separate durable sessions; reopening never starts or resumes simulation."""

    def __init__(self, path: Path | None = None) -> None:
        # An open journal can hold the file for longer than 0.1 s on a slow PC.
        self._db = sqlite3.connect(str(path) if path else ":memory:", timeout=2)
        with self._db:
            self._db.execute("BEGIN")  # An open journal must never see one table without the other.
            self._db.execute("CREATE TABLE IF NOT EXISTS paper_sessions (id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
            self._db.execute("CREATE TABLE IF NOT EXISTS paper_fills (session_id TEXT, number INTEGER, payload TEXT NOT NULL, PRIMARY KEY(session_id, number))")
        row = self._db.execute("SELECT payload FROM paper_sessions ORDER BY rowid DESC LIMIT 1").fetchone()
        self.state = json.loads(row[0]) if row else None
        if self.state and "wins" not in self.state:
            # Upgrade earlier paper sessions from their complete fill journal.
            exits = [json.loads(row[0]) for row in self._db.execute(
                "SELECT payload FROM paper_fills WHERE session_id=?", (self.state["session_id"],))]
            pnls = [money(fill["realized_pnl"]) for fill in exits if fill["side"] == "sell"]
            self.state.update(wins=sum(p > 0 for p in pnls), losses=sum(p < 0 for p in pnls),
                              breakeven=sum(p == 0 for p in pnls), equity_history=[])
        if self.state and "gross_profit" not in self.state:
            pnls = [money(json.loads(row[0])["realized_pnl"]) for row in self._db.execute(
                "SELECT payload FROM paper_fills WHERE session_id=?", (self.state["session_id"],))]
            peak, drawdown = money(self.state["initial_cash"]), Decimal(0)
            for point in self.state["equity_history"]:
                value = money(point["equity"])
                peak = max(peak, value)
                drawdown = max(drawdown, 100 * (peak - value) / peak)
            self.state.update(gross_profit=str(sum((p for p in pnls if p > 0), Decimal(0))),
                              gross_loss=str(-sum((p for p in pnls if p < 0), Decimal(0))),
                              equity_peak=str(peak), max_drawdown_pct=str(drawdown),
                              drawdown_complete=False, strategy={"policy": "legacy session"})

    def close(self) -> None:
        self._db.close()

    @staticmethod
    def mark_value(holding: dict) -> Decimal:
        return money(holding["quantity"]) * money(holding["bid"])

    @classmethod
    def equity_value(cls, state: dict) -> Decimal:
        return money(state["cash"]) + sum(
            (cls.mark_value(p) for p in state["positions"].values()), Decimal(0))

    def _save(self, state: dict) -> None:
        payload = json.dumps(state, allow_nan=False)
        with self._db:
            self._db.execute("INSERT INTO paper_sessions VALUES (?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",
                             (state["session_id"], payload))
            old_count = self.state["fill_count"] if self.state and self.state["session_id"] == state["session_id"] else 0
            for fill in state["fills"]:
                if fill["number"] > old_count:
                    self._db.execute("INSERT INTO paper_fills VALUES (?,?,?)",
                                     (state["session_id"], fill["number"], json.dumps(fill, allow_nan=False)))
        self.state = state

    def start(self, source: str, initial_cash: object, trade_cash: object, *, strategy: dict | None = None) -> None:
        capital, allocation = validate_paper_settings(source, initial_cash, trade_cash)
        self._save({
            "session_id": str(uuid.uuid4()), "source": source,
            "initial_cash": str(capital), "cash": str(capital), "trade_cash": str(allocation),
            "slippage_bps": "5", "realized_pnl": "0", "positions": {}, "pending": {},
            "last_quotes": {}, "fills": [], "fill_count": 0, "observed_at": None,
            "created_at": datetime.now(UTC).isoformat(),
            "wins": 0, "losses": 0, "breakeven": 0, "equity_history": [],
            "gross_profit": "0", "gross_loss": "0", "equity_peak": str(capital), "max_drawdown_pct": "0",
            "drawdown_complete": True, "strategy": deepcopy(strategy or {}),
        })

    def cancel_pending(self) -> None:
        if self.state and self.state["pending"]:
            state = deepcopy(self.state)
            state["pending"] = {}
            # Stopping takes effect in memory even if the journal is unavailable.
            self.state = state
            self._save(state)

    @staticmethod
    def _timestamp(item: AgentDecision) -> datetime:
        quote = item.quote
        if item.instrument.asset_class == AssetClass.CRYPTO:
            return min(t for t in (quote.timestamp, quote.bid_timestamp, quote.ask_timestamp) if t is not None)
        return quote.book_timestamp or quote.timestamp

    def consume(self, decisions: list[AgentDecision], now: datetime, max_age: float) -> None:
        if not self.state:
            return
        state = deepcopy(self.state)
        positions, pending = state["positions"], state["pending"]

        def cancel_buy(key: str) -> None:
            # A pending exit survives a data gap; its 600s expiry still applies.
            if key in pending and pending[key]["side"] == "buy":
                del pending[key]

        for item in decisions:
            key, quote = item.instrument.key, item.quote
            if item.risk_status == "Waiting":
                continue  # A repeated quote is no new evidence for or against a pending order.
            # Blocked decisions cannot create orders, fills, or fresh valuations.
            if quote is None or item.risk_status not in {"Data checks passed", "Warming up"}:
                cancel_buy(key)
                continue
            try:
                quote.validate()
                timestamp = self._timestamp(item)
                newest = max(t for t in (quote.timestamp, quote.bid_timestamp, quote.ask_timestamp) if t is not None)
                if (quote.symbol != item.instrument.symbol or not all(math.isfinite(n) for n in (quote.bid, quote.ask))
                        or (now - timestamp).total_seconds() > max_age or (newest - now).total_seconds() > 2):
                    raise ValueError("Invalid paper quote")
            except (ValueError, TypeError, OverflowError):
                cancel_buy(key)
                continue
            previous = state["last_quotes"].get(key)
            if item.decision_at and not item.buy_allowed:
                # QQQ can disappear or reverse while the fund quote stays unchanged.
                cancel_buy(key)
            if previous and timestamp <= datetime.fromisoformat(previous):
                continue
            state["last_quotes"][key] = timestamp.isoformat()
            if key in positions:
                positions[key]["peak_bid"] = str(max(money(positions[key].get("peak_bid", positions[key]["bid"])), money(quote.bid)))
                positions[key].update(bid=str(quote.bid), marked_at=timestamp.isoformat())
            intent = pending.pop(key, None)
            # An exit already decided needs a valid quote, not a new signal warm-up.
            if intent and (intent["side"] == "sell"
                           or (item.risk_status == "Data checks passed" and item.buy_allowed)):
                signal_at = datetime.fromisoformat(intent["signal_at"])
                if timestamp <= signal_at and (now - signal_at).total_seconds() <= 600:
                    # A delayed fund book can advance without yet reaching the QQQ decision.
                    pending[key] = intent
                    continue
                if signal_at < timestamp and (now - signal_at).total_seconds() <= 600:
                    self._fill(state, item, intent["side"], timestamp, intent.get("source_ids", []))
            # One holding per symbol, no repeated accumulation or short positions.
            if item.risk_status == "Data checks passed":
                side = "buy" if item.action == "buy" and item.buy_allowed and key not in positions else (
                    "sell" if item.action == "exit" and key in positions else None)
                if side and (side == "sell" or money(state["cash"]) >= money(state["trade_cash"])):
                    decision_at = max(timestamp, item.decision_at) if item.decision_at else timestamp
                    pending[key] = {"side": side, "signal_at": decision_at.isoformat(),
                                    "source_ids": [a["id"] for a in (item.source_context or {}).get("articles", [])]}
        state["observed_at"] = now.isoformat()
        equity = self.equity_value(state)
        history = state["equity_history"]
        if not history or now > datetime.fromisoformat(history[-1]["at"]):
            history.append({"at": now.isoformat(), "equity": str(equity)})
        elif now == datetime.fromisoformat(history[-1]["at"]):
            # Independent market workers may update the same observation instant.
            history[-1] = {"at": now.isoformat(), "equity": str(equity)}
        while len(history) > 160:  # The curve covers the whole session, with the newest points densest.
            at = [datetime.fromisoformat(point["at"]) for point in history]
            del history[min(range(1, len(at) - 1), key=lambda i: (at[i + 1] - at[i - 1]) / (at[-1] - at[i - 1]))]
        peak = max(money(state["equity_peak"]), equity)
        state["equity_peak"] = str(peak)
        state["max_drawdown_pct"] = str(max(money(state["max_drawdown_pct"]), 100 * (peak - equity) / peak))
        self._save(state)

    @staticmethod
    def _fill(state: dict, item: AgentDecision, side: str, at: datetime, source_ids: list[str]) -> None:
        key, quote = item.instrument.key, item.quote
        positions = state["positions"]
        cash = money(state["cash"])
        slippage = money(state["slippage_bps"]) / 10000
        pnl = Decimal(0)
        if side == "buy":
            allocation = money(state["trade_cash"])
            if key in positions or cash < allocation:
                return
            price = money(quote.ask) * (1 + slippage)
            quantity = (allocation / price).quantize(Decimal("0.00000001"), rounding=ROUND_DOWN)
            if quantity <= 0:
                return
            cost = quantity * price
            cash -= cost
            positions[key] = {"quantity": str(quantity), "cost": str(cost),
                              "bid": str(quote.bid), "marked_at": at.isoformat(),
                              "opened_at": at.isoformat(), "peak_bid": str(quote.bid),
                              "entry_sources": list(source_ids)}
        else:
            holding = positions.pop(key, None)
            if holding is None:
                return
            quantity = money(holding["quantity"])
            price = money(quote.bid) * (1 - slippage)
            proceeds = quantity * price
            pnl = proceeds - money(holding["cost"])
            cash += proceeds
            state["realized_pnl"] = str(money(state["realized_pnl"]) + pnl)
            outcome = "wins" if pnl > 0 else "losses" if pnl < 0 else "breakeven"
            state[outcome] += 1
            metric = "gross_profit" if pnl > 0 else "gross_loss"
            state[metric] = str(money(state[metric]) + abs(pnl))
        state["cash"] = str(cash)
        state["fill_count"] += 1
        state["fills"].append({"number": state["fill_count"], "key": key, "side": side,
                               "quantity": str(quantity), "price": str(price),
                               "realized_pnl": str(pnl), "filled_at": at.isoformat(),
                               "source_ids": positions[key]["entry_sources"] if side == "buy" else holding.get("entry_sources", [])})
        state["fills"] = state["fills"][-200:]

    def summary(self, *, active: bool = False, now: datetime | None = None, max_age: float = 15) -> dict | None:
        if not self.state:
            return None
        state = self.state
        positions, value, cost = [], Decimal(0), Decimal(0)
        for key, holding in state["positions"].items():
            market_value = self.mark_value(holding)
            basis = money(holding["cost"])
            age = (now - datetime.fromisoformat(holding["marked_at"])).total_seconds() if now else None
            positions.append({"key": key, **holding, "value": str(market_value),
                              "unrealized_pnl": str(market_value - basis),
                              "stale": age is None or age > max_age or age < -2})
            value += market_value
            cost += basis
        equity = money(state["cash"]) + value
        closed = state["wins"] + state["losses"] + state["breakeven"]
        gross_profit, gross_loss = money(state["gross_profit"]), money(state["gross_loss"])
        return {
            "session_id": state["session_id"], "source": state["source"], "active": active,
            "initial_cash": state["initial_cash"], "cash": state["cash"], "equity": str(equity),
            "trade_cash": state["trade_cash"], "slippage_bps": state["slippage_bps"],
            "realized_pnl": state["realized_pnl"], "unrealized_pnl": str(value - cost),
            "total_pnl": str(equity - money(state["initial_cash"])),
            "positions": positions, "pending_count": len(state["pending"]) if active else 0,
            "fill_count": state["fill_count"], "fills": deepcopy(state["fills"]),
            "observed_at": state["observed_at"],
            "wins": state["wins"], "losses": state["losses"], "breakeven": state["breakeven"],
            "closed_trades": closed, "win_rate": 100 * state["wins"] / closed if closed else None,
            "return_pct": str(100 * (equity / money(state["initial_cash"]) - 1)),
            "equity_history": deepcopy(state["equity_history"]),
            "profit_factor": str(gross_profit / gross_loss) if gross_loss else None,
            "gross_profit": str(gross_profit), "gross_loss": str(gross_loss),
            "expectancy": str(money(state["realized_pnl"]) / closed) if closed else None,
            "max_drawdown_pct": state["max_drawdown_pct"], "drawdown_complete": state["drawdown_complete"],
            "strategy": deepcopy(state["strategy"]),
            "evaluation": "Synthetic demo — not performance evidence" if state["source"] == "demo" else "Forward paper observation — no validated trading edge",
            "model": "Virtual only; next eligible quote; fractional units; 5 bps adverse slippage; no fees; immediate settlement; no liquidity model",
        }
