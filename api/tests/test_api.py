from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from main import create_app
from storage import LocalFileStorage

PNG_BYTES = b"\x89PNG\r\n\x1a\nvalid-test-png"


class MemoryRepository:
    def __init__(self) -> None:
        self.invoices = {}

    def create(self, invoice):
        self.invoices[invoice["_id"]] = deepcopy(invoice)

    def find_recent(self, limit=100):
        items = sorted(
            self.invoices.values(),
            key=lambda invoice: invoice["createdAt"],
            reverse=True,
        )
        return [deepcopy(invoice) for invoice in items[:limit]]

    def find_by_id(self, invoice_id):
        invoice = self.invoices.get(invoice_id)
        return deepcopy(invoice) if invoice else None

    def find_events(self, invoice_id):
        invoice = self.invoices.get(invoice_id)
        return deepcopy(invoice["auditEvents"]) if invoice else None

    def update_review(self, invoice_id, expected_revision, fields, events, updated_at):
        invoice = self.invoices.get(invoice_id)
        if (
            not invoice
            or invoice["revision"] != expected_revision
            or invoice["status"] not in {"uploaded", "needs_review"}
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


@pytest.fixture
def client(tmp_path):
    repository = MemoryRepository()
    storage = LocalFileStorage(tmp_path / "uploads")
    app = create_app(
        repository=repository,
        storage=storage,
        start_worker=False,
        max_upload_bytes=1024,
    )
    with TestClient(app) as test_client:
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
