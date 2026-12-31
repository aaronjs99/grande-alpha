"""Durable control state read by the worker immediately before submissions."""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from grande_alpha.domain.clock import utc_now
from grande_alpha.execution.equity_ledger import night_orders
from grande_alpha.strategy.mixed_portfolio import RESIDUE_USD

# Price history needs six samples within its 30-minute warm-up.
MIN_POLL_SECONDS, MAX_POLL_SECONDS = .25, 360


def check_poll(seconds: Any) -> None:
    """Refuse a rhythm of checks for a new approval, wherever it was entered."""
    if type(seconds) not in (int, float) or not MIN_POLL_SECONDS <= seconds <= MAX_POLL_SECONDS:
        raise ValueError(f"Seconds between checks: enter {MIN_POLL_SECONDS} to {MAX_POLL_SECONDS}")


@dataclass(frozen=True)
class WorkerState:
    generation: int = 0
    running: bool = False
    account: str = ""
    scope_digest: str = ""
    candidate_path: str = ""
    authorization_path: str = ""
    earnings_database: str = ""
    poll_seconds: float = 5.0

    def require_supported_interval(self) -> None:
        """Refuse a review saved before the longest interval was limited."""
        if not 0 < self.poll_seconds <= MAX_POLL_SECONDS:
            raise RuntimeError(f"The reviewed decision interval is longer than {MAX_POLL_SECONDS} seconds; "
                               "review again with a shorter one")


def left_behind(connection: sqlite3.Connection, besides: str = "") -> dict[str, Any]:
    """What GRANDE's own records call open or held at the broker, `besides` the account of a running session. Nothing manages it."""
    tables = {name for name, in connection.execute("SELECT name FROM sqlite_master")}
    if "equity_v1_fills" not in tables:
        return {"order_unresolved": False, "held": []}
    rows, now = [(state, account, json.loads(ticket)["side"]) for state, account, ticket in connection.execute(
        "SELECT state,account,payload FROM equity_v1_intents WHERE state IN ('submitting','unknown','open') AND account<>?", (besides,))], utc_now()
    states, accounts, sides = ({row[column] for row in rows} for column in (0, 1, 2))
    nights = [order for order in night_orders(connection, now) if order.open and order.account != besides] if "equity_v1_night_orders" in tables else []
    waiting = [order for order in nights if order.until > now and order.order_id]  # Without a number it may never have arrived.
    answered = states == {"open"}
    # The next session settles an order without an answer itself, unless one has looked and could not tell.
    unclear = "equity_v1_unanswered" in tables and connection.execute(
        "SELECT 1 FROM equity_v1_intents i JOIN equity_v1_unanswered u ON u.ref=i.ref WHERE i.state='unknown' AND u.unclear AND i.account<>?",
        (besides,)).fetchone()
    # Whoever approves an account lets GRANDE look there, and nowhere else.
    reviewed = connection.execute("SELECT account FROM worker_control WHERE id=1").fetchone() if "worker_control" in tables else None
    return {
        "order_unresolved": bool(rows),
        "order_unclear": bool(unclear),
        "order_side": sides.pop() if len(sides) == 1 else None,  # Whether more or less than `held` may be held by now.
        # It may fill until then, although nothing manages it.
        "night_order": {"text": waiting[0].text, "until": waiting[0].until.isoformat(),
                        "asked": waiting[0].asked_at and waiting[0].asked_at.isoformat()} if waiting else None,
        # An order of the night that may still fill, also one without a number. `night_order` names only one with a number.
        "night_open": any(order.until > now for order in nights),
        "order_open": answered,  # Robinhood had answered: it only has not ended yet.
        "order_over": answered and not waiting and len(nights) == len(rows),  # Its time has run out; whether it filled is not known.
        "order_elsewhere": bool(accounts and reviewed and reviewed[0] and reviewed[0] not in accounts),
        "held": [f"{quantity:.6f} {symbol}" for symbol, quantity in connection.execute(
            "SELECT symbol,SUM(held) FROM (SELECT symbol,SUM(CASE side WHEN 'buy' THEN quantity ELSE -quantity END) AS held "
            "FROM equity_v1_fills WHERE account<>? GROUP BY account,symbol HAVING held*MAX(price)>?) GROUP BY symbol", (besides, RESIDUE_USD))],
    }


