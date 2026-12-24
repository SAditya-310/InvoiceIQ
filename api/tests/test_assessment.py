from assessment import RiskPolicy, assess_invoice, document_fingerprint


def field(value):
    return {"value": value}


def invoice(invoice_id, fields, fingerprint=None):
    return {
        "_id": invoice_id,
        "status": "needs_review",
        "fields": fields,
        "documentFingerprint": fingerprint,
    }


def test_finds_reformatted_duplicate_and_explains_the_match():
    fingerprint = document_fingerprint(
        "Acme Consulting annual support services professional consulting"
    )
    fields = {
        "vendorName": field("Acme Inc."),
        "invoiceNumber": field("INV-001"),
        "total": field("120.00"),
        "currency": field("INR"),
    }
    previous = invoice(
        "prior-invoice",
        {
            "vendorName": field("ACME, Inc"),
            "invoiceNumber": field("inv 001"),
            "total": field("120.00"),
            "currency": field("INR"),
        },
        fingerprint,
    )

    assessment = assess_invoice("new-invoice", fields, fingerprint, [previous])

    assert assessment["level"] == "high"
    assert assessment["recommendedAction"] == "investigate"
    assert assessment["similarInvoices"][0]["invoiceId"] == "prior-invoice"
    assert "same invoice number" in assessment["similarInvoices"][0]["matchedOn"]
    assert assessment["signals"][0]["code"] == "possible_duplicate"


def test_finds_similar_invoice_without_requiring_the_same_invoice_number():
    current_fingerprint = document_fingerprint(
        "Acme cloud hosting enterprise monthly platform services"
    )
    previous_fingerprint = document_fingerprint(
        "Acme cloud hosting enterprise monthly platform services support"
    )
    assessment = assess_invoice(
        "new-invoice",
        {
            "vendorName": field("Acme Cloud"),
            "invoiceNumber": field("INV-2025-02"),
            "total": field("250.00"),
            "currency": field("USD"),
        },
        current_fingerprint,
        [
            invoice(
                "prior-invoice",
                {
                    "vendorName": field("Acme Cloud"),
                    "invoiceNumber": field("INV-2025-01"),
                    "total": field("250.00"),
                    "currency": field("USD"),
                },
                previous_fingerprint,
            )
        ],
    )

    assert assessment["similarInvoices"][0]["invoiceId"] == "prior-invoice"
    assert "same invoice number" not in assessment["similarInvoices"][0]["matchedOn"]
    assert "similar document text" in assessment["similarInvoices"][0]["matchedOn"]


def test_flags_total_mismatch():
    assessment = assess_invoice(
        "invoice-1",
        {
            "subtotal": field("100.00"),
            "tax": field("18.00"),
            "total": field("125.00"),
            "currency": field("INR"),
        },
        None,
        [],
    )

    assert assessment["level"] == "medium"
    assert assessment["signals"][0]["code"] == "total_mismatch"


def test_indian_lakh_total_and_split_tax_reconcile_without_a_flag():
    assessment = assess_invoice(
        "invoice-1",
        {
            "vendorName": field("TechNova Solutions Pvt Ltd"),
            "currency": field("INR"),
            "subtotal": field("329250.00"),
            "tax": field("59265.00"),
            "total": field("388515.00"),
        },
        None,
        [],
    )

    assert assessment["score"] == 0
    assert assessment["signals"] == []


def test_document_fingerprint_is_stable_across_word_order():
    first = document_fingerprint("Acme professional support service annual plan")
    reordered = document_fingerprint("annual plan service support professional Acme")

    assert first == reordered


def test_risk_level_thresholds_are_configurable():
    fields = {
        "vendorName": field("Acme Inc."),
        "invoiceNumber": field("INV-001"),
    }
    assessment = assess_invoice(
        "invoice-1",
        fields,
        None,
        [
            invoice(
                "prior-invoice",
                {
                    "vendorName": field("Acme Inc."),
                    "invoiceNumber": field("INV-001"),
                },
            )
        ],
        RiskPolicy(medium_threshold=50, high_threshold=80),
    )

    assert assessment["score"] == 70
    assert assessment["level"] == "medium"
