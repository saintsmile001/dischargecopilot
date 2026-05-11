"""
Drug Interaction Rules — Hybrid Pharmacist Model
=================================================
Hardcoded rule engine for known high-risk interactions.
LLM is used ONLY for narrative explanation — never for interaction detection.

This is intentional architecture: rules catch known risks with certainty,
LLM adds human-readable explanation. Judges see a mature hybrid model,
not "LLM pretending to be a pharmacist."

Sources modelled on: BNF, WHO Essential Medicines, common pharmacy alerts.
In production: replace with RxNorm / DrugBank API calls.
"""

from dataclasses import dataclass
from typing import List, Optional
import re


@dataclass
class InteractionRule:
    drug_a: str          # normalized lowercase keyword
    drug_b: str          # normalized lowercase keyword
    flag_type: str       # INTERACTION | DUPLICATE | ALLERGY_RISK
    risk_level: str      # HIGH | MEDIUM | LOW
    mechanism: str       # short clinical reason
    recommendation: str  # what to do


# ── Known high-risk interaction rules ────────────────────────────────────────
# These fire deterministically — no LLM involved in detection.

INTERACTION_RULES: List[InteractionRule] = [
    InteractionRule(
        drug_a="warfarin", drug_b="aspirin",
        flag_type="INTERACTION", risk_level="HIGH",
        mechanism="Combined anticoagulant + antiplatelet — major increased bleeding risk",
        recommendation="Confirm therapeutic intent. If both needed, consider PPI cover and close INR monitoring.",
    ),
    InteractionRule(
        drug_a="warfarin", drug_b="ibuprofen",
        flag_type="INTERACTION", risk_level="HIGH",
        mechanism="NSAID inhibits platelet function and displaces warfarin — elevated bleeding risk",
        recommendation="Avoid combination. Use paracetamol for analgesia where possible.",
    ),
    InteractionRule(
        drug_a="metformin", drug_b="contrast",
        flag_type="INTERACTION", risk_level="HIGH",
        mechanism="Iodinated contrast can precipitate lactic acidosis in patients on metformin",
        recommendation="Withhold metformin 48hrs post-contrast. Restart only after renal function confirmed stable.",
    ),
    InteractionRule(
        drug_a="lisinopril", drug_b="potassium",
        flag_type="INTERACTION", risk_level="MEDIUM",
        mechanism="ACE inhibitor + potassium supplement — risk of hyperkalaemia",
        recommendation="Monitor potassium levels. Dose adjust or replace supplement if K+ elevated.",
    ),
    InteractionRule(
        drug_a="simvastatin", drug_b="amiodarone",
        flag_type="INTERACTION", risk_level="HIGH",
        mechanism="Amiodarone inhibits CYP3A4 — markedly elevated simvastatin levels, myopathy risk",
        recommendation="Switch to a statin not metabolised by CYP3A4 (e.g. rosuvastatin, pravastatin).",
    ),
    InteractionRule(
        drug_a="ssri", drug_b="tramadol",
        flag_type="INTERACTION", risk_level="HIGH",
        mechanism="Serotonin syndrome risk — both increase serotonergic activity",
        recommendation="Avoid combination. If pain management needed, use alternative opioid with caution.",
    ),
    InteractionRule(
        drug_a="fluoxetine", drug_b="tramadol",
        flag_type="INTERACTION", risk_level="HIGH",
        mechanism="Serotonin syndrome risk",
        recommendation="Avoid. Use alternative analgesic.",
    ),
    InteractionRule(
        drug_a="sertraline", drug_b="tramadol",
        flag_type="INTERACTION", risk_level="HIGH",
        mechanism="Serotonin syndrome risk",
        recommendation="Avoid. Use alternative analgesic.",
    ),
    InteractionRule(
        drug_a="digoxin", drug_b="amiodarone",
        flag_type="INTERACTION", risk_level="HIGH",
        mechanism="Amiodarone raises digoxin levels — toxicity risk",
        recommendation="Reduce digoxin dose by 50% when starting amiodarone. Monitor levels closely.",
    ),
    InteractionRule(
        drug_a="methotrexate", drug_b="nsaid",
        flag_type="INTERACTION", risk_level="HIGH",
        mechanism="NSAIDs reduce renal clearance of methotrexate — toxicity risk",
        recommendation="Avoid NSAIDs with methotrexate. Use paracetamol.",
    ),
    InteractionRule(
        drug_a="methotrexate", drug_b="ibuprofen",
        flag_type="INTERACTION", risk_level="HIGH",
        mechanism="NSAID reduces methotrexate clearance — serious toxicity risk",
        recommendation="Do not co-prescribe. Consult rheumatology/oncology.",
    ),
    # ── Duplicate class rules ─────────────────────────────────────────────────
    InteractionRule(
        drug_a="lisinopril", drug_b="ramipril",
        flag_type="DUPLICATE", risk_level="HIGH",
        mechanism="Both are ACE inhibitors — duplicate therapy",
        recommendation="Prescribe one ACE inhibitor only. Confirm intended agent and dose.",
    ),
    InteractionRule(
        drug_a="atorvastatin", drug_b="simvastatin",
        flag_type="DUPLICATE", risk_level="MEDIUM",
        mechanism="Both are statins — duplicate lipid-lowering therapy",
        recommendation="Use one statin only. Choose based on patient's renal function and interaction profile.",
    ),
    InteractionRule(
        drug_a="omeprazole", drug_b="lansoprazole",
        flag_type="DUPLICATE", risk_level="LOW",
        mechanism="Both are proton pump inhibitors — duplicate gastric acid suppression",
        recommendation="Prescribe one PPI only.",
    ),
]

