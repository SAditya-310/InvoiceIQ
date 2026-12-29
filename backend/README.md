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
The additive `invoice_pipeline_stages` table records per-invoice stage status
and elapsed time; it is created automatically alongside the existing tables.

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
- After OCR extracts the vendor, invoice number, issue date, total, and
  currency, duplicate candidate search proceeds as follows:
  1. Restrict candidates to completed invoices in the same organization, with
     the same normalized vendor and an issue date within the configured window.
  2. Search for the same normalized invoice number. This path does not require
     the totals to match.
  3. Independently search for additional candidates whose totals are within
     ±5%; currency is also matched on this amount-based path when available.
  4. Prioritize invoice-number matches and combine both result sets, capped at
     20 candidates. The worker uses indexed MySQL columns to narrow the search
     and never loads the full invoice history.
- The candidate rule is therefore: same organization **and** normalized
  vendor **and** date window **and** (same invoice number **or** total within
  ±5%). The ±5% rule is not applied to a same-invoice-number match. An
  amount-based candidate is not automatically a duplicate; later scoring
  compares vendor, identifier, amount/currency, and document-text similarity.
  A matching invoice number with a matching vendor adds 70 risk points;
  non-identifier duplicate signals add 45. A subtotal/tax/total mismatch can
  add 25 points. The score is a review signal, not a fraud probability.
- `INVOICE_DUPLICATE_WINDOW_DAYS` sets the date window in days (default `90`;
  allowed range `30`–`90`). Vendor and issue date are required. If total is
  missing, invoice-number search can still run; if both total and invoice
  number are missing, candidate search is skipped rather than scanning history.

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
- `DELETE /invoices` — permanently clear the current organization’s invoices and
  uploaded files; processing invoices must finish first.
- `GET /invoices/{invoiceId}` — fetch an invoice and extraction result.
- `GET /invoices/{invoiceId}/pipeline` — read upload and processing stage
  timings for the current organization.
- `PATCH /invoices/{invoiceId}/review` — save reviewer corrections with an
  expected revision and audit events.
- `PATCH /invoices/{invoiceId}/resolution` — permanently resolve an invoice
  with risk score above 10; it cannot be reopened.
- `GET /invoices/{invoiceId}/events` — read audit history.
- `GET /health` — service readiness.

The Upload & Results page polls pipeline timings while an invoice is queued or
processing, displaying completed durations and a live elapsed time for the
active stage. Timings include upload validation/hash checking, file storage,
database queueing, worker queue wait, OCR/field extraction, duplicate-candidate
lookup, and risk assessment.

Interactive API documentation is available at `http://localhost:8000/docs`.

## Test

From `backend`:

```powershell
..\ocr_processor\.venv\Scripts\python.exe -m pytest
```

Repository tests use an in-memory SQLite database to exercise the SQL schema
and query behavior. A configured MySQL server is needed for a live deployment
smoke test.
