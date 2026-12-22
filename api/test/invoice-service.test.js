import test from "node:test";
import assert from "node:assert/strict";
import { InvoiceService } from "../src/invoice-service.js";

const png = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
const upload = {
  originalname: "invoice.png",
  mimetype: "image/png",
  buffer: png,
};

test("creates invoice metadata and a queued processing job", async () => {
  let savedKey;
  let persisted;
  const service = new InvoiceService({
    storage: {
      save: async () => {
        savedKey = "stored.png";
        return savedKey;
      },
      remove: async () => {},
    },
    repository: {
      create: async (invoice) => {
        persisted = invoice;
      },
    },
    resolveActorId: () => "local-development",
  });

  const created = await service.upload(upload, {});

  assert.equal(created.status, "uploaded");
  assert.equal(created.processingJob.status, "queued");
  assert.equal(created.document.storageKey, savedKey);
  assert.equal(created.document.sha256.length, 64);
  assert.equal(created.auditEvents[0].actorId, "local-development");
  assert.equal(created.auditEvents[0].invoiceId, created._id);
  assert.equal(created.fields.total.value, null);
  assert.equal(persisted, created);
});

test("removes the stored file if invoice persistence fails", async () => {
  let removedKey;
  const persistenceError = new Error("MongoDB unavailable");
  const service = new InvoiceService({
    storage: {
      save: async () => "stored.png",
      remove: async (key) => {
        removedKey = key;
      },
    },
    repository: {
      create: async () => {
        throw persistenceError;
      },
    },
    resolveActorId: () => "local-development",
  });

  await assert.rejects(service.upload(upload, {}), (error) => error === persistenceError);
  assert.equal(removedKey, "stored.png");
});
