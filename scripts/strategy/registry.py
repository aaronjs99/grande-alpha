"""The allowlist of QQQ signal rules and their portable, immutable settings.

Register constructors here. Strategy documents contain data only. They cannot
load code, grant permission to trade, set exposure or select an account.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from grande_alpha.configuration.json_inputs import load_json

from .base import SignalStrategy, StrategyConfig
from .ensemble import CashStrategy, ConservativeEnsembleStrategy
from .intraday import CloseMomentumStrategy, FirstHalfHourMomentumStrategy, OpeningRangeBreakoutStrategy
from .rolling import RollingMomentumStrategy
from .trends import CostAwareTrendStrategy, MomentumStrategy, MultiHorizonTrendStrategy


@dataclass(frozen=True, slots=True)
class Rule:
    label: str
    version: int
    factory: Callable[[StrategyConfig], SignalStrategy]
    parameters: tuple[str, ...] = ()
    intervals: tuple[int, ...] = (60, 300)
    components: tuple[str, ...] = ()
    # Only these inputs may vary in the small Evidence Lab sensitivity grid.
    sweep: tuple[str, ...] = ()


_EMA = ("warmup_bars", "fast_ema", "slow_ema", "momentum_bars", "trend_threshold_bps")
_TREND = ("warmup_bars", "trend_short_bars", "trend_medium_bars", "trend_long_bars", "trend_threshold_bps")
_OPEN = ("opening_range_minutes", "breakout_buffer_bps")
_CLOSE = ("close_momentum_bps",)
_VOTES = ("ema_momentum", "multi_horizon_trend", "first_half_hour_momentum", "opening_breakout")

STRATEGIES = MappingProxyType({
    "cash": Rule("Cash", 1, CashStrategy),
    "qqq_momentum": Rule("Rolling QQQ momentum", 1, RollingMomentumStrategy,
                         ("lookback_minutes", "entry_bps"), intervals=(0,), sweep=("entry_bps",)),
    "ema_momentum": Rule("EMA momentum", 1, MomentumStrategy, _EMA,
                         sweep=("fast_ema", "slow_ema", "trend_threshold_bps")),
    "multi_horizon_trend": Rule("Multi-horizon trend", 1, MultiHorizonTrendStrategy, _TREND,
                                sweep=("trend_threshold_bps",)),
    "cost_aware_trend": Rule("Cost-aware trend", 1, CostAwareTrendStrategy,
                             (*_TREND, "round_trip_cost_bps"), sweep=("trend_threshold_bps",)),
    "close_momentum": Rule("Closing momentum", 1, CloseMomentumStrategy, _CLOSE, sweep=_CLOSE),
    "first_half_hour_momentum": Rule("First 30m momentum", 1, FirstHalfHourMomentumStrategy, _CLOSE, sweep=_CLOSE),
    "opening_breakout": Rule("Opening-range breakout", 1, OpeningRangeBreakoutStrategy, _OPEN, sweep=_OPEN),
    "conservative_ensemble": Rule("Voting ensemble", 1, ConservativeEnsembleStrategy,
                                  tuple(dict.fromkeys((*_EMA, *_TREND, *_CLOSE, *_OPEN, "ensemble_min_votes"))),
                                  components=_VOTES, sweep=("ensemble_min_votes", "trend_threshold_bps")),
})
STRATEGY_NAMES = MappingProxyType({name: rule.label for name, rule in STRATEGIES.items()})
_DEFAULTS = StrategyConfig()


def _rule(name: str) -> Rule:
    if not isinstance(name, str) or name not in STRATEGIES:
        raise ValueError("Select a registered QQQ strategy")
    return STRATEGIES[name]


def build_strategy(config: StrategyConfig) -> SignalStrategy:
    config.validate()
    return STRATEGIES[config.strategy_name].factory(config)


def rule_versions(name: str) -> dict[str, int]:
    rule = _rule(name)
    return {key: STRATEGIES[key].version for key in (name, *rule.components)}


def rule_parameters(name: str, settings: object) -> dict[str, int | float]:
    """Use the same numeric types for profiles, evidence and JSON from mobile."""
    params = {}
    for key in _rule(name).parameters:
        default = getattr(_DEFAULTS, key)
        value = getattr(settings, key, default)
        params[key] = float(value) if type(default) is float and type(value) is int else value
    return params


@dataclass(frozen=True, slots=True)
class StrategyProfile:
    config: StrategyConfig
    interval_seconds: int

    def __post_init__(self) -> None:
        if type(self.config) is not StrategyConfig:
            raise ValueError("Use a validated strategy configuration")
        self.config.validate()
        # Equality and serialization both use only settings consumed by this rule.
        active = rule_parameters(self.name, self.config)
        object.__setattr__(self, "config", StrategyConfig(strategy_name=self.name, **active))
        if type(self.interval_seconds) is not int or self.interval_seconds not in self.rule.intervals:
            raise ValueError(f"{self.name} supports intervals {self.rule.intervals} in seconds")
        if "opening_range_minutes" in self.rule.parameters and (
            self.config.opening_range_minutes * 60 % self.interval_seconds
        ):
            raise ValueError("The opening range must contain a whole number of bars")

    @property
    def name(self) -> str:
        return self.config.strategy_name

    @property
    def rule(self) -> Rule:
        return _rule(self.name)

    @property
    def label(self) -> str:
        cadence = f"{self.interval_seconds // 60}m" if self.interval_seconds else "quotes"
        return f"{self.rule.label} v{self.rule.version} · {cadence}"

    def check_poll(self, seconds: float) -> None:
        if type(seconds) not in (float, int) or not 0 < seconds < float("inf"):
            raise ValueError("Choose a valid number of seconds between price checks")
        if self.interval_seconds and seconds > self.interval_seconds:
            raise ValueError(f"Check quotes at least once per {self.interval_seconds}-second strategy bar")

    def as_dict(self) -> dict:
        doc = {"name": self.name, "version": self.rule.version,
               "interval_seconds": self.interval_seconds, "parameters": rule_parameters(self.name, self.config)}
        if self.rule.components:
            doc["components"] = {key: STRATEGIES[key].version for key in self.rule.components}
        return doc

    @property
    def fingerprint(self) -> str:
        doc = json.dumps(self.as_dict(), sort_keys=True, allow_nan=False, separators=(",", ":"))
        return hashlib.sha256(doc.encode()).hexdigest()


def strategy_profile(name: str, *, interval_seconds: int | None = None, **parameters) -> StrategyProfile:
    """Build a new profile with explicit overrides, freezing defaults into the returned document."""
    rule = _rule(name)
    if set(parameters) - set(rule.parameters):
        raise ValueError(f"Unsupported settings for {name}")
    config = StrategyConfig(strategy_name=name, **parameters)
    return StrategyProfile(config, rule.intervals[0] if interval_seconds is None else interval_seconds)


def parse_strategy(value: object) -> StrategyProfile:
    """Saved documents must be complete, including the exact versions that were reviewed."""
    if not isinstance(value, dict):
        raise ValueError("A strategy profile must be an object")
    rule = _rule(value.get("name"))
    fields = {"name", "version", "interval_seconds", "parameters"}
    if rule.components:
        fields.add("components")
        parts = value.get("components")
        if (not isinstance(parts, dict) or set(parts) != set(rule.components)
                or any(type(v) is not int or v != STRATEGIES[k].version for k, v in parts.items())):
            raise ValueError("Ensemble components changed. Select the current strategy and review it again")
    if set(value) != fields or type(value.get("version")) is not int or value["version"] != rule.version:
        raise ValueError("Unsupported strategy fields or version. Select the current strategy and review it again")
    params = value["parameters"]
    if not isinstance(params, dict) or set(params) != set(rule.parameters):
        raise ValueError("Provide exactly the parameters for this strategy")
    return StrategyProfile(StrategyConfig(strategy_name=value["name"], **params), value["interval_seconds"])


def load_strategy(path: Path) -> StrategyProfile:
    return parse_strategy(load_json(path, max_bytes=8192))


def strategy_catalog() -> list[dict]:
    return [{"label": rule.label, "intervals": list(rule.intervals), "profile": strategy_profile(name).as_dict()}
            for name, rule in STRATEGIES.items()]


# Existing mixed plans without a selector have one specific meaning.
DEFAULT_LIVE_STRATEGY = strategy_profile("qqq_momentum")
