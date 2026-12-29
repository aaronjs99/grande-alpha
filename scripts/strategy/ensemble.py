from __future__ import annotations

from dataclasses import replace
from datetime import datetime

from grande_alpha.domain.market_models import Bar, Regime, Signal

from .base import SignalStrategy, StrategyConfig, reset_intraday_strategy


class CashStrategy:
    """Deterministic fail-safe policy that never requests leveraged exposure."""

    waits = ""

    def __init__(self, config: StrategyConfig) -> None:
        config.validate()
        self.config = config

    def on_bar(self, bar: Bar) -> Signal:
        return Signal(Regime.FLAT, 0.0, "Cash · no ETF target", bar.start)

    def reset(self) -> None:
        """Nothing is kept."""

    def on_gap(self, since: datetime) -> None:
        """Nothing is lost."""

    def warmup_minutes(self, step: int) -> int:
        return step


class ConservativeEnsembleStrategy:
    """Agreement ensemble; component disagreement produces a flat signal."""

    def __init__(self, config: StrategyConfig) -> None:
        from .registry import STRATEGIES, build_strategy

        config.validate()
        self.config = config
        self.components: list[SignalStrategy] = [
            build_strategy(replace(config, strategy_name=name)) for name in STRATEGIES[config.strategy_name].components
        ]

    @property
    def waits(self) -> str:
        """The votes that can still come today no longer suffice."""
        reasons = [voter.waits for voter in self.components if voter.waits]
        return reasons[0] if len(self.components) - len(reasons) < self.config.ensemble_min_votes else ""

    def on_bar(self, bar: Bar) -> Signal:
        signals = [component.on_bar(bar) for component in self.components]
        bullish = sum(signal.ready and signal.regime == Regime.BULLISH for signal in signals)
        bearish = sum(signal.ready and signal.regime == Regime.BEARISH for signal in signals)
        needed = self.config.ensemble_min_votes
        if bullish >= needed and bullish > bearish:
            regime, votes = Regime.BULLISH, bullish
        elif bearish >= needed and bearish > bullish:
            regime, votes = Regime.BEARISH, bearish
        else:
            regime, votes = Regime.FLAT, max(bullish, bearish)
        # A vote still being formed may decide, so it is waited for unless it cannot come today.
        formed = all(signal.ready or voter.waits for signal, voter in zip(signals, self.components, strict=True))
        return Signal(regime, votes / len(signals) if regime != Regime.FLAT else 0.0,
                      f"Ensemble votes bullish {bullish}, bearish {bearish}, required {needed}", bar.start,
                      ready=formed and sum(signal.ready for signal in signals) >= needed)

    def new_session(self) -> None:
        for component in self.components:
            reset_intraday_strategy(component)

    def on_gap(self, since: datetime) -> None:
        for component in self.components:
            component.on_gap(since)

    def reset(self) -> None:
        for component in self.components:
            component.reset()

    def warmup_minutes(self, step: int) -> int:
        return max(component.warmup_minutes(step) for component in self.components)
