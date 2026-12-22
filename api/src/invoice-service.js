import { createHash, randomUUID } from "node:crypto";
import { ApiError } from "./errors.js";
import { validateUpload } from "./upload-validation.js";

function emptyField() {
  return {
    value: null,
    confidence: null,
    source: null,
    pageNumber: null,
    coordinates: null,
    coordinateSpace: null,
  };
}

function emptyFields() {
  return {
    vendorName: emptyField(),
    invoiceNumber: emptyField(),
    issueDate: emptyField(),
    dueDate: emptyField(),
    currency: emptyField(),
    subtotal: emptyField(),
    tax: emptyField(),
    total: emptyField(),
    lineItems: [],
  };
}

export class InvoiceService {
  constructor({ repository, storage, resolveActorId }) {
    this.repository = repository;
    this.storage = storage;
    this.resolveActorId = resolveActorId;
  }

  async upload(file, request) {
    const validated = validateUpload(file);
    const storageKey = await this.storage.save(
      validated.buffer,
      validated.extension,
    );
    const now = new Date();
    const invoice = {
      _id: randomUUID(),
      status: "uploaded",
      revision: 1,
      document: {
        filename: validated.filename,
        contentType: validated.contentType,
        sizeBytes: validated.sizeBytes,
        sha256: createHash("sha256").update(validated.buffer).digest("hex"),
        storageKey,
      },
      processingJob: {
        id: randomUUID(),
        status: "queued",
        queuedAt: now,
        error: null,
      },
      fields: emptyFields(),
      auditEvents: [
        {
          id: randomUUID(),
          invoiceId: null,
          actorId: this.resolveActorId(request),
          action: "invoice_uploaded",
          fieldName: null,
          previousValue: null,
          newValue: null,
          occurredAt: now,
        },
      ],
      createdAt: now,
      updatedAt: now,
    };
    invoice.auditEvents[0].invoiceId = invoice._id;

    try {
      await this.repository.create(invoice);
    } catch (error) {
      try {
        await this.storage.remove(storageKey);
      } catch (cleanupError) {
        throw new AggregateError(
          [error, cleanupError],
          "Invoice persistence failed and the uploaded file could not be removed.",
        );
      }
      throw error;
    }

    return invoice;
  }

  async getById(id) {
    const invoice = await this.repository.findById(id);
    if (!invoice) {
      throw new ApiError(404, "INVOICE_NOT_FOUND", "Invoice not found.");
    }
    return invoice;
  }

  async getEvents(id) {
    const events = await this.repository.findEventsByInvoiceId(id);
    if (!events) {
      throw new ApiError(404, "INVOICE_NOT_FOUND", "Invoice not found.");
    }
    return events;
  }
}