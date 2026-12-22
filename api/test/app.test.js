import test from "node:test";
import assert from "node:assert/strict";
import { createServer } from "node:http";
import { createApp } from "../src/app.js";
import { validateUpload } from "../src/upload-validation.js";

const invoice = {
  _id: "invoice-1",
  status: "uploaded",
  revision: 1,
  createdAt: new Date("2026-01-01T00:00:00Z"),
  updatedAt: new Date("2026-01-01T00:00:00Z"),
  document: {
    filename: "sample.png",
    contentType: "image/png",
    sizeBytes: 8,
    sha256: "a".repeat(64),
    storageKey: "private-storage-key.png",
  },
  processingJob: {
    id: "job-1",
    status: "queued",
    queuedAt: new Date("2026-01-01T00:00:00Z"),
    error: null,
  },
  fields: {},
};

async function withServer(app, run) {
  const server = createServer(app);
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const address = server.address();
  try {
    await run(`http://127.0.0.1:${address.port}`);
  } finally {
    await new Promise((resolve, reject) =>
      server.close((error) => (error ? reject(error) : resolve())),
    );
  }
}

test("upload returns accepted invoice without exposing storage key", async () => {
  const service = {
    upload: async () => invoice,
    getById: async () => invoice,
    getEvents: async () => [],
  };
  await withServer(createApp({ invoiceService: service }), async (baseUrl) => {
    const form = new FormData();
    form.set(
      "file",
      new Blob([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a])], {
        type: "image/png",
      }),
      "sample.png",
    );
    const response = await fetch(`${baseUrl}/invoices`, {
      method: "POST",
      body: form,
    });

    assert.equal(response.status, 202);
    const body = await response.json();
    assert.equal(body.id, "invoice-1");
    assert.equal(body.processingJob.status, "queued");
    assert.equal(body.document.storageKey, undefined);
  });
});

test("upload rejects unsupported file signatures", async () => {
  const service = {
    upload: async (file) => validateUpload(file),
    getById: async () => invoice,
    getEvents: async () => [],
  };
  await withServer(createApp({ invoiceService: service }), async (baseUrl) => {
    const form = new FormData();
    form.set(
      "file",
      new Blob(["not an image"], { type: "image/png" }),
      "sample.png",
    );
    const response = await fetch(`${baseUrl}/invoices`, {
      method: "POST",
      body: form,
    });

    assert.equal(response.status, 415);
    assert.equal((await response.json()).code, "UNSUPPORTED_FILE_TYPE");
  });
});
