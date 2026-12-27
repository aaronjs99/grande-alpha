"""Validate the reviewed mixed portfolio profile shared by desktop, phone and CLI."""

from __future__ import annotations

import json
from dataclasses import asdict, fields
from datetime import datetime, timedelta
from pathlib import Path

from grande_alpha.configuration.atomic_files import write_text_atomic
from grande_alpha.configuration.json_inputs import load_json
from grande_alpha.data.earnings import LIMITS, _number
from grande_alpha.domain.loss_recovery import validate_recovery
from grande_alpha.execution.equity_execution import EquityScope, symbol_valid
from grande_alpha.strategy.mixed_portfolio import ETFS, AllocationPolicy
from grande_alpha.strategy.registry import DEFAULT_LIVE_STRATEGY, StrategyProfile, parse_strategy

SESSION_FIELDS = (
    ("account_number", "Robinhood account number", "text"),
    ("allowed_symbols", "Allowed stock / ETF symbols", "symbols"),
    ("starts_at", "Starts at (with time zone)", "time"),
    ("expires_at", "Expires at (optional)", "time"),
    ("max_order_usd", "Dollars per order", "number"),
    ("max_exposure_usd", "Total exposure ($)", "number"),
    ("max_daily_notional_usd", "Daily traded amount ($), then only sales", "number"),
    ("max_daily_loss_usd", "Daily loss stop ($)", "number"),
    ("max_orders", "Orders per day, then only sales", "integer"),
    ("max_orders_per_minute", "Orders per minute", "integer"),
    ("max_spread_bps", "Maximum spread (basis points)", "number"),
    ("max_quote_age_seconds", "Maximum quote age (seconds)", "number"),
)


def candidate_template() -> dict:
    scope = {item.name: None for item in fields(EquityScope)}
    scope["allowed_symbols"] = []
    scope["loss_recovery_unit"] = "manual"
    return {
        "schema_version": 2,
        "strategy": DEFAULT_LIVE_STRATEGY.as_dict(),
        "scope": scope,
        "allocation_policy": asdict(AllocationPolicy()),
        "earnings_thresholds": {key: None for key in sorted(LIMITS)},
    }


def example_candidate() -> dict:
    """Illustrative values for one hour from now; never an account or symbol choice, or an approval."""
    now = datetime.now().astimezone().replace(microsecond=0)
    document = candidate_template()
    document["scope"] |= {
        "starts_at": now.isoformat(), "expires_at": (now + timedelta(hours=1)).isoformat(),
        "max_order_usd": 10, "max_exposure_usd": 100, "max_daily_notional_usd": 200, "max_daily_loss_usd": 5,
        "max_orders": 5, "max_orders_per_minute": 1, "max_spread_bps": 20, "max_quote_age_seconds": 8,
    }
    document["earnings_thresholds"] |= {"min_surprise_bps": 100, "min_momentum_bps": 20, "max_spread_bps": 20,
                                        "max_event_age_days": 3, "max_quote_age_seconds": 8}
    return document


def load_candidate(path: Path) -> tuple[EquityScope, AllocationPolicy, dict, StrategyProfile]:
    return validate_candidate(load_json(path, max_bytes=65_536))


def candidate_strategy(value: dict) -> StrategyProfile:
    if value["schema_version"] == 1:
        return DEFAULT_LIVE_STRATEGY
    return parse_strategy(value["strategy"])


def check_candidate_shape(value: dict) -> None:
    """Drafts use the same exact schema, with unfilled fields left as null."""
    version = value.get("schema_version") if isinstance(value, dict) else None
    keys = {"schema_version", "scope", "allocation_policy", "earnings_thresholds"}
    if version == 2:
        keys.add("strategy")
    if type(version) is not int or version not in (1, 2) or set(value) != keys:
        raise ValueError("Use a complete GRANDE setup of schema version 1 or 2")
    candidate_strategy(value)
    scope_fields = {item.name for item in fields(EquityScope)}
    if not isinstance(value["scope"], dict) or set(value["scope"]) != scope_fields:
        raise ValueError("Every mixed execution scope field must be supplied")
    policy_fields = {item.name for item in fields(AllocationPolicy)}
    if not isinstance(value["allocation_policy"], dict) or set(value["allocation_policy"]) != policy_fields:
        raise ValueError("Every allocation policy field must be supplied")
    if not isinstance(value["earnings_thresholds"], dict) or set(value["earnings_thresholds"]) != LIMITS:
        raise ValueError("Every earnings threshold must be supplied")


