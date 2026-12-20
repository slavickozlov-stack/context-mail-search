"""Measure throughput, latency, disk use and peak RSS on a synthetic corpus."""

import argparse
import json
import resource
import sys
from email.message import EmailMessage
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from mailsearch.workspace import Workspace

TOPICS = [
    "аренда",
    "совещание",
    "пропуск",
    "командировка",
    "оплата",
    "договор",
    "отпуск",
    "отгрузка",
    "перевод",
    "доставка",
]


def generate(folder, count):
    folder.mkdir()
    for i in range(count):
        topic = TOPICS[i % len(TOPICS)]
        text = f"Проект ID-{i:06d}. Отдел {i % 100}. Подтверждена заявка по теме «{topic}». Ответ ожидается до {i % 28 + 1} мая."
        if i % 2:
            (folder / f"{i}.txt").write_text(text, encoding="utf-8")
        else:
            msg = EmailMessage()
            msg["Subject"] = f"Заявка {i}"
            msg.set_content(text)
            (folder / f"{i}.eml").write_bytes(msg.as_bytes())


def run(root, count, models):
    folder = root / "demo"
    generate(folder, count)
    state = root / "state"
    ws = Workspace(state, models)
    start = perf_counter()
    try:
        ws.folder(folder)
        indexed = perf_counter() - start
        if ws.count != count or ws.warnings:
            raise RuntimeError("Индекс неполный")
        size = ws.snapshot.stat().st_size
    finally:
        ws.close()
    ws = Workspace(state, models)
    start = perf_counter()
    try:
        ws.resume()
        restored = perf_counter() - start
        durations = []
        for i in range(50):
            query = TOPICS[i % 10] if i < 30 else f"ID-{i:06d}"
            start = perf_counter()
            hits = ws.search(query, False)
            durations.append((perf_counter() - start) * 1000)
            if i >= 30 and not any(h.group == "direct" and query in h.snippet for h in hits):
                raise RuntimeError("Пропущен идентификатор")
        return {
            "sources": count,
            "encoder": "bge" if ws.index.encoder else "none",
            "index_s": round(indexed, 2),
            "resume_s": round(restored, 2),
            "median_ms": round(median(durations), 1),
            "p95_ms": round(sorted(durations)[47], 1),
            "snapshot_MiB": round(size / 2**20, 1),
            "peak_RSS_MiB": round(
                resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                / (2**20 if sys.platform == "darwin" else 1024),
                1,
            ),
        }
    finally:
        ws.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=10000)
    parser.add_argument("--bge", action="store_true")
    args = parser.parse_args()
    if args.count < 50:
        parser.error("Нужно минимум 50 источников")
    if args.bge and not Path(".models/bge/model.onnx").is_file():
        parser.error("Загрузите BGE-M3")
    with TemporaryDirectory() as work:
        root = Path(work)
        print(json.dumps(run(root, args.count, Path(".models") if args.bge else root / "empty")))
