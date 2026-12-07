"""Schema-validated Gemini qualification extractor with retry, JSON repair, and fallback."""

from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import dataclass
from typing import Protocol

from pydantic import ValidationError

from src.config import Settings, get_settings
from src.guardrails import PreCheckResult
from src.models import NormalizedLead, QualificationExtraction
from src.prompts import JSON_REPAIR_V1, get_prompt_spec


class ExtractionError(RuntimeError):
    """Raised when LLM extraction fails after retries and JSON repair."""


@dataclass
class ExtractionResult:
    extraction: QualificationExtraction
    model: str
    prompt_version: str
    latency_ms: float
    input_tokens: int
    output_tokens: int
    estimated_cost_usd: float
    repair_attempted: bool = False
    attempts: int = 1
    fallback_used: bool = False


class LeadExtractor(Protocol):
    def extract(
        self,
        lead: NormalizedLead,
        pre_check: PreCheckResult,
        prompt_version: str = "v2",
    ) -> ExtractionResult: ...


def _strip_json_fences(raw_text: str) -> str:
    text = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL | re.IGNORECASE)
    if fence_match:
        return fence_match.group(1).strip()
    brace_start = text.find("{")
    brace_end = text.rfind("}")
    if brace_start != -1 and brace_end > brace_start:
        return text[brace_start : brace_end + 1]
    return text


def _build_user_prompt(lead: NormalizedLead, pre_check: PreCheckResult) -> str:
    contact_lines = [
        f"source: {lead.source.value}",
        f"channel: {lead.channel_type.value}",
        f"name: {lead.contact.name or 'unknown'}",
        f"email_present: {bool(lead.contact.email)}",
        f"phone_present: {bool(lead.contact.phone)}",
        f"ig_handle: {lead.contact.ig_handle or 'none'}",
        f"company: {lead.contact.company or 'unknown'}",
        f"location: {lead.contact.location or 'unknown'}",
    ]
    return (
        "Metadata:\n"
        + "\n".join(contact_lines)
        + "\n\nLead Message:\n"
        + pre_check.framed_text
    )


