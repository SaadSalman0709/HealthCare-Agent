"""Agents sub-package for the Healthcare Triage Assistant.

Note: manager.py (root_agent) is intentionally excluded here to prevent
a circular import with src.graph.workflow. Import it directly when needed:
    from src.agents.manager import root_agent
"""

from src.agents.safety_auditor import safety_auditor_agent
from src.agents.directory_matcher import directory_matcher_agent

__all__ = [
    "safety_auditor_agent",
    "directory_matcher_agent",
]
