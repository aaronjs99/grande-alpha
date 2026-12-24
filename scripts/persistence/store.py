from __future__ import annotations

import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from grande_alpha.configuration.config import data_dir
from grande_alpha.domain.clock import utc_now

from .execution import ExecutionRepository
from .receipts import ReceiptsRepository
from .research import ResearchRepository
from .sandbox import SandboxRepository
from .schema import SchemaRepository
from .transactions import Transactions
from .upgrade import upgrade_execution_store as upgrade_execution_store


class AuditStore:
    """Compatibility facade; each operation belongs to one focused repository."""

    _RECORD_COLUMNS = {
        "receipts": "id,created_at,category,severity,summary,payload_json",
        "device_notifications": "id,receipt_id,created_at,severity,summary,acknowledged_at",
        "sandbox_runs": "run_id,created_at,data_source,replay_start,replay_end,config_json,metrics_json",
        "sandbox_fills": "id,run_id,filled_at,symbol,side,quantity,price,commission,realized_pnl,reason,cash_after,unsettled_cash_after",
        "sandbox_execution_events": "id,run_id,event_at,symbol,side,status,requested_quantity,filled_quantity,reason",
        "research_promotions": "id,created_at,dataset_hash,strategy_fingerprint,policy_version,status,source,replay_end,gates_json,risk_envelope_json,holdout_id,provenance_hash,provenance_json",
    }

    def __init__(self, path: Path | None = None, *, read_only: bool = False) -> None:
        self.path = path or (data_dir() / "grande_alpha.db")
        self._lock = threading.RLock()
        self.notification_sink = None
        if read_only:
            # stat distinguishes a missing journal from one we cannot inspect.
            self.path.stat()
            connection = None
            try:
                connection = sqlite3.connect(
                    f"{self.path.resolve().as_uri()}?mode=ro", uri=True, check_same_thread=False,
                )
                tables = {name for (name,) in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'")}
                if tables == {"worker_control"}:
                    # The worker has started but nothing has been recorded yet.
                    connection.close()
                    raise FileNotFoundError(f"No local records have been written at {self.path}")
                for table, columns in self._RECORD_COLUMNS.items():
                    connection.execute(f"SELECT {columns} FROM {table} LIMIT 0")
            except sqlite3.Error as exc:
                if connection is not None:
                    connection.close()
                raise ValueError(
                    f"Local records at {self.path} are incompatible or unreadable. "
                    "Use a compatible application version; no schema updates were attempted."
                ) from exc
            self._connection = connection
        else:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._connection = sqlite3.connect(self.path, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        self._transactions = Transactions(self._connection, self._lock)
        if not read_only:
            SchemaRepository(self)._initialize()
        self.execution = ExecutionRepository(self)
        self.receipts = ReceiptsRepository(self)
        self.research = ResearchRepository(self)
        self.sandbox = SandboxRepository(self)

    @classmethod
    def read_existing(cls, path: Path | None = None) -> AuditStore | None:
        """Open existing records read-only, returning None when nothing has been recorded."""
        try:
            return cls(path, read_only=True)
        except FileNotFoundError:
            return None

    def transaction(self):
        return self._transactions.transaction()

    def _now(self):
        return utc_now()

    def receipt(self, category: str, summary: str, payload: Any = None, severity: str = "info"):
        return self.receipts.receipt(category, summary, payload, severity)

    def device_notifications(self, *, after_id: int = 0, limit: int = 100, unread_only: bool = False):
        return self.receipts.device_notifications(after_id=after_id, limit=limit, unread_only=unread_only)

    def acknowledge_notification(self, notification_id: int):
        return self.receipts.acknowledge_notification(notification_id)

    def register_standing(self, authority_id: str, scope_digest: str):
        return self.execution.register_standing(authority_id, scope_digest)

    def standing_active(self, authority_id: str, scope_digest: str):
        return self.execution.standing_active(authority_id, scope_digest)

    def active_standing_for_scope(self, scope_digest: str):
        return self.execution.active_standing_for_scope(scope_digest)

    def stop_standing(self, authority_id: str | None = None):
        return self.execution.stop_standing(authority_id)

    def record_mixed_daily_pnl(
        self,
        account_number: str,
        et_date: str,
        pnl: float,
        loss_limit: float,
        *,
        scope_digest: str,
        recovery_delay: int | None,
        recovery_unit: str,
        require_existing: bool = False,
        carry_previous_observation: bool = False,
        observed_at: datetime | None = None,
    ):
        return self.execution.record_mixed_daily_pnl(
            account_number,
            et_date,
            pnl,
            loss_limit,
            scope_digest=scope_digest,
            recovery_delay=recovery_delay,
            recovery_unit=recovery_unit,
            require_existing=require_existing,
            carry_previous_observation=carry_previous_observation,
            observed_at=observed_at,
        )

    def carry_mixed_daily_pnl(self, account_number: str, et_date: str, loss_limit: float, *, require_existing: bool):
        return self.execution.carry_mixed_daily_pnl(
            account_number, et_date, loss_limit, require_existing=require_existing)

    def acknowledge_loss_recovery(self, account_number: str, *, observed_at: datetime | None = None):
        return self.execution.acknowledge_loss_recovery(account_number, observed_at=observed_at)

    def live_daily_usage(self, account_number: str, et_date: str):
        return self.execution.live_daily_usage(account_number, et_date)

    def recent_receipts(self, limit: int = 200):
        return self.receipts.recent_receipts(limit)

    def record_sandbox_run(
        self,
        run_id: str,
        data_source: str,
        replay_start: str,
        replay_end: str,
        config: dict[str, Any],
        metrics: dict[str, Any],
        fills: list[dict[str, Any]],
        events: list[dict[str, Any]] | None = None,
    ):
        return self.sandbox.record_sandbox_run(
            run_id, data_source, replay_start, replay_end, config, metrics, fills, events
        )

    def recent_sandbox_runs(self, limit: int = 50):
        return self.sandbox.recent_sandbox_runs(limit)

    def sandbox_run(self, run_id: str):
        return self.sandbox.sandbox_run(run_id)

    def record_research_trials(self, dataset_hash: str, trials: list[dict[str, Any]]):
        return self.research.record_research_trials(dataset_hash, trials)

    def research_trial_count(self, dataset_hash: str):
        return self.research.research_trial_count(dataset_hash)

    def reserve_research_holdout(
        self,
        *,
        dataset_hash: str,
        development_hash: str,
        holdout_hash: str,
        holdout_start: str,
        holdout_end: str,
        policy_version: int,
        provenance_hash: str = "",
        development_quality: dict[str, Any] | None = None,
        holdout_quality: dict[str, Any] | None = None,
    ):
        return self.research.reserve_research_holdout(
            dataset_hash=dataset_hash,
            development_hash=development_hash,
            holdout_hash=holdout_hash,
            holdout_start=holdout_start,
            holdout_end=holdout_end,
            policy_version=policy_version,
            provenance_hash=provenance_hash,
            development_quality=development_quality,
            holdout_quality=holdout_quality,
        )

    def freeze_research_holdout(self, holdout_id: int, selected_fingerprint: str):
        return self.research.freeze_research_holdout(holdout_id, selected_fingerprint)

    def claim_research_holdout(self, holdout_id: int, selected_fingerprint: str):
        return self.research.claim_research_holdout(holdout_id, selected_fingerprint)

    def consume_research_holdout(self, holdout_id: int, selected_fingerprint: str, metrics: dict[str, Any]):
        return self.research.consume_research_holdout(holdout_id, selected_fingerprint, metrics)

    def invalidate_research_holdout(self, holdout_id: int):
        return self.research.invalidate_research_holdout(holdout_id)

    def record_research_promotion(
        self,
        *,
        dataset_hash: str,
        strategy_fingerprint: str,
        policy_version: int,
        status: str,
        source: str,
        replay_end: str,
        gates: list[dict[str, Any]],
        risk_envelope: dict[str, float | int],
        holdout_id: int | None = None,
        provenance_hash: str = "",
        provenance: dict[str, Any] | None = None,
    ):
        return self.research.record_research_promotion(
            dataset_hash=dataset_hash,
            strategy_fingerprint=strategy_fingerprint,
            policy_version=policy_version,
            status=status,
            source=source,
            replay_end=replay_end,
            gates=gates,
            risk_envelope=risk_envelope,
            holdout_id=holdout_id,
            provenance_hash=provenance_hash,
            provenance=provenance,
        )

    def research_promotion(self, promotion_id: int | None = None):
        return self.research.research_promotion(promotion_id)

    def close(self):
        with self._lock:
            self._connection.close()
