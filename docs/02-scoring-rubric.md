# 02 · Lead Scoring Rubric (One-Page Specification)

## 1. Why This Rubric Fits a Small Technology-Services Business
For a small tech-services agency, **missing a ready-to-buy prospect (false negative on Hot)** costs an entire project contract, whereas reviewing an extra borderline enquiry is cheap. Therefore, this rubric:
1. Separates **signal extraction** (LLM) from **point math** (deterministic Python in `src/scorer.py`) so scores are auditable and immune to prompt injection.
2. Weights **clear service need + timeline urgency** above budget alone—many founders message via Instagram DM before finalizing a formal budget range.
3. Enforces a **disqualifier cap** on students, job-seekers, spam, and out-of-scope requests so polite messages with contact info never clutter sales calls.

---

## 2. Weighted Signals (0–100 Scale)

| Signal | Category Values | Points | Max |
|---|---|---:|---:|
| **Need & Service Fit** | `clear_in_scope` (web, mobile, AI, automation, CRM) | 30 | **30** |
| | `vague_in_scope` ("need tech help / website") | 15 | |
| | `out_of_scope` / `student_or_spam` | 0 | |
| **Timeline / Urgency** | `immediate` (this week / this month / ASAP) | 25 | **25** |
| | `near_term` (1–3 months / next quarter) | 15 | |
| | `exploratory` (no rush / future idea) | 5 | |
| | `missing` | 0 | |
| **Budget Clarity & Fit** | `clear_viable` (stated project budget / retainer) | 20 | **20** |
| | `rough_or_flexible` ("depends on scope / open") | 10 | |
| | `low_or_unwilling` / `missing` | 0 | |
| **Decision-Maker Authority** | `decision_maker` (Founder, CEO, CTO, Business Owner, Head) | 15 | **15** |
| | `influencer` (PM, Marketing/Ops team evaluating vendors) | 8 | |
| | `student_or_researcher` / `unknown` | 0 | |
| **Contactability & Context** | Direct email/phone **AND** company name | 10 | **10** |
| | Direct email/phone **OR** company name | 5 | |
| | Neither | 0 | |

**Hard Disqualifier Cap:** If `need_clarity` is `out_of_scope` / `student_or_spam` OR `decision_maker_authority` is `student_or_researcher`, the total score is capped at **25 (`Cold`)**.

---

## 3. Classification Thresholds & Routing

| Tier | Score Range | Primary Automated Action | Status Flow |
|---|---|---|---|
| **Hot** | `65 – 100` | Trigger constrained consultation-booking conversation (Teams / Google Meet slots) | `Scored → Follow-up Sent` |
| **Warm** | `35 – 64` | Ask up to **2 clarifying questions** (if info missing) or send personalized value follow-up | `Scored → Follow-up Sent` |
| **Cold** | `0 – 34` | Low-touch nurture note or park without sales escalation | `Scored → Closed` (or `Follow-up Sent` nurture) |

---

## 4. Confidence Calibration, Missing Info & Guardrail Overrides

- **Low-Confidence Gate (`confidence < 0.60`):** Non-disqualified leads with ambiguous, single-line, or contradictory signals bypass auto-nurture and go straight to **`Handed Over`** for human review.
- **Hot-Lead Recall Protection:** An in-scope lead with `immediate` urgency scoring `50–64` (e.g., founder didn't mention budget yet) is never passively parked—it triggers targeted clarification (`ask_clarifying`) or `human_handover` if clarification was already asked.
- **Unanswered Clarification Policy:** If clarifying questions receive no reply (`unanswered_followup=True`), confidence drops by `0.12` and multi-missing-field scores are conservatively capped at `45` (`Warm`), preventing false-Hot calendar bookings.
- **Immediate Safety Overrides (Pre-Score):**
  - **Opt-out** (`"stop"`, `"unsubscribe"`) → Immediate `Opted-out` (terminal; all messaging blocked in code).
  - **Sensitive** (`complaint`, `legal_threat`, `abuse`, `human_request`) → Immediate `Handed Over` to `human-sales`.
