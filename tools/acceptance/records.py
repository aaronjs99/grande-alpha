"""Command inputs, saved documents, worker permission and the Stop record."""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

from grande_alpha.configuration.json_inputs import load_json
from grande_alpha.execution.candidate_profile import (
    candidate_template,
    save_candidate_document,
    validate_candidate,
)
from grande_alpha.execution.worker_control import WorkerControlStore, WorkerPermission
from grande_alpha.persistence.store import AuditStore

from .common import rejected, require


def _check_launcher(directory: Path) -> None:
    """The launcher must hand named options to its tools; stubs replace the real build and install."""
    shell = shutil.which("powershell") or shutil.which("pwsh")
    if shell is None:
        print("SKIP launcher options: PowerShell is not installed here", flush=True)
        return
    root, windows = Path(__file__).resolve().parents[2], directory / "scripts" / "windows"
    windows.mkdir(parents=True)
    shutil.copy(root / "grande.ps1", directory)
    shutil.copy(root / "scripts/windows/runtime.ps1", windows)
    (windows / "build.ps1").write_text("param([string]$PythonExecutable, [switch]$PreparedEnvironment)\n"
                                       'Write-Host "$PythonExecutable|$PreparedEnvironment"\nexit 0\n', encoding="ascii")
    (windows / "install.ps1").write_text('param([switch]$Packaged)\nWrite-Host "$Packaged"\nexit 0\n', encoding="ascii")

    def launch(*arguments):
        result = subprocess.run([shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(directory / "grande.ps1"),
                                 *arguments], capture_output=True, text=True, errors="replace", timeout=60)
        return result.returncode, result.stdout.strip()

    # Fixed text: PowerShell and Python use different code pages for a folder name with accents.
    python = "C:\\a folder\\python.exe"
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

    from grande_alpha.execution.worker_status import disconnected_worker_status

    # A research command creates this database too, before any worker has run.
    AuditStore(directory / "research" / "grande_alpha.db").close()
    require(disconnected_worker_status(directory / "research") == disconnected_worker_status(directory / "unused"),
            "Research records looked like an unreadable live session")

    from grande_alpha.execution.equity_ledger import EquityLedger

    # Version 0.17 kept orders in a file of its own. An empty one is no obstacle; records must be imported.
    legacy, audit = EquityLedger(directory / "equity_v1.db"), AuditStore(directory / "grande_alpha.db")
    try:
        EquityLedger(audit)
        legacy.acquire_lease("fixture", "0.17", now=datetime.now(UTC))
        rejected(lambda: EquityLedger(audit))
    finally:
        legacy.close()
        audit.close()

    from grande_alpha.interfaces.cli.config_cli import command_config_show, command_config_upgrade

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
    with contextlib.redirect_stdout(io.StringIO()) as shown:
        command_config_upgrade(SimpleNamespace(path=saved, json=False))
    require("already current" in shown.getvalue(), "Upgrading a current configuration said that none exists")
    for damaged in ({"live_trading_enabled": "yes"}, {"other": True}, []):
        saved.write_text(json.dumps({**current, "broker": damaged}), encoding="utf-8")
        rejected(lambda: load_config(saved))
    saved.write_text(json.dumps({"cadence_version": 6, "poll_seconds": 2.0, **retired}), encoding="utf-8")
    original = saved.read_bytes()
    try:
        load_config(saved)
    except RuntimeError as error:
        require("grande.ps1 cli config upgrade" in str(error), "The upgrade hint names a command that setup leaves off PATH")
    require(upgrade_config(saved).read_bytes() == original and load_config(saved).data.poll_seconds == 2
            and "broker" not in load_json(saved, max_bytes=65_536), "An old flat configuration did not upgrade")

    # A second losing day earns its own pause, and an acknowledgement given on that day holds.
    audit = AuditStore(directory / "pause.db")
    try:
        for pnl in (0.0, 10 * 50.74 - 10 * 51.24):  # A loss of exactly $5, which binary numbers miss by a hair.
            exact = audit.record_mixed_daily_pnl(
                "exact", "2026-11-04", pnl, 5.0, scope_digest="fixture", recovery_delay=None, recovery_unit="manual",
                observed_at=datetime(2026, 11, 4, 17, tzinfo=UTC))
        require(exact["loss_latched"], "A loss of exactly the limit did not stop buying")

        def paused(unit, delay, day, hour, pnl):
            return audit.record_mixed_daily_pnl(
                unit, f"2026-11-0{day}", pnl, 5.0, scope_digest="fixture", recovery_delay=delay, recovery_unit=unit,
                carry_previous_observation=True, observed_at=datetime(2026, 11, day, hour, tzinfo=UTC))["recovery_blocked"]

        for recovery in (("hours", 48), ("manual", None)):
            for day, pnl in ((4, 0.0), (4, -5.0), (5, -10.0)):
                paused(*recovery, day, 17, pnl)
        require([paused("hours", 48, day, 18, -10.0) for day in (6, 9)] == [True, False], "A second loss stop lost its delay")
        audit.acknowledge_loss_recovery("manual", observed_at=datetime(2026, 11, 5, 18, tzinfo=UTC))
        paused("manual", None, 5, 19, -10.0)
        require(not paused("manual", None, 6, 18, -10.0), "An acknowledged loss pause came back")
    finally:
        audit.close()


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
