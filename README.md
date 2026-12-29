# InvoiceIQ

InvoiceIQ is a full-stack invoice intake and review platform for organizations.
It accepts PDF, JPG, and PNG documents, extracts invoice information, identifies
possible duplicates, flags calculation issues, and gives reviewers a workspace
to verify and correct results.

## Features

- Organization signup and login
- PDF, JPG, and PNG invoice uploads
- OCR-based text and invoice field extraction
- Vendor, invoice number, date, currency, subtotal, tax, and total extraction
- Duplicate invoice detection
- Arithmetic and review checks
- Invoice history and search
- Editable extraction results
- Review audit history
- Organization-level invoice isolation

## Screenshots

### Workspace Overview

![InvoiceIQ workspace overview](./frontend/src/assets/Dashboard.png)

### Invoice History

![InvoiceIQ invoice history](./frontend/src/assets/invoices.png)

### Invoice Review

![InvoiceIQ invoice review](./frontend/src/assets/uploads.png)

## Tech Stack

| Area | Technology |
| --- | --- |
| Frontend | React, Vite |
| Backend | Python, FastAPI |
| Database | MySQL |
| OCR | EasyOCR, PyMuPDF |
| Data Access | SQLAlchemy |
| Testing | pytest |

## Project Structure

```text
backend/          API, database models, authentication, and processing worker
frontend/         React web application
ocr_processor/    PDF and image text extraction package
processor/        Processing-related application files
```

## Getting Started

### Prerequisites

- Python 3.10 or newer
- Node.js and npm
- MySQL 8 or newer

### 1. Create the Database

Create a MySQL database and application account:

```sql
CREATE DATABASE invoiceiq CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
CREATE USER 'invoiceiq_app'@'localhost' IDENTIFIED BY 'replace-with-a-password';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, INDEX, REFERENCES
ON invoiceiq.* TO 'invoiceiq_app'@'localhost';
```

### 2. Configure the Backend

```powershell
cd C:\Projects\InvoiceIQ\backend
Copy-Item .env.example .env
```

Set `MYSQL_URL` in `backend/.env`:

```env
MYSQL_URL=mysql+pymysql://invoiceiq_app:replace-with-a-password@127.0.0.1:3306/invoiceiq?charset=utf8mb4
WEB_ORIGIN=http://localhost:5173
```

### 3. Install Backend and Processor Dependencies

```powershell
cd C:\Projects\InvoiceIQ\ocr_processor
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e . -r ..\backend\requirements.txt -r ..\backend\requirements-dev.txt
```

### 4. Start the Backend

```powershell
cd C:\Projects\InvoiceIQ\backend
..\ocr_processor\.venv\Scripts\python.exe -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

API documentation is available at `http://localhost:8000/docs`.

### 5. Start the Frontend

```powershell
cd C:\Projects\InvoiceIQ\frontend
npm install
npm run dev
```

The frontend is normally available at `http://localhost:5173`.

## Testing

```powershell
cd C:\Projects\InvoiceIQ\backend
..\ocr_processor\.venv\Scripts\python.exe -m pytest
```
