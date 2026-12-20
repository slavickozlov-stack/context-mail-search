"""Atomic desktop snapshots. Never load a snapshot supplied by another user."""

import hashlib
import json
import os
import sqlite3
from contextlib import closing
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from tempfile import NamedTemporaryFile

SCHEMA = 1


def fingerprint(sources, models):
    digest = hashlib.sha256()

    def add(value):
        digest.update(json.dumps(value, ensure_ascii=True).encode() + b"\n")

    add(SCHEMA)
    if os.name == "nt":
        # Rebuild Windows snapshots that stored backslashes in source IDs.
        add("posix-source-ids")
    for dependency in (
        "pymorphy3",
        "pymorphy3-dicts-ru",
        "pypdf",
        "tesserocr",
        "openpyxl",
        "python-pptx",
    ):
        try:
            add((dependency, version(dependency)))
        except PackageNotFoundError:
            add((dependency, None))
    for root in (models / "bge", Path(os.getenv("MAILSEARCH_TESSDATA", models / "ocr"))):
        for file in sorted(root.glob("*")):
            stat = file.stat()
            add((str(file), stat.st_size, stat.st_mtime_ns))
    for name, root in sorted(sources.items()):
        if not root.is_dir() or root.is_symlink():
            raise FileNotFoundError("Источник недоступен")
        add((name, str(root)))
        for file in sorted(root.rglob("*")):
            if file.is_symlink() or any(p.startswith(".") for p in file.relative_to(root).parts):
                continue
            if file.is_file():
                stat = file.stat()
                add(
                    (
                        str(file),
                        stat.st_size,
                        stat.st_mtime_ns,
                        stat.st_ctime_ns,
                        os.access(file, os.R_OK),
                    )
                )
    return digest.hexdigest()


def save(path, index, sources, warnings, stamp):
    info = {
        "sources": {k: str(v) for k, v in sources.items()},
        "stamp": stamp,
        "links": {k: sorted(v) for k, v in index.links.items()},
        "warnings": warnings,
    }
    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        tmp = Path(temp.name)
    try:
        with closing(sqlite3.connect(tmp)) as db, db:
            index.db.backup(db)
            db.execute("CREATE TABLE info (data TEXT)")
            db.execute("INSERT INTO info VALUES (?)", (json.dumps(info),))
            db.execute("CREATE TABLE embeddings (data BLOB)")
            if index.vectors and index.vectors.rows:
                db.executemany(
                    "INSERT INTO embeddings VALUES (?)",
                    ((v.astype("<f4").tobytes(),) for v in index.vectors.matrix),
                )
            db.commit()
            db.execute("VACUUM")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def restore(path, index, models):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        info = json.loads(db.execute("SELECT data FROM info").fetchone()[0])
        sources = {k: Path(v) for k, v in info["sources"].items()}
        if info["stamp"] != fingerprint(sources, models):
            return sources, None
        if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError("Повреждён индекс")
        db.backup(index.db)
    index.db.execute("DROP TABLE info")
    if index.encoder:
        import numpy as np

        from .neural import VectorIndex

        rows = list(index.db.execute("SELECT * FROM chunks WHERE quoted=0 ORDER BY rowid"))
        matrix = [
            np.frombuffer(r[0], dtype="<f4")
            for r in index.db.execute("SELECT data FROM embeddings ORDER BY rowid")
        ]
        if len(matrix) != len(rows):
            raise ValueError("Размер индекса изменился")
        index.vectors = VectorIndex(index.encoder, rows, ann=index.ann, restored=matrix)
    index.db.execute("DROP TABLE embeddings")
    index.links = {k: set(v) for k, v in info["links"].items()}
    return sources, info["warnings"]
