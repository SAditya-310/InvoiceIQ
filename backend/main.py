from __future__ import annotations

import logging
import os
import re
import time
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import Depends, FastAPI, File, Request, Response, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from assessment import RiskPolicy, assess_invoice, duplicate_search_bounds
from auth import hash_password, hash_session_token, new_session_token, verify_password
from mysql_database import create_mysql_engine, initialize_database
from mysql_repository import (
    DuplicateEmailError,
    DuplicateInvoiceFileError,
    InvoicesProcessingError,
    MySQLAuthRepository,
    MySQLInvoiceRepository,
)
from storage import LocalFileStorage, sha256
from worker import InvoiceProcessingWorker

load_dotenv(Path(__file__).resolve().with_name(".env"), override=False)

logger = logging.getLogger(__name__)
MAX_UPLOAD_BYTES = 15 * 1024 * 1024
SESSION_COOKIE = "invoiceiq_session"
SESSION_LIFETIME = timedelta(hours=12)
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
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


class InvoiceResolutionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expectedRevision: int = Field(gt=0)


class SignupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=100)
    email: str = Field(min_length=3, max_length=254)
    organizationName: str = Field(min_length=2, max_length=100)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("name", "organizationName")
    @classmethod
    def validate_non_empty_name(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise ValueError("Enter at least two characters.")
        return value

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        value = value.strip().casefold()
        if not EMAIL_PATTERN.fullmatch(value):
            raise ValueError("Enter a valid email address.")
        return value


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        value = value.strip().casefold()
        if not EMAIL_PATTERN.fullmatch(value):
            raise ValueError("Enter a valid email address.")
        return value


class ApiError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details


def public_user(user: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": user["_id"],
        "name": user["name"],
        "email": user["email"],
        "organization": {
            "id": user["organizationId"],
            "name": user["organizationName"],
        },
    }


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=int(SESSION_LIFETIME.total_seconds()),
        httponly=True,
        secure=os.environ.get("SESSION_COOKIE_SECURE", "false").casefold()
        == "true",
        samesite="lax",
        path="/",
    )


_DUMMY_PASSWORD_HASH = hash_password("not-a-real-password")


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
        "reviewStatus": invoice.get("reviewStatus", "open"),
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


def default_upload_directory(backend_directory: Path | None = None) -> Path:
    backend_directory = backend_directory or Path(__file__).resolve().parent
    legacy_directory = (
        backend_directory.parent / "api" / "data" / "uploads"
    )
    if legacy_directory.is_dir():
        return legacy_directory
    return backend_directory / "data" / "uploads"


