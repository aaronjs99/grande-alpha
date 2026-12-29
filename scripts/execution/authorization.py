"""Exact-account, exact-strategy authorization kept until explicit revocation."""

from __future__ import annotations

import json
import os
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from grande_alpha.configuration.atomic_files import write_text_atomic
from grande_alpha.configuration.json_inputs import load_json

AUTHORIZATION_TERMS = {
    "real_money_orders": True,
    "unattended_within_limits": True,
    "strategy_managed_sells": True,
    "broker_cancellation_is_separate": True,
    "loss_limit_cannot_guarantee_realized_loss": True,
    "no_automatic_renewal": True,
}
PERSISTENT_TERMS = {**AUTHORIZATION_TERMS, "no_automatic_renewal": False,
                    "until_revoked": True}


def _aware(value: object, label: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"{label} must be an ISO 8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise RuntimeError(f"{label} must include an offset")
    return parsed


def _replace_permit(path: Path, value: dict) -> None:
    """Replace one local permit atomically; never leave a half-written grant."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n"
    write_text_atomic(path, payload, overwrite=True)


def _read_permit(path: Path) -> object:
    """Read the permit, waiting up to half a second for a program that holds the file on Windows."""
    try:
        for _ in range(10):
            try:
                return load_json(path, max_bytes=32_768)
            except PermissionError:
                time.sleep(.05)
        return load_json(path, max_bytes=32_768)
    except ValueError as error:
        raise RuntimeError("The saved approval is damaged and allows nothing; review and approve again") from error


def create_authorization(path: Path, account_number: str, scope_digest: str,
                         *, now: datetime | None = None) -> None:
    """Call only after a separate, exact-scope user approval has completed."""
    issued = now or datetime.now(UTC)
    if issued.tzinfo is None or issued.utcoffset() is None:
        raise ValueError("Authorization time must be aware")
    if not account_number.strip() or not scope_digest.strip():
        raise ValueError("Exact account and scope identity are required")
    if path.exists():
        try:
            existing = load_json(path, max_bytes=32_768)
        except ValueError:
            existing = None  # A damaged one approves nothing.
        if isinstance(existing, dict) and existing.get("schema_version") == 2 and existing.get("revoked_at") is None:
            raise RuntimeError("Revoke the current authorization before approving another scope")
        backup = path.with_name(f"{path.name}.{issued.strftime('%Y%m%dT%H%M%S%fZ')}.bak")
        if backup.exists():
            raise RuntimeError("Authorization backup already exists; choose a different time")
        os.replace(path, backup)
    _replace_permit(path, {"schema_version": 2, "scope_digest": scope_digest,
                           "account_number": account_number, "issued_at": issued.isoformat(),
                           "revoked_at": None, "terms": dict(PERSISTENT_TERMS)})


def revoke_authorization(path: Path, *, now: datetime | None = None) -> None:
    value = _read_permit(path)
    if not isinstance(value, dict) or value.get("schema_version") != 2:
        raise RuntimeError("Only a version 2 authorization can be explicitly revoked here")
    if value.get("revoked_at") is not None:
        return
    revoked = now or datetime.now(UTC)
    if revoked.tzinfo is None or revoked.utcoffset() is None:
        raise ValueError("Revocation time must be aware")
    value["revoked_at"] = revoked.isoformat()
    _replace_permit(path, value)


class UserAuthorizationGate:
    def __init__(self, path: Path, account_number: str, *, now=lambda: datetime.now(UTC)):
        if not isinstance(account_number, str) or not account_number.strip():
            raise ValueError("Authorization gate requires the exact account")
        self.path, self.account_number, self.now = path, account_number, now

    def __call__(self, scope_digest: str) -> bool:
        value = _read_permit(self.path)
        if not isinstance(value, dict) or value.get("schema_version") not in {1, 2}:
            raise RuntimeError("Authorization permit schema is invalid")
        version = value["schema_version"]
        required = {"schema_version", "scope_digest", "account_number", "issued_at", "terms"}
        required.add("expires_at" if version == 1 else "revoked_at")
        if set(value) != required:
            raise RuntimeError("Authorization permit fields are invalid")
        if value["scope_digest"] != scope_digest or value["account_number"] != self.account_number:
            raise RuntimeError("The saved approval is for another setup, account or trading rule; review again in the app, "
                               "or run 'session revoke' in the command line, then approve this one")
        terms = value["terms"]
        expected_terms = AUTHORIZATION_TERMS if version == 1 else PERSISTENT_TERMS
        if (not isinstance(terms, dict) or set(terms) != set(expected_terms)
                or any(type(terms[key]) is not bool or terms[key] != expected
                       for key, expected in expected_terms.items())):
            raise RuntimeError("Authorization terms are incomplete or changed")
        issued = _aware(value["issued_at"], "Authorization issue time")
        current = self.now()
        if current.tzinfo is None or current.utcoffset() is None:
            raise RuntimeError("Authorization clock is invalid")
        # Version 2 lasts until revoked, so it stays valid when a clock that was fast at approval is corrected.
        if version == 1:
            expires = _aware(value["expires_at"], "Authorization expiry")
            if not issued <= current < expires or not timedelta(0) < expires-issued <= timedelta(days=7):
                raise RuntimeError("Legacy authorization is expired, future-dated or wider than seven days")
        elif value["revoked_at"] is not None:
            _aware(value["revoked_at"], "Authorization revocation time")
            raise RuntimeError("Authorization has been revoked")
        return True
