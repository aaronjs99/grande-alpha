"""Daily-history research commands. Local files only, except the explicit download."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from grande_alpha.configuration.atomic_files import write_text_atomic
from grande_alpha.interfaces.cli.cli_table import format_table
from grande_alpha.interfaces.cli.parser_common import output_options
from grande_alpha.interfaces.cli.render import print_json


def add_daily_commands(commands) -> None:
    daily = commands.add_parser("daily", help="Daily QQQ/TQQQ trend state and fixed-rule comparison; never orders")
    daily_commands = daily.add_subparsers(dest="daily_command", required=True)
    download = daily_commands.add_parser("download", help="Save QQQ/TQQQ/SQQQ daily history from Yahoo's unsupported endpoint")
    download.add_argument("--output", type=Path, help="New file to create; default is a dated file in local app data")
    download.add_argument("--allow-market-data", action="store_true", help="Permit this one download")
    download.add_argument("--acknowledge-community-data", action="store_true",
                          help="Accept unsupported community data whose accuracy and usage rights are unverified")
    download.set_defaults(func=command_daily_download)
    state = daily_commands.add_parser("state", help="Trend, volatility and drawdown at the last completed session")
    compare = daily_commands.add_parser("compare", help="Fixed trend rules against cash, buy-and-hold and same-exposure controls")
    for parser, handler in ((state, command_daily_state), (compare, command_daily_compare)):
        parser.add_argument("--dataset", type=Path, required=True, help="Saved 1d history JSON, or your own date,symbol,open,high,low,close .csv")
        output_options(parser)
        parser.set_defaults(func=handler)
    compare.add_argument("--output", type=Path, help="Also save the JSON report to this new file")


def _number(value: float | None, suffix: str = "", *, sign: bool = False) -> str:
    return "Not enough history" if value is None else f"{value:{'+' if sign else ''},.2f}{suffix}"


def _print_dataset(dataset: dict) -> None:
    print(f"Source: {dataset['source']}")
    print(f"Data: {dataset['sessions']} completed sessions, {dataset['start']} to {dataset['end']} | "
          f"dataset {dataset['dataset_hash'][:16]}")
    if dataset["dropped_unfinished_session"]:
        print(f"Ignored {dataset['dropped_unfinished_session']}: that session was unfinished when the file was saved")


def _print_limits(report: dict) -> None:
    print("\nLimits")
    for item in report["limitations"]:
        print(f"- {item}")
    print("Operational recommendation: cash. Not approved for live trading.")


def command_daily_download(args: argparse.Namespace) -> int:
    from grande_alpha.configuration.config import data_dir
    from grande_alpha.research.daily_prices import download_daily

    if not args.allow_market_data or not args.acknowledge_community_data:
        raise RuntimeError("Daily download needs --allow-market-data and --acknowledge-community-data; "
                           "no broker or account data is sent")
    path, history = asyncio.run(download_daily(args.output, data_dir() / "daily_history"))
    _print_dataset(history.summary())
    print(f"Saved: {path}")
    print(f'Next: research daily state --dataset "{path}"')
    return 0


def command_daily_state(args: argparse.Namespace) -> int:
    from grande_alpha.research.daily_prices import load_daily
    from grande_alpha.research.daily_regime import daily_state

    report = daily_state(load_daily(args.dataset))
    if args.json:
        print_json(report)
        return 0
    _print_dataset(report["dataset"])
    behind = report["completed_sessions_since"]
    print(f"As of the {report['as_of_session']} close" + (
        f". Out of date: {behind} later session(s) have completed." if behind else " (latest completed session)."))
    trend = report["trend"] or "Not enough history"
    print(format_table(["Metric", "Value"], [
        ["QQQ 20/50-day trend", trend + (", extended" if report["extended"] else "")],
        ["QQQ close", _number(report["qqq_close"])],
        ["QQQ vs 20-day mean", _number(report["qqq_above_20_day_mean_pct"], "%", sign=True)],
        ["QQQ vs 50-day mean", _number(report["qqq_above_50_day_mean_pct"], "%", sign=True)],
        ["TQQQ 20-day volatility", _number(report["tqqq_20_day_annual_volatility_pct"], "%")],
        ["TQQQ vs 20-day high", _number(report["tqqq_below_20_day_high_close_pct"], "%", sign=True)],
    ], args.width))
    _print_limits(report)
    return 0


def command_daily_compare(args: argparse.Namespace) -> int:
    from grande_alpha.research.daily_prices import load_daily
    from grande_alpha.research.daily_regime import compare_daily

    if args.output is not None and args.output.exists():
        raise FileExistsError(f"{args.output} already exists; choose a new file name")
    report = compare_daily(load_daily(args.dataset))
    if args.output is not None:
        write_text_atomic(args.output, json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n")
    if args.json:
        print_json(report)
        return 0
    _print_dataset(report["dataset"])
    assumptions = report["assumptions"]
    print(f"Decide at a close, trade at the next open, {assumptions['cost_bps_per_trade']:g} bps per traded dollar. "
          f"Measured open to open from {assumptions['first_trade_session']}.\n")
    print(format_table(
        ["Rule", "Annual return", "Volatility", "Max drawdown", "Exposure", "Turnover/yr"],
        [[row["rule"], _number(row["annual_return_pct"], "%", sign=True), _number(row["annual_volatility_pct"], "%"),
          _number(row["max_drawdown_pct"], "%"), _number(row["average_exposure_pct"], "%"),
          _number(row["annual_turnover"], "x")] for row in report["rules"]], args.width))
    print("\nDid the timing add anything over holding the same average exposure?")
    print(format_table(
        ["Rule", "Log excess/yr", "At 3x cost", "Positive blocks", "Adjusted p", "Conclusion"],
        [[row["rule"], _number(row["annual_log_excess_pct"], "%", sign=True),
          _number(row["annual_log_excess_3x_cost_pct"], "%", sign=True), f"{row['positive_blocks']}/{row['blocks']}",
          f"{row['adjusted_p_value']:.3f}", row["conclusion"]] for row in report["timing_tests"]], args.width))
    outcomes = report["outcomes"]
    print(f"\nTQQQ bought at the next open: first to touch +{outcomes['up_pct']:g}% or -{outcomes['down_pct']:g}% "
          f"within {outcomes['horizon_sessions']} sessions (past frequency, not a forecast)")
    print(format_table(
        ["QQQ trend", "Decisions", "Approx. independent", "Up first", "Down first", "Neither"],
        [[row["group"], row["decisions"], row["approximate_independent"],
          *(_number(row[name], "%") if row[name] is not None else "-" for name in ("up_pct", "down_pct", "neither_pct"))]
         for row in outcomes["rows"]], args.width))
    print("Windows overlap. A session touching both levels counts as down.")
    _print_limits(report)
    if args.output is not None:
        print(f"Report saved: {args.output}")
    return 0
