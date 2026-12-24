from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from assessment import RiskPolicy, assess_invoice, document_fingerprint
from invoiceiq_processor import OCRProcessor, extract_invoice_fields

logger = logging.getLogger(__name__)
FAILURE_MESSAGE = (
    "Automatic extraction failed. Check the document and try uploading it again."
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class InvoiceProcessingWorker:
    def __init__(
        self,
        repository: Any,
        storage: Any,
        processor: OCRProcessor | None = None,
        poll_interval: float = 1.0,
        risk_policy: RiskPolicy | None = None,
    ) -> None:
        self.repository = repository
        self.storage = storage
        self.processor = processor or OCRProcessor()
        self.poll_interval = poll_interval
        self.risk_policy = risk_policy or RiskPolicy()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run,
            name="invoiceiq-ocr-worker",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join()

    def process_next(self) -> bool:
        invoice = self.repository.find_next_queued()
        if not invoice:
            return False
        started_at = utc_now()
        if not self.repository.claim_processing(invoice, started_at):
            return False

        invoice_id = invoice["_id"]
        try:
            document_path = self.storage.path_for(
                invoice["document"]["storageKey"]
            )
            result = self.processor.extract(document_path)
            fields = extract_invoice_fields(result)
            fingerprint = document_fingerprint(
                "\n".join(page.text for page in result.pages)
            )
            assessment = assess_invoice(
                invoice_id,
                fields,
                fingerprint,
                self.repository.find_recent(limit=500),
                self.risk_policy,
            )
            completed_at = utc_now()
            updated = self.repository.complete_processing(
                invoice_id,
                fields,
                assessment,
                fingerprint,
                self._event(invoice_id, "extraction_completed", completed_at),
                completed_at,
            )
            if not updated:
                raise RuntimeError(
                    f"Invoice {invoice_id} changed while extraction was running."
                )
        except Exception:
            logger.exception("Invoice %s extraction failed", invoice_id)
            failed_at = utc_now()
            updated = self.repository.fail_processing(
                invoice_id,
                FAILURE_MESSAGE,
                self._event(invoice_id, "extraction_failed", failed_at),
                failed_at,
            )
            if not updated:
                raise RuntimeError(
                    f"Could not mark invoice {invoice_id} as processing_failed."
                )
        return True

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                processed = self.process_next()
            except Exception:
                logger.exception("Invoice processing worker encountered an error")
                processed = False
            if not processed:
                self._stop.wait(self.poll_interval)

    @staticmethod
    def _event(invoice_id: str, action: str, occurred_at: datetime) -> dict[str, Any]:
        return {
            "id": str(uuid4()),
            "invoiceId": invoice_id,
            "actorId": "invoice-processor",
            "action": action,
            "fieldName": None,
            "previousValue": None,
            "newValue": None,
            "occurredAt": occurred_at,
        }
