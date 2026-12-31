"""Isolated stock-capable intent/fill ledger; never migrates legacy ETF evidence."""

from __future__ import annotations

import contextlib
import json
import math
import sqlite3
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import NamedTuple

from grande_alpha.broker.base import (
    REJECTED_ORDER_STATES,
    LocalBrokerError,
    normalized_order_state,
    order_is_terminal,
)
from grande_alpha.domain.order_models import BrokerOrder
from grande_alpha.domain.policy import session_bounds, trading_date
from grande_alpha.execution.equity_execution import NIGHT_ROUTE, EquityOrderIntent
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
            CREATE TABLE IF NOT EXISTS equity_v1_night_orders (
                ref TEXT PRIMARY KEY REFERENCES equity_v1_intents(ref),
                asked_at TEXT, asks INTEGER NOT NULL DEFAULT 0, ended_at TEXT, differs INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS equity_v1_unanswered (
                ref TEXT PRIMARY KEY REFERENCES equity_v1_intents(ref),
                approval_id TEXT NOT NULL DEFAULT '', refused INTEGER NOT NULL DEFAULT 0, kind TEXT NOT NULL DEFAULT '',
                unclear INTEGER NOT NULL DEFAULT 0, absent_at TEXT
            );
            CREATE TABLE IF NOT EXISTS equity_v1_away (account TEXT PRIMARY KEY, since TEXT NOT NULL);
        """
LEASE_SECONDS = 30  # An engine that lives renews its hold on the account every few seconds, for so long.


class ExecutionLeaseBusy(RuntimeError):
    """Another owner retains the account lease until its durable expiry."""


class TicketDiffers(LocalBrokerError):
    """Robinhood holds our night order with other terms than ours. Its number is recorded, so that it can be cancelled."""


@dataclass(frozen=True)
class NightOrder:
    """An order for the 24 Hour Market with what was asked and seen of it since. Only such an order is ever cancelled."""

    account: str
    ref: str
    state: str
    order_id: str | None
    symbol: str
    side: str
    quantity: float
    limit_price: float
    submitted_at: datetime
    asks: int  # How often its end was asked for.
    asked_at: datetime | None  # When that was first done.
    ended_at: datetime | None  # When its end was first seen.
    rejected: bool  # Robinhood took it and then did not let it trade.
    filled: float

    @property
    def open(self) -> bool:
        return self.state in {"submitting", "unknown", "open"}

    @property
    def ticket(self) -> dict:
        """It as `unresolved_tickets` describes an order, for the judge in settling.py."""
        return {"ref": self.ref, "order_id": self.order_id, "symbol": self.symbol, "side": self.side, "dollar_amount": None,
                "quantity": self.quantity, "limit_price": self.limit_price, "market_hours": NIGHT_ROUTE[1],
                "submitted_at": self.submitted_at.isoformat()}

    @property
    def rest(self) -> float:
        return max(0.0, self.quantity - self.filled)

    @property
    def text(self) -> str:
        return f"{self.side} {self.quantity:g} {self.symbol} at ${self.limit_price:.2f}"

    @property
    def until(self) -> datetime:
        return night_order_ends(self.submitted_at)


def night_order_ends(submitted_at: datetime) -> datetime:
    """When Robinhood ends a night order by itself: at the end of its trading day, 8 PM New York time or 5 PM on a half day."""
    return session_bounds(submitted_at, NIGHT_ROUTE[1])[1]


def night_orders(db: sqlite3.Connection, since: datetime, account: str | None = None) -> list[NightOrder]:
    """The night orders sent or ended since then, the latest first, and in any case one whose end is not known yet."""
    found = []
    for owner, ref, state, order_id, payload, *times, asks, failed_at, filled in db.execute(
            "SELECT i.account,i.ref,i.state,i.order_id,i.payload,d.submitted_at,n.asked_at,n.ended_at,n.asks,u.absent_at,TOTAL(f.quantity) "
            "FROM equity_v1_night_orders n JOIN equity_v1_intents i ON i.ref=n.ref JOIN equity_v1_dispatch d ON d.ref=n.ref "
            "LEFT JOIN equity_v1_unanswered u ON u.ref=n.ref "
            "LEFT JOIN equity_v1_fills f ON f.ref=n.ref WHERE (?1 IS NULL OR i.account=?1) "
            "AND (d.submitted_at>=?2 OR n.ended_at>=?2 OR i.state IN ('submitting','unknown','open')) "
            "GROUP BY n.ref ORDER BY d.submitted_at DESC", (account, since.astimezone(UTC).isoformat())):
        ticket = json.loads(payload)
        submitted, asked, ended = (at and datetime.fromisoformat(at) for at in times)
        found.append(NightOrder(owner, ref, state, order_id, ticket["symbol"], ticket["side"], ticket["quantity"], ticket["limit_price"],
                                submitted, asks, asked, ended, state == "terminal" and failed_at is not None, filled))
    return found


def for_the_night(ticket: dict) -> bool:
    """Whether a recorded ticket went to the 24 Hour Market, as `night` says of one that is not recorded yet."""
    return ticket.get("market_hours") == NIGHT_ROUTE[1]


class Holding(NamedTuple):
    """What the fills of one symbol leave."""

    shares: float = 0.0
    cost: float = 0.0  # At the average price of its shares, with the fees.
    opened_at: str = ""
    at_night: bool = False  # Whether a night order bought it.


def replay_fills(db: sqlite3.Connection, account: str, before: str = "9999") -> Iterator[tuple[sqlite3.Row, Holding, Holding]]:
    """Every recorded fill before a time, the oldest first, with what was held of its symbol before it and what after it."""
    held: dict[str, Holding] = {}
    for fill in db.execute("SELECT f.ref,f.symbol,f.side,f.quantity,f.price,f.fee,f.executed_at,i.payload FROM equity_v1_fills f "
                           "JOIN equity_v1_intents i ON i.ref=f.ref WHERE f.account=? AND f.executed_at<? ORDER BY f.executed_at,f.execution_id", (account, before)):
        was = held.get(fill["symbol"], Holding())
        if fill["side"] == "buy":
            # On top of a rest that cannot be sold a new holding begins.
            began = (fill["executed_at"], for_the_night(json.loads(fill["payload"]))) if was.shares * fill["price"] <= RESIDUE_USD else was[2:]
            now = Holding(was.shares + fill["quantity"], was.cost + fill["quantity"] * fill["price"] + fill["fee"], *began)
        else:
            left = max(0.0, was.shares - fill["quantity"])
            now = Holding(left, was.cost * left / was.shares if was.shares else 0.0, *was[2:])
        held[fill["symbol"]] = now
        yield fill, was, now


def counted_dollars(order) -> float | None:
    """What an order counts toward the daily amount, or None when it does not count as an order either.

    A night order may wait in vain, so once it has ended only what it filled counts. Every other one counts in full.
    """
    if order["state"] != "terminal" or not for_the_night(json.loads(order["payload"])):
        return order["notional"]
    return order["paid"] or None


def used_up(orders: int, traded: float, max_orders: int, max_daily_notional_usd: float) -> bool:
    """Whether what counts today leaves no room for another purchase. One may be smaller than the largest order that is allowed."""
    return orders >= max_orders or traded + RESIDUE_USD > max_daily_notional_usd


def other_terms(intent: dict, order: BrokerOrder, *, known: bool) -> str:
    """Which of our terms the broker's record of an order does not have; empty when it has them all. Of an order that is
    `known` to be ours neither its route counts nor what the record leaves out."""
    if not known and any(str(order.raw.get(theirs)).strip().lower() != intent[ours] for theirs, ours in (
            ("type", "order_type"), ("time_in_force", "time_in_force"), ("market_hours", "market_hours"))):
        return "route"
    for name, expected, actual, tolerance in (
            ("amount", intent["quantity"], order.quantity, 1e-8), ("amount", intent["dollar_amount"], order.dollar_amount, 1e-8),
            ("price", intent["limit_price"], order.raw.get("price"), 1e-6)):
        if expected is None or known and actual is None:
            continue
        try:
            same = math.isclose(expected, float(actual), rel_tol=1e-9, abs_tol=tolerance)
        except (TypeError, ValueError):
            same = False
        if not same:
            return name
    return ""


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

    def acquire_lease(self, account: str, owner: str, *, now: datetime, ttl_seconds: float = LEASE_SECONDS) -> None:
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
        expires = now.astimezone(UTC) + timedelta(seconds=LEASE_SECONDS)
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

    def away_since(self, account: str) -> datetime | None:
        """Since when nobody has looked whether another device trades this account: from the last sign of life of the engine that held
        it, which its lease shows. It is noted until a look, so that a next process that ends before one does not lose it."""
        with self.transaction():
            lease = self._db.execute("SELECT expires_at FROM equity_v1_engine_lease WHERE account=?", (account,)).fetchone()
            if lease:
                alive = datetime.fromisoformat(lease["expires_at"]) - timedelta(seconds=LEASE_SECONDS)
                self._db.execute("INSERT OR IGNORE INTO equity_v1_away VALUES(?,?)", (account, alive.isoformat()))
            row = self._db.execute("SELECT since FROM equity_v1_away WHERE account=?", (account,)).fetchone()
        return datetime.fromisoformat(row["since"]) if row else None

    def looked(self, account: str) -> None:
        with self.transaction():
            self._db.execute("DELETE FROM equity_v1_away WHERE account=?", (account,))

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
            payload = self._db.execute("SELECT payload FROM equity_v1_intents WHERE ref=?", (ref,)).fetchone()["payload"]
            if for_the_night(json.loads(payload)):
                self._db.execute("INSERT INTO equity_v1_night_orders(ref) VALUES(?)", (ref,))

    def night_orders(self, account: str | None, since: datetime) -> list[NightOrder]:
        with self._lock:
            return night_orders(self._db, since, account)

    def note_cancel(self, ref: str, asked_at: datetime) -> None:
        """Record that the end of a night order is being asked for, before the request goes out."""
        with self.transaction():
            if self._db.execute("UPDATE equity_v1_night_orders SET asked_at=COALESCE(asked_at,?),asks=asks+1 WHERE ref=?",
                                (asked_at.astimezone(UTC).isoformat(), ref)).rowcount != 1:
                raise ValueError("Only a night order of GRANDE may be cancelled")

    def reopen(self, ref: str) -> bool:
        """Follow an order again that shows signs of life after its end, or its absence, was recorded. One without a number is
        looked for again. Not beside another open one, so False says that nothing has changed."""
        with contextlib.suppress(sqlite3.IntegrityError), self.transaction():
            self._db.execute("UPDATE equity_v1_intents SET state=CASE WHEN order_id IS NULL THEN 'unknown' ELSE 'open' END "
                             "WHERE ref=? AND state IN ('terminal','resolved_absent')", (ref,))
            self._db.execute("UPDATE equity_v1_night_orders SET ended_at=NULL WHERE ref=?", (ref,))
            return True
        return False

    def daily_usage(self, account: str, day: str) -> dict:
        requested = date.fromisoformat(day)
        since = datetime.combine(requested - timedelta(days=2), time(), tzinfo=UTC)  # Only to leave old orders out of the count.
        with self._lock:
            rows = self._db.execute(
                "SELECT i.state,i.payload,d.submitted_at,d.notional,TOTAL(f.quantity*f.price) AS paid FROM equity_v1_intents i "
                "LEFT JOIN equity_v1_dispatch d ON i.ref=d.ref LEFT JOIN equity_v1_fills f ON f.ref=i.ref WHERE i.account=? "
                "AND i.state NOT IN ('reserved','abandoned') AND (d.submitted_at IS NULL OR d.submitted_at>=?) GROUP BY i.ref",
                (account, since.isoformat()),
            ).fetchall()
        count, amount = 0, 0.0
        for row in rows:
            if row["submitted_at"] is None:
                raise ValueError("Attempted stock order lacks durable usage provenance")
            when = datetime.fromisoformat(row["submitted_at"])
            if when.tzinfo is None or not math.isfinite(row["notional"]) or row["notional"] <= 0:
                raise ValueError("Invalid durable stock usage")
            if trading_date(when, "all_day_hours") == requested and (dollars := counted_dollars(row)) is not None:
                count += 1
                amount += dollars
        return {"orders": count, "notional": amount}

    def prepared_on(self, account: str, day: str) -> bool:
        """Whether an order was made on this trading day, so that the account was read before it. One that only got the owner's yes
        on this day counts for it and was made earlier."""
        since = datetime.combine(date.fromisoformat(day) - timedelta(days=2), time(), tzinfo=UTC)
        with self._lock:
            rows = self._db.execute("SELECT i.payload FROM equity_v1_intents i JOIN equity_v1_dispatch d ON d.ref=i.ref "
                                    "WHERE i.account=? AND i.state<>'abandoned' AND d.submitted_at>=?", (account, since.isoformat())).fetchall()
        return any(trading_date(datetime.fromisoformat(json.loads(row["payload"])["created_at"]), "all_day_hours").isoformat() == day for row in rows)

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

    def holdings_opened(self, account: str) -> dict[str, tuple[str, bool]]:
        """When each holding began, and whether a night order bought it."""
        held = {}
        with self._lock:
            for fill, was, now in replay_fills(self._db, account):
                if fill["side"] == "sell" and fill["quantity"] - was.shares > 1e-8:
                    raise ValueError("Execution history implies short inventory")
                held[fill["symbol"]] = now
        return {symbol: (now.opened_at, now.at_night) for symbol, now in held.items() if now.shares > 1e-8}

    def bought_at_night(self, account: str) -> set[str]:
        """What is held since a night order bought it."""
        with self._lock:
            if self._db.execute("SELECT 1 FROM equity_v1_night_orders LIMIT 1").fetchone() is None:
                return set()  # Without a night there is no need to read years of fills.
        return {symbol for symbol, (_, at_night) in self.holdings_opened(account).items() if at_night}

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

    def abandon_reserved(self, ref: str, *, unsent: bool = False):
        """Release only a ticket proven never to have crossed the dispatch boundary. One that is recorded as being sent is that
        only for the engine that was about to send it, and says so with `unsent`."""
        with self.transaction():
            cursor = self._db.execute(
                "UPDATE equity_v1_intents SET state='abandoned' WHERE ref=? AND (state='reserved' OR ? AND state='submitting')", (ref, unsent)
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

    def sent(self, ref: str) -> dict:
        """When an order went out, by which the records name it, and whether Robinhood has it for all that is known."""
        with self._lock:
            row = self._db.execute("SELECT d.submitted_at,i.state FROM equity_v1_intents i JOIN equity_v1_dispatch d ON d.ref=i.ref "
                                   "WHERE i.ref=?", (ref,)).fetchone()
        return {"at": row["submitted_at"], "taken": row["state"] in {"open", "terminal"}}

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
                   for key in ("symbol", "side", "order_type", "dollar_amount", "quantity", "limit_price", "market_hours", "created_at")}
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

    def _went_out(self, ref: str, order: BrokerOrder, observed_at: datetime, waited: datetime | None) -> None:
        """An order that needed the owner's yes was at the market only from then on. Its minute, its day and its time in the records
        count from there: when it was last seen waiting, when Robinhood made it, or at the latest its first fill."""
        row = self._db.execute("SELECT d.submitted_at,u.kind FROM equity_v1_dispatch d LEFT JOIN equity_v1_unanswered u ON u.ref=d.ref "
                               "WHERE d.ref=?", (ref,)).fetchone()
        if row["kind"] != "approval":
            return
        filled = min((execution.timestamp for execution in order.executions), default=None) if order_is_terminal(order) else None
        out = min(observed_at, max(filter(None, (order.created_at, waited, filled)))).astimezone(UTC)
        if out > datetime.fromisoformat(row["submitted_at"]):
            self._db.execute("UPDATE equity_v1_dispatch SET submitted_at=? WHERE ref=?", (out.isoformat(), ref))

    def record_unlisted_fill(self, account: str, ref: str, quantity: float, *, seen_at: datetime) -> None:
        """Record an order that Robinhood took as filled with the shares that the holdings show, at the price that it was sent for."""
        with self.transaction():
            row = self._db.execute("SELECT i.payload,i.state,d.submitted_at,d.notional FROM equity_v1_intents i JOIN equity_v1_dispatch d "
                                   "ON d.ref=i.ref WHERE i.ref=? AND i.account=?", (ref, account)).fetchone()
            if row is None or row["state"] != "open" or not quantity > 0:
                raise ValueError("Only an order that is still open can be found in the holdings")
            ticket = json.loads(row["payload"])
            self._db.execute("INSERT INTO equity_v1_fills VALUES(?,?,?,?,?,?,?,?,?)", (
                account, f"held-{ref}", ref, ticket["symbol"], ticket["side"], quantity, row["notional"] / quantity, 0.0, row["submitted_at"]))
            self._db.execute("UPDATE equity_v1_intents SET state='terminal' WHERE ref=?", (ref,))
            self._db.execute("UPDATE equity_v1_night_orders SET ended_at=? WHERE ref=?", (seen_at.astimezone(UTC).isoformat(), ref))

    def observe(self, account: str, ref: str, order: BrokerOrder, *, observed_at: datetime, ours: bool = False,
                waited: datetime | None = None) -> bool:
        """Record a broker order identified by our exact reference or its already bound id.

        Once an id is bound, only that id identifies the order: Robinhood lists it under a reference of its own if it
        went through an approval. `ours` says that execution/settling.py has recognised an order without our reference.
        `waited` is when its request was last seen waiting for the owner.
        Creation times never decide identity: the two clocks may differ. Returns True when a
        newly bound order is dated before its ticket, which means this computer's clock is ahead.
        A night order with other terms than ours is recorded all the same, and then raises TicketDiffers once.
        """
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
            night = self._db.execute("SELECT differs FROM equity_v1_night_orders WHERE ref=?", (ref,)).fetchone()
            # Once the day's order is known to be ours, it counts whatever the list leaves out or calls its route: refusing it would
            # only hide what is held. A night order with other terms is cancelled, so its terms are compared at every reading.
            differing = other_terms(intent, order, known=night is None and (row["order_id"] is not None or ours))
            if differing and night is None:
                raise ValueError(f"Provider {differing} does not match the recorded ticket")
            if order.executions:  # The list knows them better than the holdings, if those had to tell the fill.
                self._db.execute("DELETE FROM equity_v1_fills WHERE account=? AND execution_id=?", (account, f"held-{ref}"))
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
            if row["order_id"] is None:
                self._went_out(ref, order, observed_at, waited)
            if row["state"] != "terminal":  # Rejected, it failed like one that never arrived. Taken after all, it did not fail.
                failed = normalized_order_state(order.state) in REJECTED_ORDER_STATES and not order.executions
                if failed:
                    self.note_unanswered(ref, kind="rejected")
                self._db.execute("UPDATE equity_v1_unanswered SET absent_at=? WHERE ref=?",
                                 (observed_at.astimezone(UTC).isoformat() if failed else None, ref))
            if night is not None:
                self._db.execute("UPDATE equity_v1_night_orders SET differs=?,ended_at=COALESCE(ended_at,?) WHERE ref=?", (
                    bool(differing or night["differs"]), observed_at.astimezone(UTC).isoformat() if terminal else None, ref))
        if differing and not night["differs"]:
            raise TicketDiffers(f"Robinhood recorded another {differing} than the one sent, so GRANDE cancels the order and stops")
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
