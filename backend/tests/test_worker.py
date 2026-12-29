from invoiceiq_processor.ocr import DocumentExtraction, PageExtraction, TextRegion
from worker import InvoiceProcessingWorker


class FakeRepository:
    def __init__(self):
        self.invoice = {
            "_id": "invoice-1",
            "organizationId": "organization-1",
            "status": "uploaded",
            "revision": 1,
            "processingJob": {"id": "job-1", "status": "queued"},
            "document": {"storageKey": "stored.png"},
            "fields": {},
            "pipelineStages": [
                {
                    "key": key,
                    "name": key,
                    "status": "pending",
                    "startedAt": None,
                    "completedAt": None,
                    "durationMs": None,
                }
                for key in (
                    "ocr_extraction",
                    "duplicate_candidate_lookup",
                    "risk_assessment",
                )
            ],
        }
        self.events = []
        self.duplicate_searches = []

    def set_pipeline_stage(self, invoice_id, stage_key, status, occurred_at):
        stage = next(
            item
            for item in self.invoice["pipelineStages"]
            if item["key"] == stage_key
        )
        if status == "running":
            stage.update(
                status=status,
                startedAt=occurred_at,
                completedAt=None,
                durationMs=None,
            )
        else:
            started_at = stage.get("startedAt")
            duration_ms = (
                max(0, int((occurred_at - started_at).total_seconds() * 1000))
                if started_at
                else 0
            )
            stage.update(
                status=status,
                startedAt=started_at or occurred_at,
                completedAt=occurred_at,
                durationMs=duration_ms,
            )

    def find_duplicate_candidates(self, **criteria):
        self.duplicate_searches.append(criteria)
        return []

    def find_next_queued(self):
        if self.invoice["processingJob"]["status"] == "queued":
            return self.invoice
        return None

    def claim_processing(self, invoice, started_at):
        if self.invoice["processingJob"]["status"] != "queued":
            return False
        self.invoice["status"] = "processing"
        self.invoice["processingJob"]["status"] = "processing"
        return True

    def complete_processing(
        self, invoice_id, fields, assessment, fingerprint, event, completed_at
    ):
        self.invoice["status"] = "needs_review"
        self.invoice["processingJob"]["status"] = "completed"
        self.invoice["fields"] = fields
        self.invoice["riskAssessment"] = assessment
        self.invoice["documentFingerprint"] = fingerprint
        self.events.append(event)
        return True

    def fail_processing(self, invoice_id, message, event, failed_at):
        self.invoice["status"] = "processing_failed"
        self.invoice["processingJob"]["status"] = "failed"
        self.invoice["processingJob"]["error"] = message
        self.events.append(event)
        return True


class FakeStorage:
    def path_for(self, storage_key):
        return f"C:/uploads/{storage_key}"


class FakeProcessor:
    def extract(self, path):
        assert path == "C:/uploads/stored.png"
        region = TextRegion(
            text="Acme Supplies",
            confidence=0.94,
            page_number=1,
            source="easyocr",
            coordinates=((1.0, 1.0), (20.0, 1.0), (20.0, 8.0), (1.0, 8.0)),
            coordinate_space="pixels",
        )
        page = PageExtraction(
            page_number=1,
            text="Acme Supplies",
            method="easyocr",
            regions=(region,),
        )
        return DocumentExtraction(source_file="stored.png", pages=(page,))


def test_worker_extracts_fields_and_moves_invoice_to_review():
    repository = FakeRepository()
    worker = InvoiceProcessingWorker(
        repository,
        FakeStorage(),
        processor=FakeProcessor(),
    )

    assert worker.process_next()
    assert repository.invoice["status"] == "needs_review"
    assert repository.invoice["processingJob"]["status"] == "completed"
    assert repository.invoice["fields"]["vendorName"]["value"] == "Acme Supplies"
    assert repository.invoice["fields"]["vendorName"]["source"] == "easyocr"
    assert repository.invoice["riskAssessment"]["level"] == "low"
    assert repository.invoice["riskAssessment"]["signals"] == []
    assert repository.events[0]["action"] == "extraction_completed"
    assert repository.duplicate_searches == []
    stages = {
        stage["key"]: stage["status"]
        for stage in repository.invoice["pipelineStages"]
    }
    assert stages == {
        "ocr_extraction": "completed",
        "duplicate_candidate_lookup": "skipped",
        "risk_assessment": "completed",
    }


def test_worker_records_failure_without_exposing_exception_details():
    class BrokenProcessor:
        def extract(self, path):
            raise RuntimeError("internal detail")

    repository = FakeRepository()
    worker = InvoiceProcessingWorker(
        repository,
        FakeStorage(),
        processor=BrokenProcessor(),
    )

    assert worker.process_next()
    assert repository.invoice["status"] == "processing_failed"
    assert repository.invoice["processingJob"]["status"] == "failed"
    assert "internal detail" not in repository.invoice["processingJob"]["error"]
    assert repository.events[0]["action"] == "extraction_failed"
    assert repository.invoice["pipelineStages"][0]["status"] == "failed"
