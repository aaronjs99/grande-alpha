from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from grande_alpha.execution.candidate_execution import contract_from_config
from grande_alpha.research.sandbox_models import INTERVAL_MINUTES, SandboxConfig
from grande_alpha.strategy.registry import rule_parameters, rule_versions

EVIDENCE_POLICY_VERSION = 18
# The signal rule is shared. Sizing, risk gates and fills still differ across execution modes.
RUNTIME_SIZING_PARITY_CERTIFIED = False
MIN_EVIDENCE_SESSIONS = 120
FINAL_HOLDOUT_SESSIONS = 20
FINAL_HOLDOUT_PURGE_SESSIONS = 1
MIN_TOTAL_EVIDENCE_SESSIONS = (
    MIN_EVIDENCE_SESSIONS + FINAL_HOLDOUT_PURGE_SESSIONS + FINAL_HOLDOUT_SESSIONS
)
REQUIRED_LIVE_GATE_NAMES = frozenset(
    {
        "Historical source",
        "Trading-session coverage",
        "Data breadth",
        "Data recency",
        "Data integrity",
        "Runtime sizing parity",
        "Parameter stability",
        "Cost stress",
        "Closed-trade sample",
        "After-cost quality",
        "Random-entry control",
        "Trial-adjusted significance",
        "Deflated Sharpe",
        "Profit concentration",
        "Drawdown",
        "Ending flat",
        "Exact candidate identity",
        "Walk-forward",
        "Sealed final holdout",
    }
)


@dataclass(frozen=True)
class SensitivityPoint:
    strategy_name: str
    candidate: str
    fast_ema: int
    slow_ema: int
    threshold_bps: float
    hard_stop_pct: float
    return_pct: float
    max_drawdown_pct: float
    profit_factor: float
    round_trips: int
    sharpe: float


@dataclass(frozen=True)
class WalkForwardFold:
    selected: SandboxConfig
    test_return_pct: float
    test_profit_factor: float
    test_round_trips: int
    test_expectancy: float


@dataclass(frozen=True)
class WalkForwardResult:
    folds: list[WalkForwardFold]
    positive_fold_pct: float
    total_test_round_trips: int
    median_test_profit_factor: float
    median_test_expectancy: float


@dataclass(frozen=True)
class PromotionGate:
    name: str
    passed: bool
    observed: str
    requirement: str


@dataclass(frozen=True)
class PromotionReport:
    status: str
    gates: list[PromotionGate]
    dataset_hash: str
    strategy_fingerprint: str
    policy_version: int = EVIDENCE_POLICY_VERSION
    holdout_id: int | None = None

    @property
    def passed(self) -> bool:
        return bool(self.gates) and all(gate.passed for gate in self.gates)


def strategy_fingerprint(config: SandboxConfig, interval: str) -> str:
    contract = contract_from_config(config)
    payload = {
        "policy_version": EVIDENCE_POLICY_VERSION,
        "rule_versions": rule_versions(config.strategy_name),
        "parameters": rule_parameters(config.strategy_name, config.strategy_config()),
        "bar_interval_seconds": (int(interval[:-1]) if interval.endswith("s")
                                 else INTERVAL_MINUTES.get(interval, 1) * 60),
        "execution_contract": contract.canonical_payload(),
        "execution_contract_fingerprint": contract.fingerprint,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def tested_risk_envelope(config: SandboxConfig) -> dict[str, float | int]:
    """Maximum live grant compatible with the replayed sizing and stressed spread model."""
    contract = contract_from_config(config)
    return {
        "max_order_notional": contract.order_notional,
        # Entry plus exit turnover for every permitted entry. Partial-fill retries remain
        # bounded by the same aggregate filled quantity in the shared virtual contract.
        "max_daily_notional": 2.0 * contract.order_notional * contract.max_entries_per_day,
        "max_total_exposure": contract.initial_cash * contract.max_exposure_pct,
        "max_daily_loss": contract.initial_cash * contract.max_daily_loss_pct,
        # Count both sides of each permitted round trip so replayed exits fit the envelope.
        "max_trades": 2 * contract.max_entries_per_day,
        "max_orders_per_minute": 2,
        "max_spread_bps": contract.base_spread_bps * 3.0,
    }
