"""Text embeddings, 384 dims.

Backends (Settings.embedding_backend):
- `fastembed`: local ONNX `BAAI/bge-small-en-v1.5`. Imported lazily, so tests
  and anything using `hash` never load fastembed or download the model.
- `hash`: deterministic bag-of-words feature hashing, for fast tests. Texts
  sharing words are closer; it is not semantic.
"""

from __future__ import annotations

import hashlib
import math
import re
from functools import lru_cache
from typing import Any

EMBEDDING_DIM = 384
FASTEMBED_MODEL = "BAAI/bge-small-en-v1.5"

_TOKEN = re.compile(r"\w+", re.UNICODE)


def embed(texts: list[str], backend: str | None = None) -> list[list[float]]:
    """Embed each text into a 384-dim, L2-normalised vector."""
    if not texts:
        return []
    if backend is None:
        from aiadaptiv.config import get_settings

        backend = get_settings().embedding_backend
    if backend == "hash":
        return [hash_embed(t) for t in texts]
    if backend == "fastembed":
        return [[float(x) for x in vec] for vec in _fastembed_model().embed(list(texts))]
    raise ValueError(f"unknown embedding backend {backend!r}")


def embed_query(text: str, backend: str | None = None) -> list[float]:
    return embed([text], backend=backend)[0]


def hash_embed(text: str) -> list[float]:
    vec = [0.0] * EMBEDDING_DIM
    for token in _TOKEN.findall(text.lower()):
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
        index = int.from_bytes(digest[:4], "big") % EMBEDDING_DIM
        sign = 1.0 if digest[4] & 1 else -1.0
        vec[index] += sign
    norm = math.sqrt(sum(x * x for x in vec))
    if norm == 0.0:
        # Empty text: a fixed unit vector (a zero vector has no cosine distance).
        vec[0] = 1.0
        return vec
    return [x / norm for x in vec]


@lru_cache(maxsize=1)
def _fastembed_model() -> Any:
    from fastembed import TextEmbedding  # lazy: heavy import, downloads the model

    from aiadaptiv.config import get_settings

    return TextEmbedding(model_name=FASTEMBED_MODEL, cache_dir=get_settings().fastembed_cache_dir)
