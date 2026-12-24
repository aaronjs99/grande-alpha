from __future__ import annotations

from grande_alpha.domain.policy import session_key
from grande_alpha.research.historical_models import HistoricalBundle
from grande_alpha.research.sandbox import SandboxReplayRunner
from grande_alpha.research.sandbox_models import SandboxConfig, SandboxResult


def _run_replay(
    bundle: HistoricalBundle,
    config: SandboxConfig,
    replay_runner: SandboxReplayRunner | None,
) -> SandboxResult:
    return (replay_runner or SandboxReplayRunner()).run(bundle, config)


def _sessions(bundle: HistoricalBundle) -> dict[str, list]:
    grouped: dict[str, list] = {}
    for frame in bundle.frames:
        day = session_key(frame.start, bundle.market_hours)
        grouped.setdefault(day, []).append(frame)
    return grouped