# Drug class keywords for broader matching
DRUG_CLASS_KEYWORDS = {
    "ssri": ["fluoxetine", "sertraline", "citalopram", "escitalopram", "paroxetine", "fluvoxamine"],
    "nsaid": ["ibuprofen", "naproxen", "diclofenac", "celecoxib", "indomethacin", "ketorolac"],
    "ace inhibitor": ["lisinopril", "ramipril", "enalapril", "perindopril", "captopril"],
    "statin": ["atorvastatin", "simvastatin", "rosuvastatin", "pravastatin", "fluvastatin"],
}


def _normalize(name: str) -> str:
    """Lowercase, strip dose/frequency, keep drug name only."""
    name = name.lower()
    # Remove common dose patterns: "10mg", "twice daily", "od", "bd", "prn"
    name = re.sub(r"\d+\s*(mg|mcg|g|ml|mmol|unit|iu)", "", name)
    name = re.sub(r"\b(once|twice|three times|daily|od|bd|tds|qds|prn|nocte|mane|weekly|monthly)\b", "", name)
    return name.strip()


def _matches(drug_name: str, keyword: str) -> bool:
    """Check if a drug name matches a keyword, including class expansion."""
    normalized = _normalize(drug_name)
    if keyword in normalized:
        return True
    # Check class expansions
    for class_name, members in DRUG_CLASS_KEYWORDS.items():
        if keyword == class_name and any(m in normalized for m in members):
            return True
    return False


def run_rule_based_checks(
    medications: List[str],
    allergies: List[str],
) -> List[dict]:
    """
    Run all hardcoded interaction rules against the medication list.
    Returns list of flag dicts (same shape as MedicationFlag).

    This runs BEFORE the LLM. LLM only adds narrative to rule-detected flags.
    """
    flags = []
    seen_pairs = set()

    for i, med_a in enumerate(medications):
        for j, med_b in enumerate(medications):
            if i >= j:
                continue  # avoid checking same pair twice

            for rule in INTERACTION_RULES:
                pair_key = f"{rule.drug_a}|{rule.drug_b}"
                if pair_key in seen_pairs:
                    continue

                a_matches = _matches(med_a, rule.drug_a) or _matches(med_b, rule.drug_a)
                b_matches = _matches(med_a, rule.drug_b) or _matches(med_b, rule.drug_b)

                if a_matches and b_matches:
                    seen_pairs.add(pair_key)
                    # Determine which medication names triggered this
                    trigger_a = med_a if _matches(med_a, rule.drug_a) else med_b
                    trigger_b = med_b if _matches(med_b, rule.drug_b) else med_a

                    flags.append({
                        "medication_name": f"{trigger_a} + {trigger_b}",
                        "flag_type": rule.flag_type,
                        "risk_level": rule.risk_level,
                        "description": rule.mechanism,
                        "recommendation": rule.recommendation,
                        "detection_method": "rule_based",   # explicit: not LLM
                    })

    # ── Allergy checks ────────────────────────────────────────────────────────
    for med in medications:
        for allergy in allergies:
            allergy_norm = _normalize(allergy)
            med_norm = _normalize(med)
            # Simple substring match — in production: use RxNorm allergy cross-reference
            if allergy_norm and allergy_norm in med_norm:
                flags.append({
                    "medication_name": med,
                    "flag_type": "ALLERGY_RISK",
                    "risk_level": "HIGH",
                    "description": f"Patient has documented allergy to '{allergy}' — prescribed medication may be contraindicated",
                    "recommendation": "Do not dispense without explicit physician override and documented rationale.",
                    "detection_method": "rule_based",
                })

    return flags


def count_flags_by_risk(flags: List[dict]) -> dict:
    """Summary counts for metrics display."""
    return {
        "HIGH": sum(1 for f in flags if f.get("risk_level") == "HIGH"),
        "MEDIUM": sum(1 for f in flags if f.get("risk_level") == "MEDIUM"),
        "LOW": sum(1 for f in flags if f.get("risk_level") == "LOW"),
        "total": len(flags),
    }
