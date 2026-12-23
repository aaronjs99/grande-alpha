"""Read-only report on the owner's past trades from Robinhood account-activity CSV exports."""

from __future__ import annotations

import argparse
import shutil
import textwrap
from pathlib import Path

from grande_alpha.data.robinhood_activity import read_activity
from grande_alpha.interfaces.cli.cli_table import format_table
from grande_alpha.interfaces.cli.parser_common import output_options
from grande_alpha.interfaces.cli.render import print_json
from grande_alpha.research.trade_history import (
    GROUPS,
    match_fifo,
    report_notes,
    report_table,
    save_closed_lots,
    trade_report,
)


def add_trade_command(commands) -> None:
    trades = commands.add_parser(
        "trades",
        help="Report realized results from Robinhood account-activity CSV exports",
        description="Read your own Robinhood account-activity CSV exports and report FIFO realized "
        "results. The files stay unchanged; nothing is uploaded and no broker is contacted.",
    )
    trades.add_argument("csv", type=Path, nargs="+", metavar="CSV",
                        help="Exports of ONE account, ideally from its opening; overlapping dates are counted once")
    trades.add_argument("--by", choices=GROUPS, default="symbol", help="Group results (default: symbol)")
    trades.add_argument("--lots-csv", type=Path, metavar="NEW_FILE",
                        help="Also save the closed lots to a new CSV; never overwrites")
    output_options(trades)
    trades.set_defaults(func=command_trades)


def command_trades(args: argparse.Namespace) -> int:
    activity = read_activity(args.csv)
    history = match_fifo(activity)
    report = trade_report(activity, history, args.by)
    if args.json:
        print_json(report)
    else:
        headers, rows = report_table(report)
        if rows:
            print(format_table(headers, rows, args.width) + "\n")
        width = max(54, args.width or shutil.get_terminal_size((120, 30)).columns)
        for note in report_notes(report):
            print(textwrap.fill(note, width, subsequent_indent="    " if note.startswith(" ") else "  "))
    if args.lots_csv is not None:  # last, so a failed save still leaves the report
        saved = save_closed_lots(history, args.lots_csv)
        if not args.json:
            print(f"Saved {saved} closed lots to {args.lots_csv}.")
    return 0
