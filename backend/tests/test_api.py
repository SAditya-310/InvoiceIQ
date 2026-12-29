from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from main import create_app, default_upload_directory
from mysql_repository import (
    DuplicateEmailError,
    DuplicateInvoiceFileError,
    InvoicesProcessingError,
)
from storage import LocalFileStorage

PNG_BYTES = b"\x89PNG\r\n\x1a\nvalid-test-png"


def test_default_upload_directory_preserves_legacy_uploads(tmp_path):
    backend_directory = tmp_path / "backend"
    legacy_directory = tmp_path / "api" / "data" / "uploads"
    legacy_directory.mkdir(parents=True)

    assert default_upload_directory(backend_directory) == legacy_directory


def test_default_upload_directory_uses_backend_data_for_new_projects(tmp_path):
    backend_directory = tmp_path / "backend"

    assert default_upload_directory(backend_directory) == (
        backend_directory / "data" / "uploads"
    )


class MemoryRepository:
    def __init__(self) -> None:
        self.invoices = {}

    def create(self, invoice):
        file_sha256 = invoice.get("document", {}).get("sha256")
        if file_sha256 and self.find_by_file_hash(
            invoice["organizationId"],
            file_sha256,
        ):
            raise DuplicateInvoiceFileError("duplicate file")
        stored = deepcopy(invoice)
        for stage in stored.get("pipelineStages", []):
            if stage["key"] == "database_queue":
                queued_at = stored["processingJob"]["queuedAt"]
                stage.update(
                    status="completed",
                    startedAt=queued_at,
                    completedAt=queued_at,
                    durationMs=0,
                )
        self.invoices[invoice["_id"]] = stored

    def delete_all(self, organization_id):
        owned = [
            invoice
            for invoice in self.invoices.values()
            if invoice.get("organizationId") == organization_id
        ]
        if any(
            invoice.get("processingJob", {}).get("status") == "processing"
            for invoice in owned
        ):
            raise InvoicesProcessingError("Wait for invoice processing to finish.")
        storage_keys = [
            invoice.get("document", {}).get("storageKey")
            for invoice in owned
            if invoice.get("document", {}).get("storageKey")
        ]
        for invoice in owned:
            self.invoices.pop(invoice["_id"])
        return storage_keys

    def find_pipeline_stages(self, invoice_id, organization_id):
        invoice = self.invoices.get(invoice_id)
        if not invoice or invoice.get("organizationId") != organization_id:
            return None
        return deepcopy(invoice.get("pipelineStages", []))

    def _finish_worker_queue(self, invoice, started_at):
        stage = next(
            (
                item
                for item in invoice.get("pipelineStages", [])
                if item["key"] == "worker_queue"
            ),
            None,
        )
        if stage:
            queued_at = stage["startedAt"]
            stage.update(
                status="completed",
                completedAt=started_at,
                durationMs=max(
                    0,
                    int((started_at - queued_at).total_seconds() * 1000),
                ),
            )

    def set_pipeline_stage(self, invoice_id, stage_key, status, occurred_at):
        invoice = self.invoices[invoice_id]
        stage = next(
            item for item in invoice["pipelineStages"] if item["key"] == stage_key
        )
        if status == "running":
            stage.update(
                status=status,
                startedAt=occurred_at,
                completedAt=None,
                durationMs=None,
            )
        else:
            started_at = stage.get("startedAt")
            duration_ms = (
                max(0, int((occurred_at - started_at).total_seconds() * 1000))
                if started_at
                else 0
            )
            stage.update(
                status=status,
                startedAt=started_at or occurred_at,
                completedAt=occurred_at,
                durationMs=duration_ms,
            )

    def find_by_file_hash(self, organization_id, file_sha256):
        return next(
            (
                deepcopy(invoice)
                for invoice in self.invoices.values()
                if invoice.get("organizationId") == organization_id
                and invoice.get("document", {}).get("sha256") == file_sha256
            ),
            None,
        )

    def find_recent(self, limit=100, organization_id=None):
        items = sorted(
            (
                invoice
                for invoice in self.invoices.values()
                if organization_id is None
                or invoice.get("organizationId") == organization_id
            ),
            key=lambda invoice: invoice["createdAt"],
            reverse=True,
        )
        return [deepcopy(invoice) for invoice in items[:limit]]

    def find_by_id(self, invoice_id, organization_id=None):
        invoice = self.invoices.get(invoice_id)
        if (
            invoice
            and organization_id is not None
            and invoice.get("organizationId") != organization_id
        ):
            return None
        return deepcopy(invoice) if invoice else None

    def find_duplicate_candidates(self, **criteria):
        candidates = []
        for invoice in self.invoices.values():
            if (
                invoice.get("organizationId") != criteria["organization_id"]
                or invoice["_id"] == criteria["exclude_invoice_id"]
            ):
                continue
            fields = invoice.get("fields", {})
            vendor = "".join(
                character.casefold()
                for character in str(fields.get("vendorName", {}).get("value", ""))
                if character.isalnum()
            )
            issue_date = fields.get("issueDate", {}).get("value")
            total = fields.get("total", {}).get("value")
            if (
                vendor == criteria["vendor_normalized"]
                and issue_date
                and criteria["issue_date_from"].isoformat()
                <= issue_date
                <= criteria["issue_date_to"].isoformat()
                and total
                and float(criteria["minimum_total"])
                <= float(total)
                <= float(criteria["maximum_total"])
                and invoice.get("processingJob", {}).get("status") == "completed"
            ):
                candidates.append(deepcopy(invoice))
        return candidates[: criteria.get("limit", 20)]

    def claim_processing(self, invoice, started_at):
        stored = self.invoices[invoice["_id"]]
        if stored["processingJob"]["status"] != "queued":
            return False
        stored["processingJob"]["status"] = "processing"
        stored["status"] = "processing"
        self._finish_worker_queue(stored, started_at)
        return True

    def find_events(self, invoice_id, organization_id=None):
        invoice = self.find_by_id(invoice_id, organization_id)
        return deepcopy(invoice["auditEvents"]) if invoice else None

    def update_review(
        self,
        invoice_id,
        expected_revision,
        fields,
        events,
        updated_at,
        organization_id=None,
    ):
        invoice = self.invoices.get(invoice_id)
        if (
            not invoice
            or (
                organization_id is not None
                and invoice.get("organizationId") != organization_id
            )
            or invoice["revision"] != expected_revision
            or invoice["status"] not in {"uploaded", "needs_review"}
            or invoice.get("reviewStatus", "open") == "resolved"
        ):
            return False
        for path, value in fields.items():
            if path.startswith("fields."):
                _, field_name = path.split(".", maxsplit=1)
                invoice["fields"][field_name] = value
            else:
                invoice[path] = value
        invoice["auditEvents"].extend(deepcopy(events))
        invoice["revision"] += 1
        invoice["updatedAt"] = updated_at
        return True

    def update_resolution(
        self,
        invoice_id,
        expected_revision,
        updated_at,
        event,
        organization_id=None,
    ):
        invoice = self.invoices.get(invoice_id)
        if (
            not invoice
            or (
                organization_id is not None
                and invoice.get("organizationId") != organization_id
            )
            or invoice["revision"] != expected_revision
            or invoice["processingJob"]["status"] in {"queued", "processing"}
        ):
            return False
        if invoice.get("reviewStatus", "open") == "resolved":
            return False
        invoice["reviewStatus"] = "resolved"
        invoice["resolvedAt"] = updated_at
        invoice["updatedAt"] = updated_at
        invoice["auditEvents"].append(deepcopy(event))
        invoice["revision"] += 1
        return True


