"""Canonical Pydantic data contracts for inbound leads, extraction, scoring, CRM, and logs."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from typing import Any, Literal, Optional
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator


def utc_now() -> datetime:
    """Return a timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


class LeadSource(StrEnum):
    INSTAGRAM = "instagram"
    WEBSITE = "website"


class ChannelType(StrEnum):
    IG_DM = "ig_dm"
    IG_COMMENT = "ig_comment"
    IG_LEAD_FORM = "ig_lead_form"
    WEBSITE_FORM = "website_form"


class LeadStatus(StrEnum):
    NEW = "New"
    QUALIFYING = "Qualifying"
    SCORED = "Scored"
    FOLLOW_UP_SENT = "Follow-up Sent"
    HANDED_OVER = "Handed Over"
    CLOSED = "Closed"
    OPTED_OUT = "Opted-out"


class ScoreLabel(StrEnum):
    HOT = "Hot"
    WARM = "Warm"
    COLD = "Cold"


class RoutingAction(StrEnum):
    BOOK_CONSULTATION = "book_consultation"
    ASK_CLARIFYING = "ask_clarifying"
    SEND_FOLLOWUP = "send_followup"
    NURTURE_OR_PARK = "nurture_or_park"
    HUMAN_HANDOVER = "human_handover"
    STOP_OPTED_OUT = "stop_opted_out"


class InstagramLeadPayload(BaseModel):
    """Inbound payload simulating Instagram DM, comment, or lead form webhook."""

    channel_type: Literal["ig_dm", "ig_comment", "ig_lead_form"] = "ig_dm"
    message_id: str = Field(..., min_length=1)
    sender_id: str = Field(..., min_length=1)
    ig_handle: Optional[str] = None
    full_name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    text: str = Field(..., min_length=1)
    timestamp: datetime = Field(default_factory=utc_now)
    metadata: dict[str, Any] = Field(default_factory=dict)


class WebsiteLeadPayload(BaseModel):
    """Inbound payload simulating a website contact / quote request form."""

    submission_id: str = Field(..., min_length=1)
    name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    company: Optional[str] = None
    location: Optional[str] = None
    service_interest: Optional[str] = None
    budget_text: Optional[str] = None
    timeline_text: Optional[str] = None
    message: str = Field(..., min_length=1)
    timestamp: datetime = Field(default_factory=utc_now)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ContactDetails(BaseModel):
    """Normalized contact identity fields used for cross-channel deduplication."""

    name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    ig_handle: Optional[str] = None
    company: Optional[str] = None
    location: Optional[str] = None


class NormalizedLead(BaseModel):
    """Unified internal lead representation across Instagram and Website sources."""

    source: LeadSource
    channel_type: ChannelType
    external_id: str
    idempotency_key: str
    contact: ContactDetails
    raw_text: str
    received_at: datetime = Field(default_factory=utc_now)
    metadata: dict[str, Any] = Field(default_factory=dict)


class QualificationExtraction(BaseModel):
    """Schema-validated LLM extraction output (signals only; never final score)."""

    need_summary: str = Field(..., description="Short factual summary of the requested service or message.")
    need_clarity: Literal["clear_in_scope", "vague_in_scope", "out_of_scope", "student_or_spam"]
    budget_raw: Optional[str] = None
    budget_clarity: Literal["clear_viable", "rough_or_flexible", "low_or_unwilling", "missing"]
    timeline_raw: Optional[str] = None
    timeline_urgency: Literal["immediate", "near_term", "exploratory", "missing"]
    decision_maker_role: Optional[str] = None
    decision_maker_authority: Literal["decision_maker", "influencer", "student_or_researcher", "unknown"]
    is_named_contact: bool = False
    company: Optional[str] = None
    location: Optional[str] = None
    extracted_email: Optional[str] = None
    extracted_phone: Optional[str] = None
    preferred_channel: Optional[str] = None
    evidence_quotes: list[str] = Field(default_factory=list)
    missing_critical_fields: list[str] = Field(default_factory=list)
    clarifying_questions: list[str] = Field(default_factory=list)
    is_sensitive: bool = False
    sensitive_category: Literal["none", "complaint", "legal_threat", "abuse", "human_request"] = "none"
    is_opt_out: bool = False
    prompt_injection_detected: bool = False
    extraction_confidence: float = Field(..., ge=0.0, le=1.0)

    @field_validator("clarifying_questions")
    @classmethod
    def cap_clarifying_questions(cls, questions: list[str]) -> list[str]:
        """Enforce the maximum of 2 clarifying questions per turn."""
        cleaned = [q.strip() for q in questions if q and q.strip()]
        return cleaned[:2]


class ScoreBreakdownItem(BaseModel):
    signal: str
    points: int
    max_points: int
    detail: str


class ScoringResult(BaseModel):
    numeric_score: int = Field(..., ge=0, le=100)
    label: ScoreLabel
    confidence: float = Field(..., ge=0.0, le=1.0)
    reason: str
    signals_used: list[str] = Field(default_factory=list)
    breakdown: list[ScoreBreakdownItem] = Field(default_factory=list)
    routing_action: RoutingAction
    requires_human_review: bool = False
    handover_reason: Optional[str] = None


class ActivityEvent(BaseModel):
    timestamp: datetime = Field(default_factory=utc_now)
    event_type: str
    actor: str
    summary: str
    details: dict[str, Any] = Field(default_factory=dict)


class LeadRecord(BaseModel):
    """CRM lead record containing all required operational and audit fields."""

    id: str = Field(default_factory=lambda: f"lead_{uuid4().hex[:12]}")
    source: LeadSource
    sources_seen: list[LeadSource] = Field(default_factory=list)
    contact_details: ContactDetails
    extracted_fields: Optional[QualificationExtraction] = None
    score: Optional[ScoreLabel] = None
    numeric_score: Optional[int] = None
    reason: Optional[str] = None
    confidence: Optional[float] = None
    signals_used: list[str] = Field(default_factory=list)
    status: LeadStatus = LeadStatus.NEW
    owner: str = "ai-agent"
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    activity_history: list[ActivityEvent] = Field(default_factory=list)
    followup_count: int = 0
    clarifying_asked_count: int = 0
    opted_out: bool = False


class OutboxMessage(BaseModel):
    id: str = Field(default_factory=lambda: f"msg_{uuid4().hex[:12]}")
    lead_id: str
    channel: str
    template_id: str
    recipient: str
    body: str
    status: Literal["queued", "sent_simulated", "blocked_opt_out", "failed"] = "sent_simulated"
    created_at: datetime = Field(default_factory=utc_now)


class AuditLogEntry(BaseModel):
    id: str = Field(default_factory=lambda: f"aud_{uuid4().hex[:12]}")
    lead_id: str
    idempotency_key: str
    masked_input: str
    model_output: dict[str, Any] = Field(default_factory=dict)
    decision: str
    action_taken: str
    model: str
    prompt_version: str
    latency_ms: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd: float = 0.0
    created_at: datetime = Field(default_factory=utc_now)


class ErrorQueueItem(BaseModel):
    id: str = Field(default_factory=lambda: f"dlq_{uuid4().hex[:12]}")
    lead_id: Optional[str] = None
    idempotency_key: str
    stage: str
    error_type: str
    error_message: str
    raw_payload: dict[str, Any] = Field(default_factory=dict)
    retry_count: int = 0
    status: Literal["pending", "replayed", "resolved"] = "pending"
    created_at: datetime = Field(default_factory=utc_now)
