"""Disconnected worker observations and emergency fencing of existing records.

Recorded intent is never evidence of a reachable worker or verified broker state.
Neither operation initializes or migrates a database.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from grande_alpha import __version__
from grande_alpha.execution.worker_control import left_behind

# How long nothing can be read or sold before that is a trouble. A missed check is none, and neither is the pause of five
# minutes that the exchange makes in a fund after a sudden move.
OUTAGE = timedelta(minutes=5)


class NeverRun(RuntimeError):
    """No worker was ever started here, so there is nothing that STOP could end."""


def leftover_text(status: dict[str, Any]) -> str:
    """Name what past sessions left at the broker; empty when GRANDE's records hold nothing open."""
    if night := status.get("night_order"):
        until = datetime.fromisoformat(night["until"])
        return (f"The night order to {night['text']} may still be open until {until:%I:%M %p} New York time on {until:%b} {until.day}. "
                "Cancel it in the Robinhood app.").replace(" 0", " ")
    if status.get("order_look") == "SETTLING":
        return "GRANDE is checking what became of the last order. It trades nothing meanwhile."
    if status.get("order_unresolved") is True:
        return ("An order was open or its outcome unknown when trading stopped. Check your orders and holdings in the "
                "Robinhood app.")
    if status.get("held"):
        return f"GRANDE recorded {', '.join(status['held'])} as held. No session manages that now."
    return ""


def outdated_worker(status: dict[str, Any]) -> str:
    """Explain a worker that an update left running; it keeps the code it was started with."""
    version = status.get("version")
    if version == __version__:
        return ""
    return (f"The background worker still runs {f'version {version}' if version else 'an earlier version'}, not "
            f"{__version__}. Close it with Stop and exit in the app or `session shutdown`, then connect "
            "and review again. Open orders and holdings stay at the broker meanwhile.")


def current_worker_status(client, *, timeout_seconds: float = 10) -> dict[str, Any]:
    """Read the status of a worker that is about to be used, and refuse one of another version."""
    status = client.request("status", {}, timeout_seconds=timeout_seconds)
    if outdated := outdated_worker(status):
        raise RuntimeError(outdated)
    return status


def _existing_database(data_dir: Path) -> Path:
    path = (data_dir / "grande_alpha.db").resolve(strict=True)
    if not path.is_file():
        raise RuntimeError("The worker control database is not a file")
    return path


def _recorded_intent(connection: sqlite3.Connection) -> tuple[int, bool]:
    if connection.execute("SELECT 1 FROM sqlite_master WHERE name='worker_control'").fetchone() is None:
        # Research commands create this database too; no worker has ever used it.
        raise FileNotFoundError("No worker has been started here")
    row = connection.execute(
        "SELECT generation,running FROM worker_control WHERE id=1"
    ).fetchone()
    if row is None:
        raise RuntimeError("No existing worker control record was found")
    generation, running = row
    if type(generation) is not int or not 0 <= generation < 2**63 - 1:
        raise RuntimeError("Worker control generation is invalid")
    if type(running) is not int or running not in (0, 1):
        raise RuntimeError("Worker control running intent is invalid")
    return generation, bool(running)


def _disconnected_status(record: str, intent: tuple[int, bool] | None = None, *, absent: bool = False,
                         behind: dict[str, Any] | None = None, error: str = "") -> dict[str, Any]:
    generation, recorded_running = intent if intent is not None else (None, None)
    behind = behind or {"order_unresolved": False, "held": []}
    stop_recorded = recorded_running is False
    if stop_recorded:
        phase = "Local stop recorded"
        guidance = (
            "Trading was stopped on this device, but the background worker does not answer, so its activity is "
            "unverified. Refresh status to retry the worker; verify orders and holdings at the broker."
            if not absent else
            " ".join(filter(None, ("Trading was stopped on this device. Connect to continue.", leftover_text(behind),
                                   "Orders and holdings were not checked since; verify them at the broker.")))
        )
    elif record == "missing":
        phase = "No worker record"
        guidance = (
            "No local worker control database was found. No stop or broker state is confirmed. "
            "Connect to begin a session, or verify any existing orders at the broker."
        )
    else:
        phase = "Unknown — worker unreachable"
        guidance = (
            "The worker may still be active. Refresh status to retry, or press STOP in the app or "
            "run `session stop` to record a local stop fence. After a crash, `session resume` continues a saved "
            "session. Verify orders and holdings at the broker."
        )
    return {
        "worker_reachable": False,
        "status_source": "read_only_local_control",
        "absent": absent,  # No worker process exists, so nothing watches; else one may only be silent.
        "connected": None,
        "running": None,
        "phase": phase,
        "control_record": record,
        "recorded_running": recorded_running,
        "generation": generation,
        "local_stop_recorded": stop_recorded,
        **behind,
        # Nothing can be running or open: no worker exists, or none was ever started.
        "idle": record == "missing" or stop_recorded and absent and not behind["order_unresolved"],
        "broker_verified": False,
        "orders_cancelled": False,
        "guidance": guidance,
        "control_error": error,
    }


