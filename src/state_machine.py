"""Code-enforced lead lifecycle state machine and outbound messaging safeguards."""

from __future__ import annotations

from typing import Any, Optional

from src.models import ActivityEvent, LeadRecord, LeadStatus, utc_now

DEFAULT_MAX_AUTOMATED_MESSAGES = 3

ALLOWED_TRANSITIONS: dict[LeadStatus, frozenset[LeadStatus]] = {
    LeadStatus.NEW: frozenset({
        LeadStatus.QUALIFYING,
        LeadStatus.HANDED_OVER,
        LeadStatus.OPTED_OUT,
    }),
    LeadStatus.QUALIFYING: frozenset({
        LeadStatus.SCORED,
        LeadStatus.HANDED_OVER,
        LeadStatus.OPTED_OUT,
    }),
    LeadStatus.SCORED: frozenset({
        LeadStatus.FOLLOW_UP_SENT,
        LeadStatus.HANDED_OVER,
        LeadStatus.CLOSED,
        LeadStatus.OPTED_OUT,
    }),
    LeadStatus.FOLLOW_UP_SENT: frozenset({
        LeadStatus.QUALIFYING,
        LeadStatus.HANDED_OVER,
        LeadStatus.CLOSED,
        LeadStatus.OPTED_OUT,
    }),
    LeadStatus.HANDED_OVER: frozenset({
        LeadStatus.CLOSED,
        LeadStatus.OPTED_OUT,
    }),
    LeadStatus.CLOSED: frozenset({
        LeadStatus.QUALIFYING,
        LeadStatus.OPTED_OUT,
    }),
    LeadStatus.OPTED_OUT: frozenset(),  # Terminal state: never re-entered or messaged automatically
}


class InvalidTransitionError(ValueError):
    """Raised when code attempts an illegal lead status transition."""


class RateLimitExceededError(ValueError):
    """Raised when automated outbound messages exceed the per-lead cap."""


class OptedOutError(ValueError):
    """Raised when code attempts to send an automated message to an opted-out lead."""


class LeadStateMachine:
    """Enforces lead status transitions, opt-out locks, and outbound rate limits in code."""

    @staticmethod
    def can_transition(current: LeadStatus, target: LeadStatus) -> bool:
        if current == target:
            return True
        return target in ALLOWED_TRANSITIONS.get(current, frozenset())

    @classmethod
    def transition(
        cls,
        lead: LeadRecord,
        target: LeadStatus,
        actor: str,
        summary: str,
        details: Optional[dict[str, Any]] = None,
    ) -> LeadRecord:
        if not cls.can_transition(lead.status, target):
            raise InvalidTransitionError(
                f"Illegal transition for {lead.id}: {lead.status.value} -> {target.value}"
            )

        previous = lead.status
        lead.status = target
        lead.updated_at = utc_now()

        if target == LeadStatus.OPTED_OUT:
            lead.opted_out = True
            lead.owner = "unsubscribed"
        elif target == LeadStatus.HANDED_OVER:
            lead.owner = "human-sales"

        lead.activity_history.append(
            ActivityEvent(
                event_type="status_transition",
                actor=actor,
                summary=summary,
                details={
                    "from_status": previous.value,
                    "to_status": target.value,
                    **(details or {}),
                },
            )
        )
        return lead

    @staticmethod
    def assert_can_send_automated_message(
        lead: LeadRecord,
        max_automated_messages: int = DEFAULT_MAX_AUTOMATED_MESSAGES,
    ) -> None:
        """Guarantee no automated follow-up is sent to opted-out, handed-over, or capped leads."""
        if lead.opted_out or lead.status == LeadStatus.OPTED_OUT:
            raise OptedOutError(f"Lead {lead.id} has opted out; automated messaging blocked.")
        if lead.status == LeadStatus.HANDED_OVER:
            raise InvalidTransitionError(
                f"Lead {lead.id} is Handed Over to a human; automated follow-up blocked."
            )
        if lead.status == LeadStatus.CLOSED:
            raise InvalidTransitionError(
                f"Lead {lead.id} is Closed; automated follow-up blocked."
            )
        if lead.followup_count >= max_automated_messages:
            raise RateLimitExceededError(
                f"Lead {lead.id} reached max automated messages ({max_automated_messages})."
            )
