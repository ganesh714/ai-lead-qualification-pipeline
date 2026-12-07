# 06 · Reflection (Deliverable 8)

## 1. Current Limitations
1. **Synthetic Evaluation Scope:** All 36 test events were authored synthetically; real Instagram DMs contain richer thread context (voice-note transcripts, images/reels shared without captions, and multi-day replies).
2. **Simulated Channel Delivery:** Webhooks and outbound sends are persisted to SQLite (`outbox_messages`) rather than connected to live Meta Graph API or SMTP/WhatsApp Business sandboxes.
3. **Single-Turn Context Merging:** While cross-channel deduplication merges contact identity and logs activity history, multi-turn follow-up replies do not yet feed prior extracted `need_summary` back into the prompt when a second message contains only `"budget is 3L"`.
4. **Static Rubric Weights:** Signal weights (`30/25/20/15/10`) are hand-calibrated for a general tech-services agency rather than tuned per service line (e.g., high-ticket enterprise AI vs. smaller marketing sites).

---

## 2. Observed Latency & Cost Profile
From the live `gemini-2.5-flash` evaluation (`v2`, `thinking_budget=0`, 5-key rotation, `0` fallbacks):
- **Latency:** **1,319.9 ms** average (`1,764.1 ms` p95) per lead — comfortably sub-2-second speed-to-lead, while sensitive/opt-out guardrails short-circuit deterministically in **< 5 ms**.
- **Cost:** **\$0.000295** average per lead (`29,917` input + `9,738` output tokens across 35 LLM-evaluated events = **\$0.0103** total). At 1,000 inbound leads/month, LLM inference costs roughly **\$0.30/month**.
- **Prompt Trade-off (`v1` vs `v2`):** Moving from `v1` to `v2` added `+\$0.000098` per lead and `+4.3 ms` average latency while eliminating all ambiguous-lead and Hinglish routing errors (`85.7% → 100.0%` routing correctness).

---

## 3. What I Would Do Next
1. **Live Channel Adapters & Thread Memory:** Connect real Meta Instagram Graph API + WhatsApp Cloud / SMTP adapters behind a clean `DeliveryAdapter` interface, and pass the last 3 messages of conversation history into `qualify_extract_v2` on multi-turn replies.
2. **Closed-Loop Outcome Feedback:** Add `won` / `lost` / `spam` disposition buttons for `human-sales` in the CRM dashboard so actual deal outcomes periodically recalibrate rubric weights and thresholds (`Hot >= 65`).
3. **Production Observability & Postgres Migration:** Swap SQLite for Supabase/Postgres via the existing repository boundary and export OpenTelemetry / Langfuse traces for production latency and drift monitoring.
