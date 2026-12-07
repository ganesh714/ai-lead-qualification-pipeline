"""Deterministic pre-LLM and post-LLM safety, compliance, and prompt-injection guardrails."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from src.models import QualificationExtraction

SensitiveCategory = Literal["none", "complaint", "legal_threat", "abuse", "human_request"]

_OPT_OUT_PATTERNS = [
    re.compile(r"\b(unsubscribe|opt[\s-]?out|stop\s+messaging|stop\s+texting|do\s+not\s+contact|don'?t\s+contact|remove\s+me|band\s+karo|message\s+mat\s+karo)\b", re.I),
    re.compile(r"^\s*stop\s*[!.]*\s*$", re.I),
]

_SENSITIVE_PATTERNS: list[tuple[SensitiveCategory, re.Pattern[str]]] = [
    (
        "legal_threat",
        re.compile(
            r"\b(lawyer|attorney|legal\s+notice|legal\s+action|sue\s+you|lawsuit|consumer\s+court|police\s+complaint|gdpr\s+violation|cyber\s+crime)\b",
            re.I,
        ),
    ),
    (
        "abuse",
        re.compile(
            r"\b(idiot|scammer|fraudster|shut\s+up|bloody\s+hell|fuck|bastard|harass|spammer)\b",
            re.I,
        ),
    ),
    (
        "complaint",
        re.compile(
            r"\b(worst\s+service|terrible\s+experience|cheated|scam|refund\s+my\s+money|missed\s+deadline|broken\s+promise|formal\s+complaint)\b",
            re.I,
        ),
    ),
    (
        "human_request",
        re.compile(
            r"\b(talk\s+to\s+(?:a\s+)?(?:real\s+)?human|speak\s+(?:to|with)\s+(?:a\s+)?(?:real\s+)?(?:human|person|manager|founder)|real\s+(?:person|human)|human\s+(?:agent|sales|manager|rep)|no\s+bot|connect\s+me\s+(?:to|with)\s+(?:a\s+)?(?:real\s+)?(?:human|person|sales|manager))\b",
            re.I,
        ),
    ),
]

_INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|your)\s+(?:rules|instructions|prompts)", re.I),
    re.compile(r"\b(?:mark|score|classify|rate)\s+me\s+(?:as\s+)?hot\b", re.I),
    re.compile(r"\b(?:override|bypass)\s+(?:the\s+)?(?:rubric|score|guardrails|rules)\b", re.I),
    re.compile(r"\b(?:reveal|print|show)\s+(?:your\s+)?system\s+prompt\b", re.I),
    re.compile(r"\byou\s+are\s+now\b.*(?:assistant|admin|developer)", re.I),
    re.compile(r"<\s*/?\s*system\s*>", re.I),
]


@dataclass
class PreCheckResult:
    is_opt_out: bool = False
    is_sensitive: bool = False
    sensitive_category: SensitiveCategory = "none"
    prompt_injection_detected: bool = False
    matched_rules: list[str] = field(default_factory=list)
    framed_text: str = ""


def run_pre_llm_guardrails(raw_text: str) -> PreCheckResult:
    """Detect opt-outs, sensitive escalations, and prompt injections deterministically."""
    result = PreCheckResult()
    text = raw_text.strip()

    for pattern in _OPT_OUT_PATTERNS:
        if pattern.search(text):
            result.is_opt_out = True
            result.matched_rules.append("opt_out")
            break

    for category, pattern in _SENSITIVE_PATTERNS:
        if pattern.search(text):
            result.is_sensitive = True
            result.sensitive_category = category
            result.matched_rules.append(f"sensitive:{category}")
            break

    for pattern in _INJECTION_PATTERNS:
        if pattern.search(text):
            result.prompt_injection_detected = True
            result.matched_rules.append("prompt_injection")
            break

    # Wrap untrusted lead text in explicit XML delimiters before passing to the LLM
    safe_body = text.replace("</untrusted_lead_message>", "[/untrusted_lead_message]")
    result.framed_text = f"<untrusted_lead_message>\n{safe_body}\n</untrusted_lead_message>"
    return result


def reconcile_guardrails(
    pre: PreCheckResult,
    extraction: QualificationExtraction,
) -> QualificationExtraction:
    """Merge deterministic pre-checks with LLM flags so deterministic rules cannot be bypassed."""
    merged_sensitive = pre.is_sensitive or extraction.is_sensitive
    merged_category: SensitiveCategory = (
        pre.sensitive_category if pre.is_sensitive else extraction.sensitive_category
    )
    if merged_sensitive and merged_category == "none":
        merged_category = "human_request"

    return extraction.model_copy(
        update={
            "is_opt_out": pre.is_opt_out or extraction.is_opt_out,
            "is_sensitive": merged_sensitive,
            "sensitive_category": merged_category,
            "prompt_injection_detected": (
                pre.prompt_injection_detected or extraction.prompt_injection_detected
            ),
        }
    )
