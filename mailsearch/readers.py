"""Read local files without following links or unpacking attachments on disk."""
from dataclasses import dataclass
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

MAX_BYTES = 16 * 1024 * 1024
TEXT = {".txt", ".md", ".csv", ".html", ".htm"}
SUPPORTED = TEXT | {".docx", ".eml"}


@dataclass(frozen=True)
class Document:
    title: str
    body: str
    attachment: str = ""


class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.skip = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "head"}:
            self.skip += 1
        if tag in {"p", "br", "div", "tr"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "head"}:
            self.skip = max(0, self.skip - 1)

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def html_text(content):
    parser = VisibleText()
    parser.feed(content)
    parser.close()
    return " ".join(parser.parts)


def extract(data, suffix, charset=None):
    if suffix == ".docx":
        with ZipFile(BytesIO(data)) as archive:
            with archive.open("word/document.xml") as stream:
                raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES or b"<!DOCTYPE" in raw.upper():
            raise ValueError("Недопустимый XML или превышен лимит DOCX")
        xml = ET.fromstring(raw)
        return "\n".join("".join(t.text or "" for t in p.iterfind(".//{*}t"))
                         for p in xml.iterfind(".//{*}p"))
    text = data.decode(charset or "utf-8-sig")
    return html_text(text) if suffix in {".html", ".htm"} else text


def read(path: Path, warnings):
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED:
        warnings.append(f"{path.name}: формат не поддерживается")
        return
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Файл больше 16 МиБ")
    if suffix != ".eml":
        yield Document(path.stem, extract(raw, suffix))
        return
    message = BytesParser(policy=policy.default).parsebytes(raw)
    body = message.get_body(preferencelist=("plain", "html"))
    text = ""
    if body is not None:
        text = body.get_content()
        if body.get_content_subtype() == "html":
            text = html_text(text)
    yield Document(str(message.get("Subject", "")), text)
    for i, part in enumerate(message.iter_attachments(), start=1):
        name = part.get_filename() or f"part-{i}"
        ext = Path(name).suffix.lower()
        if ext not in TEXT | {".docx"}:
            warnings.append(f"{path.name} → {name}: формат вложения не поддерживается")
            continue
        try:
            content = extract(part.get_payload(decode=True) or b"", ext, part.get_content_charset())
        except Exception as exc:
            warnings.append(f"{path.name} → {name}: {exc}")
            continue
        yield Document(name, content, name)
