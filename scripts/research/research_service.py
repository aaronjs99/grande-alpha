from __future__ import annotations

from dataclasses import asdict

from grande_alpha.persistence.store import AuditStore
from grande_alpha.research.evidence_contract import (
    EVIDENCE_POLICY_VERSION,
    FINAL_HOLDOUT_PURGE_SESSIONS,
    FINAL_HOLDOUT_SESSIONS,
    MIN_TOTAL_EVIDENCE_SESSIONS,
    strategy_fingerprint,
    tested_risk_envelope,
)
from grande_alpha.research.evidence_promotion import promotion_report
from grande_alpha.research.evidence_replay import _sessions
from grande_alpha.research.evidence_search import candidate_grid, parameter_sweep, walk_forward
from grande_alpha.research.evidence_statistics import (
    cost_stress,
    cost_stressed_config,
    forced_flatten_count,
    random_entry_control,
)
from grande_alpha.research.historical import split_final_holdout
from grande_alpha.research.historical_models import HistoricalBundle
from grande_alpha.research.sandbox import SandboxReplayRunner
from grande_alpha.research.sandbox_models import SandboxConfig


def _quality_allows_holdout_reservation(bundle: HistoricalBundle) -> bool:
    """Require the entire observed chronology to be clean before sealing a subset."""

    quality = bundle.quality
    return bool(
        quality
        and quality.clean
        and quality.sessions >= MIN_TOTAL_EVIDENCE_SESSIONS
        and quality.missing_intervals == 0
        and quality.missing_sessions == 0
        and quality.session_coverage_pct >= 95.0
    )


