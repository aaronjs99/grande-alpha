"""Record research decisions and score them later. Never submits or suggests an order."""

from __future__ import annotations

import argparse
from pathlib import Path

from grande_alpha.interfaces.cli.cli_table import format_table
from grande_alpha.interfaces.cli.parser_common import output_options
from grande_alpha.interfaces.cli.render import print_json


def add_decision_commands(commands) -> None:
    decisions = commands.add_parser("decisions", help="Log decisions when made and score them later; never orders")
    decision_commands = decisions.add_subparsers(dest="decision_command", required=True)
    record = decision_commands.add_parser("record", help="Record one view now, stamped with this computer's clock")
    record.add_argument("--symbol", required=True)
    record.add_argument("--stance", required=True, choices=("long", "avoid"))
    record.add_argument("--benchmark", default="QQQ")
    record.add_argument("--confidence", type=float, help="Your own 0 to 1 estimate; stored, not used in scoring")
    record.add_argument("--note", default="")
    record_plan = decision_commands.add_parser("record-plan", help="Record the targets of a fresh `research portfolio plan` input")
    record_plan.add_argument("--input", type=Path, required=True)
    for parser, handler in ((record, command_record), (record_plan, command_record_plan)):
        parser.add_argument("--cost-bps", type=float, default=20.0, help="Assumed round-trip cost; default 20")
        parser.set_defaults(func=handler)
    score = decision_commands.add_parser("score", help="Score finished 1, 3, 5 and 10 session windows from a local price file")
    prices = score.add_mutually_exclusive_group(required=True)
    prices.add_argument("--dataset", type=Path, help="Saved QQQ/TQQQ/SQQQ history JSON")
    prices.add_argument("--csv", type=Path, help="date,symbol,open,close rows including the benchmark; "
                        "save it after the last session closed, with one price adjustment throughout")
    score.set_defaults(func=command_score)
    report = decision_commands.add_parser("report", help="After-cost results by source, symbol, stance and horizon")
    report.set_defaults(func=command_report)
    listing = decision_commands.add_parser("list", help="Show recorded decisions, newest first")
    listing.add_argument("--limit", type=int, default=20)
    listing.set_defaults(func=command_list)
    for parser in (record, record_plan, score, report, listing):
        output_options(parser)


def _path() -> Path:
    from grande_alpha.configuration.config import data_dir

    return data_dir() / "decision-outcomes.db"


def _record(args: argparse.Namespace, action) -> int:
    from grande_alpha.research.decision_outcomes import DecisionStore

    store = DecisionStore(_path())
    try:
        identifiers = action(store)
        rows = [row for row in store.decisions(1000) if row["id"] in identifiers]
    finally:
        store.close()
    if args.json:
        print_json({"recorded": rows, "authority_granted": False})
        return 0
    for row in rows:
        print(f"Recorded {row['stance']} {row['symbol']} at {row['recorded_at']}; "
              f"scoring starts at the {row['first_session']} open. ID {row['id']}")
    print("Research log only; no order was created." if rows else "The plan has no positive targets; nothing was recorded.")
    return 0


def command_record(args: argparse.Namespace) -> int:
    return _record(args, lambda store: [store.record(
        args.symbol, args.stance, benchmark=args.benchmark, cost_bps=args.cost_bps,
        confidence=args.confidence, note=args.note)])


def command_record_plan(args: argparse.Namespace) -> int:
    from grande_alpha.configuration.json_inputs import load_json

    request = load_json(args.input, max_bytes=8_000_000)
    return _record(args, lambda store: store.record_plan(request, cost_bps=args.cost_bps))


def command_score(args: argparse.Namespace) -> int:
    from grande_alpha.research.daily_prices import load_price_csv, load_session_prices
    from grande_alpha.research.decision_outcomes import DecisionStore

    if not _path().is_file():
        raise ValueError("No decisions have been recorded")
    ignored = 0
    if args.csv is not None:
        prices, digest, ignored = load_price_csv(args.csv)
    else:
        prices, digest = load_session_prices(args.dataset)
    store = DecisionStore(_path())
    try:
        result = {**store.score(prices, digest), "unfinished_price_rows_ignored": ignored}
    finally:
        store.close()
    if args.json:
        print_json(result)
        return 0
    print(f"Scored {result['scored']}; already scored {result['already_scored']}; not finished {result['pending']}; "
          f"missing prices {len(result['missing'])}; conflicts {len(result['conflicts'])}.")
    if ignored:
        print(f"Ignored {ignored} price rows for sessions unfinished when the file was saved.")
    rows = [[status, item["symbol"], item["horizon_sessions"], item["entry_session"], item["exit_session"]]
            for status, items in (("Missing price", result["missing"]), ("Conflict", result["conflicts"]))
            for item in items]
    if rows:
        print(format_table(["Issue", "Symbol", "Sessions", "Entry", "Exit"], rows, args.width))
    if result["conflicts"]:
        print("A conflict means this file disagrees with a saved score. The saved score was kept.")
    return 0


def command_report(args: argparse.Namespace) -> int:
    from grande_alpha.research.decision_outcomes import DecisionStore

    store = DecisionStore.read_existing(_path())
    if store is None:
        print_json(None) if args.json else print("No decisions have been recorded.")
        return 0
    try:
        report = store.report()
    finally:
        store.close()
    if args.json:
        print_json(report)
        return 0
    print(f"{report['decisions']} decisions; {report['scored_horizons']} scored windows, {report['pending']} not finished, "
          f"{report['finished_without_score']} finished without a score.")
    if report["rows"]:
        print(format_table(
            ["Source", "Symbol", "Stance", "Sessions", "Decisions", "Independent", "vs cash (bps)", "vs benchmark (bps)",
             "Right", "Worst (bps)", "Sample"],
            [[row["source"], row["symbol"], row["stance"], row["horizon_sessions"], row["decisions"],
              row["independent_windows"], f"{row['mean_vs_cash_bps']:+.1f}",
              f"{row['mean_vs_benchmark_bps']:+.1f} {row['benchmark']}", f"{row['right_direction_pct']:.0f}%",
              f"{row['worst_vs_cash_bps']:+.1f}", "Minimum met" if row["minimum_sample_met"] else "Too small"]
             for row in report["rows"]], args.width))
    print("\nLimits")
    for item in report["limitations"]:
        print(f"- {item}")
    print("Edge: not demonstrated. Operational recommendation: cash. This log grants no trading authority.")
    return 0


def command_list(args: argparse.Namespace) -> int:
    from grande_alpha.research.decision_outcomes import DecisionStore

    store = DecisionStore.read_existing(_path())
    if store is None:
        print_json([]) if args.json else print("No decisions have been recorded.")
        return 0
    try:
        rows = store.decisions(args.limit)
    finally:
        store.close()
    if args.json:
        print_json(rows)
        return 0
    print(format_table(["Time (UTC)", "Symbol", "Stance", "Source", "First session", "Scored", "Note"],
                       [[row["recorded_at"][:19], row["symbol"], row["stance"], row["source"], row["first_session"],
                         f"{row['scored_horizons']}/4", row["note"]] for row in rows], args.width))
    return 0
