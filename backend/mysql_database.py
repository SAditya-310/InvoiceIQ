from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    JSON,
    CHAR,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    Column,
    create_engine,
)
from sqlalchemy.engine import Engine


metadata = MetaData()

organizations = Table(
    "organizations",
    metadata,
    Column("id", CHAR(36), primary_key=True),
    Column("name", String(100), nullable=False),
    Column("created_at", DateTime(), nullable=False),
)

users = Table(
    "users",
    metadata,
    Column("id", CHAR(36), primary_key=True),
    Column(
        "organization_id",
        CHAR(36),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("name", String(100), nullable=False),
    Column("email", String(254), nullable=False),
    Column("password_hash", String(255), nullable=False),
    Column("created_at", DateTime(), nullable=False),
)
Index("uq_users_email", users.c.email, unique=True)

sessions = Table(
    "sessions",
    metadata,
    Column("id", CHAR(36), primary_key=True),
    Column(
        "user_id",
        CHAR(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column(
        "organization_id",
        CHAR(36),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("token_hash", CHAR(64), nullable=False),
    Column("created_at", DateTime(), nullable=False),
    Column("expires_at", DateTime(), nullable=False),
)
Index("uq_sessions_token_hash", sessions.c.token_hash, unique=True)
Index("ix_sessions_expires_at", sessions.c.expires_at)

invoices = Table(
    "invoices",
    metadata,
    Column("id", CHAR(36), primary_key=True),
    Column(
        "organization_id",
        CHAR(36),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("status", String(32), nullable=False),
    Column("review_status", String(16), nullable=False, default="open"),
    Column("revision", Integer, nullable=False),
    Column("filename", String(255), nullable=False),
    Column("content_type", String(100), nullable=False),
    Column("size_bytes", Integer, nullable=False),
    Column("file_sha256", CHAR(64), nullable=False),
    Column("storage_key", String(64), nullable=False),
    Column("processing_job_id", CHAR(36), nullable=False),
    Column("processing_status", String(24), nullable=False),
    Column("queued_at", DateTime(), nullable=False),
    Column("processing_started_at", DateTime()),
    Column("processing_completed_at", DateTime()),
    Column("processing_failed_at", DateTime()),
    Column("processing_error", String(500)),
    Column("fields", JSON, nullable=False),
    Column("risk_assessment", JSON),
    Column("document_fingerprint", CHAR(16)),
    Column("vendor_normalized", String(255)),
    Column("issue_date", Date),
    Column("total_amount", Numeric(24, 6)),
    Column("currency", String(3)),
    Column("resolved_at", DateTime()),
    Column("created_at", DateTime(), nullable=False),
    Column("updated_at", DateTime(), nullable=False),
    Index(
        "uq_invoice_org_file_hash",
        "organization_id",
        "file_sha256",
        unique=True,
    ),
    Index("ix_invoice_org_created", "organization_id", "created_at"),
    Index(
        "ix_invoice_processing_queue",
        "processing_status",
        "queued_at",
    ),
    Index(
        "ix_invoice_org_vendor_date_amount",
        "organization_id",
        "vendor_normalized",
        "issue_date",
        "total_amount",
    ),
)

audit_events = Table(
    "audit_events",
    metadata,
    Column("id", CHAR(36), primary_key=True),
    Column(
        "invoice_id",
        CHAR(36),
        ForeignKey("invoices.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("actor_id", String(36), nullable=False),
    Column("action", String(64), nullable=False),
    Column("field_name", String(64)),
    Column("previous_value", JSON),
    Column("new_value", JSON),
    Column("occurred_at", DateTime(), nullable=False),
    Index("ix_audit_invoice_occurred", "invoice_id", "occurred_at"),
)

invoice_pipeline_stages = Table(
    "invoice_pipeline_stages",
    metadata,
    Column(
        "invoice_id",
        CHAR(36),
        ForeignKey("invoices.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("stage_key", String(40), primary_key=True),
    Column("stage_name", String(80), nullable=False),
    Column("status", String(12), nullable=False),
    Column("started_at", DateTime()),
    Column("completed_at", DateTime()),
    Column("duration_ms", Integer),
)


def create_mysql_engine(url: str) -> Engine:
    return create_engine(url, pool_pre_ping=True)


def initialize_database(engine: Engine) -> None:
    metadata.create_all(engine)


def mysql_datetime(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def utc_datetime(value: datetime | None) -> datetime | None:
    if value is None or value.tzinfo is not None:
        return value
    return value.replace(tzinfo=timezone.utc)


def row_mapping(row: Any) -> dict[str, Any]:
    return dict(row._mapping)
