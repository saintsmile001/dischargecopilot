"""
Patient Translator Agent
=========================
Receives the reconciled medication list + flags from the Safety Agent (via Orchestrator)
and transforms clinical language into plain English the patient can understand.
Produces: patient instructions, plain-English medication guide, warning callouts, follow-up steps.

Exposed as an A2A-compliant FastAPI server on port 8003.
"""

import os
import sys
import logging
from openai import OpenAI
from fastapi import FastAPI, HTTPException, Header
from fastapi.responses import JSONResponse

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from shared.schemas import (
    TranslatorAgentRequest, TranslatorAgentResponse,
    AgentStatus, ErrorCode, MedRisk,
)
from shared.fhir_utils import fetch_patient_bundle, parse_patient_summary

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("TranslatorAgent")

app = FastAPI(title="Patient Translator Agent")
client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
MODEL_NAME = os.environ.get("LLM_MODEL", "gpt-4.1-mini")
AGENT_API_KEY = os.environ.get("AGENT_API_KEY", "changeme-secret")
AGENT_PUBLIC_URL = os.environ.get("TRANSLATOR_AGENT_PUBLIC_URL", "http://localhost:8003")

AGENT_CARD = {
    "name": "Patient Translator Agent",
    "description": (
        "Converts clinical discharge information into clear, plain-English instructions "
        "that patients can understand. Explains each medication simply, highlights "
        "important warnings in plain language, and outlines follow-up steps."
    ),
    "version": "1.0.0",
    "url": AGENT_PUBLIC_URL,
    "requiresFhirContext": True,
    "requiresApiKey": True,
    "skills": [
        {
            "id": "translate_discharge",
            "name": "Translate Discharge Instructions",
            "description": (
                "Takes the reconciled medication list and safety flags and produces: "
                "(1) plain-English patient instructions, (2) a medication guide written "
                "at a 6th-grade reading level, (3) clear warnings about flagged issues, "
                "(4) follow-up appointment guidance."
            ),
            "inputModes": ["application/json"],
            "outputModes": ["application/json"],
        }
    ],
}

TRANSLATOR_SYSTEM_PROMPT = """You are a patient education specialist. Your job is to take clinical discharge information and rewrite it so any patient can understand it — regardless of their medical background.

Rules:
- Write at a 6th-grade reading level. Short sentences. Simple words.
- NEVER use clinical jargon without immediately explaining it.
- Be warm, reassuring, and clear.
- For medications: explain what it does, how to take it, and what to watch for — in plain English.
- For warnings (from the safety flags): explain WHY it matters in simple terms without causing panic.
- Do NOT make any diagnostic claims or substitute for physician instructions.
- End every section with: "Your doctor or pharmacist can answer any questions."

Format your response EXACTLY as follows (use these exact section headers):

## YOUR DISCHARGE INSTRUCTIONS

[2-3 sentences: what happened and why you're going home]

## YOUR MEDICATIONS

[For each medication, write:
**[Drug name]** — [one sentence: what it's for]
Take: [simple dosing instructions]
Watch for: [1-2 side effects in plain English]
]

## IMPORTANT WARNINGS

[Plain-English version of any HIGH or MEDIUM risk flags. If none, write "No major concerns identified — take your medications as prescribed."]

## FOLLOW-UP STEPS

[Numbered list: specific, actionable steps the patient must take]

## WHEN TO CALL 999 / GO TO A&E

[3-4 specific emergency warning signs relevant to their conditions]"""


