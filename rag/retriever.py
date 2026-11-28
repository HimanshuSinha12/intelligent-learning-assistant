"""Retriever: ownership check → similarity search → de-duplication → context budget."""
from __future__ import annotations

from typing import List, Optional

from config import Settings
from database.repositories import Repository
from orchestration.schemas import RetrievedChunk
from rag.vector_store import VectorStore


class Retriever:
    def __init__(self, repo: Repository, store: VectorStore, settings: Settings):
        self.repo = repo
        self.store = store
        self.settings = settings

    def retrieve(self, user_id: int, content_id: int, query: str, top_k: Optional[int] = None) -> List[RetrievedChunk]:
        self.repo.get_content(user_id, content_id)  # raises AccessDenied for other students' content
        top_k = top_k or self.settings.top_k
        hits = [(cid, s) for cid, s in self.store.search(content_id, query, top_k) if s >= self.settings.min_similarity]
        rows = self.repo.get_chunks_by_ids([cid for cid, _ in hits])

        results, seen, budget = [], set(), self.settings.max_context_chars
        for cid, score in hits:
            row = rows.get(cid)
            if row is None or row["chunk_hash"] in seen:
                continue
            if budget - len(row["text"]) < 0 and results:
                break  # keep the prompt within the context budget
            seen.add(row["chunk_hash"])
            budget -= len(row["text"])
            results.append(self._to_chunk(row, score))
        return results

    def all_chunks(self, user_id: int, content_id: int) -> List[RetrievedChunk]:
        self.repo.get_content(user_id, content_id)
        return [self._to_chunk(r, 1.0) for r in self.repo.get_chunks(content_id)]

    @staticmethod
    def _to_chunk(row: dict, score: float) -> RetrievedChunk:
        return RetrievedChunk(
            chunk_id=row["id"], content_id=row["content_id"], chunk_index=row["chunk_index"], text=row["text"],
            source_title=row.get("source_title", ""), page=row.get("page_start"), section=row.get("section"),
            score=round(score, 4),
        )
