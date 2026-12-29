from __future__ import annotations

from pathlib import Path

from platformdirs import user_data_path

APP_NAME = "GRANDEAlpha"
MCP_URL = "https://agent.robinhood.com/mcp/trading"


def data_dir() -> Path:
    """Return the application-data location without creating or migrating anything."""
    return user_data_path(APP_NAME, appauthor=False)


def ensure_data_dir() -> Path:
    """Create the application-data location for an operation that will write to it."""
    path = data_dir()
    path.mkdir(parents=True, exist_ok=True)
    return path
