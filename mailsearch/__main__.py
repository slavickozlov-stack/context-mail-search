import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from . import Index


def main():
    parser = argparse.ArgumentParser(description="Локальный поиск по письмам и файлам")
    parser.add_argument("folder", type=Path, help="Папка с доверенными файлами")
    parser.add_argument("query", help="Слово или фраза")
    parser.add_argument("--direct", action="store_true", help="Только прямые совпадения")
    parser.add_argument("--json", action="store_true", help="Машиночитаемая выдача")
    parser.add_argument("--models", type=Path, default=Path(".models"))
    parser.add_argument("--encoder", choices=("bge", "e5"))
    parser.add_argument("--ann", action="store_true", help="HNSW")
    parser.add_argument("--full", action="store_true", help="Перебрать все векторы")
    parser.add_argument("--rerank", action="store_true", help="BGE Cross-Encoder")
    parser.add_argument("--threshold", type=float, help="Порог cosine")
    parser.add_argument("--mode", choices=("lexical", "dense", "hybrid"), default="hybrid")
    args = parser.parse_args()
    if args.ann and not args.encoder:
        parser.error("--ann требует --encoder")
    encoder = reranker = None
    if args.encoder or args.rerank:
        from .neural import Encoder, Reranker

        if args.encoder:
            encoder = Encoder(args.models, args.encoder)
        if args.rerank:
            reranker = Reranker(args.models / "rank-int8")
    idx = Index(encoder=encoder, ann=args.ann, reranker=reranker, minimum=args.threshold)
    try:
        warnings = idx.rebuild(args.folder)
        hits = idx.search(args.query, exact=args.direct, mode=args.mode, exhaustive=args.full)
    except ValueError as exc:
        parser.error(str(exc))
    finally:
        idx.close()
    if args.json:
        print(
            json.dumps(
                {"hits": [asdict(h) for h in hits], "warnings": warnings},
                ensure_ascii=False,
                indent=2,
            )
        )
        return
    for warning in warnings:
        print("Пропуск:", warning, file=sys.stderr)
    print(f"Найдено: {len(hits)}")
    labels = {"direct": "Прямое", "context": "По смыслу", "related": "Связь"}
    for hit in hits:
        print(f"\n[{labels[hit.group]}] {hit.source} · {hit.reason}\n{hit.snippet}")


if __name__ == "__main__":
    main()
