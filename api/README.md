# InvoiceIQ FastAPI backend

The FastAPI service validates PDF/JPG/PNG uploads, stores originals locally,
persists invoice records in MongoDB, and runs a background worker using the
Python EasyOCR processor. Supported invoice fields are extracted with source,
confidence, page, and coordinate provenance, then saved for reviewer
correction. Each completed extraction is also compared with recent invoices
and checked for total-calculation inconsistencies.
The assessment includes evidence, similar-invoice candidates, a review score,
and a recommended action; it prioritizes human review and is not a fraud
determination.

## Requirements

- Python 3.10 or newer
- MongoDB

## Install and run on Windows

Create the shared Python environment and install the OCR plus API dependencies:

```powershell
cd C:\Projects\InvoiceIQ\processor
if (!(Test-Path .venv\Scripts\python.exe)) { py -3 -m venv .venv }
.\.venv\Scripts\python.exe -m pip install -e . -r ..\api\requirements-dev.txt
```

Set MongoDB configuration and start the API:

```powershell
$env:MONGODB_URI = "mongodb://127.0.0.1:27017"
$env:MONGODB_DB = "invoiceiq"
cd C:\Projects\InvoiceIQ\api
..\processor\.venv\Scripts\python.exe -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

The first OCR run may download EasyOCR model files. The worker checks MongoDB
for queued invoices, so queued uploads are resumed when the API starts.
`UPLOAD_DIR` defaults to `api/data/uploads`; `WEB_ORIGIN` defaults to
`http://localhost:5173`; and `MAX_UPLOAD_BYTES` defaults to 15 MiB.
Risk-level cutoffs default to 25 for medium and 60 for high. Override them with
`INVOICE_RISK_MEDIUM_THRESHOLD` and `INVOICE_RISK_HIGH_THRESHOLD` (integers
where `1 <= medium < high <= 100`).

This is a local development service with no authentication. Do not expose it
outside a trusted development environment.

## Routes

- `POST /invoices` — upload a document and queue extraction.
- `GET /invoices` — list the latest 100 invoices.
- `GET /invoices/{invoiceId}` — fetch an invoice and extraction result.
- `PATCH /invoices/{invoiceId}/review` — save reviewer corrections with an
  expected revision and audit events.
- `GET /invoices/{invoiceId}/events` — read the audit history.
- `GET /health` — service readiness.

Interactive API documentation is available at `http://localhost:8000/docs`.

Duplicate checks use normalized vendor/invoice identifiers, amount and
currency agreement, and a compact lexical fingerprint of OCR text; no
embedding model or external AI service is used. Only the most recent 500
invoices are considered by this first local implementation.

## Test

From `api`:

```powershell
..\processor\.venv\Scripts\python.exe -m pytest
```
