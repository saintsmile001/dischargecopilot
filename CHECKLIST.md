# Discharge Copilot — Submission Checklist
## Agents Assemble Hackathon

Work through this top to bottom before the May 11 deadline.
Tick each item off. Do not skip the demo rehearsal section.

---

## Phase 1 — Build Complete 

- [x] `shared/schemas.py` — Typed inter-agent contracts (Pydantic)
- [x] `shared/fhir_utils.py` — FHIR fetch (6 resource types)
- [x] `shared/drug_rules.py` — Deterministic rule engine (13 interaction rules)
- [x] `shared/audit.py` — Full audit trail with timestamps
- [x] `orchestrator/agent.py` — Master coordinator (port 8001)
- [x] `safety-agent/agent.py` — Hybrid pharmacist (rule engine + LLM narrative)
- [x] `translator-agent/agent.py` — Patient instructions generator
- [x] `benchmark.py` — Synthetic patient validation (3 patients)
- [x] `prove_interoperability.py` — A2A compliance proof script
- [x] `start_all.sh` — One-command startup
- [x] `README.md` — Full documentation with demo script

---

## Phase 2 — Local Testing

### 2a. Environment Setup
- [ ] `cp .env.example .env`
- [ ] Set `OPENAI_API_KEY` in `.env`
- [ ] Set `AGENT_API_KEY` to a strong random string in `.env`
- [ ] `pip install -r requirements.txt`

### 2b. Start and Verify
- [ ] `./start_all.sh` — all three agents start without errors
- [ ] `curl http://localhost:8001/health` — all three agents show `ok`
- [ ] `curl http://localhost:8001/.well-known/agent.json` — returns valid agent card
- [ ] `curl http://localhost:8002/.well-known/agent.json` — returns safety agent card
- [ ] `curl http://localhost:8003/.well-known/agent.json` — returns translator agent card

### 2c. Direct API Test
- [ ] Send test request to orchestrator (see README for curl command)
- [ ] Verify output contains: clinical summary, medication flags, patient instructions, audit trail
- [ ] Verify `workflow_state: draft` in response
- [ ] Verify `physician_review.status: pending_physician_review` in response

### 2d. Error Handling Test
- [ ] Send request with `fhir_base_url` pointing at unreachable server
- [ ] Verify output shows `BLOCKED` state and `MEDICATION_DATA_MISSING` error
- [ ] Verify clinical summary is still generated (from clinical_notes fallback)

### 2e. Rule Engine Test
- [ ] Include "Warfarin 5mg" + "Aspirin 75mg" in clinical_notes
- [ ] Verify HIGH risk INTERACTION flag appears
- [ ] Verify flag shows `detection_method: rule_based`

### 2f. Benchmark
- [ ] `python benchmark.py`
- [ ] All 3 synthetic patients complete without crash
- [ ] Expected HIGH-risk flags detected for SYNTH-001 (warfarin+aspirin) and SYNTH-003 (sertraline+tramadol)
- [ ] `benchmark_report.md` generated — keep this for submission notes

### 2g. Interoperability Proof
- [ ] `python prove_interoperability.py`
- [ ] All 3 checks pass

---

## Phase 3 — Platform Integration

### 3a. Expose via ngrok
- [ ] `ngrok http 8001`
- [ ] Copy HTTPS URL (e.g. `https://abc123.ngrok.io`)
- [ ] Paste into `.env` as `ORCHESTRATOR_PUBLIC_URL`
- [ ] Restart: `./start_all.sh`
- [ ] `curl https://your-ngrok-url.ngrok.io/health` — confirms public access

### 3b. Connect to Prompt Opinion
- [ ] Create account at app.promptopinion.ai (if not done)
- [ ] Add a model connector (Google AI Studio / Gemini recommended)
- [ ] Import at least one synthetic patient with clinical notes uploaded
- [ ] Workspace Hub → Add Connection → paste ngrok URL
- [ ] Platform reads agent card automatically — verify skills appear
- [ ] Enter `AGENT_API_KEY` when prompted
- [ ] Enable FHIR Context toggle
- [ ] Save — agent appears in workspace

### 3c. Platform Test
- [ ] Launchpad → select patient → select General Chat Agent
- [ ] Turn ON tool call visibility
- [ ] Type: `Prepare discharge for this patient`
- [ ] Full discharge packet appears in chat
- [ ] Tool call trace shows A2A calls to your agents
- [ ] Audit trail visible in output

### 3d. Publish to Marketplace
- [ ] Marketplace Studio → Add Agent → paste ngrok URL
- [ ] Fill in name: `Discharge Copilot`
- [ ] Fill in description (copy from README pitch statement)
- [ ] Publish
- [ ] Confirm agent discoverable in marketplace

---

## Phase 4 — Demo Video

### 4a. Preparation
- [ ] Patient uploaded in platform with realistic clinical notes
  - Include: "Patient on Warfarin 5mg OD and Aspirin 75mg OD" in notes
  - This guarantees a HIGH-risk flag in the demo
- [ ] Screen recording software ready (OBS / Quicktime / Loom)
- [ ] Terminal open with all agents running and healthy
- [ ] Browser on Prompt Opinion with patient already selected
- [ ] Tool call visibility already turned ON before recording starts

### 4b. Rehearse the Script (from README)
- [ ] Rehearsal 1 — time it. Target exactly 3:00
- [ ] Rehearsal 2 — do it again. Adjust pacing.
- [ ] Key moments to nail:
  - [ ] Show `/.well-known/agent.json` in terminal (0:25–0:45)
  - [ ] Show `shared/schemas.py` briefly (0:45–1:00)
  - [ ] Type the prompt, narrate while waiting (1:00–2:00)
  - [ ] Point to `detection_method: rule_based` in the flags (2:00 area)
  - [ ] Show the BLOCKED error state (2:00–2:30)
  - [ ] Deliver the pitch close clean (2:40–3:00)

### 4c. Record Final Video
- [ ] Record in one take if possible — judges notice cuts
- [ ] Resolution: 1080p minimum
- [ ] Audio: clear, no background noise
- [ ] Keep it under 3:00 — longer is penalised
- [ ] Upload to YouTube (unlisted) or Loom

---

## Phase 5 — Submission

- [ ] Submission video URL ready
- [ ] GitHub repo is public (or shareable link)
- [ ] Repo contains all code (no API keys in repo — use .env)
- [ ] README.md is polished and complete
- [ ] Agent published in Prompt Opinion Marketplace
- [ ] Submit on hackathon website before **May 11, 2026**

---

## Final Review — Language Check

Before submitting, grep your submission text and video narration for these phrases.
If any appear, replace with the alternatives from the README Language Guide:

Banned phrases:
- "eliminates errors"
- "powered by Claude"
- "automatically safe"
- "diagnoses interactions"
- "replaces the pharmacist"

Approved phrases:
- "flags potential discrepancies for clinician review"
- "standards-based multi-agent system"
- "draft requiring physician approval"
- "surfaces potential interactions"
- "supports reconciliation workflow"

---

## Pitch Statement — Memorise This

> "Discharge Copilot is a standards-based multi-agent drafting system that reduces
> discharge prep time, flags potential medication discrepancies, and improves
> patient comprehension — while keeping clinicians in control."

---

Good luck. The build is strong. Execute the demo cleanly and you're competitive.
