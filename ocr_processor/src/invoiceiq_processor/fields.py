from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from statistics import mean
from typing import Any

from .ocr import DocumentExtraction, TextRegion


AMOUNT_PATTERN = re.compile(
    r"(?<![A-Za-z0-9/-])(?:[-+]?\s*)"
    r"(?:(?:\d{1,2}(?:,\d{2})+,\d{3})|(?:\d{1,3}(?:,\d{3})+)|\d+)"
    r"(?:\.\d{1,2})?"
)
DATE_PATTERN = re.compile(
    r"\b(?:\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|"
    r"\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|"
    r"\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4}|"
    r"[A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4})\b"
)
CURRENCY_CODES = {
    "INR": re.compile(r"\bINR\b", re.IGNORECASE),
    "USD": re.compile(r"\bUSD\b|US\$", re.IGNORECASE),
    "EUR": re.compile(r"\bEUR\b|€"),
    "GBP": re.compile(r"\bGBP\b|£"),
    "CAD": re.compile(r"\bCAD\b|C\$"),
    "AUD": re.compile(r"\bAUD\b|A\$"),
}
LABELS = {
    "invoiceNumber": re.compile(
        r"\b(?:invoice\s*(?:number|no\.?|id|#)|inv\.?\s*(?:no\.?|#))"
        r"(?=\s|[:#-]|$)"
        r"\s*[:#-]?\s*",
        re.IGNORECASE,
    ),
    "issueDate": re.compile(
        r"\b(?:invoice\s+date|issue\s+date|date\s+of\s+issue|billing\s+date)\b"
        r"\s*[:#-]?\s*",
        re.IGNORECASE,
    ),
    "dueDate": re.compile(
        r"\b(?:due\s+date|payment\s+due|pay\s+by)\b\s*[:#-]?\s*",
        re.IGNORECASE,
    ),
    "subtotal": re.compile(r"\b(?:sub\s*total|net\s+amount)\b\s*[:#-]?\s*", re.I),
    "tax": re.compile(r"\b(?:tax|vat|[csi]?gst)\b\s*[:#-]?\s*", re.I),
}
VENDOR_LABEL = re.compile(
    r"\b(?:vendor(?:\s+name)?|supplier|seller)\b\s*[:#-]?\s*",
    re.IGNORECASE,
)
TOTAL_LABELS = (
    re.compile(
        r"\b(?:grand\s+total|invoice\s+total|total\s+due|amount\s+due|balance\s+due)\b"
        r"\s*[:#-]?\s*",
        re.IGNORECASE,
    ),
    re.compile(r"\btotal\b\s*[:#-]?\s*", re.IGNORECASE),
)


@dataclass(frozen=True)
class TextLine:
    text: str
    regions: tuple[TextRegion, ...]

    @property
    def provenance(self) -> dict[str, Any]:
        first = self.regions[0]
        all_points = [
            point for region in self.regions for point in region.coordinates
        ]
        x_values = [point[0] for point in all_points]
        y_values = [point[1] for point in all_points]
        confidence_values = [
            region.confidence
            for region in self.regions
            if region.confidence is not None
        ]
        coordinates = [
            [min(x_values), min(y_values)],
            [max(x_values), min(y_values)],
            [max(x_values), max(y_values)],
            [min(x_values), max(y_values)],
        ]
        return {
            "confidence": mean(confidence_values) if confidence_values else None,
            "source": first.source,
            "pageNumber": first.page_number,
            "coordinates": coordinates,
            "coordinateSpace": first.coordinate_space,
        }


def _vertical_bounds(region: TextRegion) -> tuple[float, float]:
    y_values = [point[1] for point in region.coordinates]
    return min(y_values), max(y_values)


def _horizontal_bounds(region: TextRegion) -> tuple[float, float]:
    x_values = [point[0] for point in region.coordinates]
    return min(x_values), max(x_values)


def _text_lines(document: DocumentExtraction) -> list[TextLine]:
    lines: list[TextLine] = []
    for page in document.pages:
        regions = sorted(
            page.regions,
            key=lambda region: (
                sum(_vertical_bounds(region)) / 2,
                _horizontal_bounds(region)[0],
            ),
        )
        page_lines: list[list[TextRegion]] = []
        for region in regions:
            top, bottom = _vertical_bounds(region)
            center = (top + bottom) / 2
            height = max(bottom - top, 1)
            matching_line = None
            for line in reversed(page_lines):
                line_top = min(_vertical_bounds(item)[0] for item in line)
                line_bottom = max(_vertical_bounds(item)[1] for item in line)
                line_center = (line_top + line_bottom) / 2
                tolerance = max(height, line_bottom - line_top, 1) * 0.55
                if abs(center - line_center) <= tolerance:
                    matching_line = line
                    break
                if line_center < center - tolerance:
                    break
            if matching_line is None:
                page_lines.append([region])
            else:
                matching_line.append(region)

        for line in page_lines:
            ordered = tuple(sorted(line, key=lambda item: _horizontal_bounds(item)[0]))
            text = " ".join(region.text.strip() for region in ordered).strip()
            if text:
                lines.append(TextLine(text=text, regions=ordered))
    return lines


def _field(value: Any = None, line: TextLine | None = None) -> dict[str, Any]:
    provenance = (
        line.provenance
        if line is not None
        else {
            "confidence": None,
            "source": None,
            "pageNumber": None,
            "coordinates": None,
            "coordinateSpace": None,
        }
    )
    return {"value": value, **provenance}


