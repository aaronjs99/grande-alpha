from __future__ import annotations

from dataclasses import replace

from grande_alpha.domain.clock import utc_now
from grande_alpha.domain.market_models import Bar, Regime, Signal

from .base import SignalStrategy, StrategyConfig, reset_intraday_strategy


class CashStrategy:
    """Deterministic fail-safe policy that never requests leveraged exposure."""

    def __init__(self, config: StrategyConfig) -> None:
        config.validate()
        self.config = config
        self.last_signal = Signal(Regime.FLAT, 0.0, "Cash · no ETF target")

    def on_bar(self, bar: Bar) -> Signal:
        self.last_signal = Signal(
            Regime.FLAT,
            0.0,
            "Cash · no ETF target",
            timestamp=bar.start,
        )
        return self.last_signal

    def reset(self) -> None:
        self.last_signal = Signal(
            Regime.FLAT,
            0.0,
            "Cash · reset",
            timestamp=utc_now(),
        )


class ConservativeEnsembleStrategy:
    """Agreement ensemble; component disagreement produces a flat signal."""

    def __init__(self, config: StrategyConfig) -> None:
        from .registry import STRATEGIES, build_strategy

        # Direct construction with StrategyConfig() predates the registry.
        config.validate()
        if not STRATEGIES[config.strategy_name].components:
            config = replace(config, strategy_name="conservative_ensemble")
            config.validate()
        self.config = config
        self.components: list[SignalStrategy] = [
            build_strategy(replace(config, strategy_name=name)) for name in STRATEGIES[config.strategy_name].components
        ]
        self.last_signal = Signal(Regime.FLAT, 0.0, "Waiting for ensemble components")

    def on_bar(self, bar: Bar) -> Signal:
        signals = [component.on_bar(bar) for component in self.components]
        bullish = sum(signal.ready and signal.can_enter and signal.regime == Regime.BULLISH for signal in signals)
        bearish = sum(signal.ready and signal.can_enter and signal.regime == Regime.BEARISH for signal in signals)
        needed = self.config.ensemble_min_votes
        if bullish >= needed and bullish > bearish:
            regime, votes = Regime.BULLISH, bullish
        elif bearish >= needed and bearish > bullish:
            regime, votes = Regime.BEARISH, bearish
        else:
            regime, votes = Regime.FLAT, max(bullish, bearish)
        confidence = votes / len(signals) if regime != Regime.FLAT else 0.0
        reason = f"Ensemble votes bullish {bullish}, bearish {bearish}, required {needed}"
        self.last_signal = Signal(regime, confidence, reason, timestamp=bar.start,
                                  ready=sum(signal.ready for signal in signals) >= needed)
        return self.last_signal

    def new_session(self) -> None:
        for component in self.components:
            reset_intraday_strategy(component)

    def reset(self) -> None:
        for component in self.components:
            component.reset()
        self.last_signal = Signal(Regime.FLAT, 0.0, "Strategy reset", timestamp=utc_now())
