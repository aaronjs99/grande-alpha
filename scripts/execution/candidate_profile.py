"""Validate the reviewed mixed portfolio profile shared by desktop, phone and CLI."""

from __future__ import annotations

import json
from contextlib import suppress
from dataclasses import asdict, fields
from datetime import datetime
from pathlib import Path

from grande_alpha.configuration.atomic_files import write_text_atomic
from grande_alpha.configuration.json_inputs import load_json
from grande_alpha.data.earnings import LIMITS, _number
from grande_alpha.domain.loss_recovery import validate_recovery
from grande_alpha.execution.equity_execution import EquityScope, night_refusal, symbol_valid
from grande_alpha.strategy.base import SETTINGS
from grande_alpha.strategy.mixed_portfolio import ETFS, MAX_WARMING_HOLD_MINUTES, AllocationPolicy
from grande_alpha.strategy.registry import DEFAULT_LIVE_STRATEGY, StrategyProfile, parse_strategy

SESSION_FIELDS = (
    ("account_number", "Robinhood account number", "text"),
    ("allowed_symbols", "Allowed stock / ETF symbols", "symbols"),
    ("starts_at", "Starts at (with time zone)", "time"),
    ("expires_at", "Expires at (optional)", "time"),
    ("max_order_usd", "Dollars per order", "number"),
    ("max_exposure_usd", "Total exposure ($)", "number"),
    ("max_daily_notional_usd", "Daily traded amount ($), then only sales", "number"),
    ("max_daily_loss_usd", "Daily loss limit ($)", "number"),
    ("max_orders", "Orders per day, then only sales", "integer"),
    ("max_orders_per_minute", "Orders per minute", "integer"),
    ("max_spread_bps", "Maximum spread (basis points)", "number"),
    ("max_quote_age_seconds", "Maximum quote age (seconds)", "number"),
)


# The least and the most that anybody can mean, wherever the name stands: with less nothing could be sold any more, and more is a slip.
USD, OTHER = (.01, 10_000_000), (0, 10_000)
BOUNDS = {"max_spread_bps": (1, 1_000), "max_quote_age_seconds": (1, 300), "max_signal_age_seconds": (1, 300),
          "max_orders": (1, 10_000), "max_orders_per_minute": (1, 60), "loss_recovery_delay": (1, 1_000)}

# Amounts that fit each other, for whoever has no own idea. Every form offers these and chooses none, and GRANDE never raises a limit
# by itself.
AMOUNT_PRESETS = tuple({"max_exposure_usd": most, "max_order_usd": most / 2, "max_daily_notional_usd": 4 * most, "max_orders": 10,
                        "max_daily_loss_usd": most / 20} for most in (100, 250, 500))


def _scope_fields(version: int) -> set[str]:
    """Versions 1 and 2 are from before the night. They mean the day only and keep the identity of their approval."""
    return {item.name for item in fields(EquityScope)} - ({"night"} if version < 3 else set())


def night_works(symbols: list[str], strategy: StrategyProfile) -> bool:
    """Whether a form can offer the night. Funds that are not chosen yet rule nothing out."""
    return not night_refusal(symbols or ETFS, strategy)


def with_night(document: dict) -> dict:
    """A saved setup as a form shows it: in schema version 3, with the night on where it can work and nothing was chosen yet.

    Only for a form, whose setup is then saved, reviewed and approved again: a session never gains the night by itself.
    """
    strategy = DEFAULT_LIVE_STRATEGY
    with suppress(TypeError, ValueError):  # A rule that is out of date has to be chosen again, and until then rules nothing out.
        strategy = candidate_strategy(document)
    night = False
    with suppress(TypeError):  # The check of the setup refuses symbols that are no list of names. The form has to open for that.
        night = night_works(document["scope"]["allowed_symbols"], strategy)
    scope = {"night": night} | document["scope"]
    return {"strategy": strategy.as_dict()} | document | {"schema_version": 3, "scope": scope}


def candidate_template(strategy: StrategyProfile = DEFAULT_LIVE_STRATEGY) -> dict:
    """What every form begins with: nothing chosen, but the night on where this rule can trade it."""
    scope = {item.name: None for item in fields(EquityScope)}
    scope |= {"allowed_symbols": [], "loss_recovery_unit": "manual", "night": night_works([], strategy)}
    return {
        "schema_version": 3,
        "strategy": strategy.as_dict(),
        "scope": scope,
        "allocation_policy": asdict(AllocationPolicy()),
        "earnings_thresholds": {key: None for key in sorted(LIMITS)},
    }


