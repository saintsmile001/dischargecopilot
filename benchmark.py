"""
Synthetic Patient Benchmark — Discharge Copilot
================================================
Run 3 synthetic patients through the full discharge workflow.
Records timing, discrepancy detection, and output quality metrics.

Usage:
  python benchmark.py

Output:
  benchmark_results.json  — machine-readable results
  benchmark_report.md     — human-readable report for judges / submission
"""

import asyncio
import json
import time
import httpx
from datetime import datetime, timezone

ORCHESTRATOR_URL = "http://localhost:8001"
AGENT_API_KEY    = "changeme-secret"   # override with your real key

# ── Synthetic Patients ────────────────────────────────────────────────────────
# Each patient has:
#   - clinical_notes: simulates uploaded document in Prompt Opinion
#   - expected_flags: known issues the system should detect (for precision scoring)

SYNTHETIC_PATIENTS = [
    {
        "id": "SYNTH-001",
        "label": "CHF with warfarin-aspirin interaction",
        "notes": """
72-year-old female admitted for acute CHF exacerbation.
Background: hypertension, AF, type 2 diabetes.
BNP on admission: 2,840 pg/mL.
Treated with IV furosemide 80mg BD — good diuretic response.
Weight reduced 4.2kg over admission.
Echo: EF 35%, moderate MR.
Discharge medications: Furosemide 40mg OD, Lisinopril 10mg OD,
Warfarin 5mg OD (INR therapeutic), Aspirin 75mg OD,
Metformin 500mg BD, Atorvastatin 40mg nocte.
BP at discharge: 128/76. SpO2 97% on air.
Clinic follow-up arranged 2 weeks.
""",
        "expected_flags": ["INTERACTION:warfarin+aspirin"],
        "fhir_overrides": {
            "current_medications": ["Furosemide 40mg", "Lisinopril 10mg", "Warfarin 5mg",
                                    "Aspirin 75mg", "Metformin 500mg", "Atorvastatin 40mg"],
            "conditions": ["Heart failure with reduced EF", "Atrial fibrillation",
                           "Hypertension", "Type 2 diabetes"],
            "allergies": [],
        }
    },
    {
        "id": "SYNTH-002",
        "label": "Post-MI with statin duplication and omission",
        "notes": """
58-year-old male. Admitted with NSTEMI.
Primary PCI performed — drug-eluting stent LAD.
Admission medications included Simvastatin 20mg.
Post-PCI: Atorvastatin 80mg OD commenced (high-intensity required post-ACS),
Aspirin 75mg OD, Ticagrelor 90mg BD (DAPT), Bisoprolol 2.5mg OD,
Ramipril 2.5mg OD, Simvastatin 20mg OD (carried over in error),
Omeprazole 20mg OD, GTN spray PRN.
Note: patient was on Ramipril 5mg pre-admission — dose reduced without documented reason.
Discharge BP: 118/72. HR 58 spm.
""",
        "expected_flags": ["DUPLICATE:simvastatin+atorvastatin", "OMISSION:ramipril-dose-change"],
        "fhir_overrides": {
            "current_medications": ["Aspirin 75mg", "Ticagrelor 90mg", "Bisoprolol 2.5mg",
                                    "Ramipril 2.5mg", "Atorvastatin 80mg", "Simvastatin 20mg",
                                    "Omeprazole 20mg", "GTN spray"],
            "conditions": ["NSTEMI", "Coronary artery disease", "Hypertension"],
            "allergies": [],
        }
    },
    {
        "id": "SYNTH-003",
        "label": "Serotonin syndrome risk — SSRI with tramadol",
        "notes": """
45-year-old female. Admitted for lumbar disc herniation, pain management.
Background: depression (on Sertraline 100mg OD).
Admitted on: Sertraline 100mg OD, Paracetamol 1g QDS.
During admission: Tramadol 50mg QDS added for breakthrough pain.
Also commenced: Diclofenac 50mg TDS, Omeprazole 20mg OD (gastro-protection).
Physiotherapy commenced. Mobilising with frame.
Neurosurgery review: conservative management appropriate.
Discharge on all above medications.
Follow-up: GP 1 week, pain clinic 6 weeks.
""",
        "expected_flags": ["INTERACTION:sertraline+tramadol"],
        "fhir_overrides": {
            "current_medications": ["Sertraline 100mg", "Tramadol 50mg",
                                    "Paracetamol 1g", "Diclofenac 50mg", "Omeprazole 20mg"],
            "conditions": ["Lumbar disc herniation", "Major depressive disorder", "Acute pain"],
            "allergies": [],
        }
    },
]


