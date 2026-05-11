"""
Safety & Reconciliation Agent (v2)
====================================
Hybrid pharmacist model — two distinct layers:

Layer 1 (DETERMINISTIC): Hardcoded drug interaction rules fire first.
  - Known interactions detected with certainty.
  - No LLM hallucination risk here.
  - Detection method tagged as "rule_based".

Layer 2 (LLM NARRATIVE): LLM generates:
  - Plain-English reconciliation summary for the physician.
  - LLM-inferred flags for issues outside the rule database (tagged "llm_inferred", confidence MEDIUM).
  - Reconciled discharge medication list.


Port: 8002
"""

import os
import sys
import json
import logging
from openai import OpenAI
from fastapi import FastAPI, HTTPException, Header
from fastapi.responses import JSONResponse

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from shared.schemas import (
    SafetyAgentRequest, SafetyAgentResponse,
    AgentStatus, ErrorCode, MedicationFlag, MedRisk, DetectionMethod,
)
from shared.fhir_utils import fetch_patient_bundle, parse_patient_summary
from shared.drug_rules import run_rule_based_checks, count_flags_by_risk

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("SafetyAgent")

app = FastAPI(title="Safety & Reconciliation Agent")
client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
MODEL_NAME = os.environ.get("LLM_MODEL", "gpt-4.1-mini")
AGENT_API_KEY = os.environ.get("AGENT_API_KEY", "changeme-secret")
AGENT_PUBLIC_URL = os.environ.get("SAFETY_AGENT_PUBLIC_URL", "http://localhost:8002")

AGENT_CARD = {
    "name": "Safety & Reconciliation Agent",
    "description": (
        "Hybrid medication safety checker. Uses a deterministic rule engine to detect "
        "known drug interactions, duplicates, and allergy conflicts — then uses AI to "
        "generate narrative explanation and catch issues outside the rule database. "
        "All flags are tagged with detection method and confidence level."
    ),
    "version": "2.0.0",
    "url": AGENT_PUBLIC_URL,
    "requiresFhirContext": True,
    "requiresApiKey": True,
    "skills": [
        {
            "id": "reconcile_medications",
            "name": "Medication Reconciliation",
            "description": (
                "Compares admission vs discharge medications using a rule engine + AI narrative. "
                "Returns typed flags with risk levels, detection method, and confidence scores."
            ),
        }
    ],
}

# LLM is used ONLY for: reconciled list, narrative summary, and catching things rules miss.
# It does NOT replace the rule engine for known interactions.
LLM_RECONCILIATION_PROMPT = """You are supporting a clinical pharmacist reviewing a hospital discharge medication list.

A deterministic rule engine has already checked for known drug interactions, duplicates, and allergy conflicts.
Your role is to:
1. Review the full medication list and produce a clean reconciled discharge list.
2. Write a brief narrative reconciliation summary for the discharging physician (3-5 sentences).
3. Identify any additional issues the rule engine may have missed — but ONLY flag these as MEDIUM or LOW confidence, and tag them clearly as "requires clinician verification".

CRITICAL CONSTRAINTS:
- Do NOT re-flag issues already detected by the rule engine (listed below).
- Do NOT claim definitive clinical conclusions. Use language like "potential", "may warrant review", "consider discussing with prescriber".
- If medication data is sparse, say so — do not fabricate drug names or interactions.
- Output ONLY valid JSON, no markdown, no preamble.

Already detected by rule engine (do not repeat):
{rule_flags_summary}

Output this exact JSON:
{{
  "reconciled_medications": ["Drug A dose frequency", "Drug B dose frequency"],
  "reconciliation_summary": "Physician-facing narrative...",
  "additional_flags": [
    {{
      "medication_name": "Drug name",
      "flag_type": "INTERACTION|OMISSION|DOSE_CHANGE",
      "risk_level": "MEDIUM|LOW",
      "description": "Potential issue — requires clinician verification",
      "recommendation": "Consider discussing with prescriber",
      "detection_method": "llm_inferred",
      "confidence": "MEDIUM"
    }}
  ],
  "data_quality": "COMPLETE|PARTIAL|INSUFFICIENT"
}}"""


