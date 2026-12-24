from __future__ import annotations

from .base import Repository
from .research_evidence import ResearchEvidenceMethods
from .research_holdouts import ResearchHoldoutMethods


class ResearchRepository(
    ResearchHoldoutMethods,
    ResearchEvidenceMethods,
    Repository,
):
    """Research ledgers share the store connection and transaction manager."""
