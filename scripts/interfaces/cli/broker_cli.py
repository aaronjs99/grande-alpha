"""Read-only broker contract inspection and sign-in removal from the command line."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from grande_alpha.configuration.config import data_dir
from grande_alpha.execution.process_lock import ProcessLock


def add_broker_commands(root_commands) -> None:
    broker = root_commands.add_parser("broker", help="Inspect the broker contract or forget its stored sign-in")
    commands = broker.add_subparsers(dest="broker_command", required=True)
    inspect = commands.add_parser(
        "inspect", help="Inspect MCP tool schemas and descriptions; no orders or account reads"
    )
    inspect.add_argument("--connect", action="store_true")
    inspect.add_argument("--authenticate", action="store_true")
    inspect.add_argument("--tool", action="append", help="Include full metadata for this tool; repeatable")
    inspect.add_argument("--full", action="store_true", help="Include all metadata (potentially very large)")
    inspect.set_defaults(func=command_engine_inspect)
    forget = commands.add_parser(
        "forget", help="Remove the stored Robinhood sign-in from this computer; the worker must be closed"
    )
    forget.set_defaults(func=command_broker_forget)


async def inspect_broker_contract(broker: Any, *, timeout: float = 30.0) -> dict[str, Any]:
    """List provider tools without reading accounts or invoking order operations."""
    try:
        async with asyncio.timeout(timeout):
            await broker.connect()
            return broker.tool_contract_snapshot()
    finally:
        async with asyncio.timeout(timeout):
            await broker.disconnect()


def command_broker_forget(_args: Any) -> int:
    from grande_alpha.broker.oauth import CredentialTokenStorage

    lock = ProcessLock(data_dir() / "app.lock")
    if not lock.acquire():
        raise RuntimeError("The local worker is running; use session shutdown, then forget the sign-in")
    # A refresh in another command would save the sign-in again after it was removed.
    sign_in = ProcessLock(data_dir() / "sign-in.lock")
    try:
        if not sign_in.acquire():
            raise RuntimeError("Another GRANDE Alpha command is renewing the sign-in; try again in a moment")
        removed = CredentialTokenStorage().clear()
    finally:
        sign_in.release()
        lock.release()
    print(json.dumps({
        "stored_sign_in_removed": removed, "provider_access_revoked": False, "orders_cancelled": False,
        "next_step": "Also remove GRANDE Alpha's access in your Robinhood account settings.",
    }, indent=2))
    return 0


def command_engine_inspect(args: Any) -> int:
    from grande_alpha.broker import RobinhoodMCPBroker

    if not args.connect:
        raise ValueError("Pass --connect to authorize MCP metadata inspection")
    broker = RobinhoodMCPBroker(allow_interactive_auth=args.authenticate)
    snapshot = asyncio.run(inspect_broker_contract(broker, timeout=300 if args.authenticate else 30))
    snapshot["total_tools"] = len(snapshot["tools"])
    if args.tool:
        wanted = set(args.tool)
        unknown = wanted - {tool["name"] for tool in snapshot["tools"]}
        if unknown:
            raise ValueError(f"Unknown MCP tools: {', '.join(sorted(unknown))}")
        snapshot["tools"] = [tool for tool in snapshot["tools"] if tool["name"] in wanted]
    elif not args.full:
        snapshot["tools"] = [{"name": tool["name"]} for tool in snapshot["tools"]]
    print(json.dumps(snapshot, indent=2, allow_nan=False))
    return 0
