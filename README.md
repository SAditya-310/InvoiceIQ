# InvoiceIQ

![FastAPI](https://img.shields.io/badge/API-FastAPI-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/UI-React-20232A?logo=react&logoColor=61DAFB)
![MySQL](https://img.shields.io/badge/Database-MySQL-4479A1?logo=mysql&logoColor=white)
![Python](https://img.shields.io/badge/Processor-Python-3776AB?logo=python&logoColor=white)

InvoiceIQ is an invoice intake and review application. It accepts PDF and image invoices, extracts common fields, records where extracted values came from, and gives finance users a place to correct and investigate them.

The project combines a React frontend, a FastAPI backend, MySQL persistence, local document storage, and a reusable Python OCR package. Its duplicate and risk checks are explainable review signals; they are not a fraud verdict.

## Product preview

The app has a public sign-in and organization sign-up experience, a workspace overview, invoice upload and results, searchable invoice history, review controls, and audit activity. A document preview in the review screen is not implemented yet.

### Workspace overview

![InvoiceIQ dashboard showing organization invoice counts, review indicators, risk counts, and recent uploads](./frontend/src/assets/Dashboard.png)

### Invoice history

![InvoiceIQ invoice history with search, status filters, and invoice risk scores](./frontend/src/assets/invoices.png)

### Extraction and review results

![InvoiceIQ invoice analysis screen showing a possible duplicate, extracted fields, and audit activity](./frontend/src/assets/uploads.png)

## Architecture

```mermaid
flowchart LR
    U[Finance user] --> FE[React + Vite frontend]
    FE -->|HTTP + secure session cookie| API[FastAPI backend]
    API --> AUTH[Authentication and organization access]
    API --> DB[(MySQL via SQLAlchemy)]
    API --> FS[(Local invoice files)]
    API --> Q[Processing job in MySQL]
    Q --> W[Background polling worker]
    W --> OCR[PDF text extraction / EasyOCR]
    OCR --> F[Rule-based field extraction]
    F --> R[Duplicate and arithmetic review signals]
    R --> DB
    DB --> API
    API --> FE
```

### Upload and review flow

```mermaid
sequenceDiagram
    actor User
    participant Web as React frontend
    participant API as FastAPI
    participant Files as Local storage
    participant DB as MySQL
    participant Worker as OCR worker
    participant OCR as OCR processor

    User->>Web: Choose PDF, JPG, or PNG
    Web->>API: POST /invoices
    API->>API: Check size, extension, MIME type, and file signature
    API->>Files: Save original document
    API->>DB: Create invoice and queued job
    API-->>Web: Return invoice (202 Accepted)
    Worker->>DB: Claim queued job
    Worker->>Files: Read stored document
    Worker->>OCR: Extract text and field candidates
    OCR-->>Worker: Fields with provenance
    Worker->>DB: Save results, risk signals, and audit event
    User->>Web: Review or correct extracted fields
    Web->>API: PATCH /invoices/{id}/review
    API->>DB: Save correction and audit event
```

## What is implemented

- Organization sign-up, login, logout, and current-user lookup.
- HTTP-only server-side session cookies; session token hashes are stored in MySQL.
- Organization-scoped invoice access.
- PDF, JPG, and PNG upload validation with a 15 MiB default limit.
- Duplicate file rejection using SHA-256 within an organization.
- Local storage for original invoice files.
- Background invoice processing with job status and failure tracking.
- Selectable PDF text extraction and EasyOCR for images or scanned PDF pages.
- Rule-based extraction for vendor, invoice number, dates, currency, subtotal, tax, and total, with source, page, confidence where available, and coordinates.
- Reviewer corrections with revision checks and audit events.
- Bounded duplicate candidate search using indexed invoice attributes, followed by explainable similarity scoring.
- Arithmetic checks for subtotal, tax, and total, plus review priority score and recommended action.
- Invoice processing pipeline timing/status endpoint and permanent risk resolution flow.
- React workspace overview, upload/results, searchable invoice history, and analysis views.

## Technology stack

| Area | Technology | Role |
| --- | --- | --- |
| Frontend | React 19, Vite 8, JavaScript | Workspace, upload, invoice review, and history |
| API | Python 3.10+, FastAPI, Uvicorn | HTTP routes, validation, authentication, and app lifecycle |
| Data access | SQLAlchemy 2, PyMySQL | MySQL schema and queries |
| Database | MySQL 8+ | Organizations, users, sessions, invoices, and audit events |
| OCR | EasyOCR, NumPy, PyMuPDF | Image OCR, PDF text extraction, and scanned-page rendering |
| Testing | pytest, HTTPX, SQLite in-memory | API and repository behavior checks |
| File storage | Local filesystem | Original PDFs and images |

## Repository layout

```text
InvoiceIQ/
├── backend/
│   ├── main.py                 FastAPI app, schemas, auth and invoice routes
│   ├── auth.py                 Password and session-token helpers
│   ├── mysql_database.py       SQLAlchemy tables and engine setup
│   ├── mysql_repository.py     MySQL operations for accounts and invoices
│   ├── storage.py              Local uploaded-file storage
│   ├── worker.py               Background processing loop
│   ├── assessment.py           Duplicate matching and risk signals
│   ├── openapi.yaml            API contract
│   └── tests/                  API, repository, worker, and assessment tests
├── frontend/
│   └── src/
│       ├── app/                React application and views
│       ├── services/           HTTP calls to the FastAPI backend
│       ├── styles/             Application styles
│       └── assets/             Frontend assets
└── ocr_processor/
    ├── src/invoiceiq_processor/
    │   ├── ocr.py              PDF/image text extraction
    │   ├── fields.py           Rule-based invoice field extraction
    │   └── cli.py              Run processing from the command line
    └── tests/                  OCR and field extraction tests
```

## Run locally on Windows

### Requirements

- Python 3.10 or newer
- Node.js and npm
- MySQL 8.0 or newer, running locally
- MySQL Workbench is useful for creating and inspecting the database

### 1. Create the database

Connect to your local MySQL server in Workbench and run the following. Use a new strong password in place of `CHANGE_ME`.

```sql
CREATE DATABASE invoiceiq CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
CREATE USER 'invoiceiq_app'@'localhost' IDENTIFIED BY 'CHANGE_ME';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, INDEX, REFERENCES
ON invoiceiq.* TO 'invoiceiq_app'@'localhost';
```

If the account already exists, update it instead:

```sql
ALTER USER 'invoiceiq_app'@'localhost' IDENTIFIED BY 'CHANGE_ME';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, INDEX, REFERENCES
ON invoiceiq.* TO 'invoiceiq_app'@'localhost';
```

### 2. Install Python dependencies

From PowerShell:

```powershell
cd C:\Projects\InvoiceIQ\ocr_processor
if (!(Test-Path .venv\Scripts\python.exe)) { py -3 -m venv .venv }
.\.venv\Scripts\python.exe -m pip install -e . -r ..\backend\requirements.txt -r ..\backend\requirements-dev.txt
```

EasyOCR may download pretrained model files the first time an invoice is processed.

### 3. Configure the backend

Copy the template and set the password you chose in Workbench:

```powershell
cd C:\Projects\InvoiceIQ\backend
Copy-Item .env.example .env
notepad .env
```

Set `MYSQL_URL`, for example:

```env
MYSQL_URL=mysql+pymysql://invoiceiq_app:CHANGE_ME@127.0.0.1:3306/invoiceiq?charset=utf8mb4
WEB_ORIGIN=http://localhost:5173
SESSION_COOKIE_SECURE=false
```

The backend loads `backend/.env` automatically. `.env` is ignored by Git; do not commit credentials. URL-encode special characters in the database password.

### 4. Start the API

Keep MySQL running, then run:

```powershell
cd C:\Projects\InvoiceIQ\backend
..\ocr_processor\.venv\Scripts\python.exe -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

Check health at [http://localhost:8000/health](http://localhost:8000/health). Interactive API docs are at [http://localhost:8000/docs](http://localhost:8000/docs).

### 5. Start the frontend

Open a second PowerShell window:

```powershell
cd C:\Projects\InvoiceIQ\frontend
npm install
npm run dev
```

Open the local Vite address, normally [http://localhost:5173](http://localhost:5173). Use `localhost` consistently for frontend and API so the session cookie and CORS origin match.

## API routes

| Method | Route | Purpose |
| --- | --- | --- |
| `POST` | `/auth/signup` | Create an organization and account, then start a session |
| `POST` | `/auth/login` | Authenticate and start a session |
| `GET` | `/auth/me` | Return the signed-in user and organization |
| `POST` | `/auth/logout` | Revoke the session and clear the cookie |
| `GET` | `/health` | Check API and database readiness |
| `GET` | `/invoices` | List invoices for the current organization |
| `POST` | `/invoices` | Upload and queue an invoice |
| `DELETE` | `/invoices` | Clear the current organization’s invoices and uploaded files |
| `GET` | `/invoices/{invoiceId}` | Fetch invoice details and extraction output |
| `GET` | `/invoices/{invoiceId}/pipeline` | Read processing stage status and timings |
| `PATCH` | `/invoices/{invoiceId}/review` | Save reviewer field corrections |
| `PATCH` | `/invoices/{invoiceId}/resolution` | Permanently resolve a risk-flagged invoice |
| `GET` | `/invoices/{invoiceId}/events` | Read invoice audit history |

Invoice routes require a valid session. The API also documents its schemas in `/docs` and `backend/openapi.yaml`.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `MYSQL_URL` | Required | SQLAlchemy MySQL connection URL |
| `WEB_ORIGIN` | `http://localhost:5173` | Allowed frontend origin for CORS |
| `SESSION_COOKIE_SECURE` | `false` | Set `true` when serving over HTTPS |
| `UPLOAD_DIR` | `backend/data/uploads` | Local folder for original documents |
| `MAX_UPLOAD_BYTES` | `15728640` | Maximum upload size (15 MiB) |
| `INVOICE_RISK_MEDIUM_THRESHOLD` | `25` | Medium review-score threshold |
| `INVOICE_RISK_HIGH_THRESHOLD` | `60` | High review-score threshold |
| `INVOICE_DUPLICATE_WINDOW_DAYS` | `90` | Duplicate candidate date window; allowed range 30–90 |
| `PROCESSING_POLL_SECONDS` | `1` | Worker delay when no queued job is found |

Frontend API URL defaults to `http://localhost:8000`; set `VITE_API_URL` when the API runs elsewhere.

## Run tests and build

Backend and processor tests:

```powershell
cd C:\Projects\InvoiceIQ\backend
..\ocr_processor\.venv\Scripts\python.exe -m pytest
```

Frontend production build:

```powershell
cd C:\Projects\InvoiceIQ\frontend
npm run build
```

Repository tests use SQLite in memory for SQL behavior and fakes for OCR and storage; a running MySQL instance is needed to run the complete app locally.

## Important implementation notes

- Field extraction is label/pattern-based after OCR. It can miss unusual layouts; reviewers should check values before acting on an invoice.
- Selectable PDF text is preferred when present. EasyOCR handles images and scanned PDF pages.
- Line-item extraction is not implemented yet.
- Original document preview in the frontend is not implemented yet.
- Duplicate matching uses indexed candidate filtering and similarity checks; a candidate is not proof of duplication.
- Risk scores are review-prioritization signals, not fraud probabilities or determinations.
- This project uses MySQL now. It does not connect to MongoDB or migrate old MongoDB data.
- Local uploaded files and `.env` are not committed to Git.

## More documentation

- [Backend setup and behavior](./backend/README.md)
- [Frontend setup and screens](./frontend/README.md)
- [OCR processor usage and limits](./ocr_processor/README.md)
