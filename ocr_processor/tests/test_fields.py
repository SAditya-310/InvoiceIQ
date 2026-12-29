import unittest

from invoiceiq_processor.fields import extract_invoice_fields
from invoiceiq_processor.ocr import DocumentExtraction, PageExtraction, TextRegion


def region(text, y, confidence=0.93, x=10):
    return TextRegion(
        text=text,
        confidence=confidence,
        page_number=1,
        source="easyocr",
        coordinates=(
            (x, y),
            (x + len(text), y),
            (x + len(text), y + 8),
            (x, y + 8),
        ),
        coordinate_space="pixels",
    )


class InvoiceFieldExtractionTests(unittest.TestCase):
    def test_extracts_labeled_invoice_fields_with_provenance(self):
        page = PageExtraction(
            page_number=1,
            text="Vendor: Acme Supplies\nTAX INVOICE\nInvoice No.: INV-42\n"
            "Invoice Date: 12-09-2025\nDue Date: 26-09-2025\n"
            "Currency: INR\nSubtotal: ₹1,000.00\nTax: ₹180.00\n"
            "Grand Total: ₹1,180.00",
            method="easyocr",
            regions=(
                region("Vendor: Acme Supplies", 10),
                region("TAX INVOICE", 20),
                region("Invoice No.: INV-42", 30),
                region("Invoice Date: 12-09-2025", 40),
                region("Due Date: 26-09-2025", 50),
                region("Currency: INR", 60),
                region("Subtotal: ₹1,000.00", 70),
                region("Tax: ₹180.00", 80),
                region("Grand Total: ₹1,180.00", 90),
            ),
        )

        fields = extract_invoice_fields(
            DocumentExtraction(source_file="invoice.png", pages=(page,))
        )

        self.assertEqual(fields["vendorName"]["value"], "Acme Supplies")
        self.assertEqual(fields["invoiceNumber"]["value"], "INV-42")
        self.assertEqual(fields["issueDate"]["value"], "2025-09-12")
        self.assertEqual(fields["dueDate"]["value"], "2025-09-26")
        self.assertEqual(fields["currency"]["value"], "INR")
        self.assertEqual(fields["subtotal"]["value"], "1000.00")
        self.assertEqual(fields["tax"]["value"], "180.00")
        self.assertEqual(fields["total"]["value"], "1180.00")
        self.assertEqual(fields["total"]["source"], "easyocr")
        self.assertEqual(fields["total"]["pageNumber"], 1)
        self.assertGreater(fields["total"]["confidence"], 0.9)
        self.assertEqual(fields["total"]["coordinateSpace"], "pixels")
        self.assertEqual(len(fields["total"]["coordinates"]), 4)

    def test_extracts_invoice_number_when_labeled_as_invoice_id(self):
        text = "Invoice ID: ABC-2026-001"
        page = PageExtraction(
            page_number=1,
            text=text,
            method="easyocr",
            regions=(region(text, 10),),
        )

        fields = extract_invoice_fields(
            DocumentExtraction(source_file="invoice.png", pages=(page,))
        )

        self.assertEqual(fields["invoiceNumber"]["value"], "ABC-2026-001")
        self.assertEqual(fields["invoiceNumber"]["source"], "easyocr")

    def test_extracts_indian_lakh_amounts_and_adds_split_gst_lines(self):
        page = PageExtraction(
            page_number=1,
            text=(
                "TechNova Solutions Pvt Ltd INVOICE\n"
                "Subtotal 3,29,250.00\n"
                "CGST (9%) 29,632.50\n"
                "SGST (9%) 29,632.50\n"
                "Total Amount {3,88,515.00"
            ),
            method="easyocr",
            regions=(
                region("TechNova Solutions Pvt Ltd INVOICE", 10),
                region("Subtotal 3,29,250.00", 20),
                region("CGST (9%) 29,632.50", 30),
                region("SGST (9%) 29,632.50", 40),
                region("Total Amount {3,88,515.00", 50),
            ),
        )

        fields = extract_invoice_fields(
            DocumentExtraction(source_file="indian-invoice.png", pages=(page,))
        )

        self.assertEqual(fields["vendorName"]["value"], "TechNova Solutions Pvt Ltd")
        self.assertEqual(fields["subtotal"]["value"], "329250.00")
        self.assertEqual(fields["tax"]["value"], "59265.00")
        self.assertEqual(fields["total"]["value"], "388515.00")
        self.assertEqual(fields["subtotal"]["source"], "easyocr")
        self.assertEqual(fields["tax"]["source"], "easyocr")

    def test_unmatched_fields_remain_empty_without_invented_confidence(self):
        page = PageExtraction(
            page_number=1,
            text="Just some text",
            method="pdf_text",
            regions=(
                TextRegion(
                    text="Just some text",
                    confidence=None,
                    page_number=1,
                    source="pdf_text",
                    coordinates=((1.0, 1.0), (50.0, 1.0), (50.0, 10.0), (1.0, 10.0)),
                    coordinate_space="pdf_points",
                ),
            ),
        )

        fields = extract_invoice_fields(
            DocumentExtraction(source_file="invoice.pdf", pages=(page,))
        )

        self.assertIsNone(fields["invoiceNumber"]["value"])
        self.assertIsNone(fields["invoiceNumber"]["confidence"])
        self.assertEqual(fields["invoiceNumber"]["source"], None)
        self.assertEqual(fields["lineItems"], [])


if __name__ == "__main__":
    unittest.main()
