"""Measure ANN recall against exhaustive search, without any personal data."""

from time import perf_counter

import numpy as np

from mailsearch.neural import VectorIndex


class Synthetic:
    def __init__(self):
        rng = np.random.default_rng(42)
        vectors = rng.standard_normal((5020, 128), dtype=np.float32)
        self.vectors = vectors / np.linalg.norm(vectors, axis=1, keepdims=True)

    def encode(self, texts, query=False):
        return self.vectors[texts]


def run(index, exact):
    start = perf_counter()
    sets = [
        {item["raw"] for item, _ in index.search(n, 10, exhaustive=exact)}
        for n in range(5000, 5020)
    ]
    return sets, (perf_counter() - start) * 1000


if __name__ == "__main__":
    index = VectorIndex(Synthetic(), [{"raw": i} for i in range(5000)], ann=True)
    truth, elapsed = run(index, True)
    print(f"Flat {elapsed:.2f} ms")
    for ef in [128, 256, 384, 512]:
        index.graph.expansion_search = ef
        found, elapsed = run(index, False)
        recall = sum(len(a & b) for a, b in zip(truth, found)) / 200
        print(f"HNSW ef={ef} recall@10={recall:.3f} {elapsed:.2f} ms")
