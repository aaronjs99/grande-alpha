"""When a live session whose process ended may be continued without the owner, and how often.

What it may do is no question here: the approval that he typed still stands, and the worker checks it again as at every start.
Only the phone app continues by itself. At a PC a person sits, and `session resume` asks him.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing, suppress
from datetime import datetime, timedelta
from pathlib import Path

from grande_alpha.domain.clock import utc_now
from grande_alpha.domain.order_models import CLOCKS_DIFFER
from grande_alpha.execution.day_records import open_records
from grande_alpha.execution.equity_ledger import LEASE_SECONDS

TRIES, WITHIN = 3, timedelta(hours=1)
LASTING = 600  # Seconds. A session that has gone on for so long was continued well, and the count begins anew.
GAP = timedelta(hours=2)  # So long without a sign of life, and somebody may well have gone to another device meanwhile.


def _write(data_dir: Path) -> closing[sqlite3.Connection]:
    """Only an existing file: without its records no session can go on."""
    path = (data_dir / "grande_alpha.db").resolve(strict=True)
    return closing(sqlite3.connect(f"{path.as_uri()}?mode=rw", uri=True, timeout=5))


def last_sign(data_dir: Path) -> datetime | None:
    """When an engine last renewed its hold on an account, which one that lives does every few seconds."""
    with suppress(OSError, sqlite3.Error), open_records(data_dir) as db:
        renewed, = db.execute("SELECT MAX(expires_at) FROM equity_v1_engine_lease").fetchone()
        return datetime.fromisoformat(renewed) - timedelta(seconds=LEASE_SECONDS) if renewed else None
    return None


def hold_reason(seen: datetime | None, now: datetime, uptime: float) -> str:
    """Why a session does not go on by itself, or "" if it may. After a restart of the phone or a long gap another device may
    trade the account, so then the owner says whether this one does. `uptime` is how long ago the phone started."""
    if seen is None:
        return "GRANDE cannot tell when it last checked"
    off = now - seen
    if off.total_seconds() > uptime:  # No engine of this start of the phone can have left a sign so long ago.
        return "The phone was restarted"
    if off > GAP:
        return f"GRANDE was off for {int(off.total_seconds() // 3600)} hours"
    return "The phone's clock was set back" if off < -CLOCKS_DIFFER else ""


def count_try(data_dir: Path) -> None:
    """Note one more try before it begins, or refuse it. What cannot be noted is not tried.

    The refusal lasts until the owner continues himself or starts a new session.
    """
    with _write(data_dir) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS worker_continuations (generation INTEGER NOT NULL, at TEXT NOT NULL)")
        session, = db.execute("SELECT generation FROM worker_control WHERE id=1").fetchone()
        db.execute("DELETE FROM worker_continuations WHERE generation<>?", (session,))
        tries = [datetime.fromisoformat(at) for at, in db.execute(
            "SELECT at FROM worker_continuations ORDER BY rowid DESC LIMIT ?", (TRIES,))]
        if len(tries) == TRIES and tries[0] - tries[-1] < WITHIN:
            raise RuntimeError("Android ended it again and again")
        db.execute("INSERT INTO worker_continuations VALUES(?,?)", (session, utc_now().isoformat()))


def forget_tries(data_dir: Path) -> None:
    with _write(data_dir) as db, db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='worker_continuations'").fetchone():
            db.execute("DELETE FROM worker_continuations")
