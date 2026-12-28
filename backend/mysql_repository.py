from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import and_, delete, insert, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from mysql_database import (
    audit_events,
    invoices,
    mysql_datetime,
    organizations,
    row_mapping,
    sessions,
    utc_datetime,
    users,
)

logger = logging.getLogger(__name__)
MAX_DUPLICATE_CANDIDATES = 20


class DuplicateInvoiceFileError(Exception):
    pass


def _event_values(event: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": event["id"],
        "invoice_id": event["invoiceId"],
        "actor_id": event["actorId"],
        "action": event["action"],
        "field_name": event.get("fieldName"),
        "previous_value": event.get("previousValue"),
        "new_value": event.get("newValue"),
        "occurred_at": mysql_datetime(event["occurredAt"]),
    }


def _field_value(fields: dict[str, Any], name: str) -> Any:
    value = fields.get(name)
    return value.get("value") if isinstance(value, dict) else value


def _normalized_vendor(fields: dict[str, Any]) -> str | None:
    value = _field_value(fields, "vendorName")
    if value is None:
        return None
    import re

    normalized = "".join(re.findall(r"[a-z0-9]+", str(value).casefold()))
    return normalized[:255] or None


def _indexed_fields(fields: dict[str, Any]) -> dict[str, Any]:
    raw_date = _field_value(fields, "issueDate")
    issue_date = None
    if raw_date:
        try:
            issue_date = date.fromisoformat(str(raw_date))
        except ValueError:
            logger.warning("Ignoring invalid invoice issue date for duplicate index")

    raw_total = _field_value(fields, "total")
    total = None
    if raw_total is not None:
        try:
            total = Decimal(str(raw_total))
            if not total.is_finite():
                total = None
        except (InvalidOperation, ValueError):
            logger.warning("Ignoring invalid invoice total for duplicate index")

    currency = _field_value(fields, "currency")
    currency = str(currency).upper()[:3] if currency else None
    return {
        "vendor_normalized": _normalized_vendor(fields),
        "issue_date": issue_date,
        "total_amount": total,
        "currency": currency,
    }


def _invoice_from_row(row: Any) -> dict[str, Any]:
    value = row_mapping(row)
    job = {
        "id": value["processing_job_id"],
        "status": value["processing_status"],
        "queuedAt": utc_datetime(value["queued_at"]),
        "error": value["processing_error"],
    }
    if value["processing_started_at"] is not None:
        job["startedAt"] = utc_datetime(value["processing_started_at"])
    if value["processing_completed_at"] is not None:
        job["completedAt"] = utc_datetime(value["processing_completed_at"])
    if value["processing_failed_at"] is not None:
        job["failedAt"] = utc_datetime(value["processing_failed_at"])
    return {
        "_id": value["id"],
        "organizationId": value["organization_id"],
        "status": value["status"],
        "reviewStatus": value["review_status"],
        "revision": value["revision"],
        "document": {
            "filename": value["filename"],
            "contentType": value["content_type"],
            "sizeBytes": value["size_bytes"],
            "sha256": value["file_sha256"],
            "storageKey": value["storage_key"],
        },
        "processingJob": job,
        "fields": value["fields"],
        "riskAssessment": value["risk_assessment"],
        "documentFingerprint": value["document_fingerprint"],
        "resolvedAt": utc_datetime(value["resolved_at"]),
        "createdAt": utc_datetime(value["created_at"]),
        "updatedAt": utc_datetime(value["updated_at"]),
    }


