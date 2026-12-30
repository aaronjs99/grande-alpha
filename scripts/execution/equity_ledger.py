"""Isolated stock-capable intent/fill ledger; never migrates legacy ETF evidence."""

from __future__ import annotations

import contextlib
import json
import math
import sqlite3
import threading
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from grande_alpha.domain.order_models import BrokerOrder
from grande_alpha.domain.policy import EASTERN
from grande_alpha.execution.equity_execution import EquityOrderIntent
from grande_alpha.strategy.mixed_portfolio import RESIDUE_USD

EQUITY_SCHEMA = """
            PRAGMA journal_mode=WAL;
            PRAGMA synchronous=FULL;
            PRAGMA foreign_keys=ON;
            CREATE TABLE IF NOT EXISTS equity_v1_intents (
                ref TEXT PRIMARY KEY, account TEXT NOT NULL, authority TEXT NOT NULL,
                payload TEXT NOT NULL, state TEXT NOT NULL, order_id TEXT
            );
            CREATE UNIQUE INDEX IF NOT EXISTS equity_v1_one_pending ON equity_v1_intents(account)
                WHERE state IN ('reserved','submitting','unknown','open');
            CREATE UNIQUE INDEX IF NOT EXISTS equity_v1_order_identity ON equity_v1_intents(account,order_id)
                WHERE order_id IS NOT NULL;
            CREATE TABLE IF NOT EXISTS equity_v1_fills (
                account TEXT NOT NULL, execution_id TEXT NOT NULL, ref TEXT NOT NULL REFERENCES equity_v1_intents(ref),
                symbol TEXT NOT NULL, side TEXT NOT NULL, quantity REAL NOT NULL, price REAL NOT NULL,
                fee REAL NOT NULL, executed_at TEXT NOT NULL,
                PRIMARY KEY(account,execution_id)
            );
            CREATE TABLE IF NOT EXISTS equity_v1_dispatch (
                ref TEXT PRIMARY KEY REFERENCES equity_v1_intents(ref),
                submitted_at TEXT NOT NULL, notional REAL NOT NULL CHECK(notional > 0)
            );
            CREATE TABLE IF NOT EXISTS equity_v1_engine_lease (
                account TEXT PRIMARY KEY, owner TEXT NOT NULL, expires_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS equity_v1_blind_holds (
                account TEXT NOT NULL, symbol TEXT NOT NULL, seconds REAL NOT NULL CHECK(seconds >= 0),
                PRIMARY KEY(account,symbol)
            );
            CREATE TABLE IF NOT EXISTS equity_v1_unanswered (
                ref TEXT PRIMARY KEY REFERENCES equity_v1_intents(ref),
                approval_id TEXT NOT NULL DEFAULT '', refused INTEGER NOT NULL DEFAULT 0, kind TEXT NOT NULL DEFAULT '',
                unclear INTEGER NOT NULL DEFAULT 0, absent_at TEXT
            );
        """


class ExecutionLeaseBusy(RuntimeError):
    """Another owner retains the account lease until its durable expiry."""


