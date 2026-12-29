from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
from typing import Any


TOKEN_PATTERN = re.compile(r"[a-z0-9]+")
GENERIC_TOKENS = {
    "account",
    "amount",
    "bill",
    "date",
    "due",
    "gst",
    "invoice",
    "payment",
    "phone",
    "subtotal",
    "tax",
    "total",
    "vat",
}


@dataclass(frozen=True)
class RiskPolicy:
    medium_threshold: int = 25
    high_threshold: int = 60

    def __post_init__(self) -> None:
        if not 1 <= self.medium_threshold < self.high_threshold <= 100:
            raise ValueError("Risk thresholds must satisfy 1 <= medium < high <= 100.")


def _value(fields: dict[str, Any], name: str) -> str | None:
    field = fields.get(name)
    value = field.get("value") if isinstance(field, dict) else field
    return str(value).strip() if value is not None and str(value).strip() else None


def _normalized(value: str | None) -> str:
    return "".join(TOKEN_PATTERN.findall((value or "").casefold()))


def _decimal(value: str | None) -> Decimal | None:
    if not value:
        return None
    try:
        return Decimal(value)
    except InvalidOperation:
        return None


def duplicate_search_bounds(
    fields: dict[str, Any],
    window_days: int = 90,
) -> dict[str, Any] | None:
    if not 30 <= window_days <= 90:
        raise ValueError("Duplicate-search window must be between 30 and 90 days.")
    vendor = _normalized(_value(fields, "vendorName"))[:255]
    raw_date = _value(fields, "issueDate")
    total = _decimal(_value(fields, "total"))
    invoice_number = _value(fields, "invoiceNumber")
    if not vendor or not raw_date or (total is None and not invoice_number):
        return None
    try:
        issue_date = date.fromisoformat(raw_date)
    except ValueError:
        return None
    currency = _normalized(_value(fields, "currency"))
    bounds = {
        "vendor_normalized": vendor,
        "issue_date_from": issue_date - timedelta(days=window_days),
        "issue_date_to": issue_date + timedelta(days=window_days),
        "minimum_total": None,
        "maximum_total": None,
        "currency": currency or None,
    }
    if total is not None:
        tolerance = abs(total) * Decimal("0.05")
        bounds["minimum_total"] = total - tolerance
        bounds["maximum_total"] = total + tolerance
    if invoice_number:
        bounds["invoice_number"] = invoice_number
    return bounds


def _similarity(left: str | None, right: str | None) -> float | None:
    if not left or not right:
        return None
    return SequenceMatcher(None, left, right).ratio()


def document_fingerprint(text: str) -> str | None:
    tokens = {
        token
        for token in TOKEN_PATTERN.findall(text.casefold())
        if len(token) > 2 and token not in GENERIC_TOKENS and not token.isdigit()
    }
    if not tokens:
        return None

    votes = [0] * 64
    for token in tokens:
        token_hash = int.from_bytes(
            hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest(),
            "big",
        )
        for bit in range(64):
            votes[bit] += 1 if token_hash & (1 << bit) else -1

    fingerprint = sum(1 << bit for bit, vote in enumerate(votes) if vote >= 0)
    return f"{fingerprint:016x}"


def _fingerprint_similarity(left: str | None, right: str | None) -> float | None:
    if not left or not right:
        return None
    try:
        differing_bits = (int(left, 16) ^ int(right, 16)).bit_count()
    except ValueError:
        return None
    return 1 - differing_bits / 64


