"""Command-line client for the user-started local session worker."""

from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from grande_alpha.configuration.config import data_dir
from grande_alpha.execution.candidate_profile import candidate_template, check_live_rule
from grande_alpha.execution.session_worker import EXIT_ANSWER_SECONDS
from grande_alpha.execution.situation import ALONE
from grande_alpha.execution.worker_control import MAX_POLL_SECONDS, MIN_POLL_SECONDS
from grande_alpha.execution.worker_ipc import LocalControlClient, LocalControlError, WorkerNotRunning
from grande_alpha.execution.worker_process import launch_worker
from grande_alpha.execution.worker_status import (
    current_worker_status,
    disconnected_worker_status,
    outdated_worker,
    saved_live_session,
    stop_existing_worker,
)
from grande_alpha.strategy.registry import DEFAULT_LIVE_STRATEGY, load_strategy

POLL_HELP = f"Seconds between checks, {MIN_POLL_SECONDS} to {MAX_POLL_SECONDS} (default 5)"


def add_session_commands(root_commands) -> None:
    session = root_commands.add_parser("session", help="Control the mixed stock/ETF trading worker")
    commands = session.add_subparsers(dest="session_command", required=True)
    candidate = commands.add_parser(
        "candidate-template", help="Print an unfilled mixed stock/ETF scope; grants nothing"
    )
    candidate.add_argument("--strategy-file", type=Path, help="Include the selected ETF profile in a new, unapproved setup")
    candidate.set_defaults(func=command_candidate_template)

    stop = commands.add_parser(
        "stop", help="Durably block new worker orders; does not claim broker cancellation"
    )
    stop.set_defaults(func=command_worker_stop)
    status = commands.add_parser(
        "status", help="Read worker status, or read-only local intent if the worker is unreachable"
    )
    status.set_defaults(func=command_worker_control)

    connect = commands.add_parser("connect", help="Start the hidden worker and connect its broker session")
    connect.add_argument("--authenticate", action="store_true", help="Permit interactive broker login")
    connect.set_defaults(func=command_worker_control)

    resume = commands.add_parser(
        "resume", help="Interactively restart the worker and continue its saved live trading session"
    )
    resume.set_defaults(func=command_worker_resume)

    review = commands.add_parser("review", help="Review exact autonomous candidate and broker account")
    review.add_argument("--candidate", required=True)
    review.add_argument("--authorization", required=True)
    review.add_argument("--earnings-database", required=True)
    review.add_argument("--poll-seconds", type=float, default=5.0, help=POLL_HELP)
    review.set_defaults(func=command_worker_control)

    for name, description in (
        ("authorize", "Interactively approve the exact reviewed scope"),
        ("start", "Start an already reviewed and approved worker session"),
        ("revoke", "Interactively revoke exact account authorization"),
        ("recovery-ack", "Acknowledge manual loss recovery without resetting daily losses"),
        ("shutdown", "Stop trading and close the hidden worker"),
    ):
        command = commands.add_parser(name, help=description)
        command.set_defaults(func=command_worker_control)

    resolve = commands.add_parser(
        "resolve-order", help="List uncertain orders, or settle one with a typed phrase"
    )
    resolve.add_argument("ref", nargs="?", help="Order reference; omit to list unresolved orders")
    resolve.set_defaults(func=command_resolve_order)

    run = commands.add_parser("run", help="Interactively review, authorize, and start the shared worker")
    run.add_argument("--candidate", required=True, help="Mixed stock/ETF candidate JSON")
    run.add_argument("--authorization", required=True, help="Exact-scope authorization path")
    run.add_argument("--earnings-database", required=True, help="Earnings observation database")
    run.add_argument("--poll-seconds", type=float, default=5.0, help=POLL_HELP)
    run.set_defaults(func=command_worker_run)


def add_research_mcp_command(research_commands) -> None:
    research_mcp = research_commands.add_parser(
        "mcp", help="Opt into the current worker's separate research-only MCP connection"
    )
    commands = research_mcp.add_subparsers(dest="research_mcp_command", required=True)
    for name in ("status", "enable", "disable"):
        commands.add_parser(name).set_defaults(func=command_research_mcp)


def add_paper_command(research_commands) -> None:
    paper = research_commands.add_parser("paper", help="Virtual ETF session on the local worker")
    commands = paper.add_subparsers(dest="paper_command", required=True)
    start = commands.add_parser("start", help="Start an ETF demo or use an already connected quote feed")
    start.add_argument("--strategy-file", type=Path, required=True)
    start.add_argument("--source", choices=("demo", "broker_quotes"), default="demo")
    start.add_argument("--starting-cash", required=True)
    start.add_argument("--order-notional", required=True)
    start.set_defaults(func=command_paper)
    for name in ("status", "stop"):
        commands.add_parser(name).set_defaults(func=command_paper)


