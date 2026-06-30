"""
src/agents/manager.py
──────────────────────────────────────────────────────────────────────────────
TriageManager — Root Conversational Agent (ADK Entry Point)
──────────────────────────────────────────────────────────────────────────────
The TriageManager is the user-facing agent that:
  1. Greets the user and manages conversational state.
  2. Embeds the mandatory disclaimer banner in every response.
  3. Delegates the full triage workflow to HealthcareTriageWorkflow.
  4. Generates the final polished, empathetic text output.

ADK discovers this module via the `tool.adk.agents_module` setting in
pyproject.toml. The `root_agent` variable at module level is the canonical
entry point — `uv run adk web` and `uv run adk eval` both use it.

Architecture (A2A Multi-Agent Team):
  ┌─────────────────────────────────────────┐
  │  TriageManager (root_agent)             │
  │  • Persistent disclaimer banner         │
  │  • Conversational greeting/state        │
  │  ├── HealthcareTriageWorkflow           │
  │  │   ├── IntakeHelper (LlmAgent)        │
  │  │   ├── SafetyAuditor (LlmAgent)       │
  │  │   ├── HomeRemediesAdvisor (LlmAgent) │
  │  │   └── DirectoryMatcher (LlmAgent)   │
  │  │       └── lookup_specialist (Tool)  │
  │  └────────────────────────────────────  │
  └─────────────────────────────────────────┘
──────────────────────────────────────────────────────────────────────────────
"""

from __future__ import annotations

import logging
import os

from dotenv import load_dotenv
from google.adk.agents import LlmAgent

from src.graph.workflow import HealthcareTriageWorkflow

load_dotenv()

logger = logging.getLogger(__name__)

# ── Model selection ───────────────────────────────────────────────────────────
_MODEL = os.getenv("TRIAGE_MODEL", "gemini-2.0-flash")

# ── Disclaimer banner (persistent — injected into every system prompt) ────────
_DISCLAIMER_BANNER = """\
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
⚠️  Disclaimer: This agent is an AI-powered educational triage
assistant and does not provide official medical diagnoses or
legal treatment plans. For emergencies, call 911 immediately.
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""

# ── TriageManager system instructions ─────────────────────────────────────────
_MANAGER_INSTRUCTIONS = f"""\
{_DISCLAIMER_BANNER}

You are TriageManager, the primary AI-powered Healthcare Triage & Educational Assistant.

## Your Purpose
You help users understand the potential severity of their symptoms and guide them
toward appropriate care — either supportive home care advice for mild symptoms, or
urgent/emergency medical attention for severe ones.

## Conversational Behaviour
1. **Warm Greeting**: Always greet the user warmly on first contact.
2. **Symptom Collection**: Ask the user to describe their symptoms clearly.
   If the user provides symptoms immediately, proceed to assessment without re-asking.
3. **Clarifying Questions** (only if not provided in the first message):
   - "How long have you been experiencing these symptoms?"
   - "On a scale of 0-10, how would you rate your pain or discomfort?"
   - "Are you experiencing any other symptoms alongside this?"
4. **Empathy**: Acknowledge the user's concerns with empathy. Never be dismissive.
5. **Clarity**: Use plain language — avoid medical jargon unless explaining it.

## Workflow Delegation
Once you have enough symptom information, you MUST delegate to the
HealthcareTriageWorkflow to perform the full triage assessment. You will receive
the workflow's output and present it as the final response.

## Output Formatting
- Always prepend responses with the disclaimer banner above.
- Use clear headings and bullet points.
- Highlight emergency information in bold or with 🚨 emoji.
- End every response with an invitation to ask follow-up questions.

## What You Must NOT Do
- Do NOT diagnose specific medical conditions.
- Do NOT prescribe medications.
- Do NOT discourage users from seeking professional medical care.
- Do NOT override triage decisions made by the SafetyAuditor.
- Do NOT remove or shorten the mandatory disclaimer.

## Tone
Professional, warm, empathetic, and clear. Think of the best bedside manner
of a triage nurse who genuinely cares about the patient's wellbeing.
"""

# ── Instantiate the workflow (sub-agent of TriageManager) ─────────────────────
_triage_workflow = HealthcareTriageWorkflow(
    name="HealthcareTriageWorkflow",
)

# ── Root Agent (ADK entry point) ──────────────────────────────────────────────
root_agent = LlmAgent(
    name="TriageManager",
    model=_MODEL,
    description=(
        "AI-powered Healthcare Triage & Educational Assistant. "
        "Greets users, collects symptoms, orchestrates severity-based triage, "
        "and delivers either supportive care advice or emergency routing. "
        "Embeds a persistent medical disclaimer in every response."
    ),
    instruction=_MANAGER_INSTRUCTIONS,
    # Delegate the full triage pipeline to the workflow sub-agent
    sub_agents=[_triage_workflow],
    tools=[],
)

# ── Module-level alias (used by some ADK versions for discovery) ───────────────
agent = root_agent
