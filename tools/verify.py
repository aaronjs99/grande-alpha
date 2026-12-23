"""Local acceptance: python tools/verify.py [--source-worker | --executable PATH].

Only disposable data and synthetic/fake services are used. No pytest or CI is required.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from grande_alpha.configuration.json_inputs import load_json
from grande_alpha.execution.candidate_profile import (
    candidate_template,
    save_candidate_document,
    validate_candidate,
)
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


def check_inputs(directory: Path) -> None:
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


def check_stop(directory: Path) -> None:
    path = directory / "control.db"
    control = WorkerControlStore(path)
    try:
        rejected(lambda: control.start("unreviewed"))
        reviewed = control.review(account="fixture", scope_digest="fixture-scope", candidate_path="fixture.json",
                                  authorization_path="fixture-permit.json", earnings_database="fixture.db", poll_seconds=5)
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
                         equity_scan=empty, connected=lambda: True, changed=lambda _snapshot: None,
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


async def check_exit(directory: Path) -> None:
    from grande_alpha.ui.session_window import SessionWindow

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
    with patch("grande_alpha.research.paper.journal.os.replace", side_effect=OSError("Interrupted export")):
        rejected(lambda: save_journal_csv(journal, target, overwrite=True), (OSError,))
    require(target.read_bytes() == original, "Interrupted export destroyed the prior file")
    return read_journal(path, session_id=paper["session_id"])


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
            await window._start_paper()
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
            comparison.reject()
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

    def broken(reason, change=lambda rows: rows, *, interval="1d", downloaded=evening):
        target = save_history(directory / "broken.json", change(list(frames)), downloaded, interval)
        try:
            load_daily(target, now=evening)
        except ValueError as error:
            require(reason in str(error), f"Daily history was rejected for another reason: {error}")
        else:
            raise AssertionError(f"Daily history was accepted: {reason}")

    def reprice(index, **values):
        def change(rows):
            rows[index] = replace(rows[index], tqqq=replace(rows[index].tqqq, **values))
            return rows
        return change

    def split(rows):
        return rows[:200] + [replace(row, tqqq=replace(row.tqqq, **{
            name: getattr(row.tqqq, name) / 2 for name in ("open", "high", "low", "close")})) for row in rows[200:]]

    broken("possible unadjusted split", split)
    broken("nonpositive price", reprice(100, close=-1.0))
    broken("outside its high-low range", reprice(100, high=1.0))
    broken("duplicated or out of order", lambda rows: rows[:100] + rows[99:])
    broken("duplicated or out of order", lambda rows: [*rows[:100], rows[101], rows[100], *rows[102:]])
    broken("1 trading sessions are missing", lambda rows: rows[:100] + rows[101:])
    broken("at least 252", lambda rows: rows[:251])
    broken("needs 1d bars", interval="1m")
    broken("later than its download time", downloaded=evening - timedelta(days=9))
    broken("in the future", downloaded=evening + timedelta(days=9))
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


CHECKS = (
    check_inputs,
    check_records,
    check_stop,
    check_broker,
    check_exit,
    check_history,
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
