from __future__ import annotations

import math
from datetime import timedelta

from grande_alpha.domain.market_models import Bar, Regime
from grande_alpha.domain.policy import session_key
from grande_alpha.research.historical_models import HistoricalBundle
from grande_alpha.research.sandbox_models import SandboxConfig, interval_minutes
from grande_alpha.strategy.base import reset_intraday_strategy
from grande_alpha.strategy.registry import STRATEGIES, build_strategy


def _sessions(bundle: HistoricalBundle) -> dict[str, list]:
    grouped: dict[str, list] = {}
    for frame in bundle.frames:
        day = session_key(frame.start, bundle.market_hours)
        grouped.setdefault(day, []).append(frame)
    return grouped


def _counts_minutes(config: SandboxConfig) -> bool:
    """Its settings are minutes, and it takes each bar for one."""
    return STRATEGIES[config.strategy_name].intervals == (60,)


def can_signal(bundle: HistoricalBundle, config: SandboxConfig) -> bool:
    """While QQQ only rises, does the rule buy before the last bar of a session? Daily bars are one long run."""
    if config.strategy_name == "cash":
        return True
    if _counts_minutes(config) and interval_minutes(bundle.interval) != 1:
        return False
    frames = bundle.frames if bundle.interval == "1d" else max(_sessions(bundle).values(), key=len)
    rule = build_strategy(config.strategy_config())
    # One rule needs the close of the day before.
    rule.on_bar(Bar("QQQ", frames[-1].start - timedelta(days=1), 1, 1, 1, 1, 1))
    reset_intraday_strategy(rule)
    price, rise = 1.0, math.exp(20 / len(frames))
    for frame in frames[:-1]:
        signal = rule.on_bar(Bar("QQQ", frame.start, price, price * rise, price, price * rise, 1))
        if signal.ready and signal.can_enter and signal.regime == Regime.BULLISH:
            return True
        price *= rise
    return False


def require_signal(bundle: HistoricalBundle, config: SandboxConfig) -> None:
    if not can_signal(bundle, config):
        few, cure = ((f"these {len(bundle.frames)} daily bars", "bars of 1 or 5 minutes") if bundle.interval == "1d"
                     else (f"one session of these {bundle.interval} bars", "more bars in each session, or fewer steps"))
        cure = "bars of 1 minute" if _counts_minutes(config) else cure
        raise ValueError(f"Nothing was run: {STRATEGIES[config.strategy_name].label} gives no signal in {few}. Choose {cure}")
