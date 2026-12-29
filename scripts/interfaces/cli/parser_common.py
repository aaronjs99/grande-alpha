"""Argument helpers shared by CLI command groups."""

from __future__ import annotations

import argparse
from pathlib import Path

from grande_alpha.strategy.registry import STRATEGY_NAMES


def output_options(parser: argparse.ArgumentParser, *, compact: bool = False) -> None:
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON")
    parser.add_argument("--width", type=int, help="Wrap the table to this terminal width")
    if compact:
        parser.add_argument("--compact", action="store_true", help="Hide per-failure guidance")


def source_options(
    parser: argparse.ArgumentParser,
    *,
    evidence: bool = False,
) -> None:
    source_choices = ["demo", "csv", "alpaca", "remote", "full-daily"]
    if not evidence:
        source_choices.append("cache")
        parser.add_argument("--dataset", type=Path, help="Cached 1m or 5m history JSON for --source cache")
    parser.add_argument(
        "--source",
        choices=tuple(source_choices),
        default="demo",
        help="Research dataset source; demo is deterministic and never promotion-eligible",
    )
    parser.add_argument("--days", type=int, help="Calendar lookback")
    parser.add_argument("--csv", type=Path, help="Aligned QQQ/TQQQ/SQQQ CSV; timestamps need a UTC offset (or Z) or epoch seconds")
    parser.add_argument(
        "--manifest",
        type=Path,
        help="Provenance manifest; mandatory for CSV Evidence Lab runs",
    )
    parser.add_argument("--interval", default="1m", help="CSV or remote interval, such as 5s, 1m, 5m, 60m")
    parser.add_argument("--acknowledge-community-data", action="store_true")
    parser.add_argument("--allow-market-data", action="store_true",
                        help="Allow this history download")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--strategy", choices=sorted(STRATEGY_NAMES))
    selection.add_argument("--strategy-file", type=Path, help="Exact shared ETF strategy profile (JSON)")
    parser.add_argument("--session", choices=("regular_hours", "extended_hours", "all_day_hours"))
    parser.add_argument("--order-type", choices=("market", "limit"))
    parser.add_argument("--time-in-force", choices=("gfd", "gtc"))
    parser.add_argument("--starting-cash", type=float)
    parser.add_argument("--order-notional", type=float)
    parser.add_argument("--note", default="", help="Audit note saved with the research receipt")
