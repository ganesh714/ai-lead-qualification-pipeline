"""Deterministic weighted rubric scorer and routing engine for services leads."""

from __future__ import annotations

from src.models import (
    NormalizedLead,
    QualificationExtraction,
    RoutingAction,
    ScoreBreakdownItem,
    ScoreLabel,
    ScoringResult,
)

HOT_THRESHOLD = 65
WARM_THRESHOLD = 35
LOW_CONFIDENCE_THRESHOLD = 0.60

NEED_POINTS: dict[str, int] = {
    "clear_in_scope": 30,
    "vague_in_scope": 15,
    "out_of_scope": 0,
    "student_or_spam": 0,
}

TIMELINE_POINTS: dict[str, int] = {
    "immediate": 25,
    "near_term": 15,
    "exploratory": 5,
    "missing": 0,
}

BUDGET_POINTS: dict[str, int] = {
    "clear_viable": 20,
    "rough_or_flexible": 10,
    "low_or_unwilling": 0,
    "missing": 0,
}

AUTHORITY_POINTS: dict[str, int] = {
    "decision_maker": 15,
    "influencer": 8,
    "student_or_researcher": 0,
    "unknown": 0,
}


def _score_contact_and_context(
    extraction: QualificationExtraction,
    lead: NormalizedLead,
) -> tuple[int, str]:
    has_direct_contact = bool(
        lead.contact.email
        or lead.contact.phone
        or extraction.extracted_email
        or extraction.extracted_phone
    )
    has_company = bool(lead.contact.company or extraction.company)

    if has_direct_contact and has_company:
        return 10, "Verified email/phone and company provided"
    if has_direct_contact or has_company:
        return 5, "Partial contact or company context provided"
    return 0, "No direct email/phone or company context"


def _compute_confidence(
    extraction: QualificationExtraction,
    unanswered_followup: bool,
) -> float:
    confidence = extraction.extraction_confidence
    missing_count = len(extraction.missing_critical_fields)

    if missing_count >= 3:
        confidence -= 0.15
    elif missing_count == 2:
        confidence -= 0.08

    if extraction.need_clarity == "vague_in_scope" and extraction.timeline_urgency == "missing":
        confidence -= 0.10

    if unanswered_followup and missing_count > 0:
        confidence -= 0.12

    if extraction.prompt_injection_detected:
        confidence = min(confidence, 0.75)

    return round(max(0.0, min(1.0, confidence)), 2)