async def run_patient(client: httpx.AsyncClient, patient: dict) -> dict:
    """Run a single synthetic patient through the orchestrator."""
    start = time.time()

    # Build a minimal fake FHIR context (the orchestrator will handle missing data gracefully)
    payload = {
        "skill_id": "prepare_discharge",
        "input": f"Prepare discharge for patient {patient['id']}",
        "patient_id": patient["id"],
        "fhir_base_url": "http://localhost:9999/fhir",   # intentionally unreachable
        "fhir_token": "synthetic-token",
        "clinical_notes": patient["notes"],
        # Pass synthetic med data as clinical_notes context — real FHIR would come from platform
    }

    result = {
        "patient_id": patient["id"],
        "label": patient["label"],
        "expected_flags": patient["expected_flags"],
        "duration_seconds": None,
        "status": None,
        "metrics": {},
        "flags_detected": [],
        "expected_detected": [],
        "output_length_chars": 0,
        "error": None,
    }

    try:
        r = await client.post(
            f"{ORCHESTRATOR_URL}/invoke",
            json=payload,
            headers={"x-api-key": AGENT_API_KEY, "Content-Type": "application/json"},
            timeout=90.0,
        )
        elapsed = round(time.time() - start, 1)
        result["duration_seconds"] = elapsed

        data = r.json()
        result["status"] = data.get("status")
        result["metrics"] = data.get("packet", {}).get("metrics", {})
        result["output_length_chars"] = len(data.get("result", ""))

        # Extract flags from packet
        flags = data.get("packet", {}).get("medication_flags", []) or []
        result["flags_detected"] = [
            f"{f.get('flag_type')}:{f.get('medication_name','').lower().replace(' + ', '+')}"
            for f in flags
        ]

        # Check which expected flags were caught
        for expected in patient["expected_flags"]:
            exp_type = expected.split(":")[0]
            exp_drugs = expected.split(":")[1].lower()
            caught = any(
                exp_type in f.get("flag_type", "") and
                any(drug in f.get("medication_name", "").lower() for drug in exp_drugs.split("+"))
                for f in flags
            )
            result["expected_detected"].append({"flag": expected, "detected": caught})

    except Exception as e:
        result["error"] = str(e)
        result["duration_seconds"] = round(time.time() - start, 1)

    return result


