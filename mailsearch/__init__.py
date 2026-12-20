"""One private in-memory index per input folder."""

import re
import sqlite3
from collections import Counter
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path

from .ranking import fuse, rerank
from .readers import read
from .terms import ALIASES, STOP, phrase, tokens


@dataclass(frozen=True)
class Hit:
    source: str
    group: str
    snippet: str
    reason: str
    score: float = 0.0
    pair_score: float | None = None


def passages(text):
    words = text.split()
    for start in range(0, len(words), 64):
        yield " ".join(words[start : start + 80])
        if start + 80 >= len(words):
            break


def clean(text):
    return " ".join(re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", text).split())


class Index:
    def __init__(
        self,
        *,
        encoder=None,
        ann=False,
        reranker=None,
        depth=30,
        minimum=None,
        candidates=100,
        shared=False,
    ):
        if depth < 1 or candidates < 1:
            raise ValueError("Глубина поиска должна быть положительной")
        self.encoder = encoder
        self.ann = ann
        self.reranker = reranker
        self.depth = depth
        self.candidates = candidates
        self.minimum = (
            minimum
            if minimum is not None
            else (0.80 if getattr(encoder, "name", "") == "e5" else 0.45)
        )
        if not -1 <= self.minimum <= 1:
            raise ValueError("Порог должен быть в диапазоне от -1 до 1")
        self.links = {}
        self.vectors = None
        self.db = sqlite3.connect(":memory:", check_same_thread=not shared)
        self.db.row_factory = sqlite3.Row
        self.db.execute("""CREATE VIRTUAL TABLE chunks USING fts5(
            title, body, raw UNINDEXED, source UNINDEXED, parent UNINDEXED, quoted UNINDEXED,
            tokenize = "unicode61 remove_diacritics 0 tokenchars '-'")""")

    def close(self):
        self.db.close()

    def rebuild(self, root, *, catalog=None):
        return self.rebuild_sources({"": root}, catalog=catalog)

    def rebuild_sources(self, sources, *, progress=None, catalog=None):
        roots = {name: Path(root) for name, root in sources.items()}
        if any(not root.is_dir() for root in roots.values()):
            raise ValueError("Укажите доступную папку с документами")
        warnings = []
        message_ids, replies = {}, {}
        with self.db:
            self.db.execute("DELETE FROM chunks")
            for name, root in roots.items():
                paths = sorted(root.rglob("*"))
                for position, path in enumerate(paths, 1):
                    if progress:
                        progress(f"{name} · Чтение {position} из {len(paths)}")
                    if path.is_symlink() or not path.is_file() or path.name.startswith("."):
                        continue
                    relative = path.relative_to(root)
                    if any(part.startswith(".") for part in relative.parts):
                        continue
                    # Source IDs use "/" on every platform, including in desktop snapshots.
                    base = clean((Path(name) / relative).as_posix())
                    for doc in read(path, warnings):
                        source = base
                        parent = ""
                        if doc.attachment:
                            parent = base
                            source += " → " + clean(doc.attachment)
                        if doc.message_id:
                            message_ids.setdefault(doc.message_id, base)
                        if doc.reply_to:
                            replies[base] = doc.reply_to
                        title = clean(doc.title)
                        if catalog is not None:
                            catalog.add(source, parent, path, doc)
                        for passage in passages(doc.body or title):
                            self.db.execute(
                                "INSERT INTO chunks VALUES (?,?,?,?,?,?)",
                                (
                                    " ".join(tokens(title)),
                                    " ".join(tokens(passage)),
                                    clean(title + " — " + passage),
                                    source,
                                    parent,
                                    int(doc.quoted),
                                ),
                            )
            if self.encoder is not None:
                from .neural import VectorIndex

                rows = list(self.db.execute("SELECT * FROM chunks WHERE quoted=0 ORDER BY rowid"))
                vectors = VectorIndex(
                    self.encoder, rows, ann=self.ann, previous=self.vectors, progress=progress
                )
            if progress:
                progress("Завершаем индексацию…")
        links = {}
        for source, target in replies.items():
            previous = message_ids.get(target)
            if previous and previous != source:
                links.setdefault(source, set()).add(previous)
                links.setdefault(previous, set()).add(source)
        self.links = links
        if self.encoder is not None:
            self.vectors = vectors
        return [clean(w) for w in warnings]

    def _match(self, expression):
        return self.db.execute(
            """SELECT * FROM chunks WHERE chunks MATCH ?
            ORDER BY quoted, bm25(chunks, 3.0, 1.0), source, rowid""",
            (expression,),
        )

    def _neighbors(self, rows, query):
        # Count independent sources, not overlapping windows or exact copies.
        seen, per_file = set(), {}
        for row in rows:
            body = row["body"]
            if row["quoted"] or body in seen:
                continue
            seen.add(body)
            words = body.split()
            for i, word in enumerate(words):
                if word != query:
                    continue
                window = words[max(0, i - 12) : i + 13]
                terms = {
                    w
                    for w in window
                    if len(w) >= 5 and w.isalpha() and w != query and w not in STOP
                }
                per_file.setdefault(row["parent"] or row["source"], set()).update(terms)
        counts = Counter(w for terms in per_file.values() for w in terms)
        candidates = sorted((w for w in counts if counts[w] >= 2), key=lambda w: (-counts[w], w))
        if not candidates:
            return []
        # Ignore repeated boilerplate before forming up to fifteen NEAR queries.
        size = self.db.execute("SELECT count(*) FROM chunks").fetchone()[0]
        if size < 50:
            return candidates[:6]
        chosen = []
        for term in candidates[:24]:
            frequency = self.db.execute(
                "SELECT count(*) FROM chunks WHERE chunks MATCH ?", ("body : " + phrase([term]),)
            ).fetchone()[0]
            if frequency * 3 <= size:
                chosen.append(term)
                if len(chosen) == 6:
                    break
        return chosen

    def search(self, query, *, exact=False, mode="hybrid", exhaustive=False):
        words = list(tokens(query))
        if not words:
            raise ValueError("Введите слово или фразу")
        if mode not in {"hybrid", "lexical", "dense"}:
            raise ValueError("Неизвестный режим")
        if mode == "dense" and self.vectors is None:
            raise ValueError("Нужна векторная модель")
        direct = list(self._match(phrase(words)))
        literal, aliases, context, semantic = [], [], [], []
        parents = {}

        def add(bucket, row, group, reason):
            name = row["source"]
            bucket.append(Hit(name, group, row["raw"], reason))
            if row["parent"]:
                parents.setdefault(
                    row["parent"],
                    Hit(row["parent"], "related", row["raw"], "Совпадение во вложении " + name),
                )

        if exact or mode != "dense":
            for row in direct:
                add(literal, row, "direct", "Слово или словоформа")
        if exact:
            return fuse([(1, literal)])
        if mode != "dense" and len(words) == 1:
            for alias in ALIASES.get(words[0], ()):
                for row in self._match(phrase(tokens(alias))):
                    if row["quoted"]:
                        continue
                    add(aliases, row, "context", "Словарь · " + alias)
            for x, y in combinations(self._neighbors(direct, words[0]), 2):
                expression = f'body : NEAR("{x}" "{y}", 12)'
                for row in self._match(expression):
                    if row["quoted"]:
                        continue
                    add(context, row, "context", f"Общий контекст · {x}, {y}")
        if mode != "lexical" and self.vectors is not None:
            count = len(self.vectors.rows) if exhaustive else self.candidates
            for row, value in self.vectors.search(query, count, self.minimum, exhaustive):
                add(semantic, row, "context", f"{self.encoder.name} · cosine {value:.3f}")

        # IDs favor literal matches. Never truncate the full lexical list.
        code = any(c.isdigit() for c in query)
        hits = fuse(
            [(3 if code else 1.2, literal), (1.0, semantic), (0.9, aliases), (0.6, context)]
        )
        if self.reranker is not None:
            hits = rerank(query, hits, self.reranker, self.depth)
        present = {h.source for h in hits}
        for name in sorted(present | set(parents)):
            for neighbor in sorted(self.links.get(name, ())):
                if neighbor in present or neighbor in parents:
                    continue
                row = self.db.execute(
                    "SELECT raw FROM chunks WHERE source=? LIMIT 1", (neighbor,)
                ).fetchone()
                if row:
                    parents[neighbor] = Hit(
                        neighbor, "related", row["raw"], "Цепочка переписки · " + name
                    )
        return hits + [p for name, p in parents.items() if name not in present]
