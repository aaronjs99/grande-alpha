"""Local acceptance: python tools/verify.py [--source-worker | --executable PATH].

Only disposable data and synthetic/fake services are used. No pytest or CI is required.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from grande_alpha.cli import build_parser
from grande_alpha.configuration.json_inputs import load_json
from grande_alpha.execution.candidate_profile import (
    candidate_template,
    save_candidate_document,
    validate_candidate,
)
from grande_alpha.execution.process_lock import ProcessLock
from grande_alpha.execution.session_runtime import BrokerSessionRuntime
from grande_alpha.execution.session_worker import SessionWorker
from grande_alpha.execution.worker_control import WorkerControlStore, WorkerPermission
from grande_alpha.execution.worker_ipc import LocalControlClient, LocalControlError, LocalControlServer
from grande_alpha.persistence.store import AuditStore
from grande_alpha.research.paper.journal import read_journal, save_journal_csv

PAPER = {"source": "demo", "initial_cash": "1000", "trade_cash": "100", "loop_demo": False,
         "news_enabled": False, "social_enabled": False, "local_ai_enabled": False, "local_ai_model": ""}


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def rejected(action, errors=(ValueError, RuntimeError)) -> None:
    try:
        action()
    except errors:
        return
    raise AssertionError("Invalid or unsafe operation was accepted")


def _check_launcher(directory: Path) -> None:
    """The launcher must hand named options to its tools; stubs replace the real build and install."""
    shell = shutil.which("powershell") or shutil.which("pwsh")
    if shell is None:
        print("SKIP launcher options: PowerShell is not installed here", flush=True)
        return
    root, windows = Path(__file__).resolve().parents[1], directory / "scripts" / "windows"
    windows.mkdir(parents=True)
    shutil.copy(root / "grande.ps1", directory)
    shutil.copy(root / "scripts/windows/runtime.ps1", windows)
    (windows / "build.ps1").write_text("param([string]$PythonExecutable, [switch]$PreparedEnvironment)\n"
                                       'Write-Host "$PythonExecutable|$PreparedEnvironment"\nexit 0\n', encoding="ascii")
    (windows / "install.ps1").write_text('param([switch]$Packaged)\nWrite-Host "$Packaged"\nexit 0\n', encoding="ascii")

    def launch(*arguments):
        result = subprocess.run([shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(directory / "grande.ps1"),
                                 *arguments], capture_output=True, text=True, timeout=60)
        return result.returncode, result.stdout.strip()

    python = str(directory / "a folder" / "python.exe")
    require(launch("build", "-PythonExecutable", python, "-PreparedEnvironment") == (0, f"{python}|True"),
            "The launcher did not pass its named build options on")
    require(launch("build") == (0, "|False") and launch("install", "-Packaged") == (0, "True"),
            "The launcher changed the default build or install options")
    require(all(launch("build", *wrong)[0] != 0 for wrong in (
                ("-Unknown",), ("-PythonExecutable",), ("-PythonExecutable", "-PreparedEnvironment"), (python,))),
            "The launcher accepted an unknown build option or a missing value")


def check_inputs(directory: Path) -> None:
    _check_launcher(directory / "launcher")
    source = directory / "candidate.json"
    draft = candidate_template()
    save_candidate_document(source, draft)
    original = source.read_bytes()
    rejected(lambda: validate_candidate(draft))
    rejected(lambda: save_candidate_document(source, draft, source_path=source, overwrite=True))
    edited = json.loads(original)
    edited["scope"]["max_order_usd"] = 10
    save_candidate_document(directory / "edited.json", edited, source_path=source)
    require(source.read_bytes() == original, "Editing a copy changed the source")
    for text in ('{"scope":1,"scope":2}', '{"amount":NaN}'):
        invalid = directory / "invalid.json"
        invalid.write_text(text, encoding="utf-8")
        rejected(lambda path=invalid: load_json(path, max_bytes=65_536))
    from grande_alpha.data.dataset_manifest import load_manifest
    from grande_alpha.interfaces.cli.runtime_trace_commands import _load_json_object

    manifest = directory / "manifest.json"
    for load in (load_manifest, lambda path: _load_json_object(path, "manifest"),
                 lambda path: load_json(path, max_bytes=65_536)):
        # PowerShell 5.1 redirection writes UTF-16; Windows editors may add a UTF-8 mark.
        for encoding in ("utf-8", "utf-8-sig", "utf-16"):
            manifest.write_text('{"provider": "Fixture"}', encoding=encoding)
            require(load(manifest) == {"provider": "Fixture"}, f"A {encoding} JSON file was misread")
        for text in ('{"permitted":false,"permitted":true}', '{"rows":NaN}'):
            manifest.write_text(text, encoding="utf-8")
            rejected(lambda load=load: load(manifest))


def check_records(directory: Path) -> None:
    import sqlite3

    missing = directory / "missing" / "records.db"
    require(AuditStore.read_existing(missing) is None and not missing.parent.exists(), "Reading missing records created files")
    path = directory / "records.db"
    writer = AuditStore(path)
    writer.receipt("acceptance", "Disposable record")
    writer.close()
    original = path.read_bytes()
    reader = AuditStore.read_existing(path)
    try:
        rejected(lambda: reader.receipt("acceptance", "Must not persist"), (sqlite3.OperationalError,))
    finally:
        reader.close()
    require(path.read_bytes() == original, "Read-only inspection changed records")

    # A started worker creates only its control table; that is an empty journal, not a damaged one.
    started = directory / "started.db"
    WorkerControlStore(started).close()
    original = started.read_bytes()
    require(AuditStore.read_existing(started) is None, "A started worker made empty records unreadable")
    require(started.read_bytes() == original, "Reading a control-only database changed it")
    with sqlite3.connect(started) as unknown:
        unknown.execute("CREATE TABLE receipts (unexpected TEXT)")
    unknown.close()
    rejected(lambda: AuditStore.read_existing(started))

    from grande_alpha.interfaces.cli.config_cli import command_config_show

    absent = directory / "absent.json"
    rejected(lambda: command_config_show(SimpleNamespace(path=absent, json=True, width=None)))
    require(not absent.exists(), "Inspecting a missing configuration created it")

    from grande_alpha.configuration.config import AppConfig, config_document, load_config, upgrade_config

    # Older files carry broker flags that never did anything: they still load, unchanged on disk.
    saved, retired = directory / "config.json", {"broker_connection_enabled": False, "live_trading_enabled": True}
    current = config_document(AppConfig())
    saved.write_text(json.dumps({**current, "broker": retired}), encoding="utf-8")
    original = saved.read_bytes()
    require("broker" not in current and config_document(load_config(saved)) == current, "A retired setting is still in use")
    require(upgrade_config(saved) is None and saved.read_bytes() == original, "Reading older settings rewrote them")
    for damaged in ({"live_trading_enabled": "yes"}, {"other": True}, []):
        saved.write_text(json.dumps({**current, "broker": damaged}), encoding="utf-8")
        rejected(lambda: load_config(saved))
    saved.write_text(json.dumps({"cadence_version": 6, "poll_seconds": 2.0, **retired}), encoding="utf-8")
    original = saved.read_bytes()
    require(upgrade_config(saved).read_bytes() == original and load_config(saved).data.poll_seconds == 2
            and "broker" not in load_json(saved, max_bytes=65_536), "An old flat configuration did not upgrade")


def check_stop(directory: Path) -> None:
    path = directory / "control.db"
    control = WorkerControlStore(path)
    try:
        rejected(lambda: control.start("unreviewed"))
        fields = {"account": "fixture", "scope_digest": "fixture-scope", "candidate_path": "fixture.json",
                  "authorization_path": "fixture-permit.json", "earnings_database": "fixture.db"}
        # Six samples must fit in the 30-minute history warm-up.
        rejected(lambda: control.review(**fields, poll_seconds=361))
        reviewed = control.review(**fields, poll_seconds=5)
        running = control.start(reviewed.scope_digest, expected_generation=reviewed.generation)
        permit = WorkerPermission(control, running.generation, lambda _scope: True)
        require(permit(reviewed.scope_digest), "Reviewed fixture did not start")
        control.stop()
        rejected(lambda: permit(reviewed.scope_digest))
        rejected(lambda: control.start(reviewed.scope_digest, expected_generation=reviewed.generation))
    finally:
        control.close()
    reopened = WorkerControlStore(path)
    try:
        require(not reopened.current().running, "Restart restored stopped trading intent")
    finally:
        reopened.close()


async def check_broker(directory: Path) -> None:
    from grande_alpha.broker.robinhood_mcp import RobinhoodMCPBroker
    from grande_alpha.execution.standing import REQUIRED_TOOL_ARGUMENTS, ROBINHOOD_URL, validate_contract

    tools = [{"name": name, "inputSchema": {"type": "object", **({"properties": {
        argument: {"type": ["null", "array"] if argument == "symbols" else "string"}
        for argument in arguments}} if arguments else {})}} for name, arguments in REQUIRED_TOOL_ARGUMENTS.items()]
    snapshot = {"server_url": ROBINHOOD_URL, "tools": tools}
    validate_contract(SimpleNamespace(tool_contract_snapshot=lambda: snapshot))
    tools[-1]["inputSchema"]["properties"].pop("order_id")
    rejected(lambda: validate_contract(SimpleNamespace(tool_contract_snapshot=lambda: snapshot)))
    fixtures = {
        "get_accounts": {"accounts": [{"account_number": "TEST-1234", "agentic_allowed": True, "state": "active"}]},
        "get_portfolio": {"total_value": "1000", "buying_power": {"buying_power": "900"}, "cash": "900"},
        "get_equity_positions": {"positions": [{"symbol": "QQQ", "quantity": "1", "shares_available_for_sells": "1"}]},
        "get_equity_tradability": {"results": [{"symbol": "QQQ", "tradeable": True,
                                               "all_day_tradability": "tradable", "extended_hours_fractional_tradability": True}]},
    }

    async def call(name, _arguments):
        return fixtures[name]  # Unexpected operations, including orders, fail.

    adapter = RobinhoodMCPBroker(allow_interactive_auth=False)
    adapter._call = call
    require((await adapter.get_accounts())[0].masked.endswith("1234"), "Account decoding failed")
    (await adapter.get_portfolio("TEST-1234")).validate()
    require((await adapter.get_positions("TEST-1234"))[0].symbol == "QQQ", "Position decoding failed")
    require("QQQ" in await adapter.get_tradability("TEST-1234", ["QQQ"]), "Tradability decoding failed")

    # A provider's exception can contain credentials or account data. It must not
    # enter snapshots, diagnostics, or the research context sent to AI clients.
    from dataclasses import asdict

    from grande_alpha.research.agent_models import AgentSettings
    from grande_alpha.research.agent_runtime import AgentRuntime

    async def unavailable(*_args):
        raise RuntimeError("PRIVATE_TOKEN account=PRIVATE_ACCOUNT")

    async def empty(*_args):
        return []

    agent = AgentRuntime(equity_quotes=unavailable, crypto_pairs=empty, crypto_quotes=unavailable,
                         equity_scan=empty, connected=lambda: True,
                         log=lambda *_args, **_kwargs: None)
    try:
        await agent.cycle()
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
                             discover_equities=empty, disconnect=empty)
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
    from urllib.parse import parse_qs, urlparse

    from grande_alpha.broker import oauth, robinhood_transport
    from grande_alpha.broker.base import BrokerError, BrokerReadUnavailable, LocalBrokerError
    from grande_alpha.broker.robinhood_mcp import RobinhoodMCPBroker
    from grande_alpha.execution.read_retry import is_transient_read_error, read_with_backoff
    from grande_alpha.execution.standing import REQUIRED_TOOL_ARGUMENTS

    logging.getLogger("mcp").setLevel(logging.CRITICAL)  # Its sign-in tracebacks are expected here.
    vault: dict[tuple[str, str], str] = {}

    def save(service, username, value):
        require(len(value.encode("utf-16-le")) <= 2560, "Credential exceeds the Windows vault limit")
        vault[service, username] = value

    grants, calls = [], []
    accepted, lifetime, slow = "", 1, threading.Event()
    refreshable, refresh_status, refresh_delay, rotating = "REFRESH", 200, 0.0, False
    # The next tool call is lost in this way; an outage answers everything so; opened counts new connections.
    fault, outage, open_delay, extra_tools, opened, released = None, 0, 0.0, (), [], threading.Event()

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
                                    for name in (*REQUIRED_TOOL_ARGUMENTS, *extra_tools)]}
            else:
                calls.append(message["params"]["name"])
                lost, fault = fault, None
                if lost == "hang":
                    released.wait(20)
                if isinstance(lost, dict):
                    return self.reply({"jsonrpc": "2.0", "id": message["id"], "result": lost})
                if lost in {"hang", "drop"}:
                    self.close_connection = True
                    return self.connection.close()
                if lost is not None:
                    return self.reply({}, lost)
                if slow.is_set():
                    slow.clear()
                    time.sleep(.6)
                result = {"content": [], "structuredContent": {"accounts": []}}
            return self.reply({"jsonrpc": "2.0", "id": message["id"], "result": result})

        def log_message(self, *_args):
            return

    browser, port_held = [], []
    callback = SimpleNamespace(start=lambda: port_held.append(True), stop=port_held.clear, wait=lambda _timeout: (
        "CODE", parse_qs(urlparse(browser[-1]).query)["state"][0]))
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
              patch.object(robinhood_transport, "OAuthCallbackServer", lambda: callback),
              patch.object(robinhood_transport.webbrowser, "open", lambda url, _new: browser.append(url)),
              patch.object(robinhood_transport, "DEFAULT_TOOL_TIMEOUT_SECONDS", .3),
              patch.dict(robinhood_transport.TOOL_TIMEOUT_SECONDS, {"place_equity_order": .3})):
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
                        require(not broker.connected, f"{tool} after {case} returned with its connection open")
                    else:
                        raise AssertionError(f"{tool} after {case} was sent")
                    require(case == "cancel" or "outcome is unknown" in message, f"{tool} after {case}: {message}")
                if refresh_delay:
                    await asyncio.sleep(.6)  # Outlive the refresh that the order was waiting for.
                require(not calls, f"{tool} was sent after {case}")
                require(len(browser) == prompts and not broker.connected,
                        f"{tool} after {case} asked for a sign-in or left the connection open")
                refresh_status, refresh_delay = 200, 0.0
                await broker.connect()  # An explicit Connect may sign in again, at the first attempt.

            # A lost read or review reopens the connection and is asked again. A cancellation or a
            # placement is never repeated, and after a placement only Connect opens the connection.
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
                for tool in ("get_equity_quotes", "review_equity_order"):
                    error = await failure(lambda broker=broker, tool=tool: broker._call(tool, {}), lost)
                    require(error is None and calls == [tool] * 2, f"{tool} lost by {lost} did not recover: {error}")
                for tool in ("cancel_equity_order", "place_equity_order"):
                    fault = lost
                    calls.clear()
                    try:
                        await broker._call(tool, {})
                    except LocalBrokerError as error:
                        require("outcome is unknown" in str(error), f"{tool} lost by {lost}: {error}")
                    before = len(opened)
                    error = await failure(lambda broker=broker: broker._call("place_equity_order", {}))
                    require(error is not None and not calls and len(opened) == before,
                            f"A placement used a connection lost by {lost}: {error}")
                    error = await failure(broker.get_accounts)
                    require(calls == (["get_accounts"] if "cancel" in tool else []), f"{tool} was sent again")
                    require(broker.connected is (error is None) is ("cancel" in tool)
                            and len(opened) - before == int("cancel" in tool),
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
            busy = {"isError": True, "content": [{"type": "text", "text": "PRIVATE 503 timed out"}]}
            error = await failure(broker.get_accounts, busy)
            require(error is None and len(calls) == 2, f"A busy answer to a read was final: {error}")
            for lost, tool in ((busy, "cancel_equity_order"), (busy, "place_equity_order"),
                               ({"content": 0}, "cancel_equity_order"), ({"content": 0}, "get_accounts")):
                error = await failure(lambda tool=tool, broker=broker: broker._call(tool, {}), lost)
                require(error is not None and not is_transient_read_error(error) and calls == [tool],
                        f"{tool} was repeated after {lost}: {error}")
                require(lost is busy or ("outcome is unknown" in str(error)) is (tool != "get_accounts"),
                        f"An invalid answer to {tool} was described wrongly: {error}")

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

            # Nothing reopens after Stop or a disconnect, not even a connection that is reopening.
            for case in ("stop, lost later", "stop, lost before", "stop, reopening", "disconnect, reopening"):
                broker = await connected(interactive=True)
                runtime = BrokerSessionRuntime(directory, control=control, broker_factory=local_broker,
                                               contract_validator=lambda _broker: None)
                runtime.broker = broker
                runtime.run = lambda _state, *, recover, broker=broker: read_with_backoff(broker.get_accounts)
                worker = SessionWorker(control, runtime)
                fault, outage = "hang" if case == "stop, lost later" else "drop", 503 if case == "stop, lost before" else 0
                open_delay = .5 if "reopening" in case else 0.0
                worker._launch(control.start("fixture", expected_generation=control.current().generation), recover=False)
                await asyncio.sleep(.1 if case == "stop, lost later" else .4)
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

            # Another process may have rotated the shared refresh token.
            broker = await connected()
            broker.storage._set("tokens", json.dumps({"access_token": accepted, "refresh_token": "ROTATED"}))
            refreshable, broker.storage.oauth_context.token_expiry_time = "ROTATED", 1.0
            require(await broker.get_accounts() == [] and broker.connected, "A rotated refresh token was not adopted")

            # Two processes refresh at the same instant, and each refresh replaces the shared token.
            pair, rotating, refresh_delay = [await connected(), local_broker(False)], True, .08
            brokers.append(pair[1])
            await pair[1].connect()
            for each in pair:
                each.storage.oauth_context.token_expiry_time = 1.0
            prompts, before = len(browser), grants.count("refresh_token")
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

            await brokers[-1].disconnect()
            require(brokers[-1].storage.clear() is True and not vault, "Forgetting the sign-in left stored credentials")
            require(brokers[-1].storage.clear() is False, "Forgetting nothing was reported as a removal")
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
    from grande_alpha.execution import worker_process
    from grande_alpha.execution.equity_ledger import ExecutionLeaseBusy
    from grande_alpha.execution.session_runtime import mixed_candidate_digest
    from grande_alpha.interfaces.cli import broker_cli, worker_cli

    draft = candidate_template()
    draft["scope"].update(
        account_number="FIXTURE-ACCOUNT", allowed_symbols=["QQQ"], starts_at="2026-01-05T09:30:00-05:00",
        max_order_usd=10, max_exposure_usd=100, max_daily_notional_usd=100, max_daily_loss_usd=5,
        max_orders=5, max_orders_per_minute=1, max_quote_age_seconds=5, max_spread_bps=10,
    )
    draft["earnings_thresholds"] = dict.fromkeys(draft["earnings_thresholds"], 1)
    candidate = save_candidate_document(directory / "candidate.json", draft)
    scope, policy, thresholds = validate_candidate(draft)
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

        digest = mixed_candidate_digest(scope, policy, thresholds)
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
        review("another-scope")
        require("changed" in await request("authorize", {"phrase": "AUTHORIZE another-scope"}),
                "An unrevoked approval was replaced for another scope")
        review(digest)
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
        review(digest)
        control.start(digest)
    finally:
        logging.getLogger().removeHandler(handler)
        handler.close()
        control.close()

    # Connecting must refuse saved live intent; only a typed resume may recover it.
    launches = []
    reply = {"scope_digest": digest, "running": True}

    def launch(_target, *, recover_existing=True, **_kwargs):
        launches.append(recover_existing)
        return SimpleNamespace(request=lambda *_args, **_kwargs: reply)

    parser = build_parser()
    with (patch.object(worker_cli, "data_dir", lambda: directory), patch.object(worker_cli, "launch_worker", launch),
          patch.object(broker_cli, "data_dir", lambda: directory), patch("builtins.print"),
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
        try:
            run("session", "resolve-order")
        except RuntimeError as error:
            require("session connect first" in str(error), f"Resolving without a worker was not explained: {error}")
        cleared = []
        with (patch("grande_alpha.broker.oauth.CredentialTokenStorage.clear", lambda _self: bool(cleared.append(1))),
              patch("builtins.print") as shown):
            with ProcessLock(directory / "app.lock"):
                rejected(lambda: run("broker", "forget"))
            require(not cleared and run("broker", "forget") == 0 and cleared, "Broker forget ignored the worker lock")
            require(json.loads(shown.call_args.args[0])["stored_sign_in_removed"] is False,
                    "Broker forget claimed to remove a sign-in that was not stored")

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
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from grande_alpha.ui.session_window import SessionWindow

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

        window = SessionWindow(directory, auto_probe=False, launcher=unavailable)
        window.status_timer.stop()
        window._worker_seen = True
        requests, closed = [], []

        async def shutdown(operation, _payload, **_options):
            requests.append(operation)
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
        finally:
            window._closing = True
            window.close()
            app.processEvents()
    finally:
        await runtime.close()
        control.close()


@patch("grande_alpha.research.alpaca_history.utc_now", new=lambda: datetime(2026, 11, 4, tzinfo=UTC))
async def check_history(directory: Path) -> None:
    import httpx

    from grande_alpha.research.alpaca_history import AlpacaHistoricalDataProvider

    calls = []
    stamps = [f"2026-11-02T14:{30 + index:02d}:00Z" for index in range(30)]
    rows = [{"t": stamp, "o": 100, "h": 101, "l": 99, "c": 100, "v": 500, "n": 10} for stamp in stamps]

    def response(request):
        calls.append(request)
        require(request.url.host == "data.alpaca.markets", "History sent credentials to another host")
        require(request.url.params["adjustment"] == "split", "History would show a stock split as a price move")
        require(request.url.params["feed"] == "sip" and request.url.params["limit"] == "2000",
                "History did not request bounded consolidated data")
        require(request.headers["APCA-API-KEY-ID"] == "fixture", "History credentials were not supplied")
        if "page_token" not in request.url.params:
            return httpx.Response(200, json={"bars": {"QQQ": rows}, "next_page_token": "second"})
        return httpx.Response(200, json={"bars": {"TQQQ": rows, "SQQQ": rows}, "next_page_token": None})

    provider = AlpacaHistoricalDataProvider(credentials=("fixture", "PRIVATE_SECRET"), cache_dir=directory,
                                          transport=httpx.MockTransport(response))
    bundle = await provider.fetch(60, "1m")
    require(len(calls) == 2 and len(bundle.frames) == 30, "History lost symbols across pagination")
    require(bundle.provenance.provider == "Alpaca" and not bundle.provenance.evidence_eligible,
            "History invented data rights or source identity")
    require("PRIVATE_SECRET" not in provider.cache_path.read_text(), "History cache contains credentials")
    cached = await provider.fetch(60, "1m")
    require(cached.dataset_hash == bundle.dataset_hash and len(calls) == 2, "Saved history was downloaded again")
    original = provider.cache_path.read_bytes()

    def denied(_request):
        return httpx.Response(403, text="PRIVATE_SECRET provider account details")

    failed = AlpacaHistoricalDataProvider(credentials=("fixture", "PRIVATE_SECRET"), cache_dir=directory,
                                        transport=httpx.MockTransport(denied))
    try:
        await failed.fetch(60, "1m", use_cache=False)
    except RuntimeError as error:
        require("PRIVATE_SECRET" not in str(error) and "403" in str(error), "History exposed a provider error")
    else:
        raise AssertionError("Denied history download was accepted")
    require(provider.cache_path.read_bytes() == original, "Failed refresh changed saved history")

    def repeated(_request):
        return httpx.Response(200, json={"bars": {}, "next_page_token": "stuck"})

    failed = AlpacaHistoricalDataProvider(credentials=("fixture", "PRIVATE_SECRET"), cache_dir=directory,
                                        transport=httpx.MockTransport(repeated))
    try:
        await failed.fetch(60, "1m", use_cache=False)
    except RuntimeError:
        pass
    else:
        raise AssertionError("History accepted a looping pagination token")
    require(provider.cache_path.read_bytes() == original, "Incomplete download changed saved history")
    from grande_alpha.research.historical_storage import save_bundle

    with patch("grande_alpha.research.historical_storage.os.replace", side_effect=OSError("Fixture disk failure")):
        rejected(lambda: save_bundle(bundle, provider.cache_path), (OSError,))
    require(provider.cache_path.read_bytes() == original, "Interrupted history save destroyed the previous cache")
    from threading import Event

    cancelled = Event()
    with patch("grande_alpha.research.historical_storage.os.fsync", side_effect=lambda _fd: cancelled.set()):
        rejected(lambda: save_bundle(bundle, provider.cache_path, cancelled=cancelled), (InterruptedError,))
    require(provider.cache_path.read_bytes() == original, "Cancelled history save published a new cache")
    from grande_alpha.interfaces.cli.research_commands import _bundle_from_args

    config = SimpleNamespace(lookback_days=60, market_hours="regular_hours")
    permission = SimpleNamespace(data=SimpleNamespace(remote_market_data_enabled=False))
    args = SimpleNamespace(source="alpaca", interval="1m", allow_market_data=False)
    with patch("grande_alpha.interfaces.cli.research_commands.load_config", return_value=permission):
        try:
            await _bundle_from_args(args, config)
        except RuntimeError:
            pass
        else:
            raise AssertionError("CLI history ignored missing per-download permission")
        args.allow_market_data = True
        with patch("grande_alpha.research.alpaca_history.AlpacaHistoricalDataProvider", return_value=provider):
            require((await _bundle_from_args(args, config)).dataset_hash == bundle.dataset_hash,
                    "CLI Alpaca source did not return the selected history")
        remote = SimpleNamespace(source="remote", interval="5m", allow_market_data=False, acknowledge_community_data=True)
        fetched = []

        async def fetch(_provider, *_args, **_options):
            fetched.append(True)
            return bundle

        with patch("grande_alpha.interfaces.cli.research_commands.HistoricalDataProvider.fetch", new=fetch):
            for allowed, acknowledged in ((False, True), (True, False)):
                remote.allow_market_data, remote.acknowledge_community_data = allowed, acknowledged
                try:
                    await _bundle_from_args(remote, config)
                except RuntimeError as error:
                    require(("--acknowledge-community-data" if allowed else "--allow-market-data") in str(error),
                            "Community history refusal did not name the missing option")
                else:
                    raise AssertionError("Community history ignored a missing permission")
            require(not fetched, "Refused community history was requested")
            remote.acknowledge_community_data = True
            require(await _bundle_from_args(remote, config) is bundle and fetched == [True],
                    "Community history stayed unreachable with both options")
    require(permission.data.remote_market_data_enabled is False, "History enabled global network permissions")


def check_journal(directory: Path, paper: dict) -> dict:
    path = directory / "agent-paper.db"
    journal = read_journal(path, session_id=paper["session_id"], limit=2)
    require(journal["fill_count"] == 4 and len(journal["fills"]) == 2, "Saved fill pagination failed")
    older = read_journal(path, session_id=paper["session_id"], before=journal["next_before"], limit=2)
    require(len(older["fills"]) == 2 and older["next_before"] is None, "Older fills are missing")
    require(journal["session"]["equity"] == paper["equity"], "Saved equity differs from the desk")
    target = directory / "fills.csv"
    save_journal_csv(journal, target)
    with target.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    require(len(rows) == 2, "Export included fills outside the loaded page")
    for row, fill in zip(rows, journal["fills"], strict=True):
        require(all(row[key] == fill[key] for key in ("quantity", "price", "realized_pnl")), "CSV rounded saved decimals")
    original = target.read_bytes()
    rejected(lambda: save_journal_csv(journal, target))
    rejected(lambda: save_journal_csv(journal, path, overwrite=True))
    with patch("grande_alpha.configuration.atomic_files.os.replace", side_effect=OSError("Interrupted export")):
        rejected(lambda: save_journal_csv(journal, target, overwrite=True), (OSError,))
    require(target.read_bytes() == original, "Interrupted export destroyed the prior file")
    return read_journal(path, session_id=paper["session_id"])


def _check_themes(window, failure: str) -> None:
    """Switch to dark and back; the banner, setup rows and activity log must stay readable."""
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QApplication

    saved = {}
    window._show_setup("paper")
    window.setup_dialog.resize(370, 660)
    with patch("grande_alpha.ui.session_window.appearance_settings", return_value=SimpleNamespace(setValue=saved.__setitem__)):
        for theme, warning, card in (("dark", "#2b2315", "#14212c"), ("light", "#fff5de", "#ffffff")):
            window._toggle_theme()
            require(saved == {"theme": theme}, "The chosen theme was not saved")
            banner = window.banner.grab().toImage()
            require(banner.pixelColor(5, banner.height() // 2) == QColor(warning), f"{theme} error banner lost its warning colour")
            row = window.paper_loop_demo.parentWidget()
            corner = row.mapTo(window.setup_dialog, QPoint(row.width() - 2, 1))
            require(window.setup_dialog.grab().toImage().pixelColor(corner) == QColor(card), f"{theme} setup checkbox sits on its own strip")
    window._show_setup("details")
    QApplication.processEvents()
    require(" ".join(window.activity.toPlainText().split()).find(failure.strip()) > 0
            and window.activity.horizontalScrollBar().maximum() == 0, "A long activity line cannot be read in a narrow window")
    window.setup_dialog.hide()


async def check_paper(directory: Path) -> None:
    from PySide6.QtWidgets import QApplication

    from grande_alpha.ui.paper_journal import PaperJournalDialog
    from grande_alpha.ui.session_window import SessionWindow

    app = QApplication.instance() or QApplication([])
    control = WorkerControlStore(directory / "grande_alpha.db")

    def no_external(*_args, **_kwargs):
        raise AssertionError("Paper acceptance attempted another worker or broker connection")

    runtime = BrokerSessionRuntime(directory, control=control, broker_factory=no_external)
    worker = SessionWorker(control, runtime)
    server = LocalControlServer(directory, worker.handle)
    # The fixture server is owned here; a failed probe must not spawn another worker.
    window = SessionWindow(directory, auto_probe=False, launcher=no_external)
    window.status_timer.stop()
    with patch("grande_alpha.execution.worker_ipc._token", return_value="d" * 64), \
         patch("grande_alpha.research.agent_runtime.DEMO_INTERVAL_SECONDS", .005):
        try:
            await server.start()
            window._client = LocalControlClient(directory)
            await window._refresh_status(show_errors=False)
            failure = "Fixture failure from an earlier attempt that is too long for one narrow line. " * 3
            window._show_error(failure)
            _check_themes(window, failure)
            await window._start_paper()
            require(window.banner.isHidden() and not window.banner.text(), "A new paper start kept an old error on screen")
            await asyncio.wait_for(runtime.research.agent._task, timeout=8)
            await window._refresh_status(show_errors=False)
            paper = window._status["research"]["paper"]
            require(paper["fill_count"] == 4 and paper["closed_trades"] == 2, "Demo did not complete its four-fill cycle")
            require(len(window.desk.curve.getData()[0]) > 1, "Paper equity chart did not update")
            require(not runtime.connected and not control.current().running, "Paper granted broker authority")
            failed = {**window._status["research"], "phase": "Error", "error": "Could not save session results. Check disk space."}
            window._render_research_status(failed)
            require("error" in window.status_notice.text().lower() and "disk space" in window.research_status.text(),
                    "Paper save failure looked like normal completion")
            window._render_research_status({**failed, "phase": "Disconnected", "error": ""})
            require("disconnected" in window.status_notice.text().lower(), "Disconnected paper looked successfully saved")
            from grande_alpha.ui.strategy_comparison import StrategyComparisonDialog

            with patch("grande_alpha.ui.strategy_comparison.Path.glob", side_effect=PermissionError("Fixture cache unavailable")):
                comparison = StrategyComparisonDialog(window)
            require(comparison.path is None and comparison.choose.isEnabled(), "Unavailable cache blocked manual history choice")
            comparison._open_download()
            download = comparison._download_dialog
            require(download.interval.currentData() == "5m" and download.days.value() == 60,
                    "History download did not default to a bounded window")
            require(not download.download_button.isEnabled() and not download.allow_download.isChecked(),
                    "Opening history setup silently allowed a network request")
            require(download.secret.echoMode().name == "Password", "History setup exposed its secret field")
            import httpx

            from grande_alpha.domain.policy import EASTERN
            from grande_alpha.research.alpaca_history import AlpacaHistoricalDataProvider, history_window

            day = history_window(60)[1].astimezone(EASTERN).date()
            stamp = datetime(day.year, day.month, day.day, 9, 30, tzinfo=EASTERN)
            rows = [{"t": stamp.isoformat(), "o": 100, "h": 101, "l": 99, "c": 100, "v": 500}]
            transport = httpx.MockTransport(lambda _request: httpx.Response(
                200, json={"bars": {symbol: rows for symbol in ("QQQ", "TQQQ", "SQQQ")}, "next_page_token": None}))

            def provider(**kwargs):
                return AlpacaHistoricalDataProvider(transport=transport, **kwargs)

            download.key.setText("fixture")
            download.secret.setText("PRIVATE_SECRET")
            download.remember.setChecked(False)
            download.allow_download.setChecked(True)
            with patch("grande_alpha.ui.history_download.AlpacaHistoricalDataProvider", side_effect=provider):
                download.download_button.click()
                await download._task
            require(comparison.path is not None and comparison.path.is_file() and comparison.run_button.isEnabled(),
                    "Downloaded history did not reach Compare")
            require(not download.key.text() and not download.secret.text(), "Completed download retained typed keys")
            comparing = asyncio.Event()

            async def compare(_function):
                comparing.set()
                await asyncio.Event().wait()

            with patch("grande_alpha.ui.strategy_comparison.asyncio.to_thread", new=compare):
                comparison.start()
                await comparing.wait()
                comparison.reject()
                require("cancelled" in comparison.status.text().lower(), "Closed comparison still looked active")
                comparison._task.cancel()
                await asyncio.gather(comparison._task, return_exceptions=True)
            journal = check_journal(directory, paper)
            dialog = PaperJournalDialog(window)
            dialog._render(journal)
            dialog._set_busy(False)
            require(dialog.table.rowCount() == 4 and dialog.export_button.isEnabled(), "Saved journal did not render")
            require(dialog.table.horizontalHeaderItem(1).text() == "Demo time", "Demo time label regressed")
            dialog.reject()
            window.paper_loop_demo.setChecked(True)
            await window._start_paper()
            await asyncio.sleep(.025)
            await window._stop()
            require(not runtime.research.agent.snapshot.running and not control.current().running, "STOP left paper running")
        finally:
            await server.close()
            await worker.close()
            control.close()
            window._closing = True
            window.close()
            app.processEvents()


async def check_trades(directory: Path) -> None:
    import contextlib
    import io

    from PySide6.QtWidgets import QApplication

    from grande_alpha.cli import main as cli
    from grande_alpha.data.robinhood_activity import read_activity
    from grande_alpha.research.trade_history import match_fifo, save_closed_lots
    from grande_alpha.ui.session_window import SessionWindow

    header = "Activity Date,Process Date,Settle Date,Instrument,Description,Trans Code,Quantity,Price,Amount\n"

    def row(day, symbol, code, quantity, price="", amount=""):
        return f'{day},{day},{day},{symbol},"{symbol}\nCUSIP: 0",{code},{quantity},"{price}","{amount}"\n'

    def export(name, *oldest_first):  # real exports are newest first and end with a disclaimer row
        path = directory / name
        path.write_text(header + "".join(oldest_first[::-1]) + '\n"","","","","","","","","","Disclaimer"\n',
                        encoding="utf-8-sig")
        return path

    path = export(
        "activity.csv",
        # A 10:1 split keeps its cost; a sale uses the net amount, not quantity times price.
        row("6/3/2024", "NVDA", "Buy", "10", "$1,000.00", "($10,000.00)"),
        row("6/10/2024", "NVDA", "SPL", "90"),
        row("6/12/2024", "NVDA", "Sell", "100", "$120.00", "$12,000.00"),
        row("7/1/2024", "FEE", "Buy", "10", "$9.00", "($90.00)"),
        row("7/2/2024", "FEE", "Sell", "10", "$10.00", "$99.90"),
        # Identical fills around a dearer one must stay in order: 10 + 20 is sold first.
        row("7/1/2024", "SAME", "Buy", "1", "$10.00", "($10.00)"),
        row("7/1/2024", "SAME", "Buy", "1", "$20.00", "($20.00)"),
        row("7/1/2024", "SAME", "Buy", "1", "$10.00", "($10.00)"),
        row("7/2/2024", "SAME", "Sell", "2", "$20.00", "$40.00"),
        # Split rows are rounded to four decimals while shares keep six.
        row("7/1/2024", "PART", "Buy", "12.345678", "$1.00", "($12.35)"),
        row("7/2/2024", "PART", "SPR", "12.3457S"),
        row("7/2/2024", "PART", "SPR", "1.2346"),
        row("7/3/2024", "PART", "Sell", "1.234567", "$10.00", "$12.35"),
        # Selling 8 of 3 recorded shares proves the earlier sale also used unrecorded shares.
        row("8/1/2024", "OLD", "Buy", "5", "$10.00", "($50.00)"),
        row("8/2/2024", "OLD", "Sell", "2", "$20.00", "$40.00"),
        row("8/5/2024", "OLD", "Sell", "8", "$20.00", "$160.00"),
        row("9/2/2024", "OLD", "Buy", "1", "$10.00", "($10.00)"),
        row("9/3/2024", "OLD", "Sell", "1", "$12.00", "$12.00"),
        row("8/1/2024", "MOVED", "ACATI", "5"),
        row("8/2/2024", "MOVED", "Sell", "5", "$20.00", "$100.00"),
        row("unknown", "DAMAGED", "Buy", "1", "$5.00", "($5.00)"),
        row("8/1/2024", "DAMAGED", "Buy", "1", "$10.00", "($10.00)"),
        row("8/2/2024", "DAMAGED", "Sell", "1", "$20.00", "$20.00"),
    )
    original, files = path.read_bytes(), sorted(directory.iterdir())
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        require(cli(["records", "trades", str(path), str(path), "--json"]) == 0, "Trade history command failed")
    report = json.loads(output.getvalue())
    results = {group["group"]: group["realized_pnl"] for group in report["groups"]}
    require(results == {"NVDA": "2000.00", "SAME": "10.00", "FEE": "9.90", "OLD": "2.00", "PART": "0.00"},
            f"Realized results are wrong: {results}")
    require(report["totals"]["realized_pnl"] == "2021.90" and report["duplicate_rows"] == 23,
            "Overlapping exports changed the results")
    excluded = {symbol: entry["sale_days"] for symbol, entry in report["excluded"]["symbols"].items()}
    require(excluded == {"OLD": 2, "MOVED": 1, "DAMAGED": 1} and not report["complete"],
            f"Sales with an unknown cost were not excluded: {excluded}")
    require(report["open"] == [{"symbol": "SAME", "quantity": "1", "cost": "10.00"}],
            f"Remaining shares are wrong: {report['open']}")
    require(report["assumed_flat"] == ["OLD"] and len(report["problems"]) == 1, "Uncertain history was not disclosed")
    require(path.read_bytes() == original and sorted(directory.iterdir()) == files,
            "Reading trade history changed or created files")

    history = match_fifo(read_activity([path]))
    target = directory / "lots.csv"
    require(save_closed_lots(history, target) == 6, "Closed lots are missing from the export")
    saved, files = target.read_bytes(), sorted(directory.iterdir())
    rejected(lambda: save_closed_lots(history, target), (FileExistsError,))
    require(target.read_bytes() == saved and sorted(directory.iterdir()) == files, "Closed-lot export replaced or left a file")
    wrong, unclosed = directory / "wrong.csv", directory / "unclosed.csv"
    wrong.write_text("Date,Symbol\n1,2\n", encoding="utf-8")
    unclosed.write_text(header + '1/2/2024,"' + row("1/1/2024", "SPY", "Buy", "1", "$1.00", "($1.00)"), encoding="utf-8")
    for damaged in (wrong, unclosed):
        rejected(lambda path=damaged: read_activity([path]))

    def trades(*arguments, code=0):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
            require(cli(["records", "trades", *map(str, arguments)]) == code, "Trade history exit code is wrong")
        return output.getvalue()

    # A row whose text or number format changed between exports is still the same fill.
    first = export("first.csv", row("3/1/2024", "ACME", "Buy", "10", "$100.00", "($1,000.00)"),
                   row("3/4/2024", "ACME", "Sell", "10", "$110.00", "$1,100.00"))
    text, second = first.read_text(encoding="utf-8-sig"), directory / "second.csv"
    for old, new in (("\n", "\r\n"), ('"ACME\n', '"Acme Holdings\n'), ("3/1/2024", "03/01/2024"), ("1,000", "1000")):
        second.write_bytes(text.replace(old, new).encode())
        report = json.loads(trades(first, second, "--json"))
        require(report["totals"]["realized_pnl"] == "100.00" and report["duplicate_rows"] == 2 and report["complete"],
                f"A reformatted overlap changed the results: {new!r}")
    # Each file has a row the other lacks, so a repeated fill and a separate one look the same.
    second.write_text(text.replace("1,000.00", "1,000.02"), encoding="utf-8")
    # A later export repeats every earlier row in the dates they share, so a missing one is a conflict too.
    buys = [row(f"5/{day}/2024", "GONE", "Buy", "1", "$10.00", "($10.00)") for day in (1, 2, 3)]
    sale = row("5/6/2024", "GONE", "Sell", "1", "$12.00", "$12.00")
    earlier, later = export("earlier.csv", *buys[:2]), export("later.csv", buys[0], sale)
    unclear = {"ACME": (first, second), "GONE": (later, earlier)}
    require(json.loads(trades(earlier, export("whole.csv", *buys, sale), "--json"))["complete"],
            "An older export of the same dates made a full history unknown")
    buy = ("Buy", "100", "$10.00", "($1,000.00)"), ("Sell", "5", "$10.00", "$50.00")
    for symbol, *event in (("CASH", "MRGS", "10S", "", "$1,500.00"), ("BLANK", "SPL", ""), ("ZERO", "ACATI", "0"),
                           ("ADDED", "SPR", "5"), ("REMOVED", "SPR", "100S")):
        unclear[symbol] = (export(f"{symbol}.csv", row("3/1/2024", symbol, *buy[0]), row("3/2/2024", symbol, *event),
                                  row("3/3/2024", symbol, *buy[0]), row("3/4/2024", symbol, *buy[1])),)
    for symbol, paths in unclear.items():
        report = json.loads(trades(*paths, "--json"))
        require(not report["groups"] and not report["complete"] and symbol in report["excluded"]["symbols"]
                and symbol in str(report["problems"]), f"An undecidable history was reported as known: {symbol}")
    odd = export("odd.csv", row("3/1/2024", "ODD", "", "5", "", "$9.00"))
    require("code (blank) with a share quantity is not recognised" in trades(odd, "--json"),
            "An unknown code was described as a share movement")
    lots = directory / "none.csv"
    require("REMOVED" in trades(*paths, "--lots-csv", lots, code=2) and not lots.exists()
            and "+$100.00" in trades(first, "--lots-csv", target, code=2) and target.read_bytes() == saved,
            "A failed closed-lot export hid the report")

    app = QApplication.instance() or QApplication([])
    window = SessionWindow(directory, auto_probe=False)
    window.status_timer.stop()
    try:
        window._show_trade_history()
        dialog = window._trades_dialog
        require(dialog._task is None and not dialog.export_button.isEnabled(), "Opening trade history loaded a file")
        dialog.load([wrong])
        await dialog._task
        require("missing columns" in dialog.status.text() and dialog.choose_button.isEnabled(),
                "A malformed export did not leave a usable dialog")
        dialog.load([path])
        await dialog._task
        require(dialog.table.item(dialog.table.rowCount() - 1, 2).text() == "+$2,021.90"
                and "MOVED" in dialog.notes.toPlainText(), "Trade history did not show results and exclusions")
        dialog.reject()
    finally:
        window._closing = True
        window.close()
        app.processEvents()


def check_worker(executable: Path | None) -> None:
    """Exercise only synthetic operations in an isolated child worker."""
    import keyring

    from grande_alpha.execution.worker_ipc import _TOKEN_SERVICE, _channel_id
    from grande_alpha.ui.session_window import SessionWindow

    if os.name == "nt":
        from keyring.backends.Windows import WinVaultKeyring
        keyring.set_keyring(WinVaultKeyring())
    if executable is not None:
        require(executable.is_file(), "Packaged executable is missing")
    command = [str(executable)] if executable is not None else [sys.executable, "-m", "grande_alpha.app"]
    label = "packaged paper" if executable is not None else "source worker paper"
    with tempfile.TemporaryDirectory(prefix="ga-packaged-paper-") as scratch:
        directory = Path(scratch)
        channel = _channel_id(directory)
        had_credential = keyring.get_password(_TOKEN_SERVICE, channel) is not None if os.name == "nt" else False
        client = LocalControlClient(directory)
        process = None

        def request(operation, payload=None):
            require(operation in {"status", "research_paper_start", "research_paper_stop", "stop", "shutdown"},
                    "Acceptance attempted an unauthorized operation")
            return client.request(operation, payload or {}, timeout_seconds=6)

        def status():
            result = request("status")
            require(not result["connected"] and not result["running"] and result["broker_context_seen"] is False,
                    "Synthetic worker acquired broker context or trading authority")
            require(result["research"]["orders_available"] is False, "Paper exposed broker orders")
            return result

        def launch():
            nonlocal process
            process = subprocess.Popen([*command, "--worker", "--data-dir", str(directory), "--no-recovery"],
                                       creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            deadline = time.monotonic() + 20
            while True:
                require(process.poll() is None, "Worker exited during startup")
                try:
                    return status()
                except LocalControlError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(.2)

        def shutdown():
            result = request("shutdown")
            require(result["stopped"] is True and result["process_exiting"] is True, "Worker shutdown failed")
            require(result["broker_check_required"] is False and result["broker_verified"] is False,
                    "Paper shutdown reported incorrect broker state")
            require(SessionWindow._cleanup_warning(result) == "", "Paper-only exit incorrectly warned")
            process.wait(timeout=15)
            require(process.returncode == 0, "Packaged worker exited with an error")

        try:
            require(not launch()["research"]["running"], "Fresh worker automatically resumed research")
            require(request("research_paper_start", PAPER)["running"] is True, "Packaged paper did not start")
            deadline = time.monotonic() + 45
            while True:
                current = status()
                if current["research"]["phase"] == "Demo complete":
                    break
                require(current["research"]["phase"] != "Error", "Packaged demo reported an error")
                require(time.monotonic() < deadline, "Packaged demo timed out")
                time.sleep(.5)
            paper = current["research"]["paper"]
            require(paper["fill_count"] == 4 and paper["closed_trades"] == 2, "Packaged demo fills are incomplete")
            require(not paper["active"] and paper["pending_count"] == 0 and paper["position_count"] == 0,
                    "Completed demo retained virtual orders or positions")
            journal = check_journal(directory, paper)
            shutdown()
            require(not launch()["research"]["running"], "Restart automatically resumed research")
            require(read_journal(directory / "agent-paper.db", session_id=paper["session_id"])["fills"] == journal["fills"],
                    "Restart lost saved fills")
            request("research_paper_start", {**PAPER, "loop_demo": True})
            deadline = time.monotonic() + 20
            while status()["research"]["paper"]["fill_count"] < 2:
                require(time.monotonic() < deadline, "Repeating paper did not produce entries")
                time.sleep(.5)
            stopped = request("research_paper_stop")
            require(not stopped["running"] and not stopped["paper"]["active"], "Paper Stop failed")
            count = stopped["paper"]["fill_count"]
            time.sleep(1.2)
            stopped = request("stop")
            require(not stopped["research"]["running"] and stopped["research"]["paper"]["fill_count"] == count,
                    "Global Stop failed or paper continued filling")
            shutdown()
            launch()
            request("research_paper_start", {**PAPER, "loop_demo": True})
            deadline = time.monotonic() + 20
            while True:
                crash_paper = status()["research"]["paper"]
                if crash_paper["fill_count"] >= 2:
                    break
                require(time.monotonic() < deadline, "Crash fixture did not save its virtual entries")
                time.sleep(.5)
            # Terminate only this owned synthetic child, then inspect durable recovery.
            process.terminate()
            process.wait(timeout=10)
            require(not launch()["research"]["running"], "Crash recovery automatically resumed paper")
            recovered = read_journal(directory / "agent-paper.db", session_id=crash_paper["session_id"])
            require(recovered["fill_count"] >= crash_paper["fill_count"], "Crash lost committed paper fills")
            shutdown()
            print(f"PASS {label}: 4 fills, equity {paper['equity']}; journal/CSV, Stop, restart, crash, exit", flush=True)
        finally:
            if process is not None and process.poll() is None:
                try:
                    request("shutdown")
                    process.wait(timeout=10)
                except Exception:
                    process.terminate()
                    process.wait(timeout=5)
            if os.name == "nt" and not had_credential and keyring.get_password(_TOKEN_SERVICE, channel) is not None:
                keyring.delete_password(_TOKEN_SERVICE, channel)


def daily_fixture(count: int, *, first: str = "2024-06-03"):
    """Synthetic daily bars with exact 3x ETFs; each session opens at the prior close."""
    import math
    from datetime import date

    from grande_alpha.domain.market_models import Bar
    from grande_alpha.research.daily_prices import next_session, session_time
    from grande_alpha.research.historical_models import ReplayFrame

    day, frames, closes = date.fromisoformat(first), [], {"QQQ": 400.0, "TQQQ": 60.0, "SQQQ": 40.0}
    for index in range(count):
        start, bars = session_time(day).astimezone(UTC), []
        move = .01 * math.sin(index / 9) + .004 * math.sin(index * 1.7)
        for symbol, leverage in (("QQQ", 1), ("TQQQ", 3), ("SQQQ", -3)):
            opened = closes[symbol]
            closes[symbol] = closed = opened * (1 + leverage * move)
            bars.append(Bar(symbol, start, opened, max(opened, closed) * 1.001, min(opened, closed) * .999, closed, 1, 1000))
        frames.append(ReplayFrame(start, *bars))
        day = next_session(day)
    return frames


def save_history(path: Path, frames, downloaded: datetime, interval: str = "1d") -> Path:
    from grande_alpha.research.historical import dataset_hash
    from grande_alpha.research.historical_models import HistoricalBundle
    from grande_alpha.research.historical_storage import save_bundle

    save_bundle(HistoricalBundle("Synthetic fixture", downloaded, list(frames), interval, dataset_hash(frames)), path)
    return path


def run_cli(directory: Path, *arguments: str) -> tuple[int, str]:
    import contextlib
    import io

    from grande_alpha.cli import main as cli_main

    output = io.StringIO()
    with patch("grande_alpha.configuration.config.data_dir", return_value=directory), \
         contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
        code = cli_main(list(arguments))
    return code, output.getvalue()


def check_daily_research(directory: Path) -> None:
    from dataclasses import replace
    from datetime import timedelta

    import httpx
    import numpy as np

    from grande_alpha.research.daily_prices import DailyHistory, download_daily, load_daily, session_time
    from grande_alpha.research.daily_regime import (
        _features,
        _performance,
        barrier_outcomes,
        compare_daily,
        daily_state,
    )

    frames = daily_fixture(320)
    last = frames[-1].start.date()
    evening, midday = session_time(last, closing=True) + timedelta(hours=2), session_time(last) + timedelta(hours=2)
    requests = []

    def yahoo(request: httpx.Request) -> httpx.Response:
        symbol = request.url.path.rsplit("/", 1)[-1]
        requests.append(symbol)
        bars = [getattr(frame, symbol.lower()) for frame in frames]
        # Like the provider, stamp the live bar at its last trade, which differs by symbol.
        stamps = [int(bar.start.timestamp()) for bar in bars[:-1]] + [int(midday.timestamp()) + len(requests)]
        quote = {name: [getattr(bar, name) for bar in bars] for name in ("open", "high", "low", "close", "volume")}
        return httpx.Response(200, json={"chart": {"error": None, "result": [
            {"timestamp": stamps, "indicators": {"quote": [quote]}}]}})

    def download(output, handler=yahoo, now=midday):
        return asyncio.run(download_daily(output, directory / "daily", now=lambda: now,
                                          transport=httpx.MockTransport(handler)))

    with patch("grande_alpha.research.daily_prices.download_daily", side_effect=AssertionError("Unconsented request")):
        code, text = run_cli(directory, "research", "daily", "download", "--allow-market-data")
    require(code == 2 and "--acknowledge-community-data" in text, "Daily download did not require both consents")
    path, _ = download(None)
    require(requests == ["QQQ", "TQQQ", "SQQQ"], "Daily download made unexpected requests")
    require(load_daily(path, now=midday).days[-1] == frames[-2].start.date(), "A live bar entered the daily download")
    rejected(lambda: download(path), (FileExistsError,))
    require(download(directory / "evening.json", now=evening)[1].days[-1] == last,
            "Differing live timestamps lost the newest completed session")
    rejected(lambda: download(directory / "refused.json", lambda _request: httpx.Response(429)))
    require(not (directory / "refused.json").exists() and len(requests) == 6, "A refused download saved or re-requested data")

    whole = load_daily(save_history(directory / "whole.json", frames, evening), now=evening)
    partial = load_daily(save_history(directory / "partial.json", frames, midday), now=evening + timedelta(days=9))
    require(len(whole.days) == 320 and partial.days == whole.days[:-1] and partial.dropped_session == last,
            "A bar saved mid-session was later treated as final")

    def supply(rows, saved=evening) -> Path:
        """Write newest-first user rows, plus one unrelated symbol, last modified at ``saved``."""
        fields, target = ("open", "high", "low", "close"), directory / "supplied.csv"
        lines = [",".join((row.start.date().isoformat(), bar.symbol, *(repr(getattr(bar, name)) for name in fields)))
                 for row in reversed(rows) for bar in (row.qqq, row.tqqq, row.sqqq) if bar is not None]
        target.write_text("\n".join((",".join(("date", "symbol", *fields)), "2024-06-03,AAPL,1,1,1,1", *lines)), encoding="utf-8")
        os.utime(target, (saved.timestamp(), saved.timestamp()))
        return target

    supplied = load_daily(supply(frames), now=evening)
    require((supplied.days, supplied.prices) == (whole.days, whole.prices) and supplied.source_kind == "user_supplied"
            and supplied.source == "User-supplied CSV: supplied.csv", "A user price CSV changed the prices or hid its source")
    require(load_daily(supply(frames, midday), now=evening + timedelta(days=9)).dropped_session == last,
            "A CSV row saved mid-session was later treated as final")

    def broken(reason, change=lambda rows: rows, *, csv_reason: str | None = "", interval="1d", downloaded=evening):
        rows = change(list(frames))
        files = [(save_history(directory / "broken.json", rows, downloaded, interval), reason)]
        if csv_reason is not None:
            files.append((supply(rows, downloaded), csv_reason or reason))
        for target, expected in files:
            try:
                load_daily(target, now=evening)
            except ValueError as error:
                require(expected in str(error), f"Daily history was rejected for another reason: {error}")
            else:
                raise AssertionError(f"Daily history was accepted: {target.suffix} {reason}")

    def reprice(index, **values):
        def change(rows):
            rows[index] = replace(rows[index], tqqq=replace(rows[index].tqqq, **values))
            return rows
        return change

    def split(rows):
        return rows[:200] + [replace(row, tqqq=replace(row.tqqq, **{
            name: getattr(row.tqqq, name) / 2 for name in ("open", "high", "low", "close")})) for row in rows[200:]]

    broken("possible unadjusted split", split)
    broken("nonpositive price", reprice(100, close=-1.0), csv_reason="finite and positive")
    broken("outside its high-low range", reprice(100, high=1.0))
    broken("duplicated or out of order", lambda rows: rows[:100] + rows[99:], csv_reason="duplicate QQQ row")
    broken("duplicated or out of order", lambda rows: [*rows[:100], rows[101], rows[100], *rows[102:]], csv_reason=None)
    broken("1 trading sessions are missing", lambda rows: rows[:100] + rows[101:])
    broken("at least 252", lambda rows: rows[:251])
    broken("needs 1d bars", interval="1m", csv_reason=None)
    broken("later than its download time", downloaded=evening - timedelta(days=9))
    broken("in the future", downloaded=evening + timedelta(days=9), csv_reason=None)
    for index in (0, 100, -1):
        rows = list(frames)
        rows[index] = replace(rows[index], sqqq=None)
        rejected(lambda rows=rows: load_daily(supply(rows), now=evening), (ValueError,))
    text = (directory / "whole.json").read_text(encoding="utf-8")
    close = f'"close":{frames[100].tqqq.close!r}'
    require(close in text, "Nonfinite fixture did not find its price")
    (directory / "nan.json").write_text(text.replace(close, '"close":NaN', 1), encoding="utf-8")
    rejected(lambda: load_daily(directory / "nan.json", now=evening), (ValueError,))

    def cut(count: int, scale: float = 1) -> DailyHistory:
        """Keep every session but rescale prices after ``count``."""
        return replace(whole, prices={name: {field: tuple(value * (scale if index >= count else 1)
                       for index, value in enumerate(values)) for field, values in fields.items()}
                       for name, fields in whole.prices.items()})

    before, after = _features(whole), _features(cut(200, 1.5))
    require(all(np.array_equal(before[name][:200], after[name][:200], equal_nan=True) for name in before)
            and not np.array_equal(before["mean20"], after["mean20"], equal_nan=True), "Daily state used future prices")
    short = replace(whole, days=whole.days[:30], prices={name: {field: values[:30] for field, values in fields.items()}
                                                         for name, fields in whole.prices.items()})
    require(daily_state(short, now=evening)["trend"] is None, "Missing history became a trend")
    require(daily_state(partial, now=evening)["completed_sessions_since"] == 1, "Stale daily state looked current")

    def near(actual: float, expected: float) -> bool:
        return abs(actual - expected) < 1e-9

    result = _performance(np.array([1.0, 1.0, 0.0]), np.array([.10, -.10, .50]), 5)
    require(near((1 + result["annual_return_pct"] / 100) ** (3 / 252), 1.1 * .9 * .9995 ** 2), "Daily costs were miscounted")
    require(near(_performance(np.ones(2), np.array([-.3, .1]), 0)["max_drawdown_pct"], 30), "First-day loss was not a drawdown")
    report = compare_daily(whole)
    rules = {row["rule"]: row for row in report["rules"]}
    opens = whole.prices["TQQQ"]["open"]
    require(near((1 + rules["hold_tqqq"]["annual_return_pct"] / 100) ** (269 / 252), opens[319] / opens[50] * .9995),
            "Daily rules did not trade at the open after the decision")
    require(rules["cash"]["annual_return_pct"] == 0 and len(report["timing_tests"]) == 4, "Daily baselines regressed")
    rising = replace(whole, prices={**whole.prices, "QQQ": {name: tuple(100 + index for index in range(320))
                                                           for name in ("open", "high", "low", "close")}})
    always = next(row for row in compare_daily(rising)["timing_tests"] if row["rule"] == "tqqq_trend")
    require(always["adjusted_p_value"] == 1 and not always["passed_screen"], "Always holding looked like timing skill")
    # Independent returns have no timing effect: about 5% of files may show one, neither far more nor none.
    generator, found = np.random.default_rng(3), 0
    for _ in range(200):
        moves, prices = generator.normal(.0005, .013, 252), {}
        for name, leverage in (("QQQ", 1), ("TQQQ", 3), ("SQQQ", -3)):
            closes = np.cumprod(1 + leverage * moves)
            prices[name] = {"open": np.r_[1, closes[:-1]], "high": closes, "low": closes, "close": closes}
        random = compare_daily(replace(whole, days=whole.days[:252], prices=prices))
        shifts, lowest = random["assumptions"]["timing_shifts"], min(row["adjusted_p_value"] for row in random["timing_tests"])
        require(shifts == 141 and lowest >= 4 / shifts, "The timing test claimed more shifts than the history has")
        found += lowest < .05
    require(3 <= found <= 16, f"Random prices showed timing skill in {found} of 200 files")
    require(report["recommendation"] == "cash" and report["live_approved"] is False, "Daily research claimed live approval")

    flat = {name: [100.0] * 54 for name in ("open", "high", "low", "close")}
    flat["high"][50] = flat["high"][52] = 106.0
    flat["low"][51] = flat["low"][52] = 94.0
    hand = replace(whole, days=whole.days[:54], prices={name: {field: tuple(values) for field, values in flat.items()}
                                                       for name in whole.prices})
    base = barrier_outcomes(hand, horizon=1)["rows"][0]
    require((base["decisions"], base["up_pct"], base["down_pct"], base["neither_pct"]) == (4, 25, 50, 25),
            "Barrier outcomes misread up, down, both or neither")
    base = barrier_outcomes(hand, horizon=2)["rows"][0]
    require(base["decisions"] == 3 and near(base["up_pct"], 100 / 3) and near(base["down_pct"], 200 / 3),
            "Barrier outcomes ignored the first touch or an incomplete tail")

    saved = directory / "report.json"
    arguments = ("research", "daily", "compare", "--dataset", str(directory / "whole.json"), "--output", str(saved))
    code, text = run_cli(directory, *arguments)
    require(code == 0 and "Not approved for live trading" in text, "Daily comparison command failed")
    require(load_json(saved, max_bytes=65_536)["live_approved"] is False, "Saved daily report regressed")
    require(run_cli(directory, *arguments)[0] == 2, "Daily report overwrote an existing file")
    require(run_cli(directory, "research", "daily", "state", "--dataset", str(directory / "whole.json"))[0] == 0,
            "Daily state command failed")
    for command in ("state", "compare"):
        code, text = run_cli(directory, "research", "daily", command, "--dataset", str(supply(frames)))
        require(code == 0 and "Source: User-supplied CSV" in text, f"Daily {command} refused a user price CSV")


def check_decisions(directory: Path) -> None:
    import sqlite3
    from dataclasses import asdict, replace
    from datetime import date, timedelta

    from grande_alpha.domain.policy import EASTERN
    from grande_alpha.research.daily_prices import load_price_csv, load_session_prices
    from grande_alpha.research.decision_outcomes import DecisionStore, first_session_after, nth_session
    from grande_alpha.strategy.mixed_portfolio import AllocationPolicy

    def eastern(*parts: int) -> datetime:
        return datetime(*parts, tzinfo=EASTERN)

    for moment, expected in ((eastern(2026, 11, 25, 9, 29), "2026-11-25"), (eastern(2026, 11, 25, 9, 30), "2026-11-27"),
                             (eastern(2026, 11, 27, 20), "2026-11-30"), (eastern(2026, 12, 24, 14), "2026-12-28")):
        require(first_session_after(moment).isoformat() == expected, "Decision was anchored to the wrong session")
    first = date(2026, 11, 25)
    days = [nth_session(first, count) for count in range(1, 11)]
    require(days[2] == date(2026, 11, 30), "Holding sessions ignored the holiday calendar")
    code, text = run_cli(directory / "absent", "research", "decisions", "report")
    require(code == 0 and "No decisions" in text and not (directory / "absent").exists(), "Reading no decisions created files")

    clock = [eastern(2026, 11, 25, 8)]
    store = DecisionStore(directory / "decisions.db", now=lambda: clock[0])
    try:
        for arguments in (("AAPL,MSFT", "long"), ("AAPL", "short")):
            rejected(lambda values=arguments: store.record(*values))
        rejected(lambda: store.record("TQQQ", "long", cost_bps=float("nan")))
        rejected(lambda: store.record("TQQQ", "long", confidence=float("nan")))
        store.record("TQQQ", "long")
        store.record("TQQQ", "avoid")
        prices = {"TQQQ": {day: (100.0 + index, 101.0 + index) for index, day in enumerate(days)},
                  "QQQ": {day: (100.0, 100.0) for day in days}}
        clock[0] = eastern(2026, 11, 25, 12)
        require(store.score(prices, "a")["scored"] == 0, "A decision was scored before its session closed")
        clock[0] = eastern(2026, 11, 30, 17)
        require(store.score(prices, "a")["scored"] == 4, "Finished decisions were not scored")
        halved = {symbol: {day: (opened / 2, closed / 2) for day, (opened, closed) in rows.items()}
                  for symbol, rows in prices.items()}
        again = store.score(halved, "b")
        require(again["already_scored"] == 4 and not again["conflicts"], "A new price basis looked like a revision")
        revised = {**prices, "TQQQ": {**prices["TQQQ"], days[0]: (90.0, 101.0)}}
        require(len(store.score(revised, "c")["conflicts"]) == 4, "A revised price was not reported")
        clock[0] = eastern(2026, 12, 2, 17)
        gap = {**prices, "TQQQ": {day: row for day, row in prices["TQQQ"].items() if day not in (days[0], days[4])}}
        result = store.score(gap, "d")
        require(result["scored"] == 0 and len(result["missing"]) == 2 and result["already_scored"] == 4,
                "A missing session was replaced or an existing score was forgotten")
        report = store.report()
        rows = {(row["stance"], row["horizon_sessions"]): row for row in report["rows"]}
        require(abs(rows["long", 3]["mean_vs_cash_bps"] - 280) < 1e-6 and abs(rows["avoid", 3]["mean_vs_cash_bps"] + 280) < 1e-6,
                "Decision scores ignored entry, cost or direction")
        require(report["finished_without_score"] == 2 and report["authority_granted"] is False
                and report["live_approved"] is False and not any(row["minimum_sample_met"] for row in report["rows"]),
                "Decision report hid missing scores or overstated its evidence")
        require(any("Avoid" in item and "cost" in item for item in report["limitations"]),
                "Decision report did not say that avoid rows are credited with the cost")
        for statement in ("UPDATE decisions SET stance='avoid'", "DELETE FROM decision_scores",
                          "INSERT OR REPLACE INTO decision_scores SELECT * FROM decision_scores"):
            rejected(lambda sql=statement: store.db.execute(sql), (sqlite3.IntegrityError,))
    finally:
        store.close()

    source = directory / "prices.csv"

    def price_file(*lines: str, header: str = "date,symbol,open,close") -> Path:
        source.write_text("\n".join((header, *lines)), encoding="utf-8")
        written = eastern(2026, 11, 27, 11).timestamp()
        os.utime(source, (written, written))
        return source

    loaded, _, unfinished = load_price_csv(price_file("2026-11-27,aapl,1,2", "2026-11-25,aapl,1,2"), now=clock[0])
    require(list(loaded["AAPL"]) == [first] and unfinished == 1, "An unfinished CSV session was accepted")
    for lines in (("2026-11-25,AAPL,nan,2",), ("2026-11-25,AAPL,-1,2",), ("2026-11-25,AAPL,1",), ("2026-11-26,AAPL,1,2",),
                  ("2026-11-25,AAPL,1,2", "2026-11-25,aapl,1,2")):
        rejected(lambda rows=lines: load_price_csv(price_file(*rows), now=clock[0]), (ValueError,))
    history = daily_fixture(5)
    evening = history[-1].start + timedelta(hours=9)
    loaded, _ = load_session_prices(save_history(directory / "five.json", history, evening), now=evening)
    require(loaded["TQQQ"][history[2].start.date()] == (history[2].tqqq.open, history[2].tqqq.close),
            "Saved history did not supply decision prices")
    minutes = [replace(frame, start=start, **{name: replace(getattr(frame, name), start=start) for name in ("qqq", "tqqq", "sqqq")})
               for frame in history for start in (frame.start, frame.start + timedelta(minutes=389))][:-1]
    loaded, _ = load_session_prices(save_history(directory / "minutes.json", minutes, evening, "1m"), now=evening)
    require(len(loaded["TQQQ"]) == 4 and history[4].start.date() not in loaded["TQQQ"],
            "A session without its closing bar supplied a decision price")

    require(run_cli(directory, "research", "decisions", "record", "--symbol", "tqqq", "--stance", "long")[0] == 0,
            "Recording a decision failed")
    code, text = run_cli(directory, "research", "decisions", "list", "--json")
    require(code == 0 and json.loads(text)[0]["symbol"] == "TQQQ", "Recorded decision was not listed")
    stamp = datetime.now(UTC).isoformat()
    request = {
        "capital_usd": 1000, "policy": asdict(AllocationPolicy()), "stock_risk": [], "holdings": [],
        "earnings": {"schema_version": 1, "as_of": stamp, "events": [],
                     "thresholds": {"min_surprise_bps": 1, "min_momentum_bps": 1, "max_spread_bps": 20,
                                    "max_event_age_days": 5, "max_quote_age_seconds": 30}},
        "market": {"observed_at": stamp, "available_at": stamp,
                   "regime": "bull", "confidence": 1, "daily_volatility": .01, "spread_bps": 1},
    }
    target = directory / "plan.json"
    target.write_text(json.dumps(request), encoding="utf-8")
    code, text = run_cli(directory, "research", "decisions", "record-plan", "--input", str(target), "--json")
    require(code == 0 and [(row["symbol"], row["source"]) for row in json.loads(text)["recorded"]] == [("TQQQ", "mixed-plan")],
            "A fresh plan target was not recorded")
    old = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
    target.write_text(json.dumps(request).replace(stamp, old), encoding="utf-8")
    code, text = run_cli(directory, "research", "decisions", "record-plan", "--input", str(target))
    require(code == 2 and "within 120 seconds" in text, "An old plan was recorded as a current decision")


async def _paper_cadence(quote_seconds: int, slow_after: int = 0) -> list[str]:
    """Run the real paper cycle on 5s polls and return the sides that filled."""
    from dataclasses import replace
    from datetime import timedelta

    from grande_alpha.domain.market_models import Quote
    from grande_alpha.research.agent_models import AgentSettings
    from grande_alpha.research.agent_runtime import AgentRuntime
    from grande_alpha.research.paper.ledger import PaperLedger

    start = datetime(2026, 1, 6, 16, tzinfo=UTC)
    clock = [start]

    async def quotes(symbols):
        elapsed = int((clock[0] - start).total_seconds())
        step = quote_seconds if elapsed >= slow_after else 5
        seconds = elapsed // step * step
        at = start + timedelta(seconds=seconds)
        # Rise long enough to enter, then fall through the 1% stop.
        price = 100 + seconds * 0.008 if seconds <= 200 else 101.6 - (seconds - 200) * 0.03
        return {symbol: Quote(symbol, price, price * 1.0001, price, at, at, at) for symbol in symbols}

    async def empty(*_args):
        return {}

    ledger = PaperLedger()
    runtime = AgentRuntime(equity_quotes=quotes, crypto_pairs=empty, crypto_quotes=empty, equity_scan=empty,
                           connected=lambda: True, log=lambda *_a, **_k: None,
                           clock=lambda: clock[0], paper=ledger)
    runtime.start_paper(AgentSettings(equity_symbols=("ABC",), paper_strategy="adaptive"), "broker_quotes")
    runtime._task.cancel()
    await asyncio.gather(runtime._task, return_exceptions=True)
    runtime.snapshot = replace(runtime.snapshot, running=True)
    for _ in range(100):
        await runtime.cycle()
        clock[0] += timedelta(seconds=5)
    sides = [fill["side"] for fill in runtime.paper_context()["fills"]]
    ledger.close()
    return sides


def _check_paper_intents() -> None:
    from datetime import timedelta

    from grande_alpha.domain.market_models import Quote
    from grande_alpha.research.agent_models import AgentDecision, AssetClass, Instrument
    from grande_alpha.research.paper.ledger import PaperLedger

    start = datetime(2026, 1, 6, 16, tzinfo=UTC)
    instrument = Instrument(AssetClass.EQUITY, "ABC")
    ledger = PaperLedger()
    ledger.start("broker_quotes", 1000, 100)

    def observe(seconds: int, action: str, status: str = "Data checks passed") -> None:
        at = start + timedelta(seconds=seconds)
        ledger.consume([AgentDecision(instrument, Quote("ABC", 100, 100.01, 100, at, at, at), action, "", status)], at, 15)

    observe(0, "buy")
    observe(5, "hold", "Blocked")
    observe(10, "hold")
    require(ledger.state["fill_count"] == 0, "An unusable quote did not cancel a pending paper buy")
    observe(15, "buy")
    observe(20, "exit")
    observe(25, "hold", "Blocked")
    observe(30, "hold", "Warming up")
    require([fill["side"] for fill in ledger.state["fills"]] == ["buy", "sell"],
            "An unusable quote cancelled a pending paper exit")
    observe(35, "buy")
    observe(40, "exit")
    observe(45, "hold", "Blocked")
    observe(700, "hold")
    require(ledger.state["fill_count"] == 3 and not ledger.state["pending"], "An expired paper exit filled or stayed pending")
    ledger.close()


async def _check_earnings(directory: Path) -> None:
    import hashlib
    import io
    import logging
    from datetime import timedelta

    import httpx

    from grande_alpha.data.earnings_feed import AlphaVantageEarningsClient, EarningsObservationStore

    key, real_client, captured = "PRIVATEKEY123", httpx.AsyncClient, io.StringIO()
    handler = logging.StreamHandler(captured)
    root, level = logging.getLogger(), logging.getLogger().level
    root.addHandler(handler)
    root.setLevel(logging.INFO)

    def unreachable(request):
        raise httpx.ConnectError(f"No route to {request.url}", request=request)

    try:
        for reply in (lambda _request: httpx.Response(503),
                      unreachable,
                      lambda _request: httpx.Response(200, json={"quarterlyEarnings": []})):
            def client(reply=reply, **options):
                return real_client(transport=httpx.MockTransport(reply), **options)

            with patch("grande_alpha.data.earnings_feed.httpx.AsyncClient", client):
                try:
                    await AlphaVantageEarningsClient(key).fetch("AAPL", "EARNINGS")
                except (RuntimeError, httpx.HTTPError) as error:
                    require(key not in str(error), "An earnings failure exposed the provider key")
    finally:
        root.removeHandler(handler)
        root.setLevel(level)
    require(key not in captured.getvalue(), "An earnings request logged the provider key")

    start = datetime(2026, 1, 5, tzinfo=UTC)
    clock, calls = [start], []

    class Provider:
        payload = {"quarterlyEarnings": [], "estimates": []}

        async def fetch(self, symbol, dataset):
            calls.append((symbol, dataset))
            if self.payload is None:
                raise RuntimeError("Fixture outage")
            raw = json.dumps({"provider": "alpha_vantage", "dataset": dataset, "symbol": symbol,
                              "payload": self.payload}, sort_keys=True, separators=(",", ":"))
            return {"provider": "alpha_vantage", "dataset": dataset, "symbol": symbol,
                    "observed_at": clock[0].isoformat(), "payload": self.payload,
                    "sha256": hashlib.sha256(raw.encode()).hexdigest()}

    async def refresh(name, symbols, provider, step, count):
        clock[0] = start
        calls.clear()
        store = EarningsObservationStore(directory / name)
        for index in range(count):
            if callable(provider):
                provider(index)
            coverage = await store.refresh_observations(symbols, Provider(), now=clock[0])
            clock[0] += step
        store.close()
        return coverage

    with patch.object(Provider, "payload", None):
        coverage = await refresh("outage.db", {"AAPL"}, None, timedelta(seconds=5), 120)
    require(len(calls) == 2 and coverage["AAPL"]["EARNINGS"]["status"] == "retry_later",
            "A short earnings outage used the daily request budget")
    symbols = {f"S{letter}" for letter in "ABCDEFGHIJKLMNOP"}
    await refresh("rotation.db", symbols, None, timedelta(hours=3), 24)
    require({symbol for symbol, _ in calls} == symbols, "Later symbols never received an earnings request")

    def alternate(index):
        Provider.payload = {"quarterlyEarnings": [], "estimates": [], "version": 1 if 12 < index <= 36 else 0}

    await refresh("reverted.db", {"AAPL"}, alternate, timedelta(hours=1), 72)
    require(len(calls) <= 12, "A reverted earnings response disabled the cache")


async def _check_replay(directory: Path) -> None:
    import math
    from dataclasses import replace
    from datetime import timedelta

    import httpx

    from grande_alpha.data.data_readiness import audit_csv_dataset, load_audited_csv_dataset
    from grande_alpha.domain.market_models import Bar
    from grande_alpha.domain.policy import market_session_allowed, session_bounds
    from grande_alpha.research.bar_replay import SandboxReplayEngine
    from grande_alpha.research.historical import assess_quality
    from grande_alpha.research.historical_models import HistoricalBundle, ReplayFrame
    from grande_alpha.research.historical_source import HistoricalDataProvider, load_csv_history
    from grande_alpha.research.sandbox_models import SandboxConfig

    def bar(symbol, start, price, change):
        close = price * (1 + change)
        return Bar(symbol, start, price, max(price, close) * 1.001, min(price, close) * 0.999, close, 1, 1e6)

    frames, prices, day = [], [500.0, 50.0, 40.0], datetime(2025, 1, 2, 16, tzinfo=UTC)
    while len(frames) < 200:
        if market_session_allowed(day, 0, 0, "regular_hours"):
            opened = session_bounds(day, "regular_hours")[0].astimezone(UTC)
            move = 0.004 * math.sin(len(frames) / 9) + 0.003 * math.cos(len(frames) * 2.1)
            changes = (move, 3 * move, -3 * move)
            frames.append(ReplayFrame(opened, *(bar(symbol, opened, price, change) for symbol, price, change
                                                in zip(("QQQ", "TQQQ", "SQQQ"), prices, changes, strict=True))))
            prices = [price * (1 + change) for price, change in zip(prices, changes, strict=True)]
        day += timedelta(days=1)
    quality = assess_quality(frames, "1d")
    bundle = HistoricalBundle(source="Fixture", downloaded_at=datetime.now(UTC), frames=frames, interval="1d",
                              dataset_hash=quality.dataset_hash, quality=quality)
    result = SandboxReplayEngine(SandboxConfig(trend_threshold_bps=1)).run(bundle)
    require(result.round_trips > 0, "Default daily replay could never trade")
    require(result.net_pnl != 0 and math.isclose(sum(result.daily_pnl.values()), result.net_pnl, abs_tol=1e-6),
            "Daily profit and loss does not add up to the replay total")
    # A rejected good-for-day order waits for a new delayed signal; a GTC order is retried next session.
    attempts = [len(SandboxReplayEngine(SandboxConfig(
        trend_threshold_bps=1, rejection_rate_pct=100, order_type="limit", latency_bars=2, initial_cash=5000,
        order_notional=1000, time_in_force=time_in_force)).run(bundle).execution_events) for time_in_force in ("gfd", "gtc")]
    require(0 < attempts[0] < attempts[1], "A daily good-for-day order was carried into later sessions")
    # A steady signal enters at every open; a session that hits the loss pause schedules nothing for the next.
    def climb(crash=None):
        prices, rows = (100.0, 100.0, 100.0), []
        for index, frame in enumerate(frames):
            changes = (-.05, -.15, .15) if index == crash else (.004, .012, -.012)
            rows.append(ReplayFrame(frame.start, *(bar(symbol, frame.start, price, change) for symbol, price, change
                                                   in zip(("QQQ", "TQQQ", "SQQQ"), prices, changes, strict=True))))
            prices = [price * (1 + change) for price, change in zip(prices, changes, strict=True)]
        run = SandboxReplayEngine(SandboxConfig(trend_threshold_bps=1, initial_cash=1000, order_notional=500)).run(replace(bundle, frames=rows))
        bought = {fill.timestamp for fill in run.fills if fill.side == "buy"}
        return [index for index, frame in enumerate(frames) if frame.start in bought]

    entries = climb()
    require(entries == list(range(entries[0], len(frames))) and entries[0] < 60, "Daily replay skipped sessions of a steady signal")
    require(150 in climb(crash=150) and 151 not in climb(crash=150), "Daily replay entered straight after a loss pause")
    ratio = SandboxReplayEngine._risk_adjusted
    require(math.isclose(ratio([0.002, -0.001] * 50, 1, True), math.sqrt(0.5), rel_tol=1e-9)
            and math.isclose(ratio([-0.001] * 50, 1, True), -1), "Sortino does not use standard downside deviation")

    source = directory / "history.csv"

    def write_csv(suffix):
        opened = datetime(2026, 1, 6, 14, 30)
        rows = ["timestamp,symbol,open,high,low,close,volume,market_hours"]
        rows += [f"{(opened + timedelta(minutes=minute)).isoformat()}{suffix},{symbol},100,101,99,100,1000,regular_hours"
                 for minute in range(60) for symbol in ("QQQ", "TQQQ", "SQQQ")]
        source.write_text("\n".join(rows), encoding="utf-8")

    write_csv("Z")
    require(load_csv_history(source).frames[0].start == datetime(2026, 1, 6, 14, 30, tzinfo=UTC), "CSV times moved")
    write_csv("")
    rejected(lambda: load_csv_history(source))
    rejected(lambda: load_audited_csv_dataset(source, "1m"))
    require(not audit_csv_dataset(source, "1m").input_ready, "The audit accepted CSV times without an offset")

    clock, requests, real_client = [None], [], httpx.AsyncClient

    def chart(request):
        requests.append(request)
        opened = datetime(2026, 1, 6, 14, 30, tzinfo=UTC)
        count = min(390, int((clock[0] - opened).total_seconds() // 60))
        prices = {name: [100.0] * count for name in ("open", "high", "low", "close")}
        return httpx.Response(200, json={"chart": {"result": [{
            "timestamp": [int((opened + timedelta(minutes=minute)).timestamp()) for minute in range(count)],
            "indicators": {"quote": [prices | {"volume": [1000] * count}]}}]}})

    module = "grande_alpha.research.historical_source"
    with (patch(f"{module}.data_dir", lambda: directory), patch(f"{module}.utc_now", lambda: clock[0]),
          patch(f"{module}.httpx.AsyncClient",
                lambda **options: real_client(transport=httpx.MockTransport(chart), **options))):
        for hour, expected, bars in ((15, 3, 60), (16, 3, 60), (22, 6, 390), (23, 6, 390)):
            clock[0] = datetime(2026, 1, 6, hour, 30, tzinfo=UTC)
            history = await HistoricalDataProvider().fetch(1, "1m")
            require(len(requests) == expected and len(history.frames) == bars,
                    "History saved during the session was reused after the close, or a complete day was downloaded again")


async def check_research(directory: Path) -> None:
    # Quotes slower than the 5s poll, then slower than the 15s freshness limit while holding.
    require(await _paper_cadence(10) == ["buy", "sell"], "Paper orders never filled when a quote repeated between polls")
    require(await _paper_cadence(30, slow_after=150) == ["buy", "sell"], "A paper stop never filled on slow quotes")
    _check_paper_intents()
    await _check_earnings(directory)
    await _check_replay(directory)


class _EngineBroker:
    """Synthetic cash account: one market order at a time, filled at the shown bid or ask."""

    connected = True
    allow_reopen = staticmethod(lambda _allowed: None)

    def __init__(self, clock: list) -> None:
        self.clock, self.cash, self.positions, self.orders = clock, 1000.0, {}, []
        self.prices = {"TQQQ": (79.99, 80.01), "SQQQ": (19.995, 20.005), "QQQ": (600.0, 600.02), "AAPL": (99.99, 100.01)}
        self.lags, self.latency, self.fills, self.leave = {}, 0.0, True, 0.0
        self.failures, self.place_error, self.reported = {}, None, None
        self.unquoted, self.halted, self.locked, self.refused, self.behind = set(), set(), set(), set(), timedelta(0)
        self.eligibility_seconds = 0

    def _fail(self, name: str) -> None:
        if self.failures.get(name):
            raise self.failures[name].pop(0)

    async def get_accounts(self):
        from grande_alpha.domain.account_models import Account
        self._fail("accounts")
        return [Account("FIXTURE-1234", "", "cash", True, "active")]

    async def get_portfolio(self, _account):
        from grande_alpha.domain.account_models import Portfolio
        return Portfolio(self.cash + sum(q * self.prices[s][0] for s, q in self.positions.items()), self.cash, self.cash)

    async def get_positions(self, _account):
        from grande_alpha.domain.account_models import Position
        held = self.positions if self.reported is None else self.reported
        return [Position(symbol, quantity, 0 if symbol in self.locked else quantity)
                for symbol, quantity in held.items() if quantity]

    async def get_orders(self, _account):
        self._fail("orders")
        return list(self.orders)

    async def get_quotes(self, symbols):
        from grande_alpha.domain.market_models import Quote
        self.clock[0] += timedelta(seconds=self.latency)
        result = {}
        for symbol in set(symbols) - self.unquoted:
            stamp = self.clock[0] - timedelta(seconds=self.lags.get(symbol, .02))
            result[symbol] = Quote(symbol, *self.prices[symbol], self.prices[symbol][0], stamp, stamp, stamp)
        return result

    async def eligibility(self, _account, intent):
        self._fail("eligibility")
        self.clock[0] += timedelta(seconds=self.eligibility_seconds)
        return (intent.symbol not in self.halted,) * 2

    async def place_order(self, _account, intent):
        from grande_alpha.domain.order_models import BrokerOrder
        if self.place_error is not None:
            raise self.place_error
        raw = {"ref_id": intent.ref_id, "type": "market", "time_in_force": "gfd", "market_hours": "regular_hours"}
        self.orders.append(BrokerOrder(f"order-{len(self.orders)}", intent.symbol, intent.side,
                                       "rejected" if intent.symbol in self.refused else "queued", intent.quantity,
                                       intent.dollar_amount, None, self.clock[0] - self.behind, raw, (), 0.0, None))
        if self.fills and intent.symbol not in self.refused:
            self.fill()
        return self.orders[-1]

    def fill(self) -> None:
        from dataclasses import replace

        from grande_alpha.domain.order_models import BrokerExecution
        order = self.orders[-1]
        price = self.prices[order.symbol][1 if order.side == "buy" else 0]
        quantity = round((order.quantity or order.dollar_amount / price) - self.leave, 6)
        execution = BrokerExecution(f"fill-{order.order_id}", quantity, price, 0.0, self.clock[0] - self.behind)
        self.orders[-1] = replace(order, state="partially_filled_rest_cancelled" if self.leave else "filled",
                                  average_price=price, executions=(execution,), cumulative_quantity=quantity)
        signed = quantity if order.side == "buy" else -quantity
        self.positions[order.symbol] = round(self.positions.get(order.symbol, 0) + signed, 6)
        self.cash -= signed * price


class _EngineFixture:
    """The real ledger, engine and quote service driven by a synthetic broker and clock."""

    def __init__(self, directory: Path, clock: list, *, symbols=("TQQQ", "SQQQ"), events=(), **limits) -> None:
        from grande_alpha.data.earnings import LIMITS
        from grande_alpha.data.live_data import LiveDataService
        from grande_alpha.execution.equity_execution import EquityScope
        from grande_alpha.execution.equity_ledger import EquityLedger
        from grande_alpha.execution.mixed_engine import MixedExecutionEngine
        from grande_alpha.strategy.mixed_portfolio import AllocationPolicy

        directory.mkdir()
        self.clock, self.broker = clock, _EngineBroker(clock)
        clock[0] = datetime(2026, 11, 4, 16, 0, tzinfo=UTC)  # Wednesday, 11:00 Eastern
        scope = EquityScope(**{
            "account_number": "FIXTURE-1234", "allowed_symbols": symbols, "starts_at": clock[0] - timedelta(days=9),
            "expires_at": None, "max_order_usd": 500.0, "max_exposure_usd": 900.0, "max_daily_notional_usd": 9000.0,
            "max_daily_loss_usd": 500.0, "max_orders": 90, "max_quote_age_seconds": 8.0, "max_spread_bps": 20.0,
            "max_orders_per_minute": 90, **limits})
        thresholds = dict.fromkeys(LIMITS, 10)
        self.audit = AuditStore(directory / "grande_alpha.db")
        self.ledger = EquityLedger(self.audit)
        self.earnings = SimpleNamespace(events_for_symbols=lambda _symbols: list(events))
        self.source = LiveDataService(directory / "market.db", self.broker, self.earnings, scope, AllocationPolicy(), thresholds)
        self.engine = MixedExecutionEngine(self.broker, self.ledger, self.audit, scope, AllocationPolicy(), thresholds,
                                           eligibility=self.broker.eligibility, authorization_gate=lambda _digest: True)
        self.engine.arm()

    def close(self) -> None:
        self.source.close()
        self.audit.close()

    def trend(self, change: float, symbol: str = "QQQ") -> None:
        """Replace recent history with one sample a minute ending at the current price."""
        mid = sum(self.broker.prices[symbol]) / 2
        with self.source.db:
            self.source.db.execute("DELETE FROM quote_samples WHERE symbol=?", (symbol,))
            self.source.db.executemany("INSERT INTO quote_samples VALUES(?,?,?,1)", [
                (symbol, (self.clock[0] - timedelta(minutes=minute)).isoformat(), mid / (1 + change * minute / 60))
                for minute in range(60, 0, -1)])

    def advance(self, **delta) -> None:
        self.clock[0] += timedelta(**delta)
        if self.engine.authority_id is not None:
            self.ledger.acquire_lease("FIXTURE-1234", self.engine._lease_owner, now=self.clock[0])

    async def cycle(self, status: str, message: str) -> dict:
        self.advance(seconds=1)
        snapshot = await self.source.snapshot()
        result = await self.engine.cycle(snapshot["request"], snapshot["theses"])
        require(result["status"] == status, f"{message}: {result}")
        return result

    async def stops(self, message: str) -> None:
        try:
            await self.cycle("STOPPED", message)
        except (RuntimeError, ValueError):
            require(self.engine.authority_id is None, message)
            return
        raise AssertionError(message)

    def receipts(self, category: str) -> list:
        return [row for row in self.audit.recent_receipts() if row["category"] == category]


async def _engine_position(directory: Path, clock: list) -> None:
    """Build to target in capped orders, exit in capped orders, then reverse."""
    from grande_alpha.execution.equity_execution import EquityOrderIntent

    desk = _EngineFixture(directory / "position", clock, max_order_usd=100.0)
    broker = desk.broker
    try:
        desk.trend(.006)
        for _ in range(2):
            await desk.cycle("RESPONSE_RECORDED", "A capped order did not build toward the target")
        await desk.cycle("NO_TICKET", "The position did not settle at its target")
        require(199 < broker.positions["TQQQ"] * 80 < 200.01, "Build-up missed the policy target")
        broker.prices["TQQQ"] = (86.99, 87.01)
        drifted = await desk.engine._snapshot()
        intent = EquityOrderIntent("00000000-0000-4000-8000-000000000000", "SQQQ", "buy", "fixture", dollar_amount=1.0)
        require(desk.engine._projected_caps(intent, drifted, {"stock_risk": []}) == "ALLOCATION_ENVELOPE",
                "Price drift over a cap was not reported as a blocked order")
        broker.prices["TQQQ"] = (81.99, 82.01)
        desk.trend(-.006)
        for _ in range(3):
            await desk.cycle("RESPONSE_RECORDED", "A capped exit stopped early")
        require(not broker.positions["TQQQ"], "A full exit left shares behind")
        await desk.cycle("RESPONSE_RECORDED", "The opposite ETF was blocked after a full exit")
        require(broker.orders[-1].symbol == "SQQQ" and broker.orders[-1].side == "buy", "The regime change was not followed")
    finally:
        desk.close()

    # A residue worth a cent or less from older versions counts as flat.
    desk = _EngineFixture(directory / "residue", clock)
    broker = desk.broker
    try:
        desk.trend(.006)
        await desk.cycle("RESPONSE_RECORDED", "Entry failed")
        desk.trend(0)
        broker.leave = .000001
        await desk.cycle("RESPONSE_RECORDED", "Exit failed")
        broker.leave = 0.0
        await desk.cycle("NO_TICKET", "An unsellable residue was offered again")
        desk.advance(days=5)
        desk.trend(.006)
        await desk.cycle("RESPONSE_RECORDED", "An old residue blocked re-entry")
        await desk.cycle("NO_TICKET", "A new position inherited the residue's opening time")
        desk.trend(-.006)
        broker.leave = .000001
        await desk.cycle("RESPONSE_RECORDED", "Exit failed")
        broker.leave = 0.0
        await desk.cycle("RESPONSE_RECORDED", "A residue blocked the opposite ETF")
    finally:
        desk.close()


async def _engine_open_order(directory: Path, clock: list) -> None:
    from dataclasses import replace

    desk = _EngineFixture(directory / "open", clock)
    broker = desk.broker
    try:
        desk.trend(.006)
        broker.fills = False
        await desk.cycle("RESPONSE_RECORDED", "Entry failed")
        authority = desk.engine.authority_id
        await desk.cycle("WAITING_ON_ORDER", "A known open order was not waited for")
        for _ in range(3):
            desk.advance(minutes=4)
            desk.trend(.006)
            await desk.cycle("WAITING_ON_ORDER", "A known open order was not waited for")
        require(len(desk.receipts("mixed_order_open")) == 1, "A long-open order was not reported exactly once")
        # The fill lands after the market snapshot and before the engine reads orders.
        snapshot = await desk.source.snapshot()
        desk.advance(seconds=1)
        broker.reported = {}
        broker.fill()
        result = await desk.engine.cycle(snapshot["request"], snapshot["theses"])
        require(result["status"] == "WAITING_ON_POSITION", f"Positions trailing a fresh fill were not waited for: {result}")
        broker.reported = None
        result = await desk.engine.cycle(snapshot["request"], snapshot["theses"])
        require(result["status"] == "WAITING_ON_DATA", f"Research older than the holding was used: {result}")
        await desk.cycle("NO_TICKET", "The filled order was not reconciled")
        require(len(broker.orders) == 1 and desk.engine.authority_id == authority, "Waiting placed or renewed something")
        broker.reported = {"TQQQ": 1.0}
        desk.advance(minutes=1)
        await desk.stops("A lasting position mismatch was accepted")
    finally:
        desk.close()
    desk = _EngineFixture(directory / "foreign", clock)
    try:
        desk.trend(.006)
        desk.broker.fills = False
        await desk.cycle("RESPONSE_RECORDED", "Entry failed")
        desk.broker.orders.append(replace(desk.broker.orders[0], order_id="foreign", raw={}))
        await desk.stops("A foreign open order was waited for")
    finally:
        desk.close()


async def _engine_reads(directory: Path, clock: list) -> None:
    from grande_alpha.broker.base import BrokerError, BrokerReadUnavailable, LocalBrokerError
    from grande_alpha.broker.robinhood_mcp import RobinhoodMCPBroker
    from grande_alpha.execution.mixed_engine import run_cycles

    desk = _EngineFixture(directory / "reads", clock)
    broker = desk.broker
    try:
        desk.trend(.006)
        for name, error in (("eligibility", TimeoutError()), ("eligibility", BrokerReadUnavailable("Lost review")),
                            ("orders", BrokerReadUnavailable("Fixture outage"))):
            broker.failures[name] = [error] * (1 if name == "eligibility" else 3)
            await desk.cycle("READ_UNAVAILABLE", "A temporary read failure before reservation was fatal")
        require(not broker.orders and not desk.ledger.unresolved("FIXTURE-1234"), "A failed read reserved an order")
        broker.fills, attempts, seen = False, [], []

        async def source():
            attempts.append(1)
            if len(attempts) == 1:
                raise BrokerReadUnavailable("Fixture outage")
            return await desk.source.snapshot()

        await run_cycles(desk.engine, source, poll_seconds=.01, max_cycles=2, cycle_reporter=lambda row: seen.append(row["status"]))
        require(seen == ["READ_UNAVAILABLE", "RESPONSE_RECORDED", "WAITING_ON_ORDER"], f"Waiting was not reported: {seen}")
    finally:
        desk.close()

    # The provider parser drops only the unusable rows; a malformed response stays an error.
    real, changes = RobinhoodMCPBroker(allow_interactive_auth=False), {}

    async def respond(_name, arguments):
        stamp = clock[0].isoformat()
        return {"results": [{"quote": {
            "symbol": symbol, "has_traded": True, "state": "active", "venue_bid_time": stamp, "venue_ask_time": stamp,
            "venue_last_trade_time": stamp, "last_trade_price": "80", "bid_price": "79.99", "ask_price": "80.01",
            **changes.get(symbol, {})}} for symbol in arguments["symbols"]]}

    real._call = respond
    for bad in ({"bid_price": "0.000000"}, {"bid_price": "81"}, {"ask_price": None}, {"state": "halted"}, {"has_traded": False},
                {"venue_bid_time": None}, {"venue_last_trade_time": None}):
        changes = {"AAPL": bad}
        require(set(await real.get_quotes(["AAPL", "TQQQ"])) == {"TQQQ"}, f"One unusable quote was kept or was fatal: {bad}")
    for bad in ({"symbol": "TQQQ"}, {"symbol": "TQQQ", "bid_price": "0"}, {"symbol": ""}):
        changes = {"AAPL": bad}
        try:
            await real.get_quotes(["AAPL", "TQQQ"])
        except BrokerError:
            continue
        raise AssertionError(f"A malformed quote response was accepted: {bad}")

    # Discovery problems are described in GRANDE's own words, which status may show.
    async def unusable(_name, _arguments):
        return {"result": {"scan_id": "saved", "results": [{"instrument_type": "EQUITY"}]}, "results": [7]}

    real._call = unusable
    real._tools = {"run_scan": {"properties": {"scan_id": {}}}, "get_currency_pairs": {"properties": {"limit": {}}}}
    for action, words in ((real.discover_crypto, "non-object row"), (lambda: real.discover_equities("saved"), "scan ticker")):
        try:
            await action()
        except LocalBrokerError as error:
            require(words in str(error), f"A discovery problem was described wrongly: {error}")
        else:
            raise AssertionError("A malformed discovery response was accepted")


async def _engine_missing_data(directory: Path, clock: list) -> None:
    desk = _EngineFixture(directory / "missing", clock)
    broker = desk.broker
    try:
        desk.trend(.006)
        broker.unquoted = {"TQQQ"}
        await desk.cycle("WAITING_ON_DATA", "A candidate without a quote was bought or ended the session")
        broker.unquoted = set()
        broker.latency, broker.lags["QQQ"] = .15, .02
        await desk.cycle("RESPONSE_RECORDED", "A quote updated during its own request ended the session")
        broker.latency = 0.0
        for lag in (9, -.3):
            broker.lags["QQQ"] = lag
            await desk.cycle("HOLDING_WITHOUT_DATA", "One unusable quote was not held through")
        broker.lags.clear()
        await desk.cycle("NO_TICKET", "Restored data was not used")

        async def slow_refresh(*_args, **_kwargs):
            desk.advance(seconds=20)
            return {}

        desk.earnings.refresh_observations, desk.source.earnings_client = slow_refresh, object()
        await desk.cycle("NO_TICKET", "A slow earnings refresh made fresh quotes look stale")
        desk.source.earnings_client = None

        # 15:40 Eastern to 09:45 the next day is 35 minutes of session time.
        clock[0] = datetime(2026, 11, 4, 20, 40, tzinfo=UTC)
        desk.advance()
        desk.trend(.006)
        await desk.cycle("NO_TICKET", "Data was unavailable before the outage")
        broker.lags["QQQ"] = 9
        await desk.cycle("HOLDING_WITHOUT_DATA", "The outage sold the position")
        clock[0] = datetime(2026, 11, 5, 14, 45, tzinfo=UTC)
        desk.advance()
        result = await desk.cycle("HOLDING_WITHOUT_DATA", "Closed-market time counted toward the blind-hold limit")
        require(result["reasons"] == ["TQQQ: 35 of 45 minutes"], f"Blind time is wrong: {result}")
        desk.engine.stop()
        desk.engine.arm()
        desk.advance(minutes=5)
        result = await desk.cycle("HOLDING_WITHOUT_DATA", "A restart changed the blind hold")
        require(result["reasons"] == ["TQQQ: 35 of 45 minutes"], f"A restart reset or inflated blind time: {result}")
        desk.advance(minutes=11)
        result = await desk.cycle("RESPONSE_RECORDED", "The blind-hold limit did not exit")
        require(result["reasons"] == ["DATA_UNAVAILABLE"] and not broker.positions["TQQQ"], "Wrong blind-hold exit")
        await desk.cycle("NO_TICKET", "Missing data opened a position")
    finally:
        desk.close()

    # History that is warming up again outlives the 45-minute limit, but not the 90-minute one.
    desk = _EngineFixture(directory / "warming", clock)
    try:
        desk.trend(.006)
        await desk.cycle("RESPONSE_RECORDED", "Entry failed")
        await desk.cycle("NO_TICKET", "The entry did not settle")
        desk.advance(minutes=20)
        for minute in range(30):
            desk.broker.prices["QQQ"] = (600 + minute / 5, 600.02 + minute / 5)
            await desk.cycle("HOLDING_WITHOUT_DATA", "A holding was sold while its history was warming up")
            desk.advance(seconds=60)
        await desk.cycle("NO_TICKET", "The warm-up did not finish")
        desk.advance(minutes=44)
        for _ in range(5):
            result = await desk.cycle("HOLDING_WITHOUT_DATA", "A holding was sold while its history was warming up")
            desk.advance(minutes=10)
        require(result["reasons"] == ["TQQQ: 84 of 90 minutes"], f"Wrong warm-up limit: {result}")
        desk.broker.unquoted = {"QQQ"}
        result = await desk.cycle("RESPONSE_RECORDED", "A warm-up held a position past its limit")
        require(result["reasons"] == ["DATA_UNAVAILABLE"], f"Wrong exit after a warm-up: {result}")
    finally:
        desk.close()

    stamp = datetime(2026, 11, 4, 14, 0, tzinfo=UTC)
    event = {"event_id": "fixture", "symbol": "AAPL", "source_id": "fixture", "actual_eps": 2.0, "consensus_eps": 1.0,
             "actual_basis": "eps", "consensus_basis": "eps", "actual_period": "Q3", "consensus_period": "Q3",
             "actual_currency": "USD", "consensus_currency": "USD", "price_currency": "USD",
             "reference_price": 90.0, "post_price": 95.0, "bid": 95.0, "ask": 95.01}
    event |= {name: (stamp + timedelta(minutes=offset)).isoformat() for name, offset in (
        ("consensus_available_at", -90), ("reference_at", -60), ("reference_available_at", -59), ("announced_at", 0),
        ("actual_available_at", 1), ("post_at", 2), ("post_available_at", 3), ("quote_at", 4), ("quote_available_at", 4))}
    desk = _EngineFixture(directory / "stock", clock, symbols=("TQQQ", "SQQQ", "AAPL"), events=(event,))
    try:
        desk.trend(0)
        desk.trend(.001, "AAPL")
        await desk.cycle("RESPONSE_RECORDED", "The qualified stock was not bought")
        desk.broker.lags["AAPL"] = 9
        await desk.cycle("HOLDING_WITHOUT_DATA", "One stale stock quote was treated as a failed thesis")
        desk.broker.lags.clear()
        desk.earnings.events_for_symbols = lambda _symbols: []
        result = await desk.cycle("RESPONSE_RECORDED", "A withdrawn thesis was held")
        require(result["reasons"] == ["THESIS_INVALID"] and not desk.broker.positions["AAPL"], "Wrong stock exit")
    finally:
        desk.close()

    # A stock that cannot be sold or priced must not hold up the exit of another holding.
    for name, disrupt, ended, status in (
        ("wide", lambda broker: broker.prices.update(AAPL=(99.5, 100.5)), False, "RISK_BLOCKED"),
        ("stale", lambda broker: broker.lags.update(AAPL=60), False, "HOLDING_WITHOUT_DATA"),
        ("halted", lambda broker: broker.halted.add("AAPL"), True, "RISK_BLOCKED"),
        ("locked", lambda broker: broker.locked.add("AAPL"), True, "RISK_BLOCKED"),
        ("unquoted", lambda broker: broker.unquoted.add("AAPL"), False, "WAITING_ON_DATA"),
        ("refused", lambda broker: broker.refused.add("AAPL"), True, None),
        # Neither a slow check that ages the quotes nor the shared order limit may cost an exit its turn forever.
        ("slow", lambda broker: broker.halted.add("AAPL") or setattr(broker, "eligibility_seconds", 5), True, None),
        ("limited", lambda broker: broker.refused.add("AAPL"), True, None),
    ):
        limited = name == "limited"
        desk = _EngineFixture(directory / name, clock, symbols=("TQQQ", "SQQQ", "AAPL"), events=(event,),
                              **({"max_orders_per_minute": 1} if limited else {}))
        broker = desk.broker
        try:
            desk.trend(.006)
            desk.trend(.001, "AAPL")
            for _ in range(2):
                await desk.cycle("RESPONSE_RECORDED", "Entry failed")
                desk.advance(seconds=61 if limited else 0)
            require(set(broker.positions) == {"AAPL", "TQQQ"}, "The two holdings were not bought")
            if name == "unquoted":
                desk.advance(days=1)
            desk.trend(-.006)
            desk.trend(.001, "AAPL")
            disrupt(broker)
            if ended:
                desk.earnings.events_for_symbols = lambda _symbols: []
            if name in {"refused", "limited"}:
                await desk.cycle("RESPONSE_RECORDED", "The exit that the broker refuses was not sent")
            if name in {"slow", "limited"}:
                desk.advance(seconds=30)
                await desk.cycle("RISK_BLOCKED", f"A {name} exit was not held back")
                desk.advance(seconds=30)
            await desk.cycle("RESPONSE_RECORDED", f"A {name} stock blocked another exit")
            require((broker.orders[-1].symbol, broker.orders[-1].side) == ("TQQQ", "sell"), "The wrong holding was sold")
            if status is None:
                continue
            result = await desk.cycle(status, f"A {name} stock was not reported")
            require(all(reason.startswith("AAPL") for reason in result["reasons"]) and len(broker.orders) == 3,
                    f"The blocked stock was not named: {result}")
            broker.unquoted.clear()
            if name == "unquoted":
                await desk.cycle("RESPONSE_RECORDED", "Trading did not continue once the stock had a quote")
        finally:
            desk.close()


async def _engine_unknown_order(directory: Path, clock: list) -> None:
    from dataclasses import replace

    from grande_alpha.broker.base import BrokerError
    from grande_alpha.broker.robinhood_contract import _required_number
    from grande_alpha.domain.order_models import BrokerOrder
    from grande_alpha.execution.equity_execution import EquityOrderIntent
    from grande_alpha.execution.mixed_engine import run_cycles
    from grande_alpha.execution.worker_ipc import failure_text

    # Stopping during a placement leaves it unknown: the broker may already have it.
    desk = _EngineFixture(directory / "stopped", clock)
    placing = asyncio.Event()

    async def hang(*_args):
        placing.set()
        await asyncio.Event().wait()

    async def unusable():
        _required_number(None, field="TQQQ quote price")

    try:
        try:
            await run_cycles(desk.engine, unusable)
        except BrokerError as error:
            with patch("grande_alpha.execution.worker_ipc.logging.error") as logged:
                require("TQQQ quote price" in failure_text("live session", error), "The reason a session ended was lost")
            require("robinhood_contract.py" in logged.call_args.args[-1], "The log lost the line that failed")
        desk.engine.arm()
        desk.trend(.006)
        desk.broker.place_order = hang
        cycle = asyncio.create_task(desk.cycle("STOPPED", "A stopped placement returned"))
        await asyncio.wait_for(placing.wait(), 5)
        cycle.cancel()
        await asyncio.gather(cycle, return_exceptions=True)
        require([row["state"] for row in desk.ledger.unresolved("FIXTURE-1234")] == ["unknown"],
                "A placement cancelled by Stop was not kept as unknown")
        require("CancelledError" in str(desk.receipts("mixed_failure")[0]), "The failure receipt omitted its cause")
    finally:
        desk.close()

    desk = _EngineFixture(directory / "unknown", clock)
    broker = desk.broker
    control = WorkerControlStore(directory / "unknown" / "grande_alpha.db")
    runtime = BrokerSessionRuntime(directory / "unknown", control=control)
    worker = SessionWorker(control, runtime)
    try:
        # A ticket reserved but never dispatched is released when the lease is retaken.
        stale = EquityOrderIntent("00000000-0000-4000-8000-000000000001", "TQQQ", "buy", "fixture",
                                  dollar_amount=10.0, created_at=clock[0])
        desk.ledger.reserve("FIXTURE-1234", "fixture", stale)
        desk.engine.stop()
        desk.engine.arm()
        require(not desk.ledger.unresolved("FIXTURE-1234"), "A never-sent ticket kept the account blocked")
        desk.trend(.006)
        broker.place_error = BrokerError("Order placement timed out; outcome is unknown")
        await desk.stops("A placement timeout was treated as a wait")
        broker.place_error = None
        pending = desk.ledger.unresolved("FIXTURE-1234")
        require([row["state"] for row in pending] == ["unknown"] and not broker.orders, "An uncertain placement was not kept")
        desk.engine.arm()
        await desk.stops("An unknown order did not block the next session")

        ref = pending[0]["ref"]
        approved = {"ref": ref, "phrase": f"RESOLVE {ref}"}

        async def blocked(payload, message):
            try:
                result = await worker.handle("resolve_order", payload)
            except (RuntimeError, ValueError):
                return
            require(result["resolved"] is False and bool(result["reasons"]), message)

        await blocked(approved, "Resolved an order without a reviewed account")
        control.review(account="FIXTURE-1234", scope_digest="fixture", candidate_path="fixture", authorization_path="fixture",
                       earnings_database="fixture", poll_seconds=5)
        listed = (await worker.handle("resolve_order", {}))["unresolved"]
        require([(row["ref"], row["state"], row["symbol"], row["side"]) for row in listed] == [(ref, "unknown", "TQQQ", "buy")],
                "Unresolved orders were not listed")
        await blocked(approved, "Resolved an order without a broker connection")
        runtime.broker = broker
        await blocked({**approved, "phrase": "RESOLVE"}, "Resolved an order without the exact phrase")
        await blocked(approved, "Resolved an order the broker may not list yet")
        desk.advance(minutes=5)
        running = control.start("fixture", expected_generation=control.current().generation)
        await blocked(approved, "Resolved an order while trading was running")
        control.stop(expected_generation=running.generation)
        candidate = BrokerOrder("maybe", "TQQQ", "buy", "rejected", None, 200.0, None, clock[0] - timedelta(minutes=5), {}, (), 0.0)
        for orders in ([candidate], [replace(candidate, created_at=None)],
                       [replace(candidate, state="queued", created_at=clock[0] - timedelta(days=1))],
                       [replace(candidate, created_at=clock[0] - timedelta(minutes=7))],
                       [replace(candidate, symbol="SQQQ", raw={"ref_id": ref})]):
            broker.orders = orders
            await blocked(approved, "Resolved an order the broker may hold")
        broker.orders = [replace(candidate, side="sell"), replace(candidate, created_at=clock[0] - timedelta(days=1), order_id="old")]
        broker.reported = {"TQQQ": 2.5}
        await blocked(approved, "Resolved an order despite unexplained holdings")
        broker.reported = None
        require(len(desk.ledger.unresolved("FIXTURE-1234")) == 1, "A refusal changed the durable record")
        used = desk.ledger.daily_usage("FIXTURE-1234", "2026-11-04")
        result = await worker.handle("resolve_order", approved)
        require(result["resolved"] is True and not desk.ledger.unresolved("FIXTURE-1234"), f"Resolution failed: {result}")
        require(used["orders"] == 1 and desk.ledger.daily_usage("FIXTURE-1234", "2026-11-04") == used,
                "A resolved order no longer counts toward daily limits")
        require(len(desk.receipts("mixed_order_resolved")) == 1, "Resolution was not audited")
        await blocked(approved, "Resolved an order twice")
        broker.orders = []
        desk.engine.arm()
        desk.trend(.006)
        broker.behind = timedelta(minutes=2)
        await desk.cycle("RESPONSE_RECORDED", "A resolved order, or a computer clock ahead of the broker, blocked trading")
        await desk.cycle("NO_TICKET", "An order with our reference was not reconciled")
        require(len(desk.receipts("mixed_clock_skew")) == 1, "The clock difference was not reported exactly once")
    finally:
        await runtime.close()
        control.close()
        desk.close()


async def check_engine(directory: Path) -> None:
    clock = [datetime(2026, 11, 4, 16, 0, tzinfo=UTC)]

    async def immediate(_seconds):
        return None

    modules = ("data.live_data", "execution.mixed_engine", "execution.session_runtime", "persistence.store")
    with contextlib.ExitStack() as patches:
        for name in modules:
            patches.enter_context(patch(f"grande_alpha.{name}.utc_now", new=lambda: clock[0]))
        patches.enter_context(patch("grande_alpha.execution.read_retry.asyncio", new=SimpleNamespace(sleep=immediate)))
        for scenario in (_engine_position, _engine_open_order, _engine_reads, _engine_missing_data, _engine_unknown_order):
            await scenario(directory, clock)


CHECKS = (
    check_inputs,
    check_records,
    check_stop,
    check_broker,
    check_transport,
    check_control,
    check_exit,
    check_history,
    check_engine,
    check_research,
    check_trades,
    check_paper,
    check_daily_research,
    check_decisions,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--executable", type=Path, help="Check the shipped worker instead of source scenarios")
    mode.add_argument("--source-worker", action="store_true", help="Check an isolated source child, including crash recovery")
    arguments = parser.parse_args()
    if arguments.executable or arguments.source_worker:
        check_worker(arguments.executable.resolve() if arguments.executable else None)
        return 0
    from grande_alpha.desktop.startup_check import check_desktop
    require(check_desktop()["ok"], "Desktop startup failed")
    print("PASS desktop startup, narrow setup and empty journal; no worker or AI", flush=True)
    with tempfile.TemporaryDirectory(prefix="ga-acceptance-") as scratch:
        for check in CHECKS:
            directory = Path(scratch) / check.__name__
            directory.mkdir()
            result = check(directory)
            if asyncio.iscoroutine(result):
                asyncio.run(result)
            print(f"PASS {check.__name__.removeprefix('check_')}", flush=True)
    print(f"{len(CHECKS) + 1} local acceptance scenarios passed; no broker connection, order, or model request.",
          flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