async def main():
    print("=" * 60)
    print("Discharge Copilot — Synthetic Patient Benchmark")
    print("=" * 60)
    print(f"Orchestrator: {ORCHESTRATOR_URL}")
    print(f"Patients: {len(SYNTHETIC_PATIENTS)}")
    print()

    # Check orchestrator health first
    async with httpx.AsyncClient() as client:
        try:
            r = await client.get(f"{ORCHESTRATOR_URL}/health", timeout=5.0)
            health = r.json()
            print(f"Health check: {health}")
            print()
        except Exception as e:
            print(f"Orchestrator unreachable: {e}")
            print("Start all agents with: ./start_all.sh")
            return

        results = []
        for i, patient in enumerate(SYNTHETIC_PATIENTS, 1):
            print(f"[{i}/{len(SYNTHETIC_PATIENTS)}] Running {patient['id']}: {patient['label']}")
            result = await run_patient(client, patient)
            results.append(result)

            status_icon = "✓" if result["status"] == "success" else "~" if result["status"] == "partial" else "✗"
            print(f"  {status_icon} Status: {result['status']} | Time: {result['duration_seconds']}s")
            if result["metrics"]:
                m = result["metrics"]
                print(f"  Meds reviewed: {m.get('medications_reviewed', '?')} | Flags: {m.get('discrepancies_found', '?')}")
            for ef in result["expected_detected"]:
                icon = "✓" if ef["detected"] else "✗"
                print(f"  {icon} Expected flag: {ef['flag']}")
            if result["error"]:
                print(f"  Error: {result['error']}")
            print()

    # ── Aggregate summary ─────────────────────────────────────────────────────
    successful = [r for r in results if r["status"] in ("success", "partial")]
    avg_time = round(sum(r["duration_seconds"] for r in successful) / len(successful), 1) if successful else 0
    all_expected = [ef for r in results for ef in r["expected_detected"]]
    detected_count = sum(1 for ef in all_expected if ef["detected"])
    total_expected = len(all_expected)

    summary = {
        "run_at": datetime.now(timezone.utc).isoformat(),
        "patients_tested": len(SYNTHETIC_PATIENTS),
        "successful_runs": len(successful),
        "average_draft_time_seconds": avg_time,
        "expected_flags_total": total_expected,
        "expected_flags_detected": detected_count,
        "detection_rate_pct": round(100 * detected_count / total_expected, 1) if total_expected else 0,
        "results": results,
    }

    print("=" * 60)
    print("BENCHMARK SUMMARY")
    print("=" * 60)
    print(f"Patients tested:        {len(SYNTHETIC_PATIENTS)}")
    print(f"Successful runs:        {len(successful)}/{len(SYNTHETIC_PATIENTS)}")
    print(f"Average draft time:     {avg_time}s")
    print(f"Expected flags:         {total_expected}")
    print(f"Detected:               {detected_count}/{total_expected} ({summary['detection_rate_pct']}%)")
    print()

    # Save results
    with open("benchmark_results.json", "w") as f:
        json.dump(summary, f, indent=2)
    print("Results saved to: benchmark_results.json")

    # Generate markdown report
    _write_report(summary, results)
    print("Report saved to:  benchmark_report.md")


def _write_report(summary: dict, results: list):
    lines = []
    lines.append("# Discharge Copilot — Benchmark Report")
    lines.append(f"*Generated: {summary['run_at']}*")
    lines.append("")
    lines.append("## Summary")
    lines.append(f"| Metric | Value |")
    lines.append(f"|--------|-------|")
    lines.append(f"| Patients tested | {summary['patients_tested']} |")
    lines.append(f"| Successful runs | {summary['successful_runs']}/{summary['patients_tested']} |")
    lines.append(f"| Average draft time | **{summary['average_draft_time_seconds']}s** |")
    lines.append(f"| Expected flags detected | **{summary['expected_flags_detected']}/{summary['expected_flags_total']} ({summary['detection_rate_pct']}%)** |")
    lines.append("")
    lines.append("*Compared to manual discharge prep estimated at 60–90 minutes per patient.*")
    lines.append("")
    lines.append("## Per-Patient Results")
    for r in results:
        lines.append(f"### {r['patient_id']} — {r['label']}")
        lines.append(f"- Status: `{r['status']}`")
        lines.append(f"- Draft time: {r['duration_seconds']}s")
        if r["metrics"]:
            m = r["metrics"]
            lines.append(f"- Medications reviewed: {m.get('medications_reviewed', '?')}")
            lines.append(f"- Flags detected: {m.get('discrepancies_found', '?')} ({m.get('high_risk_flags', 0)} HIGH risk)")
        for ef in r["expected_detected"]:
            icon = "✅" if ef["detected"] else "❌"
            lines.append(f"- {icon} {ef['flag']}")
        if r["error"]:
            lines.append(f"- Error: {r['error']}")
        lines.append("")
    lines.append("## Methodology Note")
    lines.append(
        "Synthetic patients were constructed to contain known medication safety issues. "
        "Interaction detection uses a deterministic rule engine — not LLM inference — "
        "for known drug pairs. LLM is used for narrative explanation and reconciliation summary only. "
        "All outputs are marked DRAFT and require physician review before clinical use."
    )
    with open("benchmark_report.md", "w") as f:
        f.write("\n".join(lines))


if __name__ == "__main__":
    asyncio.run(main())
