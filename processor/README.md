# InvoiceIQ document processor

The processor currently provides reusable PDF and image text extraction. It
uses selectable PDF text when available and EasyOCR for images and scanned PDF
pages. Extraction output keeps page numbers, confidence where available,
coordinates, coordinate units, and the extraction source for every region.

## Install

From this directory, install the package and development dependencies:

```powershell
python -m pip install -e ".[dev]"
```

EasyOCR downloads its pretrained model files the first time a reader is created.
The model is initialized lazily when extraction starts, not when this package
is imported.

## Example

```python
from invoiceiq_processor import OCRProcessor

processor = OCRProcessor(languages=("en",))
result = processor.extract("invoice.pdf")

for page in result.pages:
    for region in page.regions:
        print(region.text, region.confidence, region.source)
```

`TextRegion.confidence` is `None` for selectable PDF text because that text
does not come with an OCR confidence score. Coordinates use PDF points for
selectable PDF text and pixels for EasyOCR results. Image formats supported by
EasyOCR include PNG and JPEG.
