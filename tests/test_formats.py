import tempfile
import unittest
from email.message import EmailMessage
from importlib.util import find_spec
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from mailsearch import Index


class FormatTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.index = Index()
        self.addCleanup(self.index.close)

    def test_zip_no_extraction(self):
        with ZipFile(self.root / "z.zip", "w") as archive:
            archive.writestr("a.txt", "Ракета")
            archive.writestr("nested.zip", "ignored")
        self.assertEqual(len(self.index.rebuild(self.root)), 1)
        self.assertEqual(self.index.search("ракета")[0].source, "z.zip → z.zip / a.txt")
        self.assertEqual(len(list(self.root.iterdir())), 1)

    @unittest.skipUnless(find_spec("openpyxl"), "install [docs]")
    def test_spreadsheet_attachment(self):
        from openpyxl import Workbook

        out = BytesIO()
        wb = Workbook()
        wb.active.append(["Продукт", "Цена"])
        wb.active.append(["Арбуз", 120])
        wb.active.append(["Дыня", 200])
        wb.save(out)
        msg = EmailMessage()
        msg.set_content("Вложение")
        msg.add_attachment(
            out.getvalue(), maintype="application", subtype="octet-stream", filename="Смета.xlsx"
        )
        (self.root / "m.eml").write_bytes(msg.as_bytes())
        self.assertFalse(self.index.rebuild(self.root))
        hits = self.index.search("Дыня")
        self.assertEqual(hits[0].source, "m.eml → Смета.xlsx")
        self.assertIn("Цена", hits[0].snippet)
        self.assertIn("строка 3", hits[0].snippet)
        self.assertEqual(len(self.index.search("Цена")), 2)

    @unittest.skipUnless(find_spec("pptx"), "install [docs]")
    def test_pptx(self):
        from pptx import Presentation

        slides = Presentation()
        slide = slides.slides.add_slide(slides.slide_layouts[0])
        slide.shapes.title.text = "Бюджет"
        slides.save(self.root / "slides.pptx")
        self.assertFalse(self.index.rebuild(self.root))
        self.assertIn("слайд 1", self.index.search("бюджет")[0].snippet)

    @unittest.skipUnless(find_spec("pypdf"), "install [docs]")
    def test_text_pdf(self):
        from pypdf import PdfWriter
        from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

        writer = PdfWriter()
        page = writer.add_blank_page(400, 400)
        font = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
        )
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 14 Tf 50 250 Td (Invoice) Tj ET")
        page[NameObject("/Contents")] = stream
        writer.write(self.root / "abc.pdf")
        self.assertFalse(self.index.rebuild(self.root))
        self.assertIn("стр. 1", self.index.search("invoice")[0].snippet)

    @unittest.skipUnless(
        find_spec("tesserocr")
        and find_spec("PIL")
        and Path(".models/ocr/rus.traineddata").exists(),
        "install OCR data",
    )
    def test_ocr(self):
        from PIL import Image, ImageDraw, ImageFont

        image = Image.new("RGB", (850, 170), "white")
        ImageDraw.Draw(image).text(
            (40, 40), "INVOICE 2026", fill="black", font=ImageFont.load_default(size=70)
        )
        image.save(self.root / "page.png")
        image.save(self.root / "scan.pdf")
        self.assertFalse(self.index.rebuild(self.root))
        self.assertEqual(len(self.index.search("invoice")), 2)
