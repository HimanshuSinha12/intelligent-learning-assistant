"""Evaluation metrics. Pure functions, so they can be unit-tested and reused."""
from __future__ import annotations

from statistics import mean
from typing import Iterable, List, Sequence

from agents import text_utils as tu


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def is_relevant(chunk_text: str, phrase: str) -> bool:
    return _norm(phrase) in _norm(chunk_text)


def recall_at_k(retrieved_texts: Sequence[str], phrase: str, k: int) -> float:
    """1.0 if any of the first k retrieved chunks contains the relevant passage."""
    return 1.0 if any(is_relevant(t, phrase) for t in retrieved_texts[:k]) else 0.0


def reciprocal_rank(retrieved_texts: Sequence[str], phrase: str) -> float:
    for i, t in enumerate(retrieved_texts, start=1):
        if is_relevant(t, phrase):
            return 1.0 / i
    return 0.0


def concept_coverage(notes_text: str, concepts: Iterable[str]) -> float:
    concepts = list(concepts)
    if not concepts:
        return 0.0
    stems_in_notes = tu.stems(notes_text)
    hit = sum(1 for c in concepts if tu.stems(c) and tu.stems(c) <= stems_in_notes)
    return hit / len(concepts)


def groundedness(statements: Sequence[str], source_text: str, threshold: float = 0.6) -> float:
    """Share of generated statements whose content words mostly appear in the source."""
    if not statements:
        return 0.0
    source = tu.stems(source_text)
    ok = 0
    for s in statements:
        st = tu.stems(s)
        if st and len(st & source) / len(st) >= threshold:
            ok += 1
    return ok / len(statements)


def mean_absolute_error(pred: Sequence[float], gold: Sequence[float]) -> float:
    return mean(abs(p - g) for p, g in zip(pred, gold)) if pred else 0.0


def band(score: float) -> str:
    return "correct" if score >= 0.75 else "partial" if score >= 0.25 else "incorrect"


def band_agreement(pred: Sequence[float], gold: Sequence[float]) -> float:
    return mean(1.0 if band(p) == band(g) else 0.0 for p, g in zip(pred, gold)) if pred else 0.0


def pct(values: List[float]) -> float:
    return round(100 * mean(values), 1) if values else 0.0