class MySQLInvoiceRepository:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    @staticmethod
    def _base_values(invoice: dict[str, Any]) -> dict[str, Any]:
        document = invoice["document"]
        job = invoice["processingJob"]
        fields = invoice.get("fields") or {}
        return {
            "id": invoice["_id"],
            "organization_id": invoice["organizationId"],
            "status": invoice["status"],
            "review_status": invoice.get("reviewStatus", "open"),
            "revision": invoice["revision"],
            "filename": document["filename"],
            "content_type": document["contentType"],
            "size_bytes": document["sizeBytes"],
            "file_sha256": document["sha256"],
            "storage_key": document["storageKey"],
            "processing_job_id": job["id"],
            "processing_status": job["status"],
            "queued_at": mysql_datetime(job["queuedAt"]),
            "processing_started_at": mysql_datetime(job.get("startedAt")),
            "processing_completed_at": mysql_datetime(job.get("completedAt")),
            "processing_failed_at": mysql_datetime(job.get("failedAt")),
            "processing_error": job.get("error"),
            "fields": fields,
            "risk_assessment": invoice.get("riskAssessment"),
            "document_fingerprint": invoice.get("documentFingerprint"),
            **_indexed_fields(fields),
            "resolved_at": mysql_datetime(invoice.get("resolvedAt")),
            "created_at": mysql_datetime(invoice["createdAt"]),
            "updated_at": mysql_datetime(invoice["updatedAt"]),
        }

    def create(self, invoice: dict[str, Any]) -> None:
        values = self._base_values(invoice)
        try:
            with self.engine.begin() as connection:
                connection.execute(insert(invoices).values(**values))
                events = invoice.get("auditEvents", [])
                if events:
                    connection.execute(
                        insert(audit_events),
                        [_event_values(event) for event in events],
                    )
        except IntegrityError as error:
            detail = str(error.orig)
            if (
                "uq_invoice_org_file_hash" in detail
                or "invoices.organization_id, invoices.file_sha256" in detail
            ):
                raise DuplicateInvoiceFileError(
                    "This exact file is already uploaded to the organization."
                ) from error
            raise

    def find_by_file_hash(
        self, organization_id: str, file_sha256: str
    ) -> dict[str, Any] | None:
        statement = select(invoices).where(
            invoices.c.organization_id == organization_id,
            invoices.c.file_sha256 == file_sha256,
        )
        with self.engine.connect() as connection:
            row = connection.execute(statement).first()
        return _invoice_from_row(row) if row else None

    def find_by_id(
        self, invoice_id: str, organization_id: str | None = None
    ) -> dict[str, Any] | None:
        statement = select(invoices).where(invoices.c.id == invoice_id)
        if organization_id is not None:
            statement = statement.where(
                invoices.c.organization_id == organization_id
            )
        with self.engine.connect() as connection:
            row = connection.execute(statement).first()
        return _invoice_from_row(row) if row else None

    def find_recent(
        self, limit: int = 100, organization_id: str | None = None
    ) -> list[dict[str, Any]]:
        statement = select(invoices).order_by(invoices.c.created_at.desc()).limit(limit)
        if organization_id is not None:
            statement = statement.where(
                invoices.c.organization_id == organization_id
            )
        with self.engine.connect() as connection:
            rows = connection.execute(statement).all()
        return [_invoice_from_row(row) for row in rows]

    def find_duplicate_candidates(
        self,
        organization_id: str,
        exclude_invoice_id: str,
        vendor_normalized: str,
        issue_date_from: date,
        issue_date_to: date,
        minimum_total: Decimal,
        maximum_total: Decimal,
        currency: str | None = None,
        limit: int = MAX_DUPLICATE_CANDIDATES,
    ) -> list[dict[str, Any]]:
        statement = select(invoices).where(
            invoices.c.organization_id == organization_id,
            invoices.c.id != exclude_invoice_id,
            invoices.c.vendor_normalized == vendor_normalized,
            invoices.c.issue_date.between(issue_date_from, issue_date_to),
            invoices.c.total_amount.between(minimum_total, maximum_total),
            invoices.c.processing_status == "completed",
        )
        if currency:
            statement = statement.where(invoices.c.currency == currency.upper())
        statement = statement.order_by(invoices.c.issue_date.desc()).limit(
            min(max(limit, 1), MAX_DUPLICATE_CANDIDATES)
        )
        with self.engine.connect() as connection:
            rows = connection.execute(statement).all()
        return [_invoice_from_row(row) for row in rows]

    def find_events(
        self, invoice_id: str, organization_id: str | None = None
    ) -> list[dict[str, Any]] | None:
        invoice_query = select(invoices.c.id).where(invoices.c.id == invoice_id)
        if organization_id is not None:
            invoice_query = invoice_query.where(
                invoices.c.organization_id == organization_id
            )
        with self.engine.connect() as connection:
            if connection.execute(invoice_query).first() is None:
                return None
            rows = connection.execute(
                select(audit_events)
                .where(audit_events.c.invoice_id == invoice_id)
                .order_by(audit_events.c.occurred_at)
            ).all()
        return [
            {
                "id": row.id,
                "invoiceId": row.invoice_id,
                "actorId": row.actor_id,
                "action": row.action,
                "fieldName": row.field_name,
                "previousValue": row.previous_value,
                "newValue": row.new_value,
                "occurredAt": utc_datetime(row.occurred_at),
            }
            for row in rows
        ]

    def update_review(
        self,
        invoice_id: str,
        expected_revision: int,
        fields: dict[str, Any],
        events: list[dict[str, Any]],
        updated_at: datetime,
        organization_id: str | None = None,
    ) -> bool:
        with self.engine.begin() as connection:
            current_query = select(invoices).where(
                invoices.c.id == invoice_id,
                invoices.c.revision == expected_revision,
                invoices.c.status.in_(("uploaded", "needs_review")),
                invoices.c.review_status != "resolved",
            )
            if organization_id is not None:
                current_query = current_query.where(
                    invoices.c.organization_id == organization_id
                )
            current = connection.execute(
                current_query.with_for_update()
            ).first()
            if current is None:
                return False

            current_fields = dict(current.fields or {})
            risk_assessment = current.risk_assessment
            for path, value in fields.items():
                if path.startswith("fields."):
                    current_fields[path.split(".", maxsplit=1)[1]] = value
                elif path == "riskAssessment":
                    risk_assessment = value
                else:
                    raise ValueError(f"Unsupported invoice review field: {path}")

            result = connection.execute(
                update(invoices)
                .where(
                    invoices.c.id == invoice_id,
                    invoices.c.revision == expected_revision,
                    invoices.c.review_status != "resolved",
                )
                .values(
                    fields=current_fields,
                    risk_assessment=risk_assessment,
                    **_indexed_fields(current_fields),
                    updated_at=mysql_datetime(updated_at),
                    revision=invoices.c.revision + 1,
                )
            )
            if result.rowcount != 1:
                return False
            if events:
                connection.execute(
                    insert(audit_events),
                    [_event_values(event) for event in events],
                )
        return True

    def update_resolution(
        self,
        invoice_id: str,
        expected_revision: int,
        updated_at: datetime,
        event: dict[str, Any],
        organization_id: str | None = None,
    ) -> bool:
        conditions = [
            invoices.c.id == invoice_id,
            invoices.c.revision == expected_revision,
            invoices.c.processing_status.notin_(("queued", "processing")),
            invoices.c.review_status != "resolved",
        ]
        if organization_id is not None:
            conditions.append(invoices.c.organization_id == organization_id)
        with self.engine.begin() as connection:
            result = connection.execute(
                update(invoices)
                .where(and_(*conditions))
                .values(
                    review_status="resolved",
                    resolved_at=mysql_datetime(updated_at),
                    updated_at=mysql_datetime(updated_at),
                    revision=invoices.c.revision + 1,
                )
            )
            if result.rowcount != 1:
                return False
            connection.execute(insert(audit_events).values(**_event_values(event)))
        return True

    def find_next_queued(self) -> dict[str, Any] | None:
        statement = (
            select(invoices)
            .where(invoices.c.processing_status == "queued")
            .order_by(invoices.c.queued_at)
            .limit(1)
        )
        with self.engine.connect() as connection:
            row = connection.execute(statement).first()
        return _invoice_from_row(row) if row else None

    def claim_processing(self, invoice: dict[str, Any], started_at: datetime) -> bool:
        with self.engine.begin() as connection:
            result = connection.execute(
                update(invoices)
                .where(
                    invoices.c.id == invoice["_id"],
                    invoices.c.processing_job_id
                    == invoice["processingJob"]["id"],
                    invoices.c.processing_status == "queued",
                    invoices.c.status == "uploaded",
                )
                .values(
                    status="processing",
                    processing_status="processing",
                    processing_started_at=mysql_datetime(started_at),
                    updated_at=mysql_datetime(started_at),
                    revision=invoices.c.revision + 1,
                )
            )
        return result.rowcount == 1

    def complete_processing(
        self,
        invoice_id: str,
        fields: dict[str, Any],
        assessment: dict[str, Any],
        fingerprint: str | None,
        event: dict[str, Any],
        completed_at: datetime,
    ) -> bool:
        with self.engine.begin() as connection:
            result = connection.execute(
                update(invoices)
                .where(
                    invoices.c.id == invoice_id,
                    invoices.c.status == "processing",
                    invoices.c.processing_status == "processing",
                )
                .values(
                    status="needs_review",
                    processing_status="completed",
                    processing_completed_at=mysql_datetime(completed_at),
                    processing_error=None,
                    fields=fields,
                    risk_assessment=assessment,
                    document_fingerprint=fingerprint,
                    **_indexed_fields(fields),
                    updated_at=mysql_datetime(completed_at),
                    revision=invoices.c.revision + 1,
                )
            )
            if result.rowcount != 1:
                return False
            connection.execute(insert(audit_events).values(**_event_values(event)))
        return True

    def fail_processing(
        self,
        invoice_id: str,
        message: str,
        event: dict[str, Any],
        failed_at: datetime,
    ) -> bool:
        with self.engine.begin() as connection:
            result = connection.execute(
                update(invoices)
                .where(
                    invoices.c.id == invoice_id,
                    invoices.c.status == "processing",
                    invoices.c.processing_status == "processing",
                )
                .values(
                    status="processing_failed",
                    processing_status="failed",
                    processing_error=message,
                    processing_failed_at=mysql_datetime(failed_at),
                    updated_at=mysql_datetime(failed_at),
                    revision=invoices.c.revision + 1,
                )
            )
            if result.rowcount != 1:
                return False
            connection.execute(insert(audit_events).values(**_event_values(event)))
        return True