def _from_now() -> str:
    return datetime.now().astimezone().replace(microsecond=0).isoformat()


def first_candidate() -> dict:
    """What the phone's form begins with: from now until STOP, because it has no end. The rest is left to the owner."""
    document = candidate_template()
    document["scope"]["starts_at"] = _from_now()
    return document


def example_candidate() -> dict:
    """Illustrative values from now until STOP; never an account or symbol choice, or an approval."""
    document = candidate_template()
    document["scope"] |= {
        "starts_at": _from_now(),
        "max_order_usd": 10, "max_exposure_usd": 100, "max_daily_notional_usd": 200, "max_daily_loss_usd": 5,
        "max_orders": 5, "max_orders_per_minute": 1, "max_spread_bps": 20, "max_quote_age_seconds": 8,
    }
    document["earnings_thresholds"] |= {"min_surprise_bps": 100, "min_momentum_bps": 20, "max_spread_bps": 20,
                                        "max_event_age_days": 3, "max_quote_age_seconds": 8}
    return document


def candidate_strategy(value: dict) -> StrategyProfile:
    if value["schema_version"] == 1:
        return DEFAULT_LIVE_STRATEGY
    return parse_strategy(value["strategy"])


def check_live_rule(strategy: StrategyProfile) -> None:
    """Refuse a rule that past prices speak against, and one that wakes up after its holding was already sold."""
    if not strategy.rule.live:
        raise ValueError(f"{strategy.rule.label} is for paper and comparison only: {strategy.rule.paper_only}. "
                         "Approve another rule, and it takes over what GRANDE holds")
    # One bar of slack: the clock also counts from the last check of the day before to the close.
    late = strategy.warmup_minutes + strategy.interval_seconds // 60 - MAX_WARMING_HOLD_MINUTES
    if late > 0:  # Only the opening range can make a rule of a broker session wait this long.
        raise ValueError(f"{SETTINGS['opening_range_minutes'].label}: enter at most {strategy.config.opening_range_minutes - late}. "
                         f"A fund held overnight is sold after {MAX_WARMING_HOLD_MINUTES} minutes without a signal")


def policy_of(document: dict) -> AllocationPolicy:
    """The allocation limits of a draft, or those that a new setup begins with while the draft has gaps. Saving refuses what is wrong."""
    with suppress(KeyError, TypeError, ValueError):
        (policy := AllocationPolicy(**document["allocation_policy"])).validate()
        return policy
    return AllocationPolicy()


def check_candidate_shape(value: dict) -> None:
    """Drafts use the same exact schema, with unfilled fields left as null. The rule may be out of date: choose it again."""
    version = value.get("schema_version") if isinstance(value, dict) else None
    keys = {"schema_version", "scope", "allocation_policy", "earnings_thresholds"}
    if version != 1:
        keys.add("strategy")
    if type(version) is not int or version not in (1, 2, 3) or set(value) != keys:
        raise ValueError("Use a complete GRANDE setup of schema version 1, 2 or 3")
    if version != 1 and not (isinstance(value["strategy"], dict) and isinstance(value["strategy"].get("name"), str)):
        raise ValueError("A strategy profile must be an object")
    if not isinstance(value["scope"], dict) or set(value["scope"]) != _scope_fields(version):
        raise ValueError("Every mixed execution scope field must be supplied")
    policy_fields = {item.name for item in fields(AllocationPolicy)}
    if not isinstance(value["allocation_policy"], dict) or set(value["allocation_policy"]) != policy_fields:
        raise ValueError("Every allocation policy field must be supplied")
    if not isinstance(value["earnings_thresholds"], dict) or set(value["earnings_thresholds"]) != LIMITS:
        raise ValueError("Every earnings threshold must be supplied")


