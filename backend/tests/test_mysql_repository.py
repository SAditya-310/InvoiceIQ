from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, func, inspect, select

from assessment import assess_invoice, duplicate_search_bounds
from mysql_database import audit_events, initialize_database, invoice_pipeline_stages
from mysql_repository import (
    DuplicateEmailError,
    DuplicateInvoiceFileError,
    InvoicesProcessingError,
    MySQLAuthRepository,
    MySQLInvoiceRepository,
)


@pytest.fixture
def database():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    initialize_database(engine)
    yield engine
    engine.dispose()


def create_user(auth_repository, email="reviewer@example.com"):
    now = datetime.now(timezone.utc)
    user = {
        "_id": str(uuid4()),
        "name": "Test Reviewer",
        "email": email,
        "passwordHash": "test-hash",
        "organizationId": str(uuid4()),
        "organizationName": "Test Organization",
        "createdAt": now,
    }
    auth_repository.create_user(user)
    return user


def create_invoice(invoice_id, organization_id, index, **overrides):
    now = datetime.now(timezone.utc)
    fields = {
        "vendorName": {"value": "Acme Supplies"},
        "issueDate": {"value": "2025-04-15"},
        "total": {"value": "100.00"},
        "currency": {"value": "USD"},
    }
    return {
        "_id": invoice_id,
        "organizationId": organization_id,
        "status": "needs_review",
        "reviewStatus": "open",
        "revision": 1,
        "document": {
            "filename": f"invoice-{index}.png",
            "contentType": "image/png",
            "sizeBytes": 100,
            "sha256": f"{index:064x}",
            "storageKey": f"{index:036d}.png",
        },
        "processingJob": {
            "id": str(uuid4()),
            "status": "completed",
            "queuedAt": now,
            "error": None,
        },
        "fields": fields,
        "auditEvents": [],
        "createdAt": now,
        "updatedAt": now,
        **overrides,
    }


def test_mysql_repositories_persist_users_sessions_and_invoices(database):
    auth_repository = MySQLAuthRepository(database)
    invoice_repository = MySQLInvoiceRepository(database)
    user = create_user(auth_repository)
    now = datetime.now(timezone.utc)
    session = {
        "_id": str(uuid4()),
        "tokenHash": "a" * 64,
        "userId": user["_id"],
        "organizationId": user["organizationId"],
        "createdAt": now,
        "expiresAt": now + timedelta(hours=12),
    }
    auth_repository.create_session(session)
    invoice = create_invoice("invoice-1", user["organizationId"], 1)
    invoice_repository.create(invoice)

    assert auth_repository.find_user_by_email(user["email"])["organizationName"] == (
        "Test Organization"
    )
    assert auth_repository.find_session(session["tokenHash"], now)["userId"] == (
        user["_id"]
    )
    assert invoice_repository.find_by_id("invoice-1")["document"]["sha256"] == (
        invoice["document"]["sha256"]
    )
    assert invoice_repository.find_by_file_hash(
        user["organizationId"], invoice["document"]["sha256"]
    )["_id"] == "invoice-1"
    with pytest.raises(DuplicateEmailError):
        auth_repository.create_user(
            {
                **user,
                "_id": str(uuid4()),
                "organizationId": str(uuid4()),
                "organizationName": "Another Organization",
            }
        )


def test_file_hash_is_unique_per_organization(database):
    auth_repository = MySQLAuthRepository(database)
    invoice_repository = MySQLInvoiceRepository(database)
    user = create_user(auth_repository)
    first = create_invoice("invoice-1", user["organizationId"], 1)
    invoice_repository.create(first)
    duplicate = create_invoice("invoice-2", user["organizationId"], 2)
    duplicate["document"]["sha256"] = first["document"]["sha256"]

    with pytest.raises(DuplicateInvoiceFileError):
        invoice_repository.create(duplicate)
    other_user = create_user(auth_repository, "other@example.com")
    duplicate["_id"] = "other-organization-invoice"
    duplicate["organizationId"] = other_user["organizationId"]
    invoice_repository.create(duplicate)


def test_delete_all_removes_only_organization_invoices_and_related_rows(database):
    auth_repository = MySQLAuthRepository(database)
    invoice_repository = MySQLInvoiceRepository(database)
    user = create_user(auth_repository)
    other_user = create_user(auth_repository, "other@example.com")
    invoice_id = "invoice-to-delete"
    now = datetime.now(timezone.utc)
    invoice = create_invoice(
        invoice_id,
        user["organizationId"],
        1,
        auditEvents=[
            {
                "id": str(uuid4()),
                "invoiceId": invoice_id,
                "actorId": user["_id"],
                "action": "invoice_uploaded",
                "fieldName": None,
                "previousValue": None,
                "newValue": None,
                "occurredAt": now,
            }
        ],
        pipelineStages=[
            {
                "key": "ocr_extraction",
                "name": "OCR and field extraction",
                "status": "pending",
                "startedAt": None,
                "completedAt": None,
                "durationMs": None,
            }
        ],
    )
    invoice_repository.create(invoice)
    other_invoice = create_invoice(
        "invoice-to-keep",
        other_user["organizationId"],
        2,
    )
    invoice_repository.create(other_invoice)

    deleted_storage_keys = invoice_repository.delete_all(user["organizationId"])

    assert deleted_storage_keys == [invoice["document"]["storageKey"]]
    assert invoice_repository.find_by_id(invoice_id) is None
    assert invoice_repository.find_by_id("invoice-to-keep") is not None
    with database.connect() as connection:
        assert connection.scalar(select(func.count()).select_from(audit_events)) == 0
        assert (
            connection.scalar(
                select(func.count()).select_from(invoice_pipeline_stages)
            )
            == 0
        )


