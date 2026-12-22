import path from "node:path";
import { ApiError } from "./errors.js";

const formats = {
  pdf: {
    contentType: "application/pdf",
    extension: ".pdf",
    matches: (buffer) => buffer.subarray(0, 5).toString("ascii") === "%PDF-",
  },
  jpeg: {
    contentType: "image/jpeg",
    extension: ".jpg",
    matches: (buffer) =>
      buffer.length >= 3 &&
      buffer[0] === 0xff &&
      buffer[1] === 0xd8 &&
      buffer[2] === 0xff,
  },
  png: {
    contentType: "image/png",
    extension: ".png",
    matches: (buffer) =>
      buffer.length >= 8 &&
      buffer.subarray(0, 8).equals(
        Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
      ),
  },
};

const formatsByContentType = new Map(
  Object.entries(formats).map(([name, format]) => [format.contentType, { name, ...format }]),
);

export function validateUpload(file) {
  if (!file || !Buffer.isBuffer(file.buffer) || file.buffer.length === 0) {
    throw new ApiError(400, "EMPTY_FILE", "Upload a non-empty invoice file.");
  }

  const declaredFormat = formatsByContentType.get(file.mimetype);
  if (!declaredFormat || !declaredFormat.matches(file.buffer)) {
    throw new ApiError(
      415,
      "UNSUPPORTED_FILE_TYPE",
      "Only valid PDF, JPG, and PNG documents are supported.",
    );
  }

  const extension = path.extname(file.originalname ?? "").toLowerCase();
  const extensionMatches =
    declaredFormat.name === "jpeg"
      ? extension === ".jpg" || extension === ".jpeg"
      : extension === declaredFormat.extension;
  if (!extensionMatches) {
    throw new ApiError(
      415,
      "FILE_TYPE_MISMATCH",
      "The file extension does not match the document content.",
    );
  }

  const filename = path
    .basename(String(file.originalname).replaceAll("\\", "/"))
    .replace(/[\u0000-\u001f\u007f]/g, "")
    .trim();
  if (!filename) {
    throw new ApiError(400, "INVALID_FILENAME", "The uploaded file needs a filename.");
  }

  return {
    filename,
    contentType: declaredFormat.contentType,
    extension: declaredFormat.extension,
    sizeBytes: file.buffer.length,
    buffer: file.buffer,
  };
}
