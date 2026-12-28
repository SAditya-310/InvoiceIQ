# InvoiceIQ frontend

The React frontend has a public landing page with sign-in and organization
sign-up. After sign-in, the default page is the workspace overview. The app
keeps invoice upload and analysis results in a dedicated **Upload & results**
section and prior uploads in a separate searchable **Invoice history** section. From an invoice's upload/review results, possible
duplicate matches can be located and highlighted in the invoice history list.
Selecting a historical invoice opens its analysis and audit activity.

## Run locally

Start MySQL and the FastAPI backend using the setup in
[`../backend/README.md`](../backend/README.md). From this directory:

```powershell
npm install
npm run dev
```

Open the local URL printed by Vite (normally `http://localhost:5173`). The API
defaults to `http://localhost:8000`; set `VITE_API_URL` before starting Vite to
use a different API URL. Use `localhost` for both the web and API URLs so the
HTTP-only session cookie works with the configured CORS origin.

Create an organization account from the landing page, or sign in with an
existing account. The API stores the session in an HTTP-only cookie; the
frontend does not store passwords or session tokens in browser storage.

Uploads are limited to PDF, JPG, and PNG, up to 15 MB. The backend runs EasyOCR
and fills supported invoice fields with extraction provenance. The API also
compares invoices using normalized fields and OCR-text fingerprints, and
checks arithmetic, date ordering, and vendor amount history. These are
review-prioritization signals, not a verdict that an invoice is fraudulent.
Review the extracted values and flags before saving corrections; changed
fields are recorded in the audit history. Risk and similarity signals
prioritize human review and are not fraud determinations. Original document
preview is not implemented yet; the review screen currently shows file
metadata, extracted fields, and analysis results.

Frontend code is grouped under `src/app`, `src/services`, `src/styles`, and
`src/assets`.
