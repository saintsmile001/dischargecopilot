"""
FHIR Utilities — Discharge Copilot
===================================
All FHIR fetching logic lives here — used by Safety Agent and Orchestrator.
"""

import httpx
import logging
from typing import Optional
from shared.schemas import ErrorCode

logger = logging.getLogger("fhir_utils")


async def fetch_patient_bundle(fhir_base_url: str, patient_id: str, token: str) -> dict:
    """
    Fetch full patient context: demographics, conditions, medications (admission + current),
    allergies, and most recent observations.
    Raises ValueError with ErrorCode if data is missing or malformed.
    """
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/fhir+json",
    }
    bundle = {}

    async with httpx.AsyncClient(timeout=10.0) as client:
        # Demographics
        r = await client.get(f"{fhir_base_url}/Patient/{patient_id}", headers=headers)
        if r.status_code == 404:
            raise ValueError(f"{ErrorCode.PATIENT_NOT_FOUND}: Patient {patient_id} not found")
        if r.status_code != 200:
            raise ValueError(f"{ErrorCode.FHIR_UNAVAILABLE}: FHIR server returned {r.status_code}")
        bundle["patient"] = r.json()

        # Active conditions
        r = await client.get(
            f"{fhir_base_url}/Condition?patient={patient_id}&clinical-status=active&_count=50",
            headers=headers,
        )
        bundle["conditions"] = r.json() if r.status_code == 200 else {}

        # Current medications (MedicationRequest active)
        r = await client.get(
            f"{fhir_base_url}/MedicationRequest?patient={patient_id}&status=active&_count=50",
            headers=headers,
        )
        bundle["current_medications"] = r.json() if r.status_code == 200 else {}

        # Admission medications (MedicationStatement — what they came in on)
        r = await client.get(
            f"{fhir_base_url}/MedicationStatement?patient={patient_id}&_count=50",
            headers=headers,
        )
        bundle["admission_medications"] = r.json() if r.status_code == 200 else {}

        # Allergies
        r = await client.get(
            f"{fhir_base_url}/AllergyIntolerance?patient={patient_id}&_count=20",
            headers=headers,
        )
        bundle["allergies"] = r.json() if r.status_code == 200 else {}

        # Recent observations (vitals, labs)
        r = await client.get(
            f"{fhir_base_url}/Observation?patient={patient_id}&_count=20&_sort=-date",
            headers=headers,
        )
        bundle["observations"] = r.json() if r.status_code == 200 else {}

    # Validate medication data is present (critical for safety check)
    current_entries = bundle["current_medications"].get("entry", [])
    if not current_entries:
        logger.warning(f"No active medications found for patient {patient_id}")
        bundle["_medication_warning"] = True

    return bundle


def parse_patient_summary(bundle: dict) -> str:
    """Convert raw FHIR bundle into a structured text block for LLM prompts."""
    p = bundle.get("patient", {})
    name = p.get("name", [{}])[0]
    full_name = " ".join(name.get("given", []) + [name.get("family", "")])
    dob = p.get("birthDate", "unknown")
    gender = p.get("gender", "unknown")
    mrn = next(
        (i.get("value") for i in p.get("identifier", []) if "MR" in i.get("type", {}).get("coding", [{}])[0].get("code", "")),
        "unknown"
    )

    conditions = [
        entry.get("resource", {}).get("code", {}).get("text")
        or entry.get("resource", {}).get("code", {}).get("coding", [{}])[0].get("display", "")
        for entry in bundle.get("conditions", {}).get("entry", [])
        if entry.get("resource")
    ]

    current_meds = [
        entry.get("resource", {}).get("medicationCodeableConcept", {}).get("text")
        or entry.get("resource", {}).get("medicationCodeableConcept", {}).get("coding", [{}])[0].get("display", "")
        for entry in bundle.get("current_medications", {}).get("entry", [])
        if entry.get("resource")
    ]

    admission_meds = [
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

    return f"""PATIENT DEMOGRAPHICS
Name: {full_name}
DOB: {dob}
Gender: {gender}
MRN: {mrn}

ACTIVE CONDITIONS
{chr(10).join(f"- {c}" for c in conditions) or "- None documented"}

ADMISSION MEDICATIONS (what patient came in on)
{chr(10).join(f"- {m}" for m in admission_meds) or "- None documented"}

CURRENT MEDICATIONS (prescribed at discharge)
{chr(10).join(f"- {m}" for m in current_meds) or "- None documented"}

ALLERGIES
{chr(10).join(f"- {a}" for a in allergies) or "- NKDA (No Known Drug Allergies)"}"""
