import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys
from . import Index


def main():
    parser = argparse.ArgumentParser(description="Локальный поиск по письмам и файлам")
    parser.add_argument("folder", type=Path, help="Папка с доверенными файлами")
    parser.add_argument("query", help="Слово или фраза")
    parser.add_argument("--direct", action="store_true", help="Только прямые совпадения")
    parser.add_argument("--json", action="store_true", help="Машиночитаемая выдача")
    args = parser.parse_args()
    idx = Index()
    try:
        warnings = idx.rebuild(args.folder)
        hits = idx.search(args.query, exact=args.direct)
    except ValueError as exc:
        parser.error(str(exc))
    finally:
        idx.close()
    if args.json:
        print(json.dumps({"hits": [asdict(h) for h in hits], "warnings": warnings},
                         ensure_ascii=False, indent=2))
        return
    for warning in warnings:
        print("Пропуск:", warning, file=sys.stderr)
    print(f"Найдено: {len(hits)}")
    labels = {"direct": "Прямое", "context": "По смыслу", "related": "Связь"}
    for hit in hits:
        print(f"\n[{labels[hit.group]}] {hit.source} · {hit.reason}\n{hit.snippet}")


if __name__ == "__main__":
    main()