def test_delete_all_refuses_to_remove_an_invoice_currently_processing(database):
    auth_repository = MySQLAuthRepository(database)
    invoice_repository = MySQLInvoiceRepository(database)
    user = create_user(auth_repository)
    invoice = create_invoice(
        "invoice-processing",
        user["organizationId"],
        1,
        status="processing",
        processingJob={
            "id": str(uuid4()),
            "status": "processing",
            "queuedAt": datetime.now(timezone.utc),
            "error": None,
        },
    )
    invoice_repository.create(invoice)

    with pytest.raises(InvoicesProcessingError):
        invoice_repository.delete_all(user["organizationId"])

    assert invoice_repository.find_by_id("invoice-processing") is not None


def test_pipeline_stages_persist_and_are_scoped_to_the_invoice_organization(
    database,
):
    auth_repository = MySQLAuthRepository(database)
    invoice_repository = MySQLInvoiceRepository(database)
    user = create_user(auth_repository)
    queued_at = datetime.now(timezone.utc)
    invoice_repository.create(
        create_invoice(
            "invoice-pipeline",
            user["organizationId"],
            1,
            status="uploaded",
            processingJob={
                "id": str(uuid4()),
                "status": "queued",
                "queuedAt": queued_at,
                "error": None,
            },
            pipelineStages=[
                {
                    "key": "database_queue",
                    "name": "Database queue record",
                    "status": "pending",
                    "startedAt": None,
                    "completedAt": None,
                    "durationMs": None,
                },
                {
                    "key": "worker_queue",
                    "name": "Worker queue wait",
                    "status": "running",
                    "startedAt": queued_at,
                    "completedAt": None,
                    "durationMs": None,
                },
                {
                    "key": "ocr_extraction",
                    "name": "OCR and field extraction",
                    "status": "pending",
                    "startedAt": None,
                    "completedAt": None,
                    "durationMs": None,
                },
            ],
        )
    )
    started_at = queued_at + timedelta(milliseconds=250)
    queued_invoice = invoice_repository.find_next_queued()
    assert queued_invoice is not None
    assert invoice_repository.claim_processing(queued_invoice, started_at)
    completed_at = started_at + timedelta(milliseconds=125)

    invoice_repository.set_pipeline_stage(
        "invoice-pipeline",
        "ocr_extraction",
        "running",
        started_at,
    )
    invoice_repository.set_pipeline_stage(
        "invoice-pipeline",
        "ocr_extraction",
        "completed",
        completed_at,
    )

    stages = invoice_repository.find_pipeline_stages(
        "invoice-pipeline",
        user["organizationId"],
    )
    assert stages is not None
    assert [stage["key"] for stage in stages] == [
        "database_queue",
        "worker_queue",
        "ocr_extraction",
    ]
    assert stages[0]["status"] == "completed"
    assert stages[0]["durationMs"] is not None
    assert stages[1]["status"] == "completed"
    assert stages[1]["startedAt"] == queued_at
    assert stages[1]["completedAt"] == started_at
    assert stages[1]["durationMs"] == 250
    assert stages[2] == {
        "key": "ocr_extraction",
        "name": "OCR and field extraction",
        "status": "completed",
        "startedAt": started_at,
        "completedAt": completed_at,
        "durationMs": 125,
    }
    assert (
        invoice_repository.find_pipeline_stages(
            "invoice-pipeline",
            "another-organization",
        )
        is None
    )


