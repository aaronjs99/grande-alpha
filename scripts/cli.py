"""Command-line entry point for research and shared worker controls."""

from __future__ import annotations

import argparse
import json
import sys

from grande_alpha import __version__
from grande_alpha.configuration.config import data_dir
from grande_alpha.interfaces.cli.broker_cli import add_broker_commands
from grande_alpha.interfaces.cli.data_commands import add_data_commands
from grande_alpha.interfaces.cli.record_commands import add_record_commands
from grande_alpha.interfaces.cli.research_commands import add_research_commands
from grande_alpha.interfaces.cli.worker_cli import add_session_commands


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="grande-alpha-cli",
        description=(
            "GRANDE Alpha research and headless runtime. "
            "Live sessions require explicit limits and exact-scope authorization."
        ),
    )
    parser.add_argument("--version", action="version", version=f"GRANDE Alpha {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    add_broker_commands(commands)
    add_data_commands(commands)
    add_research_commands(commands)
    add_session_commands(commands)
    add_record_commands(commands)
    return parser


def _refusal(error: Exception) -> str:
    """The reason in plain words, also when Python itself found the fault."""
    if isinstance(error, FileNotFoundError) and error.filename:
        return f"The file {error.filename} does not exist"
    if isinstance(error, json.JSONDecodeError):
        return f"The file is not valid JSON: GRANDE cannot read line {error.lineno}"
    if isinstance(error, UnicodeDecodeError):
        return "The file is not text in UTF-8"
    if isinstance(error, EOFError):
        return "Nothing was typed"
    return str(error) or type(error).__name__


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        # A redirected Windows stdout uses the ANSI code page, which cannot hold every note or path.
        sys.stdout.reconfigure(errors="backslashreplace")
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        print(
            "Interrupted. Check Robinhood for existing orders and positions; interruption is not cancellation.",
            file=sys.stderr,
        )
        return 130
    except Exception as exc:
        print(f"ERROR: {_refusal(exc)}", file=sys.stderr)
        print(f"Local data directory: {data_dir()}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
