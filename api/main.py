from __future__ import annotations

import logging
import os
import re
from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from pymongo import MongoClient

from assessment import RiskPolicy, assess_invoice
from repository import MongoInvoiceRepository
from storage import LocalFileStorage, sha256
from worker import InvoiceProcessingWorker

logger = logging.getLogger(__name__)
MAX_UPLOAD_BYTES = 15 * 1024 * 1024
ALLOWED_FORMATS = {
    ".pdf": ("application/pdf", lambda data: data.startswith(b"%PDF-")),
    ".jpg": ("image/jpeg", lambda data: data.startswith(b"\xff\xd8\xff")),
    ".jpeg": ("image/jpeg", lambda data: data.startswith(b"\xff\xd8\xff")),
    ".png": (
        "image/png",
        lambda data: data.startswith(b"\x89PNG\r\n\x1a\n"),
    ),
}
EDITABLE_FIELDS = {
    "vendorName",
    "invoiceNumber",
    "issueDate",
    "dueDate",
    "currency",
    "subtotal",
    "tax",
    "total",
}
MONEY_PATTERN = re.compile(r"^-?\d+(?:\.\d+)?$")


class ReviewFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vendorName: str | None = None
    invoiceNumber: str | None = None
    issueDate: str | None = None
    dueDate: str | None = None
    currency: str | None = None
    subtotal: str | None = None
    tax: str | None = None
    total: str | None = None

    @field_validator("issueDate", "dueDate")
    @classmethod
    def validate_date(cls, value: str | None) -> str | None:
        if value is not None:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                raise ValueError("Date fields must use YYYY-MM-DD.")
            try:
                date.fromisoformat(value)
            except ValueError as error:
                raise ValueError("Date fields must use YYYY-MM-DD.") from error
        return value

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str | None) -> str | None:
        if value is not None and not re.fullmatch(r"[A-Z]{3}", value):
            raise ValueError("Currency must be an uppercase ISO 4217 code.")
        return value

    @field_validator("subtotal", "tax", "total")
    @classmethod
    def validate_money(cls, value: str | None) -> str | None:
        if value is not None and not MONEY_PATTERN.fullmatch(value):
            raise ValueError("Money fields must be decimal strings.")
        return value


class ReviewUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expectedRevision: int = Field(gt=0)
    fields: ReviewFields


class ApiError(Exception):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        self.status_code = status_code
        self.code = code
        self.message = message


def empty_field() -> dict[str, Any]:
    return {
        "value": None,
        "confidence": None,
        "source": None,
        "pageNumber": None,
        "coordinates": None,
        "coordinateSpace": None,
    }


def empty_fields() -> dict[str, Any]:
    return {
        name: empty_field()
        for name in (
            "vendorName",
            "invoiceNumber",
            "issueDate",
            "dueDate",
            "currency",
            "subtotal",
            "tax",
            "total",
        )
    } | {"lineItems": []}


def public_invoice(invoice: dict[str, Any]) -> dict[str, Any]:
    document = {
        key: value
        for key, value in invoice["document"].items()
        if key != "storageKey"
    }
    return {
        "id": invoice["_id"],
        "status": invoice["status"],
        "revision": invoice["revision"],
        "createdAt": invoice["createdAt"],
        "updatedAt": invoice["updatedAt"],
        "document": document,
        "processingJob": invoice["processingJob"],
        "fields": invoice["fields"],
        "riskAssessment": invoice.get("riskAssessment"),
    }


def _validate_upload(file: UploadFile, data: bytes, max_bytes: int) -> tuple[str, str, str]:
    if not data:
        raise ApiError(400, "EMPTY_FILE", "Upload a non-empty invoice file.")
    if len(data) > max_bytes:
        raise ApiError(413, "UPLOAD_TOO_LARGE", "Upload exceeds the configured file size limit.")

    original_name = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    extension = Path(original_name).suffix.lower()
    file_format = ALLOWED_FORMATS.get(extension)
    if not original_name or not file_format:
        raise ApiError(
            415,
            "UNSUPPORTED_FILE_TYPE",
            "Only valid PDF, JPG, and PNG documents are supported.",
        )
    content_type, signature_check = file_format
    if file.content_type != content_type or not signature_check(data):
        raise ApiError(
            415,
            "FILE_TYPE_MISMATCH",
            "The declared file type does not match the document content.",
        )
    normalized_extension = ".jpg" if extension == ".jpeg" else extension
    return original_name, content_type, normalized_extension


