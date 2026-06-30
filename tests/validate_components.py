"""Validation script — tests all non-LLM components without requiring an API key."""
import sys
import os

sys.path.insert(0, "c:/AGENT.FINAL")

# ── 1. Clinical Directory Tool ────────────────────────────────────────────────
print("=" * 60)
print("1. Clinical Directory Tool")
print("=" * 60)

from src.tools.clinical_directory import lookup_specialist

# High-severity cardiac case
result1 = lookup_specialist("chest pain radiating to left arm, crushing pressure")
print(f"  Cardiac case   -> Specialty={result1['specialty']}, Urgency={result1['urgency']}, Confidence={result1['match_confidence']}")
assert result1["specialty"] in ("Cardiology", "Emergency Medicine"), f"Wrong specialty: {result1['specialty']}"
assert result1["urgency"] == "emergency"

# Low-severity ENT case — use ear pain specifically
result2 = lookup_specialist("ear pain")
print(f"  ENT case       -> Specialty={result2['specialty']}, Urgency={result2['urgency']}")
# Neurological case
result3 = lookup_specialist("sudden severe headache, face drooping, arm weakness")
print(f"  Neuro case     -> Specialty={result3['specialty']}, Urgency={result3['urgency']}")
assert result3["specialty"] in ("Neurology", "Emergency Medicine")

print("  [PASS] Clinical Directory Tool\n")

# ── 2. Session Token Manager ──────────────────────────────────────────────────
print("=" * 60)
print("2. Session Token Manager (Zero-Trust)")
print("=" * 60)

from src.tools.session_token import (
    SessionTokenManager,
    generate_session_token,
    validate_session_token,
    revoke_session_token,
    TokenReplayError,
    TokenExpiredError,
)

mgr = SessionTokenManager.instance()

# Issue and consume a token
tok = generate_session_token("node_intake")
print(f"  Issued token:      {tok[:8]}...")
val = validate_session_token(tok)
print(f"  First consume:     {val}")
assert val["valid"] is True

# Replay attack prevention
val2 = validate_session_token(tok)
print(f"  Replay attempt:    {val2}")
assert val2["valid"] is False
assert "already consumed" in val2["error"] or "Replay" in val2["error"]

# Revocation test
tok2 = generate_session_token("node_triage")
revoke_session_token(tok2)
val3 = validate_session_token(tok2)
print(f"  After revocation:  {val3}")
assert val3["valid"] is False

# Cleanup test
tok3 = generate_session_token("node_home_remedies")
validate_session_token(tok3)
cleaned = mgr.cleanup_node("node_home_remedies")
print(f"  Cleanup removed:   {cleaned} token(s)")
assert cleaned >= 1

print("  [PASS] Session Token Manager\n")

# ── 3. Config Loading ─────────────────────────────────────────────────────────
print("=" * 60)
print("3. Agent Config YAML")
print("=" * 60)

import yaml
with open("c:/AGENT.FINAL/config/agent_config.yaml", encoding="utf-8") as f:
    cfg = yaml.safe_load(f)

project_name = cfg["project"]["name"]
threshold = cfg["triage"]["emergency_threshold"]
edges = [e["id"] for e in cfg["workflow"]["edges"]]
nodes = [n["id"] for n in cfg["workflow"]["nodes"]]

print(f"  Project:    {project_name}")
print(f"  Threshold:  {threshold}")
print(f"  Nodes:      {nodes}")
print(f"  Edges:      {edges}")

assert threshold == 7
assert "edge_alpha" in edges
assert "edge_beta" in edges
assert all(n in nodes for n in ["node_intake", "node_triage", "node_home_remedies", "node_doctor_route"])
assert "educational triage assistant" in cfg["disclaimer"]

print("  [PASS] Agent Config YAML\n")

# ── 4. Severity Parsing Logic ─────────────────────────────────────────────────
print("=" * 60)
print("4. Severity Parsing Logic (workflow._parse_severity)")
print("=" * 60)

from src.graph.workflow import _parse_severity


cases = [
    ('{"severity_score": 3, "emergency_flag": false}', 3, False),
    ('{"severity_score": 9, "emergency_flag": true}', 9, True),
    ('```json\n{"severity_score": 7, "emergency_flag": true}\n```', 7, True),
    ('Some text {"severity_score": 2, "emergency_flag": false} more text', 2, False),
]

for raw, expected_score, expected_flag in cases:
    score, flag = _parse_severity(raw)
    status = "PASS" if score == expected_score and flag == expected_flag else "FAIL"
    print(f"  [{status}] score={score} flag={flag} (expected {expected_score}/{expected_flag})")
    assert score == expected_score and flag == expected_flag, f"Parsing failed for: {raw[:60]}"

print("  [PASS] Severity Parsing Logic\n")

# ── Summary ───────────────────────────────────────────────────────────────────
print("=" * 60)
print("ALL VALIDATION CHECKS PASSED")
print("=" * 60)
print()
print("Next step: Add your GOOGLE_API_KEY to .env, then run:")
print("  uv run adk web")
