"""Embedding providers, selected by configuration.

* `OpenAIEmbedder`  – e.g. text-embedding-3-small (needs OPENAI_API_KEY).
* `LocalHashingEmbedder` – offline, free and deterministic: a hashed bag of
  stemmed words and word-pairs (scikit-learn HashingVectorizer). It needs no model
  download, which keeps the demo runnable anywhere.

All vectors are L2-normalised, so cosine similarity is a dot product.
"""
from __future__ import annotations

import re
from typing import List, Protocol, Sequence

import numpy as np
from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, HashingVectorizer

from config import Settings


class Embedder(Protocol):
    model_name: str
    tokens_used: int

    def embed(self, texts: Sequence[str]) -> np.ndarray: ...


def simple_stem(word: str) -> str:
    """Very small suffix stripper so 'photosynthetic', 'organisms', 'learning' match their roots."""
    for suffix in ("ational", "ization", "ations", "ation", "ingly", "ically", "ities", "ness", "ments",
                   "ment", "ings", "ing", "edly", "ies", "ied", "ed", "es", "ly", "ic", "al", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            return word[: -len(suffix)]
    return word


def tokenize(text: str) -> List[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return [simple_stem(w) for w in words if w not in ENGLISH_STOP_WORDS and len(w) > 1]


def _normalise(matrix: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return (matrix / norms).astype(np.float32)


class LocalHashingEmbedder:
    def __init__(self, dim: int = 1024):
        self.model_name = f"local-hashing-{dim}"
        self.tokens_used = 0
        self._vectorizer = HashingVectorizer(
            n_features=dim, tokenizer=tokenize, token_pattern=None, lowercase=False,
            ngram_range=(1, 2), alternate_sign=False, norm=None,
        )

    def embed(self, texts: Sequence[str]) -> np.ndarray:
        counts = self._vectorizer.transform(list(texts)).toarray()
        return _normalise(np.log1p(counts))  # sub-linear term frequency


class OpenAIEmbedder:
    def __init__(self, settings: Settings, batch_size: int = 64):
        from openai import OpenAI

        self.model_name = settings.embedding_model
        self.tokens_used = 0
        self._batch = batch_size
        self._client = OpenAI(
            api_key=settings.openai_api_key, base_url=settings.openai_base_url or None,
            timeout=settings.llm_timeout_seconds, max_retries=settings.llm_max_retries,
        )

    def embed(self, texts: Sequence[str]) -> np.ndarray:
        vectors = []
        for i in range(0, len(texts), self._batch):
            batch = [t[:30000] for t in texts[i : i + self._batch]]
            response = self._client.embeddings.create(model=self.model_name, input=batch)
            self.tokens_used += getattr(response.usage, "total_tokens", 0) or 0
            vectors.extend(item.embedding for item in response.data)
        return _normalise(np.array(vectors, dtype=np.float32))


class SentenceTransformerEmbedder:

    def __init__(
        self,
        model_name: str = "sentence-transformers/all-MiniLM-L12-v2",
        batch_size: int = 32
    ):
        from sentence_transformers import SentenceTransformer

        self.model_name = model_name
        self.tokens_used = 0
        self._batch = batch_size

        self._model = SentenceTransformer(
            model_name,
            device="cpu"
        )

    def embed(self, texts: Sequence[str]) -> np.ndarray:

        if not texts:
            return np.empty(
                (0, self._model.get_sentence_embedding_dimension()),
                dtype=np.float32
            )

        vectors = self._model.encode(
            list(texts),
            batch_size=self._batch,
            convert_to_numpy=True,
            normalize_embeddings=True,
            show_progress_bar=False
        )

        return vectors.astype(np.float32)

def get_embedder(settings: Settings) -> Embedder:

    provider = settings.resolved_embedding_provider()

    if provider == "openai":
        return OpenAIEmbedder(settings)

    if provider == "sentence_transformers":
        return SentenceTransformerEmbedder(
            model_name=settings.embedding_model
        )

    return LocalHashingEmbedder(
        settings.local_embedding_dim
    )
