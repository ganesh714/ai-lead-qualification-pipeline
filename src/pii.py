"""PII normalization (for deduplication) and masking (for safe logging and audit trails)."""

from __future__ import annotations

import re
from typing import Optional

from src.models import ContactDetails

_EMAIL_RE = re.compile(r"\b([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
_PHONE_RE = re.compile(r"(?<!\w)(\+?\d[\d\s\-()]{6,}\d)(?!\w)")
_HANDLE_RE = re.compile(r"(?<![\w.])@([A-Za-z0-9._]{2,30})")


def normalize_email(email: Optional[str]) -> Optional[str]:
    if not email:
        return None
    cleaned = email.strip().lower()
    return cleaned if "@" in cleaned else None


def normalize_phone(phone: Optional[str]) -> Optional[str]:
    if not phone:
        return None
    digits = re.sub(r"\D", "", phone)
    if len(digits) < 7:
        return None
    # Keep trailing 10 digits for local/country-code matching consistency
    return digits[-10:] if len(digits) > 10 else digits


def normalize_ig_handle(handle: Optional[str]) -> Optional[str]:
    if not handle:
        return None
    cleaned = handle.strip().lstrip("@").lower()
    return cleaned or None


def mask_pii(text: str) -> str:
    """Mask email addresses, phone numbers, and social handles before logging."""
    if not text:
        return text
    masked = _EMAIL_RE.sub(r"\1***@\2", text)

    def _mask_phone(match: re.Match[str]) -> str:
        raw = match.group(1)
        digits = re.sub(r"\D", "", raw)
        if len(digits) < 7:
            return raw
        return f"***-***-{digits[-4:]}"

    masked = _PHONE_RE.sub(_mask_phone, masked)
    masked = _HANDLE_RE.sub(lambda m: f"@{m.group(1)[0]}***", masked)
    return masked


def mask_contact(contact: ContactDetails) -> dict[str, Optional[str]]:
    """Return a masked copy of contact details safe for logs and telemetry."""
    return {
        "name": contact.name,
        "email": mask_pii(contact.email) if contact.email else None,
        "phone": mask_pii(contact.phone) if contact.phone else None,
        "ig_handle": mask_pii(f"@{contact.ig_handle.lstrip('@')}") if contact.ig_handle else None,
        "company": contact.company,
        "location": contact.location,
    }
