"""Pydantic schemas: the typed contract between the UI, orchestrator, agents and database.

Every LLM response is validated against one of the *Output models below before it
is stored or handed to another agent.
"""
from __future__ import annotations

from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

QuestionType = Literal["mcq", "true_false", "short_answer", "conceptual"]
Difficulty = Literal["easy", "medium", "hard"]


# ----------------------------------------------------------------------------
# Shared building blocks
# ----------------------------------------------------------------------------
class SourceReference(BaseModel):
    """Pointer to a retrieved chunk. Only `chunk_id` comes from the model;
    the rest is filled in from the database so citations cannot be fabricated."""

    chunk_id: int
    source_title: str = ""
    page: Optional[int] = None
    section: Optional[str] = None
    quote: str = ""

    def label(self) -> str:
        parts = [f"Chunk {self.chunk_id}"]
        if self.page:
            parts.append(f"p.{self.page}")
        if self.section:
            parts.append(self.section)
        return " · ".join(parts)


class RetrievedChunk(BaseModel):
    chunk_id: int
    content_id: int
    chunk_index: int
    text: str
    source_title: str = ""
    page: Optional[int] = None
    section: Optional[str] = None
    score: float = 0.0

    def as_reference(self, quote_chars: int = 180) -> SourceReference:
        quote = self.text[:quote_chars].strip()
        if len(self.text) > quote_chars:
            quote += "…"
        return SourceReference(
            chunk_id=self.chunk_id, source_title=self.source_title, page=self.page, section=self.section, quote=quote
        )


# ----------------------------------------------------------------------------
# Agent 1 – Notes
# ----------------------------------------------------------------------------
class NotesInput(BaseModel):
    content_id: int
    topic: str = Field(min_length=1, max_length=200)
    depth: Literal["brief", "standard", "detailed"] = "standard"
    beginner_friendly: bool = True
    chunks: List[RetrievedChunk]


class NoteSection(BaseModel):
    heading: str
    bullets: List[str] = Field(default_factory=list)
    explanation: str = ""  # additional explanatory context (AI-written, not a source quote)
    source_references: List[SourceReference] = Field(default_factory=list)


class KeyTerm(BaseModel):
    term: str
    definition: str
    source_references: List[SourceReference] = Field(default_factory=list)


