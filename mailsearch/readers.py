"""Read local files without following links or unpacking attachments on disk."""

from dataclasses import dataclass
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from .formats import EXTRA, check_office, sections

MAX_BYTES = 16 * 1024 * 1024
TEXT = {".txt", ".md", ".csv", ".html", ".htm"}
SUPPORTED = TEXT | EXTRA | {".docx", ".eml", ".zip"}


@dataclass(frozen=True)
class Document:
    title: str
    body: str
    attachment: str = ""
    message_id: str = ""
    reply_to: str = ""
    quoted: bool = False
    subject: str = ""
    sender: str = ""
    recipient: str = ""
    sent: str = ""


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
        check_office(data)
        with ZipFile(BytesIO(data)) as archive, archive.open("word/document.xml") as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES or b"<!DOCTYPE" in raw.upper():
            raise ValueError("Недопустимый XML или превышен лимит DOCX")
        xml = ET.fromstring(raw)
        return "\n".join(
            "".join(t.text or "" for t in p.iterfind(".//{*}t")) for p in xml.iterfind(".//{*}p")
        )
    text = data.decode(charset or "utf-8-sig")
    return html_text(text) if suffix in {".html", ".htm"} else text


def unpack(data, name, warnings, *, attachment="", charset=None):
    suffix = Path(name).suffix.lower()

    def warn(reason):
        warnings.append(f"{name}: {reason}")

    if suffix == ".zip":
        check_office(data)
        with ZipFile(BytesIO(data)) as archive:
            for info in archive.infolist():
                if info.is_dir():
                    continue
                ext = Path(info.filename).suffix.lower()
                if info.file_size > MAX_BYTES or ext not in TEXT | EXTRA | {".docx"}:
                    warn(f"{info.filename}: пропуск по размеру или формату")
                    continue
                member = name + " / " + info.filename
                try:
                    yield from unpack(archive.read(info), member, warnings, attachment=member)
                except Exception as exc:  # noqa: BLE001 - isolate individual parser failures
                    warn(f"{member}: {exc}")
    elif suffix in EXTRA:
        for location, text in sections(data, suffix, warn):
            yield Document(f"{name} · {location}", text, attachment)
    else:
        yield Document(
            name if attachment else Path(name).stem, extract(data, suffix, charset), attachment
        )


def read(path: Path, warnings):
    # Isolate third-party parser failures at the input boundary only.
    try:
        yield from _read(path, warnings)
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"{path.name}: {exc}")


def _read(path: Path, warnings):
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED:
        warnings.append(f"{path.name}: формат не поддерживается")
        return
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Файл больше 16 МиБ")
    if suffix != ".eml":
        yield from unpack(raw, path.name, warnings)
        return
    message = BytesParser(policy=policy.default).parsebytes(raw)
    body = message.get_body(preferencelist=("plain", "html"))
    text = ""
    if body is not None:
        text = body.get_content()
        if body.get_content_subtype() == "html":
            text = html_text(text)
    subject = str(message.get("Subject", ""))
    headers = [str(message.get(h, "")) for h in ("From", "To", "Cc", "Date")]
    title = " · ".join(filter(None, [subject, *headers]))
    current, history = [], []
    signature = False
    for line in text.splitlines():
        if line == "-- " or line.strip() == "-----Original Message-----":
            signature = True
        (history if signature or line.lstrip().startswith(">") else current).append(line)
    yield Document(
        title,
        "\n".join(current),
        message_id=str(message.get("Message-ID", "")).strip(),
        reply_to=str(message.get("In-Reply-To", "")).strip(),
        subject=subject,
        sender=headers[0],
        recipient=headers[1],
        sent=headers[3],
    )
    if history:
        yield Document("Цитата или подпись", "\n".join(history), quoted=True)
    names = set()
    for i, part in enumerate(message.iter_attachments(), start=1):
        name = part.get_filename() or f"part-{i}"
        original = name
        number = 1
        while name in names:
            number += 1
            name = f"{Path(original).stem} ({number}){Path(original).suffix}"
        names.add(name)
        ext = Path(name).suffix.lower()
        if ext not in SUPPORTED - {".eml"}:
            warnings.append(f"{path.name} → {name}: формат вложения не поддерживается")
            continue
        try:
            yield from unpack(
                part.get_payload(decode=True) or b"",
                name,
                warnings,
                attachment=name,
                charset=part.get_content_charset(),
            )
        except Exception as exc:  # noqa: BLE001 - isolate individual parser failures
            warnings.append(f"{path.name} → {name}: {exc}")
            continue
