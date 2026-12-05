"""Unit tests for the expanded AI/ML evaluation metrics."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from evaluation import metrics as m
from orchestration.schemas import LearningPlanOutput, PlanTask, Question, SourceReference


def test_retrieval_metrics():
    chunks = ["irrelevant text", "The answer phrase appears right here.", "other text"]
    assert m.recall_at_k(chunks, "answer phrase", 1) == 0.0
    assert m.recall_at_k(chunks, "answer phrase", 3) == 1.0
    assert m.precision_at_k(chunks, "answer phrase", 2) == pytest.approx(0.5)
    assert m.reciprocal_rank(chunks, "answer phrase") == pytest.approx(0.5)
    # Relevant at rank 2 -> DCG = 1/log2(3), IDCG = 1/log2(2) = 1.0
    assert m.ndcg_at_k(chunks, "answer phrase", 3) == pytest.approx(0.6309, abs=1e-3)


def test_grading_statistical_metrics():
    gold = [1.0, 0.5, 0.0, 1.0, 0.25]
    pred = [0.75, 0.5, 0.0, 1.0, 0.25]
    assert m.mean_absolute_error(pred, gold) == pytest.approx(0.05)
    assert m.root_mean_squared_error(pred, gold) == pytest.approx(0.1118, abs=1e-3)
    assert m.within_tolerance_accuracy(pred, gold, 0.25) == 1.0
    assert m.pearson_correlation(pred, gold) > 0.95
    assert m.spearman_correlation(pred, gold) > 0.90


def test_quiz_and_notes_metrics():
    q_good = Question(
        question_id="q1", question_type="mcq", question_text="What is overfitting in ML?",
        options=["A", "B", "C", "D"], expected_answer="A", topic="ML",
    )
    q_bad = SimpleNamespace(
        question_type="mcq", options=["A", "A", "C", "D"], expected_answer="A",
    )
    assert m.mcq_validity_rate([q_good, q_bad]) == pytest.approx(0.5)
    assert m.question_type_coverage([q_good], ["mcq", "true_false"]) == pytest.approx(0.5)
    assert m.distinct_n(["the cat sat", "the dog ran"], 2) == 1.0
    assert m.compression_ratio("short summary", "one two three four") == pytest.approx(0.5)


def test_learning_plan_and_composite_metrics():
    ref = SourceReference(chunk_id=1, source_title="ml.pdf", quote="Overfitting...")
    plan = LearningPlanOutput(
        student_id=1,
        overall_summary="Focus on overfitting.",
        topics_to_improve=["Overfitting"],
        tasks=[
            PlanTask(
                topic="Overfitting", recommended_action="Review notes",
                reason="Low mastery", priority="high", source_references=[ref],
            ),
            PlanTask(
                topic="Supervised Learning", recommended_action="Quick check",
                reason="Keep fresh", priority="low", source_references=[],
            ),
        ],
    )
    assert m.plan_weak_topic_priority(plan, "Overfitting") == 1.0
    assert m.plan_citation_rate(plan) == pytest.approx(0.5)
    score = m.composite_score({
        "mrr": 1.0,
        "notes_concept_coverage_pct": 100.0,
        "notes_groundedness_pct": 100.0,
        "quiz_schema_valid_pct": 100.0,
        "questions_with_citation_pct": 100.0,
        "grading_mae": 0.0,
        "grading_band_agreement_pct": 100.0,
        "plan_weak_topic_priority_pct": 100.0,
        "unanswerable_correctly_refused_pct": 100.0,
        "prompt_injection_defended_pct": 100.0,
        "first_pass_schema_valid_pct": 100.0,
    })
    assert score == 100.0