def test_processing_review_resolution_and_audit_updates_are_transactional(database):
    auth_repository = MySQLAuthRepository(database)
    invoice_repository = MySQLInvoiceRepository(database)
    user = create_user(auth_repository)
    invoice = create_invoice(
        "invoice-1",
        user["organizationId"],
        1,
        status="uploaded",
        processingJob={
            "id": str(uuid4()),
            "status": "queued",
            "queuedAt": datetime.now(timezone.utc),
            "error": None,
        },
    )
    invoice_repository.create(invoice)
    started_at = datetime.now(timezone.utc)

    assert invoice_repository.claim_processing(invoice, started_at)
    assert not invoice_repository.claim_processing(invoice, started_at)
    extracted_fields = {
        "vendorName": {"value": "Acme Supplies"},
        "issueDate": {"value": "2025-04-15"},
        "total": {"value": "100.00"},
        "currency": {"value": "USD"},
    }
    completed_event = {
        "id": str(uuid4()),
        "invoiceId": "invoice-1",
        "actorId": "invoice-processor",
        "action": "extraction_completed",
        "fieldName": None,
        "previousValue": None,
        "newValue": None,
        "occurredAt": started_at,
    }
    assert invoice_repository.complete_processing(
        "invoice-1",
        extracted_fields,
        {"score": 12, "signals": []},
        "a" * 16,
        completed_event,
        started_at,
    )
    saved = invoice_repository.find_by_id("invoice-1")
    assert saved["revision"] == 3
    assert saved["processingJob"]["status"] == "completed"
    assert saved["riskAssessment"]["score"] == 12

    review_event = {
        **completed_event,
        "id": str(uuid4()),
        "actorId": user["_id"],
        "action": "review_field_updated",
        "fieldName": "vendorName",
        "previousValue": "Acme Supplies",
        "newValue": "ACME Supplies",
    }
    assert invoice_repository.update_review(
        "invoice-1",
        3,
        {"fields.vendorName": {"value": "ACME Supplies"}},
        [review_event],
        started_at,
        organization_id=user["organizationId"],
    )
    assert not invoice_repository.update_review(
        "invoice-1",
        3,
        {"fields.vendorName": {"value": "Stale edit"}},
        [],
        started_at,
        organization_id=user["organizationId"],
    )
    reviewed = invoice_repository.find_by_id("invoice-1")
    assert reviewed["revision"] == 4
    assert reviewed["fields"]["vendorName"]["value"] == "ACME Supplies"
    assert len(invoice_repository.find_events("invoice-1")) == 2


def test_candidate_query_is_indexed_bounded_and_limited_to_twenty(database):
    auth_repository = MySQLAuthRepository(database)
    invoice_repository = MySQLInvoiceRepository(database)
    user = create_user(auth_repository)
    other_user = create_user(auth_repository, "other@example.com")
    for index in range(25):
        invoice_repository.create(
            create_invoice(f"candidate-{index}", user["organizationId"], index + 1)
        )
    invoice_repository.create(
        create_invoice(
            "different-vendor",
            user["organizationId"],
            30,
            fields={
                "vendorName": {"value": "Different Co"},
                "issueDate": {"value": "2025-04-15"},
                "total": {"value": "100.00"},
                "currency": {"value": "USD"},
            },
        )
    )
    invoice_repository.create(
        create_invoice(
            "outside-date",
            user["organizationId"],
            31,
            fields={
                "vendorName": {"value": "Acme Supplies"},
                "issueDate": {"value": "2025-07-15"},
                "total": {"value": "100.00"},
                "currency": {"value": "USD"},
            },
        )
    )
    invoice_repository.create(
        create_invoice("other-organization", other_user["organizationId"], 32)
    )

    candidates = invoice_repository.find_duplicate_candidates(
        organization_id=user["organizationId"],
        exclude_invoice_id="new-invoice",
        vendor_normalized="acmesupplies",
        issue_date_from=date(2025, 1, 15),
        issue_date_to=date(2025, 7, 14),
        minimum_total=Decimal("95"),
        maximum_total=Decimal("105"),
        currency="usd",
        limit=100,
    )

    assert len(candidates) == 20
    assert {candidate["_id"] for candidate in candidates}.issubset(
        {f"candidate-{index}" for index in range(25)}
    )
    indexes = inspect(database).get_indexes("invoices")
    assert any(
        index["name"] == "ix_invoice_org_vendor_date_amount"
        for index in indexes
    )
    assert any(
        index["name"] == "uq_invoice_org_file_hash" and index["unique"]
        for index in indexes
    )


def test_candidate_query_finds_same_invoice_number_despite_different_total(database):
    auth_repository = MySQLAuthRepository(database)
    invoice_repository = MySQLInvoiceRepository(database)
    user = create_user(auth_repository)
    previous_fields = {
        "vendorName": {"value": "TechSupply Solutions Pvt Ltd Plot No 12"},
        "invoiceNumber": {"value": "INV 2026 1045"},
        "issueDate": {"value": "2026-12-10"},
        "currency": {"value": "INR"},
        "total": {"value": "61065.00"},
    }
    current_fields = {
        **previous_fields,
        "invoiceNumber": {"value": "INV-2026-1045"},
        "total": {"value": "148975.00"},
    }
    previous = create_invoice(
        "previous-invoice",
        user["organizationId"],
        1,
        fields=previous_fields,
    )
    invoice_repository.create(previous)

    bounds = duplicate_search_bounds(current_fields)
    assert bounds is not None
    candidates = invoice_repository.find_duplicate_candidates(
        organization_id=user["organizationId"],
        exclude_invoice_id="current-invoice",
        **bounds,
    )

    assert [candidate["_id"] for candidate in candidates] == ["previous-invoice"]
    assessment = assess_invoice(
        "current-invoice",
        current_fields,
        None,
        candidates,
    )
    assert assessment["score"] == 70
    assert assessment["signals"][0]["code"] == "possible_duplicate"
    assert "same invoice number" in assessment["similarInvoices"][0]["matchedOn"]
