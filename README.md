# Agentic AI Lead Automation Pipeline

An end-to-end, reliable agentic workflow for a technology-services business to **Capture, Qualify, Score, Follow Up, or Hand Over** inbound leads from Instagram and Website forms.

> Built for the **Prewise AI Engineer (AI Workflows)** evaluation assignment.

---

## Status

- **Current Phase:** Step 4 complete — 36-event synthetic evaluation harness executed live against `gemini-2.5-flash` (`v2`: 100.0% score accuracy, 100.0% Hot-lead recall, 100.0% routing correctness, 92.4% field accuracy, 0 fallbacks).
- **Upcoming:** Step 5 (Lightweight Web Dashboard + remaining deliverables: Workflow Diagram, Prompt Pack, Mini PRD, Reflection).

---

## Core Design Philosophy (Code vs. AI Boundary)

To maximize reliability, explainability, and **Hot-lead recall** within a tight production budget:

1. **Deterministic Code Owns:**
   - Webhook payload normalization (Instagram & Website → single canonical schema)
   - Cross-channel de-duplication & webhook idempotency
   - Valid lead status transitions (enforced in Python, never delegated to prompts)
   - Weighted Hot / Warm / Cold score calculation & low-confidence routing gates
   - Rate limiting, opt-out enforcement, PII log masking, and Error Queue (DLQ)
   - Immediate sensitive-case escalation (complaints, legal threats, abuse, human requests)
2. **LLM Owns (Schema-Validated with Retry & Repair):**
   - Extracting structured qualification fields (`need`, `budget`, `timeline`, `decision_maker`, `company_location`, `contact`) and evidence quotes from messy/noisy/Hinglish text
   - Detecting sensitive intent & prompt-injection attempts (paired with deterministic checks)
   - Generating up to 1–2 concise clarifying questions when critical details are missing
   - Constrained follow-up personalization using approved templates (zero invented pricing/availability)

---

## Repository Structure

```text
ai-lead-qualification-pipeline/
├── README.md                       # Project overview, assumptions, setup, and deliverable map
├── docs/                           # Organized deliverables & live decision/event log
│   ├── README.md                   # Documentation index & Prewise rubric mapping
│   ├── 00-decisions-log.md         # Chronological log of project events & architectural decisions
│   ├── 01-architecture-flow.md     # Deliverable 2: Workflow diagram, state machine & failure paths
│   ├── 02-scoring-rubric.md        # Deliverable 4: 1-page Hot/Warm/Cold rubric & weights
│   ├── 03-prompt-pack.md           # Deliverable 3: Versioned prompts, schemas & injection notes
│   ├── 04-mini-prd.md              # Deliverable 6: Mini PRD (users, automation vs human, KPIs, risks)
│   ├── 05-evaluation-report.md     # Deliverable 5: 30+ lead dataset metrics, comparison & failure analysis
│   └── 06-reflection.md            # Deliverable 8: Limitations, cost/latency & next steps
├── src/                            # FastAPI app, pipeline orchestration, Gemini extractor, SQLite CRM, guardrails
├── eval/                           # 36-event synthetic dataset across 7 categories + repeatable runner
└── tests/                          # Automated unit, pipeline & evaluation tests (19 tests passing)
```

---

## Documentation & Deliverables Map

| Deliverable | Location | Status |
|---|---|---|
| Decision & Event Log | [docs/00-decisions-log.md](docs/00-decisions-log.md) | Active |
| Workflow Diagram & State Machine | [docs/01-architecture-flow.md](docs/01-architecture-flow.md) | Skeleton |
| Scoring Rubric (1-Page) | [docs/02-scoring-rubric.md](docs/02-scoring-rubric.md) | Complete |
| Prompt Pack (Versioned) | [docs/03-prompt-pack.md](docs/03-prompt-pack.md) | Skeleton |
| Mini PRD (1–2 Pages) | [docs/04-mini-prd.md](docs/04-mini-prd.md) | Skeleton |
| Evaluation Report | [docs/05-evaluation-report.md](docs/05-evaluation-report.md) | Complete |
| Reflection (Half Page) | [docs/06-reflection.md](docs/06-reflection.md) | Skeleton |

---

## Key Assumptions (To Be Confirmed & Refined)

1. **Simulated Channels by Default:** Instagram and Website leads arrive via normalized webhook endpoints / replay payloads; outbound follow-ups default to structured outbox logging (unless a live channel is configured).
2. **Clarifying Question Cap:** Maximum of **2** clarifying questions per qualification cycle; if the lead does not reply, scoring proceeds conservatively (downgraded confidence → Warm/Cold or Human Review rather than false-Hot).
3. **Hot-Lead Recall Protection:** Ambiguous leads with strong buying signals (named decision-maker + urgent timeline or clear project need) are protected from falling into Cold via low-confidence human handover rather than silent parking.
4. **Rate Limits:** Maximum automated outbound messages per lead enforced in CRM code (default: 3), with immediate hard block on `Opted-out`.
5. **Synthetic Data Only:** All test and evaluation payloads are 100% synthetic; PII is masked in application logs.

---

## Setup & Running

### 1. Install Dependencies & Configure Environment
```bash
pip install -r requirements.txt
copy .env.example .env
# Add GEMINI_API_KEY (or comma-separated GEMINI_API_KEYS for rotation) in .env
```

### 2. Run the Test Suite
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

### 4. Run the FastAPI Server
```bash
uvicorn src.api:app --reload --port 8000
```
Interactive API docs will be available at `http://127.0.0.1:8000/docs`.

---

## AI Coding Assistant Disclosure

- AI assistant usage (architecture planning, documentation scaffolding, code generation, and test drafting) is tracked transparently alongside human-reviewed design decisions in [docs/00-decisions-log.md](docs/00-decisions-log.md).
