# InvoiceIQ web

The React and JavaScript frontend provides an invoice dashboard, file upload,
field review, recent audit activity, similar-invoice candidates, and
explainable risk signals.

## Run locally

Start MongoDB and the FastAPI backend first. From this directory:

```powershell
npm install
npm run dev
```

Open the local URL printed by Vite (normally `http://localhost:5173`). The API
defaults to `http://localhost:8000`; set `VITE_API_URL` before starting Vite to
use a different API URL.

Uploads are limited to PDF, JPG, and PNG, up to 15 MB. The backend runs EasyOCR
and fills supported invoice fields with extraction provenance. The API also
compares invoices using normalized fields and OCR-text fingerprints, and
checks arithmetic, date ordering, and vendor amount history. These are
review-prioritization signals, not a verdict that an invoice is fraudulent.
Review the extracted values and flags before saving corrections; changed
fields are recorded in the audit history. The original document preview is
not connected yet.
