from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from invoiceiq_processor import OCRProcessor, UnsupportedDocumentError


class FakeReader:
    def readtext(self, image, detail=1, paragraph=False):
        return [
            ([[1, 2], [11, 2], [11, 8], [1, 8]], "Invoice 42", 0.94),
        ]


class FakePDFPage:
    def __init__(self, text="Invoice 42", words=None):
        self.text = text
        self.words = (
            [
                (10.0, 20.0, 50.0, 30.0, "Invoice", 0, 0, 0),
                (55.0, 20.0, 65.0, 30.0, "42", 0, 0, 1),
            ]
            if words is None
            else words
        )

    def get_text(self, option):
        if option == "text":
            return self.text
        return self.words

    def get_pixmap(self, matrix, colorspace, alpha):
        return SimpleNamespace(
            samples=b"rgb",
            height=1,
            width=1,
            n=3,
        )


class FakePDFDocument:
    def __init__(self, pages):
        self.pages = pages
        self.page_count = len(pages)

    def __enter__(self):
        return self

    def __exit__(self, exception_type, exception, traceback):
        return None

    def __iter__(self):
        return iter(self.pages)


class OCRProcessorTests(unittest.TestCase):
    def test_extract_image_preserves_confidence_and_coordinates(self):
        with TemporaryDirectory() as directory:
            image_path = Path(directory) / "invoice.PNG"
            image_path.write_bytes(b"image data")

            result = OCRProcessor(reader=FakeReader()).extract(image_path)

        self.assertEqual(result.source_file, "invoice.PNG")
        self.assertEqual(result.text, "Invoice 42")
        self.assertEqual(len(result.pages), 1)
        region = result.pages[0].regions[0]
        self.assertEqual(region.page_number, 1)
        self.assertEqual(region.source, "easyocr")
        self.assertEqual(region.confidence, 0.94)
        self.assertEqual(region.coordinate_space, "pixels")
        self.assertEqual(region.coordinates[0], (1.0, 2.0))

    def test_extract_pdf_uses_selectable_text_with_pdf_coordinates(self):
        page = FakePDFPage()
        fitz = SimpleNamespace(
            open=lambda path: FakePDFDocument([page]),
        )
        with TemporaryDirectory() as directory:
            pdf_path = Path(directory) / "invoice.pdf"
            pdf_path.write_bytes(b"pdf data")

            with patch.dict("sys.modules", {"fitz": fitz}):
                result = OCRProcessor(reader=FakeReader()).extract(pdf_path)

        self.assertEqual(result.text, "Invoice 42")
        self.assertEqual(result.pages[0].method, "pdf_text")
        region = result.pages[0].regions[0]
        self.assertIsNone(region.confidence)
        self.assertEqual(region.source, "pdf_text")
        self.assertEqual(region.coordinate_space, "pdf_points")
        self.assertEqual(region.coordinates[0], (10.0, 20.0))

    def test_extract_scanned_pdf_page_uses_easyocr(self):
        page = FakePDFPage(text="", words=[])
        fitz = SimpleNamespace(
            open=lambda path: FakePDFDocument([page]),
            Matrix=lambda zoom_x, zoom_y: (zoom_x, zoom_y),
            csRGB=object(),
        )
        fake_array = SimpleNamespace(reshape=lambda *shape: object())
        numpy = SimpleNamespace(
            uint8=object(),
            frombuffer=lambda samples, dtype: fake_array,
        )
        with TemporaryDirectory() as directory:
            pdf_path = Path(directory) / "scan.pdf"
            pdf_path.write_bytes(b"pdf data")

            with patch.dict("sys.modules", {"fitz": fitz, "numpy": numpy}):
                result = OCRProcessor(reader=FakeReader()).extract(pdf_path)

        self.assertEqual(result.pages[0].method, "easyocr")
        region = result.pages[0].regions[0]
        self.assertEqual(region.source, "easyocr")
        self.assertEqual(region.confidence, 0.94)
        self.assertEqual(region.coordinate_space, "pixels")

    def test_rejects_unsupported_file_types(self):
        with TemporaryDirectory() as directory:
            document_path = Path(directory) / "invoice.tiff"
            document_path.write_bytes(b"document data")

            with self.assertRaises(UnsupportedDocumentError):
                OCRProcessor(reader=FakeReader()).extract(document_path)

    def test_rejects_empty_documents(self):
        with TemporaryDirectory() as directory:
            document_path = Path(directory) / "invoice.png"
            document_path.touch()

            with self.assertRaises(ValueError, msg="empty documents must be rejected"):
                OCRProcessor(reader=FakeReader()).extract(document_path)

    def test_requires_supported_inputs_to_exist(self):
        with TemporaryDirectory() as directory:
            missing_path = Path(directory) / "missing.png"

            with self.assertRaises(FileNotFoundError):
                OCRProcessor(reader=FakeReader()).extract(missing_path)


if __name__ == "__main__":
    unittest.main()
