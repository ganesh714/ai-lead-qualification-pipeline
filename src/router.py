"""Approved template rendering and deterministic action routing (zero fabricated pricing or dates)."""

from __future__ import annotations

from src.config import Settings, get_settings
from src.models import (
    ActivityEvent,
    LeadRecord,
    LeadStatus,
    OutboxMessage,
    QualificationExtraction,
    RoutingAction,
    ScoringResult,
)
from src.state_machine import LeadStateMachine


def _resolve_recipient(lead: LeadRecord) -> str:
    return (
        lead.contact_details.email
        or lead.contact_details.phone
        or (f"@{lead.contact_details.ig_handle}" if lead.contact_details.ig_handle else None)
        or lead.id
    )


def _display_name(lead: LeadRecord) -> str:
    return lead.contact_details.name or "there"


def render_approved_message(
    lead: LeadRecord,
    extraction: QualificationExtraction,
    scoring: ScoringResult,
    settings: Settings,
) -> tuple[str, str]:
    """Render an approved, constraint-bound message template (no invented pricing/availability)."""
    name = _display_name(lead)
    need = extraction.need_summary or "your technology project"

    if scoring.routing_action == RoutingAction.BOOK_CONSULTATION:
        template_id = "hot_booking_v1"
        body = (
            f"Hi {name}, thanks for reaching out regarding {need}. "
            f"We would love to schedule a quick 20-minute discovery call on Google Meet or Microsoft Teams.\n\n"
            f"Available slots: {settings.meeting_slots}\n"
            f"Book directly here: {settings.booking_link}\n\n"
            f"Reply STOP anytime to opt out."
        )
        return template_id, body

    if scoring.routing_action == RoutingAction.ASK_CLARIFYING:
        template_id = "clarify_missing_v1"
        questions = extraction.clarifying_questions[:2] or [
            "Could you share your target timeline and approximate budget range?"
        ]
        q_block = "\n".join(f"{idx}. {q}" for idx, q in enumerate(questions, start=1))
        body = (
            f"Hi {name}, thanks for getting in touch about {need}. "
            f"To connect you with the right specialist, could you quickly confirm:\n"
            f"{q_block}\n\n"
            f"Reply STOP anytime to opt out."
        )
        return template_id, body

    if scoring.routing_action == RoutingAction.SEND_FOLLOWUP:
        template_id = "warm_followup_v1"
        body = (
            f"Hi {name}, appreciate your interest in {need}. "
            f"We help teams ship custom web, AI, and automation workflows with fixed milestone scopes. "
            f"Whenever you have a target timeline or scope notes ready, reply here and we'll arrange a brief intro call.\n\n"
            f"Reply STOP anytime to opt out."
        )
        return template_id, body

    # Cold low-touch nurture
    template_id = "cold_nurture_v1"
    body = (
        f"Hi {name}, thank you for reaching out! We've shared your note with our resource library "
        f"and will keep your contact on file in case you need project support later.\n\n"
        f"Reply STOP anytime to opt out."
    )
    return template_id, body


def execute_routing_action(
    lead: LeadRecord,
    extraction: QualificationExtraction,
    scoring: ScoringResult,
    settings: Settings | None = None,
) -> tuple[LeadRecord, OutboxMessage | None]:
    """Execute state transitions and render/queue outbound or handover actions safely."""
    cfg = settings or get_settings()
    action = scoring.routing_action

    if action == RoutingAction.STOP_OPTED_OUT:
        LeadStateMachine.transition(
            lead,
            LeadStatus.OPTED_OUT,
            actor="guardrail",
            summary="Lead opted out; all automated outreach blocked.",
        )
        return lead, None

    if action == RoutingAction.HUMAN_HANDOVER:
        LeadStateMachine.transition(
            lead,
            LeadStatus.HANDED_OVER,
            actor="router",
            summary=f"Handed over to human owner: {scoring.handover_reason or 'Review required'}",
            details={"reason": scoring.handover_reason},
        )
        return lead, None

    if action == RoutingAction.NURTURE_OR_PARK:
        # Park cold leads cleanly without wasting follow-up quota unless contact exists
        LeadStateMachine.transition(
            lead,
            LeadStatus.CLOSED,
            actor="router",
            summary="Cold lead parked in low-touch nurture bucket.",
            details={"numeric_score": scoring.numeric_score},
        )
        return lead, None

    # Automated outbound actions: BOOK_CONSULTATION, ASK_CLARIFYING, SEND_FOLLOWUP
    LeadStateMachine.assert_can_send_automated_message(
        lead, max_automated_messages=cfg.max_automated_messages
    )
    template_id, body = render_approved_message(lead, extraction, scoring, cfg)
    outbox = OutboxMessage(
        lead_id=lead.id,
        channel=lead.source.value,
        template_id=template_id,
        recipient=_resolve_recipient(lead),
        body=body,
        status="sent_simulated",
    )
    lead.followup_count += 1
    if action == RoutingAction.ASK_CLARIFYING:
        lead.clarifying_asked_count += 1

    LeadStateMachine.transition(
        lead,
        LeadStatus.FOLLOW_UP_SENT,
        actor="router",
        summary=f"Queued simulated outbound message via template '{template_id}'",
        details={"template_id": template_id, "followup_count": lead.followup_count},
    )
    lead.activity_history.append(
        ActivityEvent(
            event_type="outbox_dispatched",
            actor="router",
            summary=f"Simulated message sent ({template_id})",
            details={"outbox_id": outbox.id},
        )
    )
    return lead, outbox
