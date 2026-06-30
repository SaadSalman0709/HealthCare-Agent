"""
healthcare_triage/agent.py
──────────────────────────────────────────────────────────────────────────────
ADK Web UI Entrypoint
──────────────────────────────────────────────────────────────────────────────
ADK 2.x expects `adk web <agents_dir>` where each sub-folder of <agents_dir>
contains an `agent.py` file that exposes a module-level `root_agent` variable.

This file IS that agent.py for the HealthcareTriage agent.

Usage:
    uv run adk web agents/
    # then open http://localhost:8000

The agent is discovered as "healthcare_triage" (folder name).
──────────────────────────────────────────────────────────────────────────────
"""

import sys
import os

# Ensure the project root is on the Python path so `src.*` imports work
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

# Re-export root_agent from the canonical location
from src.agents.manager import root_agent  # noqa: F401, E402

__all__ = ["root_agent"]
