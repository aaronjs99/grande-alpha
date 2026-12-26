from __future__ import annotations

import json
import math
from datetime import UTC, date, datetime

from grande_alpha.domain.loss_recovery import recovery_deadline
from grande_alpha.domain.policy import EASTERN

from .validation import _parse_aware_utc


class ExecutionRiskMethods:
    def _record_loss_pause(
        self,
        account_number: str,
        et_date: str,
        latched: bool,
        scope_digest: str | None,
        recovery_delay: int | None,
        recovery_unit: str,
        observed: datetime,
    ) -> bool:
        """Update the account pause inside the caller's open risk transaction."""
        if scope_digest is None:
            return False
        pause = self._connection.execute(
            "SELECT * FROM loss_recovery WHERE account_number=?", (account_number,)
        ).fetchone()
        if latched and (pause is None or pause["loss_day"] != et_date):
            eligible = recovery_deadline(observed, recovery_delay, recovery_unit)
            if pause is not None and pause["cleared_at"] is None:
                # Another losing day renews a pause that still runs, and never shortens it.
                running = pause["eligible_at"] and _parse_aware_utc(pause["eligible_at"], field="loss recovery deadline")
                eligible = max(eligible, running) if eligible and running else None
            self._connection.execute(
                "INSERT INTO loss_recovery VALUES(?,?,?,?,?,NULL) ON CONFLICT(account_number) "
                "DO UPDATE SET scope_digest=excluded.scope_digest,loss_day=excluded.loss_day,"
                "paused_at=excluded.paused_at,eligible_at=excluded.eligible_at,cleared_at=NULL",
                (
                    account_number,
                    scope_digest,
                    et_date,
                    observed.astimezone(UTC).isoformat(),
                    eligible.isoformat() if eligible else None,
                ),
            )
            pause = self._connection.execute(
                "SELECT * FROM loss_recovery WHERE account_number=?", (account_number,)
            ).fetchone()
        if pause is None or pause["cleared_at"] is not None:
            return False
        deadline = (
            _parse_aware_utc(pause["eligible_at"], field="loss recovery deadline")
            if pause["eligible_at"]
            else None
        )
        if deadline is None or observed.astimezone(UTC) < deadline:
            return True
        self._connection.execute(
            "UPDATE loss_recovery SET cleared_at=? WHERE account_number=? AND cleared_at IS NULL",
            (observed.astimezone(UTC).isoformat(), account_number),
        )
        return False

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
    ) -> dict[str, float | bool]:
        """Latch app-owned realized plus marked-unrealized losses, excluding outside cash flows."""
        if not account_number.strip() or not scope_digest.strip():
            raise ValueError("Mixed daily risk requires exact account and scope")
        if date.fromisoformat(et_date).isoformat() != et_date:
            raise ValueError("Mixed daily risk requires an exact Eastern date")
        if (
            isinstance(pnl, bool)
            or not isinstance(pnl, (int, float))
            or not math.isfinite(pnl)
            or isinstance(loss_limit, bool)
            or not isinstance(loss_limit, (int, float))
            or not math.isfinite(loss_limit)
            or loss_limit <= 0
        ):
            raise ValueError("Mixed P/L and loss limit must be finite; limit must be positive")
        observed = observed_at or self._store._now()
        if observed.tzinfo is None or observed.utcoffset() is None:
            raise ValueError("Mixed risk observation time must be aware")
        with self.transaction():
            row = self._connection.execute(
                "SELECT * FROM mixed_daily_pnl WHERE account_number=? AND et_date=?",
                (account_number, et_date),
            ).fetchone()
            if row is None and require_existing:
                raise ValueError("Mixed daily P/L history is missing; prior order risk cannot be reset")
            peak, limit, latched = float(pnl), float(loss_limit), False
            if row is None and carry_previous_observation:
                previous = self._connection.execute(
                    "SELECT last_pnl FROM mixed_daily_pnl WHERE account_number=? AND et_date<? "
                    "ORDER BY et_date DESC LIMIT 1",
                    (account_number, et_date),
                ).fetchone()
                if previous is not None:
                    prior = previous["last_pnl"]
                    if not isinstance(prior, (int, float)) or not math.isfinite(prior):
                        raise ValueError("Previous mixed P/L observation is invalid")
                    peak = max(peak, prior)
            if row is not None:
                if (
                    not all(
                        isinstance(row[key], (int, float)) and math.isfinite(row[key])
                        for key in ("peak_pnl", "last_pnl", "loss_limit")
                    )
                    or row["peak_pnl"] < row["last_pnl"]
                    or row["loss_limit"] <= 0
                    or row["loss_latched"] not in (0, 1)
                ):
                    raise ValueError("Stored mixed daily P/L is invalid")
                peak = max(peak, row["peak_pnl"])
                limit = min(limit, row["loss_limit"])
                latched = bool(row["loss_latched"])
            latched = latched or peak - pnl >= limit
            self._connection.execute(
                "INSERT INTO mixed_daily_pnl VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(account_number,et_date) DO UPDATE SET "
                "peak_pnl=excluded.peak_pnl,last_pnl=excluded.last_pnl,"
                "loss_limit=excluded.loss_limit,loss_latched=excluded.loss_latched",
                (account_number, et_date, peak, pnl, limit, int(latched)),
            )
            recovery_blocked = self._record_loss_pause(
                account_number,
                et_date,
                latched,
                scope_digest,
                recovery_delay,
                recovery_unit,
                observed,
            )
        return {
            "peak_pnl": peak,
            "last_pnl": float(pnl),
            "loss_limit": limit,
            "loss_latched": latched,
            "recovery_blocked": recovery_blocked,
        }

    def carry_mixed_daily_pnl(
        self, account_number: str, et_date: str, loss_limit: float, *, require_existing: bool,
    ) -> None:
        """Open a day at the previous observation while a holding has no price to mark.

        An existing record, its peak and its loss latch never change. The first full
        observation then measures the day's loss from this carried value.
        """
        with self.transaction():
            if self._connection.execute(
                "SELECT 1 FROM mixed_daily_pnl WHERE account_number=? AND et_date=?", (account_number, et_date),
            ).fetchone() is not None:
                return
            if require_existing:
                raise ValueError("Mixed daily P/L history is missing; prior order risk cannot be reset")
            self._connection.execute(
                "INSERT INTO mixed_daily_pnl "
                "SELECT account_number,?,last_pnl,last_pnl,?,0 FROM mixed_daily_pnl "
                "WHERE account_number=? AND et_date<? ORDER BY et_date DESC LIMIT 1",
                (et_date, loss_limit, account_number, et_date),
            )

    def acknowledge_loss_recovery(self, account_number: str, *, observed_at: datetime | None = None) -> bool:
        """Explicit manual restart clears only the recovery pause, never daily loss history."""
        observed = observed_at or self._store._now()
        if not account_number.strip() or observed.tzinfo is None or observed.utcoffset() is None:
            raise ValueError("Manual recovery requires an account and aware time")
        with self.transaction():
            row = self._connection.execute(
                "SELECT paused_at FROM loss_recovery WHERE account_number=? AND cleared_at IS NULL",
                (account_number,),
            ).fetchone()
            if row is None:
                return False
            if observed.astimezone(UTC) < _parse_aware_utc(row["paused_at"], field="loss pause time"):
                raise ValueError("Recovery cannot precede the loss pause")
            self._connection.execute(
                "UPDATE loss_recovery SET cleared_at=? WHERE account_number=? AND cleared_at IS NULL",
                (observed.astimezone(UTC).isoformat(), account_number),
            )
            return True

    def live_daily_usage(self, account_number: str, et_date: str) -> dict[str, float | int | str]:
        """Restore placement-attempt usage and receipt-chain state for an ET trading date."""

        if not isinstance(account_number, str) or not account_number.strip():
            raise ValueError("Account number must be a nonempty string")
        try:
            requested_date = date.fromisoformat(et_date)
        except (TypeError, ValueError) as exc:
            raise ValueError("Trading date must use YYYY-MM-DD") from exc
        with self._lock:
            rows = self._connection.execute(
                """SELECT submission_started_at,authorized_notional FROM order_intents
                WHERE account_number=? AND submission_started_at IS NOT NULL""",
                (account_number.strip(),),
            ).fetchall()
            receipt = self._connection.execute(
                """SELECT payload_json FROM receipts WHERE category='authority_action'
                ORDER BY id DESC LIMIT 1"""
            ).fetchone()
        daily_notional = 0.0
        submitted_orders = 0
        for row in rows:
            try:
                submitted_at = datetime.fromisoformat(row["submission_started_at"])
                notional = float(row["authorized_notional"])
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError("Stored submission provenance is invalid") from exc
            if submitted_at.tzinfo is None or not math.isfinite(notional) or notional < 0:
                raise ValueError("Stored submission provenance is invalid")
            if submitted_at.astimezone(EASTERN).date() == requested_date:
                daily_notional += notional
                submitted_orders += 1
        last_digest = ""
        if receipt is not None:
            try:
                payload = json.loads(receipt["payload_json"])
            except (TypeError, json.JSONDecodeError) as exc:
                raise ValueError("Stored authority receipt is invalid") from exc
            if not isinstance(payload, dict):
                raise ValueError("Stored authority receipt is invalid")
            digest = payload.get("receipt_digest", "")
            if digest is not None and not isinstance(digest, str):
                raise ValueError("Stored authority receipt digest is invalid")
            last_digest = digest or ""
        return {
            "daily_notional": daily_notional,
            "submitted_orders": submitted_orders,
            "last_receipt_digest": last_digest,
        }
