"""Run from the root with python -m examples.benchmark."""

import argparse
import json
from email.message import EmailMessage
from math import log2
from pathlib import Path
from statistics import mean, median
from tempfile import TemporaryDirectory
from time import perf_counter

from mailsearch import Index


def build(root):
    cases = json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf-8"))
    queries = {}
    for number, (query, literal, related, distractor) in enumerate(cases):
        names = [f"{number:02d}{suffix}" for suffix in ("a.eml", "b.txt", "c.txt")]
        msg = EmailMessage()
        msg["Subject"] = "Уведомление"
        msg.set_content(literal)
        (root / names[0]).write_bytes(msg.as_bytes())
        (root / names[1]).write_text(related, encoding="utf-8")
        (root / names[2]).write_text(distractor, encoding="utf-8")
        queries[query] = set(names[:2])
    return queries


def metrics(found, gold):
    flags = [int(name in gold) for name in found[:10]]
    ideal = sum(1 / log2(i + 2) for i in range(min(len(gold), 10)))
    return {
        "recall@5": sum(flags[:5]) / len(gold),
        "precision@5": sum(flags[:5]) / 5,
        "mrr@10": next((1 / (i + 1) for i, f in enumerate(flags) if f), 0),
        "ndcg@10": sum(f / log2(i + 2) for i, f in enumerate(flags)) / ideal,
    }


def evaluate(idx, queries, mode):
    scores, times = [], []
    for query, gold in queries.items():
        start = perf_counter()
        hits = idx.search(query, mode=mode)
        times.append(1000 * (perf_counter() - start))
        scores.append(metrics([h.source for h in hits], gold))
    return {k: round(mean(s[k] for s in scores), 4) for k in scores[0]} | {
        "median_ms": round(median(times), 1)
    }


def run(root, models, rerank):
    queries = build(root)
    results = {}
    for name in [None, *models]:
        encoder = None
        if name:
            from mailsearch.neural import Encoder

            encoder = Encoder(".models", name)
        idx = Index(encoder=encoder)
        try:
            warnings = idx.rebuild(root)
            if warnings:
                raise RuntimeError(warnings)
            if not name:
                results["lexical"] = evaluate(idx, queries, "lexical")
                continue
            for mode in ("dense", "hybrid"):
                results[f"{name}-{mode}"] = evaluate(idx, queries, mode)
            if rerank and name == "bge":
                from mailsearch.neural import Reranker

                idx.reranker = Reranker(".models/rank-int8")
                results["bge-reranked"] = evaluate(idx, queries, "hybrid")
        finally:
            idx.close()
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", nargs="*", choices=["e5", "bge"], default=[])
    parser.add_argument("--rerank", action="store_true")
    args = parser.parse_args()
    with TemporaryDirectory() as folder:
        print(json.dumps(run(Path(folder), args.models, args.rerank), indent=2))
