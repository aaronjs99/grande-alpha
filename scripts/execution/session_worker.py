"""One user-started session controller shared by local desktop and CLI clients."""

from __future__ import annotations

import asyncio
import contextlib
import sqlite3
from typing import Any

from grande_alpha import __version__
from grande_alpha.execution.worker_control import WorkerControlStore, WorkerState
from grande_alpha.execution.worker_ipc import failure_text


class SessionWorker:
    """Serialize live session commands while a durable stop fence remains independent.

    The runtime owns broker resources. Stop updates SQLite first, then cancels
    its task, so a stalled broker read cannot leave a valid local start intent.
    """

    def __init__(self, control: WorkerControlStore, runtime: Any) -> None:
        self.control = control
        self.runtime = runtime
        self._task: asyncio.Task | None = None
        self._phase = "Idle"
        self._last_error = ""
        self._stopping = 0
        self._shutting_down = False
        self.shutdown_requested = asyncio.Event()

    def status(self) -> dict:
        state = self.control.current()
        # An error means that the session has ended, also while a full disk keeps its end from being recorded.
        running = state.running and not self._last_error
        return {
            "version": __version__,
            "running": running,
            "phase": self._phase if self._phase in {"Error", "Recovery blocked", "Reviewed", "Authorized", "Stopped"} else getattr(self.runtime, "phase", self._phase),
            "account_masked": getattr(self.runtime, "account_masked", ""),
            "account": state.account,
            "scope_digest": state.scope_digest,
            "connected": bool(getattr(self.runtime, "connected", False)),
            "approvals_required": getattr(self.runtime, "approvals_required", False),
            "broker_context_seen": getattr(self.runtime, 'broker_context_seen', None),
            "data_coverage": getattr(self.runtime, "coverage", {}),
            "last_data_at": getattr(self.runtime, "last_data_at", None),
            "last_cycle": dict(getattr(self.runtime, "last_cycle", {}) or {}),
            "research": self.runtime.research_status() if hasattr(self.runtime, "research_status") else {},
            "error": self._last_error,
            "generation": state.generation,
            **({"order_unresolved": False, "held": []} if running else self.control.left_behind()),
        }

    async def handle(self, operation: str, payload: dict) -> dict:
        if operation in {
            "connect", "review", "authorize", "start", "recovery_ack", "resolve_order",
            "research_enable", "research_paper_start",
        }:
            if self._stopping or self._shutting_down:
                raise RuntimeError("The worker is stopping; wait for cleanup before starting another session")
            if hasattr(self.runtime, "allow_reopen"):
                self.runtime.allow_reopen(True)
        if operation == "status":
            if hasattr(self.runtime, "recheck_approvals"):
                self.runtime.recheck_approvals()
            return self.status()
        if operation == "connect":
            if payload and set(payload) != {"authenticate"}:
                raise ValueError("Connect accepts only authenticate")
            result = await self.runtime.connect(bool(payload.get("authenticate", True)))
            self._phase = "Connected"
            return result
        if operation == "review":
            required = {"candidate_path", "authorization_path", "earnings_database", "poll_seconds"}
            if set(payload) != required:
                raise ValueError("Review requires exact candidate, permit, data and interval fields")
            if self.control.current().running:
                raise RuntimeError("Stop trading before reviewing another candidate")
            await self.runtime.stop_research()
            summary = await self.runtime.review(payload)
            state = self.control.review(
                account=summary["account"], scope_digest=summary["scope_digest"],
                candidate_path=payload["candidate_path"],
                authorization_path=payload["authorization_path"],
                earnings_database=payload["earnings_database"],
                poll_seconds=payload["poll_seconds"],
            )
            self.runtime.last_cycle = {}  # That check was of an earlier setup, perhaps of another account.
            self._phase = "Reviewed"
            return {**summary, "generation": state.generation}
        if operation == "authorize":
            if set(payload) - {"withdraw_earlier"} != {"phrase"}:
                raise ValueError("Authorization requires an exact approval phrase")
            state = self.control.current()
            if state.running or not state.scope_digest:
                raise RuntimeError("Review a stopped session before authorizing")
            if payload["phrase"] != f"AUTHORIZE {state.scope_digest}":
                raise RuntimeError("Exact-scope authorization was declined")
            result = self.runtime.authorize(state, withdraw_earlier=payload.get("withdraw_earlier") is True)
            self._phase = "Authorized"
            return {**result, "generation": state.generation}
        if operation == "start":
            if set(payload) != {"scope_digest", "expected_generation"}:
                raise ValueError("Start requires the reviewed scope and control generation")
            if self._task is not None and not self._task.done():
                raise RuntimeError("Wait for the previous runner to stop before starting again")
            state = self.control.current()
            if payload["scope_digest"] != state.scope_digest:
                raise RuntimeError("Start scope differs from the reviewed scope")
            if type(payload["expected_generation"]) is not int or payload["expected_generation"] != state.generation:
                raise RuntimeError("Worker control changed since review; review and approve again")
            state.require_supported_interval()
            if self.runtime.permit(state) is not True:
                raise RuntimeError("Exact user permit was not verified")
            await self.runtime.stop_research()
            if self._stopping or self._shutting_down:
                raise RuntimeError("Start was cancelled because the worker is stopping")
            state = self.control.start(state.scope_digest, expected_generation=payload["expected_generation"])
            self._launch(state, recover=False)
            return self.status()
        if operation == "stop":
            if payload:
                raise ValueError("Stop does not accept extra fields")
            return await self.stop()
        if operation == "revoke":
            if set(payload) != {"phrase"}:
                raise ValueError("Revocation requires the exact account phrase")
            state = self.control.current()
            if payload["phrase"] != f"REVOKE {state.account}":
                raise RuntimeError("Exact-account revocation was declined")
            await self.stop()
            self.runtime.revoke(state)
            return {"revoked": True, "orders_cancelled": False}
        if operation == "recovery_ack":
            if payload:
                raise ValueError("Recovery acknowledgement does not accept extra fields")
            return self.runtime.recovery_ack(self.control.current())
        if operation == "resolve_order":
            state = self.control.current()
            if not payload:
                return {"unresolved": self.runtime.unresolved_orders(state)}
            if set(payload) not in ({"ref"}, {"ref", "phrase"}, {"ref", "phrase", "order_id"}) or any(
                    not isinstance(value, str) or not value for value in payload.values()):
                raise ValueError("Resolving an order requires its reference and the exact phrase")
            if state.running or (self._task is not None and not self._task.done()):
                raise RuntimeError("Stop trading before resolving an order")
            ref, order_id = payload["ref"], payload.get("order_id", "")
            if "phrase" in payload and payload["phrase"] != f"{'TAKE' if order_id else 'RESOLVE'} {ref}":
                raise RuntimeError("Order resolution was declined")
            return await self.runtime.resolve_order(state, ref, absent="phrase" in payload and not order_id, order_id=order_id)
        if operation == "research_enable":
            if payload:
                raise ValueError("Research enable does not accept extra fields")
            return await self.runtime.enable_research(self.control.current())
        if operation == "research_disable":
            if payload:
                raise ValueError("Research disable does not accept extra fields")
            return await self.runtime.stop_research()
        if operation == "research_paper_start":
            required = {
                "source", "initial_cash", "trade_cash", "loop_demo", "news_enabled",
                "social_enabled", "local_ai_enabled", "local_ai_model",
            }
            if set(payload) - {"strategy"} != required:
                raise ValueError("Paper start requires source and explicit virtual cash values")
            return await self.runtime.start_paper_research(self.control.current(), payload)
        if operation == "research_paper_stop":
            if payload:
                raise ValueError("Paper stop does not accept extra fields")
            return await self.runtime.stop_paper_research()
        if operation == "shutdown":
            if payload:
                raise ValueError("Shutdown does not accept extra fields")
            self._shutting_down = True
            try:
                await self.stop()
                try:
                    report = await self.runtime.cleanup_report(self.control.current())
                except Exception:
                    report = {"broker_verified": False, "orders_cancelled": False,
                              "warning": "Broker cleanup status could not be verified"}
            finally:
                self.shutdown_requested.set()
            return {"stopped": True, "process_exiting": True, **report}
        raise ValueError("Unsupported worker operation")

    def _launch(self, state: WorkerState, *, recover: bool) -> None:
        if self._task is not None and not self._task.done():
            raise RuntimeError("A live runner already owns this worker")
        self._phase = "Recovering" if recover else "Starting"
        self._last_error = ""
        self.runtime.last_cycle = {}  # The last check of an earlier session says nothing about this one.
        self._task = asyncio.create_task(self.runtime.run(state, recover=recover))
        self._task.add_done_callback(lambda task: self._finished(task, state.generation))

    def _finished(self, task: asyncio.Task, generation: int) -> None:
        error = None if task.cancelled() else task.exception()
        if task is not self._task:
            return
        try:
            ended_itself = self.control.current().running
            state = self.control.stop(expected_generation=generation)
        except sqlite3.Error:
            self._phase = "Error"
            self._last_error = "The session ended, but local records cannot be written; check free disk space"
            asyncio.get_running_loop().call_later(5, self._finished, task, generation)
            return
        self._task = None
        told = failure_text("live session", error) if error is not None else ""  # It also writes worker.log.
        if state.running or state.generation != generation + 1:
            # Stop or a newer review/start already superseded this runner.
            return
        if error is not None and ended_itself:
            self._last_error = told
            self._phase = "Error"
        elif task.cancelled() and ended_itself:
            self._last_error = "The approval, its time window or the account lease ended during a check"
            self._phase = "Error"
        else:
            self._phase = "Stopped"
        if hasattr(self.runtime, "disable_research"):
            with contextlib.suppress(Exception):
                self.runtime.disable_research()

    async def recover(self) -> None:
        if self._stopping or self._shutting_down:
            return
        state = self.control.current()
        if not state.running:
            return
        try:
            state.require_supported_interval()
            if self.runtime.permit(state) is not True:
                raise RuntimeError("Recovered user permit was not verified")
            self._launch(state, recover=True)
        except Exception as error:
            self.control.stop()
            self._phase = "Recovery blocked"
            self._last_error = failure_text("recovery", error)

    async def stop(self) -> dict:
        self._stopping += 1
        try:
            self.control.stop()
            if hasattr(self.runtime, "allow_reopen"):
                self.runtime.allow_reopen(False)
            task = self._task
            if task is not None and not task.done():
                task.cancel()  # First, so a waiting order cannot go out while research stops.
            with contextlib.suppress(Exception):
                await self.runtime.stop_research()
            self._phase = "Stopped"
            if task is not None and not task.done():
                with contextlib.suppress(asyncio.CancelledError, Exception):  # How it ended is told by _finished.
                    await asyncio.wait_for(task, timeout=5)
            return self.status()
        finally:
            self._stopping -= 1

    async def close(self) -> None:
        await self.stop()
        await self.runtime.close()