def command_paper(args) -> int:
    if args.paper_command == "start":
        from grande_alpha.research.paper.ledger import validate_paper_settings

        profile = load_strategy(args.strategy_file)
        validate_paper_settings(args.source, args.starting_cash, args.order_notional)
        payload = {"source": args.source, "initial_cash": args.starting_cash, "trade_cash": args.order_notional,
                   "loop_demo": False, "news_enabled": False, "social_enabled": False, "local_ai_enabled": False,
                   "local_ai_model": "", "strategy": profile.as_dict()}
        _show(_client(launch=args.source == "demo").request("research_paper_start", payload, timeout_seconds=60))
    elif args.paper_command == "status":
        _show(_client(launch=False).request("status", {}).get("research", {}))
    else:
        _show(_client(launch=False).request("research_paper_stop", {}))
    return 0


def _client(*, launch: bool) -> LocalControlClient:
    """Launching never recovers a saved live session; only `session resume` may."""
    target = data_dir()
    return launch_worker(target, recover_existing=False) if launch else LocalControlClient(target)


def _show(value: dict) -> None:
    if (value.get("last_cycle") or {}).get("failed"):  # Robinhood's own sentence is for the owner's screen, and an AI client may read this.
        cycle = value["last_cycle"]
        value = value | {"last_cycle": cycle | {"failed": {key: item for key, item in cycle["failed"].items() if key != "said"}}}
    print(json.dumps(value, indent=2, sort_keys=True, allow_nan=False))


def _show_status(status: dict) -> None:
    _show({**status, "worker_reachable": True, "status_source": "worker", "outdated": outdated_worker(status)})


def command_candidate_template(args) -> int:
    strategy = load_strategy(args.strategy_file) if args.strategy_file else DEFAULT_LIVE_STRATEGY
    check_live_rule(strategy)
    _show(candidate_template(strategy))
    return 0


def _approval(prompt: str, phrase: str) -> str:
    if not sys.stdin.isatty():
        raise RuntimeError("Approval requires an interactive terminal")
    print(prompt)
    entered = input(f"Type {phrase!r}: ").strip()
    if entered != phrase:
        raise RuntimeError("Approval was declined")
    return entered


def _review_payload(args) -> dict:
    return {
        "candidate_path": str(Path(args.candidate).resolve()),
        "authorization_path": str(Path(args.authorization).resolve()),
        "earnings_database": str(Path(args.earnings_database).resolve()),
        "poll_seconds": args.poll_seconds,
    }


def command_worker_run(args) -> int:
    """Review and approve an exact scope, then leave its worker running."""
    from grande_alpha.broker.oauth import SIGN_IN_SECONDS

    client = _client(launch=True)
    review = client.request("review", _review_payload(args), timeout_seconds=SIGN_IN_SECONDS)
    _show(review)
    phrase = f"AUTHORIZE {review['scope_digest']}"
    _approval(
        ("Approving also withdraws your earlier approval, which was for another setup, account or trading rule. "
         if review["replaces_approval"] else "") + "This approval permits real-money autonomous orders within the displayed account, symbols and limits, "
        f"with a check every {args.poll_seconds:g} seconds. {'' if review['can_buy'] else 'It buys nothing before it ends. '}"
        f"{f'Robinhood asks you about each order. {ALONE} ' if review.get('approvals_required') else ''}"
        "Stop or revoke remains available; broker orders already sent may still fill.",
        phrase,
    )
    client.request("authorize", {"phrase": phrase, "withdraw_earlier": review["replaces_approval"]})
    _show(client.request("start", {"scope_digest": review["scope_digest"],
                                   "expected_generation": review["generation"]}))
    return 0


def command_worker_resume(_args) -> int:
    """Recover a saved running session after a crash or restart, or report a live worker."""
    target = data_dir()
    try:
        status = LocalControlClient(target).request("status", {}, timeout_seconds=3)
    except (LocalControlError, OSError, TimeoutError):
        saved = saved_live_session(target)
        if not saved["running"]:
            raise RuntimeError("No saved live session is marked running; use session run") from None
        phrase = f"RESUME {saved['scope_digest']}"
        _approval(
            f"The saved session for account {saved['account']} continues real-money autonomous orders within "
            "its approved scope, after the permit, account lease and unresolved orders are checked.",
            phrase,
        )
        if saved_live_session(target) != saved:
            raise RuntimeError("The saved session changed during approval; check session status") from None
        status = launch_worker(target, recover_existing=True).request("status", {})
    _show_status(status)
    return 0 if status["running"] else 1


