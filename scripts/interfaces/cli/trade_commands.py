"""Read-only report on past trades: Robinhood account-activity CSV exports, or GRANDE's own live fills."""

from __future__ import annotations

import argparse
import shutil
import textwrap
from pathlib import Path

from grande_alpha.configuration.config import data_dir
from grande_alpha.data.robinhood_activity import read_activity
from grande_alpha.interfaces.cli.cli_table import format_table
from grande_alpha.interfaces.cli.parser_common import output_options
from grande_alpha.interfaces.cli.render import print_json
from grande_alpha.research.live_trades import live_trades
from grande_alpha.research.trade_history import (
    GROUPS,
    match_fifo,
    qqq_closes,
    report_notes,
    report_table,
    save_closed_lots,
    trade_report,
)


def add_trade_command(commands) -> None:
    trades = commands.add_parser(
        "trades",
        help="Report realized results of GRANDE's live trades or of Robinhood account-activity CSV exports",
        description="Report FIFO realized results of GRANDE's own live trades or, given files, of your "
        "Robinhood account-activity CSV exports. Files stay unchanged; nothing is uploaded and no broker is contacted.",
    )
    trades.add_argument("csv", type=Path, nargs="*", metavar="CSV",
                        help="Exports of ONE account, ideally from its opening; overlapping dates are counted once. "
                        "Without files: GRANDE's own live trades")
    trades.add_argument("--by", choices=GROUPS, default="symbol", help="Group results (default: symbol)")
    trades.add_argument("--lots-csv", type=Path, metavar="NEW_FILE",
                        help="Also save the closed lots to a new CSV; never overwrites")
    trades.add_argument("--prices", type=Path, metavar="FILE",
                        help="File from `research daily download`: also show what the same money would have made in QQQ")
    output_options(trades)
    trades.set_defaults(func=command_trades)


def command_trades(args: argparse.Namespace) -> int:
    if args.csv:
        activity, costs = read_activity(args.csv), None
        history = match_fifo(activity)
    else:
        activity, history, costs = live_trades(data_dir() / "grande_alpha.db")
    report = trade_report(activity, history, args.by, None if args.prices is None else qqq_closes(args.prices), costs)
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