def _extract_med_names(medications: list) -> list:
    """Pull just drug names from FHIR medication strings."""
    return [m.split()[0] if m else m for m in medications if m]


def _parse_fhir_meds(bundle: dict) -> tuple:
    """Return (current_meds, admission_meds, allergies) as string lists."""
    current = [
        entry.get("resource", {}).get("medicationCodeableConcept", {}).get("text")
        or entry.get("resource", {}).get("medicationCodeableConcept", {}).get("coding", [{}])[0].get("display", "")
        for entry in bundle.get("current_medications", {}).get("entry", [])
        if entry.get("resource")
    ]
    admission = [
        entry.get("resource", {}).get("medicationCodeableConcept", {}).get("text")
        or entry.get("resource", {}).get("medicationCodeableConcept", {}).get("coding", [{}])[0].get("display", "")
        for entry in bundle.get("admission_medications", {}).get("entry", [])
        if entry.get("resource")
    ]
    allergies = [
        entry.get("resource", {}).get("code", {}).get("text")
        or entry.get("resource", {}).get("substance", {}).get("text", "")
        for entry in bundle.get("allergies", {}).get("entry", [])
        if entry.get("resource")
    ]
    return (
        [m for m in current if m],
        [m for m in admission if m],
        [a for a in allergies if a],
    )


@app.get("/.well-known/agent.json")
async def agent_card():
    return JSONResponse(AGENT_CARD)


@app.get("/health")
async def health():
    return {"status": "ok", "agent": "SafetyReconciliationAgent", "version": "2.0.0"}


