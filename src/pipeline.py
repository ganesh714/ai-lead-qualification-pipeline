"""End-to-end Lead Automation Pipeline orchestrating capture, guardrails, extraction, scoring, CRM, and DLQ."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from src.config import Settings, get_settings
from src.crm import CRMWriteError, SQLiteCRM
from src.extractor import (
    ExtractionError,
    ExtractionResult,
    GeminiLeadExtractor,
    LeadExtractor,
    RuleBasedFallbackExtractor,
)
from src.guardrails import reconcile_guardrails, run_pre_llm_guardrails
from src.models import (
    ActivityEvent,
    AuditLogEntry,
    ErrorQueueItem,
    InstagramLeadPayload,
    LeadRecord,
    LeadStatus,
    NormalizedLead,
    OutboxMessage,
    QualificationExtraction,
    RoutingAction,
    ScoreLabel,
    ScoringResult,
    WebsiteLeadPayload,
)
from src.normalizer import normalize_instagram_lead, normalize_website_lead
from src.pii import mask_pii, normalize_email, normalize_phone
from src.router import execute_routing_action
from src.scorer import score_and_route
from src.state_machine import LeadStateMachine, OptedOutError, RateLimitExceededError

logger = logging.getLogger(__name__)


@dataclass
class PipelineOutcome:
    lead: LeadRecord
    scoring: ScoringResult | None
    outbox_message: OutboxMessage | None
    deduplicated: bool
    idempotent_replay: bool
    fallback_used: bool = False
    dlq_item: ErrorQueueItem | None = None

    def to_summary_dict(self) -> dict[str, Any]:
        return {
            "lead_id": self.lead.id,
            "status": self.lead.status.value,
            "score": self.lead.score.value if self.lead.score else None,
            "numeric_score": self.lead.numeric_score,
            "confidence": self.lead.confidence,
            "routing_action": self.scoring.routing_action.value if self.scoring else None,
            "owner": self.lead.owner,
            "deduplicated": self.deduplicated,
            "idempotent_replay": self.idempotent_replay,
            "fallback_used": self.fallback_used,
            "outbox_message_id": self.outbox_message.id if self.outbox_message else None,
            "dlq_id": self.dlq_item.id if self.dlq_item else None,
        }


class LeadPipeline:
    """Orchestrates the 5-stage lead workflow with full reliability and audit logging."""

    def __init__(
        self,
        crm: SQLiteCRM | None = None,
        extractor: LeadExtractor | None = None,
        settings: Settings | None = None,
        fallback_on_llm_failure: bool = True,
    ) -> None:
        self.settings = settings or get_settings()
        self.crm = crm or SQLiteCRM(self.settings.crm_db_path)
        self.extractor: LeadExtractor = extractor or GeminiLeadExtractor(self.settings)
        self._fallback_extractor = RuleBasedFallbackExtractor()
        self.fallback_on_llm_failure = fallback_on_llm_failure

    def process_instagram(
        self,
        payload: InstagramLeadPayload,
        prompt_version: str | None = None,
    ) -> PipelineOutcome:
        return self.process_normalized(
            normalize_instagram_lead(payload),
            prompt_version=prompt_version,
        )

    def process_website(
        self,
        payload: WebsiteLeadPayload,
        prompt_version: str | None = None,
    ) -> PipelineOutcome:
        return self.process_normalized(
            normalize_website_lead(payload),
            prompt_version=prompt_version,
        )

    def process_normalized(
        self,
        normalized: NormalizedLead,
        prompt_version: str | None = None,
    ) -> PipelineOutcome:
        p_ver = prompt_version or self.settings.default_prompt_version

        # 1. Idempotency check
        cached = self.crm.get_idempotent_result(normalized.idempotency_key)
        if cached:
            existing_lead = self.crm.get_lead(cached["lead_id"])
            if existing_lead:
                logger.info("Idempotent replay ignored key=%s lead=%s", normalized.idempotency_key, existing_lead.id)
                return PipelineOutcome(
                    lead=existing_lead,
                    scoring=None,
                    outbox_message=None,
                    deduplicated=False,
                    idempotent_replay=True,
                )

        # 2. Capture & Cross-Channel Deduplication
        lead, deduplicated = self.crm.upsert_from_normalized(normalized)
        masked_input = mask_pii(normalized.raw_text)

        # 3. Respect prior Opted-out state immediately
        if lead.opted_out or lead.status == LeadStatus.OPTED_OUT:
            self.crm.save_audit_log(
                AuditLogEntry(
                    lead_id=lead.id,
                    idempotency_key=normalized.idempotency_key,
                    masked_input=masked_input,
                    model_output={},
                    decision="already_opted_out",
                    action_taken=RoutingAction.STOP_OPTED_OUT.value,
                    model="guardrail",
                    prompt_version=p_ver,
                )
            )
            outcome = PipelineOutcome(
                lead=lead,
                scoring=None,
                outbox_message=None,
                deduplicated=deduplicated,
                idempotent_replay=False,
            )
            self.crm.save_idempotent_result(normalized.idempotency_key, lead.id, outcome.to_summary_dict())
            return outcome

        # 4. Pre-LLM Deterministic Guardrails
        pre_check = run_pre_llm_guardrails(normalized.raw_text)

        if pre_check.is_opt_out:
            LeadStateMachine.transition(
                lead,
                LeadStatus.OPTED_OUT,
                actor="guardrail",
                summary="Opt-out phrase detected in message.",
            )
            lead.score = ScoreLabel.COLD
            lead.numeric_score = 0
            lead.confidence = 1.0
            lead.reason = "Opt-out requested by lead."
            self.crm.save_lead(lead)
            scoring = ScoringResult(
                numeric_score=0,
                label=ScoreLabel.COLD,
                confidence=1.0,
                reason=lead.reason,
                signals_used=["opt_out_precheck"],
                routing_action=RoutingAction.STOP_OPTED_OUT,
            )
            self.crm.save_audit_log(
                AuditLogEntry(
                    lead_id=lead.id,
                    idempotency_key=normalized.idempotency_key,
                    masked_input=masked_input,
                    model_output={},
                    decision="Cold (Opted-out)",
                    action_taken=RoutingAction.STOP_OPTED_OUT.value,
                    model="guardrail",
                    prompt_version=p_ver,
                )
            )
            outcome = PipelineOutcome(
                lead=lead,
                scoring=scoring,
                outbox_message=None,
                deduplicated=deduplicated,
                idempotent_replay=False,
            )
            self.crm.save_idempotent_result(normalized.idempotency_key, lead.id, outcome.to_summary_dict())
            return outcome

        if pre_check.is_sensitive:
            LeadStateMachine.transition(
                lead,
                LeadStatus.HANDED_OVER,
                actor="guardrail",
                summary=f"Immediate sensitive escalation ({pre_check.sensitive_category}).",
                details={"matched_rules": pre_check.matched_rules},
            )
            lead.score = ScoreLabel.COLD
            lead.numeric_score = 0
            lead.confidence = 0.98
            lead.reason = f"Immediate human escalation: {pre_check.sensitive_category}."
            lead.signals_used = [f"sensitive:{pre_check.sensitive_category}"]
            self.crm.save_lead(lead)
            scoring = ScoringResult(
                numeric_score=0,
                label=ScoreLabel.COLD,
                confidence=0.98,
                reason=lead.reason,
                signals_used=lead.signals_used,
                routing_action=RoutingAction.HUMAN_HANDOVER,
                requires_human_review=True,
                handover_reason=f"Sensitive case: {pre_check.sensitive_category}",
            )
            self.crm.save_audit_log(
                AuditLogEntry(
                    lead_id=lead.id,
                    idempotency_key=normalized.idempotency_key,
                    masked_input=masked_input,
                    model_output={},
                    decision="Handed Over (Sensitive)",
                    action_taken=RoutingAction.HUMAN_HANDOVER.value,
                    model="guardrail",
                    prompt_version=p_ver,
                )
            )
            outcome = PipelineOutcome(
                lead=lead,
                scoring=scoring,
                outbox_message=None,
                deduplicated=deduplicated,
                idempotent_replay=False,
            )
            self.crm.save_idempotent_result(normalized.idempotency_key, lead.id, outcome.to_summary_dict())
            return outcome

        # 5. Transition to Qualifying (unless already Handed Over -> respect human ownership)
        if lead.status != LeadStatus.HANDED_OVER:
            LeadStateMachine.transition(
                lead,
                LeadStatus.QUALIFYING,
                actor="pipeline",
                summary="Started qualification extraction.",
            )

        # 6. LLM Extraction with Retry, JSON Repair, Error Queue (DLQ) & Fallback
        dlq_item: ErrorQueueItem | None = None
        ext_res: ExtractionResult
        try:
            ext_res = self.extractor.extract(normalized, pre_check, prompt_version=p_ver)
        except ExtractionError as exc:
            dlq_item = ErrorQueueItem(
                lead_id=lead.id,
                idempotency_key=normalized.idempotency_key,
                stage="llm_extraction",
                error_type=type(exc).__name__,
                error_message=str(exc),
                raw_payload=normalized.model_dump(mode="json"),
                retry_count=self.settings.llm_max_retries,
            )
            self.crm.enqueue_error(dlq_item)
            logger.warning("LLM extraction failed; enqueued DLQ %s for lead %s", dlq_item.id, lead.id)
            if not self.fallback_on_llm_failure:
                raise
            ext_res = self._fallback_extractor.extract(
                normalized, pre_check, prompt_version=f"{p_ver}-fallback"
            )

        reconciled = reconcile_guardrails(pre_check, ext_res.extraction)
        self._enrich_contact_from_extraction(lead, reconciled)
        lead.extracted_fields = reconciled

        # 7. Deterministic Scoring & Routing
        scoring = score_and_route(
            reconciled,
            normalized,
            unanswered_followup=False,
            clarifying_asked_count=lead.clarifying_asked_count,
        )
        lead.score = scoring.label
        lead.numeric_score = scoring.numeric_score
        lead.confidence = scoring.confidence
        lead.reason = scoring.reason
        lead.signals_used = scoring.signals_used

        if lead.status == LeadStatus.HANDED_OVER:
            # Preserve existing human ownership while updating score/extraction metadata
            lead.activity_history.append(
                ActivityEvent(
                    event_type="rescored_under_handover",
                    actor="scorer",
                    summary="Updated qualification data on lead already owned by human-sales.",
                    details={"label": scoring.label.value, "numeric_score": scoring.numeric_score},
                )
            )
            outbox_msg = None
        else:
            LeadStateMachine.transition(
                lead,
                LeadStatus.SCORED,
                actor="scorer",
                summary=f"Scored {scoring.label.value} ({scoring.numeric_score}/100, conf={scoring.confidence:.2f})",
                details={"routing_action": scoring.routing_action.value},
            )
            try:
                lead, outbox_msg = execute_routing_action(lead, reconciled, scoring, self.settings)
                if outbox_msg:
                    self.crm.save_outbox_message(outbox_msg)
            except (RateLimitExceededError, OptedOutError, CRMWriteError) as exc:
                dlq_item = ErrorQueueItem(
                    lead_id=lead.id,
                    idempotency_key=normalized.idempotency_key,
                    stage="delivery_or_rate_limit",
                    error_type=type(exc).__name__,
                    error_message=str(exc),
                    raw_payload=normalized.model_dump(mode="json"),
                )
                self.crm.enqueue_error(dlq_item)
                LeadStateMachine.transition(
                    lead,
                    LeadStatus.HANDED_OVER,
                    actor="pipeline",
                    summary=f"Delivery blocked/failed ({type(exc).__name__}); handed over to human.",
                )
                outbox_msg = None

        self.crm.save_lead(lead)
        self.crm.save_audit_log(
            AuditLogEntry(
                lead_id=lead.id,
                idempotency_key=normalized.idempotency_key,
                masked_input=masked_input,
                model_output=reconciled.model_dump(mode="json"),
                decision=f"{scoring.label.value} ({scoring.numeric_score}/100)",
                action_taken=scoring.routing_action.value,
                model=ext_res.model,
                prompt_version=ext_res.prompt_version,
                latency_ms=ext_res.latency_ms,
                input_tokens=ext_res.input_tokens,
                output_tokens=ext_res.output_tokens,
                estimated_cost_usd=ext_res.estimated_cost_usd,
            )
        )

        outcome = PipelineOutcome(
            lead=lead,
            scoring=scoring,
            outbox_message=outbox_msg,
            deduplicated=deduplicated,
            idempotent_replay=False,
            fallback_used=ext_res.fallback_used,
            dlq_item=dlq_item,
        )
        self.crm.save_idempotent_result(normalized.idempotency_key, lead.id, outcome.to_summary_dict())
        return outcome

    def handle_unanswered_clarification(self, lead_id: str) -> LeadRecord:
        """Re-score conservatively when a prospect never replies to clarifying questions."""
        lead = self.crm.get_lead(lead_id)
        if not lead:
            raise KeyError(f"Lead '{lead_id}' not found.")
        if not lead.extracted_fields:
            raise ValueError(f"Lead '{lead_id}' has no extracted fields to rescore.")
        if lead.status in {LeadStatus.CLOSED, LeadStatus.OPTED_OUT, LeadStatus.HANDED_OVER}:
            raise ValueError(
                f"Cannot mark no-reply when lead status is '{lead.status.value}'."
            )

        dummy_normalized = NormalizedLead(
            source=lead.source,
            channel_type="website_form" if lead.source == "website" else "ig_dm",  # type: ignore[arg-type]
            external_id=lead.id,
            idempotency_key=f"no_reply:{lead.id}",
            contact=lead.contact_details,
            raw_text="",
        )
        scoring = score_and_route(
            lead.extracted_fields,
            dummy_normalized,
            unanswered_followup=True,
            clarifying_asked_count=lead.clarifying_asked_count,
        )
        lead.score = scoring.label
        lead.numeric_score = scoring.numeric_score
        lead.confidence = scoring.confidence
        lead.reason = scoring.reason
        lead.signals_used = scoring.signals_used

        if lead.status == LeadStatus.FOLLOW_UP_SENT:
            LeadStateMachine.transition(
                lead,
                LeadStatus.QUALIFYING,
                actor="scheduler",
                summary="Clarifying window expired with no reply; re-evaluating conservatively.",
            )
        if lead.status == LeadStatus.QUALIFYING:
            LeadStateMachine.transition(
                lead,
                LeadStatus.SCORED,
                actor="scorer",
                summary=f"Conservative score applied: {scoring.label.value} ({scoring.numeric_score}/100)",
            )
        if scoring.requires_human_review:
            LeadStateMachine.transition(
                lead,
                LeadStatus.HANDED_OVER,
                actor="router",
                summary=f"Unanswered lead routed to human review: {scoring.handover_reason}",
            )
        elif scoring.routing_action == RoutingAction.NURTURE_OR_PARK:
            LeadStateMachine.transition(
                lead,
                LeadStatus.CLOSED,
                actor="router",
                summary="Unanswered lead parked after conservative scoring.",
            )

        self.crm.save_lead(lead)
        return lead

    def opt_out_lead(self, lead_id: str) -> LeadRecord:
        lead = self.crm.get_lead(lead_id)
        if not lead:
            raise KeyError(f"Lead '{lead_id}' not found.")
        LeadStateMachine.transition(
            lead,
            LeadStatus.OPTED_OUT,
            actor="operator",
            summary="Lead marked Opted-out via API.",
        )
        self.crm.save_lead(lead)
        return lead

    def close_lead(self, lead_id: str) -> LeadRecord:
        lead = self.crm.get_lead(lead_id)
        if not lead:
            raise KeyError(f"Lead '{lead_id}' not found.")
        LeadStateMachine.transition(
            lead,
            LeadStatus.CLOSED,
            actor="operator",
            summary="Lead closed via operator console.",
        )
        self.crm.save_lead(lead)
        return lead

    def replay_dlq_item(self, dlq_id: str) -> PipelineOutcome:
        items = self.crm.list_error_queue()
        target = next((item for item in items if item.id == dlq_id), None)
        if not target:
            raise KeyError(f"DLQ item '{dlq_id}' not found.")
        normalized = NormalizedLead.model_validate(target.raw_payload)
        # Re-run using a fresh replay idempotency key so the lead completes processing
        replay_lead = normalized.model_copy(
            update={"idempotency_key": f"{normalized.idempotency_key}:replay:{target.id}"}
        )
        outcome = self.process_normalized(replay_lead)
        self.crm.mark_error_resolved(dlq_id, status="replayed")
        return outcome

    @staticmethod
    def _enrich_contact_from_extraction(
        lead: LeadRecord,
        extraction: QualificationExtraction,
    ) -> None:
        if not lead.contact_details.email and extraction.extracted_email:
            lead.contact_details.email = normalize_email(extraction.extracted_email)
        if not lead.contact_details.phone and extraction.extracted_phone:
            lead.contact_details.phone = normalize_phone(extraction.extracted_phone)
        if not lead.contact_details.company and extraction.company:
            lead.contact_details.company = extraction.company
        if not lead.contact_details.location and extraction.location:
            lead.contact_details.location = extraction.location
