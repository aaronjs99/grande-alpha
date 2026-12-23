"""Append-only log of research decisions, scored later on completed sessions. No broker or authority."""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
import statistics
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from grande_alpha.domain.clock import utc_now
from grande_alpha.domain.market_calendar import is_regular_trading_day
from grande_alpha.domain.policy import EASTERN
from grande_alpha.research.agent_models import parse_symbols
from grande_alpha.research.daily_prices import SessionPrices, next_session, session_final, session_time

HORIZONS = (1, 3, 5, 10)
STANCES = ("long", "avoid")
MINIMUM_INDEPENDENT = 30
CONFLICT_TOLERANCE = 5e-4
MAX_PLAN_AGE_SECONDS = 120
MAX_NOTE = 500

SCHEMA = """
CREATE TABLE IF NOT EXISTS decisions(
    id TEXT PRIMARY KEY, recorded_at TEXT NOT NULL, symbol TEXT NOT NULL,
    stance TEXT NOT NULL CHECK(stance IN ('long','avoid')), source TEXT NOT NULL, benchmark TEXT NOT NULL,
    cost_bps REAL NOT NULL CHECK(cost_bps>=0), confidence REAL CHECK(confidence BETWEEN 0 AND 1),
    note TEXT NOT NULL, input_sha256 TEXT NOT NULL, first_session TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS decision_scores(
    decision_id TEXT NOT NULL REFERENCES decisions(id), horizon INTEGER NOT NULL, exit_session TEXT NOT NULL,
    entry REAL NOT NULL, exit REAL NOT NULL, bench_entry REAL NOT NULL, bench_exit REAL NOT NULL,
    prices_sha256 TEXT NOT NULL, scored_at TEXT NOT NULL, PRIMARY KEY(decision_id,horizon)
);
""" + "".join(
    f"CREATE TRIGGER IF NOT EXISTS {table}_{action.lower()} BEFORE {action} ON {table} "
    "BEGIN SELECT RAISE(ABORT,'append-only'); END;\n"
    for table in ("decisions", "decision_scores") for action in ("UPDATE", "DELETE")
)
LIMITATIONS = [
    "Avoid rows are compared with buying the stock, so the assumed cost counts in their favor; a flat price scores as right",
    "Entry is the first regular open after the decision and exit is a later regular close; neither is a real fill",
    "Returns exclude dividends unless the supplied prices include them",
    "Overlapping windows and related symbols are not independent evidence",
    f"{MINIMUM_INDEPENDENT} independent windows is a minimum sample size, not proof of an edge",
]


def first_session_after(moment: datetime) -> date:
    """First regular session that opens strictly after the decision."""
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("Decision clock must include an offset")
    day = moment.astimezone(EASTERN).date()
    if is_regular_trading_day(day) and session_time(day) > moment:
        return day
    return next_session(day)


def nth_session(first: date, count: int) -> date:
    day = first
    for _ in range(count - 1):
        day = next_session(day)
    return day


def _digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _symbol(value: str) -> str:
    symbols = parse_symbols(value)
    if len(symbols) != 1:
        raise ValueError("Use exactly one ticker symbol")
    return symbols[0]


