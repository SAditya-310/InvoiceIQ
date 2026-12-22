import test from "node:test";
import assert from "node:assert/strict";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { LocalFileStorage } from "../src/local-file-storage.js";

test("stores files under generated names and removes them", async () => {
  const directory = await mkdtemp(path.join(tmpdir(), "invoiceiq-storage-"));
  const storage = new LocalFileStorage(directory);
  try {
    const contents = Buffer.from("%PDF-1.7\n");
    const key = await storage.save(contents, ".pdf");

    assert.match(key, /^[0-9a-f-]{36}\.pdf$/i);
    assert.deepEqual(await readFile(path.join(directory, key)), contents);

    await storage.remove(key);
    await assert.rejects(readFile(path.join(directory, key)), { code: "ENOENT" });
  } finally {
    await rm(directory, { recursive: true, force: true });
  }
});

test("rejects a storage key that could escape the upload directory", async () => {
  const directory = await mkdtemp(path.join(tmpdir(), "invoiceiq-storage-"));
  try {
    await assert.rejects(
      new LocalFileStorage(directory).remove("..\\outside.pdf"),
      TypeError,
    );
  } finally {
    await rm(directory, { recursive: true, force: true });
  }
});
