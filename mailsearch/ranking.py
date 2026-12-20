"""Weighted reciprocal rank fusion. One vote per source and channel."""

from collections import defaultdict
from dataclasses import replace
from math import isfinite


def fuse(channels, k=60):
    if k < 0:
        raise ValueError("k must be non-negative")
    scores = defaultdict(float)
    best = {}
    evidence = defaultdict(list)
    for weight, candidates in channels:
        if not isfinite(weight) or weight < 0:
            raise ValueError("Expected finite non-negative weights")
        if not weight:
            continue
        seen = set()
        for hit in candidates:
            if hit.source in seen:
                continue
            seen.add(hit.source)
            scores[hit.source] += weight / (k + len(seen))
            best.setdefault(hit.source, hit)
            evidence[hit.source].append(hit.reason)
    return [
        replace(best[name], score=scores[name], reason=" · ".join(evidence[name]))
        for name in sorted(best, key=lambda n: (-scores[n], n))
    ]


def rerank(query, hits, model, depth):
    head = hits[:depth]
    if not head:
        return hits
    values = model.score(query, [hit.snippet for hit in head])
    if len(values) != len(head) or not all(isfinite(x) for x in values):
        raise ValueError("Некорректный ответ модели ранжирования")
    ranked = [replace(h, pair_score=float(s)) for h, s in zip(head, values)]
    return sorted(ranked, key=lambda hit: -hit.pair_score) + hits[len(head) :]
