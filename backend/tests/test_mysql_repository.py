from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, inspect

from mysql_database import initialize_database
from mysql_repository import (
    DuplicateEmailError,
    DuplicateInvoiceFileError,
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
