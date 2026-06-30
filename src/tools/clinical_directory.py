"""
src/tools/clinical_directory.py
──────────────────────────────────────────────────────────────────────────────
Mock Clinical Directory Lookup Tool
──────────────────────────────────────────────────────────────────────────────
Provides the DirectoryMatcher sub-agent with a local, deterministic
symptom-to-specialist mapping. In production this would query a real
clinical provider database; here we use a curated in-memory directory.

The `lookup_specialist` function is registered as an ADK FunctionTool
and is the sole tool available to the DirectoryMatcher agent.
──────────────────────────────────────────────────────────────────────────────
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

logger = logging.getLogger(__name__)

# ── Specialist record ─────────────────────────────────────────────────────────

@dataclass(frozen=True)
class SpecialistRecord:
    """A single entry in the clinical directory."""
    specialty: str
    full_name: str
    description: str
    urgency: str           # "emergency" | "urgent" | "routine"
    typical_conditions: list[str]
    recommended_action: str


# ── Clinical directory ─────────────────────────────────────────────────────────
# Each entry maps a canonical specialty to its record.
# The keyword list drives symptom matching (case-insensitive, partial).

_DIRECTORY: dict[str, SpecialistRecord] = {
    "cardiology": SpecialistRecord(
        specialty="Cardiology",
        full_name="Cardiologist (Heart Specialist)",
        description=(
            "Specialises in diagnosing and treating diseases of the cardiovascular "
            "system, including heart attacks, arrhythmias, and heart failure."
        ),
        urgency="emergency",
        typical_conditions=[
            "chest pain", "chest tightness", "crushing chest pressure",
            "heart attack", "palpitations", "irregular heartbeat",
            "shortness of breath", "arm pain", "jaw pain", "left arm",
            "heart failure", "angina", "myocardial infarction",
        ],
        recommended_action=(
            "⚠️  Call 911 or go to the nearest Emergency Room immediately. "
            "Do NOT drive yourself. Chew an aspirin (325 mg) if not allergic "
            "and you have no contraindications, while waiting for help."
        ),
    ),
    "neurology": SpecialistRecord(
        specialty="Neurology",
        full_name="Neurologist (Brain & Nerve Specialist)",
        description=(
            "Specialises in disorders of the brain, spinal cord, nerves, and muscles, "
            "including stroke, epilepsy, migraine, and Parkinson's disease."
        ),
        urgency="emergency",
        typical_conditions=[
            "sudden severe headache", "worst headache of my life", "stroke",
            "face drooping", "arm weakness", "speech difficulty",
            "confusion", "sudden vision loss", "seizure", "numbness",
            "tingling", "dizziness", "loss of balance", "brain",
        ],
        recommended_action=(
            "⚠️  Call 911 immediately if you suspect a stroke — use the FAST "
            "(Face, Arms, Speech, Time) test. Time is critical for stroke treatment."
        ),
    ),
    "pulmonology": SpecialistRecord(
        specialty="Pulmonology",
        full_name="Pulmonologist (Lung & Respiratory Specialist)",
        description=(
            "Specialises in conditions affecting the lungs and respiratory system, "
            "including asthma, COPD, pneumonia, and pulmonary embolism."
        ),
        urgency="urgent",
        typical_conditions=[
            "difficulty breathing", "shortness of breath", "wheezing",
            "coughing blood", "haemoptysis", "asthma attack", "lung",
            "respiratory", "oxygen", "cough chronic", "pneumonia",
            "pulmonary", "bronchitis severe",
        ],
        recommended_action=(
            "Seek urgent medical care today. If breathing difficulty is severe "
            "or worsening rapidly, call 911 immediately."
        ),
    ),
    "gastroenterology": SpecialistRecord(
        specialty="Gastroenterology",
        full_name="Gastroenterologist (Digestive System Specialist)",
        description=(
            "Specialises in the digestive tract, liver, and related organs. "
            "Conditions include GI bleeding, IBD, liver disease, and pancreatitis."
        ),
        urgency="urgent",
        typical_conditions=[
            "severe abdominal pain", "stomach pain", "vomiting blood",
            "blood in stool", "black stool", "rectal bleeding", "jaundice",
            "liver", "hepatitis", "pancreatitis", "appendix", "bowel",
            "diarrhoea severe", "nausea persistent",
        ],
        recommended_action=(
            "Seek urgent or emergency care. Vomiting blood or bloody stools "
            "require immediate ER evaluation."
        ),
    ),
    "emergency_medicine": SpecialistRecord(
        specialty="Emergency Medicine",
        full_name="Emergency Medicine Physician (ER Doctor)",
        description=(
            "Specialises in the immediate decision making and acute management "
            "of patients who present with critical or life-threatening conditions."
        ),
        urgency="emergency",
        typical_conditions=[
            "severe bleeding", "unconscious", "unresponsive", "anaphylaxis",
            "allergic reaction severe", "trauma", "broken bone", "overdose",
            "poisoning", "burn", "high fever", "sepsis", "shock",
            "multiple symptoms", "not sure",
        ],
        recommended_action=(
            "⚠️  Call 911 or go to the nearest Emergency Room immediately."
        ),
    ),
    "otolaryngology": SpecialistRecord(
        specialty="Otolaryngology",
        full_name="Otolaryngologist / ENT (Ear, Nose & Throat Specialist)",
        description=(
            "Specialises in conditions of the ear, nose, throat, and related "
            "structures of the head and neck."
        ),
        urgency="routine",
        typical_conditions=[
            "ear pain", "ear infection", "hearing loss", "ringing ear",
            "tinnitus", "sore throat persistent", "throat pain severe",
            "swallowing difficulty", "hoarseness", "nosebleed", "sinusitis",
            "nasal congestion chronic", "lymph node swelling",
        ],
        recommended_action=(
            "Schedule an appointment with an ENT specialist. If symptoms are "
            "severe or rapidly worsening, visit an urgent care clinic."
        ),
    ),
    "orthopedics": SpecialistRecord(
        specialty="Orthopedics",
        full_name="Orthopaedic Surgeon (Bone & Joint Specialist)",
        description=(
            "Specialises in the musculoskeletal system including bones, joints, "
            "ligaments, tendons, and muscles."
        ),
        urgency="urgent",
        typical_conditions=[
            "broken bone", "fracture", "joint pain severe", "knee pain",
            "back pain severe", "neck pain severe", "shoulder pain",
            "hip pain", "sprain", "dislocation", "sports injury",
            "muscle tear", "tendon",
        ],
        recommended_action=(
            "If a fracture or dislocation is suspected, go to urgent care or the ER. "
            "For chronic joint pain, schedule a routine orthopaedic appointment."
        ),
    ),
    "dermatology": SpecialistRecord(
        specialty="Dermatology",
        full_name="Dermatologist (Skin Specialist)",
        description=(
            "Specialises in conditions affecting the skin, hair, and nails."
        ),
        urgency="routine",
        typical_conditions=[
            "rash", "skin lesion", "mole change", "hives", "eczema",
            "psoriasis", "acne severe", "skin infection", "wound healing",
            "hair loss", "nail problem", "blistering",
        ],
        recommended_action=(
            "Schedule a routine dermatology appointment. If you notice a rapidly "
            "spreading rash, severe blistering, or signs of cellulitis (redness, "
            "warmth, swelling), seek urgent care."
        ),
    ),
    "urology": SpecialistRecord(
        specialty="Urology",
        full_name="Urologist (Urinary Tract Specialist)",
        description=(
            "Specialises in the urinary tract and male reproductive system. "
            "Conditions include kidney stones, UTIs, and prostate issues."
        ),
        urgency="urgent",
        typical_conditions=[
            "kidney stone", "severe flank pain", "blood in urine", "haematuria",
            "urinary tract infection", "UTI", "painful urination",
            "unable to urinate", "urinary retention", "prostate",
        ],
        recommended_action=(
            "Severe kidney stone pain or inability to urinate requires urgent care. "
            "Otherwise, schedule a urology appointment."
        ),
    ),
    "psychiatry": SpecialistRecord(
        specialty="Psychiatry",
        full_name="Psychiatrist (Mental Health Specialist)",
        description=(
            "Specialises in the diagnosis and treatment of mental health disorders "
            "including depression, anxiety, bipolar disorder, and schizophrenia."
        ),
        urgency="urgent",
        typical_conditions=[
            "suicidal thoughts", "self-harm", "hallucinations", "psychosis",
            "severe depression", "panic attack", "anxiety severe",
            "mental health crisis", "bipolar", "schizophrenia",
        ],
        recommended_action=(
            "⚠️  If you are having thoughts of suicide or harming yourself, "
            "call 988 (Suicide & Crisis Lifeline) or go to the nearest ER. "
            "Otherwise, contact a mental health professional urgently."
        ),
    ),
}

# ── Keyword-to-specialty index ────────────────────────────────────────────────
# Built once at import time for fast O(keywords) lookups.

_KEYWORD_INDEX: dict[str, str] = {}  # keyword → specialty key

for _specialty_key, _record in _DIRECTORY.items():
    for _condition in _record.typical_conditions:
        _KEYWORD_INDEX[_condition.lower()] = _specialty_key


def _score_specialty(symptom_text: str, specialty_key: str) -> int:
    """Return a match score for *specialty_key* against *symptom_text*."""
    text_lower = symptom_text.lower()
    record = _DIRECTORY[specialty_key]
    score = 0
    for condition in record.typical_conditions:
        # Partial token match: check if any word from the condition appears
        tokens = re.split(r"\W+", condition.lower())
        if any(tok and tok in text_lower for tok in tokens):
            score += 1
    return score


# ── Public tool function ───────────────────────────────────────────────────────

def lookup_specialist(symptoms: str) -> dict:
    """
    Look up appropriate medical specialist(s) based on the reported symptoms.

    This function is registered as the DirectoryMatcher agent's sole ADK tool.
    It uses a deterministic keyword-scoring approach — no LLM involved — to
    ensure reliable, reproducible specialist recommendations.

    Parameters
    ----------
    symptoms : str
        Free-text description of the patient's symptoms.

    Returns
    -------
    dict
        ``{
            "primary_specialist": str,
            "specialty": str,
            "urgency": str,           # "emergency" | "urgent" | "routine"
            "description": str,
            "recommended_action": str,
            "additional_specialists": list[str],  # secondary matches
            "match_confidence": str,  # "high" | "medium" | "low"
        }``
    """
    if not symptoms or not symptoms.strip():
        return {
            "primary_specialist": "Emergency Medicine Physician (ER Doctor)",
            "specialty": "Emergency Medicine",
            "urgency": "emergency",
            "description": _DIRECTORY["emergency_medicine"].description,
            "recommended_action": _DIRECTORY["emergency_medicine"].recommended_action,
            "additional_specialists": [],
            "match_confidence": "low",
        }

    # Score every specialty
    scores: dict[str, int] = {
        key: _score_specialty(symptoms, key)
        for key in _DIRECTORY
    }

    # Sort by score descending
    ranked = sorted(scores.items(), key=lambda x: x[1], reverse=True)
    best_key, best_score = ranked[0]

    # Collect secondary matches (score > 0 but not the top)
    secondary = [
        _DIRECTORY[key].specialty
        for key, score in ranked[1:]
        if score > 0
    ][:3]  # cap at 3

    if best_score == 0:
        # No keyword match — default to Emergency Medicine (safest fallback)
        best_key = "emergency_medicine"
        confidence = "low"
    elif best_score >= 3:
        confidence = "high"
    elif best_score >= 1:
        confidence = "medium"
    else:
        confidence = "low"

    record = _DIRECTORY[best_key]

    logger.info(
        "ClinicalDirectory match | symptoms=%r → specialty=%s urgency=%s confidence=%s",
        symptoms[:60], record.specialty, record.urgency, confidence,
    )

    return {
        "primary_specialist": record.full_name,
        "specialty": record.specialty,
        "urgency": record.urgency,
        "description": record.description,
        "recommended_action": record.recommended_action,
        "additional_specialists": secondary,
        "match_confidence": confidence,
    }
