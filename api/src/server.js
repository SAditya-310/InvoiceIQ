import { MongoClient } from "mongodb";
import { fileURLToPath } from "node:url";
import { createApp } from "./app.js";
import { InvoiceService } from "./invoice-service.js";
import { LocalFileStorage } from "./local-file-storage.js";
import { MongoInvoiceRepository } from "./mongo-invoice-repository.js";

const mongoUri = process.env.MONGODB_URI;
const databaseName = process.env.MONGODB_DB;
if (!mongoUri || !databaseName) {
  throw new Error("Set MONGODB_URI and MONGODB_DB before starting the API.");
}

const port = Number.parseInt(process.env.PORT ?? "3000", 10);
const maxUploadBytes = Number.parseInt(
  process.env.MAX_UPLOAD_BYTES ?? String(15 * 1024 * 1024),
  10,
);
if (!Number.isInteger(port) || port < 1 || port > 65535) {
  throw new Error("PORT must be an integer between 1 and 65535.");
}
if (!Number.isSafeInteger(maxUploadBytes) || maxUploadBytes < 1) {
  throw new Error("MAX_UPLOAD_BYTES must be a positive safe integer.");
}

const client = new MongoClient(mongoUri);
await client.connect();
const collection = client.db(databaseName).collection("invoices");
const repository = new MongoInvoiceRepository(collection);
await repository.initialize();

const storage = new LocalFileStorage(
  process.env.UPLOAD_DIR ??
    fileURLToPath(new URL("../data/uploads", import.meta.url)),
);
const invoiceService = new InvoiceService({
  repository,
  storage,
  resolveActorId: (request) => request.auth?.userId ?? "local-development",
});
const app = createApp({ invoiceService, maxUploadBytes });
const server = app.listen(port, () => {
  console.log(`InvoiceIQ API listening on http://localhost:${port}`);
});

async function shutdown() {
  server.close(async (error) => {
    try {
      await client.close();
    } catch (closeError) {
      console.error("Could not close MongoDB connection:", closeError);
      process.exitCode = 1;
    }
    if (error) {
      console.error("Could not close HTTP server:", error);
      process.exitCode = 1;
    }
  });
}

process.once("SIGINT", shutdown);
process.once("SIGTERM", shutdown);
