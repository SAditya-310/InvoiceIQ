# InvoiceIQ

InvoiceIQ is organized into three application areas:

- [`frontend/`](./frontend/README.md) — React and Vite user interface.
- [`backend/`](./backend/README.md) — FastAPI service, authentication, invoice review, and API tests.
- [`ocr_processor/`](./ocr_processor/README.md) — reusable OCR and invoice-field extraction package.

Start with each folder's README for its setup and development commands. Tracked
source files from the old `api/`, `web/`, and `processor/` folders were moved
into the corresponding folders above. The old `api/` and `web/` source folders
are no longer needed.

The backend now uses a fresh MySQL database. MongoDB is no longer used by the
application; existing MongoDB data is left untouched and is not migrated.
Configure MySQL and run the backend using the steps in
[`backend/README.md`](./backend/README.md).

Local invoice uploads and Python virtual environments are not tracked by Git.
The backend reads legacy files from `api/data/uploads` if that directory still
exists; new uploads go to `backend/data/uploads`. Deleting the old `api/` folder
may also remove local uploads, which must be restored from a backup or the
Recycle Bin; Git cannot recover ignored upload data.
