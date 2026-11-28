"""Allowlisted tools that agents (and the optional MCP server) may use.

Controls enforced here, in code rather than in prompts:
* only the tools listed in `ToolRegistry.TOOLS` exist – no shell, files or arbitrary code;
* every argument is validated with a Pydantic model;
* every tool takes the caller's `user_id`, and ownership is checked in the repository;
* a `ToolSession` caps the number of calls per task and logs the reason for each call.
"""
from __future__ import annotations

import time
from typing import Any, Callable, Dict, List, Optional, Tuple, Type

from pydantic import BaseModel, Field

from config import Settings
from database.repositories import Repository
from orchestration.schemas import LearningPlanOutput, NotesOutput, QuizOutput
from rag.retriever import Retriever


class ToolCallLimitExceeded(RuntimeError):
    pass


class SearchArgs(BaseModel):
    content_id: int
    query: str = Field(min_length=1, max_length=500)
    top_k: int = Field(default=5, ge=1, le=10)


class ContentArgs(BaseModel):
    content_id: int


class EmptyArgs(BaseModel):
    pass


class SaveNotesArgs(BaseModel):
    content_id: int
    topic: str = Field(min_length=1, max_length=200)
    notes: NotesOutput


class SaveQuizArgs(BaseModel):
    content_id: int
    topic: str = Field(min_length=1, max_length=200)
    quiz: QuizOutput


class SavePlanArgs(BaseModel):
    plan: LearningPlanOutput


class ToolRegistry:
    def __init__(self, repo: Repository, retriever: Retriever, settings: Settings):
        self.repo = repo
        self.retriever = retriever
        self.settings = settings
        self.TOOLS: Dict[str, Tuple[Type[BaseModel], Callable[[int, Any], Any], str]] = {
            "search_content_chunks": (SearchArgs, self._search, "Semantic search over one of the student's sources."),
            "get_source_metadata": (ContentArgs, self._metadata, "Title, type, size and chunk count of a source."),
            "get_student_performance": (EmptyArgs, self._performance, "Topic mastery and recent quiz scores."),
            "save_notes": (SaveNotesArgs, self._save_notes, "Store validated notes for a source."),
            "save_quiz": (SaveQuizArgs, self._save_quiz, "Store a validated quiz for a source."),
            "save_learning_plan": (SavePlanArgs, self._save_plan, "Store a validated learning plan."),
        }

    def describe(self) -> List[dict]:
        return [{"name": n, "description": d, "arguments": m.model_json_schema()} for n, (m, _, d) in self.TOOLS.items()]

    def execute(self, user_id: int, name: str, args: Optional[dict] = None) -> Any:
        if name not in self.TOOLS:
            raise PermissionError(f"Tool '{name}' is not on the allowlist.")
        model, fn, _ = self.TOOLS[name]
        return fn(user_id, model.model_validate(args or {}))

    def session(self, user_id: int, task_id: str) -> "ToolSession":
        return ToolSession(self, user_id, task_id, self.settings.max_tool_calls_per_task)

    # ---- implementations ----------------------------------------------------
    def _search(self, user_id: int, a: SearchArgs) -> list:
        return self.retriever.retrieve(user_id, a.content_id, a.query, a.top_k)

    def _metadata(self, user_id: int, a: ContentArgs) -> dict:
        c = self.repo.get_content(user_id, a.content_id)
        keys = ("id", "source_type", "title", "url", "upload_name", "char_count", "page_count", "created_at")
        meta = {k: c[k] for k in keys}
        meta["chunk_count"] = len(self.repo.get_chunks(a.content_id))
        return meta

    def _performance(self, user_id: int, _: EmptyArgs) -> dict:
        attempts = self.repo.list_attempts(user_id)
        return {
            "topic_stats": self.repo.get_topic_progress(user_id),
            "recent_scores": [a["percentage"] for a in attempts[-10:]],
            "topic_references": self.repo.topic_references(user_id),
        }

    def _save_notes(self, user_id: int, a: SaveNotesArgs) -> int:
        return self.repo.save_notes(user_id, a.content_id, a.topic, "standard", "mcp", a.notes.model_dump(), "external", "mcp")

    def _save_quiz(self, user_id: int, a: SaveQuizArgs) -> str:
        import uuid

        a.quiz.quiz_id = a.quiz.quiz_id or uuid.uuid4().hex
        for i, q in enumerate(a.quiz.questions, start=1):
            q.question_id = q.question_id or f"q{i}"
        return self.repo.save_quiz(user_id, a.content_id, a.quiz, a.topic, "medium", "mcp", "external", "mcp")

    def _save_plan(self, user_id: int, a: SavePlanArgs) -> str:
        if a.plan.student_id != user_id:
            raise PermissionError("A plan can only be saved for the signed-in student.")
        import uuid

        a.plan.plan_id = a.plan.plan_id or uuid.uuid4().hex
        return self.repo.save_plan(user_id, a.plan, self.repo.count_attempts(user_id))


class ToolSession:
    """Per-task wrapper: bounded number of calls, each logged with its reason."""

    def __init__(self, registry: ToolRegistry, user_id: int, task_id: str, max_calls: int):
        self.registry = registry
        self.user_id = user_id
        self.task_id = task_id
        self.max_calls = max_calls
        self.calls = 0

    def call(self, name: str, reason: str, **args: Any) -> Any:
        if self.calls >= self.max_calls:
            raise ToolCallLimitExceeded(f"Tool-call limit ({self.max_calls}) reached for task {self.task_id}.")
        self.calls += 1
        started, status, error = time.perf_counter(), "success", None
        try:
            return self.registry.execute(self.user_id, name, args)
        except Exception as exc:
            status, error = "error", type(exc).__name__
            raise
        finally:
            self.registry.repo.log_run(
                task_id=self.task_id, kind="tool", agent_name=name, user_id=self.user_id, status=status,
                reason=reason, duration_ms=(time.perf_counter() - started) * 1000, error_category=error,
            )
