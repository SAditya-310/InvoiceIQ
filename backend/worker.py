from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone
from typing import Any, Callable, TypeVar
from uuid import uuid4

from assessment import (
    RiskPolicy,
    assess_invoice,
    document_fingerprint,
    duplicate_search_bounds,
)
from invoiceiq_processor import OCRProcessor, extract_invoice_fields

logger = logging.getLogger(__name__)
FAILURE_MESSAGE = (
    "Automatic extraction failed. Check the document and try uploading it again."
)
T = TypeVar("T")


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
        duplicate_window_days: int = 90,
    ) -> None:
        self.repository = repository
        self.storage = storage
        self.processor = processor or OCRProcessor()
        self.poll_interval = poll_interval
        self.risk_policy = risk_policy or RiskPolicy()
        self.duplicate_window_days = duplicate_window_days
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
            def extract_document() -> tuple[dict[str, Any], str | None]:
                document_path = self.storage.path_for(
                    invoice["document"]["storageKey"]
                )
                result = self.processor.extract(document_path)
                extracted_fields = extract_invoice_fields(result)
                extracted_fingerprint = document_fingerprint(
                    "\n".join(page.text for page in result.pages)
                )
                return extracted_fields, extracted_fingerprint

            fields, fingerprint = self._timed_stage(
                invoice_id,
                "ocr_extraction",
                extract_document,
            )
            organization_id = invoice.get("organizationId")
            search_bounds = duplicate_search_bounds(
                fields,
                window_days=self.duplicate_window_days,
            )
            if organization_id and search_bounds:
                candidates = self._timed_stage(
                    invoice_id,
                    "duplicate_candidate_lookup",
                    lambda: self.repository.find_duplicate_candidates(
                        organization_id=organization_id,
                        exclude_invoice_id=invoice_id,
                        **search_bounds,
                    ),
                )
            else:
                self.repository.set_pipeline_stage(
                    invoice_id,
                    "duplicate_candidate_lookup",
                    "skipped",
                    utc_now(),
                )
                candidates = []
            assessment = self._timed_stage(
                invoice_id,
                "risk_assessment",
                lambda: assess_invoice(
                    invoice_id,
                    fields,
                    fingerprint,
                    candidates,
                    self.risk_policy,
                ),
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

    def _timed_stage(
        self,
        invoice_id: str,
        stage_key: str,
        operation: Callable[[], T],
    ) -> T:
        started_at = utc_now()
        self.repository.set_pipeline_stage(
            invoice_id,
            stage_key,
            "running",
            started_at,
        )
        try:
            result = operation()
        except Exception:
            self.repository.set_pipeline_stage(
                invoice_id,
                stage_key,
                "failed",
                utc_now(),
            )
            raise
        completed_at = utc_now()
        self.repository.set_pipeline_stage(
            invoice_id,
            stage_key,
            "completed",
            completed_at,
        )
        return result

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
