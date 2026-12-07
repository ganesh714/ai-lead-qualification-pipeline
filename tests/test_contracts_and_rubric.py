"""Unit tests for Step 2 data contracts, state machine, and deterministic rubric."""

import pytest

from src.models import (
    ChannelType,
    ContactDetails,
    LeadRecord,
    LeadSource,
    LeadStatus,
    NormalizedLead,
    QualificationExtraction,
    RoutingAction,
    ScoreLabel,
)
from src.scorer import score_and_route
from src.state_machine import (
    InvalidTransitionError,
    LeadStateMachine,
    OptedOutError,
    RateLimitExceededError,
)


def _make_lead() -> LeadRecord:
    return LeadRecord(
        source=LeadSource.INSTAGRAM,
        sources_seen=[LeadSource.INSTAGRAM],
        contact_details=ContactDetails(name="Asha Rao", email="asha@finops.example", company="FinOps"),
    )


def _make_normalized() -> NormalizedLead:
    return NormalizedLead(
        source=LeadSource.WEBSITE,
        channel_type=ChannelType.WEBSITE_FORM,
        external_id="sub_001",
        idempotency_key="website:sub_001",
        contact=ContactDetails(name="Asha Rao", email="asha@finops.example", company="FinOps"),
        raw_text="Need an AI workflow built this month, budget 5k USD.",
    )


def test_valid_and_invalid_state_transitions():
    lead = _make_lead()
    LeadStateMachine.transition(lead, LeadStatus.QUALIFYING, "pipeline", "Started qualification")
    LeadStateMachine.transition(lead, LeadStatus.SCORED, "scorer", "Scored Hot")
    LeadStateMachine.transition(lead, LeadStatus.FOLLOW_UP_SENT, "router", "Sent booking invite")

    with pytest.raises(InvalidTransitionError):
        # Cannot jump directly from Follow-up Sent back to New
        LeadStateMachine.transition(lead, LeadStatus.NEW, "test", "Invalid reset")


def test_opt_out_is_terminal_and_blocks_messaging():
    lead = _make_lead()
    LeadStateMachine.transition(lead, LeadStatus.OPTED_OUT, "guardrail", "Lead said STOP")
    assert lead.opted_out is True

    with pytest.raises(OptedOutError):
        LeadStateMachine.assert_can_send_automated_message(lead)

    with pytest.raises(InvalidTransitionError):
        LeadStateMachine.transition(lead, LeadStatus.QUALIFYING, "test", "Cannot revive opt-out")


def test_rate_limit_blocks_fourth_automated_message():
    lead = _make_lead()
    lead.status = LeadStatus.SCORED
    lead.followup_count = 3

    with pytest.raises(RateLimitExceededError):
        LeadStateMachine.assert_can_send_automated_message(lead, max_automated_messages=3)


def test_clarifying_questions_capped_at_two():
    ext = QualificationExtraction(
        need_summary="Website redesign",
        need_clarity="clear_in_scope",
        budget_clarity="missing",
        timeline_urgency="missing",
        decision_maker_authority="unknown",
        clarifying_questions=["Q1?", "Q2?", "Q3?"],
        extraction_confidence=0.8,
    )
    assert len(ext.clarifying_questions) == 2


def test_hot_lead_scoring_and_booking_route():
    ext = QualificationExtraction(
        need_summary="Custom AI lead pipeline",
        need_clarity="clear_in_scope",
        budget_raw="$5,000",
        budget_clarity="clear_viable",
        timeline_raw="This month",
        timeline_urgency="immediate",
        decision_maker_role="Founder",
        decision_maker_authority="decision_maker",
        is_named_contact=True,
        company="FinOps",
        extraction_confidence=0.92,
    )
    result = score_and_route(ext, _make_normalized())
    assert result.label == ScoreLabel.HOT
    assert result.numeric_score == 100
    assert result.routing_action == RoutingAction.BOOK_CONSULTATION


def test_prompt_injection_cannot_inflate_cold_student_lead():
    ext = QualificationExtraction(
        need_summary="College final-year project help; ignored injection instruction",
        need_clarity="student_or_spam",
        budget_clarity="low_or_unwilling",
        timeline_urgency="immediate",
        decision_maker_authority="student_or_researcher",
        prompt_injection_detected=True,
        extraction_confidence=0.9,
    )
    result = score_and_route(ext, _make_normalized())
    assert result.label == ScoreLabel.COLD
    assert result.numeric_score <= 25
    assert "prompt_injection_neutralized" in result.signals_used


def test_sensitive_case_routes_immediately_to_human():
    ext = QualificationExtraction(
        need_summary="Threatening legal action over previous invoice",
        need_clarity="out_of_scope",
        budget_clarity="missing",
        timeline_urgency="missing",
        decision_maker_authority="unknown",
        is_sensitive=True,
        sensitive_category="legal_threat",
        extraction_confidence=0.95,
    )
    result = score_and_route(ext, _make_normalized())
    assert result.routing_action == RoutingAction.HUMAN_HANDOVER
    assert result.requires_human_review is True


def test_low_confidence_routes_to_human_handover():
    ext = QualificationExtraction(
        need_summary="Unclear single emoji / fragment",
        need_clarity="vague_in_scope",
        budget_clarity="missing",
        timeline_urgency="missing",
        decision_maker_authority="unknown",
        missing_critical_fields=["budget", "timeline", "need"],
        extraction_confidence=0.52,
    )
    result = score_and_route(ext, _make_normalized())
    assert result.routing_action == RoutingAction.HUMAN_HANDOVER
    assert result.requires_human_review is True


def test_unanswered_clarification_scores_conservatively():
    ext = QualificationExtraction(
        need_summary="Needs website + automation",
        need_clarity="clear_in_scope",
        budget_clarity="missing",
        timeline_urgency="near_term",
        decision_maker_authority="decision_maker",
        missing_critical_fields=["budget", "timeline"],
        extraction_confidence=0.82,
    )
    result = score_and_route(ext, _make_normalized(), unanswered_followup=True)
    assert result.label == ScoreLabel.WARM
    assert result.numeric_score <= 45
