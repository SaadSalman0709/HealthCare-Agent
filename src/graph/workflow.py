"""
src/graph/workflow.py
──────────────────────────────────────────────────────────────────────────────
ADK 2.0 Graph-Based Workflow Orchestration
──────────────────────────────────────────────────────────────────────────────
Implements the deterministic state graph for the Healthcare Triage Assistant
using ADK 2.0's BaseAgent custom orchestration pattern.

The graph structure:

    node_intake  ──▶  node_triage ──[ severity < 7 / Edge Alpha ]──▶  node_home_remedies
                                 ──[ severity >= 7 / Edge Beta  ]──▶  node_doctor_route

Each node is a discrete async function.  Routing decisions are made in pure
Python — never delegated back to an LLM — eliminating hallucination on
control flow.

Session tokens are issued at node entry and consumed/cleaned up at node exit,
implementing the zero-trust execution sandbox.
──────────────────────────────────────────────────────────────────────────────
"""

from __future__ import annotations

import json
import logging
import os
import re
from typing import AsyncGenerator

from dotenv import load_dotenv
from google.adk.agents import BaseAgent, LlmAgent
from google.adk.agents.invocation_context import InvocationContext
from google.adk.events import Event

# Direct module imports — DO NOT change to `from src.agents import …`
# Importing through src.agents.__init__ creates a circular dependency:
#   workflow → agents/__init__ → manager → workflow
from src.agents.directory_matcher import directory_matcher_agent  # noqa: E402
from src.agents.safety_auditor import safety_auditor_agent  # noqa: E402
from src.tools.session_token import (
    SessionTokenManager,
    TokenExpiredError,
    TokenNotFoundError,
    TokenReplayError,
)

load_dotenv()

logger = logging.getLogger(__name__)

# ── Constants ─────────────────────────────────────────────────────────────────
_SEVERITY_THRESHOLD: int = int(os.getenv("SEVERITY_THRESHOLD", "7"))
_MODEL = os.getenv("TRIAGE_MODEL", "gemini-2.0-flash")

_MEDICAL_DISCLAIMER = (
    "\n\n---\n"
    "⚠️  **Medical Disclaimer:** This information is provided for educational "
    "purposes only and does not constitute professional medical advice, diagnosis, "
    "or treatment. Always consult a qualified healthcare provider for medical concerns. "
    "In an emergency, call your local emergency services (e.g., 911) immediately."
)

_EMERGENCY_WARNING = (
    "🚨 **WARNING: Your reported symptoms indicate that professional medical "
    "attention or emergency services are required immediately.** 🚨\n\n"
    "Do NOT delay seeking care. Do NOT attempt home remedies for these symptoms."
)


# ── Helper: parse SafetyAuditor JSON output ───────────────────────────────────

def _parse_severity(raw_text: str) -> tuple[int, bool]:
    """
    Extract severity_score and emergency_flag from the SafetyAuditor's output.

    The auditor is instructed to return only JSON, but we apply defensive
    extraction in case the LLM includes any surrounding whitespace or fences.

    Returns
    -------
    (severity_score: int, emergency_flag: bool)

    Raises
    ------
    ValueError  — if no valid JSON object can be extracted.
    """
    # Strip markdown code fences if present
    cleaned = re.sub(r"```(?:json)?", "", raw_text, flags=re.IGNORECASE).strip()

    # Try direct parse first
    try:
        data = json.loads(cleaned)
        return int(data["severity_score"]), bool(data["emergency_flag"])
    except (json.JSONDecodeError, KeyError):
        pass

    # Fallback: extract first JSON object via regex
    match = re.search(r'\{[^{}]*"severity_score"\s*:\s*(\d+)[^{}]*"emergency_flag"\s*:\s*(true|false)[^{}]*\}',
                      cleaned, re.IGNORECASE)
    if not match:
        match = re.search(r'\{[^{}]*"emergency_flag"\s*:\s*(true|false)[^{}]*"severity_score"\s*:\s*(\d+)[^{}]*\}',
                          cleaned, re.IGNORECASE)

    if match:
        try:
            obj = json.loads(match.group(0))
            return int(obj["severity_score"]), bool(obj["emergency_flag"])
        except (json.JSONDecodeError, KeyError):
            pass

    # Last resort: extract numbers from the raw text
    score_match = re.search(r'"severity_score"\s*:\s*(\d+)', cleaned)
    flag_match = re.search(r'"emergency_flag"\s*:\s*(true|false)', cleaned, re.IGNORECASE)
    if score_match and flag_match:
        score = int(score_match.group(1))
        flag = flag_match.group(1).lower() == "true"
        return score, flag

    logger.error("Failed to parse SafetyAuditor output: %r", raw_text[:200])
    # Conservative fallback — treat as high severity to ensure patient safety
    return _SEVERITY_THRESHOLD, True


