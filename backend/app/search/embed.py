"""Text embeddings with fastembed (ONNX on CPU, no GPU, no API cost). 384 dimensions."""
from __future__ import annotations

import threading

from ..config import get_settings

_model = None
_lock = threading.Lock()
BATCH = 64


def _get_model():
    global _model
    with _lock:
        if _model is None:
            from fastembed import TextEmbedding
            _model = TextEmbedding(model_name=get_settings().embed_model)
    return _model


def embed_texts(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    return [v.tolist() for v in _get_model().embed(texts, batch_size=BATCH)]