def disconnected_worker_status(data_dir: Path, *, absent: bool = False) -> dict[str, Any]:
    """Read intent without initializing records, connecting a broker or granting authority.

    Say with `absent` that no worker process exists, not only that none answered.
    SQLite may create WAL sidecars to coordinate with a concurrent writer.
    """
    try:
        path = _existing_database(data_dir)
        with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=0.25)) as connection:
            intent = _recorded_intent(connection)
            behind = left_behind(connection)
    except FileNotFoundError:
        return _disconnected_status("missing")
    except (OSError, sqlite3.Error, RuntimeError) as error:
        return _disconnected_status("unavailable", error=str(error))
    return _disconnected_status("available", intent, absent=absent, behind=behind)


def session_end(status: dict[str, Any]) -> str:
    """Why the last live session ended without Stop; empty for any other state."""
    if status.get("phase") not in {"Error", "Recovery blocked"} or not status.get("error"):
        return ""
    return (f"Trading ended by itself. {status['error']}. Any holdings and open orders stay at the broker and are "
            "no longer managed; check them there.")


def refused_order(status: dict[str, Any]) -> str:
    """The due orders that Robinhood refused in the last check. The session goes on, so it would look healthy."""
    cycle = status.get("last_cycle")
    if status.get("running") is not True or not isinstance(cycle, dict) or cycle.get("status") != "RISK_BLOCKED":
        return ""
    return "; ".join(str(reason) for reason in cycle.get("reasons") or () if ": The broker" in str(reason))


def broker_silent(status: dict[str, Any], opened: datetime) -> bool:
    """Whether a running session has had no answer from Robinhood for so long since the market opened, by day or for the night."""
    cycle = status.get("last_cycle") or {}
    since = cycle.get("unread_since")
    if status.get("running") is not True or status.get("phase") not in {"Running", "Waiting for Robinhood"} or not since:
        return False
    return datetime.fromisoformat(cycle["at"]) - max(opened, datetime.fromisoformat(since)) > OUTAGE


def saved_live_session(data_dir: Path) -> dict[str, Any]:
    """Read the saved account, scope and running intent that `session resume` would recover."""
    try:
        path = _existing_database(data_dir)
        with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=5)) as connection:
            _generation, running = _recorded_intent(connection)
            account, scope_digest = connection.execute(
                "SELECT account,scope_digest FROM worker_control WHERE id=1"
            ).fetchone()
    except FileNotFoundError:
        return {"running": False, "account": "", "scope_digest": ""}
    except (OSError, sqlite3.Error) as error:
        raise RuntimeError("The saved worker control record could not be read") from error
    return {"running": running, "account": account, "scope_digest": scope_digest}


def continuing_status(data_dir: Path) -> dict[str, Any] | None:
    """What a worker that is just being started to go on with the saved session will say first. None if none goes on."""
    status = disconnected_worker_status(data_dir)
    if status["recorded_running"] is not True:
        return None
    return {"version": __version__, "running": True, "phase": "Recovering", "connected": False, "last_cycle": {}, "research": {}, "error": "",
            "generation": status["generation"], "order_unresolved": False, "held": []}


def stop_existing_worker(data_dir: Path) -> dict[str, Any]:
    """Commit an emergency fence only to an existing, valid singleton record."""
    try:
        path = _existing_database(data_dir)
        with closing(sqlite3.connect(f"{path.as_uri()}?mode=rw", uri=True, timeout=5)) as connection:
            connection.execute("PRAGMA synchronous=FULL")
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                generation, _running = _recorded_intent(connection)
                connection.execute(
                    "UPDATE worker_control SET generation=?,running=0 WHERE id=1",
                    (generation + 1,),
                )
        return {
            **_disconnected_status("available", (generation + 1, False)),
            "status_source": "durable_local_stop",
            "stopped": True,
        }
    except FileNotFoundError as error:
        raise NeverRun("Nothing was running, because no worker was ever started here") from error
    except (OSError, sqlite3.Error, RuntimeError) as error:
        raise RuntimeError(f"Local stop fence could not be recorded: {error}") from error
