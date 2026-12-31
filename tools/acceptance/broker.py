"""Broker accounts, transport, sessions, control channel and exit, against fakes only."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from grande_alpha import __version__
from grande_alpha.cli import build_parser
from grande_alpha.execution import session_runtime
from grande_alpha.execution.candidate_profile import (
    candidate_template,
    save_candidate_document,
    validate_candidate,
)
from grande_alpha.execution.process_lock import ProcessLock
from grande_alpha.execution.session_runtime import BrokerSessionRuntime
from grande_alpha.execution.session_worker import EXIT_ANSWER_SECONDS, SessionWorker
from grande_alpha.execution.worker_control import WorkerControlStore
from grande_alpha.execution.worker_ipc import (
    LocalControlClient,
    LocalControlError,
    LocalControlServer,
    WorkerNotRunning,
    failure_text,
)
from grande_alpha.execution.worker_status import saved_live_session
from grande_alpha.strategy.choices import values
from grande_alpha.strategy.past_years import approval_evidence

from .common import PAPER, before_the_night, labels, rejected, require


async def check_broker(directory: Path) -> None:
    from grande_alpha.broker.base import BrokerError, ReadOnlyBroker, TicketRefused, order_is_terminal
    from grande_alpha.broker.permissions import VerifiedBrokerEligibility
    from grande_alpha.broker.robinhood_mcp import RobinhoodMCPBroker
    from grande_alpha.domain.order_models import OrderIntent
    from grande_alpha.execution.equity_execution import NIGHT_ROUTE, EquityOrderIntent
    from grande_alpha.execution.standing import (
        NIGHT_TOOL_ARGUMENTS,
        REQUIRED_TOOL_ARGUMENTS,
        ROBINHOOD_URL,
        night_possible,
        validate_contract,
    )

    tools = [{"name": name, "inputSchema": {"type": "object", **({"properties": {
        argument: {"type": ["null", "array"] if argument == "symbols" else "string"}
        for argument in arguments}} if arguments else {})}} for name, arguments in REQUIRED_TOOL_ARGUMENTS.items()]
    snapshot = {"server_url": ROBINHOOD_URL, "tools": tools}
    validate_contract(SimpleNamespace(tool_contract_snapshot=lambda: snapshot))
    properties = tools[-1]["inputSchema"]["properties"]
    properties["ref_id"] = {"type": "integer"}
    rejected(lambda: validate_contract(SimpleNamespace(tool_contract_snapshot=lambda: snapshot)))
    del properties["ref_id"]
    rejected(lambda: validate_contract(SimpleNamespace(tool_contract_snapshot=lambda: snapshot)))
    # The night needs a way to cancel and a price. Without them, or with a changed one, only the night rests.
    properties["ref_id"] = {"type": "string"}
    for name in ("review_equity_order", "place_equity_order"):
        schema = next(tool for tool in tools if tool["name"] == name)["inputSchema"]
        schema["properties"] |= dict.fromkeys(("quantity", "limit_price", "dollar_amount"), {"type": ["null", "string"]})
    cancel = {"account_number": {"type": "string"}, "order_id": {"type": "string"}}
    for offered, night in ((None, False), ({"properties": cancel}, True), ({"properties": cancel, "required": sorted(cancel)}, True),
                           ({"properties": {"account_number": cancel["account_number"]}}, False),
                           ({"properties": cancel | {"reason": {"type": "string"}}, "required": ["reason"]}, False)):
        offers = SimpleNamespace(tool_contract_snapshot=lambda offered=offered: snapshot | {"tools": tools + (
            [{"name": "cancel_equity_order", "inputSchema": {"type": "object"} | offered}] if offered else [])})
        validate_contract(offers)
        require(night_possible(offers) is night, f"The night was judged wrongly by the way to cancel {offered}")
    require(set(NIGHT_TOOL_ARGUMENTS) - set(REQUIRED_TOOL_ARGUMENTS) == {"cancel_equity_order"}, "The day needs the tool of the night")
    fixtures = {
        "get_accounts": {"accounts": [{"account_number": "TEST-1234", "agentic_allowed": True, "state": "active"}]},
        "get_portfolio": {"total_value": "1000", "buying_power": {"buying_power": "900"}, "cash": "900"},
        "get_equity_positions": {"positions": [{"symbol": "QQQ", "quantity": "1", "shares_available_for_sells": "1"}]},
        "get_equity_tradability": {"results": [{"symbol": "QQQ", "tradeable": True, "all_day_tradability": "tradable"}]},
        # As for an order cancelled by hand: these empty fields must not end every later session.
        "get_equity_orders": {"orders": [{"id": "old", "symbol": "QQQ", "side": "buy", "state": "cancelled", "quantity": "1",
                                          "created_at": "2026-01-05T15:00:00Z", "executions": [], "cumulative_quantity": "0",
                                          "average_price": "0.0000", "placed_agent": None}]},
    }

    sent = {}

    async def call(name, arguments):
        sent[name] = arguments
        return fixtures[name]  # Unexpected operations, including order placement, fail.

    adapter = RobinhoodMCPBroker(allow_interactive_auth=False)
    adapter._call = call
    require((await adapter.get_accounts())[0].masked.endswith("1234"), "Account decoding failed")
    (await adapter.get_portfolio("TEST-1234")).validate()
    require((await adapter.get_positions("TEST-1234"))[0].symbol == "QQQ", "Position decoding failed")
    require((await adapter.get_orders("TEST-1234"))[0].average_price is None, "Order decoding failed")
    require("QQQ" in await adapter.get_tradability("TEST-1234", ["QQQ"]), "Tradability decoding failed")

    # Every trading check reads the orders twice, so a long history may be read in full only until it has finished.
    history = [{"id": f"o{index}", "symbol": "QQQ", "side": "buy", "state": "cancelled", "dollar_based_amount": {"amount": "5"},
                "created_at": f"2026-01-05T15:{index}:00Z", "placed_agent": "x"} for index in range(49, 9, -1)]
    pages = []

    async def order_page(_name, arguments):
        pages.append(int(arguments.get("cursor", "0").removesuffix("+/==")))
        end = pages[-1] + 10
        return {"orders": history[pages[-1]:end], "next": following.format(end) if end < len(history) else ""}

    adapter._call = order_page
    # Robinhood names the next page by a value that is passed back unchanged; a link with that value works as well.
    for state, expected, form in (("queued", 4, "https://x/?cursor={}"), ("cancelled", 4, "{}+/=="), ("cancelled", 1, "{}+/==")):
        history[-1]["state"], following = state, form
        pages.clear()
        orders = await adapter.get_orders("TEST-1234")
        require([(order.order_id, order.state) for order in orders] == [(row["id"], row["state"]) for row in history]
                and len(pages) == expected, f"Orders were missed, or {len(pages)} pages were read instead of {expected}")
    adapter._call = call

    # No permission row, a warning or an unusable quote bars this one ticket, not the session.
    intent = OrderIntent("fixture", "TQQQ", "sell", "fixture", quantity=1.0)
    row = {**fixtures["get_equity_tradability"]["results"][0], "symbol": "TQQQ"}
    quote = {"symbol": "TQQQ", "has_traded": True, "state": "active", "last_trade_price": "80", "ask_price": "80.01",
             **dict.fromkeys(("venue_bid_time", "venue_ask_time", "venue_last_trade_time"), "2026-11-04T16:00:00Z")}
    with patch("grande_alpha.broker.permissions.validate_contract"):
        for rows, checks, bid in (([], {}, "80"), ([row], {"alert": "fixture"}, "80"), ([row], {}, "0"), ([row], {}, "80"),
                                  ([row], {"alert": None}, "80")):
            fixtures["get_equity_tradability"] = {"results": rows}
            fixtures["review_equity_order"] = {**intent.broker_arguments("TEST-1234"), "order_checks": checks,
                                               "quote_data": {**quote, "bid_price": bid}}
            try:
                *allowed, seen = await VerifiedBrokerEligibility(adapter)("TEST-1234", intent)
                require((seen.bid, seen.ask) == (80, 80.01), "The quote of the order review was lost")
            except TicketRefused:
                allowed = None
            require(allowed == (None if not rows or checks.get("alert") or bid == "0" else [True, True]),
                    f"An order review was judged wrongly: {rows, checks, bid}")
        fixtures["get_equity_tradability"] = {"results": [{**row, "tradeable": False}]}
        require(await VerifiedBrokerEligibility(adapter)("TEST-1234", intent) == (False, False, None), "A fund that cannot be traded went on")
        # At night Robinhood must also say so for this very symbol. What bars it then does not disturb the day.
        kind, hours, lasts = NIGHT_ROUTE
        waiting = EquityOrderIntent("00000000-0000-4000-8000-000000000000", "TQQQ", "buy", "fixture", quantity=3.0, limit_price=80.01,
                                    order_type=kind, market_hours=hours, time_in_force=lasts)
        over, ahead = "2026-01-05T15:00:00Z", "2099-01-05T15:00:00Z"
        for changes, able in (({}, True), ({"all_day_tradability": None}, False), ({"all_day_tradability": "untradable"}, False), ({"all_day_tradability": True}, False),
                              ({"internal_halt_sessions": ["all_day_hours"]}, False), ({"internal_halt_sessions": ["regular_hours"], "internal_halt_end_time": over}, False),
                              ({"internal_halt_reason": "fixture"}, False), ({"internal_halt_start_time": over}, False), ({"internal_halt_end_time": "soon"}, False),
                              ({"internal_halt_end_time": 5}, False), ({"internal_halt_end_time": "0001-01-01T00:00:00+23:59"}, False),  # Dates that no zone has.
                              ({"internal_halt_end_time": "9999-12-31T23:59:59-23:59"}, False), ({"internal_halt_reason": "fixture", "internal_halt_end_time": ahead}, False),
                              ({"internal_halt_reason": "fixture", "internal_halt_end_time": over}, True),
                              ({"internal_halt_sessions": [], "internal_halt_reason": "", "internal_halt_details": None}, True)):
            fixtures["get_equity_tradability"] = {"results": [{**row, **changes}]}
            for ticket, cancels, expected in ((waiting, True, able), (waiting, False, False), (intent, False, True)):
                fixtures["review_equity_order"] = {**ticket.broker_arguments("TEST-1234"), "order_checks": {}, "quote_data": {**quote, "bid_price": "80"}}
                with patch("grande_alpha.broker.permissions.night_possible", return_value=cancels):
                    found = await VerifiedBrokerEligibility(adapter)("TEST-1234", ticket)
                require(found[0] is expected, f"With {changes}, a {'known' if cancels else 'missing'} way to cancel and {ticket.market_hours} it is taken for {found}")
    fixtures["place_equity_order"] = {"order": {**intent.broker_arguments("TEST-1234"), "id": "1", "state": "queued",
                                                "created_at": "2026-01-05T15:00:00Z"}}
    await adapter.place_order("TEST-1234", intent)
    require(sent["place_equity_order"]["ref_id"] == "fixture", "An order was sent without its reference")

    # A night order that Robinhood records with other terms still gives its number, by which it is then cancelled.
    kind, hours, lasts = NIGHT_ROUTE
    night = EquityOrderIntent("00000000-0000-4000-8000-000000000000", "TQQQ", "buy", "fixture", quantity=3.0, limit_price=80.01,
                              order_type=kind, market_hours=hours, time_in_force=lasts)
    row = {**night.broker_arguments("TEST-1234"), "id": "n1", "state": "queued", "created_at": "2026-11-05T03:00:00Z", "price": "80.0100"}
    row.pop("limit_price")
    for changes, ours in (({}, True), ({"price": "80.02"}, True), ({"type": "market"}, True), ({"side": "sell"}, False), ({"symbol": "SQQQ"}, False)):
        fixtures["place_equity_order"] = {"order": row | changes}
        try:
            require((await adapter.place_order("TEST-1234", night)).order_id == "n1" and ours, f"{changes}: a foreign order was taken for ours")
        except BrokerError:
            require(not ours, f"{changes}: the number of a night order was lost")
    require(sent["place_equity_order"] | {"ref_id": ""} == {
        "account_number": "TEST-1234", "symbol": "TQQQ", "side": "buy", "type": "limit", "market_hours": "all_day_hours",
        "time_in_force": "gfd", "quantity": "3", "limit_price": "80.01", "ref_id": ""}, f"A night order was sent as {sent['place_equity_order']}")
    for answer, accepted in (({"accepted": True}, True), ({"accepted": False}, False), ({}, None), ({"accepted": "yes"}, None)):
        fixtures["cancel_equity_order"] = answer
        try:
            require(await adapter.cancel_order("TEST-1234", "n1") is accepted, f"{answer} was read wrongly")
        except (BrokerError, ValueError):
            require(accepted is None, f"{answer} to a cancel request was refused")
    require(sent["cancel_equity_order"] == {"account_number": "TEST-1234", "order_id": "n1"}, "The wrong order was cancelled")
    try:
        await ReadOnlyBroker(adapter).cancel_order("TEST-1234", "n1")
    except BrokerError:
        pass
    else:
        raise AssertionError("A read-only connection cancelled an order")
    for state, final in (("pending_cancelled", False), ("queued", False), ("partially_filled", False), ("cancelled", True),
                         ("partially_filled_rest_cancelled", True)):
        require(order_is_terminal(adapter._parse_order(row | {"state": state})) is final, f"A {state} order has {'not ' * final}ended")

    # A provider's exception can contain credentials or account data. It must not
    # enter snapshots, diagnostics, or the research context sent to AI clients.
    from dataclasses import asdict

    from grande_alpha.research.agent_models import AgentSettings
    from grande_alpha.research.agent_runtime import AgentRuntime

    async def unavailable(*_args):
        raise RuntimeError("PRIVATE_TOKEN account=PRIVATE_ACCOUNT")

    async def empty(*_args):
        return []

    saved = []
    agent = AgentRuntime(equity_quotes=unavailable, crypto_pairs=empty, crypto_quotes=unavailable,
                         connected=lambda: True,
                         log=lambda *args, **_kwargs: saved.append(args))
    try:
        await agent.cycle()
        require(not saved, "A research check without a proposal was saved beside the live orders")
        status = json.dumps(asdict(agent.snapshot), default=str)
        require("PRIVATE_TOKEN" not in status and "PRIVATE_ACCOUNT" not in status,
                "Provider exception exposed private material in research status")
        agent.start_paper(AgentSettings(), source="broker_quotes")
        agent.paper._db.execute("PRAGMA query_only=ON")
        await asyncio.wait_for(agent._task, timeout=3)
        require(agent.snapshot.phase == "Error" and "Could not save session results" in agent.snapshot.error,
                "Concurrent paper storage failure lost its actionable error")
        from grande_alpha.research.worker_research import WorkerResearch

        service = WorkerResearch(None, directory / "error-mcp.db", log=lambda *_args, **_kwargs: None)
        service.agent = agent
        require(service.status().get("error") == agent.snapshot.error,
                "Paper failure guidance did not reach the desktop status")
    finally:
        await agent.close()

    async def accounts():
        return [SimpleNamespace(account_number="FIXTURE", agentic_allowed=True,
                                rhs_account_number="", brokerage_account_type="")]

    async def quotes(*_args, **_kwargs):
        return {}

    broker = SimpleNamespace(connected=True, get_accounts=accounts, get_quotes=quotes,
                             discover_crypto=empty, get_crypto_quotes=quotes,
                             disconnect=empty)
    control = WorkerControlStore(directory / "quote-only.db")
    runtime = BrokerSessionRuntime(directory, control=control)
    runtime.broker = broker
    initial = control.current()
    try:
        result = await runtime.start_paper_research(initial, {**PAPER, "source": "broker_quotes"})
        require(result["running"] is True and result["orders_available"] is False,
                "Connected quote-only paper could not start")
        require(control.current() == initial and not initial.account and not initial.scope_digest,
                "Quote-only paper changed live review or authority")
        settings = runtime.research.agent.settings
        rejected(lambda: runtime.research.start_paper({**PAPER, "source": "broker_quotes",
                                                      "local_ai_enabled": True, "local_ai_model": "fixture:model"}))
        require(runtime.research.agent.settings == settings,
                "Rejected paper Start changed the active AI settings")
        account = runtime.research.account
        for source in ("demo", "broker_quotes"):
            try:
                await runtime.start_paper_research(initial, {**PAPER, "source": source})
            except (ValueError, RuntimeError):
                pass
            else:
                raise AssertionError("Running paper accepted another Start")
            require(runtime.research.account is account, "Rejected paper Start changed its active account")
        await runtime.stop_paper_research()

        entered, releases = [], [asyncio.Event(), asyncio.Event()]

        async def delayed_accounts():
            index = len(entered)
            entered.append(index)
            await releases[index].wait()
            return [SimpleNamespace(account_number=f"FIXTURE-{index}", agentic_allowed=True,
                                    rhs_account_number="", brokerage_account_type="")]

        broker.get_accounts = delayed_accounts
        starts = [asyncio.create_task(runtime.start_paper_research(initial, {**PAPER, "source": "broker_quotes"}))
                  for _ in releases]
        await asyncio.sleep(0)
        require(len(entered) == 2, "Concurrent paper Start fixture did not reach both account reads")
        releases[0].set()
        await starts[0]
        account = runtime.research.account
        releases[1].set()
        try:
            await starts[1]
        except (ValueError, RuntimeError):
            pass
        else:
            raise AssertionError("Concurrent paper Start was accepted")
        require(runtime.research.account is account, "Concurrent rejected Start changed the running account")
        await runtime.stop_paper_research()

        async def ambiguous():
            return [*(await accounts()), SimpleNamespace(account_number="OTHER", agentic_allowed=True)]

        broker.get_accounts = ambiguous
        try:
            await runtime.start_paper_research(initial, {**PAPER, "source": "broker_quotes"})
        except RuntimeError:
            pass
        else:
            raise AssertionError("Paper silently selected among multiple eligible accounts")
    finally:
        await runtime.close()
        control.close()


async def check_transport(directory: Path) -> None:
    """Expired sign-ins refresh once at a time, lost reads reconnect and an uncertain placement is never sent late."""
    import logging
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from urllib.parse import parse_qs

    import httpx

    from grande_alpha.broker import oauth, robinhood_transport
    from grande_alpha.broker.base import (
        BrokerError,
        BrokerReadUnavailable,
        LocalBrokerError,
        PlacementUnanswered,
        TicketRefused,
    )
    from grande_alpha.broker.robinhood_mcp import RobinhoodMCPBroker
    from grande_alpha.execution.read_retry import is_transient_read_error, read_with_backoff
    from grande_alpha.execution.standing import NIGHT_TOOL_ARGUMENTS, REQUIRED_TOOL_ARGUMENTS

    logging.getLogger("mcp").setLevel(logging.CRITICAL)  # Its sign-in tracebacks are expected here.
    vault: dict[tuple[str, str], str] = {}

    def save(service, username, value):
        require(len(value.encode("utf-16-le")) <= 2560, "Credential exceeds the Windows vault limit")
        vault[service, username] = value

    grants, calls = [], []
    accepted, lifetime, slow = "", 1, threading.Event()
    refreshable, refresh_status, refresh_delay, rotating = "REFRESH", 200, 0.0, False
    # The next tool call, or the next one of this tool, is lost in this way; an outage answers everything so; opened counts new connections.
    fault, fault_of, accounts, prices = None, None, [], []
    outage, open_delay, extra_tools, opened, released = 0, 0.0, (), [], threading.Event()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def reply(self, value=None, status=200, headers=None):
            body = b"" if value is None else json.dumps(value).encode()
            self.send_response(status)
            for name, text in {"Content-Type": "application/json", "Content-Length": str(len(body)),
                               **(headers or {})}.items():
                self.send_header(name, text)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            origin = f"http://127.0.0.1:{self.server.server_port}"
            if self.path.startswith("/.well-known/oauth-protected-resource"):
                return self.reply({"resource": f"{origin}/mcp", "authorization_servers": [f"{origin}/"]})
            if self.path.startswith("/.well-known/oauth-authorization-server"):
                return self.reply({"issuer": f"{origin}/", "authorization_endpoint": f"{origin}/authorize",
                                   "token_endpoint": f"{origin}/oauth2/token/",
                                   "registration_endpoint": f"{origin}/register",
                                   "scopes_supported": [f"scope-{index}" for index in range(200)]})
            return self.reply(status=405)

        def do_POST(self):
            nonlocal accepted, fault, refreshable
            body = self.rfile.read(int(self.headers["Content-Length"]))
            if self.path == "/register":
                return self.reply({**json.loads(body), "client_id": "fixture"}, 201)
            if self.path == "/oauth2/token/":
                form = parse_qs(body.decode())
                grant = form["grant_type"][0]
                grants.append(grant)
                if grant == "refresh_token":
                    time.sleep(refresh_delay)
                    if refresh_status != 200 or form["refresh_token"] != [refreshable]:
                        return self.reply({"error": "invalid_grant"}, max(refresh_status, 400))
                elif form["code"] != ["CODE"]:
                    grants.pop()
                    return self.reply({"error": "invalid_grant"}, 400)
                accepted = f"ACCESS-{len(grants)}"
                if grant != "refresh_token":
                    refreshable = "REFRESH"
                elif rotating:
                    refreshable = f"REFRESH-{len(grants)}"
                # Otherwise only the first response names a refresh token; it must be retained.
                return self.reply({"access_token": accepted, "token_type": "Bearer", "expires_in": lifetime,
                                   **({"refresh_token": refreshable} if rotating or grant != "refresh_token" else {})})
            if self.path != "/mcp":
                return self.reply(status=404)
            token = self.headers.get("Authorization", "")
            if token != f"Bearer {accepted}" and not (rotating and token.startswith("Bearer ACCESS-")):
                return self.reply({}, 401)
            message = json.loads(body)
            if outage:
                return self.reply({}, outage)
            if "id" not in message:
                return self.reply(status=202)
            if message["method"] == "initialize":
                opened.append(1)
                time.sleep(open_delay)
                result = {"protocolVersion": message["params"]["protocolVersion"], "capabilities": {"tools": {}},
                          "serverInfo": {"name": "fixture", "version": "1"}}
            elif message["method"] == "tools/list":
                result = {"tools": [{"name": name, "inputSchema": {"type": "object"}}
                                    for name in (*(REQUIRED_TOOL_ARGUMENTS | NIGHT_TOOL_ARGUMENTS), *extra_tools)]}
            else:
                name, lost = message["params"]["name"], None
                calls.append(name)
                if fault_of in (None, name):
                    lost, fault = fault, None
                if lost == "hang":
                    released.wait(20)
                if isinstance(lost, dict):
                    return self.reply({"jsonrpc": "2.0", "id": message["id"], "error" if "code" in lost else "result": lost})
                if lost in {"hang", "drop"}:
                    self.close_connection = True
                    return self.connection.close()
                if lost is not None:
                    return self.reply({}, lost)
                if slow.is_set():
                    slow.clear()
                    time.sleep(.6)
                result = {"content": [], "structuredContent": {"accounts": accounts, "total_value": "1000", "results": prices}}
            return self.reply({"jsonrpc": "2.0", "id": message["id"], "result": result})

        def log_message(self, *_args):
            return

    limits, send = {}, httpx.AsyncHTTPTransport.handle_async_request

    async def limited(self, request):
        renewal = request.url.path == "/oauth2/token/" and b"refresh_token" in request.content
        limits.setdefault("renewal" if renewal else request.url.path, set()).add(request.extensions["timeout"]["read"])
        return await send(self, request)

    browser, port_held = [], []
    callback = SimpleNamespace(start=lambda: port_held.append(True), stop=port_held.clear,
                               wait=lambda _timeout: ("CODE", callback.state))
    def ended(reason: str) -> oauth.OAuthCallbackServer:
        page = oauth.OAuthCallbackServer(0)
        page.data["error"] = reason
        page._event.set()
        return page

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.handle_error = lambda *_args: None  # The timed-out request below drops its connection.
    threading.Thread(target=server.serve_forever, args=(.05,), daemon=True).start()
    brokers = []

    def local_broker(interactive):
        return RobinhoodMCPBroker(f"http://127.0.0.1:{server.server_port}/mcp", allow_interactive_auth=interactive)

    async def connected(interactive=False):
        for broker in brokers:
            await broker.disconnect()
        brokers.append(local_broker(interactive))
        await brokers[-1].connect()
        require(not port_held, "A connected broker kept the sign-in port from other programs")
        return brokers[-1]

    try:
        with (contextlib.ExitStack() as exits,
              patch.object(oauth.keyring, "get_password", lambda service, name: vault.get((service, name))),
              patch.object(oauth.keyring, "set_password", save),
              patch.object(oauth.keyring, "delete_password", lambda service, name: vault.pop((service, name), None)),
              patch.object(oauth, "data_dir", lambda: directory),
              patch.object(httpx.AsyncHTTPTransport, "handle_async_request", limited),
              patch.object(robinhood_transport, "OAuthCallbackServer", lambda: callback),
              patch.object(robinhood_transport.webbrowser, "open", lambda url, _new: browser.append(url) or True),
              patch.object(robinhood_transport, "DEFAULT_TOOL_TIMEOUT_SECONDS", .3),
              patch.dict(robinhood_transport.TOOL_TIMEOUT_SECONDS, {"place_equity_order": .3})):
            require(robinhood_transport.TOOL_TIMEOUT_SECONDS["cancel_equity_order"] * 2 <= session_runtime.NIGHT_ORDER_END_SECONDS,
                    "One lost cancel request uses up the time that STOP waits for the end of a night order")
            with patch.object(robinhood_transport.webbrowser, "open", return_value=False):
                try:
                    await local_broker(True).connect()
                except LocalBrokerError as error:
                    require("No browser" in str(error), f"A sign-in without a browser was explained wrongly: {error}")
            for wait, words in ((lambda _timeout: ("LATE", callback.state), "did not accept this sign-in"),
                                (ended("access_denied").wait, "cancelled on Robinhood's page"), (ended("server_error").wait, "with an error (server_error);"),
                                (ended("<b>PRIVATE").wait, "with an error;")):
                with patch.object(callback, "wait", wait):
                    try:
                        await local_broker(True).connect()
                    except LocalBrokerError as error:
                        require(words in str(error), f"A failed sign-in was explained wrongly: {error}")
                    else:
                        raise AssertionError("A failed sign-in connected")
            browser.clear()
            await connected(interactive=True)
            accepted = ""
            await asyncio.sleep(.6)
            broker = await connected()
            require(grants == ["authorization_code", "refresh_token"], "Restart did not refresh an expired sign-in")
            accepted, lifetime = "", 3600
            await asyncio.sleep(.6)
            await broker.get_accounts()
            require(grants.count("refresh_token") == 2, "A sign-in expiring mid-session was not refreshed")
            await broker.get_accounts()
            await connected()
            require(len(grants) == 3 and len(browser) == 1, "A valid sign-in was refreshed or prompted again")
            # A silent server may not hold a sign-in up, a slow renewal is waited for, and no request of a connection is cut shorter.
            require(limits.pop("/mcp") == {300} and limits.pop("renewal") == {120} and {"/register", "/oauth2/token/"} <= limits.keys()
                    and set().union(*limits.values()) == {30}, f"The requests wait too long or not long enough: {limits}")

            calls.clear()
            slow.set()
            require(await read_with_backoff(brokers[-1].get_accounts) == [] and len(calls) == 2,
                    "A slow broker read was not retried")
            slow.set()
            try:
                await brokers[-1]._call("place_equity_order", {})
            except BrokerError as error:
                require("outcome is unknown" in str(error) and calls.count("place_equity_order") == 1,
                        "A slow placement was retried or lost its unknown outcome")
            else:
                raise AssertionError("A slow placement did not time out")

            # Records saved by earlier versions hold only the token fields.
            brokers[-1].storage._set("tokens", json.dumps({"access_token": accepted, "expires_in": 1,
                                                           "refresh_token": "REFRESH"}))
            await connected()
            require(len(grants) == 3 and len(browser) == 1, "An earlier saved sign-in stopped working")

            # A placement never waits for a browser sign-in, is never replayed after one, and is
            # never sent once its caller was told that it timed out, was cancelled or was stopped.
            control = WorkerControlStore(directory / "control.db")
            exits.callback(control.close)
            tool = "place_equity_order"
            for case in ("rejected token", "failed refresh", "timeout", "cancel", "stop"):
                broker = await connected(interactive=True)
                if case == "rejected token":
                    accepted = ""
                else:
                    broker.storage.oauth_context.token_expiry_time = 1.0
                robinhood_transport.TOOL_TIMEOUT_SECONDS[tool] = .3 if case == "timeout" else 5.0
                refresh_status = 503 if case == "failed refresh" else 200
                refresh_delay = .6 if case in {"timeout", "cancel", "stop"} else 0.0
                calls.clear()
                prompts, message = len(browser), ""

                async def place(*_args, broker=broker, **_kwargs):
                    await broker._call(tool, {})

                if case == "stop":
                    state = control.review(account="FIXTURE", scope_digest="fixture", candidate_path="fixture",
                                           authorization_path="fixture", earnings_database="fixture", poll_seconds=5)
                    worker = SessionWorker(control, SimpleNamespace(
                        run=place, stop_research=lambda: asyncio.sleep(.7)))
                    worker._launch(control.start("fixture", expected_generation=state.generation), recover=False)
                    await asyncio.sleep(.1)
                    require((await worker.stop())["running"] is False, "Stop did not finish")
                else:
                    placement = asyncio.create_task(place())
                    await asyncio.sleep(.1)
                    if case == "cancel":
                        placement.cancel()
                        await asyncio.sleep(0)
                        placement.cancel()  # Stop and the engine's own check can both cancel.
                    try:
                        await placement
                    except (BrokerError, asyncio.CancelledError) as error:
                        message = str(error)
                        require(broker._worker.done(), f"{tool} after {case} returned with its connection open")
                    else:
                        raise AssertionError(f"{tool} after {case} was sent")
                    require(case == "cancel" or "outcome is unknown" in message, f"{tool} after {case}: {message}")
                if refresh_delay:
                    await asyncio.sleep(.6)  # Outlive the refresh that the order was waiting for.
                require(not calls, f"{tool} was sent after {case}")
                # What became of it may be looked up over a new connection, but not after a STOP.
                require(len(browser) == prompts and broker.connected is (case not in {"cancel", "stop"}),
                        f"{tool} after {case} asked for a sign-in, or a read may use the wrong connection")
                refresh_status, refresh_delay = 200, 0.0
                await broker.connect()  # An explicit Connect may sign in again, at the first attempt.

            # A lost read, review or cancel request reopens the connection and is asked again. A placement is never
            # repeated, and after a lost one the connection opens again only for a read.
            robinhood_transport.TOOL_TIMEOUT_SECONDS.update(dict.fromkeys(
                ("place_equity_order", "review_equity_order", "cancel_equity_order"), .3))

            async def failure(action, lost=None):
                nonlocal fault
                calls.clear()
                fault, prompts = lost, len(browser)
                try:
                    await read_with_backoff(action)
                except Exception as error:
                    require(len(browser) == prompts, f"A request lost by {lost} opened a browser sign-in")
                    return error
                require(len(browser) == prompts, f"A request lost by {lost} opened a browser sign-in")
                return None

            for lost in ("hang", 503, "drop", 404):  # 404: the server has forgotten this connection.
                broker = await connected(interactive=True)
                for tool in ("get_equity_quotes", "review_equity_order", "cancel_equity_order"):
                    error = await failure(lambda broker=broker, tool=tool: broker._call(tool, {}), lost)
                    require(error is None and calls == [tool] * 2, f"{tool} lost by {lost} did not recover: {error}")
                for tool in ("get_accounts", "place_equity_order"):
                    fault, read = lost, tool == "get_accounts"
                    calls.clear()
                    try:
                        await broker._call(tool, {})
                    except LocalBrokerError as error:
                        require(("outcome is unknown" in str(error)) is not read, f"{tool} lost by {lost}: {error}")
                    before = len(opened)
                    error = await failure(lambda broker=broker: broker._call("place_equity_order", {}))
                    require(error is not None and not calls and len(opened) == before,
                            f"A placement used a connection lost by {lost}: {error}")
                    error = await failure(broker.get_accounts)
                    require(error is None and calls == ["get_accounts"] and broker.connected and len(opened) - before == 1,
                            f"{tool} lost by {lost} left the wrong connection: {error}")

            broker, fault = await connected(interactive=True), "hang"
            reading = asyncio.create_task(broker._call("get_accounts", {}))
            await asyncio.sleep(.1)
            closing = time.monotonic()
            await broker.disconnect()
            require(time.monotonic() - closing < 2, "A read that was lost meanwhile delayed a disconnect")
            await asyncio.gather(reading, return_exceptions=True)

            # The type of a failure decides whether it is repeated, never its text.
            broker = await connected(interactive=True)
            for busy in ({"code": -32603, "message": "Internal error"}, *(
                    {"isError": True, "content": [{"type": "text", "text": text}]}
                    for text in ("Rate limit exceeded", "Internal server error", "PRIVATE 503 timed out"))):
                error = await failure(broker.get_accounts, busy)
                require(error is None and len(calls) == 2, f"A busy answer to a read was final: {busy}: {error}")
            for refusal in ({"code": -32602, "message": "PRIVATE"}, {"isError": True, "content": [{"type": "text", "text": "PRIVATE"}]}):
                error = await failure(lambda broker=broker: broker._call("review_equity_order", {}), refusal)
                require(isinstance(error, TicketRefused) and "PRIVATE" not in str(error) and len(calls) == 1,
                        f"A refused order review did not bar only its ticket: {error}")
            for gone in ("Unknown tool: review_equity_order", "Tool review_equity_order not found", "Input validation error: PRIVATE"):
                error = await failure(lambda broker=broker: broker._call("review_equity_order", {}), {"code": -32602, "message": gone})
                require(error is not None and not isinstance(error, LocalBrokerError), f"A changed tool only barred a ticket: {gone}")
            for lost, tool in ((busy, "place_equity_order"), ({"content": 0}, "get_accounts"), ({"content": 0}, "place_equity_order")):
                error = await failure(lambda tool=tool, broker=broker: broker._call(tool, {}), lost)
                require(error is not None and not is_transient_read_error(error) and calls == [tool],
                        f"{tool} was repeated after {lost}: {error}")
                require(lost is busy or ("outcome is unknown" in str(error)) is (tool != "get_accounts"),
                        f"An invalid answer to {tool} was described wrongly: {error}")
                require(("answered the order with an error" in failure_text("live session", error)) is (lost is busy),
                        f"A refused order was described wrongly: {error}")
            # What Robinhood says about an order that it refuses reaches only `said`, without long numbers, and the connection stays.
            broker = await connected(interactive=True)
            for number, (said, kind) in enumerate((
                    ("Order needs approval in the app, account 123456789", "approval"), ("Not enough buying power: $1234.56", "buying_power"),
                    ("TQQQ is not tradable", "not_tradable"), ("The market is closed", "closed"), ("You exceeded a limit", "limits"),
                    ("PRIVATE " + "x" * 300, ""))):
                before = len(opened)
                refusal = {"code": -32000, "message": said} if number % 2 else {"isError": True, "content": [{"type": "text", "text": said}]}
                error = await failure(lambda broker=broker: broker._call("place_equity_order", {}), refusal)
                clear = kind in {"buying_power", "not_tradable", "closed"}  # Only these words cannot come from a gateway or a request for a yes.
                require(isinstance(error, PlacementUnanswered) and error.refused is clear and error.kind == kind and calls == ["place_equity_order"]
                        and str(error) == "Robinhood answered the order with an error" and len(error.said) <= 160
                        and not re.search(r"[0-9]{4}", error.said) and error.said[:8] == said[:8], f"A refusal was read wrongly: {error.said}")
                require(await failure(broker.get_accounts) is None and len(opened) == before, "A refused order closed the connection")
            error = await failure(lambda broker=broker: broker._call("place_equity_order", {}), {"code": -32000, "message": "503 bad gateway"})
            require(isinstance(error, PlacementUnanswered) and not error.refused, "A gateway's error counted as a refusal of the order")

            # An outage or a restarting server is waited out. A refusal, a needed sign-in, changed tools
            # or a server that stays away end the connection.
            for case in ("outage", "restarting", "moved", "refused", "sign-in", "tools"):
                waits = case in {"outage", "restarting"}
                broker = await connected(interactive=True)
                fault = "drop"
                try:
                    await broker._call("get_accounts", {})
                except LocalBrokerError as error:
                    require(is_transient_read_error(error) and broker.connected, f"A lost read was final: {error}")
                outage = {"outage": 503, "restarting": 404, "moved": 404}.get(case, 0)
                extra_tools = ("new_tool",) if case == "tools" else ()
                exits.enter_context(patch.object(robinhood_transport, "NOT_FOUND_GRACE_SECONDS",
                                                 0.0 if case == "moved" else 600.0, create=True))
                if case == "sign-in":
                    accepted, refresh_status = "", 503
                error = await failure(broker.get_accounts, 403 if case == "refused" else None)
                require(error is not None and is_transient_read_error(error) is broker.connected is waits,
                        f"A read during {case} ended wrongly: {error}")
                require("outcome" not in str(error) and (case != "tools" or "tools" in str(error)), f"{case}: {error}")
                outage, before = 0, len(opened)
                error = await failure(broker.get_accounts)
                require((error is None) is waits and len(opened) - before == int(waits),
                        f"A read after {case} ended wrongly: {error}")
                extra_tools, refresh_status = (), 200
                await broker.connect()

            # An outage of the sign-in server at a renewal leaves the sign-in valid.
            broker = await connected(interactive=True)
            broker.storage.oauth_context.token_expiry_time, refresh_status = 1.0, 503
            error = await failure(broker.get_accounts)
            require(error is None and broker.connected, f"An outage at a renewal was final: {error}")
            refresh_status = 200

            # Nothing reopens after Stop or a disconnect, not even a connection that is reopening.
            for case in ("stop, lost later", "stop, lost before", "stop, reopening", "disconnect, reopening"):
                broker = await connected(interactive=True)
                runtime = BrokerSessionRuntime(directory, control=control, broker_factory=local_broker,
                                               contract_validator=lambda _broker: None)
                runtime.broker = broker
                runtime.run = lambda _state, *, recover, broker=broker: read_with_backoff(broker.get_accounts)
                worker = SessionWorker(control, runtime)
                fault, outage = "hang" if case == "stop, lost later" else "drop", 503 if case == "stop, lost before" else 0
                open_delay, before = .5 if "reopening" in case else 0.0, len(opened)
                worker._launch(control.start("fixture", expected_generation=control.current().generation), recover=False)
                await asyncio.sleep(.1 if case == "stop, lost later" else .4)
                async with asyncio.timeout(10):  # A slow computer may only now begin to reopen.
                    while "reopening" in case and len(opened) == before:
                        await asyncio.sleep(.02)
                try:  # A disconnect that stops waiting still forbids the connection being opened.
                    await (asyncio.wait_for(broker.disconnect(), .1) if "disconnect" in case else worker.stop())
                except TimeoutError:
                    pass
                outage, before = 0, len(opened)
                await asyncio.sleep(.4)
                await worker.stop()
                error = await failure(broker.get_accounts)
                require(error is not None and not calls and not broker.connected and len(opened) == before,
                        f"{case}: a read reopened the connection: {error}")
                open_delay = 0.0
                await worker.handle("connect", {})
                require(runtime.connected and await failure(runtime.broker.get_accounts, "drop") is None,
                        f"{case}: Connect did not restore the connection")
                fault, accepted, refresh_status, prompts = "drop", "", 503, len(browser)
                try:
                    await runtime.broker._call("get_accounts", {})
                except LocalBrokerError:
                    await worker.handle("connect", {})
                require(len(browser) == prompts + 1, f"{case}: Connect did not offer a needed sign-in at once")
                refresh_status = 200
                await runtime.close()

            # Whoever closed the sign-in page can begin again at once, also after Stop: the newest sign-in counts.
            # A connection that is opened without a sign-in, as for a resumed session, is not cut off by it.
            for stopped in (False, True):
                runtime = BrokerSessionRuntime(directory, control=control, broker_factory=local_broker,
                                               contract_validator=lambda _broker: None)
                worker, waiting, prompts = SessionWorker(control, runtime), [oauth.OAuthCallbackServer(0), callback], len(browser)
                accepted, refresh_status = "", 503
                with patch.object(robinhood_transport, "OAuthCallbackServer", lambda waiting=waiting: waiting.pop(0)):
                    closed = asyncio.create_task(worker.handle("connect", {}))
                    async with asyncio.timeout(10):
                        while len(browser) == prompts:
                            await asyncio.sleep(.02)
                    if stopped:
                        await worker.stop()
                    await asyncio.wait_for(worker.handle("connect", {}), 10)
                    await asyncio.wait([closed], timeout=5)
                require(runtime.connected and len(browser) == prompts + 2 and closed.done()
                        and str(closed.exception()) == session_runtime.NEWER_SIGN_IN,
                        f"A sign-in whose page was closed could not be begun again{' after Stop' if stopped else ''}")
                refresh_status = 200
                await runtime._disconnect_broker()
                open_delay = .3
                resuming = asyncio.create_task(runtime.connect(False))
                await asyncio.sleep(.1)
                await runtime.connect()
                require(resuming.done() and resuming.exception() is None, "A sign-in ended the connection of a resumed session")
                open_delay = 0.0
                await runtime.close()

            # Connect pressed twice while a saved sign-in is renewed: its new token must not be lost, and no page opens.
            runtime = BrokerSessionRuntime(directory, control=control, broker_factory=local_broker,
                                           contract_validator=lambda _broker: None)
            saved = local_broker(True).storage
            saved._set("tokens", json.dumps(json.loads(saved._get("tokens")) | {"expires_at": 1.0}))
            rotating, refresh_delay, prompts, before = True, .3, len(browser), len(grants)
            pressed = asyncio.create_task(runtime.connect())
            async with asyncio.timeout(10):
                while len(grants) == before:
                    await asyncio.sleep(.02)
            twice = await asyncio.gather(pressed, runtime.connect(), return_exceptions=True)
            require(all(isinstance(answer, dict) for answer in twice) and runtime.connected and len(browser) == prompts,
                    f"A second press on Connect destroyed the saved sign-in: {twice}")
            rotating, refresh_delay = False, 0.0
            await runtime.close()

            # A Connect works without the account value or the prices, and whatever ended that read, the next request finds a connection.
            accounts = [{"account_number": "FIXTURE", "type": "cash", "state": "active", "agentic_allowed": True}]
            prices = [{"quote": {"symbol": "TQQQ", "has_traded": True, "state": "active", "last_trade_price": "80", "bid_price": "80", "ask_price": "80.02",
                                 **dict.fromkeys(("venue_bid_time", "venue_ask_time", "venue_last_trade_time"), "2026-11-04T16:00:00Z")}}]
            for fault_of, known in (("get_portfolio", (None, {"TQQQ"})), ("get_equity_quotes", (1000.0, set()))):
                for lost in ("hang", "drop", 400, 401, 403, 503):
                    runtime = BrokerSessionRuntime(directory, control=control, broker_factory=local_broker,
                                                   contract_validator=lambda _broker: None)
                    for _ in range(2):  # A new connection, then the one that stands.
                        fault, before = lost, len(browser)
                        runtime.money.clear()
                        answer = await runtime.connect(False)
                        require(answer["connected"] and runtime.connected and fault is None and len(browser) == before and await failure(runtime.broker.get_accounts) is None,
                                f"A {fault_of} that ended with {lost} took the connection along")
                        require((runtime.money.get("value"), set(runtime.money["prices"])) == known, f"Beside a {fault_of} that ended with {lost}, a Connect knows {runtime.money}")
                    await runtime.close()
            fault_of, accounts, prices = None, [], []
            calls.clear()

            # A session resumed during an outage waits for Robinhood and for its account, but not after Stop.
            exits.enter_context(patch.object(session_runtime, "CONNECT_AGAIN_SECONDS", .1))
            for stopped in (False, True):
                runtime = BrokerSessionRuntime(directory, control=control, broker_factory=local_broker,
                                               contract_validator=lambda _broker: None)
                runtime.permit = lambda _state: True
                phases = []

                async def verify(_account, runtime=runtime, phases=phases):
                    phases.append(runtime.phase)
                    if len(phases) == 1:
                        raise BrokerReadUnavailable("fixture")

                runtime._verify_live_account = verify
                runtime.run = lambda state, *, recover, runtime=runtime: runtime._connect_again(state)
                worker, outage = SessionWorker(control, runtime), 503
                control.start("fixture", expected_generation=control.current().generation)
                await worker.recover()
                async with asyncio.timeout(10):
                    while not runtime.last_cycle:
                        await asyncio.sleep(.02)
                status = worker.status()
                require(status["running"] and status["phase"] == "Waiting for Robinhood" and not status["error"],
                        f"An outage ended a resumed session: {status}")
                if stopped:
                    await worker.stop()
                outage, before = 0, len(opened)
                await asyncio.sleep(1)
                require(runtime.connected is not stopped and len(opened) - before == int(not stopped)
                        and phases == ["Waiting for Robinhood"] * 2 * (not stopped) and not worker.status()["error"],
                        f"A resumed session {'connected after Stop' if stopped else 'did not connect after an outage'}")
                await worker.close()
            # A server that has moved does not come back, so the wait for it ends.
            exits.enter_context(patch.object(robinhood_transport, "NOT_FOUND_GRACE_SECONDS", .3))
            runtime = BrokerSessionRuntime(directory, control=control, broker_factory=local_broker)
            runtime.permit = lambda _state: True
            runtime.run = lambda state, *, recover: runtime._connect_again(state)
            worker, outage = SessionWorker(control, runtime), 404
            control.start("fixture", expected_generation=control.current().generation)
            await worker.recover()
            async with asyncio.timeout(10):
                while worker.status()["running"]:
                    await asyncio.sleep(.02)
            require(worker.status()["phase"] == "Error", f"A server that has moved was waited for: {worker.status()}")
            await worker.close()
            outage = 0

            # Another process may have rotated the shared refresh token.
            broker = await connected()
            broker.storage._set("tokens", json.dumps({"access_token": accepted, "refresh_token": "ROTATED"}))
            refreshable, broker.storage.oauth_context.token_expiry_time = "ROTATED", 1.0
            with patch.dict(robinhood_transport.TOOL_TIMEOUT_SECONDS, {"get_accounts": 5.0}):  # A renewal takes longer.
                require(await broker.get_accounts() == [] and broker.connected, "A rotated refresh token was not adopted")

            # Two processes refresh at the same instant, and each refresh replaces the shared token.
            pair, rotating, refresh_delay = [await connected(), local_broker(False)], True, .08
            brokers.append(pair[1])
            await pair[1].connect()
            for each in pair:
                each.storage.oauth_context.token_expiry_time = 1.0
            prompts, before = len(browser), grants.count("refresh_token")
            with patch.dict(robinhood_transport.TOOL_TIMEOUT_SECONDS, {"get_accounts": 5.0}):  # One waits for the other.
                answers = await asyncio.gather(*(each.get_accounts() for each in pair), return_exceptions=True)
            require(answers == [[], []] and len(browser) == prompts and grants.count("refresh_token") == before + 2,
                    f"Two processes collided while refreshing the sign-in: {answers}")
            # A lock that is never freed is an outage: nothing is refreshed, and the sign-in survives.
            with ProcessLock(directory / "sign-in.lock"), patch.object(oauth, "SIGN_IN_LOCK_SECONDS", .1):
                pair[0].storage.oauth_context.token_expiry_time = 1.0
                error = await failure(pair[0].get_accounts)
                require(isinstance(error, BrokerReadUnavailable) and pair[0].connected and not calls
                        and grants.count("refresh_token") == before + 2, f"A held sign-in lock was not waited out: {error}")
            require(await failure(pair[0].get_accounts) is None, "The sign-in did not recover from a held lock")
            rotating, refresh_delay = False, 0.0
            await pair[0].disconnect()

            require(brokers[-1].storage.clear() is True and not vault, "Forgetting the sign-in left stored credentials")
            require(brokers[-1].storage.clear() is False, "Forgetting nothing was reported as a removal")
            # A command that is still connected must not save a forgotten sign-in again.
            before, brokers[-1].storage.oauth_context.token_expiry_time = grants.count("refresh_token"), 1.0
            require(await failure(brokers[-1].get_accounts) is not None and not vault
                    and grants.count("refresh_token") == before, "A forgotten sign-in was renewed and saved again")
            await brokers[-1].disconnect()
    finally:
        released.set()
        for broker in brokers:
            await broker.disconnect()
        server.shutdown()
        server.server_close()

    # Cancelling a browser sign-in must release its waiting thread at once.
    waiting = oauth.OAuthCallbackServer(0)
    waiting.start()
    waiter = asyncio.create_task(asyncio.to_thread(waiting.wait, 5))
    await asyncio.sleep(.05)
    # A port held by another sign-in is reported at once, in words that status may repeat.
    port = waiting._server.server_port
    with patch.object(robinhood_transport, "OAuthCallbackServer", lambda: oauth.OAuthCallbackServer(port)):
        try:
            await asyncio.wait_for(RobinhoodMCPBroker("http://127.0.0.1:9/mcp").connect(), 3)
        except LocalBrokerError as error:
            require(f"port {port}" in str(error), "A busy sign-in port was not explained")
    # A browser that restores an earlier sign-in's tab asks this port for that page or for its icon.
    waiting.state = "NEW"
    for stray in ("favicon.ico", "callback?code=OLD&state=OLD", "?error=Spoofed"):
        httpx.get(f"http://127.0.0.1:{port}/{stray}", trust_env=False)
    require(not waiting._event.is_set(), "An older tab or another page ended the sign-in")
    waiting.stop()
    try:
        await asyncio.wait_for(waiter, .5)
    except RuntimeError:
        pass
    else:
        raise AssertionError("A cancelled sign-in returned an authorization code")


async def check_control(directory: Path) -> None:
    """Failures explain themselves without private text; only resume recovers live intent."""
    import logging
    import signal

    import mcp.client.auth.oauth2
    import mcp.shared.session

    from grande_alpha.broker.base import BrokerError, BrokerReadUnavailable, LocalBrokerError
    from grande_alpha.broker.robinhood_contract import _required_number
    from grande_alpha.domain.account_models import Account
    from grande_alpha.execution import worker_process
    from grande_alpha.execution.equity_ledger import ExecutionLeaseBusy
    from grande_alpha.execution.session_runtime import mixed_candidate_digest
    from grande_alpha.interfaces.cli import worker_cli
    from grande_alpha.strategy.registry import strategy_profile
    from grande_alpha.ui.session_components import review_text

    draft = before_the_night(candidate_template())
    draft["scope"].update(
        account_number="FIXTURE-ACCOUNT", allowed_symbols=["AAPL"], starts_at="2026-01-05T09:30:00-05:00",
        max_order_usd=10, max_exposure_usd=100, max_daily_notional_usd=100, max_daily_loss_usd=5,
        max_orders=5, max_orders_per_minute=1, max_quote_age_seconds=5, max_spread_bps=10,
    )
    draft["earnings_thresholds"] = dict.fromkeys(draft["earnings_thresholds"], 1)
    candidate = save_candidate_document(directory / "candidate.json", draft)
    scope, policy, thresholds, strategy = validate_candidate(draft)
    database = directory / "grande_alpha.db"
    control = WorkerControlStore(database)
    runtime = BrokerSessionRuntime(directory, control=control)
    worker = SessionWorker(control, runtime)
    server = LocalControlServer(directory, worker.handle)
    server._token = "fixture"
    log = directory / "worker.log"
    handler = logging.FileHandler(log, encoding="utf-8")
    logging.getLogger().addHandler(handler)

    async def request(operation, payload=None):
        reply = await server._dispatch({"version": 1, "id": "1", "token": "fixture", "deadline": time.time() + 5,
                                        "operation": operation, "payload": payload or {}})
        return reply["result"] if reply["ok"] else reply["error"]["message"]

    paths = {"candidate_path": str(candidate), "authorization_path": str(directory / "permit.json"),
             "earnings_database": str(directory / "earnings.db"), "poll_seconds": 5}
    try:
        require("Connect an account" in await request("research_paper_start", {**PAPER, "source": "broker_quotes"}),
                "Actionable worker guidance was replaced by a generic failure")
        require("could not be read" in await request("review", {**paths, "candidate_path": str(directory / "none")}),
                "A missing candidate was not explained")
        runtime.last_cycle = {"status": "NO_TICKET", "spare_cash": 850.0}
        for kind, state, needed in (("margin", "active", "cash account"), ("cash", "inactive", "cash account"), ("cash", "active", None)):
            async def get_accounts(kind=kind, state=state):
                return [Account(scope.account_number, "", kind, True, state)]

            with patch.object(runtime, "broker", SimpleNamespace(connected=True, get_accounts=get_accounts, allow_reopen=lambda _allowed: None,
                                                                  approvals_required=AsyncMock(return_value=kind == "cash"))):
                reviewed = await request("review", paths)
            require(needed in str(reviewed) if needed else reviewed["scope_digest"], f"A {state} {kind} account was reviewed wrongly: {reviewed}")
        require(reviewed["approvals_required"] is worker.status()["approvals_required"] is True, "The review hides that Robinhood asks about each order")
        nightly = draft | {"schema_version": 3, "strategy": strategy_profile("qqq_momentum").as_dict(), "scope": draft["scope"] | {"night": True, "allowed_symbols": ["TQQQ"]}}
        without = SimpleNamespace(connected=True, get_accounts=get_accounts, allow_reopen=lambda _allowed: None, approvals_required=AsyncMock(return_value=False))
        with patch.object(runtime, "broker", without):
            asked = await request("review", {**paths, "candidate_path": str(save_candidate_document(directory / "nightly.json", nightly))})
            reviewed = await request("review", paths)
        require(asked["night"] is True and reviewed["night"] is False, "The approval cannot say whether GRANDE trades at night")
        over = {**draft, "scope": {**draft["scope"], "expires_at": "2026-01-05T10:30:00-05:00"}}
        ended = save_candidate_document(directory / "ended.json", over)
        require("time window" in await request("review", {**paths, "candidate_path": str(ended)}), "An ended setup passed the review")
        with patch("grande_alpha.execution.mixed_engine.RULE_VERSION", 99):
            require("review and approve again" in await request("authorize", {"phrase": f"AUTHORIZE {reviewed['scope_digest']}"}),
                    "A review of an earlier trading rule could still be approved")
        require(reviewed["strategy"] == strategy.as_dict() and reviewed["strategy_values"] == values(strategy), "The review omitted the exact ETF rule, or shows other numbers than its sliders")
        for other in (strategy_profile("qqq_momentum", entry_bps=31), strategy_profile("opening_breakout")):
            save_candidate_document(candidate, draft | {"strategy": other.as_dict()}, overwrite=True)
            require("review and approve again" in await request("authorize", {"phrase": f"AUTHORIZE {reviewed['scope_digest']}"}),
                    "A rule or setting changed without invalidating the review")
        save_candidate_document(candidate, draft, overwrite=True)
        require(not worker.status()["last_cycle"], "A new review kept the last check, and the idle cash, of an earlier setup")
        # The ten years were tried with both funds, so for one of them they say nothing.
        both, one, stocks = "no clear advantage of the TQQQ/SQQQ rule", "has not been tested with your settings", "no clear advantage of that rule"
        for symbols, shown in ((["QQQ"], []), (["TQQQ", "SQQQ"], [both]), (["SQQQ", "QQQ"], [one]), (["AAPL"], [stocks]),
                               (["TQQQ", "AAPL"], [one, stocks]), (["TQQQ", "SQQQ", "AAPL"], [both, stocks])):
            text = approval_evidence(symbols)
            require([told for told in (both, one, stocks) if told in text] == shown and text.endswith("afford to lose."),
                    f"The review of {symbols} showed the evidence on the wrong rules: {text}")
        require(reviewed["evidence"] == approval_evidence(scope.allowed_symbols) and "night" not in reviewed["evidence"] and reviewed["night"] is False,
                "A review left out the evidence on its rules, or promises the night")
        by_night = {**draft, "schema_version": 3, "scope": {**draft["scope"], "allowed_symbols": ["TQQQ"], "night": True}}
        with patch.object(runtime, "broker", SimpleNamespace(connected=True, get_accounts=get_accounts, allow_reopen=lambda _allowed: None,
                                                              approvals_required=AsyncMock(return_value=False))):
            reviewed = await request("review", {**paths, "candidate_path": str(save_candidate_document(directory / "night.json", by_night))})
        for told in ("trades day and night", "whole shares at a fixed price", "no extra gain", "share the money and the daily limits", "can stay open"):
            require(told in reviewed["evidence"] and reviewed["night"] is True, f"The approval of the night does not say {told!r}: {reviewed['evidence']}")
        require("Trades: day and night" in review_text(reviewed) and "Trades: by day only" in review_text(reviewed | {"night": False}), "The terms do not say when it trades")
        secret = "PRIVATE_TOKEN account=PRIVATE_ACCOUNT"
        for error in (BrokerError(secret), KeyError(secret), json.JSONDecodeError(secret, secret, 0)):
            with patch.object(runtime, "enable_research", side_effect=error):
                message = await request("research_enable")
            require("PRIVATE" not in message and "worker.log" in message, "A private failure crossed local control")
        for field, shown in (("AAPL bid price", True), ("JANE DOE has_traded", False)):
            try:
                _required_number("PRIVATE", field=field)
            except BrokerError as error:
                with patch.object(runtime, "enable_research", side_effect=error):
                    message = await request("research_enable")
                require((field in message) is shown and type(error) is (LocalBrokerError if shown else BrokerError),
                        f"GRANDE's own broker explanation was mishandled: {message}")
        with patch.object(runtime, "enable_research", side_effect=BrokerReadUnavailable("Safe to repeat")):
            require(await request("research_enable") == "Safe to repeat", "A lost read was not explained")
        with patch.object(runtime, "enable_research", side_effect=ExecutionLeaseBusy("busy")):
            require("still holds this account" in await request("research_enable"), "A busy account was not explained")
        handler.flush()
        logged = log.read_text(encoding="utf-8")
        require("BrokerError" in logged and "PRIVATE" not in logged, "The worker log lost or exposed a failure")

        def review(digest):
            control.review(account=scope.account_number, scope_digest=digest, **paths)

        digest = mixed_candidate_digest(scope, policy, thresholds, strategy)
        review(digest)
        phrase = {"phrase": f"AUTHORIZE {digest}"}
        require((await request("authorize", phrase))["authorized"] is True, "Fixture approval failed")
        await request("revoke", {"phrase": f"REVOKE {scope.account_number}"})
        require("revoked" in await request("start", {"scope_digest": digest, "expected_generation":
                                                     control.current().generation}), "A revoked approval started")
        draft["scope"]["max_order_usd"] = 9
        save_candidate_document(candidate, draft, overwrite=True)
        require("changed" in await request("authorize", phrase), "A changed candidate reused its earlier review")
        digest = mixed_candidate_digest(*validate_candidate(draft))
        review(digest)
        phrase = {"phrase": f"AUTHORIZE {digest}"}
        require((await request("authorize", phrase))["authorized"] is True, "Approval after revocation failed")
        draft["scope"]["max_order_usd"] = 8
        save_candidate_document(candidate, draft, overwrite=True)
        digest = mixed_candidate_digest(*validate_candidate(draft))
        review(digest)
        require("session revoke" in str(await request("authorize", {"phrase": f"AUTHORIZE {digest}"})),
                "An unrevoked approval was replaced for another scope, or its refusal named no way forward")
        require(runtime._holds_other_approval(directory / "permit.json", digest), "Review did not see the earlier approval")
        result = await request("authorize", {"phrase": f"AUTHORIZE {digest}", "withdraw_earlier": True})
        require(result["authorized"] is True and not runtime._holds_other_approval(directory / "permit.json", digest)
                and len(list(directory.glob("permit.json.*.bak"))) == 2, "The desktop could not replace an earlier approval")
        (directory / "permit.json").write_text("{", encoding="utf-8")
        require("damaged" in await request("revoke", {"phrase": f"REVOKE {scope.account_number}"}), "A damaged approval was not named")
        require((await request("authorize", {"phrase": f"AUTHORIZE {digest}"}))["authorized"] is True, "A damaged approval is a dead end")
        # An earlier version could save an interval too long for price history. Neither start nor resume uses it.
        with control._db:
            control._db.execute("UPDATE worker_control SET poll_seconds=361")
        with patch.object(runtime, "run", side_effect=AssertionError("An unsupported interval was used")):
            require("review again" in str(await request("start", {"scope_digest": digest, "expected_generation":
                                                                  control.current().generation})),
                    "Start accepted an interval that a review refuses")
            control.start(digest)
            await worker.recover()
        require("review again" in worker.status()["error"] and not worker.status()["running"],
                f"Resume accepted an interval that a review refuses: {worker.status()}")
        # A resumed session waits for Robinhood only while its approved time lasts, and says at once that it is over.
        draft["scope"]["expires_at"] = (datetime.now(UTC) + timedelta(seconds=3)).isoformat()
        save_candidate_document(candidate, draft, overwrite=True)
        digest = mixed_candidate_digest(*validate_candidate(draft))
        review(digest)
        await request("authorize", {"phrase": f"AUTHORIZE {digest}", "withdraw_earlier": True})
        with (patch.object(runtime, "connect", side_effect=BrokerReadUnavailable("fixture")),
              patch.object(session_runtime, "CONNECT_AGAIN_SECONDS", .05)):
            for phase in ("Waiting for Robinhood", "Recovery blocked"):
                control.start(digest)
                await worker.recover()
                await asyncio.sleep(.1)
                require(worker.status()["phase"] == phase, f"A resumed session shows {worker.status()} instead of {phase}")
                async with asyncio.timeout(5):
                    while worker.status()["running"]:
                        await asyncio.sleep(.02)
                require("time window" in worker.status()["error"], f"The end of the approved time was not named: {worker.status()}")
        # A path in an error stays private. However a session ends after STOP, the STOP has worked, and the fault is in the log.
        review(digest)
        control.start(digest)
        with patch.object(runtime, "permit", side_effect=IsADirectoryError(21, "Is a directory", "C:/PRIVATE")):
            await worker.recover()
        require("IsADirectoryError" in worker.status()["error"] and "PRIVATE" not in worker.status()["error"], f"A private path is shown: {worker.status()}")

        async def broken(*_args, **_options):
            try:
                await asyncio.sleep(9)
            except asyncio.CancelledError:
                raise NotADirectoryError(20, "Not a directory", "C:/PRIVATE") from None

        control.start(digest)
        with patch.object(runtime, "permit", return_value=True), patch.object(runtime, "run", broken):
            await worker.recover()
            await asyncio.sleep(.05)
            stopped = await request("stop")
        require(isinstance(stopped, dict) and (stopped["phase"], stopped["error"]) == ("Stopped", ""), f"A STOP that worked is told as {stopped}")
        handler.flush()
        logged = log.read_text(encoding="utf-8")
        require("NotADirectoryError" in logged and "PRIVATE" not in logged, "The log does not name a fault after STOP, or shows a path")
        review(digest)
        control.start(digest)
    finally:
        logging.getLogger().removeHandler(handler)
        handler.close()
        control.close()

    # Connecting must refuse saved live intent; only a typed resume may recover it.
    launches, requests = [], []
    reply = {"scope_digest": digest, "running": True}

    def launch(_target, *, recover_existing=True, **_kwargs):
        launches.append(recover_existing)
        return SimpleNamespace(request=lambda operation, payload, **_kwargs: requests.append((operation, payload)) or reply)

    parser = build_parser()
    with (patch.object(worker_cli, "data_dir", lambda: directory), patch.object(worker_cli, "launch_worker", launch),
          patch("grande_alpha.broker.oauth.data_dir", lambda: directory), patch("builtins.print"),
          patch.object(worker_cli.sys, "stdin", SimpleNamespace(isatty=lambda: True))):
        def run(*words):
            arguments = parser.parse_args(words)
            return arguments.func(arguments)

        run("session", "connect")
        require(launches == [False], "Session connect could resume live trading")
        with patch("builtins.input", return_value="yes"):
            rejected(lambda: run("session", "resume"))
        require(launches == [False], "An unconfirmed resume started a worker")
        with patch("builtins.input", return_value=f"RESUME {digest}"):
            require(run("session", "resume") == 0 and launches == [False, True], "Confirmed resume did not recover")
        # The approval says when it withdraws an earlier one, and the worker is told so.
        run_words = ("session", "run", "--candidate", "a", "--authorization", "b", "--earnings-database", "c", "--poll-seconds", "0")
        for replaces in (True, False):
            reply |= {"replaces_approval": replaces, "can_buy": replaces, "generation": 1}
            with patch("builtins.input", return_value=f"AUTHORIZE {digest}"), patch("builtins.print") as shown:
                run(*run_words)
            require(any("withdraws your earlier approval" in str(call) for call in shown.call_args_list) is replaces
                    and [payload["withdraw_earlier"] for operation, payload in requests if operation == "authorize"][-1] is replaces,
                    "An earlier approval was withdrawn without a word, or not withdrawn")
            require("a check every 0 seconds" in str(shown.call_args_list) and ("It buys nothing before it ends" in str(shown.call_args_list)) is not replaces
                    and [payload["poll_seconds"] for operation, payload in requests if operation == "review"][-1] == 0, "The approval hides its rhythm, or that it cannot buy")

        # An AI client may read the command line, so Robinhood's own sentence on a failed order never stands there.
        reply |= {"last_cycle": {"failed": {"count": 2, "said": "PRIVATE"}}}
        for words in (("session", "status"), ("session", "connect")):
            with patch("builtins.print") as shown, patch.object(worker_cli, "LocalControlClient", launch):
                run(*words)
            require('"count": 2' in str(shown.call_args_list) and "PRIVATE" not in str(shown.call_args_list), f"{words} quotes Robinhood")

        def frozen(*_args, **_options):  # STOP is on disk long before a frozen worker has not answered.
            at = time.monotonic()
            while saved_live_session(directory)["running"] and time.monotonic() - at < 10:
                time.sleep(.02)
            requests.append(("frozen", saved_live_session(directory)["running"]))
            return {}

        with patch.object(worker_cli, "LocalControlClient", lambda _target: SimpleNamespace(request=frozen)):
            require(saved_live_session(directory)["running"] and run("session", "stop") == 0 and requests[-1] == ("frozen", False),
                    "STOP on the command line waits for a frozen worker before it is saved")
        # The command line shows the one order that fits before it asks for a word, and asks for none that cannot help.
        order = {"order_id": "order-0", "symbol": "TQQQ", "side": "buy"}
        for looked, typed, sent in (({"offer": order, "reasons": ["x"]}, "TAKE one", {"ref": "one", "phrase": "TAKE one", "order_id": "order-0"}),
                                    ({"offer": None, "reasons": []}, "RESOLVE one", {"ref": "one", "phrase": "RESOLVE one"}),
                                    ({"offer": None, "reasons": ["x"]}, None, {"ref": "one"})):
            asked = []

            def resolving(operation, payload, looked=looked, asked=asked, **_options):
                asked.append(payload)
                return ({"version": __version__} if operation == "status" else {"resolved": True} if "phrase" in payload
                        else {"resolved": False} | looked if payload else {"unresolved": [{"ref": "one"}]})

            with (patch.object(worker_cli, "LocalControlClient", lambda _target, resolving=resolving: SimpleNamespace(request=resolving)),
                  patch("builtins.input", side_effect=[typed]) as words, patch("builtins.print")):
                require(run("session", "resolve-order", "one") == int(typed is None) and asked[-1] == sent and words.called is bool(typed),
                        f"The command line resolves an order with {asked[-1]}")
        launches.clear()
        try:
            run("session", "resolve-order")
        except RuntimeError as error:
            require("session connect first" in str(error), f"Resolving without a worker was not explained: {error}")
        cleared = []
        with (patch("grande_alpha.broker.oauth.CredentialTokenStorage.clear", lambda _self: bool(cleared.append(1))),
              patch("builtins.print") as shown):
            for held in ("app.lock", "sign-in.lock"):
                with ProcessLock(directory / held):
                    rejected(lambda: run("broker", "forget"))
            require(not cleared and run("broker", "forget") == 0 and cleared, "Broker forget ignored the worker lock")
            require(json.loads(shown.call_args.args[0])["stored_sign_in_removed"] is False,
                    "Broker forget claimed to remove a sign-in that was not stored")

    # Without a worker, a command says so at once instead of waiting out its time limit.
    with patch("grande_alpha.execution.worker_ipc._token", return_value="fixture"):
        began = time.monotonic()
        try:
            LocalControlClient(directory / "no-worker").request("shutdown", {}, 20)
        except LocalControlError as error:
            require("not running" in str(error) and time.monotonic() - began < 10, f"A missing worker was not named: {error}")
        else:
            raise AssertionError("A missing worker answered")

    if os.name != "nt":
        # A killed worker leaves its socket behind; a live one must never lose it.
        def client_status():
            return LocalControlClient(directory).request("status", {}, 2)

        async def status(_operation, _payload):
            return {}

        rejected(client_status, LocalControlError)
        child = subprocess.Popen([sys.executable, "-c", "import socket,sys,time;s=socket.socket(socket.AF_UNIX);"
                                  "s.bind(sys.argv[1]);s.listen();print(1,flush=True);time.sleep(60)",
                                  str(directory / "worker-control.sock")], stdout=subprocess.PIPE)
        try:
            child.stdout.readline()
            try:
                await LocalControlServer(directory, status).start()
            except LocalControlError:
                pass
            else:
                raise AssertionError("A live control socket was replaced")
        finally:
            child.send_signal(signal.SIGKILL)
            child.wait(timeout=5)
            child.stdout.close()
        rejected(client_status, LocalControlError)
        server = LocalControlServer(directory, status)
        await server.start()
        try:
            require(await asyncio.to_thread(client_status) == {}, "The replacement worker did not answer")
            # It reports no version, like a worker that an update left running.
            await asyncio.to_thread(rejected, lambda: worker_process.launch_worker(directory))
        finally:
            await server.close()

        # Shutdown ends a pending browser sign-in and does not wait for an idle client.
        async def sign_in():
            await asyncio.sleep(30)

        async def close():
            return None

        broker = SimpleNamespace(connected=False, connect=sign_in, disconnect=close, allow_reopen=lambda _allowed: None)
        target = directory / "pending"
        client = LocalControlClient(target)
        with patch.object(worker_process, "BrokerSessionRuntime",
                          lambda path, control: BrokerSessionRuntime(path, control=control, broker_factory=lambda _: broker)):
            serving = asyncio.create_task(worker_process.serve(target))
            while not (target / "worker-control.sock").exists():
                require(not serving.done(), "The worker did not start")
                await asyncio.sleep(.05)
            _, idle = await asyncio.open_unix_connection(target / "worker-control.sock")
            connecting = asyncio.create_task(asyncio.to_thread(client.request, "connect", {}, 6))
            await asyncio.sleep(.2)
            require((await asyncio.to_thread(client.request, "shutdown", {}, 5))["process_exiting"], "Shutdown failed")
            try:
                require(await asyncio.wait_for(serving, 4) == 0, "The worker did not exit cleanly")
            except TimeoutError:
                raise AssertionError("Shutdown waited for a pending sign-in") from None
            finally:
                idle.close()
                await asyncio.gather(connecting, return_exceptions=True)

    # The MCP library quotes provider replies in its own log records.
    root = logging.getLogger()
    with patch.object(root, "handlers", []), patch.object(root, "level", root.level):
        async def leak(*_args, **_kwargs):
            # The library also logs on the root logger, where only the source file tells the two apart.
            for name, source in (("mcp.client.auth.oauth2", mcp.client.auth.oauth2), ("root", mcp.shared.session)):
                logger = logging.getLogger(name)
                logger.handle(logger.makeRecord(name, logging.ERROR, source.__file__, 1, "PRIVATE_TOKEN", (), None))
            logging.error("GRANDE failure")
            return 0

        with patch.object(worker_process, "serve", leak):
            await asyncio.to_thread(worker_process.main, ["--data-dir", str(directory / "logs")])
        for handler in root.handlers:
            handler.close()
    logged = (directory / "logs" / "worker.log").read_text(encoding="utf-8")
    require("GRANDE failure" in logged and "PRIVATE" not in logged, "The worker log kept the MCP library's provider text")


async def check_exit(directory: Path) -> None:
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QLabel

    from grande_alpha.execution.worker_status import disconnected_worker_status
    from grande_alpha.ui.session_window import SessionWindow, StartApprovalDialog

    app = QApplication.instance() or QApplication([])

    def unavailable(_interactive):
        raise RuntimeError("Fixture broker unavailable")

    control = WorkerControlStore(directory / "control.db")
    runtime = BrokerSessionRuntime(directory, control=control, broker_factory=unavailable)
    try:
        report = {**await runtime.cleanup_report(control.current()), "stopped": True, "process_exiting": True}
        require(report["broker_check_required"] is False, "Fresh paper worker requested broker verification")
        require(SessionWindow._cleanup_warning(report) == "", "Paper-only exit incorrectly warns")
        try:
            await runtime.connect(False)
        except RuntimeError:
            pass
        else:
            raise AssertionError("Unavailable broker unexpectedly connected")
        require(runtime.broker_context_seen is True, "Failed connection lost broker context")
        report = {**await runtime.cleanup_report(control.current()), "stopped": True, "process_exiting": True}
        require(bool(SessionWindow._cleanup_warning(report)), "Unverified broker context was silently dismissed")
        require(bool(SessionWindow._cleanup_warning({"stopped": True})), "Unknown shutdown was silently dismissed")

        stopped = directory / "stopped"
        stopped.mkdir()
        with contextlib.closing(WorkerControlStore(stopped / "grande_alpha.db")) as saved, saved._db:
            saved.stop()
            saved._db.execute("CREATE TABLE equity_v1_intents (state TEXT, account TEXT, payload TEXT NOT NULL)")
            saved._db.execute("CREATE TABLE equity_v1_fills (account TEXT, symbol TEXT, side TEXT, quantity REAL, price REAL)")
            saved._db.execute("INSERT INTO equity_v1_fills VALUES('x','TQQQ','buy',2.5,80),('x','TQQQ','sell',2.4999,80)")
        # An ordinary next start; a STOP that no worker answered; a worker that is silent; one that crashed; a lost order;
        # and shares that a session left behind, which leave nothing to ask when the window closes.
        for name, after_stop, absent, running, state, told in (
                ("exit", False, True, 0, "filled", "Connect to continue"), ("stop", True, True, 0, "filled", "Connect to continue"),
                ("silent", False, False, 0, "filled", "does not answer"), ("crash", False, True, 1, "filled", "session resume"),
                ("order", False, True, 0, "unknown", "outcome unknown"), ("sent", False, True, 0, "open", "outcome unknown"),
                ("crashed order", False, True, 1, "submitting", "session resume"),
                ("holding", False, True, 0, "filled", "2.500000 SQQQ as held. No session manages")):
            with contextlib.closing(sqlite3.connect(stopped / "grande_alpha.db")) as saved, saved:
                saved.execute("UPDATE worker_control SET running=?", (running,))
                saved.execute("DELETE FROM equity_v1_intents")
                saved.execute("INSERT INTO equity_v1_intents VALUES(?,'x',?)", (state, '{"side": "buy"}'))
                if name == "holding":
                    saved.execute("INSERT INTO equity_v1_fills VALUES('x','SQQQ','buy',1.5,20),('y','SQQQ','buy',1,20)")  # Two accounts.
            window = SessionWindow(directory, auto_probe=False, launcher=unavailable)
            window.status_timer.stop()
            window._stop_requested, calm, quiet = after_stop, name == "exit", name in {"exit", "holding"}
            with patch.object(window, "_ask_exit_action", return_value="cancel") as asked:
                window._apply_disconnected_status(disconnected_worker_status(stopped, absent=absent))
                shown = window.situation
                require(shown.trouble is not calm and told in window.connect_detail.text()
                        and {trouble.key for trouble in shown.troubles} & {"unsettled", "remains"} == {"filled": set(), "open": {"remains"}}.get(state, {"unsettled"}),
                        f"The next start after {name} was shown wrongly: {shown.spoken} {window.connect_detail.text()}")
                require(window.close() is quiet and asked.called is not quiet, f"Closing the window after {name} asked wrongly")
            window._closing = True
            window.close()

        window = SessionWindow(stopped, auto_probe=False, launcher=unavailable)
        window.status_timer.stop()
        for error, calm in ((WorkerNotRunning(), True), (LocalControlError("The worker did not answer in time"), False)):
            with patch.object(window, "_request", side_effect=error):
                await window._refresh_status(show_errors=False)
            require(window._status["idle"] is calm, f"The desktop mistook {error!r}")
        # A worker that answers does not make a leftover order or holding harmless.
        for behind, told in (({"order_unresolved": True, "held": []}, "One order has no answer"),
                             ({"order_unresolved": False, "held": ["2.500000 SQQQ"]}, "Nobody is watching. 2.5 SQQQ still held"),
                             ({"order_unresolved": False, "held": []}, "Connected")):
            window._apply_status({"version": __version__, "running": False, "connected": True, "phase": "Connected", "last_cycle": {}, "research": {}, **behind})
            require(told in window.situation.spoken and window.situation.trouble is any(behind.values())
                    and ("SQQQ" in " ".join(labels(window.trouble_list))) is bool(behind["held"]), f"{behind} was shown as {window.situation.spoken}")
        window._closing = True
        window.close()

        window = SessionWindow(directory, auto_probe=False, launcher=unavailable)
        window.status_timer.stop()
        window._update_monitor({"running": True, "last_cycle": {"status": "WAITING_ON_ORDER",
                                                                "reasons": ["TQQQ buy is pending_approval"]}})
        require("TQQQ buy is waiting for your yes" in window.monitor_cycle.text(), "The monitor hid why a session waits")
        with patch.object(window, "_log") as log:
            window._apply_status({"version": __version__, "running": True, "connected": True, "phase": "Running", "research": {}, "last_cycle": {
                "at": datetime.now(UTC).isoformat(), "status": "WAITING_TO_RETRY", "reasons": ["x"], "failed": {"count": 1, "said": "Not now"}}})
            require("Robinhood said: Not now" in window.monitor_records.text() and "Not now" not in str(log.call_args_list),
                    "Details hide what Robinhood said, or the log quotes it")

        dialog = StartApprovalDialog(window, {"scope_digest": "a" * 64, "evidence": "PAST RESULTS"})
        require(any("PAST RESULTS" in label.text() for label in dialog.findChildren(QLabel)),
                "The approval window left out what past prices showed")
        dialog.show()
        for width, height in ((370, 650), (840, 465)):
            dialog.resize(width, height)
            QApplication.processEvents()
            require(dialog.width() == width and dialog.height() == height
                    and dialog.entry.isVisible() and dialog.approve_button.isVisible(),
                    "Review or real-money approval controls do not fit the window")
        QTest.keyClicks(dialog.entry, dialog.phrase[:-1])
        early = dialog.approve_button.isEnabled()
        QTest.keyClicks(dialog.entry, dialog.phrase[-1])
        QTest.keyClick(dialog.entry, Qt.Key.Key_Return)
        require(not early and dialog.approve_button.isEnabled() and dialog.isVisible(),
                "Enter or an incomplete phrase could approve real-money trading")
        dialog.show_details(True)
        require(dialog.authorization == f"AUTHORIZE {'a' * 64}" and dialog.entry.isVisible() and dialog.stop_button.isEnabled(),
                "The terms took the typed letters or STOP away, or the approval names other terms than those shown")
        dialog.show_details(False)
        QTest.keyClick(dialog.entry, Qt.Key.Key_Backspace)
        QTest.keyClicks(dialog.entry, "XY")
        dialog.accept()
        require(dialog.entry.text() == "AUTHORIZ" and dialog.isVisible() and not dialog.approve_button.isEnabled(),
                "A wrong letter could approve real-money trading")
        dialog.close()

        window._worker_seen = True
        requests, closed, waited = [], [], []

        async def shutdown(operation, _payload, *, timeout_seconds):
            requests.append(operation)
            waited.append(timeout_seconds)
            return report

        window._request = shutdown
        window._complete_close = lambda: closed.append(True)
        try:
            with patch.object(QTimer, "singleShot", side_effect=AssertionError("Exit warning set a timer")):
                await window._shutdown_then_close()
            box = window._exit_warning_box
            require(box.isVisible() and not closed, "Exit warning closed before it was acknowledged")
            window._begin_stop_and_exit()
            await asyncio.sleep(0)
            require(requests == ["shutdown"] and window._exit_warning_box is box and not closed,
                    "A second exit request ran behind the warning")
            box.accept()
            require(closed == [True], "Acknowledging the exit warning did not close the window")
            # A night order gets the time to end. Without one a worker that hangs holds nobody up.
            for market, order in (({"night": True}, None), ({"night": False}, {"text": "fixture"})):
                window._status |= {"market": market, "night_order": order}
                await window._shutdown_then_close()
                window._exit_warning_box.accept()
            require(waited == [8, EXIT_ANSWER_SECONDS, EXIT_ANSWER_SECONDS], f"The window waits {waited} seconds for the end")
        finally:
            window._closing = True
            window.close()
            app.processEvents()
    finally:
        await runtime.close()
        control.close()