class EquityLedger:
    def __init__(self, path: Path):
        from grande_alpha.persistence.transactions import Transactions

        self._owns_connection = not hasattr(path, "_transactions")
        if self._owns_connection:
            self._lock = threading.RLock()
            self._db = sqlite3.connect(path, check_same_thread=False)
            self._db.row_factory = sqlite3.Row
            self._transactions = Transactions(self._db, self._lock)
        else:
            self._lock = path._lock
            self._db = path._connection
            self._transactions = path._transactions
            from grande_alpha.persistence.upgrade import require_upgraded_legacy

            require_upgraded_legacy(self._db, path.path.parent / "equity_v1.db")
        if self._db.in_transaction:
            raise RuntimeError("Initialize the equity repository before starting a transaction")
        self._db.executescript(EQUITY_SCHEMA)

    def close(self):
        if self._owns_connection:
            self._db.close()

    def transaction(self):
        return self._transactions.transaction()

    def acquire_lease(self, account: str, owner: str, *, now: datetime, ttl_seconds: float = 30) -> None:
        if not all(isinstance(value, str) and value.strip() for value in (account, owner)):
            raise ValueError("Lease requires exact account and owner")
        if now.tzinfo is None or now.utcoffset() is None or not 5 <= ttl_seconds <= 300:
            raise ValueError("Lease requires an aware time and a 5-300 second TTL")
        expires = now.astimezone(UTC) + timedelta(seconds=ttl_seconds)
        with self.transaction():
            row = self._db.execute(
                "SELECT owner,expires_at FROM equity_v1_engine_lease WHERE account=?", (account,)
            ).fetchone()
            if (
                row is not None
                and row["owner"] != owner
                and datetime.fromisoformat(row["expires_at"]) > now.astimezone(UTC)
            ):
                raise ExecutionLeaseBusy("Another mixed engine holds the account execution lease")
            self._db.execute(
                "INSERT INTO equity_v1_engine_lease(account,owner,expires_at) VALUES(?,?,?) "
                "ON CONFLICT(account) DO UPDATE SET owner=excluded.owner,expires_at=excluded.expires_at",
                (account, owner, expires.isoformat()),
            )

    def renew_lease(self, account: str, owner: str, *, now: datetime) -> None:
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("Lease requires an aware time")
        expires = now.astimezone(UTC) + timedelta(seconds=30)
        with self.transaction():
            cursor = self._db.execute(
                "UPDATE equity_v1_engine_lease SET expires_at=? WHERE account=? AND owner=? AND expires_at>?",
                (expires.isoformat(), account, owner, now.astimezone(UTC).isoformat()),
            )
            if cursor.rowcount != 1:
                raise RuntimeError("Mixed engine execution lease is missing, expired, or replaced")

    def lease_active(self, account: str, owner: str, *, now: datetime) -> bool:
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("Lease check time must be aware")
        with self._lock:
            row = self._db.execute(
                "SELECT owner,expires_at FROM equity_v1_engine_lease WHERE account=?", (account,)
            ).fetchone()
        return bool(
            row is not None
            and row["owner"] == owner
            and datetime.fromisoformat(row["expires_at"]) > now.astimezone(UTC)
        )

    def release_lease(self, account: str, owner: str) -> None:
        with self.transaction():
            self._db.execute(
                "DELETE FROM equity_v1_engine_lease WHERE account=? AND owner=?", (account, owner)
            )

    def reserve(self, account: str, authority: str, intent: EquityOrderIntent):
        intent.validate()
        if not all(isinstance(s, str) and s.strip() for s in (account, authority)):
            raise ValueError("Exact account and authority are required")
        with self.transaction():
            self._db.execute(
                "INSERT INTO equity_v1_intents VALUES(?,?,?,?,?,NULL)",
                (intent.ref_id, account, authority, json.dumps(intent.as_dict(), sort_keys=True), "reserved"),
            )

    def mark_submitting(self, ref: str, *, submitted_at: datetime, notional: float):
        if (
            submitted_at.tzinfo is None
            or submitted_at.utcoffset() is None
            or isinstance(notional, bool)
            or not isinstance(notional, (int, float))
            or not math.isfinite(notional)
            or notional <= 0
        ):
            raise ValueError("Invalid dispatch provenance")
        with self.transaction():
            cursor = self._db.execute(
                "UPDATE equity_v1_intents SET state='submitting' WHERE ref=? AND state='reserved'", (ref,)
            )
            if cursor.rowcount != 1:
                raise ValueError("Intent already attempted or missing; do not resubmit")
            self._db.execute(
                "INSERT INTO equity_v1_dispatch VALUES(?,?,?)",
                (ref, submitted_at.astimezone(UTC).isoformat(), notional),
            )

    def daily_usage(self, account: str, day: str) -> dict:
        requested = date.fromisoformat(day)
        with self._lock:
            rows = self._db.execute(
                "SELECT i.state,d.submitted_at,d.notional FROM equity_v1_intents i "
                "LEFT JOIN equity_v1_dispatch d ON i.ref=d.ref WHERE i.account=? "
                "AND i.state NOT IN ('reserved','abandoned')",
                (account,),
            ).fetchall()
        count, amount = 0, 0.0
        for row in rows:
            if row["submitted_at"] is None:
                raise ValueError("Attempted stock order lacks durable usage provenance")
            when = datetime.fromisoformat(row["submitted_at"])
            if when.tzinfo is None or not math.isfinite(row["notional"]) or row["notional"] <= 0:
                raise ValueError("Invalid durable stock usage")
            if when.astimezone(EASTERN).date() == requested:
                count += 1
                amount += row["notional"]
        return {"orders": count, "notional": amount}

    def orders_since(self, account: str, since: datetime) -> int:
        if since.tzinfo is None or since.utcoffset() is None:
            raise ValueError("Order-rate boundary must be timezone-aware")
        with self._lock:
            row = self._db.execute(
                "SELECT COUNT(*) AS count FROM equity_v1_dispatch d JOIN equity_v1_intents i ON i.ref=d.ref "
                "WHERE i.account=? AND d.submitted_at>=?",
                (account, since.astimezone(UTC).isoformat()),
            ).fetchone()
        return int(row["count"])

    def holding_open_times(self, account: str) -> dict[str, str]:
        with self._lock:
            rows = self._db.execute(
                "SELECT symbol,side,quantity,price,executed_at FROM equity_v1_fills "
                "WHERE account=? ORDER BY executed_at,execution_id",
                (account,),
            ).fetchall()
        quantities, opened = {}, {}
        for row in rows:
            symbol = row["symbol"]
            before = quantities.get(symbol, 0)
            after = before + row["quantity"] * (1 if row["side"] == "buy" else -1)
            if after < -1e-8:
                raise ValueError("Execution history implies short inventory")
            # Buying on top of an unsellable residue opens a new holding.
            flat = before <= 1e-8 or (row["side"] == "buy" and before * row["price"] <= RESIDUE_USD)
            if flat and after > 1e-8:
                opened[symbol] = row["executed_at"]
            elif after <= 1e-8:
                opened.pop(symbol, None)
            quantities[symbol] = max(0, after)
        return opened

    def note_unanswered(self, ref: str, **found) -> None:
        """Keep what is known of an order whose answer did not say what became of it: the id of Robinhood's `approval_id`,
        whether it `refused` the order, the `kind` of reason, and whether the looking ended `unclear`, for the owner."""
        with self.transaction():
            self._db.execute("INSERT OR IGNORE INTO equity_v1_unanswered(ref) VALUES(?)", (ref,))
            for name, value in found.items():
                if name not in {"approval_id", "refused", "kind", "unclear"}:
                    raise ValueError("Unknown note on an unanswered order")
                self._db.execute(f"UPDATE equity_v1_unanswered SET {name}=? WHERE ref=?", (value, ref))

    def mark_unknown(self, ref: str):
        with self.transaction():
            cursor = self._db.execute(
                "UPDATE equity_v1_intents SET state='unknown' WHERE ref=? AND state='submitting'", (ref,)
            )
            if cursor.rowcount != 1:
                raise ValueError("Only an attempted order can become unknown")

    def abandon_reserved(self, ref: str):
        """Release only a ticket proven never to have crossed the dispatch boundary."""
        with self.transaction():
            cursor = self._db.execute(
                "UPDATE equity_v1_intents SET state='abandoned' WHERE ref=? AND state='reserved'", (ref,)
            )
            if cursor.rowcount != 1:
                raise ValueError("Attempted orders cannot be abandoned or reset")

    def resolve_absent(self, account: str, ref: str, *, failed_at: datetime | None = None):
        """Record the finding that the broker has no trace of an attempted order.

        The state stays distinct from 'abandoned' so the attempt keeps counting
        toward the daily limits. Only the audited resolution paths may call this. With
        `failed_at` the engine found it itself, and waits before it sends another one.
        """
        with self.transaction():
            cursor = self._db.execute(
                "UPDATE equity_v1_intents SET state='resolved_absent' WHERE ref=? AND account=? "
                "AND state IN ('submitting','unknown','open')",
                (ref, account),
            )
            if cursor.rowcount != 1:
                raise ValueError("Only an attempted order without a known end can be resolved as absent")
            if failed_at is not None:
                self.note_unanswered(ref)
                self._db.execute("UPDATE equity_v1_unanswered SET absent_at=? WHERE ref=?", (failed_at.astimezone(UTC).isoformat(), ref))

    def reopen_absent(self, account: str, ref: str) -> None:
        """An order that proved absent shows signs of life after all, so it is looked for again."""
        with self.transaction():
            cursor = self._db.execute("UPDATE equity_v1_intents SET state='unknown' WHERE ref=? AND account=? "
                                      "AND state='resolved_absent'", (ref, account))
            if cursor.rowcount != 1:
                raise ValueError("Only an order recorded as absent can be looked for again")

    def failures(self, account: str, since: datetime) -> list[dict]:
        """The orders sent since then that proved absent or that Robinhood rejected, the newest first, back to the last one it took."""
        with self._lock:
            rows = self._db.execute(
                "SELECT i.state,i.payload,u.kind,u.absent_at FROM equity_v1_intents i JOIN equity_v1_dispatch d ON d.ref=i.ref "
                "LEFT JOIN equity_v1_unanswered u ON u.ref=i.ref WHERE i.account=? AND d.submitted_at>=? "
                "ORDER BY d.submitted_at DESC,i.rowid DESC", (account, since.astimezone(UTC).isoformat())).fetchall()
        found = []
        for row in rows:
            if row["state"] == "open" or row["state"] == "terminal" and not row["absent_at"]:
                break
            if row["state"] in {"resolved_absent", "terminal"} and row["absent_at"]:
                ticket = json.loads(row["payload"])
                found.append({"side": ticket["side"], "symbol": ticket["symbol"], "kind": row["kind"], "at": datetime.fromisoformat(row["absent_at"])})
        return found

    def taken(self, ref: str) -> bool:
        """Whether Robinhood has this order for all that is known."""
        with self._lock:
            row = self._db.execute("SELECT 1 FROM equity_v1_intents WHERE ref=? AND state IN ('open','terminal')", (ref,)).fetchone()
        return row is not None

    def unresolved(self, account: str) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                "SELECT ref,state,order_id FROM equity_v1_intents WHERE account=? "
                "AND state IN ('reserved','submitting','unknown','open')",
                (account,),
            ).fetchall()
        return [dict(row) for row in rows]

    def unresolved_tickets(self, account: str, states: tuple[str, ...] = ("reserved", "submitting", "unknown", "open")) -> list[dict]:
        """Describe unresolved intents for whoever decides what happened to them, or those in other states."""
        with self._lock:
            rows = self._db.execute(
                "SELECT i.ref,i.state,i.order_id,i.payload,d.submitted_at,COALESCE(u.approval_id,'') AS approval_id,"
                "COALESCE(u.refused,0) AS refused FROM equity_v1_intents i LEFT JOIN equity_v1_dispatch d ON i.ref=d.ref "
                f"LEFT JOIN equity_v1_unanswered u ON i.ref=u.ref WHERE i.account=? AND i.state IN ({','.join('?' * len(states))}) "
                "ORDER BY i.ref",
                (account, *states),
            ).fetchall()
        return [{key: row[key] for key in ("ref", "state", "order_id", "submitted_at", "approval_id", "refused")}
                | {key: json.loads(row["payload"])[key]
                   for key in ("symbol", "side", "order_type", "dollar_amount", "quantity", "created_at")}
                for row in rows]

    def references(self, account: str) -> dict[str, str]:
        """Every reference under which the broker may list one of our orders, with the ticket that it belongs to."""
        with self._lock:
            rows = self._db.execute(
                "SELECT i.ref,u.approval_id FROM equity_v1_intents i LEFT JOIN equity_v1_unanswered u ON i.ref=u.ref WHERE i.account=?",
                (account,)).fetchall()
        # Our own reference counts before an id that an answer named: that answer may have been about another order.
        return {row["approval_id"]: row["ref"] for row in rows if row["approval_id"]} | {row["ref"]: row["ref"] for row in rows}

    def bound_order_ids(self, account: str) -> set[str]:
        with self._lock:
            rows = self._db.execute(
                "SELECT order_id FROM equity_v1_intents WHERE account=? AND order_id IS NOT NULL", (account,)
            ).fetchall()
        return {row["order_id"] for row in rows}

    def recent_fill_quantities(self, account: str, since: datetime) -> dict[str, tuple[float, float]]:
        """Shares bought and shares sold per symbol in fills executed at or after a time."""
        with self._lock:
            rows = self._db.execute(
                "SELECT symbol,TOTAL(CASE side WHEN 'buy' THEN quantity END) AS bought,"
                "TOTAL(CASE side WHEN 'sell' THEN quantity END) AS sold FROM equity_v1_fills "
                "WHERE account=? AND executed_at>=? GROUP BY symbol",
                (account, since.astimezone(UTC).isoformat()),
            ).fetchall()
        return {row["symbol"]: (row["bought"], row["sold"]) for row in rows}

    def add_blind_seconds(self, account: str, elapsed: dict[str, float]) -> dict[str, float]:
        """Accumulate time held without data; symbols not listed have data again and restart at zero."""
        with self.transaction():
            stored = {row["symbol"]: row["seconds"] for row in self._db.execute(
                "SELECT symbol,seconds FROM equity_v1_blind_holds WHERE account=?", (account,)
            ).fetchall()}
            totals = {symbol: stored.get(symbol, 0.0) + seconds for symbol, seconds in elapsed.items()}
            if totals != stored:
                self._db.execute("DELETE FROM equity_v1_blind_holds WHERE account=?", (account,))
                self._db.executemany("INSERT INTO equity_v1_blind_holds VALUES(?,?,?)",
                                     [(account, symbol, seconds) for symbol, seconds in totals.items()])
        return totals

    def blind_minutes(self, account: str) -> dict[str, float]:
        """What is held without a signal or prices, and for how many session minutes, by the last check."""
        held = self.inventory(account)
        with self._lock:
            rows = self._db.execute("SELECT symbol,seconds FROM equity_v1_blind_holds WHERE account=?", (account,)).fetchall()
        return {row["symbol"]: row["seconds"] / 60 for row in rows if held.get(row["symbol"])}

    def observe(self, account: str, ref: str, order: BrokerOrder, *, observed_at: datetime, ours: bool = False) -> bool:
        """Record a broker order identified by our exact reference or its already bound id.

        Once an id is bound, only that id identifies the order: Robinhood lists it under a reference of its own if it
        went through an approval. `ours` says that execution/settling.py has recognised an order without our reference.
        Creation times never decide identity: the two clocks may differ. Returns True when a
        newly bound order is dated before its ticket, which means this computer's clock is ahead.
        """
        from grande_alpha.broker.base import REJECTED_ORDER_STATES, normalized_order_state, order_is_terminal

        order.validate_execution_provenance(require_snapshot=True, observed_at=observed_at)
        if not isinstance(order.order_id, str) or not order.order_id.strip():
            raise ValueError("Provider order id is missing")
        with self.transaction():
            row = self._db.execute(
                "SELECT * FROM equity_v1_intents WHERE ref=? AND account=?", (ref, account)
            ).fetchone()
            if row is None or row["state"] in {"reserved", "abandoned", "resolved_absent"}:
                raise ValueError("Observed order has no attempted account-bound intent")
            intent = json.loads(row["payload"])
            if order.created_at is None:
                raise ValueError("Provider order has no creation time")
            if row["order_id"] is None and order.raw.get("ref_id") != ref and not ours:
                raise ValueError(
                    "Unbound order requires exact provider reference; similarity is not identity"
                )
            if row["order_id"] is not None and row["order_id"] != order.order_id:
                raise ValueError("Provider order identity changed")
            if (order.symbol, order.side) != (intent["symbol"], intent["side"]):
                raise ValueError("Provider order does not match the recorded ticket")
            for raw_key, intent_key in (
                ("type", "order_type"),
                ("time_in_force", "time_in_force"),
                ("market_hours", "market_hours"),
            ):
                # Known to be ours, it counts whatever the list calls its route: refusing it would only hide what is held.
                if row["order_id"] is None and not ours and (
                        str(order.raw.get(raw_key)).strip().lower() != str(intent[intent_key]).lower()):
                    raise ValueError("Provider route does not match the recorded ticket")
            for name in ("quantity", "dollar_amount"):
                expected = intent[name]
                actual = getattr(order, name)
                if expected is not None and (
                    row["order_id"] is None and not ours if actual is None else not math.isclose(expected, actual, rel_tol=1e-9, abs_tol=1e-8)
                ):
                    raise ValueError("Provider amount does not match recorded ticket")
            existing = self._db.execute(
                "SELECT execution_id FROM equity_v1_fills WHERE ref=?", (ref,)
            ).fetchall()
            if not {r["execution_id"] for r in existing} <= {e.execution_id for e in order.executions}:
                if row["state"] == "open" and not order_is_terminal(order):
                    return False  # An older state of an order that is still open, so the engine keeps waiting for it.
                raise ValueError("Provider snapshot dropped previously observed fills")
            for execution in order.executions:
                values = (
                    account,
                    execution.execution_id,
                    ref,
                    order.symbol,
                    order.side,
                    execution.quantity,
                    execution.price,
                    execution.fees,
                    execution.timestamp.astimezone(UTC).isoformat(),
                )
                previous = self._db.execute(
                    "SELECT * FROM equity_v1_fills WHERE account=? AND execution_id=?",
                    (account, execution.execution_id),
                ).fetchone()
                if previous is not None:
                    if tuple(previous)[:7] != values[:7]:
                        raise ValueError("Provider changed an immutable execution identity")
                    # The fee may follow later, and the answer to an order may time a fill less exactly than the list.
                    self._db.execute("UPDATE equity_v1_fills SET fee=?,executed_at=? WHERE account=? AND execution_id=?",
                                     (*values[7:], account, execution.execution_id))
                else:
                    self._db.execute("INSERT INTO equity_v1_fills VALUES(?,?,?,?,?,?,?,?,?)", values)
            terminal = order_is_terminal(order)
            if row["state"] == "terminal" and not terminal:
                raise ValueError("Provider terminal state regressed")
            self._db.execute(
                "UPDATE equity_v1_intents SET order_id=?,state=? WHERE ref=?",
                (order.order_id, "terminal" if terminal else "open", ref),
            )
            if row["state"] != "terminal":  # Rejected, it failed like one that never arrived. Taken after all, it did not fail.
                failed = normalized_order_state(order.state) in REJECTED_ORDER_STATES and not order.executions
                if failed:
                    self.note_unanswered(ref, kind="rejected")
                self._db.execute("UPDATE equity_v1_unanswered SET absent_at=? WHERE ref=?",
                                 (observed_at.astimezone(UTC).isoformat() if failed else None, ref))
        return (row["order_id"] is None
                and order.created_at < datetime.fromisoformat(intent["created_at"]) - timedelta(seconds=5))

    def record_late_fills(self, account: str, symbol: str, quantity: float, orders: list[BrokerOrder], *,
                          observed_at: datetime) -> bool:
        """Record executions that the broker listed only after it had ended our orders, if they explain its quantity.

        Otherwise nothing is recorded: the owner may have traded the difference already, as the user guide says.
        """
        with self._lock:
            refs = {row["order_id"]: row["ref"] for row in self._db.execute(
                "SELECT order_id,ref FROM equity_v1_intents WHERE account=? AND state='terminal'", (account,)
            ).fetchall()}
            known = {row["execution_id"] for row in self._db.execute(
                "SELECT execution_id FROM equity_v1_fills WHERE account=?", (account,)).fetchall()}
        # Years of finished orders may be listed, but only an execution that is not recorded yet can explain anything.
        ours = [order for order in orders if order.order_id in refs and order.symbol == symbol
                and any(execution.execution_id not in known for execution in order.executions)]
        with contextlib.suppress(ValueError), self.transaction():
            for order in sorted(ours, key=lambda order: order.created_at, reverse=True):
                self.observe(account, refs[order.order_id], order, observed_at=observed_at)
                if math.isclose(self.inventory(account).get(symbol, 0), quantity, abs_tol=1e-8, rel_tol=1e-8):
                    return True
            raise ValueError("The listed executions do not explain the broker's quantity")
        return False

    def inventory(self, account: str) -> dict[str, float]:
        with self._lock:
            rows = self._db.execute(
                "SELECT symbol,side,quantity FROM equity_v1_fills WHERE account=? "
                "ORDER BY executed_at,execution_id",
                (account,),
            ).fetchall()
        totals = {}
        for row in rows:
            symbol = row["symbol"]
            total = totals.get(symbol, 0) + row["quantity"] * (1 if row["side"] == "buy" else -1)
            if total < -1e-8:
                raise ValueError("Execution history implies short inventory")
            totals[symbol] = max(0, total)
        return totals

    def mark_to_market_pnl(self, account: str, quotes: dict) -> dict[str, float]:
        """Value app-owned fills at executable bids, independent of account cash flows."""
        with self._lock:
            fills = self._db.execute(
                "SELECT symbol,side,quantity,price,fee FROM equity_v1_fills "
                "WHERE account=? ORDER BY executed_at,execution_id",
                (account,),
            ).fetchall()
        quantity: dict[str, float] = {}
        cost: dict[str, float] = {}
        realized = 0.0
        for fill in fills:
            symbol = fill["symbol"]
            amount = float(fill["quantity"])
            current_quantity = quantity.get(symbol, 0.0)
            current_cost = cost.get(symbol, 0.0)
            if fill["side"] == "buy":
                quantity[symbol] = current_quantity + amount
                cost[symbol] = current_cost + amount * fill["price"] + fill["fee"]
                continue
            if fill["side"] != "sell" or amount > current_quantity + 1e-8:
                raise ValueError("Execution history is not a long-only buy/sell ledger")
            average_cost = current_cost / current_quantity
            realized += amount * fill["price"] - fill["fee"] - amount * average_cost
            quantity[symbol] = max(0.0, current_quantity - amount)
            cost[symbol] = max(0.0, current_cost - amount * average_cost)
        unrealized = 0.0
        for symbol, amount in quantity.items():
            if amount <= 1e-8:
                continue
            quote = quotes.get(symbol)
            if quote is None:
                raise ValueError(f"Missing exact mark for held {symbol}")
            quote.validate()
            unrealized += amount * quote.bid - cost[symbol]
        if not math.isfinite(realized) or not math.isfinite(unrealized):
            raise ValueError("Execution performance is not finite")
        return {"realized_usd": realized, "unrealized_usd": unrealized, "total_usd": realized + unrealized}
