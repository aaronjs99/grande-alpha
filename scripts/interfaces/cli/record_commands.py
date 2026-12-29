from __future__ import annotations

import argparse
import json
from pathlib import Path

from grande_alpha import __version__
from grande_alpha.execution.process_lock import ProcessLock
from grande_alpha.interfaces.cli.cli_table import format_table
from grande_alpha.interfaces.cli.parser_common import output_options
from grande_alpha.interfaces.cli.render import print_json as _json
from grande_alpha.interfaces.cli.render import sandbox_metric_rows as _sandbox_metric_rows
from grande_alpha.interfaces.cli.trade_commands import add_trade_command
from grande_alpha.persistence.store import AuditStore, upgrade_execution_store


def add_record_commands(root_commands) -> None:
    records = root_commands.add_parser("records", help="Read local activity, notifications and reports")
    commands = records.add_subparsers(dest="records_command", required=True)
    upgrade = commands.add_parser(
        "upgrade-execution-store",
        help="Offline, backed-up upgrade of existing legacy execution records; stop the worker first",
    )
    upgrade.add_argument("--audit", type=Path, required=True, help="Existing audit database")
    upgrade.add_argument(
        "--legacy-equity", type=Path, required=True, help="Existing equity_v1 execution database"
    )
    upgrade.add_argument(
        "--backup-dir", type=Path, required=True, help="Directory to receive durable database snapshots"
    )
    upgrade.add_argument("--json", action="store_true")
    upgrade.set_defaults(func=command_execution_store_upgrade)

    notifications = commands.add_parser(
        "notifications", help="On-device persistent notification inbox; no email"
    )
    notifications.add_argument("--after", type=int, default=0)
    notifications.add_argument("--limit", type=int, default=100)
    notifications.add_argument("--unread", action="store_true")
    notifications.add_argument("--ack", type=int, help="Acknowledge one notification; never resumes trading")
    notifications.set_defaults(func=command_notifications)

    status = commands.add_parser("status", help="Show local permissions and evidence state")
    output_options(status)
    status.set_defaults(func=command_status)

    runs = commands.add_parser("runs", help="List saved sandbox runs or inspect one")
    runs.add_argument("--id", help="Complete sandbox run ID")
    runs.add_argument("--limit", type=int, default=20)
    output_options(runs)
    runs.set_defaults(func=command_runs)

    receipts = commands.add_parser("receipts", help="Show local audit receipts")
    receipts.add_argument("--limit", type=int, default=30)
    output_options(receipts)
    receipts.set_defaults(func=command_receipts)

    add_trade_command(commands)


def command_status(args: argparse.Namespace) -> int:
    """Summarize historical local records; session status comes from the worker."""
    store = AuditStore.read_existing()
    try:
        latest = store.research_promotion() if store is not None else None
        passes = (
            f"{sum(bool(gate.get('passed', False)) for gate in latest['gates'])}/{len(latest['gates'])}"
            if latest
            else "no"
        )
        rows = [
            ["Version", __version__, "Installed GRANDE Alpha Python package"],
            [
                "Latest historical receipt",
                latest["status"] if latest else "NONE",
                f"{passes} research checks; does not authorize trading",
            ],
            ["Local records", str(store.path) if store is not None else "Not initialized",
             "Use session status for the active worker" if store is not None else "No local records have been written"],
        ]
        if args.json:
            _json({row[0]: {"value": row[1], "explanation": row[2]} for row in rows})
        else:
            print(format_table(["Item", "Value", "Explanation"], rows, args.width))
        return 0
    finally:
        if store is not None:
            store.close()


def command_runs(args: argparse.Namespace) -> int:
    store = AuditStore.read_existing()
    try:
        if args.id:
            run = store.sandbox_run(args.id) if store is not None else None
            if run is None:
                raise ValueError("No sandbox run matches that complete run ID")
            if args.json:
                _json(run)
            else:
                print(f"Source: {run['data_source']}\nStrategy: {run['config'].get('strategy_name', 'not recorded')}")
                print(format_table(["Metric", "Value"], _sandbox_metric_rows(run["metrics"]), args.width))
                print("\nVirtual fills")
                print(
                    format_table(
                        ["Time", "Symbol", "Side", "Quantity", "Fill", "Realized P/L", "Reason"],
                        [
                            [
                                fill["filled_at"],
                                fill["symbol"],
                                fill["side"].upper(),
                                fill["quantity"],
                                fill["price"],
                                fill["realized_pnl"],
                                fill["reason"],
                            ]
                            for fill in run["fills"]
                        ],
                        args.width,
                    )
                )
            return 0
        runs = store.recent_sandbox_runs(args.limit) if store is not None else []
        if args.json:
            _json(runs)
            return 0
        rows = []
        if store is None:
            print("Local records have not been initialized.")
        for run in runs:
            metrics = json.loads(run["metrics_json"])
            rows.append(
                [
                    run["run_id"],
                    run["created_at"],
                    run["data_source"],
                    json.loads(run["config_json"]).get("strategy_name", "not recorded"),
                    f"{float(metrics.get('return_pct', 0)):+.2f}%",
                    metrics.get("round_trips", 0),
                ]
            )
        print(format_table(["Run", "Time", "Source", "Strategy", "Return", "Trades"], rows, args.width))
        return 0
    finally:
        if store is not None:
            store.close()


def command_receipts(args: argparse.Namespace) -> int:
    store = AuditStore.read_existing()
    try:
        receipts = store.recent_receipts(args.limit) if store is not None else []
        if args.json:
            _json(receipts)
        else:
            if store is None:
                print("Local records have not been initialized.")
            print(
                format_table(
                    ["Time", "Severity", "Category", "Summary"],
                    [
                        [value["created_at"], value["severity"], value["category"], value["summary"]]
                        for value in receipts
                    ],
                    args.width,
                )
            )
        return 0
    finally:
        if store is not None:
            store.close()


def command_notifications(args: argparse.Namespace) -> int:
    """Read or acknowledge the local notification inbox."""
    if type(args.after) is not int or args.after < 0 or type(args.limit) is not int or not 1 <= args.limit <= 1000:
        raise ValueError("Notification cursor and limit are invalid")
    store = AuditStore() if args.ack is not None else AuditStore.read_existing()
    try:
        if args.ack is not None:
            store.acknowledge_notification(args.ack)
        notifications = store.device_notifications(
            after_id=args.after,
            limit=args.limit,
            unread_only=args.unread,
        ) if store is not None else []
        print(json.dumps(notifications, indent=2))
        return 0
    finally:
        if store is not None:
            store.close()


def command_execution_store_upgrade(args: argparse.Namespace) -> int:
    """Upgrade two existing journals only while the worker's app lock is held here."""
    audit_path = Path(args.audit).resolve(strict=True)
    legacy_path = Path(args.legacy_equity).resolve(strict=True)
    if not audit_path.is_file() or not legacy_path.is_file():
        raise ValueError("Both execution journals must be existing files")
    if audit_path == legacy_path:
        raise ValueError("Upgrade requires two distinct source journals")
    lock = ProcessLock(audit_path.parent / "app.lock")
    if not lock.acquire(timeout_seconds=0):
        raise RuntimeError("Stop the local worker before upgrading the execution store")
    try:
        result = upgrade_execution_store(audit_path, legacy_path, backup_dir=Path(args.backup_dir))
    finally:
        lock.release()
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        print(f"Execution store upgraded. Audit backup: {result['audit_backup']}")
        print(f"Legacy equity backup: {result['equity_backup']}")
    return 0