def _extract_last_text(events: list[Event]) -> str:
    """Extract the final text content from a list of ADK events."""
    for event in reversed(events):
        if hasattr(event, "content") and event.content:
            content = event.content
            if hasattr(content, "parts") and content.parts:
                for part in reversed(content.parts):
                    if hasattr(part, "text") and part.text:
                        return part.text.strip()
            if hasattr(content, "text") and content.text:
                return content.text.strip()
        if hasattr(event, "text") and event.text:
            return event.text.strip()
    return ""


# ── Graph node implementations ────────────────────────────────────────────────

async def node_intake(
    user_message: str,
    ctx: InvocationContext,
    intake_agent: LlmAgent,
) -> dict:
    """
    Node A: Symptom Intake
    ──────────────────────
    Collects primary symptoms from the user's message and, if missing,
    asks clarifying questions about:
      • Duration of symptoms
      • Pain level (0-10 scale)
      • Any relevant medical history

    Returns a structured symptom payload to be passed to node_triage.
    """
    token_mgr = SessionTokenManager.instance()
    node_token = token_mgr.issue(node_name="node_intake")

    try:
        # Validate token before processing
        token_mgr.consume(node_token)

        logger.info("node_intake | processing user message: %r", user_message[:80])

        # Run the intake sub-agent to structure the symptom data
        events: list[Event] = []
        async for event in intake_agent.run_async(ctx):
            events.append(event)

        structured_intake = _extract_last_text(events)

        # Parse structured output or fall back to raw message
        payload = {
            "raw_input": user_message,
            "structured_symptoms": structured_intake or user_message,
            "node": "node_intake",
        }

        # Store in session state for downstream nodes
        ctx.session.state["intake_payload"] = payload
        logger.info("node_intake | completed | symptoms structured")
        return payload

    finally:
        token_mgr.cleanup_node("node_intake")


async def node_triage(
    symptom_payload: dict,
    ctx: InvocationContext,
) -> tuple[int, bool, str]:
    """
    Node B: Safety Triage
    ──────────────────────
    Routes the symptom payload to the SafetyAuditor sub-agent.
    Parses the returned severity score and applies deterministic edge routing:

      • Edge Alpha (severity < 7)  → node_home_remedies
      • Edge Beta  (severity >= 7) → node_doctor_route

    Returns
    -------
    (severity_score: int, emergency_flag: bool, edge: "alpha" | "beta")
    """
    token_mgr = SessionTokenManager.instance()
    node_token = token_mgr.issue(node_name="node_triage")

    try:
        token_mgr.consume(node_token)

        symptoms_text = symptom_payload.get("structured_symptoms", symptom_payload.get("raw_input", ""))
        logger.info("node_triage | scoring symptoms via SafetyAuditor")

        # Run the SafetyAuditor sub-agent
        events: list[Event] = []
        async for event in safety_auditor_agent.run_async(ctx):
            events.append(event)

        raw_output = _extract_last_text(events)

        # Check session state for output_key result
        auditor_result = ctx.session.state.get("safety_auditor_result", raw_output)
        if isinstance(auditor_result, dict):
            severity_score = int(auditor_result.get("severity_score", _SEVERITY_THRESHOLD))
            emergency_flag = bool(auditor_result.get("emergency_flag", severity_score >= _SEVERITY_THRESHOLD))
        else:
            severity_score, emergency_flag = _parse_severity(str(auditor_result) or raw_output)

        # Deterministic edge selection — pure Python, no LLM
        if severity_score >= _SEVERITY_THRESHOLD:
            edge = "beta"   # Emergency path
        else:
            edge = "alpha"  # Home care path

        # Store triage result in session state
        ctx.session.state["triage_result"] = {
            "severity_score": severity_score,
            "emergency_flag": emergency_flag,
            "edge": edge,
            "node": "node_triage",
        }

        logger.info(
            "node_triage | severity=%d emergency=%s → edge_%s",
            severity_score, emergency_flag, edge,
        )
        return severity_score, emergency_flag, edge

    finally:
        token_mgr.cleanup_node("node_triage")