def _candidate_matches(
    fields: dict[str, Any],
    fingerprint: str | None,
    previous: dict[str, Any],
) -> dict[str, Any] | None:
    previous_fields = previous.get("fields", {})
    vendor_similarity = _similarity(
        _normalized(_value(fields, "vendorName")),
        _normalized(_value(previous_fields, "vendorName")),
    )
    invoice_number = _normalized(_value(fields, "invoiceNumber"))
    previous_number = _normalized(_value(previous_fields, "invoiceNumber"))
    invoice_number_match = bool(invoice_number and invoice_number == previous_number)

    total = _decimal(_value(fields, "total"))
    previous_total = _decimal(_value(previous_fields, "total"))
    current_currency = _normalized(_value(fields, "currency"))
    previous_currency = _normalized(_value(previous_fields, "currency"))
    same_currency = bool(
        current_currency and previous_currency and current_currency == previous_currency
    )
    amount_similarity = None
    if total is not None and previous_total is not None and same_currency:
        scale = max(abs(total), abs(previous_total), Decimal("0.01"))
        amount_similarity = max(
            0.0,
            1 - float(abs(total - previous_total) / scale),
        )

    text_similarity = _fingerprint_similarity(
        fingerprint,
        previous.get("documentFingerprint"),
    )
    components: list[tuple[str, float, float]] = []
    if vendor_similarity is not None:
        components.append(("vendor", vendor_similarity, 0.30))
    if invoice_number and previous_number:
        components.append(
            ("invoice number", 1.0 if invoice_number_match else 0.0, 0.30)
        )
    if amount_similarity is not None:
        components.append(("amount", amount_similarity, 0.20))
    if text_similarity is not None:
        components.append(("document text", text_similarity, 0.20))

    if not components:
        return None
    weight = sum(component[2] for component in components)
    similarity = sum(value * component_weight for _, value, component_weight in components) / weight
    same_vendor = vendor_similarity is not None and vendor_similarity >= 0.72
    possible_duplicate = (
        (invoice_number_match and vendor_similarity is not None and vendor_similarity >= 0.65)
        or (
            same_vendor
            and amount_similarity is not None
            and amount_similarity >= 0.99
            and text_similarity is not None
            and text_similarity >= 0.70
        )
        or (
            same_vendor
            and text_similarity is not None
            and text_similarity >= 0.91
            and similarity >= 0.78
        )
    )
    if not possible_duplicate:
        return None

    matched_on = []
    if same_vendor:
        matched_on.append("similar vendor")
    if invoice_number_match:
        matched_on.append("same invoice number")
    if amount_similarity is not None and amount_similarity >= 0.99:
        matched_on.append("same amount and currency")
    if text_similarity is not None and text_similarity >= 0.70:
        matched_on.append("similar document text")

    return {
        "invoiceId": previous.get("_id"),
        "vendorName": _value(previous_fields, "vendorName"),
        "invoiceNumber": _value(previous_fields, "invoiceNumber"),
        "issueDate": _value(previous_fields, "issueDate"),
        "total": _value(previous_fields, "total"),
        "currency": _value(previous_fields, "currency"),
        "similarity": round(similarity * 100),
        "matchedOn": matched_on,
    }


def assess_invoice(
    invoice_id: str,
    fields: dict[str, Any],
    fingerprint: str | None,
    previous_invoices: list[dict[str, Any]],
    policy: RiskPolicy = RiskPolicy(),
) -> dict[str, Any]:
    candidates = []
    for previous in previous_invoices:
        if previous.get("_id") == invoice_id:
            continue
        if previous.get("status") in {"uploaded", "processing", "processing_failed"}:
            continue
        candidate = _candidate_matches(fields, fingerprint, previous)
        if candidate:
            candidates.append(candidate)
    candidates.sort(key=lambda item: item["similarity"], reverse=True)

    signals: list[dict[str, Any]] = []
    score = 0
    if candidates:
        strongest = candidates[0]
        exact_identifier_match = "same invoice number" in strongest["matchedOn"]
        points = 70 if exact_identifier_match else 45
        score += points
        signals.append(
            {
                "code": "possible_duplicate",
                "title": "Possible duplicate invoice",
                "detail": (
                    f"{strongest['similarity']}% similarity to invoice "
                    f"{strongest['invoiceId']}; matched on "
                    f"{', '.join(strongest['matchedOn'])}."
                ),
                "severity": "high" if exact_identifier_match else "medium",
            }
        )

    subtotal = _decimal(_value(fields, "subtotal"))
    tax = _decimal(_value(fields, "tax"))
    total = _decimal(_value(fields, "total"))
    if subtotal is not None and tax is not None and total is not None:
        difference = abs(subtotal + tax - total)
        tolerance = max(Decimal("0.02"), abs(total) * Decimal("0.01"))
        if difference > tolerance:
            score += 25
            signals.append(
                {
                    "code": "total_mismatch",
                    "title": "Invoice totals do not reconcile",
                    "detail": (
                        f"Subtotal plus tax differs from total by "
                        f"{difference:.2f} {(_value(fields, 'currency') or '').strip()}."
                    ).strip(),
                    "severity": "medium",
                }
            )

    score = min(score, 100)
    level = (
        "high"
        if score >= policy.high_threshold
        else "medium"
        if score >= policy.medium_threshold
        else "low"
    )
    action = (
        "investigate"
        if level == "high"
        else "review_flags"
        if level == "medium"
        else "standard_review"
    )
    return {
        "score": score,
        "level": level,
        "recommendedAction": action,
        "signals": signals,
        "similarInvoices": candidates[:5],
        "disclaimer": "Review signals prioritize investigation; they are not a fraud determination.",
    }
