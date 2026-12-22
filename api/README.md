# InvoiceIQ API

The initial Node API accepts invoice uploads, validates document signatures,
stores originals on the local filesystem, and stores invoice/job metadata in
MongoDB. The upload creates a `queued` processing job; connecting a worker to
the Python processor is the next integration step.

## Requirements

- Node.js 20 or newer
- MongoDB

## Run locally

From this directory:

```powershell
npm install
$env:MONGODB_URI = "mongodb://127.0.0.1:27017"
$env:MONGODB_DB = "invoiceiq"
npm start
```

The local upload directory defaults to `api/data/uploads`. Override it with
`UPLOAD_DIR`. `MAX_UPLOAD_BYTES` defaults to 15 MiB and can be changed through
the environment.

For local development, audit records use the `local-development` actor unless
an authentication middleware sets `request.auth.userId`. The API does not yet
provide authentication and must not be exposed as a production service until
trusted authentication and authorization are added.

## Upload

```powershell
curl.exe -F "file=@C:\path\to\invoice.png" http://localhost:3000/invoices
```

The API responds with HTTP 202 and the invoice ID, lifecycle status
(`uploaded`), and processing job status (`queued`). Query that invoice with
`GET /invoices/{invoiceId}`. Stored filesystem keys are never returned by the
API.

## Test

```powershell
npm test
```
