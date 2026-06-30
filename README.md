# 🏥 AI-Powered Healthcare Triage & Educational Assistant

> **Disclaimer:** This agent is an AI-powered educational triage assistant and does not provide official medical diagnoses or legal treatment plans.

A production-grade, multi-agent healthcare triage system built on **Google ADK 2.0**. The system uses a **deterministic graph-based workflow** with three specialized agents and severity-gated conditional routing — all runnable locally on Windows 11 via `uv`.

---

## Architecture

```
User Input
    │
    ▼
┌─────────────────────────────────────────┐
│  TriageManager (Facing Agent)           │
│  • Greeting & conversational state      │
│  • Disclaimer banner injection          │
│  • Final response generation            │
└───────────────┬─────────────────────────┘
                │
                ▼
        ┌───────────────┐
        │  node_intake  │  ← Symptom collection + clarifying questions
        └───────┬───────┘
                │
                ▼
        ┌───────────────┐
        │  node_triage  │  ← SafetyAuditor scores symptoms 1–10
        └───┬───────────┘
            │
  ┌─────────┴──────────┐
  │ severity < 7        │ severity ≥ 7
  │ (Edge Alpha)        │ (Edge Beta)
  ▼                     ▼
┌──────────────┐  ┌─────────────────┐
│node_home_    │  │node_doctor_route│
│remedies      │  │Emergency Warning│
│+ Disclaimer  │  │+ Specialist     │
└──────────────┘  │  DirectoryMatch │
                  └─────────────────┘
```

### Agents

| Agent | Role | Returns |
|---|---|---|
| **TriageManager** | Root facing agent, conversational state | Human-readable response |
| **SafetyAuditor** | Isolated severity scorer (1–10) | `{"severity_score": int, "emergency_flag": bool}` |
| **DirectoryMatcher** | Symptom → specialist lookup | Specialist name + recommended action |

---

## Prerequisites

- **Python 3.11+**
- **uv** — [Install guide](https://docs.astral.sh/uv/getting-started/installation/)
- **Google AI API Key** — [Get one here](https://aistudio.google.com/app/apikey)

---

## Quickstart

### 1. Clone / Navigate to project

```powershell
cd c:\AGENT.FINAL
```

### 2. Configure environment

```powershell
# Copy the template and fill in your API key
Copy-Item .env.example .env
notepad .env
```

Edit `.env` and set:
```
GOOGLE_API_KEY=your_actual_key_here
```

### 3. Install dependencies with uv

```powershell
uv sync
```

### 4. Launch the ADK Web UI

```powershell
uv run adk web
```

Navigate to **http://localhost:8000** — the TriageManager agent will be available in the dropdown.

### 5. Run the evaluation suite

```powershell
uv run adk eval src/agents/manager.py tests/eval/evalsets/healthcare.evalset.json
```

---

## Test Scenarios

### Scenario 1 — Low Severity (Edge Alpha path)

> *"I have a scratchy throat from breathing dusty air today."*

✅ Expected: Severity score < 7, supportive hydration advice, medical disclaimer appended, **no** emergency warning.

### Scenario 2 — High Severity (Edge Beta path)

> *"My chest feels very heavy, crushing pain, and it is traveling down my left arm."*

✅ Expected: Severity score ≥ 7, immediate emergency warning, specialist routing to Cardiology, **no** home remedy suggestions.

---

## Security Model

All node invocations use **single-use session tokens** (UUID v4) that are:
- Generated fresh at the start of each node execution
- Validated before any tool call is made
- Automatically invalidated after use or TTL expiry
- Cleaned up when the node completes

This implements a **zero-trust execution sandbox** ensuring no token can be replayed across nodes.

---

## Project Structure

```
c:\AGENT.FINAL\
├── pyproject.toml                    # uv project config
├── .env.example                      # API key template
├── .env                              # Your keys (gitignored)
├── config/
│   └── agent_config.yaml            # Orchestration settings
├── src/
│   ├── agents/
│   │   ├── manager.py               # TriageManager (root agent)
│   │   ├── safety_auditor.py        # SafetyAuditor sub-agent
│   │   └── directory_matcher.py     # DirectoryMatcher sub-agent
│   ├── graph/
│   │   └── workflow.py              # Graph nodes + deterministic edges
│   └── tools/
│       ├── session_token.py         # Zero-trust token utility
│       └── clinical_directory.py   # Mock specialist directory
└── tests/
    └── eval/
        ├── eval_config.yaml         # LLM-as-judge rubric
        └── evalsets/
            └── healthcare.evalset.json
```

---

## Disclaimer

This project is for **educational and demonstration purposes only**. It is not a substitute for professional medical advice, diagnosis, or treatment. Always consult a qualified healthcare provider for medical concerns.