def validate_candidate(value: dict) -> tuple[EquityScope, AllocationPolicy, dict, StrategyProfile]:
    check_candidate_shape(value)
    raw_scope = value["scope"]
    try:
        starts_at = datetime.fromisoformat(raw_scope["starts_at"])
        expires_at = (datetime.fromisoformat(raw_scope["expires_at"])
                      if raw_scope["expires_at"] is not None else None)
    except (TypeError, ValueError) as exc:
        raise ValueError("Scope start and expiry must be ISO 8601 timestamps") from exc
    symbols = raw_scope["allowed_symbols"]
    if not isinstance(symbols, list):
        raise ValueError("allowed_symbols must be an explicit JSON list")
    scope = EquityScope(**{
        **raw_scope,
        "allowed_symbols": tuple(symbols),
        "starts_at": starts_at,
        "expires_at": expires_at,
    })
    scope.validate()
    raw_policy = value["allocation_policy"]
    policy = AllocationPolicy(**raw_policy)
    policy.validate()
    thresholds = value["earnings_thresholds"]
    for name, threshold in thresholds.items():
        _number(threshold, name, positive=True)
    return scope, policy, thresholds, candidate_strategy(value)


def check_candidate_entries(document: dict) -> bool:
    """Refuse entries that contradict each other; an unfilled field may stay empty. Returns whether none is."""
    check_candidate_shape(document)
    scope, symbols = document["scope"], document["scope"]["allowed_symbols"]
    if len(symbols) > 100 or not all(symbol_valid(item) for item in symbols) or len(set(symbols)) != len(symbols):
        raise ValueError("Enter up to 100 unique stock / ETF symbols")
    if symbols == ["QQQ"]:
        raise ValueError("GRANDE only watches QQQ and never buys it, so nothing would ever be bought")
    validate_recovery(scope["loss_recovery_delay"], scope["loss_recovery_unit"])
    if (scope["starts_at"] and scope["expires_at"]
            and datetime.fromisoformat(scope["expires_at"]) <= datetime.fromisoformat(scope["starts_at"])):
        raise ValueError("Expiry must be after the start")
    if scope["max_order_usd"] is not None and any(
            scope[key] is not None and scope["max_order_usd"] > scope[key]
            for key in ("max_exposure_usd", "max_daily_notional_usd")):
        raise ValueError("Per-order limit cannot exceed exposure or daily traded amount")
    if all(value is not None for value in document["allocation_policy"].values()):
        policy = AllocationPolicy(**document["allocation_policy"])
        policy.validate()
        traded, leverage = set(symbols), policy.max_gross_leverage_proxy
        etf = min(policy.max_etf_fraction, leverage / 3) if traded & ETFS else 0
        stock = (min(policy.max_stock_fraction, policy.max_single_stock_fraction, policy.max_sector_fraction, leverage)
                 if traded - ETFS - {"QQQ"} else 0)
        largest = min(policy.max_invested_fraction, max(etf, stock))
        if largest and policy.rebalance_band_fraction > largest + 1e-9:
            raise ValueError("Rebalance band fraction is larger than any position the other limits allow, "
                             "so nothing would ever be bought")
    complete = bool(symbols) and all(
        value is not None for group in ("scope", "earnings_thresholds", "allocation_policy")
        for key, value in document[group].items() if key not in {"expires_at", "loss_recovery_delay"})
    if complete:
        validate_candidate(document)
    return complete


def save_candidate_document(target: Path, document: dict, *, source_path: Path | None = None,
                            overwrite: bool = False) -> Path:
    """Atomically save a draft or candidate without replacing its loaded source."""
    check_candidate_shape(document)
    target = target.resolve()
    if source_path is not None and target == source_path.resolve():
        raise ValueError("Choose a new file; the loaded source is preserved")
    if target.exists() and (not overwrite or not target.is_file()):
        raise ValueError("Confirm replacement of the existing destination or choose a new file")
    text = json.dumps(document, indent=2, allow_nan=False) + "\n"
    if len(text) > 65_536:
        raise ValueError("The setup exceeds 64 KiB")
    target.parent.mkdir(parents=True, exist_ok=True)
    write_text_atomic(target, text, overwrite=overwrite)
    return target
