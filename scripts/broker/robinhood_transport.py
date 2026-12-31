"""Authenticated MCP session ownership and bounded broker request transport."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import re
import time
import webbrowser
from contextlib import AsyncExitStack
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlparse

import anyio
import httpx
from mcp import ClientSession, McpError
from mcp.client.streamable_http import streamablehttp_client
from mcp.shared.auth import OAuthClientMetadata
from mcp.types import CONNECTION_CLOSED

from grande_alpha.broker.base import (
    BrokerError,
    BrokerReadUnavailable,
    LocalBrokerError,
    PlacementUnanswered,
    TicketRefused,
)
from grande_alpha.broker.oauth import CALLBACK_PORT, SIGN_IN_SECONDS, OAuthCallbackServer, StoredOAuthProvider
from grande_alpha.broker.robinhood_contract import _exception_details, _refused_placement, _tool_contract

TOOL_PRIORITIES = {
    "cancel_equity_order": 0,
    "place_equity_order": 1,
    "review_equity_order": 2,
}
TOOL_TIMEOUT_SECONDS = {
    "cancel_equity_order": 10.0,  # Half of what STOP waits for the end of a night order.
    "place_equity_order": 20.0,
    "review_equity_order": 15.0,
}
# A cancel request is none of these: asking twice for the end of an order changes nothing, and only the order list tells the end.
PLACEMENT_TOOLS = frozenset({"place_equity_order"})
# These ask about one ticket and send nothing, so a refusal says nothing about another ticket.
TICKET_TOOLS = frozenset({"get_equity_tradability", "review_equity_order"})
DEFAULT_TOOL_TIMEOUT_SECONDS = 10.0
DISCONNECT_GRACE_SECONDS = 3.0
DISCONNECT_CANCEL_SECONDS = 2.0
REOPEN_TIMEOUT_SECONDS = 10.0
# How long the server may answer "not found" while it restarts before a session gives up.
NOT_FOUND_GRACE_SECONDS = 600.0
# How servers and gateways word a failure that passes by itself.
BUSY_ANSWER = re.compile(
    r"timed out|timeout|deadline exceeded|rate limit|too many requests|throttled|try again later|server error|internal error"
    r"|temporarily unavailable|service unavailable|no healthy upstream|bad gateway|connection (?:reset|closed|refused)"
    r"|\b(?:429|502|503|504)\b|\b(?:http|status|code|error)\W{0,3}500\b", re.IGNORECASE)
# How they say that a tool is gone or takes other arguments, or that the sign-in ended. That bars every ticket.
GONE_ANSWER = re.compile(
    r"unknown tool|\btool (?:[^\s:]+ )?not found|method not found|input validation error|\d validation errors? for"
    r"|unauthori[sz]ed|unauthenticated|(?:sign|log) in again", re.IGNORECASE)


UNREACHABLE = "Robinhood cannot be reached. Check your internet connection; it is safe to try again"


def _unanswered(name: str, problem: str, outcome: str) -> LocalBrokerError:
    """A read, a review or a cancel request may be repeated; a placement may have taken effect."""
    if name in PLACEMENT_TOOLS:
        return LocalBrokerError(f"Robinhood {name} {problem}; {outcome}")
    return BrokerReadUnavailable(f"Robinhood {name} {problem}; it is safe to try again")


def _harmless(name: str, message: str) -> LocalBrokerError | None:
    """The error to raise if an error answer need not end the session: the server is busy, or refuses one ticket or order."""
    if name in PLACEMENT_TOOLS:  # A busy server or a gateway may have passed the order on all the same.
        return _refused_placement(message, answered=BUSY_ANSWER.search(message) is None)
    if BUSY_ANSWER.search(message) is not None:
        return _unanswered(name, "is temporarily unavailable", "")
    if name in TICKET_TOOLS and GONE_ANSWER.search(message) is None:
        return TicketRefused("The broker refused to check this order")
    return None


def _is_not_found(exc: BaseException) -> bool:
    """Whether the server answered HTTP 404, which the SDK reports only in these words of its own."""
    return isinstance(exc, McpError) and exc.error.message == "Session terminated"


def _is_outage(exc: BaseException) -> bool:
    """Whether a connection failed because the server could not be reached, not because it refused."""
    if isinstance(exc, BaseExceptionGroup):
        return all(_is_outage(child) for child in exc.exceptions)
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code == httpx.codes.TOO_MANY_REQUESTS or exc.response.is_server_error
    if isinstance(exc, McpError):
        return exc.error.code == CONNECTION_CLOSED and exc.error.message == "Connection closed"  # The SDK's own.
    return isinstance(exc, (httpx.TransportError, OSError, anyio.ClosedResourceError, anyio.BrokenResourceError))


@dataclass
class _ToolRequest:
    name: str
    arguments: dict[str, Any]
    future: asyncio.Future[Any]
    timeout_seconds: float


class RobinhoodTransport:
    """One MCP connection. A read or a cancel request that finds it lost reopens it; a placement never does.

    `_lost` marks a connection that has ended or is ending.
    `_reopen_contract` is the tool contract a reopened connection must still have. It is None
    once the connection was closed on purpose or refused: then only connect() opens it again.
    `_reading_contract` keeps it while the connection of a lost placement closes; the next read may reopen after that.
    `_not_found_since` belongs to the server, so all connections share it: a resumed session makes a new one at every try.
    """

    _not_found_since: float | None = None
    sign_in_page_open = False  # From the moment the browser is asked for it until its answer.

    @property
    def _session_open(self) -> bool:
        return self._connected and self._worker is not None and not self._worker.done()

    @property
    def connected(self) -> bool:
        """Whether requests can be made, including reads that first reopen a lost connection."""
        return self._reopen_contract is not None if self._lost else self._session_open

    def allow_reopen(self, allowed: bool) -> None:
        if not allowed:
            self._reopen_contract = self._reading_contract = None
        elif self._session_open and not self._lost:
            self._reopen_contract = self.tool_contract_snapshot()["sha256"]

    def _forget_tools(self) -> None:
        self._tool_contracts.clear()
        if self._reopen_contract is None and self._reading_contract is None:
            self._tools.clear()  # Callers check these schemas before the read that would reopen.

    @property
    def tools(self) -> set[str]:
        return set(self._tools)

    def tool_contract_snapshot(self) -> dict[str, Any]:
        """Provider-supplied metadata, never an authorization or account-data snapshot."""
        if not self._session_open:
            raise BrokerError("Connect before inspecting the current MCP tool contract")
        contracts = [copy.deepcopy(self._tool_contracts[name]) for name in sorted(self._tool_contracts)]
        canonical = json.dumps(contracts, sort_keys=True, separators=(",", ":"), allow_nan=False)
        return {
            "server_url": self.server_url,
            "observed_at": datetime.now(UTC).isoformat(),
            "sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
            "tools": contracts,
            "authority_granted": False,
        }

    async def connect(self) -> None:
        async with self._lifecycle_lock:
            if not self._session_open or self._lost:
                await self._open_session(interactive=self.allow_interactive_auth)
                self._lost = not self._session_open
            self.allow_reopen(True)

    async def _reopen(self) -> None:
        """Replace a lost connection for a new request. It resends nothing and opens no browser."""
        async with self._lifecycle_lock:
            contract = self._reopen_contract
            if not self._lost or contract is None:
                return  # Another read has reopened it, or only connect() may.
            try:
                async with asyncio.timeout(REOPEN_TIMEOUT_SECONDS):
                    await self._open_session(interactive=False)
            except (BrokerError, TimeoutError) as exc:
                if self._reopen_contract is None:
                    raise  # Refused, for example because it needs a sign-in.
                raise BrokerReadUnavailable(UNREACHABLE) from exc
            changed = self.tool_contract_snapshot()["sha256"] != contract
            if changed or self._reopen_contract is None:
                self._reopen_contract = None
                await self._stop_worker()
                if changed:
                    raise LocalBrokerError("Robinhood changed its trading tools; connect and review again")
                return  # It was closed on purpose while it reopened.
            self._lost = not self._session_open

    async def _open_session(self, *, interactive: bool) -> None:
        if self._worker is not None:
            await self._stop_worker()

        loop = asyncio.get_running_loop()
        ready: asyncio.Future[None] = loop.create_future()
        self._requests = asyncio.PriorityQueue()
        self._worker = asyncio.create_task(
            self._session_owner(ready, interactive),
            name="grande-alpha-robinhood-session",
        )
        try:
            await ready
        except BaseException as exc:
            if self._worker is not None and not self._worker.done():
                self._worker.cancel()
            try:
                await self._stop_worker()
            except BaseException:
                # Preserve the readiness error. AnyIO may wrap the same leaf
                # failure in a TaskGroup exception while the transport unwinds.
                pass
            if isinstance(exc, asyncio.CancelledError):
                raise
            while isinstance(exc, BaseExceptionGroup) and (own := exc.subgroup(LocalBrokerError)):
                exc = own.exceptions[0]  # What GRANDE itself says about the failure must reach the owner.
            if isinstance(exc, (BrokerError, KeyboardInterrupt, SystemExit)):
                raise exc
            if _is_outage(exc):
                raise BrokerReadUnavailable(UNREACHABLE) from exc
            # Provider text stays inside BrokerError, which local control never repeats.
            raise BrokerError(_exception_details(exc) or type(exc).__name__) from exc

    async def _session_owner(self, ready: asyncio.Future[None], interactive: bool) -> None:
        """Own the MCP contexts and every session call in one asyncio task.

        AnyIO transport cancel scopes must be exited by the same task that entered them.
        Public controller methods run in independent GUI timer tasks, so they communicate with
        this owner through a queue instead of touching ClientSession directly.
        """
        callback = OAuthCallbackServer()

        def require_connecting() -> None:
            # The SDK holds the waiting request during a sign-in and replays it afterwards.
            if ready.done():
                raise BrokerError("The Robinhood sign-in ended; connect again")

        async def redirect_handler(url: str) -> None:
            require_connecting()
            if not interactive:
                raise BrokerError(
                    "This non-interactive connection requires cached OAuth credentials"
                )
            callback.state = parse_qs(urlparse(url).query)["state"][0]
            self.sign_in_page_open = True
            if not await asyncio.to_thread(webbrowser.open, url, 2):
                raise LocalBrokerError("No browser could be opened for the Robinhood sign-in")

        async def callback_handler() -> tuple[str, str | None]:
            require_connecting()
            if not interactive:
                raise BrokerError(
                    "This non-interactive connection cannot receive a new OAuth callback"
                )
            try:
                return await asyncio.to_thread(callback.wait, SIGN_IN_SECONDS)
            finally:
                self.sign_in_page_open = False

        metadata = OAuthClientMetadata.model_validate(
            {
                "client_name": "GRANDE Alpha",
                "redirect_uris": [f"http://localhost:{CALLBACK_PORT}/callback"],
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
                "token_endpoint_auth_method": "none",
            }
        )
        auth = StoredOAuthProvider(
            server_url=self.server_url,
            client_metadata=metadata,
            storage=self.storage,
            redirect_handler=redirect_handler,
            callback_handler=callback_handler,
            timeout=SIGN_IN_SECONDS,
        )
        try:
            if interactive:
                try:
                    callback.start()
                except OSError as exc:
                    raise LocalBrokerError(
                        f"The sign-in port {callback.port} on this device is in use; close the other "
                        "GRANDE Alpha window or program that is using it, then connect again"
                    ) from exc
            async with AsyncExitStack() as stack:
                streams = await stack.enter_async_context(
                    streamablehttp_client(
                        self.server_url,
                        timeout=30.0,
                        sse_read_timeout=300.0,
                        # Robinhood currently rejects the optional MCP DELETE-session request with 400.
                        # Closing the authenticated HTTP transport is sufficient and avoids a false warning.
                        terminate_on_close=False,
                        auth=auth,
                    )
                )
                read_stream, write_stream, _ = streams
                session = await stack.enter_async_context(ClientSession(read_stream, write_stream))
                try:
                    await session.initialize()
                    listing = await session.list_tools()
                except McpError as exc:
                    if _is_not_found(exc) and self._may_be_restarting():
                        raise ConnectionResetError("Robinhood's trading server was not found") from exc
                    raise
                self._tools = {}
                self._tool_contracts = {}
                for item in listing.tools:
                    name, metadata = _tool_contract(item)
                    self._tools[name] = metadata["inputSchema"]
                    self._tool_contracts[name] = metadata
                required = {
                    "get_accounts",
                    "get_portfolio",
                    "get_equity_quotes",
                    "get_equity_tradability",
                    "get_equity_positions",
                    "get_equity_orders",
                    "review_equity_order",
                    "place_equity_order",
                }
                missing = sorted(required - self.tools)
                if missing:
                    raise BrokerError(f"Robinhood MCP is missing required tools: {', '.join(missing)}")

                async with auth.context.lock:  # Finish any sign-in that has already started.
                    if interactive:
                        callback.stop()  # No later sign-in is accepted; free its port.
                    self._connected = True
                    self._accepting_calls = True
                    RobinhoodTransport._not_found_since = None
                    ready.set_result(None)
                await self._serve_requests(session)
        except BaseException as exc:
            if not isinstance(exc, asyncio.CancelledError) and not _is_outage(exc):
                self._reopen_contract = None  # A refusal or a needed sign-in would only repeat.
            if not ready.done():
                ready.set_exception(exc)
            raise
        finally:
            self._lost = True
            self._connected = False
            self._accepting_calls = False
            self._forget_tools()
            self._fail_pending_requests()
            if interactive:
                callback.stop()

    def _may_be_restarting(self) -> bool:
        """Whether "not found" is recent enough to be a restart rather than a server that has moved."""
        now = time.monotonic()
        if RobinhoodTransport._not_found_since is None:
            RobinhoodTransport._not_found_since = now
        return now - RobinhoodTransport._not_found_since < NOT_FOUND_GRACE_SECONDS

    async def _serve_requests(self, session: ClientSession) -> None:
        if self._requests is None:
            raise RuntimeError("Robinhood request queue was not initialized")
        while True:
            _priority, _sequence, request = await self._requests.get()
            if request is None:
                return
            if request.future.cancelled():
                continue
            try:
                result = await session.call_tool(
                    request.name,
                    request.arguments,
                    read_timeout_seconds=timedelta(seconds=request.timeout_seconds),
                )
            except (TimeoutError, McpError) as exc:
                if isinstance(exc, McpError) and _is_outage(exc):
                    raise  # The connection has ended; `finally` tells the caller.
                if _is_not_found(exc):  # The server no longer knows this connection.
                    raise ConnectionResetError("Robinhood ended the connection") from exc
                # The SDK reports its own read timeout as McpError 408, not TimeoutError.
                if isinstance(exc, McpError) and exc.error.code != httpx.codes.REQUEST_TIMEOUT:
                    if not request.future.done():
                        request.future.set_exception(_harmless(request.name, exc.error.message) or exc)
                else:
                    # The SDK holds its sign-in lock until this request is answered, so later
                    # requests could not leave this computer. End the connection.
                    self._lost = True
                    if not request.future.done():
                        request.future.set_exception(_unanswered(
                            request.name, f"timed out after {request.timeout_seconds:.0f}s",
                            "the remote outcome is unknown"))
                    return
            except (RuntimeError, ValueError):
                # The SDK quotes the provider's payload when it fails validation.
                if not request.future.done():
                    unknown = "; the remote outcome is unknown" if request.name in PLACEMENT_TOOLS else ""
                    request.future.set_exception(
                        LocalBrokerError(f"Robinhood {request.name} returned an invalid response{unknown}")
                    )
            except Exception as exc:
                if _is_outage(exc):
                    raise
                if not request.future.done():
                    request.future.set_exception(exc)
            else:
                if not request.future.done():
                    request.future.set_result(result)
            finally:
                # A cancelled transport owner must also release the active caller.
                if not request.future.done():
                    self._lost = True  # First: the caller may use the ending connection at once.
                    request.future.set_exception(_unanswered(
                        request.name, "was interrupted", "the remote outcome is unknown. "
                        "Check the connection, or sign in again with Connect"))

    def _fail_pending_requests(self) -> None:
        if self._requests is None:
            return
        while True:
            try:
                _priority, _sequence, request = self._requests.get_nowait()
            except asyncio.QueueEmpty:
                return
            if request is not None and not request.future.done():
                request.future.set_exception(_unanswered(request.name, "was not sent", "connect again first"))

    async def _finish_worker(self) -> None:
        worker = self._worker
        if worker is not None and not worker.done():
            raise BrokerError("Previous Robinhood transport is still closing; retry disconnect shortly")
        self._worker = None
        if worker is not None and not worker.cancelled():
            # Its callers were already told. An old failure must not make this disconnect,
            # or the Connect that follows it, fail as well.
            worker.exception()
        self._requests = None
        self._connected = False
        self._accepting_calls = False
        self._forget_tools()

    async def _stop_worker(self) -> None:
        """Bound teardown while the original task still owns every MCP context."""

        self._accepting_calls = False
        self._fail_pending_requests()
        worker = self._worker
        if worker is not None and not worker.done():
            if self._requests is not None:
                self._requests.put_nowait((-100, next(self._request_sequence), None))
            done, _ = await asyncio.wait({worker}, timeout=DISCONNECT_GRACE_SECONDS)
            if not done:
                worker.cancel()
                done, _ = await asyncio.wait({worker}, timeout=DISCONNECT_CANCEL_SECONDS)
            if not done:
                # Retain the worker identity: reconnect cannot start a second owner.
                raise BrokerError("Robinhood transport is still closing; local broker requests are disabled")
        await self._finish_worker()

    async def disconnect(self) -> None:
        self.allow_reopen(False)  # At once: a read may be reopening the connection now.
        async with self._lifecycle_lock:
            self.allow_reopen(False)  # A connect() that was already running has just allowed it.
            if self._worker is None:
                self._connected = False
                self._accepting_calls = False
                self._forget_tools()
                return
            await self._stop_worker()

    async def _call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if self._lost and name not in PLACEMENT_TOOLS:
            await self._reopen()
        if self._lost or not self._session_open or not self._accepting_calls or self._requests is None:
            raise BrokerError("Robinhood is not connected")
        if name not in self._tools:
            raise BrokerError(f"Robinhood tool is unavailable: {name}")
        future = asyncio.get_running_loop().create_future()
        worker = self._worker
        timeout_seconds = TOOL_TIMEOUT_SECONDS.get(name, DEFAULT_TOOL_TIMEOUT_SECONDS)
        priority = TOOL_PRIORITIES.get(name, 10)
        await self._requests.put(
            (
                priority,
                next(self._request_sequence),
                _ToolRequest(name, arguments, future, timeout_seconds),
            )
        )
        try:
            result = await future
        except (asyncio.CancelledError, BrokerError) as failure:
            if name in PLACEMENT_TOOLS and not isinstance(failure, PlacementUnanswered):  # That one was answered.
                # The request may still wait inside the transport for a token or a connection.
                # Close it before returning, so the order cannot be sent afterwards. It may also
                # have been sent already: the outcome stays unknown until a read finds the order.
                self._reading_contract, self._reopen_contract = self._reopen_contract, None
                self._lost = True
                worker.cancel()
                closing = asyncio.ensure_future(asyncio.wait({worker}, timeout=DISCONNECT_CANCEL_SECONDS))
                repeated = None
                while not closing.done():
                    try:
                        await asyncio.shield(closing)
                    except asyncio.CancelledError as exc:
                        repeated = exc  # Report it, but only once the connection has closed.
                contract, self._reading_contract = self._reading_contract, None
                if repeated is not None:
                    raise repeated from None
                if worker.done() and not isinstance(failure, asyncio.CancelledError):
                    self._reopen_contract = contract  # Nothing of the order is left here, so a read may open a new connection.
            raise
        if getattr(result, "isError", False):
            message = "Robinhood tool error"
            for item in getattr(result, "content", []):
                if getattr(item, "type", "") == "text":
                    message = item.text
                    break
            raise _harmless(name, message) or BrokerError(message)
        payload = getattr(result, "structuredContent", None)
        if not payload:
            for item in getattr(result, "content", []):
                if getattr(item, "type", "") == "text":
                    try:
                        payload = json.loads(item.text)
                        break
                    except json.JSONDecodeError:
                        continue
        if not isinstance(payload, dict):
            raise LocalBrokerError(f"Unexpected response from {name}")
        data = payload.get("data", payload)
        if not isinstance(data, dict):
            raise LocalBrokerError(f"Unexpected data from {name}")
        return data