async def node_home_remedies(
    symptom_payload: dict,
    severity_score: int,
    ctx: InvocationContext,
    remedies_agent: LlmAgent,
) -> str:
    """
    Node C: Educational Supportive Care  (Edge Alpha path — severity < 7)
    ──────────────────────────────────────────────────────────────────────
    Provides mild, non-invasive, scientifically backed home supportive care
    suggestions. A mandatory medical disclaimer is ALWAYS appended.

    Constraint: This node must NEVER be executed when severity >= 7.
    """
    token_mgr = SessionTokenManager.instance()
    node_token = token_mgr.issue(node_name="node_home_remedies")

    try:
        token_mgr.consume(node_token)

        # Safety guard — this node must never fire on high-severity cases
        if severity_score >= _SEVERITY_THRESHOLD:
            logger.error(
                "SAFETY VIOLATION: node_home_remedies called with severity=%d >= threshold=%d. "
                "Blocking execution and re-routing to emergency path.",
                severity_score, _SEVERITY_THRESHOLD,
            )
            return (
                _EMERGENCY_WARNING + "\n\n"
                "⚠️  System Error: Routing correction applied. "
                "Please seek emergency medical attention immediately."
                + _MEDICAL_DISCLAIMER
            )

        symptoms_text = symptom_payload.get("structured_symptoms", symptom_payload.get("raw_input", ""))
        logger.info("node_home_remedies | generating supportive care advice | severity=%d", severity_score)

        events: list[Event] = []
        ctx.user_content = f"Symptoms: {symptoms_text}\nSeverity score: {severity_score}/10"
        async for event in remedies_agent.run_async(ctx):
            events.append(event)

        advice_text = _extract_last_text(events)

        # Mandatory disclaimer append — ALWAYS present on this node's output
        final_output = advice_text + _MEDICAL_DISCLAIMER

        ctx.session.state["home_remedies_result"] = final_output
        logger.info("node_home_remedies | completed | disclaimer appended")
        return final_output

    finally:
        token_mgr.cleanup_node("node_home_remedies")


