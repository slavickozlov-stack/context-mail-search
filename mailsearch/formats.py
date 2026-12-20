"""Optional format handlers, limited to trusted input and bounded files."""

import os
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

IMAGES = {".png", ".jpeg", ".jpg", ".tif", ".tiff"}
EXTRA = IMAGES | {".pdf", ".xlsx", ".pptx"}
MAX_PIXELS = 25_000_000


def check_office(data):
    with ZipFile(BytesIO(data)) as archive:
        members = archive.infolist()
        if len(members) > 2500 or sum(m.file_size for m in members) > 64 * 1024**2:
            raise ValueError("Слишком большой распакованный документ")


def ocr(image):
    import tesserocr

    if image.width * image.height > MAX_PIXELS:
        raise ValueError("Превышен лимит пикселей OCR")
    folder = Path(os.getenv("MAILSEARCH_TESSDATA", ".models/ocr"))
    if not all((folder / f"{lang}.traineddata").is_file() for lang in ("rus", "eng")):
        raise ValueError("Загрузите словари OCR rus и eng")
    with tesserocr.PyTessBaseAPI(path=str(folder), lang="rus+eng") as engine:
        engine.SetImage(image.convert("RGB"))
        return engine.GetUTF8Text().strip()


def pdf(data, warn):
    from pypdf import PdfReader

    doc = PdfReader(BytesIO(data))
    if len(doc.pages) > 500:
        raise ValueError("PDF содержит свыше 500 страниц")
    for number, page in enumerate(doc.pages, 1):
        try:
            text = page.extract_text().strip()
            if not text:
                import pypdfium2 as pdfium

                with pdfium.PdfDocument(data) as rendered:
                    sheet = rendered[number - 1]
                    w, h = sheet.get_size()
                    if w * h * 9 > MAX_PIXELS:
                        raise ValueError("Превышен лимит размера страницы")
                    text = ocr(sheet.render(scale=3).to_pil())
            if text:
                yield f"стр. {number}", text
            else:
                warn(f"стр. {number}: нет распознанного текста")
        except Exception as exc:  # noqa: BLE001 - isolate individual parser failures
            warn(f"стр. {number}: {exc}")


def sections(data, suffix, warn):
    if suffix == ".pdf":
        yield from pdf(data, warn)
    elif suffix in IMAGES:
        from PIL import Image

        with Image.open(BytesIO(data)) as image:
            text = ocr(image)
            if not text:
                warn("Нет распознанного текста")
            else:
                yield "OCR", text
    elif suffix == ".xlsx":
        import openpyxl

        check_office(data)
        book = openpyxl.load_workbook(
            BytesIO(data), read_only=True, data_only=True, keep_links=False
        )
        try:
            for sheet in book:
                if (sheet.max_column or 0) > 2000 or (sheet.max_row or 0) > 100000:
                    warn(f"{sheet.title}: превышены размеры листа")
                    continue
                header = None
                for i, row in enumerate(sheet.values, 1):
                    values = [str(x) if x is not None else "" for x in row]
                    if any(values):
                        content = " | ".join(values)
                        yield (
                            f"{sheet.title}, строка {i}",
                            ((header + " / ") if header else "") + content,
                        )
                        if header is None:
                            header = content
        finally:
            book.close()
    elif suffix == ".pptx":
        from pptx import Presentation

        check_office(data)
        for i, slide in enumerate(Presentation(BytesIO(data)).slides, 1):
            texts = []
            for shape in slide.shapes:
                if shape.has_text_frame:
                    texts.append(shape.text)
                if shape.has_table:
                    texts.extend(c.text for row in shape.table.rows for c in row.cells)
            yield f"слайд {i}", " ".join(texts)