def score_and_route(
    extraction: QualificationExtraction,
    lead: NormalizedLead,
    *,
    unanswered_followup: bool = False,
    clarifying_asked_count: int = 0,
) -> ScoringResult:
    """Compute a deterministic Hot/Warm/Cold score and safe routing decision."""

    # 1. Hard safety / compliance overrides (never delegated to score math)
    if extraction.is_opt_out:
        return ScoringResult(
            numeric_score=0,
            label=ScoreLabel.COLD,
            confidence=1.0,
            reason="Lead requested opt-out / stop messaging.",
            signals_used=["opt_out_detected"],
            breakdown=[],
            routing_action=RoutingAction.STOP_OPTED_OUT,
            requires_human_review=False,
            handover_reason=None,
        )

    if extraction.is_sensitive or extraction.sensitive_category != "none":
        category = extraction.sensitive_category
        return ScoringResult(
            numeric_score=0,
            label=ScoreLabel.COLD,
            confidence=0.95,
            reason=f"Sensitive case detected ({category}); escalated immediately to human owner.",
            signals_used=[f"sensitive:{category}"],
            breakdown=[],
            routing_action=RoutingAction.HUMAN_HANDOVER,
            requires_human_review=True,
            handover_reason=f"Sensitive case: {category}",
        )

    # 2. Deterministic weighted rubric calculation (0-100)
    need_pts = NEED_POINTS[extraction.need_clarity]
    timeline_pts = TIMELINE_POINTS[extraction.timeline_urgency]
    budget_pts = BUDGET_POINTS[extraction.budget_clarity]
    authority_pts = AUTHORITY_POINTS[extraction.decision_maker_authority]
    contact_pts, contact_detail = _score_contact_and_context(extraction, lead)

    breakdown = [
        ScoreBreakdownItem(
            signal="need_fit",
            points=need_pts,
            max_points=30,
            detail=f"{extraction.need_clarity}: {extraction.need_summary}",
        ),
        ScoreBreakdownItem(
            signal="timeline_urgency",
            points=timeline_pts,
            max_points=25,
            detail=f"{extraction.timeline_urgency}"
            + (f" ({extraction.timeline_raw})" if extraction.timeline_raw else ""),
        ),
        ScoreBreakdownItem(
            signal="budget_clarity",
            points=budget_pts,
            max_points=20,
            detail=f"{extraction.budget_clarity}"
            + (f" ({extraction.budget_raw})" if extraction.budget_raw else ""),
        ),
        ScoreBreakdownItem(
            signal="decision_maker",
            points=authority_pts,
            max_points=15,
            detail=f"{extraction.decision_maker_authority}"
            + (f" ({extraction.decision_maker_role})" if extraction.decision_maker_role else ""),
        ),
        ScoreBreakdownItem(
            signal="contact_context",
            points=contact_pts,
            max_points=10,
            detail=contact_detail,
        ),
    ]

    raw_total = sum(item.points for item in breakdown)

    # Disqualifier cap: students, spam, or out-of-scope enquiries stay Cold
    disqualified = (
        extraction.need_clarity in {"out_of_scope", "student_or_spam"}
        or extraction.decision_maker_authority == "student_or_researcher"
    )
    if disqualified:
        numeric_score = min(raw_total, 25)
    elif unanswered_followup and len(extraction.missing_critical_fields) >= 2:
        # Conservative penalty when lead ignored clarifying questions
        numeric_score = min(raw_total, WARM_THRESHOLD + 10)
    else:
        numeric_score = raw_total

    # 3. Label assignment + Hot-lead recall protection
    if numeric_score >= HOT_THRESHOLD:
        label = ScoreLabel.HOT
    elif numeric_score >= WARM_THRESHOLD:
        label = ScoreLabel.WARM
    else:
        label = ScoreLabel.COLD

    confidence = _compute_confidence(extraction, unanswered_followup)

    # Hot-lead recall guardrail:
    # A genuine in-scope lead with immediate urgency that sits just under Hot (50-64)
    # should not be silently cooled down; either ask missing details or hand over.
    hot_recall_guard = (
        not disqualified
        and not unanswered_followup
        and label == ScoreLabel.WARM
        and extraction.need_clarity == "clear_in_scope"
        and extraction.timeline_urgency == "immediate"
        and numeric_score >= 50
    )

    signals_used = [
        f"need:{extraction.need_clarity}",
        f"timeline:{extraction.timeline_urgency}",
        f"budget:{extraction.budget_clarity}",
        f"authority:{extraction.decision_maker_authority}",
        f"contact_pts:{contact_pts}",
    ]
    if disqualified:
        signals_used.append("disqualifier_cap_applied")
    if hot_recall_guard:
        signals_used.append("hot_recall_guard_triggered")
    if extraction.prompt_injection_detected:
        signals_used.append("prompt_injection_neutralized")

    # 4. Deterministic routing
    if confidence < LOW_CONFIDENCE_THRESHOLD and not disqualified:
        routing_action = RoutingAction.HUMAN_HANDOVER
        requires_human_review = True
        handover_reason = f"Low confidence ({confidence:.2f} < {LOW_CONFIDENCE_THRESHOLD:.2f})"
    elif label == ScoreLabel.HOT:
        routing_action = RoutingAction.BOOK_CONSULTATION
        requires_human_review = False
        handover_reason = None
    elif hot_recall_guard:
        if extraction.clarifying_questions and clarifying_asked_count < 1:
            routing_action = RoutingAction.ASK_CLARIFYING
            requires_human_review = False
            handover_reason = None
        else:
            routing_action = RoutingAction.HUMAN_HANDOVER
            requires_human_review = True
            handover_reason = "High-urgency in-scope lead with missing budget/authority (Hot-recall protection)"
    elif label == ScoreLabel.WARM:
        if (
            not unanswered_followup
            and extraction.clarifying_questions
            and clarifying_asked_count < 1
            and len(extraction.missing_critical_fields) >= 1
        ):
            routing_action = RoutingAction.ASK_CLARIFYING
        else:
            routing_action = RoutingAction.SEND_FOLLOWUP
        requires_human_review = False
        handover_reason = None
    else:
        routing_action = RoutingAction.NURTURE_OR_PARK
        requires_human_review = False
        handover_reason = None

    reason = (
        f"Score {numeric_score}/100 ({label.value}) — "
        f"need={extraction.need_clarity}, timeline={extraction.timeline_urgency}, "
        f"budget={extraction.budget_clarity}, authority={extraction.decision_maker_authority}."
    )
    if hot_recall_guard:
        reason += " Urgent in-scope signal protected from under-routing."
    if unanswered_followup:
        reason += " Scored conservatively after unanswered clarification."

    return ScoringResult(
        numeric_score=numeric_score,
        label=label,
        confidence=confidence,
        reason=reason,
        signals_used=signals_used,
        breakdown=breakdown,
        routing_action=routing_action,
        requires_human_review=requires_human_review,
        handover_reason=handover_reason,
    )
