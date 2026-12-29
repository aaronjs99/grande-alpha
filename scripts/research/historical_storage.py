from __future__ import annotations

import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from threading import Event
from typing import Any

from grande_alpha.configuration.atomic_files import open_pending
from grande_alpha.domain.market_models import Bar
from grande_alpha.research.historical import assess_quality
from grande_alpha.research.historical_models import (
    RUNTIME_PROVENANCE_FIELDS,
    DataProvenance,
    HistoricalBundle,
    ReplayFrame,
)


def _bar_dict(bar: Bar) -> dict[str, Any]:
    return {
        "symbol": bar.symbol,
        "start": bar.start.isoformat(),
        "open": bar.open,
        "high": bar.high,
        "low": bar.low,
        "close": bar.close,
        "samples": bar.samples,
        "volume": bar.volume,
    }


def _bar_from_dict(raw: dict[str, Any]) -> Bar:
    return Bar(
        symbol=str(raw["symbol"]),
        start=datetime.fromisoformat(str(raw["start"])).astimezone(UTC),
        open=float(raw["open"]),
        high=float(raw["high"]),
        low=float(raw["low"]),
        close=float(raw["close"]),
        samples=int(raw.get("samples", 1)),
        volume=float(raw.get("volume", 0.0)),
    )


def save_bundle(bundle: HistoricalBundle, path: Path, *, cancelled: Event | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "source": bundle.source,
        "downloaded_at": bundle.downloaded_at.isoformat(),
        "interval": bundle.interval,
        "dataset_hash": bundle.dataset_hash,
        "market_hours": bundle.market_hours,
        "provenance": bundle.provenance.as_dict() if bundle.provenance is not None else None,
    }
    descriptor, temporary = open_pending(path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            output.write(json.dumps(payload, separators=(",", ":"), allow_nan=False)[:-1] + ',"frames":[')
            for index, frame in enumerate(bundle.frames):
                if cancelled is not None and cancelled.is_set():
                    raise InterruptedError("History save cancelled")
                if index:
                    output.write(",")
                row = {
                    "start": frame.start.isoformat(),
                    "qqq": _bar_dict(frame.qqq),
                    "tqqq": _bar_dict(frame.tqqq),
                    "sqqq": _bar_dict(frame.sqqq),
                }
                json.dump(row, output, separators=(",", ":"), allow_nan=False)
            output.write("]}")
            output.flush()
            os.fsync(output.fileno())
        if cancelled is not None and cancelled.is_set():
            raise InterruptedError("History save cancelled")
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def load_bundle(path: Path) -> HistoricalBundle:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        frames = [
            ReplayFrame(
                datetime.fromisoformat(row["start"]).astimezone(UTC),
                _bar_from_dict(row["qqq"]),
                _bar_from_dict(row["tqqq"]),
                _bar_from_dict(row["sqqq"]),
            )
            for row in payload["frames"]
        ]
        source, downloaded_at = str(payload["source"]), datetime.fromisoformat(payload["downloaded_at"]).astimezone(UTC)
        interval = str(payload.get("interval", "1m"))
        market_hours = str(payload.get("market_hours", "regular_hours"))
        quality = assess_quality(frames, interval, market_hours)
        raw_provenance = payload.get("provenance")
        allowed = DataProvenance.__dataclass_fields__.keys()
        provenance = DataProvenance(
            **{key: value for key, value in raw_provenance.items() if key in allowed}
        ) if isinstance(raw_provenance, dict) else None
    except (AttributeError, KeyError, OverflowError, RecursionError, TypeError, ValueError) as error:
        raise ValueError(f"{path.name} is damaged or is not a GRANDE Alpha history file") from error
    expected_hash = str(payload.get("dataset_hash") or quality.dataset_hash)
    if expected_hash != quality.dataset_hash:
        raise ValueError("Cached historical dataset hash does not match its contents")
    if provenance is not None:
        stored_digest = str(raw_provenance.get("digest") or "")
        if not stored_digest:
            raise ValueError("Cached historical provenance is missing its required digest")
        if stored_digest != provenance.digest:
            legacy_payload = {
                key: raw_provenance[key]
                for key in allowed
                if key not in RUNTIME_PROVENANCE_FIELDS and key in raw_provenance
            }
            legacy_digest = hashlib.sha256(
                json.dumps(legacy_payload, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest()
            if RUNTIME_PROVENANCE_FIELDS.intersection(raw_provenance) or stored_digest != legacy_digest:
                raise ValueError("Cached historical provenance hash does not match its contents")
    return HistoricalBundle(
        source=source,
        downloaded_at=downloaded_at,
        frames=frames,
        interval=interval,
        dataset_hash=quality.dataset_hash,
        quality=quality,
        market_hours=market_hours,
        provenance=provenance,
    )
