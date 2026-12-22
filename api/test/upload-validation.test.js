import test from "node:test";
import assert from "node:assert/strict";
import { validateUpload } from "../src/upload-validation.js";

const signatures = {
  pdf: Buffer.from("%PDF-1.7\n"),
  png: Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
  jpeg: Buffer.from([0xff, 0xd8, 0xff, 0x00]),
};

test("validates supported file signatures and normalizes metadata", () => {
  const valid = validateUpload({
    originalname: "C:\\invoices\\sample.JPEG",
    mimetype: "image/jpeg",
    buffer: signatures.jpeg,
  });

  assert.equal(valid.filename, "sample.JPEG");
  assert.equal(valid.contentType, "image/jpeg");
  assert.equal(valid.extension, ".jpg");
  assert.equal(valid.sizeBytes, signatures.jpeg.length);
});

test("rejects MIME type spoofing", () => {
  assert.throws(
    () =>
      validateUpload({
        originalname: "invoice.pdf",
        mimetype: "application/pdf",
        buffer: signatures.png,
      }),
    { status: 415, code: "UNSUPPORTED_FILE_TYPE" },
  );
});

test("rejects extension and content mismatches", () => {
  assert.throws(
    () =>
      validateUpload({
        originalname: "invoice.png",
        mimetype: "application/pdf",
        buffer: signatures.pdf,
      }),
    { status: 415, code: "FILE_TYPE_MISMATCH" },
  );
});

test("rejects empty files", () => {
  assert.throws(
    () =>
      validateUpload({
        originalname: "empty.png",
        mimetype: "image/png",
        buffer: Buffer.alloc(0),
      }),
    { status: 400, code: "EMPTY_FILE" },
  );
});

test("accepts valid PDF and PNG signatures", () => {
  assert.equal(
    validateUpload({
      originalname: "invoice.pdf",
      mimetype: "application/pdf",
      buffer: signatures.pdf,
    }).contentType,
    "application/pdf",
  );
  assert.equal(
    validateUpload({
      originalname: "invoice.png",
      mimetype: "image/png",
      buffer: signatures.png,
    }).contentType,
    "image/png",
  );
});
