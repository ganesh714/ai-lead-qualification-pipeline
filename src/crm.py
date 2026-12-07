"""SQLite CRM repository with cross-channel deduplication, idempotency, audit logs, outbox, and DLQ."""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Callable, Optional, TypeVar

from src.models import (
    ActivityEvent,
    AuditLogEntry,
    ContactDetails,
    ErrorQueueItem,
    LeadRecord,
    LeadSource,
    NormalizedLead,
    OutboxMessage,
    utc_now,
)
from src.pii import normalize_email, normalize_ig_handle, normalize_phone

T = TypeVar("T")


class CRMWriteError(RuntimeError):
    """Raised when SQLite persistence fails after retries."""


def _merge_contacts(existing: ContactDetails, incoming: ContactDetails) -> ContactDetails:
    """Enrich existing contact details with newly observed non-empty normalized fields."""
    return ContactDetails(
        name=existing.name or incoming.name,
        email=normalize_email(existing.email) or normalize_email(incoming.email),
        phone=normalize_phone(existing.phone) or normalize_phone(incoming.phone),
        ig_handle=normalize_ig_handle(existing.ig_handle) or normalize_ig_handle(incoming.ig_handle),
        company=existing.company or incoming.company,
        location=existing.location or incoming.location,
    )


class SQLiteCRM:
    """Thread-safe SQLite repository backing the CRM, idempotency store, outbox, audit log, and DLQ."""

    def __init__(self, db_path: str = "data/leads.db") -> None:
        self.db_path = db_path
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def close(self) -> None:
        self._conn.close()

    def _with_retry(self, fn: Callable[[], T], max_retries: int = 2) -> T:
        last_err: Exception | None = None
        for attempt in range(max_retries + 1):
            try:
                return fn()
            except sqlite3.OperationalError as exc:
                last_err = exc
                if attempt < max_retries:
                    time.sleep(0.1 * (attempt + 1))
        raise CRMWriteError(f"SQLite write failed after retries: {last_err}")

    def _init_schema(self) -> None:
        cur = self._conn.cursor()
        cur.executescript(
            """
            PRAGMA journal_mode=WAL;

            CREATE TABLE IF NOT EXISTS leads (
                id TEXT PRIMARY KEY,
                email_norm TEXT,
                phone_norm TEXT,
                ig_handle_norm TEXT,
                status TEXT NOT NULL,
                score TEXT,
                owner TEXT NOT NULL,
                opted_out INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL,
                record_json TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_leads_email ON leads(email_norm);
            CREATE INDEX IF NOT EXISTS idx_leads_phone ON leads(phone_norm);
            CREATE INDEX IF NOT EXISTS idx_leads_ig ON leads(ig_handle_norm);

            CREATE TABLE IF NOT EXISTS processed_idempotency (
                idempotency_key TEXT PRIMARY KEY,
                lead_id TEXT NOT NULL,
                response_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS outbox_messages (
                id TEXT PRIMARY KEY,
                lead_id TEXT NOT NULL,
                channel TEXT NOT NULL,
                template_id TEXT NOT NULL,
                recipient TEXT NOT NULL,
                body TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS audit_logs (
                id TEXT PRIMARY KEY,
                lead_id TEXT NOT NULL,
                idempotency_key TEXT NOT NULL,
                masked_input TEXT NOT NULL,
                model_output_json TEXT NOT NULL,
                decision TEXT NOT NULL,
                action_taken TEXT NOT NULL,
                model TEXT NOT NULL,
                prompt_version TEXT NOT NULL,
                latency_ms REAL NOT NULL,
                input_tokens INTEGER NOT NULL,
                output_tokens INTEGER NOT NULL,
                estimated_cost_usd REAL NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS error_queue (
                id TEXT PRIMARY KEY,
                lead_id TEXT,
                idempotency_key TEXT NOT NULL,
                stage TEXT NOT NULL,
                error_type TEXT NOT NULL,
                error_message TEXT NOT NULL,
                raw_payload_json TEXT NOT NULL,
                retry_count INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL
            );
            """
        )
        self._conn.commit()

    # ---- Idempotency ----
    def get_idempotent_result(self, idempotency_key: str) -> Optional[dict[str, Any]]:
        row = self._conn.execute(
            "SELECT response_json FROM processed_idempotency WHERE idempotency_key = ?",
            (idempotency_key,),
        ).fetchone()
        if not row:
            return None
        return json.loads(row["response_json"])

    def save_idempotent_result(
        self,
        idempotency_key: str,
        lead_id: str,
        response: dict[str, Any],
    ) -> None:
        def _op() -> None:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO processed_idempotency
                (idempotency_key, lead_id, response_json, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (idempotency_key, lead_id, json.dumps(response, default=str), utc_now().isoformat()),
            )
            self._conn.commit()

        self._with_retry(_op)

    # ---- Cross-Channel Deduplication & Lead CRUD ----
    def find_matching_lead(self, contact: ContactDetails) -> Optional[LeadRecord]:
        """Resolve cross-channel lead identity via normalized email, phone, or IG handle."""
        email = normalize_email(contact.email)
        phone = normalize_phone(contact.phone)
        ig = normalize_ig_handle(contact.ig_handle)

        clauses: list[str] = []
        params: list[str] = []
        if email:
            clauses.append("email_norm = ?")
            params.append(email)
        if phone:
            clauses.append("phone_norm = ?")
            params.append(phone)
        if ig:
            clauses.append("ig_handle_norm = ?")
            params.append(ig)

        if not clauses:
            return None

        sql = f"SELECT record_json FROM leads WHERE {' OR '.join(clauses)} ORDER BY updated_at DESC LIMIT 1"
        row = self._conn.execute(sql, tuple(params)).fetchone()
        if not row:
            return None
        return LeadRecord.model_validate_json(row["record_json"])

    def upsert_from_normalized(self, normalized: NormalizedLead) -> tuple[LeadRecord, bool]:
        """Find existing lead across channels and merge, or create a new LeadRecord.

        Returns (lead_record, was_deduplicated).
        """
        existing = self.find_matching_lead(normalized.contact)
        if existing:
            existing.contact_details = _merge_contacts(existing.contact_details, normalized.contact)
            if normalized.source not in existing.sources_seen:
                existing.sources_seen.append(normalized.source)
            existing.updated_at = utc_now()
            existing.activity_history.append(
                ActivityEvent(
                    event_type="dedup_merged",
                    actor="crm",
                    summary=f"Merged inbound {normalized.source.value} ({normalized.channel_type.value}) submission",
                    details={"external_id": normalized.external_id, "idempotency_key": normalized.idempotency_key},
                )
            )
            self.save_lead(existing)
            return existing, True

        new_lead = LeadRecord(
            source=normalized.source,
            sources_seen=[normalized.source],
            contact_details=normalized.contact,
            activity_history=[
                ActivityEvent(
                    event_type="lead_captured",
                    actor="normalizer",
                    summary=f"Captured new lead from {normalized.source.value} ({normalized.channel_type.value})",
                    details={"external_id": normalized.external_id},
                )
            ],
        )
        self.save_lead(new_lead)
        return new_lead, False

    def save_lead(self, lead: LeadRecord) -> None:
        def _op() -> None:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO leads
                (id, email_norm, phone_norm, ig_handle_norm, status, score, owner, opted_out, updated_at, record_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    lead.id,
                    normalize_email(lead.contact_details.email),
                    normalize_phone(lead.contact_details.phone),
                    normalize_ig_handle(lead.contact_details.ig_handle),
                    lead.status.value,
                    lead.score.value if lead.score else None,
                    lead.owner,
                    int(lead.opted_out),
                    lead.updated_at.isoformat(),
                    lead.model_dump_json(),
                ),
            )
            self._conn.commit()

        self._with_retry(_op)

    def get_lead(self, lead_id: str) -> Optional[LeadRecord]:
        row = self._conn.execute("SELECT record_json FROM leads WHERE id = ?", (lead_id,)).fetchone()
        return LeadRecord.model_validate_json(row["record_json"]) if row else None

    def list_leads(self) -> list[LeadRecord]:
        rows = self._conn.execute("SELECT record_json FROM leads ORDER BY updated_at DESC").fetchall()
        return [LeadRecord.model_validate_json(r["record_json"]) for r in rows]

    # ---- Outbox, Audit Logs, and Error Queue (DLQ) ----
    def save_outbox_message(self, msg: OutboxMessage) -> None:
        def _op() -> None:
            self._conn.execute(
                """
                INSERT INTO outbox_messages
                (id, lead_id, channel, template_id, recipient, body, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    msg.id,
                    msg.lead_id,
                    msg.channel,
                    msg.template_id,
                    msg.recipient,
                    msg.body,
                    msg.status,
                    msg.created_at.isoformat(),
                ),
            )
            self._conn.commit()

        self._with_retry(_op)

    def list_outbox_messages(self, lead_id: Optional[str] = None) -> list[OutboxMessage]:
        if lead_id:
            rows = self._conn.execute(
                "SELECT * FROM outbox_messages WHERE lead_id = ? ORDER BY created_at DESC",
                (lead_id,),
            ).fetchall()
        else:
            rows = self._conn.execute("SELECT * FROM outbox_messages ORDER BY created_at DESC").fetchall()
        return [OutboxMessage(**dict(r)) for r in rows]

    def save_audit_log(self, entry: AuditLogEntry) -> None:
        def _op() -> None:
            self._conn.execute(
                """
                INSERT INTO audit_logs
                (id, lead_id, idempotency_key, masked_input, model_output_json, decision, action_taken,
                 model, prompt_version, latency_ms, input_tokens, output_tokens, estimated_cost_usd, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry.id,
                    entry.lead_id,
                    entry.idempotency_key,
                    entry.masked_input,
                    json.dumps(entry.model_output, default=str),
                    entry.decision,
                    entry.action_taken,
                    entry.model,
                    entry.prompt_version,
                    entry.latency_ms,
                    entry.input_tokens,
                    entry.output_tokens,
                    entry.estimated_cost_usd,
                    entry.created_at.isoformat(),
                ),
            )
            self._conn.commit()

        self._with_retry(_op)

    def list_audit_logs(self, lead_id: Optional[str] = None) -> list[AuditLogEntry]:
        if lead_id:
            rows = self._conn.execute(
                "SELECT * FROM audit_logs WHERE lead_id = ? ORDER BY created_at DESC",
                (lead_id,),
            ).fetchall()
        else:
            rows = self._conn.execute("SELECT * FROM audit_logs ORDER BY created_at DESC").fetchall()
        results = []
        for r in rows:
            d = dict(r)
            d["model_output"] = json.loads(d.pop("model_output_json"))
            results.append(AuditLogEntry(**d))
        return results

    def enqueue_error(self, item: ErrorQueueItem) -> None:
        def _op() -> None:
            self._conn.execute(
                """
                INSERT INTO error_queue
                (id, lead_id, idempotency_key, stage, error_type, error_message, raw_payload_json, retry_count, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item.id,
                    item.lead_id,
                    item.idempotency_key,
                    item.stage,
                    item.error_type,
                    item.error_message,
                    json.dumps(item.raw_payload, default=str),
                    item.retry_count,
                    item.status,
                    item.created_at.isoformat(),
                ),
            )
            self._conn.commit()

        self._with_retry(_op)

    def list_error_queue(self) -> list[ErrorQueueItem]:
        rows = self._conn.execute("SELECT * FROM error_queue ORDER BY created_at DESC").fetchall()
        results = []
        for r in rows:
            d = dict(r)
            d["raw_payload"] = json.loads(d.pop("raw_payload_json"))
            results.append(ErrorQueueItem(**d))
        return results

    def mark_error_resolved(self, dlq_id: str, status: str = "replayed") -> None:
        self._conn.execute("UPDATE error_queue SET status = ? WHERE id = ?", (status, dlq_id))
        self._conn.commit()