def validate_candidate(value: dict) -> tuple[EquityScope, AllocationPolicy, dict, StrategyProfile]:
    check_candidate_shape(value)
    strategy = candidate_strategy(value)
    check_live_rule(strategy)
    raw_scope = value["scope"]
    times = {"expires_at": None}
    for key in ("starts_at", *(("expires_at",) if raw_scope["expires_at"] is not None else ())):
        try:
            times[key] = datetime.fromisoformat(raw_scope[key])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{key}: enter an ISO 8601 time") from exc
    symbols = raw_scope["allowed_symbols"]
    if not isinstance(symbols, list):
        raise ValueError("allowed_symbols must be an explicit JSON list")
    scope = EquityScope(**{
        **raw_scope,
        "allowed_symbols": tuple(symbols),
        **times,
    })
    scope.validate()
    if scope.night and (why := night_refusal(scope.allowed_symbols, strategy)):
        raise ValueError(why)
    raw_policy = value["allocation_policy"]
    policy = AllocationPolicy(**raw_policy)
    policy.validate()
    thresholds = value["earnings_thresholds"]
    for name, threshold in thresholds.items():
        _number(threshold, name, positive=True)
    return scope, policy, thresholds, strategy


def check_amounts(document: dict) -> None:
    """Refuse numbers that nobody can mean, each by the name of its field; empty fields may stay so."""
    labels = {key: label for key, label, _kind in SESSION_FIELDS}
    for group, names in (("scope", labels), ("allocation_policy", {}), ("earnings_thresholds", {key: f"earnings {key}" for key in LIMITS})):
        for key, value in document[group].items():
            least, most = BOUNDS.get(key, USD if key.endswith("_usd") else OTHER)
            if isinstance(value, (int, float)) and not least <= value <= most:
                raise ValueError(f"{names.get(key, key)}: enter at {f'least {least:,}' if value < least else f'most {most:,}'}")


def check_candidate_entries(document: dict) -> bool:
    """Refuse entries that contradict each other; an unfilled field may stay empty. Returns whether none is."""
    check_candidate_shape(document)
    scope, symbols = document["scope"], document["scope"]["allowed_symbols"]
    if len(symbols) > 100 or not all(symbol_valid(item) for item in symbols) or len(set(symbols)) != len(symbols):
        raise ValueError("Enter up to 100 unique stock / ETF symbols")
    if symbols == ["QQQ"]:
        raise ValueError("GRANDE only watches QQQ and never buys it, so nothing would ever be bought")
    if scope["account_number"] and len(scope["account_number"]) <= 4:  # The screens name an account by its last four digits.
        raise ValueError("Robinhood account number: enter the whole number")
    check_amounts(document)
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
        etf = policy.fund_fraction if traded & ETFS else 0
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


def save_candidate_document(target: Path, document: dict, *, overwrite: bool = False) -> Path:
    """Save a draft or candidate whole or not at all, over another file only with `overwrite`."""
    check_candidate_shape(document)
    target = target.resolve()
    if target.exists() and (not overwrite or not target.is_file()):
        raise ValueError("Confirm replacement of the existing destination or choose a new file")
    text = json.dumps(document, indent=2, allow_nan=False) + "\n"
    if len(text) > 65_536:
        raise ValueError("The setup exceeds 64 KiB")
    target.parent.mkdir(parents=True, exist_ok=True)
    write_text_atomic(target, text, overwrite=overwrite)
    return target


def app_settings(directory: Path) -> dict:
    """What the phone app and the window keep beside a setup: the seconds between two checks, and the owner's choice for the night."""
    settings = {"poll_seconds": 5, "night": True}
    with suppress(OSError, ValueError):
        settings |= load_json(directory / "phone.json", max_bytes=4_096)
    return settings


def keep_app_settings(directory: Path, **changed) -> None:
    settings = app_settings(directory)
    if settings | changed != settings:
        write_text_atomic(directory / "phone.json", json.dumps(settings | changed), overwrite=True)


def wanted_night(directory: Path, document: dict) -> bool:
    """What the owner wants at night. A rule for the day alone keeps the night off without a choice of the owner, whose own one then lies beside
    the setup and waits for the next rule."""
    with suppress(TypeError, ValueError):  # A setup that is not complete, or was edited by hand, says itself what it wants.
        if not night_works(document["scope"]["allowed_symbols"], candidate_strategy(document)):
            return app_settings(directory)["night"] is True
    return document["scope"].get("night", False)
