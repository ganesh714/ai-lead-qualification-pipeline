"""Normalize channel-specific payloads (Instagram & Website) into one canonical schema."""

from __future__ import annotations

import re

from src.models import (
    ChannelType,
    ContactDetails,
    InstagramLeadPayload,
    LeadSource,
    NormalizedLead,
    WebsiteLeadPayload,
)
from src.pii import normalize_email, normalize_ig_handle, normalize_phone

_TEXT_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_TEXT_PHONE_RE = re.compile(r"(?:\+?\d[\d\s\-()]{7,}\d)")


def _infer_email_from_text(text: str) -> str | None:
    match = _TEXT_EMAIL_RE.search(text)
    return normalize_email(match.group(0)) if match else None


def _infer_phone_from_text(text: str) -> str | None:
    match = _TEXT_PHONE_RE.search(text)
    return normalize_phone(match.group(0)) if match else None


def normalize_instagram_lead(payload: InstagramLeadPayload) -> NormalizedLead:
    """Convert an Instagram DM, comment, or lead-form payload to NormalizedLead."""
    contact = ContactDetails(
        name=payload.full_name.strip() if payload.full_name else None,
        email=normalize_email(payload.email) or _infer_email_from_text(payload.text),
        phone=normalize_phone(payload.phone) or _infer_phone_from_text(payload.text),
        ig_handle=normalize_ig_handle(payload.ig_handle),
    )
    return NormalizedLead(
        source=LeadSource.INSTAGRAM,
        channel_type=ChannelType(payload.channel_type),
        external_id=payload.message_id,
        idempotency_key=f"instagram:{payload.channel_type}:{payload.message_id}",
        contact=contact,
        raw_text=payload.text.strip(),
        received_at=payload.timestamp,
        metadata={
            "sender_id": payload.sender_id,
            **payload.metadata,
        },
    )


def normalize_website_lead(payload: WebsiteLeadPayload) -> NormalizedLead:
    """Convert a website contact/quote form submission to NormalizedLead."""
    parts = [payload.message.strip()]
    if payload.service_interest:
        parts.append(f"Service Interest: {payload.service_interest.strip()}")
    if payload.budget_text:
        parts.append(f"Budget Field: {payload.budget_text.strip()}")
    if payload.timeline_text:
        parts.append(f"Timeline Field: {payload.timeline_text.strip()}")
    if payload.company:
        parts.append(f"Company: {payload.company.strip()}")
    if payload.location:
        parts.append(f"Location: {payload.location.strip()}")

    contact = ContactDetails(
        name=payload.name.strip() if payload.name else None,
        email=normalize_email(payload.email) or _infer_email_from_text(payload.message),
        phone=normalize_phone(payload.phone) or _infer_phone_from_text(payload.message),
        company=payload.company.strip() if payload.company else None,
        location=payload.location.strip() if payload.location else None,
    )
    return NormalizedLead(
        source=LeadSource.WEBSITE,
        channel_type=ChannelType.WEBSITE_FORM,
        external_id=payload.submission_id,
        idempotency_key=f"website:website_form:{payload.submission_id}",
        contact=contact,
        raw_text="\n".join(parts),
        received_at=payload.timestamp,
        metadata=payload.metadata,
    )