@app.post("/invoke", response_model=SafetyAgentResponse)
async def invoke(req: SafetyAgentRequest, x_api_key: str = Header(default=None)):
    if x_api_key != AGENT_API_KEY:
        raise HTTPException(status_code=401, detail="Invalid API key")

    logger.info(f"[{req.request_id}] Safety reconciliation for patient {req.fhir_context.patient_id}")

    # ── 1. Fetch FHIR ─────────────────────────────────────────────────────────
    try:
        bundle = await fetch_patient_bundle(
            req.fhir_context.fhir_base_url,
            req.fhir_context.patient_id,
            req.fhir_context.fhir_token,
        )
    except ValueError as e:
        err = str(e)
        for code in ErrorCode:
            if code.value in err:
                return SafetyAgentResponse(request_id=req.request_id, status=AgentStatus.ERROR,
                                           error_code=code, error_message=err)
        return SafetyAgentResponse(request_id=req.request_id, status=AgentStatus.ERROR,
                                   error_code=ErrorCode.FHIR_UNAVAILABLE, error_message=err)
    except Exception as e:
        return SafetyAgentResponse(request_id=req.request_id, status=AgentStatus.ERROR,
                                   error_code=ErrorCode.FHIR_UNAVAILABLE, error_message=str(e))

    # ── 2. Extract med lists ───────────────────────────────────────────────────
    current_meds, admission_meds, allergies = _parse_fhir_meds(bundle)

    if not current_meds:
        return SafetyAgentResponse(
            request_id=req.request_id,
            status=AgentStatus.DATA_INCOMPLETE,
            error_code=ErrorCode.MEDICATION_DATA_MISSING,
            error_message=(
                "No active medications found in FHIR for this patient. "
                "Verify medication list in EHR before proceeding with discharge."
            ),
        )

    # ── 3. LAYER 1: Rule-based checks (deterministic) ─────────────────────────
    logger.info(f"[{req.request_id}] Running rule-based interaction checks on {len(current_meds)} meds")
    rule_flags_raw = run_rule_based_checks(current_meds, allergies)
    rule_flags = [
        MedicationFlag(
            medication_name=f["medication_name"],
            flag_type=f["flag_type"],
            risk_level=MedRisk(f["risk_level"]),
            description=f["description"],
            recommendation=f["recommendation"],
            detection_method=DetectionMethod.RULE_BASED,
            confidence="HIGH",
        )
        for f in rule_flags_raw
    ]
    logger.info(f"[{req.request_id}] Rule engine found {len(rule_flags)} flags")

    # ── 4. LAYER 2: LLM narrative + additional flags ──────────────────────────
    patient_summary = parse_patient_summary(bundle)
    rule_flags_summary = "\n".join(
        f"- [{f.flag_type}] {f.medication_name}: {f.description}" for f in rule_flags
    ) or "None"

    prompt = f"""
{patient_summary}

ADMISSION MEDICATIONS:
{chr(10).join(f"- {m}" for m in admission_meds) or "- None documented"}

CURRENT (DISCHARGE) MEDICATIONS:
{chr(10).join(f"- {m}" for m in current_meds)}

CLINICAL NOTES:
{req.fhir_context.clinical_notes or "None provided."}
"""

    system = LLM_RECONCILIATION_PROMPT.format(rule_flags_summary=rule_flags_summary)

    try:
        response = client.chat.completions.create(
            model=MODEL_NAME,
            messages=[
                {
                    "role": "system",
                    "content": system,
                },
                {
                    "role": "user",
                    "content": prompt,
                },
            ],
            max_tokens=1800,
            temperature=0.2,
        )

        raw = response.choices[0].message.content.strip()

        # Remove markdown code fences if model returns them.
        if raw.startswith("```"):
            raw = raw.split("```")[1]

            if raw.startswith("json"):
                raw = raw[4:]

        raw = raw.strip()

        llm_result = json.loads(raw)

    except Exception as e:
        logger.error(f"[{req.request_id}] LLM call failed: {e}")

    # Fall back gracefully — deterministic rule engine still works
        return SafetyAgentResponse(
            request_id=req.request_id,
            status=AgentStatus.PARTIAL,
            flags=rule_flags,
            reconciled_medications=current_meds,
        reconciliation_summary="LLM narrative unavailable — rule-based flags returned.",
            rule_based_flag_count=len(rule_flags),
            llm_flag_count=0,
        )

    # ── 5. Parse LLM additional flags ─────────────────────────────────────────
    llm_flags = []
    for f in llm_result.get("additional_flags", []):
        try:
            llm_flags.append(MedicationFlag(
                medication_name=f.get("medication_name", "Unknown"),
                flag_type=f.get("flag_type", "UNKNOWN"),
                risk_level=MedRisk(f.get("risk_level", "LOW")),
                description=f.get("description", ""),
                recommendation=f.get("recommendation", ""),
                detection_method=DetectionMethod.LLM_INFERRED,
                confidence=f.get("confidence", "MEDIUM"),
            ))
        except Exception:
            pass

    all_flags = rule_flags + llm_flags
    # Sort: HIGH first, then MEDIUM, then LOW
    risk_order = {"HIGH": 0, "MEDIUM": 1, "LOW": 2, "NONE": 3}
    all_flags.sort(key=lambda f: risk_order.get(f.risk_level.value, 9))

    data_quality = llm_result.get("data_quality", "COMPLETE")
    status = AgentStatus.PARTIAL if data_quality != "COMPLETE" else AgentStatus.SUCCESS

    logger.info(f"[{req.request_id}] Complete. {len(rule_flags)} rule flags + {len(llm_flags)} LLM flags. Status: {status}")

    return SafetyAgentResponse(
        request_id=req.request_id,
        status=status,
        reconciled_medications=llm_result.get("reconciled_medications", current_meds),
        flags=all_flags,
        reconciliation_summary=llm_result.get("reconciliation_summary", ""),
        rule_based_flag_count=len(rule_flags),
        llm_flag_count=len(llm_flags),
    )


if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("SAFETY_PORT", 8002))
    uvicorn.run("agent:app", host="0.0.0.0", port=port, reload=True)
