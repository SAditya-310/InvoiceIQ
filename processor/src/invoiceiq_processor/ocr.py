from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Protocol, overload

if TYPE_CHECKING:
    import numpy as np


ExtractionSource = Literal["easyocr", "pdf_text"]
CoordinateSpace = Literal["pixels", "pdf_points"]
Point = tuple[float, float]
Polygon = tuple[Point, ...]


class OCRReader(Protocol):
    def readtext(
        self, image: str | np.ndarray, detail: int = 1, paragraph: bool = False
    ) -> list[tuple[Sequence[Sequence[float]], str, float]]:
        ...


PDFWord = tuple[float, float, float, float, str, int, int, int]


class PDFPixmap(Protocol):
    samples: bytes
    height: int
    width: int
    n: int


class PDFPage(Protocol):
    @overload
    def get_text(self, option: Literal["text"]) -> str:
        ...

    @overload
    def get_text(self, option: Literal["words"]) -> list[PDFWord]:
        ...

    def get_text(
        self, option: Literal["text", "words"]
    ) -> str | list[PDFWord]:
        ...

    def get_pixmap(
        self, *, matrix: object, colorspace: object, alpha: bool
    ) -> PDFPixmap:
        ...


class PDFDocument(Protocol):
    page_count: int

    def __enter__(self) -> PDFDocument:
        ...

    def __exit__(
        self, exception_type: object, exception: object, traceback: object
    ) -> None:
        ...

    def __iter__(self) -> Iterator[PDFPage]:
        ...


class PDFBackend(Protocol):
    csRGB: object

    def open(self, path: Path) -> PDFDocument:
        ...

    def Matrix(self, zoom_x: float, zoom_y: float) -> object:
        ...


@dataclass(frozen=True)
class TextRegion:
    text: str
    confidence: float | None
    page_number: int
    source: ExtractionSource
    coordinates: Polygon
    coordinate_space: CoordinateSpace


@dataclass(frozen=True)
class PageExtraction:
    page_number: int
    text: str
    method: Literal["easyocr", "pdf_text", "empty"]
    regions: tuple[TextRegion, ...]


@dataclass(frozen=True)
class DocumentExtraction:
    source_file: str
    pages: tuple[PageExtraction, ...]

    @property
    def text(self) -> str:
        return "\n\n".join(page.text for page in self.pages if page.text)


class UnsupportedDocumentError(ValueError):
    pass


class DocumentReadError(ValueError):
    pass


class OCRProcessor:
    def __init__(
        self,
        languages: Sequence[str] = ("en",),
        gpu: bool = False,
        pdf_dpi: int = 200,
        reader: OCRReader | None = None,
    ) -> None:
        if not languages or any(not language.strip() for language in languages):
            raise ValueError("At least one non-empty OCR language is required")
        if pdf_dpi <= 0:
            raise ValueError("pdf_dpi must be greater than zero")

        self._languages = tuple(languages)
        self._gpu = gpu
        self._pdf_dpi = pdf_dpi
        self._reader = reader

    def extract(self, path: str | Path) -> DocumentExtraction:
        source = Path(path)
        if not source.exists() or not source.is_file():
            raise FileNotFoundError(f"Document does not exist: {source}")
        if source.stat().st_size == 0:
            raise DocumentReadError(f"Document is empty: {source}")

        suffix = source.suffix.lower()
        if suffix == ".pdf":
            pages = self._extract_pdf(source)
        elif suffix in {".jpg", ".jpeg", ".png"}:
            pages = (self._extract_image(source, page_number=1),)
        else:
            raise UnsupportedDocumentError(
                f"Unsupported file type '{suffix or '<no extension>'}'. "
                "Supported types are PDF, JPG, JPEG, and PNG."
            )

        return DocumentExtraction(source_file=source.name, pages=pages)

    def _extract_image(self, path: Path, page_number: int) -> PageExtraction:
        regions = self._read_ocr_regions(str(path), page_number)
        return PageExtraction(
            page_number=page_number,
            text=" ".join(region.text for region in regions),
            method="easyocr" if regions else "empty",
            regions=regions,
        )

    def _extract_pdf(self, path: Path) -> tuple[PageExtraction, ...]:
        import fitz

        pages: list[PageExtraction] = []
        with fitz.open(path) as document:
            if document.page_count == 0:
                raise DocumentReadError(f"PDF has no pages: {path}")

            for index, page in enumerate(document):
                page_number = index + 1
                native_text = page.get_text("text").strip()
                if native_text:
                    regions = self._pdf_text_regions(page, page_number)
                    pages.append(
                        PageExtraction(
                            page_number=page_number,
                            text=native_text,
                            method="pdf_text",
                            regions=regions,
                        )
                    )
                else:
                    pages.append(self._ocr_pdf_page(page, page_number, fitz))

        return tuple(pages)

    @staticmethod
    def _pdf_text_regions(
        page: PDFPage, page_number: int
    ) -> tuple[TextRegion, ...]:
        regions: list[TextRegion] = []
        for word in page.get_text("words"):
            x0, y0, x1, y1, text = word[:5]
            if not str(text).strip():
                continue
            coordinates = (
                (float(x0), float(y0)),
                (float(x1), float(y0)),
                (float(x1), float(y1)),
                (float(x0), float(y1)),
            )
            regions.append(
                TextRegion(
                    text=str(text),
                    confidence=None,
                    page_number=page_number,
                    source="pdf_text",
                    coordinates=coordinates,
                    coordinate_space="pdf_points",
                )
            )
        return tuple(regions)

    def _ocr_pdf_page(
        self, page: PDFPage, page_number: int, fitz_module: PDFBackend
    ) -> PageExtraction:
        import numpy as np

        scale = self._pdf_dpi / 72
        pixmap = page.get_pixmap(
            matrix=fitz_module.Matrix(scale, scale),
            colorspace=fitz_module.csRGB,
            alpha=False,
        )
        image = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(
            pixmap.height, pixmap.width, pixmap.n
        )
        regions = self._read_ocr_regions(image, page_number)
        return PageExtraction(
            page_number=page_number,
            text=" ".join(region.text for region in regions),
            method="easyocr" if regions else "empty",
            regions=regions,
        )

    def _read_ocr_regions(
        self, image: str | np.ndarray, page_number: int
    ) -> tuple[TextRegion, ...]:
        reader = self._get_reader()
        results = reader.readtext(image, detail=1, paragraph=False)
        regions: list[TextRegion] = []
        for coordinates, text, confidence in results:
            if not text.strip():
                continue
            regions.append(
                TextRegion(
                    text=text,
                    confidence=float(confidence),
                    page_number=page_number,
                    source="easyocr",
                    coordinates=tuple(
                        (float(point[0]), float(point[1])) for point in coordinates
                    ),
                    coordinate_space="pixels",
                )
            )
        return tuple(regions)

    def _get_reader(self) -> OCRReader:
        if self._reader is None:
            import easyocr

            self._reader = easyocr.Reader(list(self._languages), gpu=self._gpu)
        return self._reader