async def translate_discharge(
    patient_summary: str,
    reconciled_medications: list,
    medication_flags: list,
    clinical_notes: str,
) -> str:
    """Call the LLM to produce patient-friendly discharge instructions."""

    flags_text = ""
    if medication_flags:
        high_medium = [f for f in medication_flags if f.risk_level in (MedRisk.HIGH, MedRisk.MEDIUM)]
        if high_medium:
            flags_text = "\n\nMEDICATION SAFETY FLAGS (for translation into patient warnings):\n"
            for f in high_medium:
                flags_text += f"- [{f.risk_level.value}] {f.medication_name}: {f.description}\n"

    prompt = f"""
{patient_summary}

RECONCILED DISCHARGE MEDICATIONS (safe, verified list):
{chr(10).join(f"- {m}" for m in reconciled_medications) or "No medications listed."}
{flags_text}

CLINICAL NOTES:
{clinical_notes or "No additional notes."}

Produce full patient-friendly discharge instructions following the required format.
"""
    response = client.chat.completions.create(
        model=MODEL_NAME,
        messages=[
            {
                "role": "system",
                "content": TRANSLATOR_SYSTEM_PROMPT,
            },
            {
                "role": "user",
                "content": prompt,
            },
        ],
        max_tokens=2000,
        temperature=0.2,
    )

    return response.choices[0].message.content

# ── Endpoints ─────────────────────────────────────────────────────────────────

@app.get("/.well-known/agent.json")
async def agent_card():
    return JSONResponse(AGENT_CARD)


@app.get("/health")
async def health():
    return {"status": "ok", "agent": "PatientTranslatorAgent"}


@app.post("/invoke", response_model=TranslatorAgentResponse)
async def invoke(req: TranslatorAgentRequest, x_api_key: str = Header(default=None)):
    if x_api_key != AGENT_API_KEY:
        raise HTTPException(status_code=401, detail="Invalid API key")

    logger.info(f"[{req.request_id}] Translation requested for patient {req.fhir_context.patient_id}")

    # Fetch patient context for the LLM
    try:
        bundle = await fetch_patient_bundle(
            req.fhir_context.fhir_base_url,
            req.fhir_context.patient_id,
            req.fhir_context.fhir_token,
        )
        patient_summary = parse_patient_summary(bundle)
    except Exception as e:
        logger.warning(f"[{req.request_id}] FHIR fetch failed, continuing with partial context: {e}")
        patient_summary = "Patient demographics unavailable."

    try:
        full_output = await translate_discharge(
            patient_summary=patient_summary,
            reconciled_medications=req.reconciled_medications,
            medication_flags=req.medication_flags,
            clinical_notes=req.fhir_context.clinical_notes,
        )
    except Exception as e:
        return TranslatorAgentResponse(
            request_id=req.request_id,
            status=AgentStatus.ERROR,
            error_code=ErrorCode.LLM_ERROR,
            error_message=f"Translation LLM failed: {str(e)}",
        )

    # Parse sections from the output
    def extract_section(text: str, header: str, next_header: str = None) -> str:
        start = text.find(f"## {header}")
        if start == -1:
            return ""
        start = text.find("\n", start) + 1
        if next_header:
            end = text.find(f"## {next_header}")
            return text[start:end].strip() if end != -1 else text[start:].strip()
        return text[start:].strip()

    patient_instructions = extract_section(full_output, "YOUR DISCHARGE INSTRUCTIONS", "YOUR MEDICATIONS")
    meds_plain = extract_section(full_output, "YOUR MEDICATIONS", "IMPORTANT WARNINGS")
    warnings_plain = extract_section(full_output, "IMPORTANT WARNINGS", "FOLLOW-UP STEPS")
    follow_up = extract_section(full_output, "FOLLOW-UP STEPS", "WHEN TO CALL")

    logger.info(f"[{req.request_id}] Translation complete.")

    return TranslatorAgentResponse(
        request_id=req.request_id,
        status=AgentStatus.SUCCESS,
        patient_instructions=patient_instructions,
        medication_plain_english=meds_plain,
        warning_plain_english=warnings_plain,
        follow_up_guidance=follow_up,
    )


if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("TRANSLATOR_PORT", 8003))
    uvicorn.run("agent:app", host="0.0.0.0", port=port, reload=True)
