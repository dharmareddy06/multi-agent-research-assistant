import asyncio
import os
import threading
from typing import Protocol

from app.core.config import Settings


class ModelError(Exception):
    """Message is safe to show to the user."""


class Embedder(Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]: ...

    async def rerank(self, query: str, texts: list[str]) -> list[float]: ...


class LocalEmbedder:
    """Runs both models on this computer. Text is never sent anywhere."""

    def __init__(self, settings: Settings):
        self._names = settings.embedding_model, settings.reranker_model
        self._models = None
        self._lock = threading.Lock()

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return await asyncio.to_thread(self._embed, texts) if texts else []

    async def rerank(self, query: str, texts: list[str]) -> list[float]:
        return await asyncio.to_thread(self._rerank, query, texts) if texts else []

    def _load(self):
        if self._models is None:
            os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
            try:
                # Slow to import, so only when first needed.
                from sentence_transformers import CrossEncoder, SentenceTransformer

                def load(local: bool):
                    return (
                        SentenceTransformer(self._names[0], device="cpu", local_files_only=local),
                        CrossEncoder(self._names[1], device="cpu", local_files_only=local),
                    )

                try:
                    self._models = load(True)
                except OSError:
                    self._models = load(False)  # first use: download
            except (OSError, RuntimeError, ValueError, ImportError) as exc:
                raise ModelError(
                    "The retrieval models could not be loaded. The first use needs internet access."
                ) from exc
        return self._models

    def _embed(self, texts: list[str]) -> list[list[float]]:
        with self._lock:
            model = self._load()[0]
            return model.encode(
                texts, batch_size=32, normalize_embeddings=True, show_progress_bar=False
            ).tolist()

    def _rerank(self, query: str, texts: list[str]) -> list[float]:
        with self._lock:
            model = self._load()[1]
            return model.predict([(query, t) for t in texts], show_progress_bar=False).tolist()
