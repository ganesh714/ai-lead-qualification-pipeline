# Agentic AI Lead Automation Pipeline

An end-to-end, reliable agentic workflow for a small technology-services business to **Capture, Qualify, Score, Follow Up, or Hand Over** inbound leads from Instagram and Website forms.

> Built for the **Prewise AI Engineer (AI Workflows)** evaluation assignment.

---

## Live Evaluation Highlights (`gemini-2.5-flash` · 36 Synthetic Events)

| Variant | Score Accuracy | Hot Recall | Hot Precision | Field Accuracy | Routing Correctness | Dedup / Idempotency | Avg Latency | Avg Cost / Lead |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `v1` (Baseline) | 97.1% | 100.0% | 100.0% | 85.9% | 85.7% | 100.0% | 1,315.6 ms | \$0.000197 |
| **`v2` (Selected)** | **100.0%** | **100.0%** | **100.0%** | **92.4%** | **100.0%** | **100.0%** | 1,319.9 ms | \$0.000295 |

*Zero DLQ fallbacks occurred during the live run (`0/72`). Full confusion matrix & failure analysis: [docs/05-evaluation-report.md](docs/05-evaluation-report.md).*

---

## Core Design Philosophy (Code vs. AI Boundary)

To maximize reliability, explainability, and **Hot-lead recall** while staying immune to prompt injection:

1. **Deterministic Code Owns:**
   - Webhook payload normalization (Instagram & Website → single canonical schema)
   - Cross-channel de-duplication (`email`, normalized `phone`, `ig_handle`) & webhook idempotency
   - Valid lead status transitions (`ALLOWED_TRANSITIONS` enforced in Python, never in prompts)
   - Weighted `0–100` Hot / Warm / Cold scoring, disqualifier caps, and `< 0.60` low-confidence routing gates
   - Rate limiting (max `3` outbound sends/lead), `Opted-out` terminal blocks, PII log masking, and Error Queue (DLQ)
   - Pre-LLM sensitive-case escalation (complaints, legal threats, abuse, explicit human requests)
2. **Gemini 2.5 Flash Owns (Schema-Validated with Retry, JSON Repair & Multi-Key Rotation):**
   - Extracting structured qualification fields (`need`, `budget`, `timeline`, `decision_maker`, `company_location`, `contact`) and verbatim evidence quotes from noisy/Hinglish text
   - Flagging subtle sensitive/opt-out/injection intent (reconciled with deterministic pre-checks)
   - Generating up to `1–2` concise clarifying questions when critical buying signals are missing

---

## Repository Structure

```text
ai-lead-qualification-pipeline/
├── README.md                       # Setup, architecture, assumptions, evaluation summary & AI disclosure
├── requirements.txt                # Python dependencies
├── .env.example                    # Environment configuration template (zero secrets)
├── docs/                           # Deliverables & chronological decision/event log
│   ├── README.md                   # Documentation index & Prewise rubric mapping
│   ├── 00-decisions-log.md         # Chronological log of project events & architectural decisions
│   ├── 01-architecture-flow.md     # Deliverable 2: Mermaid workflow, state machine & failure paths
│   ├── 02-scoring-rubric.md        # Deliverable 4: 1-page Hot/Warm/Cold rubric & weights
│   ├── 03-prompt-pack.md           # Deliverable 3: Versioned prompts, templates & schemas
│   ├── 04-mini-prd.md              # Deliverable 6: Mini PRD (users, automation vs human, KPIs, risks)
│   ├── 05-evaluation-report.md     # Deliverable 5: 36-event live metrics, confusion matrix & failure analysis
│   └── 06-reflection.md            # Deliverable 8: Limitations, cost/latency & next steps
├── src/
│   ├── api.py                      # FastAPI server (dashboard, webhooks, CRM, handovers, outbox, audit, DLQ)
│   ├── config.py                   # Env config + multi-key API pool loader
│   ├── crm.py                      # SQLite CRM (dedup, idempotency, outbox, audit logs, DLQ)
│   ├── extractor.py                # Gemini structured extractor (multi-key rotation, timeout, retry, JSON repair)
│   ├── guardrails.py               # Pre-LLM & post-LLM deterministic safety + XML input framing
│   ├── models.py                   # Canonical Pydantic v2 data contracts
│   ├── normalizer.py               # Instagram & Website payload normalizers
│   ├── pii.py                      # Contact normalization & PII masking for logs/audits
│   ├── pipeline.py                 # End-to-end 5-stage orchestrator + DLQ replay + no-reply rescoring
│   ├── prompts.py                  # Versioned prompt registry (v1, v2, json_repair_v1)
│   ├── router.py                   # Approved constrained message templates & routing executor
│   ├── scorer.py                   # Deterministic weighted rubric & Hot-recall protection
│   ├── state_machine.py            # Code-enforced status transitions & rate-limit guards
│   └── static/index.html           # Lightweight Operations & Demo Dashboard
├── eval/
│   ├── dataset.json                # 36 synthetic events across all 7 required categories
│   └── run_eval.py                 # Repeatable evaluation runner (JSON + Markdown report)
└── tests/                          # Unit, pipeline integration & eval harness tests (19 tests)
```

