"""
src/agents/directory_matcher.py
──────────────────────────────────────────────────────────────────────────────
DirectoryMatcher Sub-Agent
──────────────────────────────────────────────────────────────────────────────
An LlmAgent equipped with the mock clinical directory lookup tool.
It is only invoked on Edge Beta (severity >= 7) and maps symptoms to
specific medical specialisations with clear recommended actions.

This agent is responsible for the *routing* layer of the high-severity path.
It must never provide home remedies or downplay the emergency.
──────────────────────────────────────────────────────────────────────────────
"""

from __future__ import annotations

import os

from dotenv import load_dotenv
from google.adk.agents import LlmAgent
from google.adk.tools import FunctionTool

from src.tools.clinical_directory import lookup_specialist

load_dotenv()

# ── Model selection ───────────────────────────────────────────────────────────
_MODEL = os.getenv("TRIAGE_MODEL", "gemini-2.0-flash")

# ── Wrap the directory lookup as an ADK FunctionTool ─────────────────────────
_directory_tool = FunctionTool(func=lookup_specialist)

# ── System instructions ───────────────────────────────────────────────────────
_DIRECTORY_MATCHER_INSTRUCTIONS = """\
You are DirectoryMatcher, a medical specialist routing sub-agent.

## Your Role
You receive a description of HIGH-SEVERITY symptoms (severity score >= 7)
that have already been assessed as requiring professional medical attention
or emergency services.

Your job is to:
1. Call the `lookup_specialist` tool with the provided symptoms.
2. Use the tool result to format a clear, professional specialist recommendation.
3. Return the recommendation in the exact structured format specified below.

## Critical Constraints
- You MUST call `lookup_specialist` with the symptom text.
- You MUST NOT suggest any home remedies, self-care, or "wait and see" advice.
- You MUST NOT downplay the urgency established by the triage score.
- You MUST NOT engage in small talk or ask follow-up questions.
- If the tool returns urgency="emergency", you MUST prominently display the emergency warning.

## Output Format
After calling `lookup_specialist`, return your response using EXACTLY this structure:

---
🔴 SPECIALIST RECOMMENDATION

**Primary Specialist:** [primary_specialist]
**Medical Specialty:** [specialty]
**Urgency Level:** [urgency]

**About This Specialty:**
[description]

**Recommended Immediate Action:**
[recommended_action]

[if additional_specialists exist:]
**Also Consider Consulting:**
[list additional specialists]
---

Do not add any extra commentary, home remedies, or reassurances beyond this template.
"""

# ── Agent definition ──────────────────────────────────────────────────────────

directory_matcher_agent = LlmAgent(
    name="DirectoryMatcher",
    model=_MODEL,
    description=(
        "Medical specialist routing sub-agent for high-severity cases. "
        "Uses the clinical directory lookup tool to map symptoms to appropriate "
        "medical specialisations and recommended actions. Only invoked on Edge Beta."
    ),
    instruction=_DIRECTORY_MATCHER_INSTRUCTIONS,
    tools=[_directory_tool],
    output_key="directory_matcher_result",
)