class DecisionStore:
    """Rows are written once. Later price revisions are reported, never applied."""

    def __init__(self, path: Path, *, now: Callable[[], datetime] = utc_now, read_only: bool = False) -> None:
        self.now = now
        if read_only:
            if not path.is_file():
                raise FileNotFoundError(path)
            self.db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        try:
            if not read_only:
                self.db.executescript(
                    "PRAGMA synchronous=FULL; PRAGMA foreign_keys=ON; PRAGMA recursive_triggers=ON;" + SCHEMA)
            self.db.execute("SELECT id,first_session FROM decisions LIMIT 1").fetchone()
            self.db.execute("SELECT decision_id,scored_at FROM decision_scores LIMIT 1").fetchone()
        except sqlite3.DatabaseError as error:
            self.db.close()
            raise ValueError(f"Decision log at {path} is unreadable or incompatible: {error}") from error

    @classmethod
    def read_existing(cls, path: Path, *, now: Callable[[], datetime] = utc_now) -> DecisionStore | None:
        """Open an existing log read-only, returning None only when absent."""
        try:
            return cls(path, now=now, read_only=True)
        except FileNotFoundError:
            return None

    def close(self) -> None:
        self.db.close()

    def _insert(self, rows: list[dict[str, Any]], recorded: datetime) -> list[str]:
        first = first_session_after(recorded).isoformat()
        identifiers = [str(uuid.uuid4()) for _ in rows]
        with self.db:
            for identifier, row in zip(identifiers, rows, strict=True):
                self.db.execute(
                    "INSERT INTO decisions VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (identifier, recorded.astimezone(UTC).isoformat(), row["symbol"], row["stance"], row["source"],
                     row["benchmark"], row["cost_bps"], row["confidence"], row["note"],
                     row.get("input_sha256") or _digest(row), first))
        return identifiers

    def record(self, symbol: str, stance: str, *, benchmark: str = "QQQ", cost_bps: float = 20.0,
               confidence: float | None = None, note: str = "") -> str:
        """Record a view now. The computer clock is the only decision time; there is no backdating."""
        if stance not in STANCES:
            raise ValueError("Stance must be long or avoid")
        if not math.isfinite(cost_bps) or not 0 <= cost_bps <= 1000:
            raise ValueError("Cost must be between 0 and 1000 basis points")
        if confidence is not None and not 0 <= confidence <= 1:
            raise ValueError("Confidence must be between 0 and 1")
        if len(note) > MAX_NOTE:
            raise ValueError(f"Note must be at most {MAX_NOTE} characters")
        row = {"symbol": _symbol(symbol), "stance": stance, "source": "manual", "benchmark": _symbol(benchmark),
               "cost_bps": float(cost_bps), "confidence": confidence, "note": note}
        return self._insert([row], self.now())[0]

    def record_plan(self, request: Any, *, cost_bps: float = 20.0) -> list[str]:
        """Record one long decision per positive target of a fresh mixed-portfolio research plan."""
        from grande_alpha.strategy.mixed_portfolio import plan

        if not math.isfinite(cost_bps) or not 0 <= cost_bps <= 1000:
            raise ValueError("Cost must be between 0 and 1000 basis points")
        result, recorded = plan(request), self.now()
        age = (recorded - datetime.fromisoformat(result["as_of"])).total_seconds()
        if not 0 <= age <= MAX_PLAN_AGE_SECONDS:
            raise ValueError(f"Plan must be recorded within {MAX_PLAN_AGE_SECONDS} seconds of its as_of time")
        # An exclusion often means missing data, so it is not recorded as an avoid view.
        return self._insert([
            {"symbol": _symbol(symbol), "stance": "long", "source": "mixed-plan", "benchmark": "QQQ",
             "cost_bps": float(cost_bps), "confidence": None, "note": "", "input_sha256": result["input_sha256"]}
            for symbol, target in sorted(result["targets_usd"].items()) if target > 0], recorded)

    def score(self, prices: SessionPrices, prices_sha256: str) -> dict[str, Any]:
        """Score finished horizons. Entry and exit come from one file, so they share one price basis."""
        now = self.now()
        result: dict[str, Any] = {"scored": 0, "already_scored": 0, "pending": 0, "missing": [], "conflicts": []}
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            for decision in self.db.execute("SELECT * FROM decisions ORDER BY recorded_at,id").fetchall():
                first = date.fromisoformat(decision["first_session"])
                for horizon in HORIZONS:
                    last = nth_session(first, horizon)
                    if not session_final(last, now):
                        result["pending"] += 1
                        continue
                    values = []
                    for symbol in (decision["symbol"], decision["benchmark"]):
                        days = prices.get(symbol, {})
                        values += [days[first][0] if first in days else None, days[last][1] if last in days else None]
                    complete = all(value is not None and math.isfinite(value) and value > 0 for value in values)
                    label = {"decision_id": decision["id"], "symbol": decision["symbol"], "horizon_sessions": horizon,
                             "entry_session": first.isoformat(), "exit_session": last.isoformat()}
                    saved = self.db.execute("SELECT * FROM decision_scores WHERE decision_id=? AND horizon=?",
                                            (decision["id"], horizon)).fetchone()
                    if saved is not None:
                        result["already_scored"] += 1
                        if complete and not all(
                            math.isclose(old, new, rel_tol=CONFLICT_TOLERANCE) for old, new in (
                                (saved["exit"] / saved["entry"], values[1] / values[0]),
                                (saved["bench_exit"] / saved["bench_entry"], values[3] / values[2]))):
                            result["conflicts"].append(label)
                    elif not complete:
                        # Never slide to a neighbouring session.
                        result["missing"].append(label)
                    else:
                        self.db.execute("INSERT INTO decision_scores VALUES(?,?,?,?,?,?,?,?,?)",
                                        (decision["id"], horizon, last.isoformat(), *values, prices_sha256,
                                         now.astimezone(UTC).isoformat()))
                        result["scored"] += 1
        return result

    def decisions(self, limit: int = 20) -> list[dict[str, Any]]:
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("Limit must be between 1 and 1000")
        return [dict(row) for row in self.db.execute(
            "SELECT d.*,(SELECT COUNT(*) FROM decision_scores s WHERE s.decision_id=d.id) AS scored_horizons "
            "FROM decisions d ORDER BY d.recorded_at DESC,d.id LIMIT ?", (limit,))]

    def report(self) -> dict[str, Any]:
        now, groups, saved = self.now(), {}, set()
        for row in self.db.execute(
            "SELECT d.symbol,d.stance,d.source,d.benchmark,d.cost_bps,d.first_session,s.* FROM decision_scores s "
            "JOIN decisions d ON d.id=s.decision_id ORDER BY d.first_session,d.recorded_at,d.id"
        ):
            saved.add((row["decision_id"], row["horizon"]))
            groups.setdefault((row["source"], row["symbol"], row["stance"], row["benchmark"], row["horizon"]),
                              []).append(row)
        decisions = self.db.execute("SELECT id,first_session FROM decisions").fetchall()
        # Finished but unscored horizons are counted so that missing prices cannot hide bad results.
        waiting = {"pending": 0, "finished_without_score": 0}
        for decision in decisions:
            for horizon in HORIZONS:
                if (decision["id"], horizon) not in saved:
                    final = session_final(nth_session(date.fromisoformat(decision["first_session"]), horizon), now)
                    waiting["finished_without_score" if final else "pending"] += 1
        return {
            "schema_version": 1, "operation": "research_decisions_report", "status": "FORWARD_OBSERVATION_ONLY",
            "authority_granted": False, "recommendation": "cash", "live_approved": False,
            "edge": "Not demonstrated", "decisions": len(decisions), "scored_horizons": len(saved), **waiting,
            "rows": [_summary(key, rows) for key, rows in sorted(groups.items())], "limitations": LIMITATIONS,
        }


