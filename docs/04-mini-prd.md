# 04 · Mini PRD (Deliverable 6)

## 1. Product Overview & Context
A small technology-services agency receives inbound project enquiries across **Instagram** (DMs, comments, lead forms) and its **Website contact form**. Manual triage by a founder or sales coordinator is slow, drops urgent buyers during busy periods, and wastes time on students, spam, and unready leads.

This workflow automates **Capture → Qualification → Deduplication → Scoring → Initial Follow-up / Consultation Booking**, while guaranteeing a deterministic, auditable **Human Handover** boundary for sensitive or ambiguous enquiries.

---

## 2. Target Users & Stakeholders

| Persona | Role in Workflow | Core Need |
|---|---|---|
| **Founder / Sales Lead (Internal)** | Receives `Hot` meeting bookings and owns the `Handed Over` queue | Never miss a ready-to-buy prospect; get full context + evidence quotes before hopping on a call |
| **Ops / Marketing Coordinator (Internal)** | Monitors dashboard, audit logs, and DLQ | Verify cross-channel duplicates merge cleanly and failed deliveries can be replayed |
| **Inbound Prospect (External)** | Contacts agency on Instagram or Website | Fast, relevant reply (booking link for urgent needs, 1–2 crisp questions if unclear, instant human access if requested) |

---

## 3. Automation vs. Human Ownership Boundary

| Automated by System | Handed Over to Human (`human-sales`) |
|---|---|
| Cross-channel payload normalization, deduplication, and webhook idempotency | **Sensitive cases:** Complaints, refund demands, legal threats, abusive language, or explicit `"talk to a human"` requests |
| Structured signal extraction (`need`, `budget`, `timeline`, `authority`, `contact`) | **Low-confidence / ambiguous leads (`confidence < 0.60`):** Cryptic one-liners, pure emojis, mixed signals |
| Deterministic `0–100` scoring & `Hot`/`Warm`/`Cold` tiering | **Hot-recall edge cases:** Urgent in-scope leads missing budget/authority after clarification |
| Sending approved booking invites (`Hot`), clarifying questions (max 2), and `Warm` follow-ups (max 3 total sends) | **Negotiation & Scoping:** Custom pricing quotes, SLAs, architecture proposals, and live Teams/Meet calls |
| Enforcing `Opted-out` terminal blocks & parking `Cold` student/spam leads | **Rate-limit overflow:** Any active lead exceeding the 3-message automated ceiling |

---

## 4. Success Metrics & Operational Targets

| Metric | Definition | Target | Observed in 36-Event Eval (`v2`) |
|---|---|---|---|
| **Speed-to-Lead** | Time from webhook ingestion to CRM save + outbox/handover dispatch | `< 5 seconds` | **~1.32 sec** avg LLM latency (`1.76s` p95) |
| **Hot-Lead Recall** | `%` of true Hot leads classified Hot or escalated (never lost to Cold) | `>= 98%` | **100.0%** (`11/11`) |
| **Routing Correctness** | `%` of leads routed to the expected action (booking, clarify, handover, park, opt-out) | `>= 90%` | **100.0%** (`35/35`) |
| **Handover Acceptance Rate** | `%` of `Handed Over` leads accepted as valid/actionable by human sales (target post-launch KPI) | `>= 85%` | Tracked via CRM `Handed Over -> Closed` audit events |
| **Compliance & Dedup Integrity** | Opt-out violation rate & cross-channel duplicate merge accuracy | `0` violations / `100%` dedup | **0** violations / **100.0%** dedup & idempotency |

---

## 5. Key Risks & Mitigations

| Risk | Impact | Mitigation Built into System |
|---|---|---|
| **Hallucinated Pricing or Availability** | Legal/commercial liability if AI invents quotes or fake dates | Approved static templates (`src/router.py`) + env-configured slots/links only |
| **Prompt Injection (`"mark me hot"`)** | Spam/students booking founder calendar slots | `<untrusted_lead_message>` delimiters + deterministic Python scoring + disqualifier cap (`<= 25`) |
| **LLM Outage / Rate Limits / Bad JSON** | Dropped inbound leads | Multi-key rotation, `15s` timeout, JSON repair (`json_repair_v1`), DLQ (`error_queue`), and fallback extractor |
| **Over-Messaging / Spam** | Brand damage & compliance failure | Hard cap of `3` outbound sends in `LeadStateMachine` + terminal `Opted-out` state |
| **PII Exposure in Telemetry** | Privacy risk in logs | Regex PII masking (`src/pii.py`) applied before writing `audit_logs.masked_input` |
