from __future__ import annotations

from datetime import datetime
from typing import Any


class MongoInvoiceRepository:
    def __init__(self, collection: Any) -> None:
        self.collection = collection

    def initialize(self) -> None:
        self.collection.create_index([("status", 1), ("createdAt", -1)])
        self.collection.create_index([("processingJob.status", 1), ("processingJob.queuedAt", 1)])

    def create(self, invoice: dict[str, Any]) -> None:
        self.collection.insert_one(invoice)

    def find_by_id(self, invoice_id: str) -> dict[str, Any] | None:
        return self.collection.find_one({"_id": invoice_id})

    def find_recent(self, limit: int = 100) -> list[dict[str, Any]]:
        return list(
            self.collection.find({}, {"auditEvents": 0})
            .sort("createdAt", -1)
            .limit(limit)
        )

    def find_events(self, invoice_id: str) -> list[dict[str, Any]] | None:
        invoice = self.collection.find_one(
            {"_id": invoice_id}, {"auditEvents": 1}
        )
        return invoice.get("auditEvents", []) if invoice else None

    def update_review(
        self,
        invoice_id: str,
        expected_revision: int,
        fields: dict[str, Any],
        events: list[dict[str, Any]],
        updated_at: datetime,
    ) -> bool:
        result = self.collection.update_one(
            {
                "_id": invoice_id,
                "revision": expected_revision,
                "status": {"$in": ["uploaded", "needs_review"]},
            },
            {
                "$set": {**fields, "updatedAt": updated_at},
                "$push": {"auditEvents": {"$each": events}},
                "$inc": {"revision": 1},
            },
        )
        return result.matched_count == 1

    def find_next_queued(self) -> dict[str, Any] | None:
        return self.collection.find_one(
            {"processingJob.status": "queued"},
            sort=[("processingJob.queuedAt", 1)],
        )

    def claim_processing(self, invoice: dict[str, Any], started_at: datetime) -> bool:
        result = self.collection.update_one(
            {
                "_id": invoice["_id"],
                "processingJob.id": invoice["processingJob"]["id"],
                "processingJob.status": "queued",
                "status": "uploaded",
            },
            {
                "$set": {
                    "status": "processing",
                    "processingJob.status": "processing",
                    "processingJob.startedAt": started_at,
                    "updatedAt": started_at,
                },
                "$inc": {"revision": 1},
            },
        )
        return result.matched_count == 1

    def complete_processing(
        self,
        invoice_id: str,
        fields: dict[str, Any],
        assessment: dict[str, Any],
        fingerprint: str | None,
        event: dict[str, Any],
        completed_at: datetime,
    ) -> bool:
        result = self.collection.update_one(
            {
                "_id": invoice_id,
                "status": "processing",
                "processingJob.status": "processing",
            },
            {
                "$set": {
                    "status": "needs_review",
                    "processingJob.status": "completed",
                    "processingJob.completedAt": completed_at,
                    "processingJob.error": None,
                    "fields": fields,
                    "riskAssessment": assessment,
                    "documentFingerprint": fingerprint,
                    "updatedAt": completed_at,
                },
                "$push": {"auditEvents": event},
                "$inc": {"revision": 1},
            },
        )
        return result.matched_count == 1

    def fail_processing(
        self,
        invoice_id: str,
        message: str,
        event: dict[str, Any],
        failed_at: datetime,
    ) -> bool:
        result = self.collection.update_one(
            {
                "_id": invoice_id,
                "status": "processing",
                "processingJob.status": "processing",
            },
            {
                "$set": {
                    "status": "processing_failed",
                    "processingJob.status": "failed",
                    "processingJob.error": message,
                    "processingJob.failedAt": failed_at,
                    "updatedAt": failed_at,
                },
                "$push": {"auditEvents": event},
                "$inc": {"revision": 1},
            },
        )
        return result.matched_count == 1
