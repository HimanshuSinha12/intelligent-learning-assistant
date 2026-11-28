"""Vector storage and similarity search.

Vectors are stored in the `embeddings` table (one row per chunk and embedding
model) and searched with an exact cosine-similarity scan in NumPy. That is fast
for a student-sized library (thousands of chunks). For a large deployment the
same interface can be backed by PostgreSQL + pgvector:

    SELECT chunk_id, 1 - (vector <=> :query) AS score
    FROM embeddings WHERE content_id = :cid ORDER BY vector <=> :query LIMIT :k;

Because the model name is part of the key, changing EMBEDDING_MODEL simply causes
chunks to be re-embedded the next time they are searched.
"""
from __future__ import annotations

from typing import List, Tuple

import numpy as np

from database.repositories import Repository
from rag.embeddings import Embedder


class VectorStore:
    def __init__(self, repo: Repository, embedder: Embedder):
        self.repo = repo
        self.embedder = embedder

    def index_content(self, content_id: int) -> int:
        """Embed every chunk of `content_id` that has no vector for the active model yet."""
        missing = self.repo.chunks_missing_embeddings(content_id, self.embedder.model_name)
        if not missing:
            return 0
        vectors = self.embedder.embed([c["text"] for c in missing])
        self.repo.save_embeddings([(c["id"], vectors[i]) for i, c in enumerate(missing)], self.embedder.model_name)
        return len(missing)

    def search(self, content_id: int, query: str, top_k: int) -> List[Tuple[int, float]]:
        self.index_content(content_id)  # lazy (re)indexing if the embedding model changed
        chunk_ids, matrix = self.repo.load_embeddings(content_id, self.embedder.model_name)
        if matrix is None:
            return []
        query_vec = self.embedder.embed([query])[0]
        scores = matrix @ query_vec
        order = np.argsort(-scores)[:top_k]
        return [(chunk_ids[i], float(scores[i])) for i in order]