class GeminiLeadExtractor:
    """Calls Gemini structured output API with multi-key rotation, timeout, retries, and JSON repair."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._clients: list = []
        self._key_idx = 0
        self._lock = threading.Lock()

    def _init_clients(self) -> list:
        if not self._clients:
            keys = self.settings.api_keys
            if not keys:
                raise ExtractionError("GEMINI_API_KEY / GEMINI_API_KEYS is not configured.")
            import google.genai as genai
            from google.genai import types

            self._clients = [
                genai.Client(
                    api_key=key,
                    http_options=types.HttpOptions(timeout=self.settings.llm_timeout_ms),
                )
                for key in keys
            ]
        return self._clients

    def _get_client(self):
        clients = self._init_clients()
        with self._lock:
            client = clients[self._key_idx % len(clients)]
            self._key_idx = (self._key_idx + 1) % len(clients)
            return client

    def _estimate_cost(self, input_tokens: int, output_tokens: int) -> float:
        return round(
            (input_tokens / 1_000_000) * self.settings.input_cost_per_1m_usd
            + (output_tokens / 1_000_000) * self.settings.output_cost_per_1m_usd,
            6,
        )

    def _call_gemini(
        self,
        system_instruction: str,
        user_prompt: str,
    ) -> tuple[str, int, int]:
        from google.genai import types

        client = self._get_client()
        response = client.models.generate_content(
            model=self.settings.gemini_model,
            contents=user_prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                temperature=0.1,
                response_mime_type="application/json",
                response_schema=QualificationExtraction,
                thinking_config=types.ThinkingConfig(thinking_budget=0),
            ),
        )
        raw_text = response.text or ""
        usage = getattr(response, "usage_metadata", None)
        in_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
        out_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
        return raw_text, in_tok, out_tok

    def _parse_or_repair(
        self,
        raw_text: str,
        in_tok: int,
        out_tok: int,
    ) -> tuple[QualificationExtraction, bool, int, int]:
        cleaned = _strip_json_fences(raw_text)
        try:
            data = json.loads(cleaned)
            return QualificationExtraction.model_validate(data), False, in_tok, out_tok
        except (json.JSONDecodeError, ValidationError) as parse_err:
            # Attempt a single targeted schema repair call
            repair_prompt = (
                f"Validation/JSON Error:\n{parse_err}\n\n"
                f"Malformed Output:\n{raw_text}"
            )
            repaired_raw, r_in, r_out = self._call_gemini(
                JSON_REPAIR_V1.system_instruction,
                repair_prompt,
            )
            repaired_clean = _strip_json_fences(repaired_raw)
            data = json.loads(repaired_clean)
            validated = QualificationExtraction.model_validate(data)
            return validated, True, in_tok + r_in, out_tok + r_out

    def extract(
        self,
        lead: NormalizedLead,
        pre_check: PreCheckResult,
        prompt_version: str = "v2",
    ) -> ExtractionResult:
        spec = get_prompt_spec(prompt_version)
        user_prompt = _build_user_prompt(lead, pre_check)

        start = time.perf_counter()
        last_error: Exception | None = None
        key_count = max(1, len(self.settings.api_keys))
        max_attempts = max(1, self.settings.llm_max_retries + 1, key_count)

        for attempt in range(1, max_attempts + 1):
            try:
                raw_text, in_tok, out_tok = self._call_gemini(spec.system_instruction, user_prompt)
                extraction, repaired, total_in, total_out = self._parse_or_repair(
                    raw_text, in_tok, out_tok
                )
                latency_ms = round((time.perf_counter() - start) * 1000, 2)
                return ExtractionResult(
                    extraction=extraction,
                    model=self.settings.gemini_model,
                    prompt_version=spec.version,
                    latency_ms=latency_ms,
                    input_tokens=total_in,
                    output_tokens=total_out,
                    estimated_cost_usd=self._estimate_cost(total_in, total_out),
                    repair_attempted=repaired,
                    attempts=attempt,
                    fallback_used=False,
                )
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                if attempt < max_attempts:
                    err_str = str(exc).lower()
                    if "429" in err_str or "resource_exhausted" in err_str or "quota" in err_str:
                        # Rotate immediately to the next API key before applying backoff
                        if key_count > 1 and attempt < key_count:
                            time.sleep(0.1)
                        else:
                            time.sleep(min(15.0, 4.0 * (attempt - key_count + 1)))
                    else:
                        time.sleep(0.5 * attempt)

        raise ExtractionError(
            f"Gemini extraction failed after {max_attempts} attempts: {last_error}"
        )


class RuleBasedFallbackExtractor:
    """Deterministic fallback extractor used for offline tests and LLM outage resilience."""

    _NEGATED_URGENT_RE = re.compile(r"\bno\s+(?:urgent|active\s+project|rush)\b", re.I)
    _URGENT_RE = re.compile(r"\b(asap|urgent|this week|this month|immediately|jaldi|turant|next week)\b", re.I)
    _NEAR_RE = re.compile(r"\b(next month|\d+(?:-\d+)?\s+months?|few months|quarter|soon|next quarter)\b", re.I)
    _EXPLORE_RE = re.compile(r"\b(just browsing|exploring|someday|maybe later|bas dekh|future|no urgent|no active project)\b", re.I)
    _BUDGET_CLEAR_RE = re.compile(r"(\$\s?\d[\d,k]*|\b\d+\s?(?:k|l|lac|lakh|lakhs|inr|usd)\b)", re.I)
    _BUDGET_ROUGH_RE = re.compile(
        r"\b(budget\s+(?:depends|is\s+flexible|flexible|around|approx)|approx\s+budget|flexible\s+budget|kitna|rough\s+estimates?)\b",
        re.I,
    )
    _DECISION_MAKER_RE = re.compile(r"\b(founder|co-founder|cofounder|ceo|cto|owner|director|vp|head of|we run a)\b", re.I)
    _INFLUENCER_RE = re.compile(r"\b(marketing manager|project manager|ops manager|product manager)\b", re.I)
    _STUDENT_SPAM_RE = re.compile(
        r"\b(college|university|btech|final year|assignment|homework|internship|job opening|seo backlink|guest post|crypto)\b",
        re.I,
    )
    _IN_SCOPE_RE = re.compile(
        r"\b(website|web app|mobile app|ai|chatbot|automation|crm|workflow|agent|saas|mvp|dashboard|ecommerce|portal|banwana|banwani)\b",
        re.I,
    )
    _EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
    _PHONE_RE = re.compile(r"(?:\+?\d[\d\s\-]{7,}\d)")

    def extract(
        self,
        lead: NormalizedLead,
        pre_check: PreCheckResult,
        prompt_version: str = "fallback-v1",
    ) -> ExtractionResult:
        start = time.perf_counter()
        text = lead.raw_text

        is_student_spam = bool(self._STUDENT_SPAM_RE.search(text))
        is_in_scope = bool(self._IN_SCOPE_RE.search(text))

        if is_student_spam:
            need_clarity = "student_or_spam"
        elif is_in_scope:
            need_clarity = "clear_in_scope"
        elif len(text.split()) <= 4:
            need_clarity = "vague_in_scope"
        else:
            need_clarity = "out_of_scope"

        if self._EXPLORE_RE.search(text):
            timeline_urgency = "exploratory"
        elif self._URGENT_RE.search(text) and not self._NEGATED_URGENT_RE.search(text):
            timeline_urgency = "immediate"
        elif self._NEAR_RE.search(text):
            timeline_urgency = "near_term"
        else:
            timeline_urgency = "missing"

        budget_match = self._BUDGET_CLEAR_RE.search(text)
        if budget_match:
            budget_clarity = "clear_viable"
            budget_raw = budget_match.group(0)
        elif self._BUDGET_ROUGH_RE.search(text):
            budget_clarity = "rough_or_flexible"
            budget_raw = "rough/flexible"
        else:
            budget_clarity = "missing"
            budget_raw = None

        if is_student_spam:
            authority = "student_or_researcher"
        elif self._DECISION_MAKER_RE.search(text):
            authority = "decision_maker"
        elif self._INFLUENCER_RE.search(text):
            authority = "influencer"
        else:
            authority = "unknown"

        email_match = self._EMAIL_RE.search(text)
        phone_match = self._PHONE_RE.search(text)

        missing = []
        questions = []
        if need_clarity == "vague_in_scope":
            missing.append("need")
            questions.append("Could you share a brief overview of what you want to build?")
        if budget_clarity == "missing" and not is_student_spam:
            missing.append("budget")
            questions.append("Do you have an approximate budget range in mind for this project?")
        if timeline_urgency == "missing" and not is_student_spam:
            missing.append("timeline")
            questions.append("What is your target launch or kick-off timeline?")

        confidence = 0.45 if (need_clarity == "vague_in_scope" and len(text.split()) <= 4) else 0.78
        extraction = QualificationExtraction(
            need_summary=text[:120],
            need_clarity=need_clarity,  # type: ignore[arg-type]
            budget_raw=budget_raw,
            budget_clarity=budget_clarity,  # type: ignore[arg-type]
            timeline_raw=timeline_urgency if timeline_urgency != "missing" else None,
            timeline_urgency=timeline_urgency,  # type: ignore[arg-type]
            decision_maker_authority=authority,  # type: ignore[arg-type]
            is_named_contact=bool(lead.contact.name),
            company=lead.contact.company,
            location=lead.contact.location,
            extracted_email=email_match.group(0) if email_match else None,
            extracted_phone=phone_match.group(0) if phone_match else None,
            evidence_quotes=[text[:120]],
            missing_critical_fields=missing,
            clarifying_questions=questions[:2],
            is_sensitive=pre_check.is_sensitive,
            sensitive_category=pre_check.sensitive_category,
            is_opt_out=pre_check.is_opt_out,
            prompt_injection_detected=pre_check.prompt_injection_detected,
            extraction_confidence=confidence,
        )
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        return ExtractionResult(
            extraction=extraction,
            model="deterministic-fallback",
            prompt_version=prompt_version,
            latency_ms=latency_ms,
            input_tokens=0,
            output_tokens=0,
            estimated_cost_usd=0.0,
            repair_attempted=False,
            attempts=1,
            fallback_used=True,
        )