def run_evidence_lab(
    bundle: HistoricalBundle,
    config: SandboxConfig,
    store: AuditStore,
    *,
    note: str = "",
) -> int:
    """Run and record the evidence pipeline without any broker access; return its receipt ID."""

    config.validate()
    if bundle.interval == "1d":
        # A five-session test block holds five daily bars, fewer than any strategy warm-up.
        raise ValueError("Evidence Lab needs intraday bars; no final holdout was reserved or evaluated")
    replay_runner = SandboxReplayRunner.for_evidence_bundle(bundle)
    sessions = bundle.quality.sessions if bundle.quality else 0
    development = bundle
    holdout_bundle = None
    holdout_id = None
    holdout_result = None
    holdout_quality = None
    holdout_quality_ok = False
    evidence_development_sessions = (
        max(0, sessions - FINAL_HOLDOUT_SESSIONS - FINAL_HOLDOUT_PURGE_SESSIONS)
        if bundle.evidence_provenance_eligible
        else sessions
    )
    if (
        bundle.evidence_provenance_eligible
        and _quality_allows_holdout_reservation(bundle)
    ):
        split = split_final_holdout(
            bundle,
            FINAL_HOLDOUT_SESSIONS,
            FINAL_HOLDOUT_PURGE_SESSIONS,
        )
        development = split.development
        bars = [len(frames) for frames in _sessions(development).values()]
        # The walk-forward test blocks: five sessions each, after 20 training sessions and one purged.
        if min(sum(bars[day:day + 5]) for day in range(21, len(bars) - 4, 5)) < config.warmup_bars + 3:
            raise ValueError(f"The {config.warmup_bars}-bar warm-up is too long for five sessions of {bundle.interval} "
                             "bars; no final holdout was reserved or evaluated")
        holdout_bundle = split.holdout
        holdout_quality = holdout_bundle.quality
        holdout_quality_ok = bool(
            holdout_quality
            and holdout_quality.clean
            and holdout_quality.missing_intervals == 0
            and holdout_quality.missing_sessions == 0
            and holdout_quality.session_coverage_pct >= 95.0
        )
        holdout_id = store.reserve_research_holdout(
            dataset_hash=bundle.dataset_hash,
            development_hash=development.dataset_hash,
            holdout_hash=holdout_bundle.dataset_hash,
            holdout_start=holdout_bundle.start.isoformat(),
            holdout_end=holdout_bundle.end.isoformat(),
            policy_version=EVIDENCE_POLICY_VERSION,
            provenance_hash=bundle.provenance_hash,
            development_quality=(
                asdict(development.quality) if development.quality is not None else None
            ),
            holdout_quality=(asdict(holdout_quality) if holdout_quality is not None else None),
        )
        if not holdout_quality_ok:
            store.invalidate_research_holdout(holdout_id)

    try:
        base = replay_runner.run(development, config)
        candidates = candidate_grid(config)
        points = parameter_sweep(development, candidates, replay_runner)
        store.record_research_trials(
            development.dataset_hash,
            [
                {
                    "trial_fingerprint": strategy_fingerprint(candidate, bundle.interval),
                    "config": asdict(candidate),
                    "metrics": asdict(point),
                }
                for candidate, point in zip(candidates, points, strict=True)
            ],
        )
        total_trial_count = store.research_trial_count(development.dataset_hash)
        stressed = cost_stress(development, config, replay_runner)
        random_percentile = random_entry_control(
            development,
            config,
            base.return_pct,
            replay_runner=replay_runner,
        )
        development_sessions = development.quality.sessions if development.quality else 0
        walk = None
        if development_sessions >= 15:
            test_sessions = max(1, min(5, development_sessions // 7))
            train_sessions = max(5, min(20, development_sessions - 5 * test_sessions))
            if train_sessions + test_sessions <= development_sessions:
                walk = walk_forward(
                    development,
                    candidates,
                    train_sessions,
                    test_sessions,
                    test_sessions,
                    1,
                    replay_runner,
                )

        selected_fingerprint = strategy_fingerprint(config, bundle.interval)
        development_report = promotion_report(
            bundle,
            config,
            base,
            points,
            stressed,
            walk,
            random_percentile,
            total_trial_count=total_trial_count,
            evidence_sessions=evidence_development_sessions,
            evidence_quality=development.quality,
            holdout_quality=holdout_quality,
        )
        development_passed = all(
            gate.passed for gate in development_report.gates if gate.name != "Sealed final holdout"
        )
        if (
            holdout_id is not None
            and holdout_bundle is not None
            and holdout_quality_ok
            and development_passed
        ):
            store.freeze_research_holdout(holdout_id, selected_fingerprint)
            store.claim_research_holdout(holdout_id, selected_fingerprint)
            stressed_holdout_config = cost_stressed_config(config, 3.0)
            holdout_result = replay_runner.run(holdout_bundle, stressed_holdout_config)
            store.consume_research_holdout(
                holdout_id,
                selected_fingerprint,
                {
                    **holdout_result.metrics(),
                    "cost_multiplier": 3.0,
                    "forced_flatten_count": forced_flatten_count(holdout_result),
                    "holdout_hash": holdout_bundle.dataset_hash,
                    "holdout_start": holdout_bundle.start.isoformat(),
                    "holdout_end": holdout_bundle.end.isoformat(),
                },
            )

        report = promotion_report(
            bundle,
            config,
            base,
            points,
            stressed,
            walk,
            random_percentile,
            total_trial_count=total_trial_count,
            holdout_result=holdout_result,
            holdout_id=holdout_id if holdout_result is not None else None,
            evidence_sessions=evidence_development_sessions,
            evidence_quality=development.quality,
            holdout_quality=holdout_quality,
        )
    except Exception:
        if holdout_id is not None:
            store.invalidate_research_holdout(holdout_id)
        raise
    promotion_id = store.record_research_promotion(
        dataset_hash=report.dataset_hash,
        strategy_fingerprint=report.strategy_fingerprint,
        policy_version=report.policy_version,
        status=report.status,
        source=bundle.source,
        replay_end=bundle.end.isoformat(),
        gates=[asdict(gate) for gate in report.gates],
        risk_envelope=tested_risk_envelope(config),
        holdout_id=report.holdout_id,
        provenance_hash=bundle.provenance_hash,
        provenance=bundle.provenance.as_dict() if bundle.provenance is not None else None,
    )
    store.receipt(
        "sandbox_evidence",
        f"Evidence lab status: {report.status}",
        {
            "promotion_id": promotion_id,
            "dataset_hash": report.dataset_hash,
            "gates": [asdict(gate) for gate in report.gates],
            "note": note.strip(),
            "registered_trial_count": total_trial_count,
            "provenance_hash": bundle.provenance_hash,
            "development_quality": (
                asdict(development.quality) if development.quality is not None else None
            ),
            "holdout_quality": asdict(holdout_quality) if holdout_quality is not None else None,
        },
        "warning" if not report.passed else "info",
    )
    return promotion_id