class MemoryAuthRepository:
    def __init__(self):
        self.users = {}
        self.sessions = {}

    def create_user(self, user):
        if any(existing["email"] == user["email"] for existing in self.users.values()):
            raise DuplicateEmailError("email already registered")
        self.users[user["_id"]] = deepcopy(user)

    def find_user_by_email(self, email):
        return next(
            (deepcopy(user) for user in self.users.values() if user["email"] == email),
            None,
        )

    def find_user_by_id(self, user_id):
        user = self.users.get(user_id)
        return deepcopy(user) if user else None

    def create_session(self, session):
        self.sessions[session["tokenHash"]] = deepcopy(session)

    def find_session(self, token_hash, now):
        session = self.sessions.get(token_hash)
        return (
            deepcopy(session)
            if session and session["expiresAt"] > now
            else None
        )

    def delete_session(self, token_hash):
        self.sessions.pop(token_hash, None)

@pytest.fixture
def client(tmp_path):
    repository = MemoryRepository()
    auth_repository = MemoryAuthRepository()
    storage = LocalFileStorage(tmp_path / "uploads")
    app = create_app(
        repository=repository,
        auth_repository=auth_repository,
        storage=storage,
        start_worker=False,
        max_upload_bytes=1024,
    )
    with TestClient(app) as test_client:
        signup = test_client.post(
            "/auth/signup",
            json={
                "name": "Test Reviewer",
                "email": "reviewer@example.com",
                "organizationName": "Test Organization",
                "password": "correct-horse-73",
            },
        )
        assert signup.status_code == 201
        yield test_client, repository


