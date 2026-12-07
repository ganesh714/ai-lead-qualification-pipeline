# Documentation Index

This folder contains all project architecture notes, chronological design decisions ("events"), and written deliverables for the **Prewise AI Engineer Assignment**.

## Files

| File | Purpose | Assignment Deliverable | Status |
|---|---|---|---|
| [00-decisions-log.md](00-decisions-log.md) | Chronological log of project events, stack choices, trade-offs, and rubric alignment | Walkthrough preparation & README assumptions | Active |
| [01-architecture-flow.md](01-architecture-flow.md) | End-to-end flow diagram, status state machine, and retry/DLQ failure paths | Deliverable 2: Workflow diagram | Complete |
| [02-scoring-rubric.md](02-scoring-rubric.md) | Hot / Warm / Cold signal weights, thresholds, and confidence calibration | Deliverable 4: Scoring rubric | Complete |
| [03-prompt-pack.md](03-prompt-pack.md) | Versioned prompts (`v1`, `v2`), Pydantic/JSON schemas, and injection defense notes | Deliverable 3: Prompt pack | Complete |
| [04-mini-prd.md](04-mini-prd.md) | Target users, human-vs-AI boundaries, KPIs, and risk mitigation | Deliverable 6: Mini PRD | Complete |
| [05-evaluation-report.md](05-evaluation-report.md) | 30+ synthetic lead dataset breakdown, confusion matrix, variant comparison, failure analysis | Deliverable 5: Evaluation report | Complete |
| [06-reflection.md](06-reflection.md) | Known limitations, latency/cost profile, and production roadmap | Deliverable 8: Reflection | Complete |
| [07-demo-script.md](07-demo-script.md) | 3–5 min video recording script & 30-min walkthrough Q&A cheat sheet | Deliverable 7: Demo video guide | Complete |

## Build Cadence (3–4 Hour Plan)

- **Step 1:** Foundation, `README.md`, `docs/` structure, and `00-decisions-log.md` *(Done)*
- **Step 2:** Data schemas, state machine, and `02-scoring-rubric.md` *(Done)*
- **Step 3:** Core Python/FastAPI pipeline, CRM, guardrails, and tests *(Done)*
- **Step 4:** 30+ lead evaluation harness, 2-variant comparison, and `05-evaluation-report.md` *(Done)*
- **Step 5:** Demo dashboard + complete `01`, `03`, `04`, `06` docs *(Done)*
- **Step 6:** End-to-end live verification + 3–5 min demo video script *(Done)*