def command_worker_control(args) -> int:
    operation = args.session_command
    if operation == "status":
        client = _client(launch=False)
        try:
            status = client.request("status", {}, timeout_seconds=3)
        except (LocalControlError, OSError, TimeoutError) as error:
            _show(disconnected_worker_status(data_dir(), absent=isinstance(error, WorkerNotRunning)))
            return 1
        _show_status(status)
        return 0
    if operation in {"connect", "review"}:
        from grande_alpha.broker.oauth import SIGN_IN_SECONDS

        payload = {"authenticate": bool(args.authenticate)} if operation == "connect" else _review_payload(args)
        _show(_client(launch=True).request(operation, payload, timeout_seconds=SIGN_IN_SECONDS))
        return 0
    if operation == "authorize":
        client = _client(launch=False)
        scope = client.request("status", {})["scope_digest"]
        if not scope:
            raise RuntimeError("Review a setup first with session review")
        phrase = f"AUTHORIZE {scope}"
        _approval("Approve real-money autonomous orders for the reviewed scope.", phrase)
        _show(client.request("authorize", {"phrase": phrase}))
        return 0
    if operation == "start":
        client = _client(launch=False)
        status = current_worker_status(client)
        scope = status["scope_digest"]
        if not scope:
            raise RuntimeError("Review and approve a setup first with session review and session authorize")
        _show(client.request("start", {"scope_digest": scope,
                                        "expected_generation": status["generation"]}))
        return 0
    if operation == "revoke":
        client = _client(launch=False)
        account = client.request("status", {}).get("account")
        if not account:
            raise RuntimeError("No reviewed account is available to revoke")
        phrase = f"REVOKE {account}"
        _approval("Revoke the exact account authorization and stop the worker.", phrase)
        _show(client.request("revoke", {"phrase": phrase}))
        return 0
    if operation == "recovery-ack":
        _show(_client(launch=False).request("recovery_ack", {}))
        return 0
    if operation == "shutdown":
        _show(_client(launch=False).request("shutdown", {}, timeout_seconds=EXIT_ANSWER_SECONDS))
        return 0
    raise ValueError("Unsupported worker command")


def command_resolve_order(args) -> int:
    """Record an uncertain order as absent, or as the one that the owner recognises, after fresh broker checks; never cancels anything."""
    client = _client(launch=False)
    try:
        current_worker_status(client, timeout_seconds=3)
    except (LocalControlError, OSError, TimeoutError):
        raise RuntimeError("The local worker is not running or did not answer; run session connect first, "
                           "then session resolve-order") from None
    listed = client.request("resolve_order", {})
    if args.ref is None:
        _show(listed)
        return 0
    ticket = next((row for row in listed["unresolved"] if row["ref"] == args.ref), None)
    if ticket is None:
        raise ValueError("No unresolved order has that reference")
    _show(ticket)
    found = client.request("resolve_order", {"ref": args.ref}, timeout_seconds=90)
    if offer := found.get("offer"):
        _show(offer)
        phrase = f"TAKE {args.ref}"
        _approval("Only this order at your broker fits, and it alone explains what is held. If it is not one that you placed "
                  "yourself, it is the one that GRANDE sent. This records it so, and GRANDE then may sell what it bought.", phrase)
    elif found["reasons"]:  # No typed word could change that.
        _show(found)
        return 1
    else:
        phrase = f"RESOLVE {args.ref}"
        _approval(
            "Check your broker's own order history first. This records that the broker does not have the order "
            "shown, so trading can start again. It is refused if any broker order or holding could be this one, "
            "and the attempt still counts toward daily limits.",
            phrase,
        )
    result = client.request("resolve_order", {"ref": args.ref, "phrase": phrase} | ({"order_id": offer["order_id"]} if offer else {}),
                            timeout_seconds=90)
    _show(result)
    return 0 if result["resolved"] else 1


def command_worker_stop(_args) -> int:
    """Fence submissions even if the broker or worker control channel is unresponsive."""
    target = data_dir()
    with ThreadPoolExecutor(1) as beside:
        saved = beside.submit(stop_existing_worker, target)  # At once: a frozen worker finds it on disk when it wakes.
        try:
            result = LocalControlClient(target).request("stop", {}, timeout_seconds=8)
        except Exception as error:  # Windows pipe and credential errors share no common base class.
            result = {**saved.result(), "broker_cleanup_verified": False, "worker_response": str(error)}
    _show(result)
    return 0


def command_research_mcp(args) -> int:
    """Opt into the worker's separate research-only MCP mailbox."""
    client = _client(launch=False)
    if args.research_mcp_command == "status":
        _show(client.request("status", {}).get("research", {}))
    elif args.research_mcp_command in {"enable", "disable"}:
        _show(client.request(f"research_{args.research_mcp_command}", {}))
    else:
        raise ValueError("Unsupported research MCP command")
    return 0
