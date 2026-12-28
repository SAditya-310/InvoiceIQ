from __future__ import annotations

import hashlib
import re
from pathlib import Path
from uuid import uuid4


class LocalFileStorage:
    _storage_key_pattern = re.compile(r"^[0-9a-f-]{36}\.(?:pdf|jpg|png)$", re.I)
    _allowed_extensions = {".pdf", ".jpg", ".png"}

    def __init__(self, directory: str | Path) -> None:
        self.directory = Path(directory).resolve()
        self.directory.mkdir(parents=True, exist_ok=True)

    def save(self, data: bytes, extension: str) -> str:
        if extension not in self._allowed_extensions:
            raise ValueError("Unsupported storage extension.")
        storage_key = f"{uuid4()}{extension}"
        with self.path_for(storage_key).open("xb") as document:
            document.write(data)
        return storage_key

    def path_for(self, storage_key: str) -> Path:
        if not self._storage_key_pattern.fullmatch(storage_key):
            raise ValueError("Invalid storage key.")
        return self.directory / storage_key

    def remove(self, storage_key: str) -> None:
        self.path_for(storage_key).unlink()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
