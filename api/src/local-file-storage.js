import { randomUUID } from "node:crypto";
import { mkdir, unlink, writeFile } from "node:fs/promises";
import path from "node:path";

const allowedExtensions = new Set([".pdf", ".jpg", ".png"]);

export class LocalFileStorage {
  constructor(directory) {
    this.directory = path.resolve(directory);
  }

  async save(buffer, extension) {
    if (!allowedExtensions.has(extension)) {
      throw new TypeError("Unsupported storage extension.");
    }

    await mkdir(this.directory, { recursive: true });
    const storageKey = `${randomUUID()}${extension}`;
    const fullPath = path.join(this.directory, storageKey);
    try {
      await writeFile(fullPath, buffer, { flag: "wx" });
    } catch (error) {
      throw new Error("Could not store uploaded document.", { cause: error });
    }
    return storageKey;
  }

  async remove(storageKey) {
    if (
      typeof storageKey !== "string" ||
      path.basename(storageKey) !== storageKey ||
      !/^[0-9a-f-]{36}\.(pdf|jpg|png)$/i.test(storageKey)
    ) {
      throw new TypeError("Invalid storage key.");
    }
    await unlink(path.join(this.directory, storageKey));
  }
}