def _date_value(text: str) -> str | None:
    candidate = DATE_PATTERN.search(text)
    if not candidate:
        return None
    value = candidate.group(0).strip().replace("/", "-").replace(".", "-")
    for pattern in ("%Y-%m-%d", "%d-%m-%Y", "%d-%m-%y"):
        try:
            return datetime.strptime(value, pattern).date().isoformat()
        except ValueError:
            pass
    for pattern in ("%d %B %Y", "%d %b %Y", "%B %d %Y", "%b %d %Y"):
        try:
            return datetime.strptime(
                value.replace(",", ""), pattern
            ).date().isoformat()
        except ValueError:
            pass
    return None


def _amount_value(text: str) -> str | None:
    matches = list(AMOUNT_PATTERN.finditer(text))
    if not matches:
        return None
    return matches[-1].group(0).replace(",", "").replace(" ", "")


def _labelled_value(
    lines: list[TextLine],
    label_patterns: tuple[re.Pattern[str], ...] | list[re.Pattern[str]],
    value_parser,
) -> tuple[Any, TextLine] | None:
    matches = _labelled_values(lines, label_patterns, value_parser)
    return matches[0] if matches else None


def _labelled_values(
    lines: list[TextLine],
    label_patterns: tuple[re.Pattern[str], ...] | list[re.Pattern[str]],
    value_parser,
) -> list[tuple[Any, TextLine]]:
    all_labels = [*LABELS.values(), *TOTAL_LABELS]
    results = []
    for index, line in enumerate(lines):
        for pattern in label_patterns:
            match = pattern.search(line.text)
            if not match:
                continue
            value = value_parser(line.text[match.end() :])
            if value is not None:
                results.append((value, line))
                break
            if index + 1 < len(lines) and not any(
                other.search(lines[index + 1].text) for other in all_labels
            ):
                value = value_parser(lines[index + 1].text)
                if value is not None:
                    results.append((value, lines[index + 1]))
                    break
    return results


def _currency(lines: list[TextLine]) -> tuple[str, TextLine] | None:
    for line in lines:
        for code, pattern in CURRENCY_CODES.items():
            if pattern.search(line.text):
                return code, line
        if "₹" in line.text or re.search(r"\bRs\.?\b", line.text, re.IGNORECASE):
            return "INR", line
    return None


def _vendor(lines: list[TextLine]) -> tuple[str, TextLine] | None:
    explicit = _labelled_value(
        lines,
        [VENDOR_LABEL],
        lambda text: text.strip(" :-") or None,
    )
    if explicit:
        return explicit

    excluded = re.compile(
        r"\b(?:tax\s+invoice|invoice|receipt|bill\s+to|ship\s+to|"
        r"invoice\s+date|issue\s+date|due\s+date|gstin|vat\s+no|vendor|supplier|seller|"
        r"phone|email|website|www\.)\b",
        re.IGNORECASE,
    )
    for line in lines[:12]:
        value = line.text.strip(" :-")
        value = re.sub(
            r"\b(?:tax\s+invoice|invoice)\b.*$",
            "",
            value,
            flags=re.IGNORECASE,
        ).strip(" :-")
        if not value or excluded.search(value):
            continue
        if not re.search(r"[A-Za-z]", value):
            continue
        if len(value) > 90:
            continue
        return value, line
    return None


def extract_invoice_fields(document: DocumentExtraction) -> dict[str, Any]:
    lines = _text_lines(document)
    fields = {
        "vendorName": _field(),
        "invoiceNumber": _field(),
        "issueDate": _field(),
        "dueDate": _field(),
        "currency": _field(),
        "subtotal": _field(),
        "tax": _field(),
        "total": _field(),
        "lineItems": [],
    }

    vendor = _vendor(lines)
    if vendor:
        fields["vendorName"] = _field(*vendor)

    invoice_number = _labelled_value(
        lines, [LABELS["invoiceNumber"]], lambda text: (
            re.match(r"\s*([A-Z0-9][A-Z0-9/_-]*)", text, re.IGNORECASE).group(1)
            if re.match(r"\s*([A-Z0-9][A-Z0-9/_-]*)", text, re.IGNORECASE)
            else None
        )
    )
    if invoice_number:
        fields["invoiceNumber"] = _field(*invoice_number)

    for field_name in ("issueDate", "dueDate"):
        result = _labelled_value(
            lines, [LABELS[field_name]], _date_value
        )
        if result:
            fields[field_name] = _field(*result)

    currency = _currency(lines)
    if currency:
        fields["currency"] = _field(*currency)

    for field_name in ("subtotal",):
        result = _labelled_value(
            lines, [LABELS[field_name]], _amount_value
        )
        if result:
            fields[field_name] = _field(*result)

    tax_values = _labelled_values(lines, [LABELS["tax"]], _amount_value)
    if tax_values:
        tax_total = sum(
            (Decimal(value) for value, _ in tax_values),
            Decimal("0"),
        )
        tax_lines = TextLine(
            text=" ".join(line.text for _, line in tax_values),
            regions=tuple(
                region
                for _, line in tax_values
                for region in line.regions
            ),
        )
        fields["tax"] = _field(format(tax_total, ".2f"), tax_lines)

    total = _labelled_value(lines, list(TOTAL_LABELS), _amount_value)
    if total:
        fields["total"] = _field(*total)

    return fields
