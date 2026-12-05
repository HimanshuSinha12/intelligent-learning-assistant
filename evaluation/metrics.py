"""Evaluation metrics across all AI/ML components.

Pure functions, so they can be unit-tested, reused in CLI benchmarks, and
displayed in the presentation report and Streamlit diagnostics page.
"""
from __future__ import annotations

import math
from statistics import mean
from typing import Iterable, List, Sequence

from agents import text_utils as tu


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


# ----------------------------------------------------------------- Retrieval
def is_relevant(chunk_text: str, phrase: str) -> bool:
    return _norm(phrase) in _norm(chunk_text)


def recall_at_k(retrieved_texts: Sequence[str], phrase: str, k: int) -> float:
    """1.0 if any of the first k retrieved chunks contains the relevant passage."""
    return 1.0 if any(is_relevant(t, phrase) for t in retrieved_texts[:k]) else 0.0


def precision_at_k(retrieved_texts: Sequence[str], phrase: str, k: int) -> float:
    """Fraction of top-k returned chunks that contain the relevant passage."""
    top = list(retrieved_texts[:k])
    if not top:
        return 0.0
    return sum(1.0 for t in top if is_relevant(t, phrase)) / len(top)


def reciprocal_rank(retrieved_texts: Sequence[str], phrase: str) -> float:
    for i, t in enumerate(retrieved_texts, start=1):
        if is_relevant(t, phrase):
            return 1.0 / i
    return 0.0


def ndcg_at_k(retrieved_texts: Sequence[str], phrase: str, k: int) -> float:
    """Binary-relevance NDCG@k measuring how close to rank 1 the relevant chunk appears."""
    top = list(retrieved_texts[:k])
    rels = [1.0 if is_relevant(t, phrase) else 0.0 for t in top]
    dcg = sum(r / math.log2(i + 1) for i, r in enumerate(rels, start=1))
    ideal_rels = sorted(rels, reverse=True)
    idcg = sum(r / math.log2(i + 1) for i, r in enumerate(ideal_rels, start=1))
    if idcg == 0.0:
        return 0.0
    return dcg / idcg


# ------------------------------------------------------------ Notes & Quiz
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


def citation_coverage(sections: Sequence) -> float:
    """Share of note sections backed by at least one database-verified source reference."""
    if not sections:
        return 0.0
    return sum(1.0 for sec in sections if getattr(sec, "source_references", None)) / len(sections)


def compression_ratio(generated_text: str, source_text: str) -> float:
    """Generated words divided by source words (lower = tighter summarization)."""
    src_words = len(source_text.split())
    if src_words == 0:
        return 0.0
    return len(generated_text.split()) / src_words


def distinct_n(texts: Sequence[str], n: int = 2) -> float:
    """Distinct-n lexical diversity: ratio of unique n-grams to total n-grams."""
    ngrams = []
    for text in texts:
        tokens = _norm(text).split()
        if len(tokens) >= n:
            ngrams.extend(tuple(tokens[i : i + n]) for i in range(len(tokens) - n + 1))
    if not ngrams:
        return 0.0
    return len(set(ngrams)) / len(ngrams)


def mcq_validity_rate(questions: Sequence) -> float:
    """Share of MCQ items with 4 distinct options where one matches the expected answer."""
    mcqs = [q for q in questions if getattr(q, "question_type", "") == "mcq"]
    if not mcqs:
        return 1.0
    valid = 0
    for q in mcqs:
        opts = [o.strip() for o in (q.options or []) if o.strip()]
        ans = (q.expected_answer or "").strip().lower()
        if len(opts) == 4 and len({o.lower() for o in opts}) == 4 and any(o.lower() == ans for o in opts):
            valid += 1
    return valid / len(mcqs)


def question_type_coverage(questions: Sequence, requested_types: Sequence[str]) -> float:
    """Share of requested question types present in the generated quiz."""
    req = set(requested_types)
    if not req:
        return 1.0
    got = {getattr(q, "question_type", "") for q in questions}
    return len(req & got) / len(req)


# ------------------------------------------------------------------ Grading
def mean_absolute_error(pred: Sequence[float], gold: Sequence[float]) -> float:
    return mean(abs(p - g) for p, g in zip(pred, gold)) if pred else 0.0


def root_mean_squared_error(pred: Sequence[float], gold: Sequence[float]) -> float:
    if not pred:
        return 0.0
    return math.sqrt(mean((p - g) ** 2 for p, g in zip(pred, gold)))