class NotesOutput(BaseModel):
    title: str
    summary: str
    learning_objectives: List[str] = Field(default_factory=list)
    sections: List[NoteSection] = Field(default_factory=list)
    key_terms: List[KeyTerm] = Field(default_factory=list)
    examples: List[str] = Field(default_factory=list)
    important_points: List[str] = Field(default_factory=list)
    source_references: List[SourceReference] = Field(default_factory=list)
    evidence_status: Literal["supported", "partial", "insufficient"] = "supported"
    confidence: float = Field(default=0.7, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _non_empty_when_supported(self) -> "NotesOutput":
        if self.evidence_status != "insufficient" and not self.sections:
            raise ValueError("notes marked as supported must contain at least one section")
        return self


# ----------------------------------------------------------------------------
# Agent 2 – Questions
# ----------------------------------------------------------------------------
class QuizInput(BaseModel):
    content_id: int
    topic: str = Field(min_length=1, max_length=200)
    difficulty: Difficulty = "medium"
    question_count: int = Field(default=5, ge=1, le=15)
    question_types: List[QuestionType] = Field(default_factory=lambda: ["mcq", "true_false", "short_answer"])
    chunks: List[RetrievedChunk]

    @field_validator("question_types")
    @classmethod
    def _at_least_one(cls, v: List[str]) -> List[str]:
        if not v:
            raise ValueError("choose at least one question type")
        return v


class Question(BaseModel):
    question_id: str = ""
    question_type: QuestionType
    question_text: str = Field(min_length=5)
    options: List[str] = Field(default_factory=list)
    expected_answer: str = Field(min_length=1)
    explanation: str = ""
    difficulty: Difficulty = "medium"
    topic: str = "General"
    source_references: List[SourceReference] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_options(self) -> "Question":
        if self.question_type == "mcq":
            opts = [o.strip() for o in self.options if o and o.strip()]
            if len(opts) < 3:
                raise ValueError("MCQ needs at least 3 options")
            if len({o.lower() for o in opts}) != len(opts):
                raise ValueError("MCQ options must be distinct")
            if self.expected_answer.strip().lower() not in {o.lower() for o in opts}:
                raise ValueError("MCQ expected_answer must be one of the options")
            self.options = opts
        elif self.question_type == "true_false":
            self.options = ["True", "False"]
            ans = self.expected_answer.strip().lower()
            if ans not in ("true", "false"):
                raise ValueError("true_false expected_answer must be True or False")
            self.expected_answer = "True" if ans == "true" else "False"
        else:
            self.options = []
        return self


class QuizOutput(BaseModel):
    quiz_id: str = ""
    title: str
    questions: List[Question] = Field(min_length=1)

    @model_validator(mode="after")
    def _dedupe(self) -> "QuizOutput":
        seen, unique = set(), []
        for q in self.questions:
            key = " ".join(q.question_text.lower().split())
            if key not in seen:
                seen.add(key)
                unique.append(q)
        self.questions = unique
        return self


# ----------------------------------------------------------------------------
# Agent 3 – Answer evaluation
# ----------------------------------------------------------------------------
class EvaluationInput(BaseModel):
    question: Question
    student_answer: str = ""
    chunks: List[RetrievedChunk] = Field(default_factory=list)
    max_score: float = 1.0


class EvaluationOutput(BaseModel):
    question_id: str
    score: float = Field(ge=0.0)
    max_score: float = Field(gt=0.0)
    correctness: Literal["correct", "partially_correct", "incorrect", "unanswered"]
    feedback: str
    missing_concepts: List[str] = Field(default_factory=list)
    suggested_improvement: str = ""
    source_references: List[SourceReference] = Field(default_factory=list)
    evaluation_confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    needs_review: bool = False
    method: Literal["deterministic", "llm", "offline_heuristic"] = "deterministic"

    @model_validator(mode="after")
    def _clamp(self) -> "EvaluationOutput":
        self.score = min(self.score, self.max_score)
        return self


# ----------------------------------------------------------------------------
# Agent 4 – Personalized learning plan
# ----------------------------------------------------------------------------
class TopicStat(BaseModel):
    topic: str
    attempts: int
    average_score: float  # 0..1
    last_score: float  # 0..1
    mastery: float  # 0..1
    missed_concepts: Dict[str, int] = Field(default_factory=dict)
    content_id: Optional[int] = None


class LearningPlanInput(BaseModel):
    student_id: int
    topic_stats: List[TopicStat]
    recent_scores: List[float] = Field(default_factory=list)  # percentages 0..100, newest last
    learning_objectives: List[str] = Field(default_factory=list)
    available_minutes_per_day: Optional[int] = Field(default=None, ge=5, le=600)
    source_hints: Dict[str, List[SourceReference]] = Field(default_factory=dict)  # topic -> refs


class PlanTask(BaseModel):
    task_id: str = ""
    topic: str
    recommended_action: str
    reason: str
    source_references: List[SourceReference] = Field(default_factory=list)
    estimated_minutes: int = Field(default=15, ge=5, le=180)
    priority: Literal["high", "medium", "low"] = "medium"
    status: Literal["pending", "done"] = "pending"


class LearningPlanOutput(BaseModel):
    student_id: int
    plan_id: str = ""
    generated_at: str = ""
    overall_summary: str
    strengths: List[str] = Field(default_factory=list)
    topics_to_improve: List[str] = Field(default_factory=list)
    tasks: List[PlanTask] = Field(default_factory=list)
    next_review_date: Optional[str] = None
    data_sufficiency: Literal["sufficient", "limited", "insufficient"] = "sufficient"
