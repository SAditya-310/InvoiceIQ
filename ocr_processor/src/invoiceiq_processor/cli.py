from __future__ import annotations

import json
import sys
from pathlib import Path

from .fields import extract_invoice_fields
from .ocr import OCRProcessor


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: python -m invoiceiq_processor.cli <document-path>", file=sys.stderr)
        return 2

    result = OCRProcessor().extract(Path(sys.argv[1]))
    print(json.dumps({"fields": extract_invoice_fields(result)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
