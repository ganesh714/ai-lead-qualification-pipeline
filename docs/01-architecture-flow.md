# 01 · Architecture & Workflow Diagram (Deliverable 2)

## 1. High-Level Flow (At a Glance)

```text
IG Webhook       ──┐
                   ├──▶ Normalizer ──▶ Idempotency Key (IK) Check
Website Webhook  ──┘                     ├── Yes ──▶ Return Cached Result
                                         └── No  ──▶ Cross-Channel Deduplication (CCD)
                                                       ├── Yes ──▶ Merge onto Existing Lead ──┐
                                                       └── No  ──▶ Create New CRM Lead      ──┴──▶ Opt-Out & Safety Guard
                                                                                                     ├── Opt-out / Sensitive ──▶ Stop / Human Handover
                                                                                                     └── Pass ──▶ Extractor (Heart of Flow)
                                                                                                                    └──▶ Score (Deterministic 0-100)
                                                                                                                           └──▶ Routing (Book / Clarify / Follow-up / Park / Handover)
```

```mermaid
flowchart LR
    IG["IG Webhook"] --> NORM["Normalizer"]
    WEB["Website Webhook"] --> NORM
    NORM --> IK{"IK Check"}
    IK -- Yes --> RET["Return Cached"]
    IK -- No --> CCD{"Cross-Channel Dedup"}
    CCD -- Yes --> MERGE["Merge Lead"] --> GUARD{"Opt-Out & Guard"}
    CCD -- No --> NEWL["New Lead"] --> GUARD
    GUARD -- "Opt-out / Sensitive" --> ESC["Stop / Handover"]
    GUARD -- Pass --> EXT["Extractor (Heart of Flow)"]
    EXT --> SCORE["Score (0-100)"]
    SCORE --> ROUTE["Routing"]
```

---

## 2. Detailed End-to-End Agentic Workflow (Failure Paths, Retries & DLQ)

```mermaid
flowchart TD
    IG["Instagram Webhook (DM, Comment, Lead Form)"] --> NORM["Normaliser (Unified Schema + Idempotency Key)"]
    WEB["Website Form Webhook"] --> NORM

    NORM --> IDEM{"Idempotency Cache Hit?"}
    IDEM -- Yes --> REPLAY["Return Cached Outcome (Zero Duplicate Writes/Sends)"]
    IDEM -- No --> DEDUP["SQLite CRM Dedup (Match Email, Phone, or IG Handle)"]

    DEDUP --> OPTOUT_PRE{"Prior Opted-out OR Opt-out Phrase?"}
    OPTOUT_PRE -- Yes --> STOP["Set Opted-out Terminal State (Block Messaging)"]

    OPTOUT_PRE -- No --> SENS_PRE{"Pre-LLM Sensitive Trigger (Legal, Abuse, Complaint, Human Request)?"}
    SENS_PRE -- Yes --> HANDOVER["Transition to Handed Over (human-sales Owner)"]

    SENS_PRE -- No --> FRAMING["Wrap Text in Untrusted XML Tags + Injection Check"]
    FRAMING --> LLM["Gemini 2.5 Flash Structured Extractor (Multi-Key Rotation + 15s Timeout)"]

    LLM -- Valid JSON --> SCORE["Deterministic Weighted Scorer (0-100 Rubric + Disqualifier Cap + Hot Recall Guard)"]
    LLM -- Malformed JSON --> REPAIR["Targeted JSON Repair Call (json_repair_v1)"]
    REPAIR -- Valid JSON --> SCORE
    LLM -- Timeout or Quota After Retries --> DLQ["Enqueue Error Queue (DLQ) + Deterministic Fallback Extractor"]
    REPAIR -- Still Invalid --> DLQ
    DLQ --> SCORE

    SCORE --> ROUTE{"Deterministic Router"}
    ROUTE -- "Low Confidence (< 0.60) or Sensitive" --> HANDOVER
    ROUTE -- "Hot (>= 65)" --> HOT_ACT["Approved Template hot_booking_v1 (Meet/Teams Slots)"]
    ROUTE -- "Warm + Missing Info (or Urgent 50-64)" --> CLARIFY["Approved Template clarify_missing_v1 (Max 2 Questions)"]
    ROUTE -- "Warm (No Missing Info / Unanswered)" --> WARM_ACT["Approved Template warm_followup_v1"]
    ROUTE -- "Cold (< 35)" --> COLD_ACT["Park Lead (Closed Low-Touch Bucket)"]

    HOT_ACT --> CAP{"Rate Limit (< 3) & Not Opted-out?"}
    CLARIFY --> CAP
    WARM_ACT --> CAP
    CAP -- Pass --> OUTBOX["Persist Outbox Message + Transition Follow-up Sent"]
    CAP -- Exceeded / Failure --> DLQ_DELIV["Enqueue DLQ + Escalate to Handed Over"]

    OUTBOX --> AUDIT["Write PII-Masked Audit Log + Save Idempotency Key"]
    HANDOVER --> AUDIT
    COLD_ACT --> AUDIT
    STOP --> AUDIT
```

---

## 3. Code-Enforced Lead Status State Machine (`src/state_machine.py`)

Transitions are validated strictly in Python (`ALLOWED_TRANSITIONS`), raising `InvalidTransitionError` on any illegal jump. Prompts never control state changes.

```mermaid
stateDiagram-v2
    [*] --> New
    New --> Qualifying: Start extraction
    New --> Handed_Over: Immediate sensitive escalation
    New --> Opted_out: Opt-out phrase detected

    Qualifying --> Scored: Rubric calculation complete
    Qualifying --> Handed_Over: Sensitive flag or delivery error
    Qualifying --> Opted_out: Opt-out detected

    Scored --> Follow_up_Sent: Approved template sent (count < 3)
    Scored --> Handed_Over: Low confidence (< 0.60) or Hot-recall guard
    Scored --> Closed: Cold lead parked
    Scored --> Opted_out: Opt-out detected

    Follow_up_Sent --> Qualifying: Lead replies or No-Reply rescore
    Follow_up_Sent --> Handed_Over: Rate limit reached (>= 3) or escalation
    Follow_up_Sent --> Closed: Deal won/lost or parked
    Follow_up_Sent --> Opted_out: Lead replies STOP

    Handed_Over --> Closed: Human sales resolves lead
    Handed_Over --> Opted_out: Lead opts out

    Closed --> Qualifying: Re-engagement event
    Closed --> Opted_out: Opt-out request

    Opted_out --> [*]
```

---

## 4. Reliability & Failure Paths Summary

| Failure Mode | Code Mitigation (`src/extractor.py`, `src/crm.py`, `src/pipeline.py`) |
|---|---|
| **Repeated Webhook** | `processed_idempotency` primary-key table returns cached outcome with zero duplicate CRM writes or follow-ups. |
| **Cross-Channel Duplicate** | Normalized email, trailing-10-digit phone, and lowercase IG handle merge into a single `LeadRecord` and enrich `sources_seen` + `activity_history`. |
| **LLM 429 Rate Limit / Timeout** | `15,000 ms` HTTP timeout, round-robin 5-key rotation, immediate key switch on `429`, exponential backoff, then DLQ enqueue + `RuleBasedFallbackExtractor`. |
| **Malformed LLM Output** | Fence stripping + `QualificationExtraction.model_validate()`, followed by targeted `json_repair_v1` call before retry/DLQ. |
| **SQLite Write Contention** | WAL mode + `_with_retry()` wrapper (`CRMWriteError` escalation). |
| **DLQ Recovery** | Inspect pending failures at `GET /dlq` and replay cleanly via `POST /dlq/{dlq_id}/replay`. |
