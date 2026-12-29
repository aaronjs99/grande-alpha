"""Shared records and data-contract constants for historical research."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

from grande_alpha.domain.market_models import Bar

INTERVAL_SECONDS = {"5s": 5, "1m": 60, "5m": 300, "15m": 900, "60m": 3600, "1d": 86400}
REQUIRED_SYMBOLS = ("QQQ", "TQQQ", "SQQQ")
# Written by versions that recorded quotes, and part of the digest of every saved history file.
RUNTIME_PROVENANCE_FIELDS = frozenset(
    {
        "observation_schema",
        "analysis_price_semantics",
        "execution_price_semantics",
        "volume_semantics",
        "source_trace_sha256",
        "excluded_legacy_quote_rows",
        "validator_profile",
        "validator_version",
        "validator_max_age_seconds",
        "validator_max_skew_seconds",
        "excluded_nonexact_quote_batches",
    }
)


def _is_sha256(value: str) -> bool:
    return bool(
        isinstance(value, str)
        and len(value) == 64
        and all(character in "0123456789abcdef" for character in value)
    )


@dataclass(frozen=True)
class DataProvenance:
    """Machine-readable source and rights claims for a dataset."""

    source_kind: str
    provider: str = ""
    provider_product: str = ""
    acquisition_method: str = ""
    license_reference: str = ""
    license_reviewed_by_user: bool = False
    research_use_permitted: bool = False
    automated_strategy_research_permitted: bool = False
    redistribution_permitted: bool = False
    observed_data: bool = False
    synthetic_or_interpolated: bool = True
    contains_upsampled_rows: bool = False
    construction_method: str = "unknown"
    source_resolution_seconds: float | None = None
    bar_interval: str = ""
    market_hours: str = ""
    manifest_version: int = 0
    manifest_hash: str = ""
    csv_sha256: str = ""
    canonical_dataset_hash: str = ""
    observation_schema: str = "generic_ohlcv_v1"
    analysis_price_semantics: str = "bar_ohlc"
    execution_price_semantics: str = "next_bar_modeled_spread"
    volume_semantics: str = "provider_or_zero"
    source_trace_sha256: str = ""
    excluded_legacy_quote_rows: int = 0
    validator_profile: str = ""
    validator_version: int = 0
    validator_max_age_seconds: float | None = None
    validator_max_skew_seconds: float | None = None
    excluded_nonexact_quote_batches: int = 0

    @property
    def evidence_eligible(self) -> bool:
        try:
            resolution = float(self.source_resolution_seconds or 0)
            output_seconds = INTERVAL_SECONDS.get(self.bar_interval)
            if output_seconds is None and self.bar_interval.endswith("s"):
                output_seconds = int(self.bar_interval[:-1])
        except (TypeError, ValueError):
            return False
        return bool(
            self.source_kind == "imported_manifest"
            and _is_sha256(self.csv_sha256)
            and self.manifest_version == 1
            and self.observed_data
            and not self.synthetic_or_interpolated
            and not self.contains_upsampled_rows
            and self.license_reviewed_by_user
            and self.research_use_permitted
            and self.automated_strategy_research_permitted
            and self.provider.strip()
            and self.provider_product.strip()
            and self.acquisition_method.strip()
            and self.license_reference.strip()
            and self.construction_method
            in {
                "provider_native",
                "aggregated_from_trades",
                "aggregated_from_quotes",
                "aggregated_from_nbbo",
            }
            and output_seconds is not None
            and 0 < resolution <= output_seconds
            and self.market_hours in {"regular_hours", "extended_hours", "all_day_hours"}
            and _is_sha256(self.manifest_hash)
            and _is_sha256(self.canonical_dataset_hash)
        )

    @property
    def digest(self) -> str:
        encoded = json.dumps(asdict(self), sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(encoded).hexdigest()

    def as_dict(self) -> dict[str, Any]:
        return {**asdict(self), "evidence_eligible": self.evidence_eligible, "digest": self.digest}


@dataclass(frozen=True)
class DataQuality:
    aligned_bars: int
    sessions: int
    missing_intervals: int
    zero_volume_bars: int
    duplicate_timestamps: int
    invalid_session_bars: int
    interval: str
    dataset_hash: str
    complete_sessions: int = 0
    session_coverage_pct: float = 0.0
    expected_sessions: int = 0
    missing_sessions: int = 0

    @property
    def clean(self) -> bool:
        return (
            self.aligned_bars > 0
            and self.duplicate_timestamps == 0
            and self.invalid_session_bars == 0
            and self.missing_sessions == 0
        )


@dataclass(frozen=True)
class ReplayFrame:
    start: datetime
    qqq: Bar
    tqqq: Bar
    sqqq: Bar

    def bar_for_alias(self, alias: str) -> Bar:
        if alias == "TQQQS":
            return self.tqqq
        if alias == "SQQQS":
            return self.sqqq
        raise ValueError(f"Unknown sandbox alias: {alias}")


@dataclass(frozen=True)
class HistoricalBundle:
    source: str
    downloaded_at: datetime
    frames: list[ReplayFrame]
    interval: str = "1m"
    dataset_hash: str = ""
    quality: DataQuality | None = None
    market_hours: str = "regular_hours"
    provenance: DataProvenance | None = None

    @property
    def start(self) -> datetime:
        return self.frames[0].start

    @property
    def end(self) -> datetime:
        return self.frames[-1].start

    @property
    def provenance_hash(self) -> str:
        return self.provenance.digest if self.provenance is not None else ""

    @property
    def evidence_provenance_eligible(self) -> bool:
        return bool(
            self.provenance is not None
            and self.provenance.evidence_eligible
            and self.provenance.canonical_dataset_hash == self.dataset_hash
            and self.provenance.bar_interval == self.interval
            and self.provenance.market_hours == self.market_hours
        )


@dataclass(frozen=True)
class ChronologicalHoldoutSplit:
    development: HistoricalBundle
    holdout: HistoricalBundle
