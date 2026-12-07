# 03 · Prompt Pack & Schemas

> **Deliverable 3** — To be finalized across **Step 2–5**.

## Planned Contents
1. **Versioned Prompts:**
   - `qualify_extract_v1` (baseline zero-shot structured extraction)
   - `qualify_extract_v2` (few-shot + Hinglish/noisy normalization + injection-hardened system boundary)
   - `followup_constrain_v1` (template-constrained personalization without price/availability hallucination)
2. **Pydantic / JSON Schemas:** Request, normalised lead, extracted qualification schema, scoring output, audit log schema.
3. **Design Notes:** Prompt-injection isolation, JSON repair prompt/logic, and why scoring math lives outside prompts.
