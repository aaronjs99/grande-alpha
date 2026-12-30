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

from .base import SETTINGS, SignalStrategy, StrategyConfig
from .ensemble import CashStrategy, ConservativeEnsembleStrategy
from .intraday import CloseMomentumStrategy, FirstHalfHourMomentumStrategy, OpeningRangeBreakoutStrategy
from .rolling import RollingMomentumStrategy
from .slopes import DayAverageStrategy, ReturnToAverageStrategy, SpeedingUpStrategy, SpeedStrategy
from .trends import CostAwareTrendStrategy, MomentumStrategy, MultiHorizonTrendStrategy


@dataclass(frozen=True, slots=True)
class Rule:
    label: str
    what: str  # What it does, in fewer than 60 characters. Every surface shows these words, whatever the settings are.
    version: int
    factory: Callable[[StrategyConfig], SignalStrategy]
    parameters: tuple[str, ...] = ()
    intervals: tuple[int, ...] = (60, 300)
    components: tuple[str, ...] = ()
    # Only these inputs may vary in the small Evidence Lab sensitivity grid.
    sweep: tuple[str, ...] = ()
    evidence: str = ""  # What ten years of prices showed for the default settings. Read before real money.
    buying: str = ""  # What a broker session asks for beyond the settings.
    paper_only: str = ""  # Why the rule may not trade real money.

    @property
    def live(self) -> bool:
        return not self.paper_only

    def reads(self, seconds: float) -> bool:
        """Whether it can follow bars of this size. A rule for live prices takes the closes of any."""
        return self.intervals == (0,) or seconds in self.intervals


_EMA = ("warmup_bars", "fast_ema", "slow_ema", "momentum_bars", "trend_threshold_bps")
_TREND = ("warmup_bars", "trend_short_bars", "trend_medium_bars", "trend_long_bars", "trend_threshold_bps")
_OPEN = ("opening_range_minutes", "breakout_buffer_bps")
_CLOSE = ("close_momentum_bps",)
_SLOPE = ("slope_minutes", "slope_bps")
_VOTES = ("ema_momentum", "multi_horizon_trend", "first_half_hour_momentum", "opening_breakout")
_WORSE = "over ten years it did worse than a steady holding"
_NIGHTS = "It held the 3x fund on {} of the nights."
_BUYS = "At a minimum confidence of 0.6, a broker session buys only above {}."
_NO_EDGE = "Ten years of prices showed no clear advantage of {} over a steady holding of the same average size."
UNTESTED = "These settings have not been tested. The rule can hold the 3x fund overnight."

STRATEGIES = MappingProxyType({
    "cash": Rule("Cash", "Buys neither fund and sells one that is still held", 1, CashStrategy,
                 evidence="Cash buys neither fund and sells one that is still held."),
    "qqq_momentum": Rule("Recent move", "Follows the move of QQQ over up to two hours", 1, RollingMomentumStrategy,
                         ("lookback_minutes", "entry_bps"), intervals=(0,), sweep=("entry_bps",),
                         evidence=f"{_NO_EDGE.format('the TQQQ/SQQQ rule')} {_NIGHTS.format('45%')}",
                         buying=_BUYS.format("a move of 0.30%")),
    "day": Rule("Day's average", "Follows QQQ above or below its average of the day", 1, DayAverageStrategy, ("average_bps",),
                intervals=(60,), sweep=("average_bps",), evidence=f"{_NO_EDGE.format('this rule')} {_NIGHTS.format('57%')}",
                buying=_BUYS.format("this distance")),
    "speed": Rule("Speed", "Follows the slope of QQQ, its first derivative", 1, SpeedStrategy, _SLOPE,
                  intervals=(60,), sweep=_SLOPE, paper_only=_WORSE),
    "bend": Rule("Speeding up", "Follows QQQ while it gets faster, its second derivative", 1, SpeedingUpStrategy, _SLOPE,
                 intervals=(60,), sweep=_SLOPE, paper_only=_WORSE),
    "band": Rule("Back to average", "Buys far from the average, sells back at it", 1, ReturnToAverageStrategy,
                 ("band_minutes", "band_width"), intervals=(60,), sweep=("band_minutes", "band_width"), paper_only=_WORSE),
    "ema_momentum": Rule("Two averages", "Compares a fast and a slow average of QQQ", 1, MomentumStrategy, _EMA,
                         sweep=("fast_ema", "slow_ema", "trend_threshold_bps"), paper_only=_WORSE),
    "multi_horizon_trend": Rule("Three trends", "Acts when a short, a middle and a long trend agree", 1,
                                MultiHorizonTrendStrategy, _TREND, sweep=("trend_threshold_bps",), paper_only=_WORSE),
    "cost_aware_trend": Rule("Strong trends", "Acts when three trends all exceed costs and noise", 1, CostAwareTrendStrategy,
                             (*_TREND, "round_trip_cost_bps"), sweep=("trend_threshold_bps",),
                             paper_only="in ten years its signal was never strong enough to buy"),
    "close_momentum": Rule("Day's move", "Near the close, follows the move since the opening", 2, CloseMomentumStrategy,
                           _CLOSE, sweep=_CLOSE, evidence=f"{_NO_EDGE.format('this rule')} {_NIGHTS.format('about 70%')}",
                           buying=_BUYS.format("2.4 times this move")),
    "first_half_hour_momentum": Rule("Morning move", "Near the close, follows the first half hour, from day two", 2,
                                     FirstHalfHourMomentumStrategy, _CLOSE, sweep=_CLOSE,
                                     evidence="In ten years of prices this rule trailed a steady holding of the same average size "
                                              f"by about 3 points a year, which can be chance. {_NIGHTS.format('56%')}",
                                     buying=_BUYS.format("2.4 times this move")),
    "opening_breakout": Rule("Breakout", "Follows QQQ when it leaves its range after the opening", 2,
                             OpeningRangeBreakoutStrategy, _OPEN, sweep=_OPEN,
                             evidence=f"{_NO_EDGE.format('this rule')} {_NIGHTS.format('more than half')}",
                             buying=f"{_BUYS.format('3.4 times this distance')} It never buys before 10:00 in New York."),
    "conservative_ensemble": Rule("Four votes", "Acts when enough of four other rules agree", 2, ConservativeEnsembleStrategy,
                                  tuple(dict.fromkeys((*_EMA, *_TREND, *_CLOSE, *_OPEN, "ensemble_min_votes"))),
                                  components=_VOTES, sweep=("ensemble_min_votes", "trend_threshold_bps"), paper_only=_WORSE),
})
STRATEGY_NAMES = MappingProxyType({name: rule.label for name, rule in STRATEGIES.items()})
_DEFAULTS = StrategyConfig()
OUTDATED = "This rule has changed since it was saved. Choose it again and review it"


