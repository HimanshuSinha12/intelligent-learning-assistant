"""Explicit, bounded workflow state machine.

Only the transitions in `ALLOWED` are possible, a workflow can take at most
`max_steps` steps, and every transition is logged with its reason. This is what
stops agents from calling each other in uncontrolled loops.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional, Tuple

from database.repositories import Repository


class Stage(str, Enum):
    START = "start"
    INGESTED = "ingested"
    INDEXED = "indexed"
    NOTES_READY = "notes_ready"
    QUIZ_READY = "quiz_ready"
    ANSWERED = "answered"
    EVALUATED = "evaluated"
    MEMORY_UPDATED = "memory_updated"
    PLAN_READY = "plan_ready"
    FAILED = "failed"


ALLOWED = {
    Stage.START: {Stage.INGESTED},
    Stage.INGESTED: {Stage.INDEXED},
    Stage.INDEXED: {Stage.NOTES_READY, Stage.QUIZ_READY},
    Stage.NOTES_READY: {Stage.QUIZ_READY},
    Stage.QUIZ_READY: {Stage.ANSWERED},
    Stage.ANSWERED: {Stage.EVALUATED},
    Stage.EVALUATED: {Stage.MEMORY_UPDATED},
    Stage.MEMORY_UPDATED: {Stage.PLAN_READY},
    Stage.PLAN_READY: set(),
    Stage.FAILED: set(),
}


class InvalidTransition(RuntimeError):
    pass


@dataclass
class WorkflowState:
    repo: Repository
    user_id: int
    stage: Stage = Stage.START
    task_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    max_steps: int = 12
    history: List[Tuple[str, str, str]] = field(default_factory=list)

    def advance(self, to: Stage, reason: str) -> None:
        if len(self.history) >= self.max_steps:
            raise InvalidTransition(f"Workflow exceeded {self.max_steps} steps.")
        if to != Stage.FAILED and to not in ALLOWED[self.stage]:
            raise InvalidTransition(f"Transition {self.stage.value} → {to.value} is not allowed.")
        self.history.append((self.stage.value, to.value, reason))
        self.repo.log_run(
            task_id=self.task_id, kind="transition", agent_name=f"{self.stage.value}->{to.value}",
            user_id=self.user_id, status="success" if to != Stage.FAILED else "error", reason=reason,
        )
        self.stage = to

    def fail(self, reason: str, error: Optional[Exception] = None) -> None:
        self.advance(Stage.FAILED, f"{reason}: {type(error).__name__}" if error else reason)