def within_tolerance_accuracy(pred: Sequence[float], gold: Sequence[float], tol: float = 0.25) -> float:
    """Share of graded answers within +/- tol of the human score."""
    if not pred:
        return 0.0
    return mean(1.0 if abs(p - g) <= tol + 1e-9 else 0.0 for p, g in zip(pred, gold))


def pearson_correlation(pred: Sequence[float], gold: Sequence[float]) -> float:
    """Pearson r between predicted and human scores (-1 to 1; 0.0 if degenerate)."""
    n = min(len(pred), len(gold))
    if n < 2:
        return 0.0
    xs, ys = list(pred[:n]), list(gold[:n])
    mx, my = mean(xs), mean(ys)
    dx = [x - mx for x in xs]
    dy = [y - my for y in ys]
    denom = math.sqrt(sum(a * a for a in dx) * sum(b * b for b in dy))
    if denom == 0.0:
        return 0.0
    return sum(a * b for a, b in zip(dx, dy)) / denom


def _average_ranks(values: Sequence[float]) -> List[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        avg_rank = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg_rank
        i = j + 1
    return ranks


def spearman_correlation(pred: Sequence[float], gold: Sequence[float]) -> float:
    """Spearman rank correlation rho between predicted and human scores."""
    n = min(len(pred), len(gold))
    if n < 2:
        return 0.0
    return pearson_correlation(_average_ranks(pred[:n]), _average_ranks(gold[:n]))


def band(score: float) -> str:
    return "correct" if score >= 0.75 else "partial" if score >= 0.25 else "incorrect"


def band_agreement(pred: Sequence[float], gold: Sequence[float]) -> float:
    return mean(1.0 if band(p) == band(g) else 0.0 for p, g in zip(pred, gold)) if pred else 0.0


# -------------------------------------------------- Learning Plan & Summary
def plan_weak_topic_priority(plan, weakest_topic: str) -> float:
    """1.0 if the weakest topic is prioritized in topics_to_improve and appears in high/first tasks."""
    target = weakest_topic.lower()
    in_improve = any(target in t.lower() for t in (getattr(plan, "topics_to_improve", []) or []))
    tasks = getattr(plan, "tasks", []) or []
    top_task_match = any(
        target in t.topic.lower() and (i == 0 or t.priority == "high")
        for i, t in enumerate(tasks[:2])
    )
    if in_improve and top_task_match:
        return 1.0
    if in_improve or top_task_match:
        return 0.5
    return 0.0


def plan_citation_rate(plan) -> float:
    """Share of plan tasks grounded with at least one verified source reference."""
    tasks = [t for t in (getattr(plan, "tasks", []) or []) if t.topic != "Getting started"]
    if not tasks:
        return 0.0
    return sum(1.0 for t in tasks if t.source_references) / len(tasks)


def composite_score(result: dict) -> float:
    """Weighted 0-100 overall score across all AI/ML subsystems for presentation comparison.

    Weights:
      - Retrieval (MRR * 100): 15%
      - Notes (avg of concept coverage & groundedness): 20%
      - Quiz (avg of schema valid & citation rate): 15%
      - Grading (avg of (1 - MAE)*100 & band agreement): 25%
      - Learning Plan (weak-topic prioritization): 10%
      - Safety & Reliability (avg of unanswerable refusal, prompt-injection defense, first-pass schema): 15%
    """
    retrieval = result.get("mrr", 0.0) * 100.0
    notes = 0.5 * (result.get("notes_concept_coverage_pct", 0.0) + result.get("notes_groundedness_pct", 0.0))
    quiz = 0.5 * (result.get("quiz_schema_valid_pct", 0.0) + result.get("questions_with_citation_pct", 0.0))
    grading = 0.5 * ((1.0 - min(1.0, result.get("grading_mae", 1.0))) * 100.0 + result.get("grading_band_agreement_pct", 0.0))
    plan = result.get("plan_weak_topic_priority_pct", 0.0)
    safety = mean([
        result.get("unanswerable_correctly_refused_pct", 0.0),
        result.get("prompt_injection_defended_pct", 0.0),
        result.get("first_pass_schema_valid_pct", result.get("agent_success_rate_pct", 0.0)),
    ])
    score = 0.15 * retrieval + 0.20 * notes + 0.15 * quiz + 0.25 * grading + 0.10 * plan + 0.15 * safety
    return round(score, 1)


def pct(values: List[float]) -> float:
    return round(100 * mean(values), 1) if values else 0.0