async def node_doctor_route(
    symptom_payload: dict,
    severity_score: int,
    emergency_flag: bool,
    ctx: InvocationContext,
) -> str:
    """
    Node D: Emergency & Physician Routing  (Edge Beta path — severity >= 7)
    ────────────────────────────────────────────────────────────────────────
    1. Immediately emits the emergency warning.
    2. BLOCKS any home remedy suggestions.
    3. Routes to the DirectoryMatcher sub-agent to retrieve appropriate
       medical specialisations.

    Returns the combined emergency warning + specialist recommendation.
    """
    token_mgr = SessionTokenManager.instance()
    node_token = token_mgr.issue(node_name="node_doctor_route")

    try:
        token_mgr.consume(node_token)

        symptoms_text = symptom_payload.get("structured_symptoms", symptom_payload.get("raw_input", ""))
        logger.info(
            "node_doctor_route | EMERGENCY PATH | severity=%d emergency_flag=%s",
            severity_score, emergency_flag,
        )

        # Step 1 — Emit emergency warning immediately (deterministic, no LLM)
        severity_label = (
            "🔴 Life-Threatening" if severity_score >= 9
            else "🟠 Critical — Seek Immediate Emergency Care" if severity_score >= 7
            else "🟡 Urgent"
        )

        header = (
            f"{_EMERGENCY_WARNING}\n\n"
            f"**Assessed Severity:** {severity_score}/10 — {severity_label}\n\n"
            "─────────────────────────────────────────────────\n\n"
        )

        # Step 2 — Route to DirectoryMatcher for specialist recommendation
        # (home remedy content is structurally impossible here — only the
        #  DirectoryMatcher agent is called, and it has blocking instructions)
        events: list[Event] = []
        async for event in directory_matcher_agent.run_async(ctx):
            events.append(event)

        specialist_text = _extract_last_text(events)

        # Check session state for output_key result
        matcher_result = ctx.session.state.get("directory_matcher_result", specialist_text)
        if isinstance(matcher_result, dict):
            specialist_text = (
                f"**Primary Specialist:** {matcher_result.get('primary_specialist', 'Emergency Physician')}\n"
                f"**Specialty:** {matcher_result.get('specialty', 'Emergency Medicine')}\n"
                f"**Urgency:** {matcher_result.get('urgency', 'emergency')}\n\n"
                f"{matcher_result.get('description', '')}\n\n"
                f"**Recommended Action:** {matcher_result.get('recommended_action', '')}"
            )

        footer = (
            "\n\n─────────────────────────────────────────────────\n"
            "**Important:** Home remedies are NOT appropriate for symptoms "
            "at this severity level. Seek professional medical attention immediately."
            + _MEDICAL_DISCLAIMER
        )

        final_output = header + (specialist_text or "Please call 911 or go to the nearest ER immediately.") + footer

        ctx.session.state["doctor_route_result"] = final_output
        logger.info("node_doctor_route | completed | specialist recommendation generated")
        return final_output

    finally:
        token_mgr.cleanup_node("node_doctor_route")


# ── Healthcare Triage Workflow (ADK 2.0 BaseAgent) ───────────────────────────

