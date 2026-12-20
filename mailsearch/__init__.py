"""One private in-memory index per input folder."""
from collections import Counter
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path
import re
import sqlite3

from .readers import read
from .terms import ALIASES, STOP, phrase, tokens


@dataclass(frozen=True)
class Hit:
    source: str
    group: str
    snippet: str
    reason: str


def passages(text):
    words = text.split()
    for start in range(0, len(words), 64):
        yield " ".join(words[start:start + 80])
        if start + 80 >= len(words):
            break


def clean(text):
    return " ".join(re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", text).split())


class Index:
    def __init__(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.execute("""CREATE VIRTUAL TABLE chunks USING fts5(
            title, body, raw UNINDEXED, source UNINDEXED, parent UNINDEXED,
            tokenize = "unicode61 remove_diacritics 0 tokenchars '-'")""")

    def close(self):
        self.db.close()

    def rebuild(self, root):
        root = Path(root)
        if not root.is_dir():
            raise ValueError("Укажите папку с документами")
        warnings = []
        with self.db:
            self.db.execute("DELETE FROM chunks")
            for path in sorted(root.rglob("*")):
                if path.is_symlink() or not path.is_file() or path.name.startswith("."):
                    continue
                relative = path.relative_to(root)
                if any(part.startswith(".") for part in relative.parts):
                    continue
                base = clean(str(relative))
                names = Counter()
                try:
                    for doc in read(path, warnings):
                        source = base
                        parent = ""
                        if doc.attachment:
                            parent = base
                            source += " → " + clean(doc.attachment)
                            names[source] += 1
                            if names[source] > 1:
                                source += f" ({names[source]})"
                        title = clean(doc.title)
                        for passage in passages(doc.body or title):
                            self.db.execute(
                                "INSERT INTO chunks VALUES (?,?,?,?,?)",
                                (" ".join(tokens(title)), " ".join(tokens(passage)),
                                 clean(title + " — " + passage), source, parent))
                except Exception as exc:
                    warnings.append(f"{base}: {exc}")
        return [clean(w) for w in warnings]

    def _match(self, expression):
        return self.db.execute("""SELECT * FROM chunks WHERE chunks MATCH ?
            ORDER BY bm25(chunks, 3.0, 1.0), source, rowid""", (expression,))

    @staticmethod
    def _neighbors(rows, query):
        # Count independent sources, not overlapping windows or exact copies.
        seen, per_file = set(), {}
        for row in rows:
            body = row["body"]
            if body in seen:
                continue
            seen.add(body)
            words = body.split()
            for i, word in enumerate(words):
                if word != query:
                    continue
                window = words[max(0, i - 12):i + 13]
                terms = {w for w in window if len(w) >= 5 and w.isalpha()
                         and w != query and w not in STOP}
                per_file.setdefault(row["parent"] or row["source"], set()).update(terms)
        counts = Counter(w for terms in per_file.values() for w in terms)
        return sorted((w for w in counts if counts[w] >= 2),
                      key=lambda w: (-counts[w], w))[:6]

    def search(self, query, *, exact=False):
        words = list(tokens(query))
        if not words:
            raise ValueError("Введите слово или фразу")
        direct = list(self._match(phrase(words)))
        hits, parents = {}, {}

        def collect(rows, group, reason):
            for row in rows:
                name = row["source"]
                if name in hits:
                    continue
                hits[name] = Hit(name, group, row["raw"], reason)
                if row["parent"]:
                    parents.setdefault(row["parent"], Hit(
                        row["parent"], "related", row["raw"], "Совпадение во вложении " + name))

        collect(direct, "direct", "Слово или словоформа")
        if not exact and len(words) == 1:
            for alias in ALIASES.get(words[0], ()):
                collect(self._match(phrase(tokens(alias))), "context", "Словарь · " + alias)
            for x, y in combinations(self._neighbors(direct, words[0]), 2):
                expression = f'body : NEAR("{x}" "{y}", 12)'
                collect(self._match(expression), "context", f"Общий контекст · {x}, {y}")
        if not exact:
            for name, hit in parents.items():
                hits.setdefault(name, hit)
        return list(hits.values())
