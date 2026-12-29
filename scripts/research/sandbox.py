from __future__ import annotations

from pathlib import Path

from grande_alpha.configuration.config import data_dir
from grande_alpha.configuration.json_inputs import load_json
from grande_alpha.research.sandbox_models import SandboxConfig


def sandbox_config_path() -> Path:
    return data_dir() / "sandbox_config.json"


def load_sandbox_config() -> SandboxConfig:
    path = sandbox_config_path()
    problem = "are invalid or unreadable"
    try:
        raw = load_json(path, max_bytes=65_536)
        if not isinstance(raw, dict):
            raise ValueError("Sandbox settings must be a JSON object")
        allowed = SandboxConfig.__dataclass_fields__.keys()
        unknown = sorted(raw.keys() - allowed)
        if unknown:
            problem = "contain unknown fields: " + ", ".join(repr(key) for key in unknown)
            raise ValueError(problem)
        config = SandboxConfig(**raw)
        config.validate()
        return config
    except FileNotFoundError:
        return SandboxConfig()
    except (OSError, ValueError, TypeError, RecursionError):
        raise ValueError(
            f"Saved sandbox settings at {path} {problem}. "
            "Correct this file or move it aside before retrying; it was left unchanged."
        ) from None
