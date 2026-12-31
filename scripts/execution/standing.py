"""Validate the broker capabilities used by delegated execution."""

from __future__ import annotations

ROBINHOOD_URL = "https://agent.robinhood.com/mcp/trading"
REQUIRED_TOOL_ARGUMENTS = {
    "get_accounts": frozenset(),
    "get_portfolio": frozenset({"account_number"}),
    "get_equity_quotes": frozenset({"symbols"}),
    "get_equity_tradability": frozenset({"account_number", "symbols"}),
    "get_equity_positions": frozenset({"account_number"}),
    "get_equity_orders": frozenset({"account_number"}),
    "review_equity_order": frozenset({"account_number", "symbol", "side", "type", "market_hours", "time_in_force"}),
    "place_equity_order": frozenset({"account_number", "symbol", "side", "type", "market_hours", "time_in_force", "ref_id"}),
}
# What the night needs beyond that. Without it the night rests and the day goes on.
_NIGHT_TICKET = frozenset({"account_number", "quantity", "limit_price", "market_hours"})
NIGHT_TOOL_ARGUMENTS = {
    "cancel_equity_order": frozenset({"account_number", "order_id"}),
    "review_equity_order": _NIGHT_TICKET,
    "place_equity_order": _NIGHT_TICKET,
}


class BrokerContractError(RuntimeError):
    """Operator message using only fixed capability/argument names, never raw provider data."""


def night_possible(broker: object) -> bool:
    """Whether Robinhood offers what an order at night needs, above all a way to cancel it."""
    try:
        validate_contract(broker, NIGHT_TOOL_ARGUMENTS)
    except BrokerContractError:
        return False
    return True


def validate_contract(broker: object, needed: dict[str, frozenset[str]] = REQUIRED_TOOL_ARGUMENTS) -> None:
    snapshot = broker.tool_contract_snapshot()
    if snapshot.get("server_url") != ROBINHOOD_URL:
        raise BrokerContractError("Delegated trading requires the supported Robinhood MCP endpoint")
    tools = snapshot.get("tools")
    if not isinstance(tools, list) or any(not isinstance(tool, dict) for tool in tools):
        raise BrokerContractError("Broker tool catalog is unavailable or malformed")
    by_name = {tool.get("name"): tool for tool in tools}
    if len(by_name) != len(tools):
        raise BrokerContractError("Broker tool catalog contains duplicate names")
    for name, arguments in needed.items():
        tool = by_name.get(name)
        schema = tool.get("inputSchema") if tool else None
        # MCP permits {type: object, additionalProperties: false} for no-argument
        # tools. Omitted properties differs from an explicitly invalid null value.
        properties = schema.get("properties", {}) if isinstance(schema, dict) else None
        if (not isinstance(properties, dict) or not arguments <= properties.keys()
                or schema.get("type", "object") != "object"):
            raise BrokerContractError(f"Broker capability {name} has a missing or incompatible input schema")
        required = schema.get("required", [])
        possible = set(arguments | REQUIRED_TOOL_ARGUMENTS.get(name, frozenset()))
        if name in {"review_equity_order", "place_equity_order"}:
            possible.update({"dollar_amount", "quantity", "limit_price"})
        if name in {"get_equity_orders", "get_equity_positions"}:
            possible.add("cursor")
        if not isinstance(required, list) or not set(required) <= possible:
            raise BrokerContractError(f"Broker capability {name} requires unsupported arguments")
        for argument in arguments:
            definition = properties[argument]
            expected_type = "array" if argument == "symbols" else "string"
            declared = definition.get("type") if isinstance(definition, dict) else None
            compatible = declared == expected_type or (
                isinstance(declared, list) and all(isinstance(item, str) for item in declared)
                and expected_type in declared and set(declared) <= {expected_type, "null"})
            if not compatible:
                raise BrokerContractError(f"Broker capability {name} changed the {argument} argument type")
