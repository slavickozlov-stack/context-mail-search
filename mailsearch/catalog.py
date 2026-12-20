"""Text-only previews from the same read as the index. Never resolve a client path."""

from datetime import datetime
from email.utils import parsedate_to_datetime

from . import clean

MAX_PREVIEW = 32_000


def sent_date(value):
    try:
        return parsedate_to_datetime(value).date().isoformat()
    except (TypeError, ValueError, OverflowError):
        return ""


class Catalog:
    def __init__(self):
        self.items = {}
        self.text = {}
        self.truncated = set()

    def add(self, source, parent, path, doc):
        if source not in self.items:
            if parent:
                # Standalone ZIPs have indexed members but no separate text of their own.
                if parent not in self.items:
                    self.items[parent] = dict(
                        kind="document", title=clean(path.name), sender="", date="",
                        recipient="", parent="",
                    )
                    self.text[parent] = ""
                kind = "attachment"
                title = clean(doc.attachment)
                origin = self.items.get(parent, {})
                sender = origin.get("sender", "")
                date = origin.get("date", "")
            elif path.suffix.lower() == ".eml":
                kind = "mail"
                title = clean(doc.subject) or clean(path.name)
                sender = clean(doc.sender)
                date = sent_date(doc.sent)
            else:
                kind = "document"
                title = clean(path.name)
                sender = ""
                try:
                    date = datetime.fromtimestamp(path.stat().st_mtime).date().isoformat()
                except (OSError, OverflowError, ValueError):
                    date = ""
            self.items[source] = dict(
                kind=kind, title=title, sender=sender, date=date,
                recipient=clean(doc.recipient), parent=parent,
            )
            self.text[source] = ""

        if source in self.truncated:
            return
        body = doc.body.strip()
        if doc.quoted or " · " in doc.title and self.items[source]["kind"] != "mail":
            body = f"{doc.title}\n{body}"
        previous = self.text[source]
        piece = ("\n\n" if previous and body else "") + body
        remaining = MAX_PREVIEW - len(previous)
        if len(piece) > remaining:
            self.truncated.add(source)
        self.text[source] = previous + piece[:remaining]

    def filter(self, hits, request):
        counts = dict(all=0, mail=0, attachment=0, document=0)
        selected = []
        sender = request.sender.strip().casefold()
        for hit in hits:
            item = self.items[hit.source]
            if sender and sender not in item["sender"].casefold():
                continue
            if request.since and item["date"] < request.since.isoformat():
                continue
            if request.until and (not item["date"] or item["date"] > request.until.isoformat()):
                continue
            counts["all"] += 1
            counts[item["kind"]] += 1
            if request.kind in ("all", item["kind"]):
                selected.append(hit)
        if request.order != "relevance":
            newest = request.order == "newest"
            selected.sort(
                key=lambda h: self.items[h.source]["date"] or ("" if newest else "9999-12-31"),
                reverse=newest,
            )
        return selected, counts
