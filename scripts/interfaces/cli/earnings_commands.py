"""Terminal commands for earnings data collection and research screening."""

from __future__ import annotations

import argparse
import asyncio
import getpass
import json
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

from grande_alpha.configuration.config import data_dir
from grande_alpha.configuration.json_inputs import load_json
from grande_alpha.data.earnings import screen, template
from grande_alpha.data.earnings_feed import (
    AlphaVantageEarningsClient,
    EarningsObservationStore,
    delete_api_key,
    load_api_key,
    store_api_key,
)


def _announcement(value: str) -> datetime:
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError("write the time like 2026-10-29T16:30-04:00") from None


def add_earnings_commands(data_commands) -> None:
    earnings = data_commands.add_parser("earnings", help="Point-in-time earnings observations and screening")
    commands = earnings.add_subparsers(dest="earnings_command", required=True)
    template = commands.add_parser("template", help="Print the unfilled earnings research schema")
    template.set_defaults(func=command_earnings_template)

    screen = commands.add_parser("screen", help="Screen supplied events; not a backtest or trading signal")
    screen.add_argument("--input", required=True)
    screen.set_defaults(func=command_earnings_screen)

    fetch = commands.add_parser("fetch", help="Capture one raw Alpha Vantage earnings response")
    fetch.add_argument("--database", required=True)
    fetch.add_argument("--symbol", required=True)
    fetch.add_argument("--dataset", choices=("EARNINGS", "EARNINGS_ESTIMATES"), required=True)
    fetch.add_argument("--cache-hours", type=float, default=12.0)
    fetch.add_argument("--max-requests-24h", type=int, default=25)
    fetch.set_defaults(func=command_earnings_fetch)

    key_set = commands.add_parser("key-set", help="Store the API key with a hidden prompt")
    key_set.set_defaults(func=command_earnings_key_set)
    key_status = commands.add_parser("key-status", help="Report key presence without printing it")
    key_status.set_defaults(func=command_earnings_key_status)
    key_delete = commands.add_parser("key-delete", help="Remove the stored API key")
    key_delete.set_defaults(func=command_earnings_key_delete)

    report = commands.add_parser(
        "add-report", help="Enter a report, so that a live session allowed to trade the stock may buy it"
    )
    report.add_argument("--database", default=str(data_dir() / "earnings.db"),
                        help="Earnings database of the session (default: the one that the desktop uses)")
    report.add_argument("--symbol", required=True)
    report.add_argument("--announced-at", required=True, type=_announcement,
                        help="When the company published the report, with its UTC offset, "
                             "such as 2026-10-29T16:05-04:00")
    report.set_defaults(func=command_earnings_add_report)


def command_earnings_screen(args: argparse.Namespace) -> int:
    result = screen(load_json(Path(args.input), max_bytes=5_000_000))
    print(json.dumps(result, indent=2, allow_nan=False))
    return 2 if any(row["status"] == "INVALID_INPUT" for row in result["results"]) else 0


def command_earnings_template(args: argparse.Namespace) -> int:
    print(json.dumps(template(), indent=2))
    return 0


def command_earnings_fetch(args: argparse.Namespace) -> int:
    api_key, _source = load_api_key()
    with closing(EarningsObservationStore(Path(args.database))) as store:
        observation, cached, remaining = asyncio.run(
            store.fetch_cached(
                AlphaVantageEarningsClient(api_key),
                args.symbol,
                args.dataset,
                cache_age=timedelta(hours=args.cache_hours),
                max_requests_per_24h=args.max_requests_24h,
            )
        )
    summary = {key: value for key, value in observation.items() if key != "payload"}
    print(
        json.dumps(
            {
                **summary,
                "cached": cached,
                "remaining_local_requests_24h": remaining,
            },
            indent=2,
        )
    )
    return 0


def command_earnings_key_set(args: argparse.Namespace) -> int:
    store_api_key(getpass.getpass("Alpha Vantage API key (hidden): "))
    print(json.dumps({"configured": True, "storage": "windows_credential_manager"}, indent=2))
    return 0


def command_earnings_key_status(args: argparse.Namespace) -> int:
    try:
        _value, source = load_api_key()
    except RuntimeError:
        print(json.dumps({"configured": False}, indent=2))
        return 2
    print(json.dumps({"configured": True, "source": source}, indent=2))
    return 0


def command_earnings_key_delete(args: argparse.Namespace) -> int:
    delete_api_key()
    print(json.dumps({"configured_in_credential_manager": False}, indent=2))
    return 0


def command_earnings_add_report(args: argparse.Namespace) -> int:
    if not Path(args.database).is_file():
        raise ValueError(f"No earnings database at {args.database}")
    with closing(EarningsObservationStore(Path(args.database))) as store:
        event = store.add_report(args.symbol.upper(), args.announced_at, data_dir() / "market_v1.db")
    print(json.dumps({
        "stored": True, "symbol": event["symbol"], "announced_at": args.announced_at.isoformat(),
        "quarter_ended": event["actual_period"], "estimate": event["consensus_eps"], "result": event["actual_eps"],
        "price_before_report": round(event["reference_price"], 4),
        "price_after_report": round(event["post_price"], 4),
    }, indent=2))
    return 0
