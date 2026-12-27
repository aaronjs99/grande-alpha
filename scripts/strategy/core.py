"""Stable imports for callers of the strategy package."""

from .base import BarBuilder, SignalStrategy, StrategyConfig, reset_intraday_strategy
from .ensemble import CashStrategy, ConservativeEnsembleStrategy
from .intraday import CloseMomentumStrategy, FirstHalfHourMomentumStrategy, OpeningRangeBreakoutStrategy
from .registry import STRATEGY_NAMES, build_strategy
from .trends import CostAwareTrendStrategy, MomentumStrategy, MultiHorizonTrendStrategy, ema

__all__ = [
    "STRATEGY_NAMES", "BarBuilder", "CashStrategy", "CloseMomentumStrategy", "ConservativeEnsembleStrategy",
    "CostAwareTrendStrategy", "FirstHalfHourMomentumStrategy", "MomentumStrategy",
    "MultiHorizonTrendStrategy", "OpeningRangeBreakoutStrategy", "SignalStrategy", "StrategyConfig",
    "build_strategy", "ema", "reset_intraday_strategy",
]