def create_app(
    repository: Any = None,
    storage: Any = None,
    processor: Any = None,
    start_worker: bool = True,
    max_upload_bytes: int | None = None,
    auth_repository: Any = None,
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
    try:
        duplicate_window_days = int(
            os.environ.get("INVOICE_DUPLICATE_WINDOW_DAYS", "90")
        )
    except ValueError as error:
        raise RuntimeError(
            "INVOICE_DUPLICATE_WINDOW_DAYS must be an integer from 30 to 90."
        ) from error
    if not 30 <= duplicate_window_days <= 90:
        raise RuntimeError(
            "INVOICE_DUPLICATE_WINDOW_DAYS must be an integer from 30 to 90."
        )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        database_engine: Engine | None = None
        worker = None
        active_repository = repository
        active_auth_repository = auth_repository
        try:
            if active_repository is None:
                mysql_url = os.environ.get("MYSQL_URL")
                if not mysql_url:
                    raise RuntimeError("Set MYSQL_URL before starting the API.")
                database_engine = create_mysql_engine(mysql_url)
                with database_engine.connect() as connection:
                    connection.execute(text("SELECT 1"))
                initialize_database(database_engine)
                active_repository = MySQLInvoiceRepository(database_engine)
                active_auth_repository = MySQLAuthRepository(database_engine)

            if active_auth_repository is None:
                raise RuntimeError("An authentication repository is required.")

            active_storage = storage or LocalFileStorage(
                os.environ.get(
                    "UPLOAD_DIR",
                    str(default_upload_directory()),
                )
            )
            app.state.repository = active_repository
            app.state.auth_repository = active_auth_repository
            app.state.database_engine = database_engine
            app.state.storage = active_storage
            app.state.worker = None
            if start_worker:
                worker = InvoiceProcessingWorker(
                    active_repository,
                    active_storage,
                    processor=processor,
                    risk_policy=risk_policy,
                    duplicate_window_days=duplicate_window_days,
                    poll_interval=max(
                        0.1,
                        float(os.environ.get("PROCESSING_POLL_SECONDS", "1")),
                    ),
                )
                app.state.worker = worker
                worker.start()
            yield
        finally:
            if worker:
                worker.stop()
            if database_engine:
                database_engine.dispose()

    app = FastAPI(
        title="InvoiceIQ API",
        version="0.3.0",
        description=(
            "Organization accounts, invoice upload, OCR extraction, review, "
            "similar-invoice matching, explainable risk signals, and audit history."
        ),
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            os.environ.get("WEB_ORIGIN", "http://localhost:5173"),
        ],
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type"],
        allow_credentials=True,
    )

    @app.exception_handler(ApiError)
    async def api_error_handler(request: Request, error: ApiError) -> JSONResponse:
        content: dict[str, Any] = {"code": error.code, "message": error.message}
        if error.details is not None:
            content["details"] = error.details
        return JSONResponse(
            status_code=error.status_code,
            content=jsonable_encoder(content),
        )

    def current_user(request: Request) -> dict[str, Any]:
        token = request.cookies.get(SESSION_COOKIE)
        if not token:
            raise ApiError(401, "AUTH_REQUIRED", "Sign in to access your workspace.")

        auth_repo = request.app.state.auth_repository
        session = auth_repo.find_session(
            hash_session_token(token),
            datetime.now(timezone.utc),
        )
        if not session:
            raise ApiError(401, "SESSION_EXPIRED", "Your session has expired. Sign in again.")
        user = auth_repo.find_user_by_id(session["userId"])
        if not user:
            raise ApiError(401, "SESSION_INVALID", "This session is no longer valid.")
        return user

    def create_session(
        user: dict[str, Any],
        response: Response,
        auth_repo: Any,
    ) -> dict[str, Any]:
        token = new_session_token()
        now = datetime.now(timezone.utc)
        auth_repo.create_session(
            {
                "_id": str(uuid4()),
                "tokenHash": hash_session_token(token),
                "userId": user["_id"],
                "organizationId": user["organizationId"],
                "createdAt": now,
                "expiresAt": now + SESSION_LIFETIME,
            }
        )
        set_session_cookie(response, token)
        return {"user": public_user(user)}

    @app.post("/auth/signup", status_code=201)
    def signup(
        details: SignupRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        user = {
            "_id": str(uuid4()),
            "name": details.name,
            "email": details.email,
            "passwordHash": hash_password(details.password),
            "organizationId": str(uuid4()),
            "organizationName": details.organizationName,
            "createdAt": datetime.now(timezone.utc),
        }
        auth_repo = request.app.state.auth_repository
        try:
            auth_repo.create_user(user)
        except DuplicateEmailError as error:
            raise ApiError(
                409,
                "EMAIL_ALREADY_REGISTERED",
                "An account already exists for this email address.",
            ) from error
        return create_session(user, response, auth_repo)

    @app.post("/auth/login")
    def login(
        details: LoginRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        auth_repo = request.app.state.auth_repository
        user = auth_repo.find_user_by_email(details.email)
        password_hash = user["passwordHash"] if user else _DUMMY_PASSWORD_HASH
        if not verify_password(details.password, password_hash) or not user:
            raise ApiError(401, "INVALID_CREDENTIALS", "Email or password is incorrect.")
        return create_session(user, response, auth_repo)

    @app.get("/auth/me")
    def get_current_user(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
        return public_user(user)

    @app.post("/auth/logout", status_code=204)
    def logout(request: Request, response: Response) -> Response:
        token = request.cookies.get(SESSION_COOKIE)
        if token:
            request.app.state.auth_repository.delete_session(
                hash_session_token(token)
            )
        response.delete_cookie(
            SESSION_COOKIE,
            httponly=True,
            secure=os.environ.get("SESSION_COOKIE_SECURE", "false").casefold()
            == "true",
            samesite="lax",
            path="/",
        )
        response.status_code = 204
        return response

    @app.get("/health", response_model=None)
    def health(request: Request) -> JSONResponse:
        database_engine = request.app.state.database_engine
        if database_engine is None:
            return JSONResponse(
                content={"status": "ok", "database": "injected"}
            )
        try:
            with database_engine.connect() as connection:
                connection.execute(text("SELECT 1"))
        except SQLAlchemyError:
            logger.exception("MySQL health check failed")
            return JSONResponse(
                status_code=503,
                content={"status": "unavailable", "database": "disconnected"},
            )
        return JSONResponse(
            content={"status": "ok", "database": "connected"}
        )

    @app.get("/invoices")
    def list_invoices(
        request: Request,
        user: dict[str, Any] = Depends(current_user),
    ) -> dict[str, Any]:
        invoices = request.app.state.repository.find_recent(
            limit=500,
            organization_id=user["organizationId"]
        )
        return {"invoices": [public_invoice(invoice) for invoice in invoices]}

    @app.delete("/invoices")
    def delete_all_invoices(
        request: Request,
        user: dict[str, Any] = Depends(current_user),
    ) -> dict[str, Any]:
        try:
            storage_keys = request.app.state.repository.delete_all(
                user["organizationId"]
            )
        except InvoicesProcessingError as error:
            raise ApiError(
                409,
                "INVOICES_PROCESSING",
                str(error),
            ) from error

        cleanup_failures = 0
        for storage_key in storage_keys:
            try:
                request.app.state.storage.remove(storage_key)
            except FileNotFoundError:
                continue
            except OSError:
                logger.exception(
                    "Could not remove an uploaded file after clearing invoices"
                )
                cleanup_failures += 1
        return {
            "deletedCount": len(storage_keys),
            "storageCleanupFailures": cleanup_failures,
        }

    @app.post("/invoices", status_code=202)
    def upload_invoice(
        request: Request,
        file: UploadFile = File(...),
        user: dict[str, Any] = Depends(current_user),
    ) -> dict[str, Any]:
        validation_started_at = datetime.now(timezone.utc)
        validation_started = time.perf_counter()
        data = file.file.read(max_upload_bytes + 1)
        filename, content_type, extension = _validate_upload(
            file, data, max_upload_bytes
        )
        file_sha256 = sha256(data)
        existing = request.app.state.repository.find_by_file_hash(
            user["organizationId"],
            file_sha256,
        )
        if existing:
            raise ApiError(
                409,
                "DUPLICATE_UPLOAD",
                "This exact invoice file has already been uploaded to your workspace.",
                details={"invoice": public_invoice(existing)},
            )
        validation_completed_at = datetime.now(timezone.utc)
        validation_duration_ms = int(
            (time.perf_counter() - validation_started) * 1000
        )

        storage_started_at = datetime.now(timezone.utc)
        storage_started = time.perf_counter()
        storage_key = request.app.state.storage.save(data, extension)
        storage_completed_at = datetime.now(timezone.utc)
        storage_duration_ms = int((time.perf_counter() - storage_started) * 1000)
        now = datetime.now(timezone.utc)
        invoice_id = str(uuid4())
        invoice = {
            "_id": invoice_id,
            "organizationId": user["organizationId"],
            "status": "uploaded",
            "reviewStatus": "open",
            "revision": 1,
            "document": {
                "filename": filename,
                "contentType": content_type,
                "sizeBytes": len(data),
                "sha256": file_sha256,
                "storageKey": storage_key,
            },
            "processingJob": {
                "id": str(uuid4()),
                "status": "queued",
                "queuedAt": now,
                "error": None,
            },
            "fields": empty_fields(),
            "pipelineStages": [
                {
                    "key": "upload_validation",
                    "name": "Upload validation and duplicate check",
                    "status": "completed",
                    "startedAt": validation_started_at,
                    "completedAt": validation_completed_at,
                    "durationMs": validation_duration_ms,
                },
                {
                    "key": "file_storage",
                    "name": "File storage",
                    "status": "completed",
                    "startedAt": storage_started_at,
                    "completedAt": storage_completed_at,
                    "durationMs": storage_duration_ms,
                },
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
                    "startedAt": now,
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
                {
                    "key": "duplicate_candidate_lookup",
                    "name": "Duplicate candidate lookup",
                    "status": "pending",
                    "startedAt": None,
                    "completedAt": None,
                    "durationMs": None,
                },
                {
                    "key": "risk_assessment",
                    "name": "Risk assessment",
                    "status": "pending",
                    "startedAt": None,
                    "completedAt": None,
                    "durationMs": None,
                },
            ],
            "auditEvents": [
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
            "createdAt": now,
            "updatedAt": now,
        }
        try:
            request.app.state.repository.create(invoice)
        except DuplicateInvoiceFileError as error:
            try:
                request.app.state.storage.remove(storage_key)
            except Exception:
                logger.exception("Could not clean up stored file after database failure")
            existing = request.app.state.repository.find_by_file_hash(
                user["organizationId"],
                file_sha256,
            )
            raise ApiError(
                409,
                "DUPLICATE_UPLOAD",
                "This exact invoice file has already been uploaded to your workspace.",
                details={
                    "invoice": public_invoice(existing) if existing else None,
                },
            ) from error
        except Exception:
            try:
                request.app.state.storage.remove(storage_key)
            except Exception:
                logger.exception("Could not clean up stored file after database failure")
            raise
        return public_invoice(invoice)

    @app.get("/invoices/{invoice_id}")
    def get_invoice(
        invoice_id: str,
        request: Request,
        user: dict[str, Any] = Depends(current_user),
    ) -> dict[str, Any]:
        invoice = request.app.state.repository.find_by_id(
            invoice_id,
            organization_id=user["organizationId"],
        )
        if not invoice:
            raise ApiError(404, "INVOICE_NOT_FOUND", "Invoice not found.")
        return public_invoice(invoice)

    @app.get("/invoices/{invoice_id}/pipeline")
    def get_invoice_pipeline(
        invoice_id: str,
        request: Request,
        user: dict[str, Any] = Depends(current_user),
    ) -> dict[str, Any]:
        stages = request.app.state.repository.find_pipeline_stages(
            invoice_id,
            organization_id=user["organizationId"],
        )
        if stages is None:
            raise ApiError(404, "INVOICE_NOT_FOUND", "Invoice not found.")
        return {"stages": stages}

    @app.patch("/invoices/{invoice_id}/review")
    def update_review(
        invoice_id: str,
        update: ReviewUpdate,
        request: Request,
        user: dict[str, Any] = Depends(current_user),
    ) -> dict[str, Any]:
        fields = update.fields.model_dump(exclude_unset=True)
        if not fields:
            raise ApiError(400, "FIELDS_REQUIRED", "Provide at least one invoice field to update.")
        unknown = set(fields) - EDITABLE_FIELDS
        if unknown:
            raise ApiError(400, "UNKNOWN_FIELD", "One or more fields cannot be updated.")

        repo = request.app.state.repository
        organization_id = user["organizationId"]
        current = repo.find_by_id(invoice_id, organization_id=organization_id)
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
        if current.get("reviewStatus", "open") == "resolved":
            raise ApiError(
                409,
                "INVOICE_RESOLVED",
                "Resolved invoices cannot be edited.",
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
                    "actorId": user["_id"],
                    "action": "review_field_updated",
                    "fieldName": name,
                    "previousValue": previous_value,
                    "newValue": value,
                    "occurredAt": now,
                }
            )

        if events:
            search_bounds = duplicate_search_bounds(
                assessed_fields,
                window_days=duplicate_window_days,
            )
            candidates = (
                repo.find_duplicate_candidates(
                    organization_id=organization_id,
                    exclude_invoice_id=invoice_id,
                    **search_bounds,
                )
                if search_bounds
                else []
            )
            update_fields["riskAssessment"] = assess_invoice(
                invoice_id,
                assessed_fields,
                current.get("documentFingerprint"),
                candidates,
                risk_policy,
            )
            updated = repo.update_review(
                invoice_id,
                update.expectedRevision,
                update_fields,
                events,
                now,
                organization_id=organization_id,
            )
            if not updated:
                latest = repo.find_by_id(
                    invoice_id,
                    organization_id=organization_id,
                )
                if not latest:
                    raise ApiError(404, "INVOICE_NOT_FOUND", "Invoice not found.")
                raise ApiError(
                    409,
                    "REVISION_CONFLICT",
                    "The invoice changed while saving. Reload it before trying again.",
                )
        saved = repo.find_by_id(invoice_id, organization_id=organization_id)
        return public_invoice(saved)

    @app.get("/invoices/{invoice_id}/events")
    def list_events(
        invoice_id: str,
        request: Request,
        user: dict[str, Any] = Depends(current_user),
    ) -> dict[str, Any]:
        events = request.app.state.repository.find_events(
            invoice_id,
            organization_id=user["organizationId"],
        )
        if events is None:
            raise ApiError(404, "INVOICE_NOT_FOUND", "Invoice not found.")
        return {"events": events}

    @app.patch("/invoices/{invoice_id}/resolution")
    def update_invoice_resolution(
        invoice_id: str,
        update: InvoiceResolutionUpdate,
        request: Request,
        user: dict[str, Any] = Depends(current_user),
    ) -> dict[str, Any]:
        repo = request.app.state.repository
        organization_id = user["organizationId"]
        current = repo.find_by_id(invoice_id, organization_id=organization_id)
        if not current:
            raise ApiError(404, "INVOICE_NOT_FOUND", "Invoice not found.")
        if current["revision"] != update.expectedRevision:
            raise ApiError(
                409,
                "REVISION_CONFLICT",
                "The invoice changed. Reload it before changing its resolution.",
            )
        if current.get("processingJob", {}).get("status") in {
            "queued",
            "processing",
        }:
            raise ApiError(
                409,
                "INVOICE_PROCESSING",
                "Wait for invoice processing to finish before resolving it.",
            )

        current_resolution = current.get("reviewStatus", "open")
        if current_resolution == "resolved":
            return public_invoice(current)
        assessment = current.get("riskAssessment") or {}
        risk_score = assessment.get("score")
        if not isinstance(risk_score, (int, float)) or risk_score <= 10:
            raise ApiError(
                409,
                "RISK_THRESHOLD_NOT_MET",
                "Only invoices with a risk score above 10 can be resolved.",
            )

        now = datetime.now(timezone.utc)
        event = {
            "id": str(uuid4()),
            "invoiceId": invoice_id,
            "actorId": user["_id"],
            "action": "invoice_resolved",
            "fieldName": "reviewStatus",
            "previousValue": current_resolution,
            "newValue": "resolved",
            "occurredAt": now,
        }
        updated = repo.update_resolution(
            invoice_id,
            update.expectedRevision,
            now,
            event,
            organization_id=organization_id,
        )
        if not updated:
            latest = repo.find_by_id(invoice_id, organization_id=organization_id)
            if not latest:
                raise ApiError(404, "INVOICE_NOT_FOUND", "Invoice not found.")
            raise ApiError(
                409,
                "REVISION_CONFLICT",
                "The invoice changed while resolving it. Reload it and try again.",
            )
        return public_invoice(
            repo.find_by_id(invoice_id, organization_id=organization_id)
        )
    return app
app = create_app()