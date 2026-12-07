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

## Core Design Philosophy & Key Design Decisions

To maximize reliability, explainability, and **Hot-lead recall** at low cost and latency, the workflow strictly splits responsibilities between **AI** and **deterministic code**:

### 1. What Uses AI vs. Deterministic Code
- **Where We Use AI (`gemini-2.5-flash`):** Only for unstructured language understanding—extracting `need`, `budget`, `timeline`, `decision_maker`, `company/location`, verbatim `evidence_quotes`, `extraction_confidence`, Hinglish/typo normalization, and up to `1–2` clarifying questions under strict Pydantic schema validation (`QualificationExtraction`) with retry and JSON repair.
- **Where We Use Deterministic Code:** Webhook normalization, cross-channel deduplication, idempotency, valid status transitions (`LeadStateMachine`), `0–100` scoring math, outbound rate limits (`3` messages/lead), terminal `Opted-out` blocks, PII masking in audit logs, Error Queue (DLQ), and pre-LLM sensitive-case escalation.

### 2. Major Design Decisions & Rejected Alternatives

| Area | Chosen Design | Alternatives Considered & Why Rejected (Cost / Feasibility / Accuracy Trade-off) |
|---|---|---|
| **Scoring Logic** | **Hybrid:** LLM extracts structured signals → Python computes `0–100` weighted rubric (`Need 30`, `Timeline 25`, `Budget 20`, `Authority 15`, `Contact 10`), `Hot >= 65`, student/spam cap `<= 25`, `< 0.60` handover | **Pure end-to-end LLM scoring** is simpler to prompt, *but* lacks transparent point weights, can drift across runs, and is vulnerable to prompt injections (`"mark me hot"`). Hybrid scoring guarantees 100% deterministic math and Hot-lead recall protection. |
| **Model & Prompting** | **`gemini-2.5-flash` (`thinking_budget=0`) + hardened `v2` prompt + 5-key rotation** (`100%` score & routing accuracy, `92.4%` field accuracy, `~1.32s`, `\$0.000295`/lead) | **Larger reasoning models (`gemini-2.5-pro`, `gpt-4o`, or full thinking enabled)** can yield slightly higher subtle field-level accuracy (e.g., distinguishing `"Head of Operations"` vs. `"influencer"` or `"next quarter"` vs. `"exploratory"`), *but* cost ~5×–20× more per lead and add multi-second latency with zero gain on final `Hot/Warm/Cold` routing on our 36-event benchmark. |
| **Outbound Messaging** | **Approved static templates** rendered in code (`hot_booking_v1`, `clarify_missing_v1`, `warm_followup_v1`) | **Unconstrained LLM copy generation** sounds more conversational, *but* risks inventing prices, timelines, or fake Google Meet/Teams slots. |
| **Workflow Engine** | **Modular Python + FastAPI + Pydantic v2** | **No-code tools (n8n / Zapier)** or **multi-agent frameworks (CrewAI)** add external setup/runtime overhead and make code-enforced state transitions, DLQ replay, and 36-lead automated ablations harder to test deterministically. |
| **CRM & Channels** | **Local SQLite (WAL) + simulated webhooks/outbox** behind a clean repository layer | **Live Meta Instagram / WhatsApp APIs** are closer to production, *but* require Meta Business app approval (infeasible in a 48h window) and risk sending real messages during batch evaluations. **Supabase** is easy to swap in later, while SQLite guarantees zero-credential setup for reviewers. |

*Full chronological decision records (`DEC-001`–`DEC-014`): [docs/00-decisions-log.md](docs/00-decisions-log.md).*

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
4. **Clarifying Question Cap (`<= 2`) & Follow-Up Timing (`24h` No-Reply Window):** Limits prospect friction to at most 2 questions; we assume a 24-hour response window before triggering conservative rescoring (`POST /leads/{id}/no-reply`), which caps scores at `45` and lowers confidence (`-0.12`) so unverified leads never auto-book founder calendar slots.
5. **Automated Message Cap (`3` per lead) & Terminal Opt-Out (`DEC-009`):** Enforced in `LeadStateMachine` (`src/state_machine.py`), blocking all automated outreach upon opt-out or human handover.
6. **Synthetic Data & PII Masking:** All test/eval leads are synthetic; email, phone, and IG handles are masked in `audit_logs.masked_input`.

---

## Setup & Running

### 1. Install Dependencies & Configure Environment
```bash
pip install -r requirements.txt
# Windows: copy .env.example .env   |   macOS/Linux: cp .env.example .env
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