def test_upload_lists_invoice_and_keeps_storage_key_private(client):
    test_client, repository = client
    response = test_client.post(
        "/invoices",
        files={"file": ("invoice.png", PNG_BYTES, "image/png")},
        headers={"Origin": "http://localhost:5173"},
    )

    assert response.status_code == 202
    invoice = response.json()
    assert invoice["status"] == "uploaded"
    assert invoice["processingJob"]["status"] == "queued"
    assert invoice["document"]["filename"] == "invoice.png"
    assert "storageKey" not in invoice["document"]
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert repository.find_by_id(invoice["id"])["document"]["storageKey"]

    listed = test_client.get("/invoices").json()["invoices"]
    assert [item["id"] for item in listed] == [invoice["id"]]

    pipeline = test_client.get(f"/invoices/{invoice['id']}/pipeline")
    assert pipeline.status_code == 200
    assert [stage["key"] for stage in pipeline.json()["stages"]] == [
        "upload_validation",
        "file_storage",
        "database_queue",
        "worker_queue",
        "ocr_extraction",
        "duplicate_candidate_lookup",
        "risk_assessment",
    ]
    assert pipeline.json()["stages"][2]["status"] == "completed"
    assert pipeline.json()["stages"][3]["status"] == "running"


def test_clear_invoices_delete_preflight_is_allowed_by_cors(client):
    test_client, _ = client

    response = test_client.options(
        "/invoices",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "DELETE",
            "Access-Control-Request-Headers": "content-type",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == (
        "http://localhost:5173"
    )
    assert "DELETE" in response.headers["access-control-allow-methods"]


def test_identical_file_reupload_is_rejected_before_saving_another_copy(
    client, tmp_path
):
    test_client, repository = client
    first = test_client.post(
        "/invoices",
        files={"file": ("invoice.png", PNG_BYTES, "image/png")},
    )
    second = test_client.post(
        "/invoices",
        files={"file": ("renamed-invoice.png", PNG_BYTES, "image/png")},
    )

    assert first.status_code == 202
    assert second.status_code == 409
    duplicate = second.json()
    assert duplicate["code"] == "DUPLICATE_UPLOAD"
    assert duplicate["details"]["invoice"]["id"] == first.json()["id"]
    assert "storageKey" not in duplicate["details"]["invoice"]["document"]
    assert len(repository.invoices) == 1
    assert len(list((tmp_path / "uploads").iterdir())) == 1


def test_clear_all_invoices_only_deletes_current_workspace_and_files(
    client, tmp_path
):
    test_client, repository = client
    first = test_client.post(
        "/invoices",
        files={"file": ("first.png", PNG_BYTES, "image/png")},
    ).json()
    first_key = repository.invoices[first["id"]]["document"]["storageKey"]

    other_signup = test_client.post(
        "/auth/signup",
        json={
            "name": "Other Reviewer",
            "email": "other-clear@example.com",
            "organizationName": "Other Organization",
            "password": "different-pass-456",
        },
    )
    assert other_signup.status_code == 201
    second = test_client.post(
        "/invoices",
        files={"file": ("second.png", PNG_BYTES + b"other", "image/png")},
    ).json()
    second_key = repository.invoices[second["id"]]["document"]["storageKey"]

    assert test_client.post(
        "/auth/login",
        json={
            "email": "reviewer@example.com",
            "password": "correct-horse-73",
        },
    ).status_code == 200
    response = test_client.delete("/invoices")

    assert response.status_code == 200
    assert response.json() == {
        "deletedCount": 1,
        "storageCleanupFailures": 0,
    }
    assert test_client.get("/invoices").json()["invoices"] == []
    assert repository.find_by_id(first["id"]) is None
    assert repository.find_by_id(second["id"]) is not None
    assert not (tmp_path / "uploads" / first_key).exists()
    assert (tmp_path / "uploads" / second_key).exists()
    assert test_client.post(
        "/auth/login",
        json={
            "email": "other-clear@example.com",
            "password": "different-pass-456",
        },
    ).status_code == 200
    assert [
        item["id"] for item in test_client.get("/invoices").json()["invoices"]
    ] == [second["id"]]


def test_clear_all_invoices_refuses_while_processing(client):
    test_client, repository = client
    invoice = test_client.post(
        "/invoices",
        files={"file": ("invoice.png", PNG_BYTES, "image/png")},
    ).json()
    repository.invoices[invoice["id"]]["processingJob"]["status"] = "processing"

    response = test_client.delete("/invoices")

    assert response.status_code == 409
    assert response.json()["code"] == "INVOICES_PROCESSING"
    assert repository.find_by_id(invoice["id"]) is not None


def test_invoice_list_includes_matches_beyond_the_previous_100_limit(client):
    test_client, repository = client
    organization_id = test_client.get("/auth/me").json()["organization"]["id"]
    created_at = datetime.now(timezone.utc)
    for index in range(125):
        invoice_id = f"invoice-{index}"
        repository.create(
            {
                "_id": invoice_id,
                "organizationId": organization_id,
                "status": "needs_review",
                "reviewStatus": "open",
                "revision": 1,
                "createdAt": created_at,
                "updatedAt": created_at,
                "document": {
                    "filename": f"{invoice_id}.png",
                    "contentType": "image/png",
                    "sizeBytes": len(PNG_BYTES),
                },
                "processingJob": {"status": "completed"},
                "fields": {},
                "riskAssessment": None,
            }
        )

    response = test_client.get("/invoices")

    assert response.status_code == 200
    assert len(response.json()["invoices"]) == 125
    assert "invoice-0" in {
        invoice["id"] for invoice in response.json()["invoices"]
    }


def test_review_updates_provenance_revision_and_audit_history(client):
    test_client, _ = client
    invoice = test_client.post(
        "/invoices",
        files={"file": ("invoice.png", PNG_BYTES, "image/png")},
    ).json()

    response = test_client.patch(
        f"/invoices/{invoice['id']}/review",
        json={
            "expectedRevision": 1,
            "fields": {
                "vendorName": "Acme Supplies",
                "subtotal": "1000.00",
                "tax": "100.00",
                "total": "1180.00",
            },
        },
    )

    assert response.status_code == 200
    saved = response.json()
    assert saved["revision"] == 2
    assert saved["fields"]["vendorName"]["value"] == "Acme Supplies"
    assert saved["fields"]["total"]["source"] == "manual"
    assert saved["riskAssessment"]["signals"][0]["code"] == "total_mismatch"
    events = test_client.get(f"/invoices/{invoice['id']}/events").json()["events"]
    assert {
        event["fieldName"] for event in events if event["fieldName"]
    } == {"vendorName", "subtotal", "tax", "total"}


def test_only_invoices_above_risk_threshold_can_be_resolved(client):
    test_client, repository = client
    low_risk_invoice = test_client.post(
        "/invoices",
        files={"file": ("invoice.png", PNG_BYTES, "image/png")},
    ).json()
    low_risk_stored = repository.invoices[low_risk_invoice["id"]]
    low_risk_stored["status"] = "needs_review"
    low_risk_stored["processingJob"]["status"] = "completed"
    low_risk_stored["riskAssessment"] = {"score": 10}

    rejected = test_client.patch(
        f"/invoices/{low_risk_invoice['id']}/resolution",
        json={"expectedRevision": 1},
    )
    assert rejected.status_code == 409
    assert rejected.json()["code"] == "RISK_THRESHOLD_NOT_MET"

    invoice = test_client.post(
        "/invoices",
        files={"file": ("invoice-2.png", PNG_BYTES + b"second", "image/png")},
    ).json()
    stored_invoice = repository.invoices[invoice["id"]]
    stored_invoice["status"] = "needs_review"
    stored_invoice["processingJob"]["status"] = "completed"
    stored_invoice["riskAssessment"] = {"score": 11}

    resolved = test_client.patch(
        f"/invoices/{invoice['id']}/resolution",
        json={"expectedRevision": 1},
    )

    assert resolved.status_code == 200
    assert resolved.json()["reviewStatus"] == "resolved"
    assert resolved.json()["status"] == "needs_review"
    assert resolved.json()["revision"] == 2

    locked_review = test_client.patch(
        f"/invoices/{invoice['id']}/review",
        json={"expectedRevision": 2, "fields": {"vendorName": "Acme Supplies"}},
    )
    assert locked_review.status_code == 409
    assert locked_review.json()["code"] == "INVOICE_RESOLVED"

    cannot_reopen = test_client.patch(
        f"/invoices/{invoice['id']}/resolution",
        json={"expectedRevision": 2, "resolved": False},
    )
    events = test_client.get(f"/invoices/{invoice['id']}/events").json()["events"]

    assert cannot_reopen.status_code == 422
    assert [event["action"] for event in events[-1:]] == ["invoice_resolved"]
    already_resolved = test_client.patch(
        f"/invoices/{invoice['id']}/resolution",
        json={"expectedRevision": 2},
    )
    assert already_resolved.status_code == 200
    assert already_resolved.json()["reviewStatus"] == "resolved"
    assert already_resolved.json()["revision"] == 2


def test_invoice_cannot_be_resolved_while_processing(client):
    test_client, _ = client
    invoice = test_client.post(
        "/invoices",
        files={"file": ("invoice.png", PNG_BYTES, "image/png")},
    ).json()

    response = test_client.patch(
        f"/invoices/{invoice['id']}/resolution",
        json={"expectedRevision": 1},
    )

    assert response.status_code == 409
    assert response.json()["code"] == "INVOICE_PROCESSING"


def test_rejects_spoofed_file_and_oversized_upload(client):
    test_client, _ = client
    spoofed = test_client.post(
        "/invoices",
        files={"file": ("invoice.png", b"not a png", "image/png")},
    )
    oversized = test_client.post(
        "/invoices",
        files={"file": ("large.png", PNG_BYTES + b"x" * 2048, "image/png")},
    )

    assert spoofed.status_code == 415
    assert spoofed.json()["code"] == "FILE_TYPE_MISMATCH"
    assert oversized.status_code == 413
    assert oversized.json()["code"] == "UPLOAD_TOO_LARGE"


def test_rejects_invalid_review_values_and_stale_revisions(client):
    test_client, _ = client
    invoice = test_client.post(
        "/invoices",
        files={"file": ("invoice.png", PNG_BYTES, "image/png")},
    ).json()
    invalid = test_client.patch(
        f"/invoices/{invoice['id']}/review",
        json={"expectedRevision": 1, "fields": {"total": "one thousand"}},
    )
    saved = test_client.patch(
        f"/invoices/{invoice['id']}/review",
        json={"expectedRevision": 1, "fields": {"vendorName": "Acme Supplies"}},
    )
    stale = test_client.patch(
        f"/invoices/{invoice['id']}/review",
        json={"expectedRevision": 1, "fields": {"total": "1000.00"}},
    )

    assert invalid.status_code == 422
    assert saved.status_code == 200
    assert stale.status_code == 409
    assert stale.json()["code"] == "REVISION_CONFLICT"


def test_returns_not_found_for_unknown_invoice(client):
    test_client, _ = client
    response = test_client.get("/invoices/not-found")

    assert response.status_code == 404
    assert response.json()["code"] == "INVOICE_NOT_FOUND"


def test_signup_login_and_duplicate_email_errors(client):
    test_client, _ = client
    test_client.post("/auth/logout")

    signed_up = test_client.post(
        "/auth/signup",
        json={
            "name": "New Reviewer",
            "email": "new@example.com",
            "organizationName": "New Organization",
            "password": "secure-pass-123",
        },
    )
    assert signed_up.status_code == 201
    assert signed_up.json()["user"]["organization"]["name"] == "New Organization"
    assert "passwordHash" not in signed_up.json()["user"]
    assert test_client.cookies.get("invoiceiq_session")

    duplicate = test_client.post(
        "/auth/signup",
        json={
            "name": "Different Name",
            "email": "NEW@example.com",
            "organizationName": "Other Organization",
            "password": "secure-pass-123",
        },
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["code"] == "EMAIL_ALREADY_REGISTERED"

    test_client.post("/auth/logout")
    invalid = test_client.post(
        "/auth/login",
        json={"email": "new@example.com", "password": "incorrect-password"},
    )
    assert invalid.status_code == 401
    assert invalid.json()["code"] == "INVALID_CREDENTIALS"

    login = test_client.post(
        "/auth/login",
        json={"email": "  NEW@example.com  ", "password": "secure-pass-123"},
    )
    assert login.status_code == 200
    assert login.json()["user"]["email"] == "new@example.com"


def test_login_reports_validation_errors_for_invalid_request(client):
    test_client, _ = client

    response = test_client.post(
        "/auth/login",
        json={"email": "not-an-email", "password": ""},
    )

    assert response.status_code == 422
    assert {tuple(error["loc"][-1:]) for error in response.json()["detail"]} == {
        ("email",),
        ("password",),
    }


def test_health_reports_injected_database_for_test_repositories(client):
    test_client, _ = client

    response = test_client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "injected"}


def test_health_reports_database_connectivity_failure(client):
    test_client, _ = client

    class UnavailableEngine:
        def connect(self):
            raise SQLAlchemyError("database unavailable")

    test_client.app.state.database_engine = UnavailableEngine()
    response = test_client.get("/health")

    assert response.status_code == 503
    assert response.json() == {
        "status": "unavailable",
        "database": "disconnected",
    }


def test_invoice_routes_require_a_valid_session(client):
    test_client, _ = client
    test_client.cookies.clear()

    response = test_client.get("/invoices")
    clear_response = test_client.delete("/invoices")

    assert response.status_code == 401
    assert response.json()["code"] == "AUTH_REQUIRED"
    assert clear_response.status_code == 401
    assert clear_response.json()["code"] == "AUTH_REQUIRED"


def test_invoice_history_is_isolated_by_organization(client):
    test_client, _ = client
    invoice = test_client.post(
        "/invoices",
        files={"file": ("invoice.png", PNG_BYTES, "image/png")},
    ).json()

    other_signup = test_client.post(
        "/auth/signup",
        json={
            "name": "Other Reviewer",
            "email": "other@example.com",
            "organizationName": "Other Organization",
            "password": "different-pass-456",
        },
    )
    assert other_signup.status_code == 201
    assert test_client.get("/invoices").json()["invoices"] == []
    assert test_client.get(f"/invoices/{invoice['id']}").status_code == 404
    assert (
        test_client.get(f"/invoices/{invoice['id']}/events").status_code == 404
    )
    assert (
        test_client.get(f"/invoices/{invoice['id']}/pipeline").status_code == 404
    )
    cross_organization_resolution = test_client.patch(
        f"/invoices/{invoice['id']}/resolution",
        json={"expectedRevision": 1},
    )
    assert cross_organization_resolution.status_code == 404
    cross_organization_review = test_client.patch(
        f"/invoices/{invoice['id']}/review",
        json={
            "expectedRevision": 1,
            "fields": {"vendorName": "Unauthorized edit"},
        },
    )
    assert cross_organization_review.status_code == 404

    login = test_client.post(
        "/auth/login",
        json={
            "email": "reviewer@example.com",
            "password": "correct-horse-73",
        },
    )
    assert login.status_code == 200
    assert [item["id"] for item in test_client.get("/invoices").json()["invoices"]] == [
        invoice["id"]
    ]


def test_logout_revokes_session_and_clears_cookie(client):
    test_client, _ = client
    token = test_client.cookies.get("invoiceiq_session")
    assert token

    response = test_client.post("/auth/logout")

    assert response.status_code == 204
    assert not test_client.cookies.get("invoiceiq_session")
    test_client.cookies.set("invoiceiq_session", token)
    assert test_client.get("/auth/me").status_code == 401