def _summary(key: tuple, rows: list[sqlite3.Row]) -> dict[str, Any]:
    source, symbol, stance, benchmark, horizon = key
    sign = 1 if stance == "long" else -1
    moves = [row["exit"] / row["entry"] - 1 for row in rows]
    costs = [row["cost_bps"] / 1e4 for row in rows]
    against_cash = [sign * (move - cost) for move, cost in zip(moves, costs, strict=True)]
    against_benchmark = [sign * (move - (row["bench_exit"] / row["bench_entry"] - 1) - cost)
                         for move, cost, row in zip(moves, costs, rows, strict=True)]
    independent, until = 0, ""
    for row in rows:
        if row["first_session"] > until:
            independent, until = independent + 1, row["exit_session"]
    return {
        "source": source, "symbol": symbol, "stance": stance, "benchmark": benchmark, "horizon_sessions": horizon,
        "decisions": len(rows), "independent_windows": independent,
        "mean_vs_cash_bps": 1e4 * statistics.fmean(against_cash),
        "mean_vs_benchmark_bps": 1e4 * statistics.fmean(against_benchmark),
        "right_direction_pct": 100 * sum(value > 0 for value in against_cash) / len(rows),
        "worst_vs_cash_bps": 1e4 * min(against_cash),
        "minimum_sample_met": independent >= MINIMUM_INDEPENDENT,
    }