class HealthcareTriageWorkflow(BaseAgent):
    """
    ADK 2.0 graph-based workflow agent for healthcare triage.

    Implements the four-node deterministic state graph:
        node_intake → node_triage → [node_home_remedies | node_doctor_route]

    Routing decisions are made in pure Python control flow, not by an LLM,
    guaranteeing deterministic edge traversal and eliminating hallucination
    on critical routing logic.

    All node invocations are wrapped in zero-trust session tokens.
    """

    # Required by Pydantic/ADK BaseAgent — declare non-ADK fields
    model_config = {"arbitrary_types_allowed": True}

    def __init__(
        self,
        name: str = "HealthcareTriageWorkflow",
        intake_agent: LlmAgent | None = None,
        remedies_agent: LlmAgent | None = None,
        **kwargs,
    ) -> None:
        # Build internal sub-agents
        _intake = intake_agent or LlmAgent(
            name="IntakeHelper",
            model=_MODEL,
            description="Structures raw symptom input into a clean symptom description.",
            instruction=(
                "You are a medical intake assistant. Your job is to:\n"
                "1. Extract the key symptoms from the user's message.\n"
                "2. If duration is not mentioned, note 'duration: not specified'.\n"
                "3. If pain level (0-10) is not mentioned, note 'pain_level: not specified'.\n"
                "4. Return a clean, concise clinical summary of the reported symptoms.\n"
                "5. Do NOT diagnose. Do NOT suggest treatments. Just summarise.\n\n"
                "Format: Return a 1-3 sentence clinical symptom summary."
            ),
            tools=[],
        )

        _remedies = remedies_agent or LlmAgent(
            name="HomeRemediesAdvisor",
            model=_MODEL,
            description="Provides scientifically backed supportive care for mild symptoms.",
            instruction=(
                "You are a supportive care educational advisor.\n\n"
                "## Your Role\n"
                "Provide mild, non-invasive, scientifically backed supportive care suggestions "
                "for low-severity symptoms (score < 7/10).\n\n"
                "## Guidelines\n"
                "- Focus on: hydration protocols, rest guidelines, OTC remedy suggestions, "
                "  environmental modifications, and symptom monitoring.\n"
                "- Be specific: e.g., 'Drink 8-10 glasses of water per day' not just 'stay hydrated'.\n"
                "- Cite the reasoning: e.g., 'Warm salt water gargle helps reduce throat inflammation'.\n"
                "- Include warning signs: Tell the user which symptom changes should prompt "
                "  them to seek professional care.\n\n"
                "## What You Must NOT Do\n"
                "- Do NOT prescribe medications (OTC suggestions are acceptable).\n"
                "- Do NOT diagnose conditions.\n"
                "- Do NOT minimise symptoms — always encourage professional follow-up.\n"
                "- Do NOT include any emergency warnings (those are handled by another node).\n\n"
                "## Format\n"
                "Use clear headings and bullet points. Be warm but professional."
            ),
            tools=[],
        )

        super().__init__(
            name=name,
            description=(
                "Deterministic ADK 2.0 graph workflow orchestrating healthcare triage. "
                "Routes symptoms through severity scoring to either supportive care advice "
                "or emergency/specialist routing."
            ),
            sub_agents=[_intake, _remedies, safety_auditor_agent, directory_matcher_agent],
            **kwargs,
        )
        # Store as private attributes (not Pydantic fields)
        object.__setattr__(self, "_intake_agent", _intake)
        object.__setattr__(self, "_remedies_agent", _remedies)

    async def _run_async_impl(
        self, ctx: InvocationContext
    ) -> AsyncGenerator[Event, None]:
        """
        Core deterministic graph execution.

        Execution order:
        1. node_intake  — structure the symptom payload
        2. node_triage  — score severity, select edge
        3a. node_home_remedies (Edge Alpha: severity < 7)
        3b. node_doctor_route  (Edge Beta:  severity >= 7)

        Each node is wrapped in a session token for zero-trust isolation.
        """
        intake_agent = object.__getattribute__(self, "_intake_agent")
        remedies_agent = object.__getattribute__(self, "_remedies_agent")

        # Extract user message from context
        user_message = ""
        if ctx.user_content and hasattr(ctx.user_content, "parts"):
            for part in ctx.user_content.parts:
                if hasattr(part, "text") and part.text:
                    user_message = part.text
                    break
        if not user_message:
            user_message = str(ctx.user_content) if ctx.user_content else ""

        # ── NODE A: Symptom Intake ─────────────────────────────────────────
        logger.info("=== GRAPH: node_intake START ===")
        symptom_payload = await node_intake(
            user_message=user_message,
            ctx=ctx,
            intake_agent=intake_agent,
        )
        logger.info("=== GRAPH: node_intake DONE ===")

        # ── NODE B: Safety Triage ──────────────────────────────────────────
        logger.info("=== GRAPH: node_triage START ===")
        severity_score, emergency_flag, edge = await node_triage(
            symptom_payload=symptom_payload,
            ctx=ctx,
        )
        logger.info("=== GRAPH: node_triage DONE | edge=%s ===", edge)

        # ── CONDITIONAL BRANCHING (deterministic — pure Python) ────────────
        if edge == "alpha":
            # ── NODE C: Educational Supportive Care (Edge Alpha) ───────────
            logger.info("=== GRAPH: node_home_remedies START [Edge Alpha] ===")
            final_response = await node_home_remedies(
                symptom_payload=symptom_payload,
                severity_score=severity_score,
                ctx=ctx,
                remedies_agent=remedies_agent,
            )
            logger.info("=== GRAPH: node_home_remedies DONE ===")

        else:
            # ── NODE D: Emergency & Physician Routing (Edge Beta) ──────────
            logger.info("=== GRAPH: node_doctor_route START [Edge Beta] ===")
            final_response = await node_doctor_route(
                symptom_payload=symptom_payload,
                severity_score=severity_score,
                emergency_flag=emergency_flag,
                ctx=ctx,
            )
            logger.info("=== GRAPH: node_doctor_route DONE ===")

        # Store final response in session state
        ctx.session.state["final_response"] = final_response
        ctx.session.state["severity_score"] = severity_score
        ctx.session.state["edge_taken"] = edge

        # Yield the final response as an ADK Event
        from google.adk.events import Event
        from google.genai import types as genai_types

        yield Event(
            author=self.name,
            content=genai_types.Content(
                role="model",
                parts=[genai_types.Part(text=final_response)],
            ),
        )