class DuplicateEmailError(Exception):
    pass


class MySQLAuthRepository:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def create_user(self, user: dict[str, Any]) -> None:
        try:
            with self.engine.begin() as connection:
                connection.execute(
                    insert(organizations).values(
                        id=user["organizationId"],
                        name=user["organizationName"],
                        created_at=mysql_datetime(user["createdAt"]),
                    )
                )
                connection.execute(
                    insert(users).values(
                        id=user["_id"],
                        organization_id=user["organizationId"],
                        name=user["name"],
                        email=user["email"],
                        password_hash=user["passwordHash"],
                        created_at=mysql_datetime(user["createdAt"]),
                    )
                )
        except IntegrityError as error:
            if (
                "uq_users_email" in str(error.orig)
                or "users.email" in str(error.orig)
            ):
                raise DuplicateEmailError(
                    "An account already exists for this email address."
                ) from error
            raise

    @staticmethod
    def _user_from_row(row: Any) -> dict[str, Any]:
        return {
            "_id": row.user_id,
            "name": row.name,
            "email": row.email,
            "passwordHash": row.password_hash,
            "organizationId": row.organization_id,
            "organizationName": row.organization_name,
            "createdAt": utc_datetime(row.created_at),
        }

    def find_user_by_email(self, email: str) -> dict[str, Any] | None:
        statement = (
            select(
                users.c.id.label("user_id"),
                users.c.name,
                users.c.email,
                users.c.password_hash,
                users.c.organization_id,
                organizations.c.name.label("organization_name"),
                users.c.created_at,
            )
            .select_from(
                users.join(
                    organizations,
                    users.c.organization_id == organizations.c.id,
                )
            )
            .where(users.c.email == email)
        )
        with self.engine.connect() as connection:
            row = connection.execute(statement).first()
        return self._user_from_row(row) if row else None

    def find_user_by_id(self, user_id: str) -> dict[str, Any] | None:
        statement = (
            select(
                users.c.id.label("user_id"),
                users.c.name,
                users.c.email,
                users.c.password_hash,
                users.c.organization_id,
                organizations.c.name.label("organization_name"),
                users.c.created_at,
            )
            .select_from(
                users.join(
                    organizations,
                    users.c.organization_id == organizations.c.id,
                )
            )
            .where(users.c.id == user_id)
        )
        with self.engine.connect() as connection:
            row = connection.execute(statement).first()
        return self._user_from_row(row) if row else None

    def create_session(self, session: dict[str, Any]) -> None:
        now = datetime.now(timezone.utc)
        with self.engine.begin() as connection:
            connection.execute(
                delete(sessions).where(sessions.c.expires_at <= mysql_datetime(now))
            )
            connection.execute(
                insert(sessions).values(
                    id=session["_id"],
                    user_id=session["userId"],
                    organization_id=session["organizationId"],
                    token_hash=session["tokenHash"],
                    created_at=mysql_datetime(session["createdAt"]),
                    expires_at=mysql_datetime(session["expiresAt"]),
                )
            )

    def find_session(
        self, token_hash: str, now: datetime
    ) -> dict[str, Any] | None:
        statement = select(sessions).where(
            sessions.c.token_hash == token_hash,
            sessions.c.expires_at > mysql_datetime(now),
        )
        with self.engine.connect() as connection:
            row = connection.execute(statement).first()
        if row is None:
            return None
        return {
            "_id": row.id,
            "userId": row.user_id,
            "organizationId": row.organization_id,
            "tokenHash": row.token_hash,
            "createdAt": utc_datetime(row.created_at),
            "expiresAt": utc_datetime(row.expires_at),
        }

    def delete_session(self, token_hash: str) -> None:
        with self.engine.begin() as connection:
            connection.execute(
                delete(sessions).where(sessions.c.token_hash == token_hash)
            )
