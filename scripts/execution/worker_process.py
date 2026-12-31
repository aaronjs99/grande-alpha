"""Start and supervise the current user's local trading worker."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from grande_alpha.configuration.config import data_dir
from grande_alpha.execution.process_lock import ProcessLock
from grande_alpha.execution.session_runtime import BrokerSessionRuntime
from grande_alpha.execution.session_worker import SessionWorker
from grande_alpha.execution.worker_control import WorkerControlStore
from grande_alpha.execution.worker_ipc import LocalControlClient, LocalControlError, LocalControlServer
from grande_alpha.execution.worker_status import current_worker_status


async def serve(runtime_data_dir: Path, *, recover_existing: bool = True) -> int:
    """Own the broker and execution lease until the user requests shutdown."""
    lock = ProcessLock(runtime_data_dir / "app.lock")
    if not lock.acquire(timeout_seconds=0.1):
        return 2
    control = None
    server = None
    worker = None
    try:
        control = WorkerControlStore(runtime_data_dir / "grande_alpha.db")
        if not recover_existing and control.current().running:
            # A demo/Connect click must never inherit a later live Start from
            # another client. Check under the owning process lock, before
            # broker creation, IPC credentials, or any recovery operation.
            logging.error("Non-recovering startup refused saved live intent; record Stop before retrying")
            return 3
        worker = SessionWorker(control, BrokerSessionRuntime(runtime_data_dir, control=control))
        server = LocalControlServer(runtime_data_dir, worker.handle)
        await server.start()
        await worker.recover()  # Without a saved session it only ends a night order that was left open.
        await worker.shutdown_requested.wait()
        # Let the final command response leave its pipe before closing it.
        await asyncio.sleep(0.1)
        return 0
    finally:
        try:
            # First end a pending sign-in: the server waits for the client that asked for it.
            if worker is not None:
                await worker.close()
        finally:
            try:
                if server is not None:
                    await server.close()
            finally:
                if control is not None:
                    control.close()
                lock.release()


async def end_night_orders(directory: Path) -> None:
    """Without a session and without a worker: have a night order cancelled that was left open. Nothing else is sent."""
    lock = ProcessLock(directory / "app.lock")
    if not lock.acquire(timeout_seconds=0.1):
        return  # A worker lives, and it looks after its orders.
    try:
        with contextlib.closing(WorkerControlStore(directory / "grande_alpha.db")) as control:
            runtime = BrokerSessionRuntime(directory, control=control)
            try:
                runtime.look_after_orders()
                while runtime.ending_order:  # The first seconds, in which it asks again and again.
                    await asyncio.sleep(0.1)
            finally:
                await runtime.close()
    finally:
        lock.release()


def _start_process(target: Path, recover_existing: bool) -> subprocess.Popen:
    """Start the worker as a hidden process of its own."""
    executable = Path(sys.executable)
    packaged = bool(getattr(sys, "frozen", False))
    if packaged:
        executable = executable.with_name("GRANDEAlpha.exe")  # The packaged command line starts the same worker, too.
    elif os.name == "nt" and executable.name.lower() != "pythonw.exe":
        windowed = executable.with_name("pythonw.exe")
        if not windowed.is_file():
            raise RuntimeError("This Python installation has no pythonw.exe for a hidden worker")
        executable = windowed
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    command = ([str(executable), "--worker"] if packaged else
               [str(executable), "-m", "grande_alpha.execution.worker_process"])
    if not recover_existing:
        command.append("--no-recovery")
    with (target / "worker-startup.log").open("wb") as startup_log:
        return subprocess.Popen(
            command + ["--data-dir", str(target)],
            stdin=subprocess.DEVNULL, stdout=startup_log, stderr=subprocess.STDOUT,
            cwd=str(target), close_fds=True, creationflags=creationflags,
            start_new_session=os.name != "nt",
        )


def launch_worker(runtime_data_dir: Path | None = None, *, timeout_seconds: float = 30, recover_existing: bool = True,
                  start: Callable[[Path, bool], Any] = _start_process) -> LocalControlClient:
    """Return the existing worker or start one; what ``start`` returns has a ``poll`` for the exit code."""
    target = Path(runtime_data_dir or data_dir()).resolve()
    client = LocalControlClient(target)
    try:
        current_worker_status(client, timeout_seconds=0.5)
        return client
    except (LocalControlError, OSError):
        pass
    target.mkdir(parents=True, exist_ok=True)
    process = start(target, recover_existing)
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        try:
            current_worker_status(client, timeout_seconds=0.5)
            return client
        except (LocalControlError, OSError):
            exit_code = process.poll()
            if exit_code == 3:
                raise RuntimeError(
                    "A saved live session is still marked running, so nothing was started. End it with STOP "
                    "in the app or `session stop`, or continue it with `session resume`"
                ) from None
            if exit_code not in {None, 2}:
                raise RuntimeError(
                    f"The local worker refused startup; inspect {target / 'worker.log'} "
                    f"and {target / 'worker-startup.log'}"
                ) from None
            time.sleep(0.05)
    raise RuntimeError(
        f"The local worker did not become available; inspect {target / 'worker-startup.log'}"
    )


def keep_log(directory: Path) -> None:
    """Write this worker's own messages to its log file."""
    logging.basicConfig(
        filename=directory / "worker.log", level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    # The MCP library logs provider replies and token errors in full, partly on the root logger;
    # GRANDE logs its own failures.
    for handler in logging.getLogger().handlers:
        handler.addFilter(lambda record: re.search(r"(^|[\\/])mcp[\\/](client|shared)[\\/]", record.pathname) is None)


def run_worker(directory: Path, *, recover_existing: bool) -> int:
    """Serve until shutdown in the calling thread and return the exit code."""
    try:
        return asyncio.run(serve(directory, recover_existing=recover_existing))
    except Exception:
        logging.exception("The local worker stopped unexpectedly")
        return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="grande-alpha-worker")
    parser.add_argument("--data-dir", type=Path, default=data_dir())
    parser.add_argument("--no-recovery", action="store_true",
                        help="Refuse saved live intent and start without automatic live recovery")
    args = parser.parse_args(argv)
    args.data_dir.mkdir(parents=True, exist_ok=True)
    keep_log(args.data_dir)
    return run_worker(args.data_dir, recover_existing=not args.no_recovery)


if __name__ == "__main__":
    raise SystemExit(main())
