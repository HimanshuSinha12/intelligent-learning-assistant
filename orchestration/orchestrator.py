"""Workflow orchestrator: the single entry point used by the UI, scripts, tests and evaluation.

    ingest ─► chunk ─► embed/index ─► retrieve ─► Notes Agent ─► Question Agent
          ─► student answers ─► Evaluation Agent ─► memory update ─► Learning Plan Agent

Agents never call each other. The orchestrator decides what runs next, moves the
bounded `WorkflowState`, gives each step an allowlisted `ToolSession`, and caches
generated notes and quizzes in the database.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional
import mlflow
from evaluation.online_judge import submit_online_judge
from agents.evaluation_agent import EvaluationAgent
from agents.learning_plan_agent import LearningPlanAgent
from agents.notes_agent import NotesAgent
from agents.question_agent import InsufficientEvidence, QuestionAgent
from config import Settings, get_settings
from database.connection import Database
from database.repositories import Repository
from ingestion.educational_filter import check_educational_content
from ingestion.models import NonEducationalContentError
from ingestion.service import IngestionService, PreparedDocument
from llm.provider import LLMProvider, get_llm
from memory.progress_service import ProgressService
from orchestration.schemas import (
    EvaluationInput,
    EvaluationOutput,
    LearningPlanOutput,
    NotesInput,
    NotesOutput,
    QuizInput,
    QuizOutput,
    RetrievedChunk,
)
from orchestration.workflow_state import Stage, WorkflowState
from rag.chunker import chunk_segments
from rag.embeddings import get_embedder
from rag.retriever import Retriever
from rag.vector_store import VectorStore
from tools.registry import ToolRegistry

_DEFAULT = object()  # "build the provider from settings"


@dataclass
class IngestResult:
    content_id: int
    duplicate: bool
    chunk_count: int
    warnings: List[str] = field(default_factory=list)


@dataclass
class NotesResult:
    note_id: int
    notes: NotesOutput
    cached: bool
    chunks: List[RetrievedChunk]


@dataclass
class QuizResult:
    quiz_id: str
    quiz: QuizOutput
    cached: bool


@dataclass
class SubmitResult:
    attempt_id: int
    evaluations: List[EvaluationOutput]
    score: float
    max_score: float

    @property
    def percentage(self) -> float:
        return round(100 * self.score / self.max_score, 1) if self.max_score else 0.0


class Orchestrator:
    def __init__(self, settings: Optional[Settings] = None, db: Optional[Database] = None,
                 llm: object = _DEFAULT, eval_llm: object = _DEFAULT, embedder: object = _DEFAULT):
        self.settings = settings or get_settings()
        self.db = db or Database(self.settings.database_path)
        self.repo = Repository(self.db)
        self.embedder = get_embedder(self.settings) if embedder is _DEFAULT else embedder
        self.store = VectorStore(self.repo, self.embedder)  # type: ignore[arg-type]
        self.retriever = Retriever(self.repo, self.store, self.settings)
        self.tools = ToolRegistry(self.repo, self.retriever, self.settings)
        self.ingestion = IngestionService(self.settings)
        self.progress = ProgressService(self.repo)

        gen: Optional[LLMProvider] = get_llm(self.settings, "generation") if llm is _DEFAULT else llm  # type: ignore
        ev: Optional[LLMProvider] = get_llm(self.settings, "evaluation") if eval_llm is _DEFAULT else eval_llm  # type: ignore
        self._gen_llm = gen
        self.notes_agent = NotesAgent(self.repo, self.settings, gen)
        self.question_agent = QuestionAgent(self.repo, self.settings, gen)
        self.evaluation_agent = EvaluationAgent(self.repo, self.settings, ev)
        self.plan_agent = LearningPlanAgent(self.repo, self.settings, gen)

    # ================================================================ ingestion
    @mlflow.trace(name="material_ingestion", span_type="CHAIN")
    def ingest(self, user_id: int, prepared: PreparedDocument, state: Optional[WorkflowState] = None) -> IngestResult:
        state = state or WorkflowState(self.repo, user_id)
        existing = self.repo.find_content_by_hash(user_id, prepared.content_hash)
        if existing:
            self.repo.log_run(task_id=state.task_id, kind="transition", agent_name="duplicate_check",
                              user_id=user_id, status="cache_hit", cache_hit=1,
                              reason=f"identical content already stored as #{existing['id']}")
            chunks = len(self.repo.get_chunks(existing["id"]))
            state.stage = Stage.INDEXED
            return IngestResult(existing["id"], True, chunks, prepared.warnings)

        doc = prepared.document
        try:
            check_educational_content(
                doc, llm=self._gen_llm, settings=self.settings, repo=self.repo, user_id=user_id, task_id=state.task_id
            )
        except NonEducationalContentError as exc:
            state.fail(f"rejected non-educational content ({exc.category})", exc)
            raise

        content_id = self.repo.add_content(
            user_id, doc.source_type, doc.title, prepared.content_hash, doc.full_text, url=doc.url,
            upload_name=doc.upload_name, page_count=doc.page_count, metadata=doc.metadata,
        )
        chunks = chunks = chunk_segments(doc.segments, self.settings.chunk_size_tokens, self.settings.chunk_overlap_tokens, source_type=doc.source_type)
        self.repo.add_chunks(content_id, chunks)
        state.advance(Stage.INGESTED, f"stored {doc.source_type} '{doc.title}' as #{content_id} ({len(chunks)} chunks)")
        try:
            indexed = self.store.index_content(content_id)
        except Exception as exc:  # content is kept; indexing is retried lazily on the next search
            state.fail("embedding failed", exc)
            raise
        state.advance(Stage.INDEXED, f"embedded {indexed} chunks with {self.embedder.model_name}")  # type: ignore
        return IngestResult(content_id, False, len(chunks), prepared.warnings)

    # ================================================================ retrieval
    @mlflow.trace(name="evidence_retrieval", span_type="CHAIN")
    def _evidence(self, user_id: int, content_id: int, topic: str, top_k: int, task_id: str,
                  purpose: str) -> List[RetrievedChunk]:
        """Topic → semantic search (tool call); no topic → whole document within the context budget."""
        if topic.strip():
            session = self.tools.session(user_id, task_id)
            return session.call("search_content_chunks", reason=f"{purpose}: evidence for '{topic}'",
                                content_id=content_id, query=topic, top_k=min(top_k, 10))
        chunks, budget = [], self.settings.max_context_chars
        for c in self.retriever.all_chunks(user_id, content_id):
            if budget - len(c.text) < 0 and chunks:
                break
            budget -= len(c.text)
            chunks.append(c)
        return chunks

    def _cache_key(self, kind: str, content_hash: str, prompt_ver: str, model: str, **params: object) -> str:
        s = self.settings
        payload = {
            "kind": kind, "content": content_hash, "prompt": prompt_ver, "model": model,
            "embedding": self.embedder.model_name, "chunking": [s.chunk_size_tokens, s.chunk_overlap_tokens],  # type: ignore
            "top_k": s.top_k, **{k: (v.strip().lower() if isinstance(v, str) else v) for k, v in params.items()},
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()

    def _log_cache_hit(self, agent, user_id: int, task_id: str) -> None:
        self.repo.log_run(task_id=task_id, kind="agent", agent_name=agent.name, user_id=user_id, status="cache_hit",
                          cache_hit=1, reason="served from generation cache", model=agent.model_label)

    
    @mlflow.trace(name="notes_workflow", span_type="CHAIN")
    # ==================================================================== notes
    def generate_notes(self, user_id: int, content_id: int, topic: str = "", depth: str = "standard",
                       beginner_friendly: bool = True, force: bool = False,
                       state: Optional[WorkflowState] = None) -> NotesResult:
        state = state or WorkflowState(self.repo, user_id, stage=Stage.INDEXED)
        content = self.repo.get_content(user_id, content_id)  # ownership check
        agent = self.notes_agent
        label = topic.strip() or content["title"]
        key = self._cache_key("notes", content["content_hash"], agent.prompt_version, agent.model_label,
                              topic=topic, depth=depth, beginner=beginner_friendly)
        chunks = self._evidence(user_id, content_id, topic, self.settings.top_k, state.task_id, "notes")

        cached = None if force else self.repo.cache_get(key)
        if cached is not None:
            notes = NotesOutput.model_validate(cached)
            self._log_cache_hit(agent, user_id, state.task_id)
            note_id = self.repo.find_by_cache_key("notes", user_id, content_id, key)
            if note_id is None:
                note_id = self.repo.save_notes(user_id, content_id, label, depth, key, notes.model_dump(),
                                               agent.model_label, agent.prompt_version)
            state.advance(Stage.NOTES_READY, "notes served from cache")

            submit_online_judge(
                        settings=self.settings,
                        task="notes_generation",
                        task_id=state.task_id,
                        output_id=note_id,
                        model=model,
                        request={
                            "topic": label,
                            "depth": depth,
                            "beginner_friendly": beginner_friendly,
                        },
                        chunks=chunks,
                        output=notes,
                    )
            
            return NotesResult(int(note_id), notes, True, chunks)

        notes = agent.run(NotesInput(content_id=content_id, topic=label, depth=depth,  # type: ignore[arg-type]
                                     beginner_friendly=beginner_friendly, chunks=chunks),
                          user_id=user_id, task_id=state.task_id)
        model = agent.last_run.get("model", agent.model_label)
        if notes.evidence_status != "insufficient":
            self.repo.cache_put(key, "notes", notes.model_dump(), model, agent.prompt_version)
        note_id = self.repo.save_notes(user_id, content_id, label, depth, key, notes.model_dump(), model,
                                       agent.prompt_version)
        state.advance(Stage.NOTES_READY, f"notes generated from {len(chunks)} chunks ({notes.evidence_status})")
        
        return NotesResult(note_id, notes, False, chunks)

    # ===================================================================== quiz
    @mlflow.trace(name="quiz_workflow", span_type="CHAIN")
    def generate_quiz(self, user_id: int, content_id: int, topic: str = "", difficulty: str = "medium",
                      question_count: int = 5, question_types: Optional[List[str]] = None, force: bool = False,
                      state: Optional[WorkflowState] = None) -> QuizResult:
        state = state or WorkflowState(self.repo, user_id, stage=Stage.INDEXED)
        content = self.repo.get_content(user_id, content_id)
        agent = self.question_agent
        types = question_types or ["mcq", "true_false", "short_answer"]
        label = topic.strip() or content["title"]
        key = self._cache_key("quiz", content["content_hash"], agent.prompt_version, agent.model_label,
                              topic=topic, difficulty=difficulty, count=question_count, types=sorted(types))

        cached = None if force else self.repo.cache_get(key)
        if cached is not None:
            self._log_cache_hit(agent, user_id, state.task_id)
            quiz_id = self.repo.find_by_cache_key("quizzes", user_id, content_id, key)
            if quiz_id is not None:
                _, quiz = self.repo.get_quiz(user_id, str(quiz_id))
            else:  # same material uploaded by another student: give this student their own copy
                import uuid

                quiz = QuizOutput.model_validate(cached)
                quiz.quiz_id = uuid.uuid4().hex
                self.repo.save_quiz(user_id, content_id, quiz, label, difficulty, key, agent.model_label,
                                    agent.prompt_version)
            state.advance(Stage.QUIZ_READY, "quiz served from cache")

            submit_online_judge(
                settings=self.settings,
                task="question_generation",
                task_id=state.task_id,
                output_id=quiz.quiz_id,
                model=model,
                request={
                    "topic": label,
                    "difficulty": difficulty,
                    "question_count": question_count,
                    "question_types": types,
                },
                chunks=chunks,
                output=quiz,
            )
            return QuizResult(quiz.quiz_id, quiz, True)

        chunks = self._evidence(user_id, content_id, topic, max(self.settings.top_k, question_count),
                                state.task_id, "quiz")
        try:
            quiz = agent.run(QuizInput(content_id=content_id, topic=label, difficulty=difficulty,  # type: ignore
                                       question_count=question_count, question_types=types, chunks=chunks),
                             user_id=user_id, task_id=state.task_id)
        except InsufficientEvidence as exc:
            state.fail("insufficient evidence for quiz", exc)
            raise
        model = agent.last_run.get("model", agent.model_label)
        self.repo.cache_put(key, "quiz", quiz.model_dump(), model, agent.prompt_version)
        self.repo.save_quiz(user_id, content_id, quiz, label, difficulty, key, model, agent.prompt_version)
        state.advance(Stage.QUIZ_READY, f"{len(quiz.questions)} questions generated from {len(chunks)} chunks")
        return QuizResult(quiz.quiz_id, quiz, False)

    # =============================================================== evaluation
    @mlflow.trace(name="quiz_submission", span_type="CHAIN")
    def submit_quiz(self, user_id: int, quiz_id: str, answers: Dict[str, str],
                    state: Optional[WorkflowState] = None) -> SubmitResult:
        state = state or WorkflowState(self.repo, user_id, stage=Stage.QUIZ_READY)
        row, quiz = self.repo.get_quiz(user_id, quiz_id)  # ownership check
        state.advance(Stage.ANSWERED, f"{sum(1 for a in answers.values() if a.strip())}/{len(quiz.questions)} answered")

        evaluations = []
        for q in quiz.questions:
            rows = self.repo.get_chunks_by_ids([r.chunk_id for r in q.source_references])
            chunks = [Retriever._to_chunk(r, 1.0) for r in rows.values() if r["content_id"] == row["content_id"]]
            evaluations.append(self.evaluation_agent.run(
                EvaluationInput(question=q, student_answer=answers.get(q.question_id, ""), chunks=chunks),
                user_id=user_id, task_id=state.task_id,
            ))
        state.advance(Stage.EVALUATED, f"{len(evaluations)} answers evaluated")

        attempt_id = self.progress.record_attempt(user_id, quiz_id, row["content_id"], quiz.questions,
                                                  evaluations, answers)
        state.advance(Stage.MEMORY_UPDATED, f"attempt #{attempt_id} saved; topic mastery updated")
        return SubmitResult(attempt_id, evaluations, sum(e.score for e in evaluations),
                            sum(e.max_score for e in evaluations))

    # ============================================================ learning plan
    @mlflow.trace(name="learning_plan_workflow", span_type="CHAIN")
    def generate_learning_plan(self, user_id: int, available_minutes_per_day: Optional[int] = None,
                               state: Optional[WorkflowState] = None) -> LearningPlanOutput:
        state = state or WorkflowState(self.repo, user_id, stage=Stage.MEMORY_UPDATED)
        session = self.tools.session(user_id, state.task_id)
        performance = session.call("get_student_performance", reason="learning plan needs topic statistics")
        objectives: List[str] = []
        for n in self.repo.list_notes(user_id)[:3]:
            objectives += self.repo.get_note(user_id, n["id"])["data"].get("learning_objectives", [])[:3]
        inp = ProgressService.build_plan_input(user_id, performance, available_minutes_per_day, objectives[:8])
        plan = self.plan_agent.run(inp, user_id=user_id, task_id=state.task_id)
        session.call("save_learning_plan", reason="persist validated plan", plan=plan.model_dump())
        state.advance(Stage.PLAN_READY, f"plan with {len(plan.tasks)} tasks ({plan.data_sufficiency} data)")
        return plan

    # ================================================================ end to end
    @mlflow.trace(name="full_workflow", span_type="CHAIN")
    def run_full_workflow(self, user_id: int, prepared: PreparedDocument, topic: str = "",
                          answer_fn: Optional[Callable[[QuizOutput], Dict[str, str]]] = None,
                          question_count: int = 5) -> dict:
        """Run every stage once, in order, under one bounded workflow (used by the demo script and tests)."""
        state = WorkflowState(self.repo, user_id)
        ingest = self.ingest(user_id, prepared, state)
        notes = self.generate_notes(user_id, ingest.content_id, topic, state=state)
        quiz = self.generate_quiz(user_id, ingest.content_id, topic, question_count=question_count, state=state)
        answers = answer_fn(quiz.quiz) if answer_fn else {}
        result = self.submit_quiz(user_id, quiz.quiz_id, answers, state=state)
        plan = self.generate_learning_plan(user_id, state=state)
        return {"task_id": state.task_id, "history": state.history, "ingest": ingest, "notes": notes,
                "quiz": quiz, "result": result, "plan": plan}
