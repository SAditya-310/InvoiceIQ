# InvoiceIQ

InvoiceIQ is an invoice review workspace that turns uploaded PDF and image
documents into structured data. It extracts invoice fields with OCR, shows
where each value came from, highlights possible duplicates and arithmetic
issues, and keeps a record of reviewer changes.

Built for small finance teams, InvoiceIQ keeps each organization's invoices
private and gives reviewers one place to upload, inspect, compare, correct, and
resolve invoices.

## Screenshots

### Workspace overview

![InvoiceIQ workspace overview](./frontend/src/assets/Dashboard.png)

### Invoice history

![InvoiceIQ searchable invoice history](./frontend/src/assets/invoices.png)

### Extraction and review

![InvoiceIQ extraction and review analysis](./frontend/src/assets/uploads.png)

## What it does

- Upload PDF, JPG, and PNG invoices
- Extract vendor, invoice number, dates, currency, subtotal, tax, and total
- Preserve the source and confidence of extracted values
- Identify possible duplicate invoices
- Flag arithmetic and other review issues
- Let reviewers correct fields and record audit activity
- Separate invoice processing, history, and review workflows
- Keep invoices and sessions scoped to each organization

Risk and duplicate signals help prioritize human review. They are not fraud
determinations.

## How it works

The React frontend sends invoices to the FastAPI backend. The backend validates
and stores the original file, queues the document in MySQL, and a background
worker processes it.

The processor prefers selectable text from PDF documents. It uses EasyOCR for
images and scanned PDF pages, then applies rule-based field extraction and
invoice review checks.

```text
React frontend
      |
      v
FastAPI backend
      |
      +--> MySQL: accounts, sessions, invoices, audit history
      +--> Local storage: original invoice files
      |
      v
Background OCR worker
      |
      v
Extracted fields + review signals
```

## Technology

| Layer | Technology |
| --- | --- |
| Frontend | React 19, Vite |
| Backend | Python, FastAPI, SQLAlchemy |
| Database | MySQL 8 |
| OCR | EasyOCR, PyMuPDF |
| Storage | Local filesystem |
| Testing | pytest, HTTPX |

## Project structure

```text
backend/          FastAPI application, database models, routes, and worker
frontend/         React workspace and invoice review interface
ocr_processor/    Reusable PDF, image, and field extraction package
```

## Run locally

You need Python 3.10+, Node.js, and MySQL 8+.

1. Create the `invoiceiq` MySQL database and an application account.
2. Copy `backend/.env.example` to `backend/.env` and set `MYSQL_URL`.
3. Create the shared Python environment and install dependencies.
4. Start FastAPI from the backend directory.
5. Start the React app from the frontend directory.

```powershell
# Python environment
cd C:\Projects\InvoiceIQ\ocr_processor
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e . -r ..\backend\requirements.txt -r ..\backend\requirements-dev.txt

# API
cd C:\Projects\InvoiceIQ\backend
Copy-Item .env.example .env
..\ocr_processor\.venv\Scripts\python.exe -m uvicorn main:app --reload --host 127.0.0.1 --port 8000

# Frontend
cd C:\Projects\InvoiceIQ\frontend
npm install
npm run dev
```

The frontend normally runs at `http://localhost:5173`. The API runs at
`http://localhost:8000`, with interactive documentation at
`http://localhost:8000/docs`.

## Tests

```powershell
cd C:\Projects\InvoiceIQ\backend
..\ocr_processor\.venv\Scripts\python.exe -m pytest

cd C:\Projects\InvoiceIQ\frontend
npm run build
```

## Current limitations

- Extraction works best with consistent, text-based invoice layouts.
- Line-item extraction is not implemented.
- Original document preview is not implemented in the frontend.
- Duplicate and risk results are review signals, not approval decisions.

## Component documentation

- [Backend](./backend/README.md)
- [Frontend](./frontend/README.md)
- [Document processor](./ocr_processor/README.md)
