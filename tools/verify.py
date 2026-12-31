"""Local acceptance: python tools/verify.py [--source-worker | --executable PATH].

Only disposable data and synthetic/fake services are used. No pytest or CI is required.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# The packaging build runs this file with "python -I", which leaves its folder off the import path.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from acceptance.broker import check_broker, check_control, check_exit, check_transport
from acceptance.common import require
from acceptance.continuation import check_continuation
from acceptance.daily import check_daily_research, check_decisions
from acceptance.engine import check_engine
from acceptance.money import check_money
from acceptance.night import check_night
from acceptance.night_orders import check_night_orders
from acceptance.night_settling import check_night_settling
from acceptance.night_trading import check_night_trading
from acceptance.pages import check_pages
from acceptance.paper import check_paper, check_trades
from acceptance.phone import check_phone
from acceptance.preview import check_preview
from acceptance.records import check_inputs, check_records, check_stop
from acceptance.research import check_history, check_research
from acceptance.settling import check_settling
from acceptance.strategies import check_strategies
from acceptance.strategy_page import check_strategy_page
from acceptance.watch import check_watch
from acceptance.week import check_week
from acceptance.words import check_words
from acceptance.worker import check_worker

CHECKS = (
    check_inputs,
    check_records,
    check_stop,
    check_broker,
    check_transport,
    check_control,
    check_exit,
    check_history,
    check_engine,
    check_night,
    check_night_orders,
    check_night_settling,
    check_night_trading,
    check_week,
    check_money,
    check_settling,
    check_strategies,
    check_watch,
    check_research,
    check_trades,
    check_paper,
    check_pages,
    check_daily_research,
    check_decisions,
    check_phone,
    check_words,
    check_preview,
    check_strategy_page,
    check_continuation,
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
