"""FastAPI application exposing webhooks, CRM views, handover queue, audit logs, and DLQ replay."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse

from src.config import get_settings
from src.crm import SQLiteCRM
from src.models import InstagramLeadPayload, LeadStatus, WebsiteLeadPayload
from src.pipeline import LeadPipeline

_DASHBOARD_PATH = Path(__file__).resolve().parent / "static" / "index.html"

app = FastAPI(
    title="Prewise Agentic AI Lead Automation Pipeline",
    version="0.3.0",
    description="Capture, qualify, score, follow up, or hand over inbound Instagram & Website leads.",
)

_settings = get_settings()
_crm = SQLiteCRM(_settings.crm_db_path)
_pipeline = LeadPipeline(crm=_crm, settings=_settings)


def get_pipeline() -> LeadPipeline:
    return _pipeline


@app.get("/", response_class=HTMLResponse)
def dashboard() -> HTMLResponse:
    return HTMLResponse(content=_DASHBOARD_PATH.read_text(encoding="utf-8"))


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "model": _settings.gemini_model, "prompt_version": _settings.default_prompt_version}


@app.post("/webhooks/instagram")
def ingest_instagram(
    payload: InstagramLeadPayload,
    prompt_version: str | None = Query(default=None),
) -> dict:
    outcome = get_pipeline().process_instagram(payload, prompt_version=prompt_version)
    return outcome.to_summary_dict()


@app.post("/webhooks/website")
def ingest_website(
    payload: WebsiteLeadPayload,
    prompt_version: str | None = Query(default=None),
) -> dict:
    outcome = get_pipeline().process_website(payload, prompt_version=prompt_version)
    return outcome.to_summary_dict()


@app.get("/leads")
def list_leads() -> list[dict]:
    return [lead.model_dump(mode="json") for lead in get_pipeline().crm.list_leads()]


@app.get("/leads/{lead_id}")
def get_lead(lead_id: str) -> dict:
    lead = get_pipeline().crm.get_lead(lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    return lead.model_dump(mode="json")


@app.post("/leads/{lead_id}/no-reply")
def mark_no_reply(lead_id: str) -> dict:
    try:
        updated = get_pipeline().handle_unanswered_clarification(lead_id)
        return updated.model_dump(mode="json")
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/leads/{lead_id}/opt-out")
def opt_out(lead_id: str) -> dict:
    try:
        updated = get_pipeline().opt_out_lead(lead_id)
        return updated.model_dump(mode="json")
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/leads/{lead_id}/close")
def close_lead(lead_id: str) -> dict:
    try:
        updated = get_pipeline().close_lead(lead_id)
        return updated.model_dump(mode="json")
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/handovers")
def list_handovers() -> list[dict]:
    leads = get_pipeline().crm.list_leads()
    return [
        lead.model_dump(mode="json")
        for lead in leads
        if lead.status == LeadStatus.HANDED_OVER
    ]


@app.get("/outbox")
def list_outbox(lead_id: str | None = Query(default=None)) -> list[dict]:
    return [m.model_dump(mode="json") for m in get_pipeline().crm.list_outbox_messages(lead_id=lead_id)]


@app.get("/audit-logs")
def list_audit_logs(lead_id: str | None = Query(default=None)) -> list[dict]:
    return [a.model_dump(mode="json") for a in get_pipeline().crm.list_audit_logs(lead_id=lead_id)]


@app.get("/dlq")
def list_dlq() -> list[dict]:
    return [d.model_dump(mode="json") for d in get_pipeline().crm.list_error_queue()]


@app.post("/dlq/{dlq_id}/replay")
def replay_dlq(dlq_id: str) -> dict:
    try:
        outcome = get_pipeline().replay_dlq_item(dlq_id)
        return outcome.to_summary_dict()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
