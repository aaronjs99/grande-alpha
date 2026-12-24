from __future__ import annotations

from .base import Repository
from .execution_authority import ExecutionAuthorityMethods
from .execution_risk import ExecutionRiskMethods


class ExecutionRepository(
    ExecutionAuthorityMethods,
    ExecutionRiskMethods,
    Repository,
):
    """One SQLite repository composed from focused authority and risk operations."""
