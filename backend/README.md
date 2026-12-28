# InvoiceIQ FastAPI backend

The FastAPI service validates PDF/JPG/PNG uploads, stores originals locally,
persists accounts, invoices, sessions, and audit history in MySQL, and runs a
background worker using the Python EasyOCR processor. Extracted fields retain
their source, confidence, page, and coordinate provenance for reviewer
correction. Risk assessment prioritizes human review; it is not a fraud
determination.

## Requirements

- Python 3.10 or newer
- MySQL 8.0 or newer

## Install on Windows

Create the shared Python environment and install the processor, backend, and
test dependencies:

```powershell
cd C:\Projects\InvoiceIQ\ocr_processor
if (!(Test-Path .venv\Scripts\python.exe)) { py -3 -m venv .venv }
.\.venv\Scripts\python.exe -m pip install -e . -r ..\backend\requirements.txt -r ..\backend\requirements-dev.txt
```

## Create and connect a fresh MySQL database

Start MySQL, then run these statements with an administrator account. Choose a
strong password and keep it out of source control:

```sql
CREATE DATABASE invoiceiq CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
CREATE USER 'invoiceiq_app'@'localhost' IDENTIFIED BY 'replace-with-a-strong-password';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, INDEX, REFERENCES
ON invoiceiq.* TO 'invoiceiq_app'@'localhost';
```

Copy the environment template once, add the MySQL password in `backend\.env`,
and start the API:

```powershell
cd C:\Projects\InvoiceIQ\backend
if (!(Test-Path .env)) { Copy-Item .env.example .env }
notepad .env
..\ocr_processor\.venv\Scripts\python.exe -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

Replace `CHANGE_ME` in `MYSQL_URL` with the password for the MySQL user created
above; URL-encode special characters in the username or password. The backend
loads `backend\.env` automatically, and any environment variables already set
in the process take precedence. `.env` is ignored by Git; never commit database
credentials. The configured database must already exist. At startup, the
service checks connectivity and creates missing tables and indexes; it does
not drop existing MySQL tables.
`/health` reports `{"status":"ok","database":"connected"}` only while MySQL is
reachable.

The MySQL schema stores organizations, users, hashed server-side sessions,
invoices, and audit events. Invoice JSON columns preserve extracted fields and
risk-assessment details; indexed columns hold organization, file hash,
normalized vendor, invoice date, total, currency, and processing state. The
initial schema is created with SQLAlchemy metadata; schema upgrades should be
handled with a reviewed migration rather than destructive table recreation.

This is a **fresh database setup**: the application no longer connects to
MongoDB and does not migrate, modify, or delete any MongoDB data. Existing
MongoDB accounts and invoice records are therefore not visible to the new
application; create accounts in MySQL again as needed. Existing local document
files are not deleted.

## Duplicate detection

- Before storing a document or queueing OCR, the API calculates SHA-256 over the
  raw uploaded bytes and rejects a same-organization match with HTTP 409.
  A unique `(organization_id, file_sha256)` index also protects against
  simultaneous identical uploads.
- After OCR, the worker queries indexed MySQL columns for completed invoices
  from the same organization and normalized vendor, within the configured
  invoice-date window and ±5% of the total. Currency is also matched when
  present. The result is capped at 20 candidates before the existing
  similarity/risk scoring runs; it never loads the invoice history for
  comparison.
- `INVOICE_DUPLICATE_WINDOW_DAYS` sets the date window in days (default `90`;
  allowed range `30`–`90`). If vendor, issue date, or total is missing, the
  bounded candidate search is skipped rather than scanning history.

## Runtime configuration

- `UPLOAD_DIR` defaults to `backend/data/uploads`. Existing files in
  `api/data/uploads` are used automatically when that legacy directory exists.
- `MAX_UPLOAD_BYTES` defaults to 15 MiB.
- `WEB_ORIGIN` defaults to `http://localhost:5173`.
- `INVOICE_RISK_MEDIUM_THRESHOLD` and `INVOICE_RISK_HIGH_THRESHOLD` default to
  `25` and `60`; set integers satisfying `1 <= medium < high <= 100`.
- `PROCESSING_POLL_SECONDS` defaults to `1`.
- `SESSION_COOKIE_SECURE` should be `true` when serving the API over HTTPS;
  keep it `false` only for local HTTP development.

Use the environment under `ocr_processor\.venv` for API and test commands.
Virtual environments can stop working when moved because they store their
original paths; do not use an old `processor\.venv` if it reports a missing
`pyvenv.cfg`. Recreate the environment under `ocr_processor\.venv` using the
install commands above.

The first OCR run may download EasyOCR model files. The worker resumes queued
MySQL invoices when the API starts. Each sign-up creates an organization
workspace. Invoice list, detail, review, audit-history, and duplicate matching
are restricted to that organization. The current sign-up flow creates one
account per organization; member invitations are not implemented.

## Routes

- `POST /auth/signup` — create an organization account and sign-in session.
- `POST /auth/login` — authenticate and create a sign-in session.
- `GET /auth/me` — get the current account and organization.
- `POST /auth/logout` — revoke the current session.
- `POST /invoices` — upload a document and queue extraction (authentication required).
- `GET /invoices` — list the latest 500 invoices in the current organization.
- `GET /invoices/{invoiceId}` — fetch an invoice and extraction result.
- `PATCH /invoices/{invoiceId}/review` — save reviewer corrections with an
  expected revision and audit events.
- `PATCH /invoices/{invoiceId}/resolution` — permanently resolve an invoice
  with risk score above 10; it cannot be reopened.
- `GET /invoices/{invoiceId}/events` — read audit history.
- `GET /health` — service readiness.

Interactive API documentation is available at `http://localhost:8000/docs`.

## Test

From `backend`:

```powershell
..\ocr_processor\.venv\Scripts\python.exe -m pytest
```

Repository tests use an in-memory SQLite database to exercise the SQL schema
and query behavior. A configured MySQL server is needed for a live deployment
smoke test.
