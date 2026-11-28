"""Persistent student memory: records attempts and keeps topic-level learning state.

Memory holds learning *state* (mastery, scores, missed concepts, plan tasks) –
never another copy of the source documents – and is always scoped to one student.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence

from database.repositories import Repository
from orchestration.schemas import EvaluationOutput, LearningPlanInput, Question, SourceReference


class ProgressService:
    def __init__(self, repo: Repository):
        self.repo = repo

    def record_attempt(self, user_id: int, quiz_id: str, content_id: int, questions: Sequence[Question],
                       evaluations: Sequence[EvaluationOutput], answers: Dict[str, str]) -> int:
        topics = {q.question_id: q.topic for q in questions}
        attempt_id = self.repo.save_attempt(user_id, quiz_id, evaluations, answers, topics)
        for ev in evaluations:
            missed = [] if ev.correctness == "correct" else list(ev.missing_concepts)
            self.repo.update_topic_progress(user_id, topics.get(ev.question_id, "General"),
                                            ev.score / ev.max_score, missed, content_id)
        return attempt_id

    def snapshot(self, user_id: int) -> dict:
        """Everything the dashboard needs to show the student's learning memory."""
        stats = self.repo.get_topic_progress(user_id)
        attempts = self.repo.list_attempts(user_id)
        repeated: Dict[str, int] = {}
        for t in stats:
            for concept, n in t.missed_concepts.items():
                repeated[concept] = repeated.get(concept, 0) + n
        latest = self.repo.latest_plan(user_id)
        pending = [t for t in latest[1].tasks if t.status == "pending"] if latest else []
        return {
            "topic_stats": stats,
            "recent_scores": [a["percentage"] for a in attempts[-10:]],
            "attempts": attempts,
            "repeated_mistakes": dict(sorted(((c, n) for c, n in repeated.items() if n >= 2), key=lambda x: -x[1])),
            "pending_tasks": pending,
            "plan": latest[1] if latest else None,
            "plan_based_on_attempts": latest[0]["based_on_attempts"] if latest else 0,
        }

    @staticmethod
    def build_plan_input(user_id: int, performance: dict, minutes: Optional[int] = None,
                         objectives: Optional[List[str]] = None) -> LearningPlanInput:
        hints: Dict[str, List[SourceReference]] = {}
        for topic, refs in performance.get("topic_references", {}).items():
            hints[topic] = [SourceReference.model_validate(r) for r in refs[:3]]
        return LearningPlanInput(
            student_id=user_id, topic_stats=performance["topic_stats"],
            recent_scores=performance["recent_scores"], learning_objectives=objectives or [],
            available_minutes_per_day=minutes, source_hints=hints,
        )