def create_app(
    repository: Any = None,
    storage: Any = None,
    processor: Any = None,
    start_worker: bool = True,
    max_upload_bytes: int | None = None,
) -> FastAPI:
    if max_upload_bytes is None:
        try:
            max_upload_bytes = int(
                os.environ.get("MAX_UPLOAD_BYTES", str(MAX_UPLOAD_BYTES))
            )
        except ValueError as error:
            raise RuntimeError("MAX_UPLOAD_BYTES must be a positive integer.") from error
    if max_upload_bytes < 1:
        raise RuntimeError("MAX_UPLOAD_BYTES must be a positive integer.")
    try:
        risk_policy = RiskPolicy(
            medium_threshold=int(os.environ.get("INVOICE_RISK_MEDIUM_THRESHOLD", "25")),
            high_threshold=int(os.environ.get("INVOICE_RISK_HIGH_THRESHOLD", "60")),
        )
    except ValueError as error:
        raise RuntimeError(
            "INVOICE_RISK_MEDIUM_THRESHOLD and INVOICE_RISK_HIGH_THRESHOLD must "
            "be integers where 1 <= medium < high <= 100."
        ) from error

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        mongo_client = None
        active_repository = repository
        if active_repository is None:
            mongo_uri = os.environ.get("MONGODB_URI")
            database_name = os.environ.get("MONGODB_DB")
            if not mongo_uri or not database_name:
                raise RuntimeError("Set MONGODB_URI and MONGODB_DB before starting the API.")
            mongo_client = MongoClient(mongo_uri)
            mongo_client.admin.command("ping")
            active_repository = MongoInvoiceRepository(
                mongo_client[database_name]["invoices"]
            )
            active_repository.initialize()

        active_storage = storage or LocalFileStorage(
            os.environ.get(
                "UPLOAD_DIR",
                str(Path(__file__).parent / "data" / "uploads"),
            )
        )
        worker = None
        if start_worker:
            worker = InvoiceProcessingWorker(
                active_repository,
                active_storage,
                processor=processor,
                risk_policy=risk_policy,
                poll_interval=max(
                    0.1,
                    float(os.environ.get("PROCESSING_POLL_SECONDS", "1")),
                ),
            )
            worker.start()

        app.state.repository = active_repository
        app.state.storage = active_storage
        app.state.worker = worker
        try:
            yield
        finally:
            if worker:
                worker.stop()
            if mongo_client:
                mongo_client.close()

    app = FastAPI(
        title="InvoiceIQ API",
        version="0.2.0",
        description=(
            "Invoice upload, OCR extraction, review, similar-invoice matching, "
            "explainable risk signals, and audit history."
        ),
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            os.environ.get("WEB_ORIGIN", "http://localhost:5173"),
        ],
        allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
        allow_headers=["Content-Type"],
    )

    @app.exception_handler(ApiError)
    async def api_error_handler(request: Request, error: ApiError) -> JSONResponse:
        return JSONResponse(
            status_code=error.status_code,
            content={"code": error.code, "message": error.message},
        )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/invoices")
    def list_invoices(request: Request) -> dict[str, Any]:
        invoices = request.app.state.repository.find_recent()
        return {"invoices": [public_invoice(invoice) for invoice in invoices]}

    @app.post("/invoices", status_code=202)
    def upload_invoice(
        request: Request,
        file: UploadFile = File(...),
    ) -> dict[str, Any]:
        data = file.file.read(max_upload_bytes + 1)
        filename, content_type, extension = _validate_upload(
            file, data, max_upload_bytes
        )
        storage_key = request.app.state.storage.save(data, extension)
        now = datetime.now(timezone.utc)
        invoice_id = str(uuid4())
        invoice = {
            "_id": invoice_id,
            "status": "uploaded",
            "revision": 1,
            "document": {
                "filename": filename,
                "contentType": content_type,
                "sizeBytes": len(data),
                "sha256": sha256(data),
                "storageKey": storage_key,
            },
            "processingJob": {
                "id": str(uuid4()),
                "status": "queued",
                "queuedAt": now,
                "error": None,
            },
            "fields": empty_fields(),
            "auditEvents": [
                {
                    "id": str(uuid4()),
                    "invoiceId": invoice_id,
                    "actorId": "local-development",
                    "action": "invoice_uploaded",
                    "fieldName": None,
                    "previousValue": None,
                    "newValue": None,
                    "occurredAt": now,
                }
            ],
            "createdAt": now,
            "updatedAt": now,
        }
        try:
            request.app.state.repository.create(invoice)
        except Exception:
            try:
                request.app.state.storage.remove(storage_key)
            except Exception:
                logger.exception("Could not clean up stored file after database failure")
            raise
        return public_invoice(invoice)

    @app.get("/invoices/{invoice_id}")
    def get_invoice(invoice_id: str, request: Request) -> dict[str, Any]:
        invoice = request.app.state.repository.find_by_id(invoice_id)
        if not invoice:
            raise ApiError(404, "INVOICE_NOT_FOUND", "Invoice not found.")
        return public_invoice(invoice)

    @app.patch("/invoices/{invoice_id}/review")
    def update_review(
        invoice_id: str,
        update: ReviewUpdate,
        request: Request,
    ) -> dict[str, Any]:
        fields = update.fields.model_dump(exclude_unset=True)
        if not fields:
            raise ApiError(400, "FIELDS_REQUIRED", "Provide at least one invoice field to update.")
        unknown = set(fields) - EDITABLE_FIELDS
        if unknown:
            raise ApiError(400, "UNKNOWN_FIELD", "One or more fields cannot be updated.")

        repo = request.app.state.repository
        current = repo.find_by_id(invoice_id)
        if not current:
            raise ApiError(404, "INVOICE_NOT_FOUND", "Invoice not found.")
        if (
            current["revision"] != update.expectedRevision
            or current["status"] not in {"uploaded", "needs_review"}
        ):
            raise ApiError(
                409,
                "REVISION_CONFLICT",
                "The invoice changed or is no longer editable. Reload it before saving.",
            )

        now = datetime.now(timezone.utc)
        update_fields: dict[str, Any] = {}
        assessed_fields = dict(current["fields"])
        events = []
        for name, value in fields.items():
            previous_value = current["fields"].get(name, {}).get("value")
            if previous_value == value:
                continue
            update_fields[f"fields.{name}"] = {
                "value": value,
                "confidence": None,
                "source": "manual",
                "pageNumber": None,
                "coordinates": None,
                "coordinateSpace": None,
            }
            assessed_fields[name] = {"value": value}
            events.append(
                {
                    "id": str(uuid4()),
                    "invoiceId": invoice_id,
                    "actorId": "local-development",
                    "action": "review_field_updated",
                    "fieldName": name,
                    "previousValue": previous_value,
                    "newValue": value,
                    "occurredAt": now,
                }
            )

        if events:
            update_fields["riskAssessment"] = assess_invoice(
                invoice_id,
                assessed_fields,
                current.get("documentFingerprint"),
                repo.find_recent(limit=500),
                risk_policy,
            )
            updated = repo.update_review(
                invoice_id,
                update.expectedRevision,
                update_fields,
                events,
                now,
            )
            if not updated:
                latest = repo.find_by_id(invoice_id)
                if not latest:
                    raise ApiError(404, "INVOICE_NOT_FOUND", "Invoice not found.")
                raise ApiError(
                    409,
                    "REVISION_CONFLICT",
                    "The invoice changed while saving. Reload it before trying again.",
                )
        saved = repo.find_by_id(invoice_id)
        return public_invoice(saved)

    @app.get("/invoices/{invoice_id}/events")
    def list_events(invoice_id: str, request: Request) -> dict[str, Any]:
        events = request.app.state.repository.find_events(invoice_id)
        if events is None:
            raise ApiError(404, "INVOICE_NOT_FOUND", "Invoice not found.")
        return {"events": events}

    return app


app = create_app()
