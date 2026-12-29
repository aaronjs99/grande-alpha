"""The packaged or source worker as a real child process, with synthetic paper only."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import time
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from grande_alpha import __version__
from grande_alpha.execution.worker_ipc import LocalControlClient, LocalControlError
from grande_alpha.research.paper.journal import read_journal
from grande_alpha.strategy.registry import strategy_profile

from .common import PAPER, require
from .paper import check_journal


def check_worker(executable: Path | None) -> None:
    """Exercise only synthetic operations in an isolated child worker."""
    import keyring

    from grande_alpha.cli import main
    from grande_alpha.execution.worker_ipc import _TOKEN_SERVICE, _channel_id
    from grande_alpha.ui.session_window import SessionWindow

    if os.name == "nt":
        from keyring.backends.Windows import WinVaultKeyring
        keyring.set_keyring(WinVaultKeyring())
    if executable is not None:
        require(executable.is_file(), "Packaged executable is missing")
        answer = subprocess.run([executable.with_name("grande-alpha-cli.exe"), "--version"], capture_output=True, text=True, timeout=60)
        require(__version__ in answer.stdout, f"The packaged command line does not start: {answer.stderr}")
        packed = {path.name for path in executable.with_name("_internal").rglob("*")}
        require({"GPL-3.0.txt", "LGPL-3.0.txt", "Qt-third-party.txt", "OFL.txt", "light.ttf"} <= packed and "Qt6VirtualKeyboard.dll" not in packed,
                "The package lacks licence texts or the typeface, or holds a part that is offered under the GPL only")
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
            deadline = time.monotonic() + 90
            while True:
                current = status()
                if current["research"]["phase"] == "Demo complete":
                    break
                require(current["research"]["phase"] != "Error", "Packaged demo reported an error")
                require(time.monotonic() < deadline, "Packaged demo timed out")
                time.sleep(.5)
            paper = current["research"]["paper"]
            require(paper["fill_count"] == 12 and paper["closed_trades"] == 6, "Packaged demo fills are incomplete")
            require(not paper["active"] and paper["pending_count"] == 0 and paper["position_count"] == 0,
                    "Completed demo retained virtual orders or positions")
            journal = check_journal(directory, paper)
            shutdown()
            require(not launch()["research"]["running"], "Restart automatically resumed research")
            require(read_journal(directory / "agent-paper.db", session_id=paper["session_id"])["fills"] == journal["fills"],
                    "Restart lost saved fills")
            rule = strategy_profile("ema_momentum", fast_ema=7)

            def paper_cli(*args):
                out = io.StringIO()
                # Keep all parsed CLI commands on this test's private worker.
                with patch("grande_alpha.interfaces.cli.worker_cli._client", return_value=client), redirect_stdout(out):
                    require(main(["research", "paper", *args]) == 0, "Paper CLI failed")
                return json.loads(out.getvalue())

            file = directory / "profile.json"
            file.write_text(json.dumps(rule.as_dict()), encoding="utf-16")
            selected = paper_cli("start", "--strategy-file", str(file), "--starting-cash", "1000", "--order-notional", "100")
            require(selected["paper"]["strategy_fingerprint"] == rule.fingerprint,
                    "The child did not start the selected ETF strategy")
            deadline = time.monotonic() + 20
            while status()["research"]["paper"]["fill_count"] < 2:
                require(time.monotonic() < deadline, "ETF paper did not produce entries")
                time.sleep(.5)
            require(paper_cli("status")["paper"]["strategy_fingerprint"] == rule.fingerprint,
                    "The paper CLI reported a different strategy")
            stopped = paper_cli("stop")
            require(not stopped["running"] and not stopped["paper"]["active"], "Paper Stop failed")
            etf_session = read_journal(directory / "agent-paper.db", session_id=stopped["paper"]["session_id"])
            require(etf_session["session"]["strategy_profile"] == rule.as_dict()
                    and {fill["key"] for fill in etf_session["fills"]} <= {"equity:TQQQ", "equity:SQQQ"},
                    "The journal lost the ETF profile or mixed paper universes")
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
            print(f"PASS {label}: 12 fills, equity {paper['equity']}; custom ETF, journal/CSV, Stop, restart, crash, exit", flush=True)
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
