# InvoiceIQ document processor

The processor provides reusable PDF and image text extraction plus deterministic
invoice field extraction. It uses selectable PDF text when available and
EasyOCR for images and scanned PDF pages. Extracted fields retain page number,
confidence where available, coordinates, coordinate units, and source.

The field parser looks for common invoice labels (invoice number, dates,
subtotal, tax, total, and explicit currency codes), including Indian lakh
grouping and aggregation of separate CGST/SGST lines. It is rule-based and may
leave fields blank or misread unusual layouts, so reviewers should verify
results before approval. Numeric dates are interpreted as day-first. Line-item
extraction is not implemented yet.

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

Extract common invoice fields:

```python
from invoiceiq_processor import OCRProcessor, extract_invoice_fields

result = OCRProcessor().extract("invoice.pdf")
fields = extract_invoice_fields(result)
print(fields["total"])
```

`TextRegion.confidence` is `None` for selectable PDF text because that text
does not come with an OCR confidence score. Coordinates use PDF points for
selectable PDF text and pixels for EasyOCR results. Image formats supported by
EasyOCR include PNG and JPEG.
