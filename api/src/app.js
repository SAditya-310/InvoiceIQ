import express from "express";
import multer from "multer";
import { ApiError } from "./errors.js";

function publicInvoice(invoice) {
  const { storageKey, ...document } = invoice.document;
  return {
    id: invoice._id,
    status: invoice.status,
    revision: invoice.revision,
    createdAt: invoice.createdAt,
    updatedAt: invoice.updatedAt,
    document,
    processingJob: invoice.processingJob,
    fields: invoice.fields,
  };
}

export function createApp({ invoiceService, maxUploadBytes = 15 * 1024 * 1024 }) {
  const app = express();
  const upload = multer({
    storage: multer.memoryStorage(),
    limits: { fileSize: maxUploadBytes, files: 1 },
  });

  app.post("/invoices", upload.single("file"), async (request, response) => {
    if (!request.file) {
      throw new ApiError(400, "FILE_REQUIRED", "Upload a file using the 'file' field.");
    }
    const invoice = await invoiceService.upload(request.file, request);
    response.status(202).json(publicInvoice(invoice));
  });

  app.get("/invoices/:invoiceId", async (request, response) => {
    const invoice = await invoiceService.getById(request.params.invoiceId);
    response.json(publicInvoice(invoice));
  });

  app.get("/invoices/:invoiceId/events", async (request, response) => {
    const events = await invoiceService.getEvents(request.params.invoiceId);
    response.json({ events });
  });

  app.use((error, request, response, next) => {
    if (response.headersSent) {
      next(error);
      return;
    }
    if (error instanceof multer.MulterError) {
      const tooLarge = error.code === "LIMIT_FILE_SIZE";
      response.status(tooLarge ? 413 : 400).json({
        code: tooLarge ? "UPLOAD_TOO_LARGE" : "INVALID_UPLOAD",
        message: tooLarge
          ? "Upload exceeds the configured file size limit."
          : "The file upload request is invalid.",
      });
      return;
    }
    if (error instanceof ApiError) {
      response.status(error.status).json({
        code: error.code,
        message: error.message,
      });
      return;
    }
    console.error("Invoice API request failed:", error);
    response.status(500).json({
      code: "INTERNAL_ERROR",
      message: "An unexpected server error occurred.",
    });
  });

  return app;
}