def _rule(name: str) -> Rule:
    if not isinstance(name, str) or name not in STRATEGIES:
        raise ValueError("This is not a rule of GRANDE")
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
            need = ("follows live prices, not bars. Choose quotes" if not self.rule.intervals[0] else
                    f"needs {' or '.join(f'{seconds // 60}-minute' for seconds in self.rule.intervals)} bars")
            raise ValueError(f"The rule {self.rule.label} {need}")
        if "opening_range_minutes" in self.rule.parameters and (
            self.config.opening_range_minutes * 60 % self.interval_seconds
        ):
            raise ValueError(f"{SETTINGS['opening_range_minutes'].label}: enter a multiple of {self.interval_seconds // 60}")

    @property
    def name(self) -> str:
        return self.config.strategy_name

    @property
    def rule(self) -> Rule:
        return _rule(self.name)

    @property
    def label(self) -> str:
        cadence = f"{self.interval_seconds // 60} min bars" if self.interval_seconds else "quotes"
        return f"{self.rule.label}{', changed' if self.changed else ''} v{self.rule.version}, {cadence}"

    @property
    def changed(self) -> bool:
        """Whether its settings are not the ones it came with. The size of the bars is a choice, not a change."""
        return self != strategy_profile(self.name, interval_seconds=self.interval_seconds)

    @property
    def evidence(self) -> str:
        """What past prices say about exactly these settings."""
        return UNTESTED if self.changed else self.rule.evidence

    @property
    def warmup_minutes(self) -> int:
        """Minutes after the open until this rule can give its first signal of a day."""
        return build_strategy(self.config).warmup_minutes(self.interval_seconds // 60)

    def check_poll(self, seconds: float) -> None:
        if type(seconds) not in (float, int) or not 0 < seconds < float("inf"):
            raise ValueError("Choose a valid number of seconds between price checks")
        # A bar without a price counts as missed, and one check a bar can miss it by a second.
        if self.interval_seconds and seconds > self.interval_seconds / 2:
            raise ValueError(f"Seconds between checks: enter at most {self.interval_seconds // 2}. "
                             f"The rule {self.rule.label} needs two checks in each bar")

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
        raise ValueError("This is not a rule file of GRANDE")
    rule = _rule(value.get("name"))
    fields = {"name", "version", "interval_seconds", "parameters"}
    if rule.components:
        fields.add("components")
        parts = value.get("components")
        if (not isinstance(parts, dict) or set(parts) != set(rule.components)
                or any(type(v) is not int or v != STRATEGIES[k].version for k, v in parts.items())):
            raise ValueError(OUTDATED)
    if set(value) != fields or type(value.get("version")) is not int or value["version"] != rule.version:
        raise ValueError(OUTDATED)
    params = value["parameters"]
    if not isinstance(params, dict) or set(params) != set(rule.parameters):
        raise ValueError("Provide exactly the parameters for this strategy")
    return StrategyProfile(StrategyConfig(strategy_name=value["name"], **params), value["interval_seconds"])


def load_strategy(path: Path) -> StrategyProfile:
    try:
        document = load_json(path, max_bytes=8192)
    except ValueError as error:
        raise ValueError(f"{path.name} is not a rule file of GRANDE") from error
    return parse_strategy(document)


def strategy_catalog() -> list[dict]:
    """What a surface needs to offer the rules, cash last: names, what each does, its settings with what they mean, and whether it may
    trade real money."""
    return [{"label": rule.label, "what": rule.what, "live": rule.live, "buying": rule.buying, "intervals": list(rule.intervals),
             "settings": {key: SETTINGS[key] for key in rule.parameters}, "profile": strategy_profile(name).as_dict()}
            for name, rule in sorted(STRATEGIES.items(), key=lambda item: item[0] == "cash")]


# Existing mixed plans without a selector have one specific meaning.
DEFAULT_LIVE_STRATEGY = strategy_profile("qqq_momentum")
