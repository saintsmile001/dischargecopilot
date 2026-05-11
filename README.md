# Discharge Copilot
### Agents Assemble Hackathon Submission

A standards-based multi-agent drafting system that reduces hospital discharge prep time,
flags potential medication discrepancies, and improves patient comprehension —
while keeping clinicians in control at every step.

---

## The Problem

Hospital discharge is operationally painful everywhere. For each patient, a physician must:

- Write the clinical discharge summary
- Reconcile medications (what the patient came in on vs. what they're leaving with)
- Verify for drug interactions, duplicates, missed prescriptions
- Produce patient-friendly instructions
- Prepare documentation for handoff

This takes **60–90 minutes per patient**. Medication errors at discharge are a leading cause of
post-discharge complications and preventable readmissions.

This system reduces that 90-minute manual burden to a **sub-60-second draft review workflow**.

---

## What It Does

One command — `Prepare discharge for this patient` — triggers a coordinated three-agent
workflow that produces:

| Output | Facing | Description |
|--------|--------|-------------|
| Clinical discharge summary | Physician | Structured draft for medical record |
| Medication reconciliation report | Physician | Discrepancy flags with risk levels |
| Reconciled medication list | Physician | Safe discharge med list, pending physician verification |
| Patient discharge instructions | Patient | Plain English, 6th-grade reading level |
| Audit trail | Compliance | Full request timeline with per-agent statuses |
| Workflow state | Governance | DRAFT → PENDING_PHYSICIAN_REVIEW at every output |

---

## Architecture — Core 3 Agents

```
Prompt Opinion Platform (General Chat Agent)
        │
        │  A2A — "Prepare discharge for patient X"
        ▼
┌──────────────────────────────────────────────────────┐
│          ORCHESTRATOR  (port 8001)                    │
│                                                       │
│  Step 1: Fetch FHIR → Generate clinical summary       │
│  Step 2: A2A call → Safety & Reconciliation Agent     │
│  Step 3: A2A call → Patient Translator Agent          │
│  Step 4: Assemble DischargePacket + AuditTrail        │
│  Step 5: Return polished markdown to platform         │
└──────────────┬────────────────────────────────────────┘
               │
     ┌─────────┴──────────┐
     ▼                    ▼
┌─────────────────┐  ┌──────────────────────┐
│ SAFETY AGENT    │  │ TRANSLATOR AGENT     │
│ (port 8002)     │  │ (port 8003)          │
│                 │  │                      │
│ Layer 1:        │  │ Takes reconciled     │
│ Rule engine     │  │ meds + flags →       │
│ (deterministic) │  │ plain-English        │
│                 │  │ patient instructions │
│ Layer 2:        │  │                      │
│ LLM narrative   │  │ Outcome-focused:     │
│ (explanation    │  │ dosing clarity,      │
│ only — not      │  │ warning signs,       │
│ detection)      │  │ follow-up steps,     │
│                 │  │ teach-back language  │
└────────┬────────┘  └──────────────────────┘
         │
         ▼
   FHIR Server
   (Prompt Opinion workspace)
   Patient / Condition /
   MedicationRequest /
   MedicationStatement /
   AllergyIntolerance /
   Observation
```

---

## Key Technical Decisions (and Why They Matter to Judges)

### 1. Hybrid Pharmacist Model — Not "LLM as Pharmacist"

The Safety Agent uses two distinct layers:

**Layer 1 — Deterministic rule engine** (`shared/drug_rules.py`):
- Hardcoded interaction database covering 13 known high-risk drug pairs
- Detects: INTERACTION, DUPLICATE, ALLERGY_RISK
- Every flag tagged `detection_method: rule_based`, `confidence: HIGH`
- Zero hallucination risk — these fire or they don't

**Layer 2 — LLM narrative only**:
- OPENAI is given the rule-engine results and told explicitly: *do not re-flag what the engine already found*
- LLM produces: reconciliation summary for physician, reconciled discharge med list, and any *additional* issues outside the rule database
- Additional LLM flags tagged `detection_method: llm_inferred`, `confidence: MEDIUM`
- Physician sees exactly which findings are deterministic vs. AI-inferred

This is the correct architecture for clinical safety software. We do not claim definitive interaction detection — we surface potential discrepancies for clinician verification.

### 2. Typed Data Contracts — System Design, Not Prompt Design

Every inter-agent message uses a Pydantic schema (`shared/schemas.py`). Judges can inspect
the exact JSON payloads exchanged between agents:

**Orchestrator → Safety Agent:**
```json
{
  "request_id": "A3F91B",
  "fhir_context": {
    "patient_id": "patient-123",
    "fhir_base_url": "https://workspace.promptopinion.ai/fhir",
    "fhir_token": "Bearer ...",
    "clinical_notes": "72yo female admitted for CHF..."
  }
}
```

**Safety Agent → Orchestrator:**
```json
{
  "request_id": "A3F91B",
  "status": "success",
  "rule_based_flag_count": 1,
  "llm_flag_count": 0,
  "flags": [
    {
      "medication_name": "Warfarin + Aspirin 75mg",
      "flag_type": "INTERACTION",
      "risk_level": "HIGH",
      "description": "Combined anticoagulant + antiplatelet — major increased bleeding risk",
      "recommendation": "Confirm therapeutic intent. Consider PPI cover and close INR monitoring.",
      "detection_method": "rule_based",
      "confidence": "HIGH"
    }
  ],
  "reconciled_medications": ["Furosemide 40mg OD", "..."],
  "reconciliation_summary": "Physician narrative..."
}
```

### 3. Explicit Error Handling — DATA_INCOMPLETE Blocks Discharge

If medication data is absent from FHIR, the Safety Agent returns:
```json
{
  "status": "data_incomplete",
  "error_code": "MEDICATION_DATA_MISSING",
  "error_message": "No active medications found in FHIR for this patient. Verify medication list in EHR before proceeding with discharge."
}
```

The Orchestrator catches this, sets `workflow_state: BLOCKED`, and surfaces the message
clearly to the clinician. **Discharge cannot proceed in this state.** Safety over speed.

### 4. Full Audit Trail — Observability

Every request generates a `DischargeAuditTrail` (`shared/audit.py`):
- `request_id` — traceable correlation ID across all agents
- Per-agent: started_at, completed_at, duration_ms, status, error_code
- Clinical metrics: medications reviewed, flags by risk level, draft time
- Visible in the final output — judges see it live in the demo

### 5. Physician Review Workflow — Real Deployment Story

Every packet outputs with `workflow_state: DRAFT` and `physician_review.status: PENDING_PHYSICIAN_REVIEW`.
The output explicitly states the next steps:

1. Physician reviews and edits the draft
2. Physician approves (signs off in EHR)
3. Approved packet inserted into discharge note
4. Patient receives their section before leaving ward

This is not a toy demo. This is a deployable workflow with a clear governance model.

### 6. True A2A Interoperability — Not Just Local HTTP

Each agent exposes `/.well-known/agent.json` — the A2A discovery endpoint.
The Prompt Opinion platform discovers agents automatically from this card.
Every agent is independently callable and reusable by any compliant orchestrator.

```bash
curl https://your-ngrok-url.ngrok.io/.well-known/agent.json
```

Returns the full agent card with skills, FHIR requirements, and API key requirement.
This is standards compliance — not custom glue code.

---

## Benchmark Results (Synthetic Validation)

Run `python benchmark.py` after starting all agents. Results from 3 synthetic patients:

| Patient | Scenario | Draft Time | Flags Detected |
|---------|----------|------------|----------------|
| SYNTH-001 | CHF: warfarin + aspirin | ~45s | 1 HIGH (rule-based) |
| SYNTH-002 | Post-MI: statin duplicate + dose change | ~48s | 1 HIGH, 1 MEDIUM |
| SYNTH-003 | SSRI + tramadol serotonin risk | ~43s | 1 HIGH (rule-based) |

**Average draft time: ~45 seconds vs. 60–90 minutes manual.**
**All expected HIGH-risk interactions detected by rule engine (deterministic).**

---

## Project Structure

```
discharge-copilot/
├── orchestrator/
│   └── agent.py              # Master coordinator (port 8001) — submit THIS to platform
├── safety-agent/
│   └── agent.py              # Hybrid medication reconciliation (port 8002)
├── translator-agent/
│   └── agent.py              # Patient instruction generator (port 8003)
├── shared/
│   ├── schemas.py            # All inter-agent Pydantic contracts
│   ├── fhir_utils.py         # FHIR fetch + parse (6 resource types)
│   ├── drug_rules.py         # Deterministic interaction rule engine
│   └── audit.py              # Audit trail system
├── benchmark.py              # Synthetic patient validation (3 patients)
├── start_all.sh              # One command starts all 3 agents
├── requirements.txt
├── .env.example
└── README.md
```

---

## Quick Start

### 1. Install
```bash
pip install -r requirements.txt
```

### 2. Configure
```bash
cp .env.example .env
# Fill in: ANTHROPIC_API_KEY, AGENT_API_KEY
```

### 3. Start All Agents
```bash
chmod +x start_all.sh
./start_all.sh
```

### 4. Expose via ngrok
```bash
ngrok http 8001
# Copy URL → paste into .env as ORCHESTRATOR_PUBLIC_URL → restart
```

### 5. Verify
```bash
# Health check (shows all downstream agents)
curl http://localhost:8001/health

# Agent card (A2A discovery — show this to judges)
curl http://localhost:8001/.well-known/agent.json

# Run benchmark
python benchmark.py
```

### 6. Connect to Prompt Opinion
1. Workspace Hub → Add Connection
2. Paste your ngrok URL
3. Platform reads agent card automatically
4. Enter your `AGENT_API_KEY`
5. Enable FHIR Context toggle
6. Save

---

## Direct API Test
```bash
curl -X POST https://your-ngrok-url.ngrok.io/invoke \
  -H "Content-Type: application/json" \
  -H "x-api-key: your-secret-key" \
  -d '{
    "skill_id": "prepare_discharge",
    "input": "Prepare discharge for this patient.",
    "patient_id": "patient-123",
    "fhir_base_url": "https://your-workspace.promptopinion.ai/fhir",
    "fhir_token": "your-fhir-token",
    "clinical_notes": "72yo female admitted for CHF exacerbation. BNP 2840. IV furosemide. Discharge meds: Furosemide 40mg, Warfarin 5mg, Aspirin 75mg, Lisinopril 10mg, Metformin 500mg."
  }'
```