class WorkerControlStore:
    """Keep start and stop state visible across processes and crashes.

    Every transition is a separate SQLite transaction. A second process may
    stop a worker whose event loop is waiting on a broker operation.
    """

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, timeout=5, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        try:
            self._db.execute("PRAGMA busy_timeout=5000")
            self._db.execute("PRAGMA synchronous=FULL")
            with self._db:
                self._db.execute(
                    "CREATE TABLE IF NOT EXISTS worker_control ("
                    "id INTEGER PRIMARY KEY CHECK(id=1), generation INTEGER NOT NULL, "
                    "running INTEGER NOT NULL CHECK(running IN (0,1)), account TEXT NOT NULL, "
                    "scope_digest TEXT NOT NULL, candidate_path TEXT NOT NULL, "
                    "authorization_path TEXT NOT NULL, earnings_database TEXT NOT NULL, "
                    "poll_seconds REAL NOT NULL CHECK(poll_seconds>0))"
                )
                self._db.execute(
                    "INSERT OR IGNORE INTO worker_control VALUES (1,0,0,'','','','','',5.0)"
                )
        except BaseException:
            self._db.close()  # Windows replaces or removes no file that is still open.
            raise

    def close(self) -> None:
        self._db.close()

    def left_behind(self, besides: str = "") -> dict[str, Any]:
        with self._lock:
            return left_behind(self._db, besides)

    def current(self) -> WorkerState:
        with self._lock:
            row = self._db.execute("SELECT * FROM worker_control WHERE id=1").fetchone()
        return WorkerState(
            generation=row["generation"], running=bool(row["running"]),
            account=row["account"], scope_digest=row["scope_digest"],
            candidate_path=row["candidate_path"],
            authorization_path=row["authorization_path"],
            earnings_database=row["earnings_database"], poll_seconds=row["poll_seconds"],
        )

    def review(
        self, *, account: str, scope_digest: str, candidate_path: str,
        authorization_path: str, earnings_database: str, poll_seconds: float,
    ) -> WorkerState:
        if not all(isinstance(value, str) and value.strip() for value in (
            account, scope_digest, candidate_path, authorization_path, earnings_database,
        )):
            raise ValueError("Review requires an account, scope and paths")
        check_poll(poll_seconds)
        with self._lock, self._db:
            row = self._db.execute("SELECT running FROM worker_control WHERE id=1").fetchone()
            if row["running"]:
                raise RuntimeError("Stop the current worker session before changing its review")
            self._db.execute(
                "UPDATE worker_control SET generation=generation+1, running=0, "
                "account=?, scope_digest=?, candidate_path=?, authorization_path=?, "
                "earnings_database=?, poll_seconds=? WHERE id=1",
                (account, scope_digest, candidate_path, authorization_path,
                 earnings_database, poll_seconds),
            )
        return self.current()

    def start(self, scope_digest: str, *, expected_generation: int | None = None) -> WorkerState:
        with self._lock, self._db:
            row = self._db.execute(
                "SELECT running,scope_digest,generation FROM worker_control WHERE id=1"
            ).fetchone()
            if row["running"]:
                raise RuntimeError("Worker session is already running")
            if expected_generation is not None and row["generation"] != expected_generation:
                raise RuntimeError("Worker control changed while start was being approved")
            if not row["scope_digest"] or scope_digest != row["scope_digest"]:
                raise RuntimeError("Start scope differs from the reviewed scope")
            changed = self._db.execute(
                "UPDATE worker_control SET generation=generation+1,running=1 "
                "WHERE id=1 AND running=0 AND generation=? AND scope_digest=?",
                (row["generation"], scope_digest),
            )
            if changed.rowcount != 1:
                raise RuntimeError("Worker control changed while start was being approved")
        return self.current()

    def stop(self, *, expected_generation: int | None = None) -> WorkerState:
        with self._lock, self._db:
            if expected_generation is None:
                self._db.execute(
                    "UPDATE worker_control SET generation=generation+1,running=0 WHERE id=1"
                )
            else:
                # A completed runner can fence only its own still-running intent.
                self._db.execute(
                    "UPDATE worker_control SET generation=generation+1,running=0 "
                    "WHERE id=1 AND running=1 AND generation=?",
                    (expected_generation,),
                )
        return self.current()

    def may_submit(self, generation: int, scope_digest: str) -> bool:
        state = self.current()
        return state.running and state.generation == generation and state.scope_digest == scope_digest


class WorkerPermission:
    """Combine durable worker intent with the independent user permit."""

    def __init__(
        self, control: WorkerControlStore, generation: int,
        user_permit: Callable[[str], bool],
    ) -> None:
        self.control = control
        self.generation = generation
        self.user_permit = user_permit

    def __call__(self, scope_digest: str) -> bool:
        if not self.control.may_submit(self.generation, scope_digest):
            raise RuntimeError("Worker trading was stopped or its reviewed scope changed")
        if self.user_permit(scope_digest) is not True:
            raise RuntimeError("The user permit does not approve this scope")
        return True
