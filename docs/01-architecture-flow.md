# 01 · Architecture & Workflow Diagram

> **Deliverable 2** — To be completed in **Step 5** once the pipeline implementation is finalized.

## Planned Contents
1. End-to-end Mermaid flowchart:
   - Sources (Instagram DM/Comment/Lead Form, Website Form)
   - Normalisation & Idempotency Gate
   - Cross-Channel Deduplication
   - Pre-LLM Guardrails (Opt-out & Immediate Sensitive Escalation)
   - LLM Qualification Extractor (Retry + JSON Repair + DLQ Fallback)
   - Deterministic Rubric Scorer & Confidence Gate
   - Routing (`Hot` → Meet/Teams Booking, `Warm` → Personalised Follow-up, `Cold` → Nurture/Park, `Low Confidence / Sensitive` → Human Handover)
2. Code-Enforced Status State Machine Diagram (`stateDiagram-v2`)
3. Failure & Error Queue (DLQ) Paths
