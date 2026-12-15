"""Optional page-level BGE baseline. Keep embeddings local and reuse only exact input matches."""

from __future__ import annotations

import hashlib
import tempfile
import time
from pathlib import Path

MODEL = "BAAI/bge-small-en-v1.5"


class DensePages:
    def __init__(self, documents, cache_dir: Path):
        import numpy as np
        from fastembed import TextEmbedding

        self.embedder = TextEmbedding(MODEL, threads=4)
        self.refs = []
        vectors = []
        cache_dir.mkdir(exist_ok=True, parents=True)
        started = time.monotonic()
        for key, doc in documents.items():
            digest = hashlib.sha256(MODEL.encode())
            for p, text in enumerate(doc.pages, 1):
                self.refs.append((key, p))
                digest.update(b"\0" + text.encode())
            path = cache_dir / f"{digest.hexdigest()}.npy"
            if not path.exists():
                values = np.stack(list(self.embedder.embed(doc.pages, batch_size=12)))
                with tempfile.NamedTemporaryFile(dir=cache_dir, delete=False) as tmp:
                    np.save(tmp, values, allow_pickle=False)
                Path(tmp.name).replace(path)
            matrix = np.load(path, allow_pickle=False)
            if matrix.ndim != 2 or len(matrix) != len(doc.pages):
                raise ValueError(f"Invalid embedding cache for {key}")
            vectors.append(matrix)
            print(f"{len(self.refs)} pages · {time.monotonic() - started:.1f}s", flush=True)
        self.matrix = np.vstack(vectors)
        self.matrix /= np.maximum(np.linalg.norm(self.matrix, axis=1, keepdims=True), 1e-12)

    def search(self, query: str, top_k: int = 5) -> list[dict]:
        import numpy as np

        vec = next(iter(self.embedder.query_embed(query)))
        order = np.argsort(-(self.matrix @ vec), kind="stable")[:top_k]
        return [{"document": self.refs[n][0], "page": self.refs[n][1]} for n in order]
