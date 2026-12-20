"""Offline inference. No dynamic code or downloads from model repositories."""

from pathlib import Path

import numpy as np


class Model:
    def __init__(self, path, *, batch=8):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        path = Path(path)
        self.tokenizer = Tokenizer.from_file(str(path / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=512)
        self.tokenizer.enable_padding(pad_id=self.tokenizer.token_to_id("<pad>"), pad_token="<pad>")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        self.session = ort.InferenceSession(
            str(path / "model.onnx"), options, providers=["CPUExecutionProvider"]
        )
        self.batch = batch

    def _infer(self, items):
        for start in range(0, len(items), self.batch):
            encoded = self.tokenizer.encode_batch(items[start : start + self.batch])
            data = {
                "input_ids": np.asarray([t.ids for t in encoded], dtype=np.int64),
                "attention_mask": np.asarray([t.attention_mask for t in encoded], dtype=np.int64),
                "token_type_ids": np.asarray([t.type_ids for t in encoded], dtype=np.int64),
            }
            inputs = {i.name: data[i.name] for i in self.session.get_inputs()}
            yield self.session.run(None, inputs)[0], data["attention_mask"]


def normalized(values):
    values = np.asarray(values, dtype=np.float32)
    norms = np.linalg.norm(values, axis=1, keepdims=True)
    if not np.all(np.isfinite(norms)) or np.any(norms == 0):
        raise ValueError("Некорректный вектор модели")
    return values / norms


class Encoder(Model):
    def __init__(self, root, name):
        if name not in ("e5", "bge"):
            raise ValueError("Выберите bge или e5")
        super().__init__(Path(root) / name)
        self.name = name

    def encode(self, texts, *, query=False):
        if self.name == "e5":
            prefix = "query: " if query else "passage: "
            texts = [prefix + t for t in texts]
        result = []
        for hidden, mask in self._infer(texts):
            if hidden.ndim != 3:
                raise ValueError("Ожидаются векторы токенов, проверьте ONNX-файл")
            if self.name == "e5":
                result.append((hidden * mask[:, :, None]).sum(axis=1) / mask.sum(1, keepdims=True))
            else:
                result.append(hidden[:, 0])
        return normalized(np.concatenate(result))


class VectorIndex:
    def __init__(self, encoder, rows, *, ann=False, previous=None, restored=None, progress=None):
        self.encoder = encoder
        self.rows = rows
        self.graph = None
        if not rows:
            return
        # Only reuse text encoded by the very same model instance in this process.
        # The new matrix owns its memory so a deleted row cannot retain the old matrix.
        cached = (
            {r["raw"]: v for r, v in zip(rows, restored, strict=True)}
            if restored is not None
            else {}
        )
        if previous is not None and previous.encoder is encoder and previous.rows:
            cached = {r["raw"]: previous.matrix[i] for i, r in enumerate(previous.rows)}
        pending = list(dict.fromkeys(r["raw"] for r in rows if r["raw"] not in cached))
        step = 32 if progress else max(len(pending), 1)
        for start in range(0, len(pending), step):
            if progress:
                progress(f"Обработано фрагментов · {start} из {len(pending)}")
            batch = pending[start : start + step]
            cached.update(zip(batch, encoder.encode(batch), strict=True))
        self.matrix = np.stack([cached[r["raw"]] for r in rows])
        if ann:
            from usearch.index import Index

            self.graph = Index(
                ndim=self.matrix.shape[1],
                metric="cos",
                dtype="f32",
                connectivity=16,
                expansion_add=128,
                expansion_search=256,
            )
            self.graph.add(np.arange(len(rows), dtype=np.uint64), self.matrix, threads=1)

    def search(self, query, limit=100, minimum=-1.0, exhaustive=False):
        if not self.rows or limit <= 0:
            return []
        q = self.encoder.encode([query], query=True)[0]
        if self.graph is None or exhaustive:
            ids = np.arange(len(self.rows))
            scores = self.matrix @ q
        else:
            ids = self.graph.search(q, min(len(self.rows), max(limit * 2, 128))).keys.astype(int)
            scores = self.matrix[ids] @ q
        order = np.lexsort((ids, -scores))[:limit]
        return [(self.rows[ids[i]], float(scores[i])) for i in order if scores[i] >= minimum]


class Reranker(Model):
    def score(self, query, passages):
        pairs = [(query, passage) for passage in passages]
        return [float(score) for logits, _ in self._infer(pairs) for score in logits.reshape(-1)]