---

## Deliverables Checklist

| Deliverable | Location | Status |
|---|---|---|
| 1. Code + README | [README.md](README.md) & [src/](src/) | Complete |
| 2. Workflow & State Diagrams | [docs/01-architecture-flow.md](docs/01-architecture-flow.md) | Complete |
| 3. Versioned Prompt Pack & Schemas | [docs/03-prompt-pack.md](docs/03-prompt-pack.md) | Complete |
| 4. One-Page Scoring Rubric | [docs/02-scoring-rubric.md](docs/02-scoring-rubric.md) | Complete |
| 5. Evaluation Report | [docs/05-evaluation-report.md](docs/05-evaluation-report.md) | Complete |
| 6. Mini PRD (1–2 Pages) | [docs/04-mini-prd.md](docs/04-mini-prd.md) | Complete |
| 7. Demo Video (3–5 min) | [docs/07-demo-script.md](docs/07-demo-script.md) & Dashboard (`GET /`) | Ready to record |
| 8. Reflection (Half Page) | [docs/06-reflection.md](docs/06-reflection.md) | Complete |
| Decision & Event Log | [docs/00-decisions-log.md](docs/00-decisions-log.md) | Active |

---

## Key Assumptions & Justifications

1. **Simulated Channels & Outbox (`DEC-006`):** Real Meta Business approval is out of scope for a 48h build; webhooks simulate Instagram (DM, comment, lead form) & Website payloads, and outbound sends write to an audited `outbox_messages` table using approved templates so 30+ eval runs never risk live spam.
2. **SQLite CRM with Clean Repository Interface (`DEC-004`):** Accepted by the brief, zero-credential for reviewers, and supports atomic WAL writes, cross-channel deduplication, idempotency, and DLQ replay.
3. **Rubric Thresholds (`Hot >= 65`, `Warm 35–64`, `Cold < 35`, `Low Confidence < 0.60`) (`DEC-008`):** Optimized to protect **Hot-lead recall** because founders on Instagram often omit budget in message #1, while student/spam leads are hard-capped at `<= 25`.
4. **Clarifying Question Cap (`<= 2`) & Conservative No-Reply Policy:** Limits prospect friction to at most 2 questions; unanswered follow-ups trigger conservative rescoring (`POST /leads/{id}/no-reply`) capping scores at `45` and lowering confidence so unverified leads do not book calendar slots.
5. **Automated Message Cap (`3` per lead) & Terminal Opt-Out (`DEC-009`):** Enforced in `LeadStateMachine` (`src/state_machine.py`), blocking all automated outreach upon opt-out or human handover.
6. **Synthetic Data & PII Masking:** All test/eval leads are synthetic; email, phone, and IG handles are masked in `audit_logs.masked_input`.

---

## Setup & Running

### 1. Install Dependencies & Configure Environment
```bash
pip install -r requirements.txt
copy .env.example .env
# Add GEMINI_API_KEY (or comma-separated GEMINI_API_KEYS for round-robin rotation) in .env
```

### 2. Run the Automated Test Suite
```bash
python -m pytest -v
```

### 3. Run the 36-Lead Evaluation Harness
```bash
# Live Gemini evaluation comparing v1 vs v2 prompts
python -m eval.run_eval --mode live --variants v1 v2

# Offline smoke run (uses deterministic fallback extractor)
python -m eval.run_eval --mode fallback --variants v1 v2
```

### 4. Start the FastAPI Server & Live Operations Dashboard
```bash
uvicorn src.api:app --reload --port 8000
```
- **Operations & Demo Dashboard:** `http://127.0.0.1:8000/`
- **Interactive Swagger API Docs:** `http://127.0.0.1:8000/docs`

---

## AI Coding Assistant Disclosure

- **How AI Was Used:** Used Antigravity (Gemini) iteratively step-by-step for architecture structuring, Pydantic schema drafting, FastAPI/dashboard scaffolding, synthetic dataset authoring, and unit/integration test generation.
- **Human Review & Verification:** Every architectural boundary, rubric weight, prompt refinement (`v1 → v2` after analyzing `WARM-01` & `ADV-04`), and trade-off was explicitly reviewed, approved, and logged chronologically in [docs/00-decisions-log.md](docs/00-decisions-log.md), and verified via live Gemini evaluation runs and `pytest`.
