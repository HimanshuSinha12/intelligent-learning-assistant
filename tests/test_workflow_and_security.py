"""Orchestrator, memory, caching, tools, access control and end-to-end runs."""
from pathlib import Path

import pytest

from database.connection import Database
from database.repositories import AccessDenied, Repository
from orchestration.workflow_state import InvalidTransition, Stage, WorkflowState
from tests.conftest import SAMPLE_TEXT, FakeLLM
from tools.registry import ToolCallLimitExceeded

SAMPLES = Path(__file__).resolve().parent.parent / "sample_data"


def _answer_all_correct(quiz):
    return {q.question_id: q.expected_answer for q in quiz.questions}


# ----------------------------------------------------------------- end to end
@pytest.mark.parametrize("filename", [
    "photosynthesis_lecture_transcript.txt", "machine_learning_basics.pdf", "water_cycle_notes.docx", "solar_system.md",
])
def test_full_workflow_for_each_sample(orch, alice, filename):
    prepared = orch.ingestion.from_upload(filename, (SAMPLES / filename).read_bytes())
    out = orch.run_full_workflow(alice, prepared, answer_fn=_answer_all_correct)
    stages = [to for _, to, _ in out["history"]]
    assert stages == ["ingested", "indexed", "notes_ready", "quiz_ready", "answered", "evaluated",
                      "memory_updated", "plan_ready"]
    assert out["result"].percentage == 100.0
    assert out["plan"].student_id == alice
    runs = orch.repo.recent_runs(200)
    assert {r["kind"] for r in runs} >= {"agent", "tool", "transition"}


def test_wrong_answers_update_memory_and_plan(orch, alice, content):
    quiz = orch.generate_quiz(alice, content, question_count=4).quiz
    orch.submit_quiz(alice, quiz.quiz_id, {q.question_id: "no idea" for q in quiz.questions})
    snap = orch.progress.snapshot(alice)
    assert snap["recent_scores"] and snap["recent_scores"][-1] < 50
    assert any(t.mastery < 0.5 for t in snap["topic_stats"])
    plan = orch.generate_learning_plan(alice, 20)
    assert plan.tasks and plan.tasks[0].priority == "high"
    assert orch.repo.latest_plan(alice)[1].plan_id == plan.plan_id


def test_history_survives_restart(make_orch, settings, alice, content):
    first = make_orch()
    quiz = first.generate_quiz(alice, content, question_count=3).quiz
    first.submit_quiz(alice, quiz.quiz_id, _answer_all_correct(quiz))
    restarted = make_orch()  # new objects, same database file
    assert restarted.repo.count_attempts(alice) == 1
    assert restarted.repo.list_quizzes(alice)
    assert restarted.repo.get_topic_progress(alice)


# ---------------------------------------------------------------------- cache
def test_notes_cache_hit_and_force_regenerate(orch, alice, content):
    first = orch.generate_notes(alice, content)
    second = orch.generate_notes(alice, content)
    forced = orch.generate_notes(alice, content, force=True)
    assert not first.cached and second.cached and not forced.cached
    assert second.notes == first.notes


def test_cache_invalidated_when_model_or_prompt_changes(make_orch, orch, alice, content, monkeypatch):
    orch.generate_notes(alice, content)
    other_model = make_orch(llm=FakeLLM([], model="other-model"))
    k1 = orch._cache_key("notes", "h", "p1", "offline-extractive-v1")
    assert k1 != other_model._cache_key("notes", "h", "p1", "other-model")
    assert k1 != orch._cache_key("notes", "h", "p2", "offline-extractive-v1")
    assert k1 != make_orch(chunk_size_tokens=400)._cache_key("notes", "h", "p1", "offline-extractive-v1")
    monkeypatch.setattr(type(orch.notes_agent), "prompt_version", property(lambda self: "edited-prompt"))
    assert not orch.generate_notes(alice, content).cached


def test_quiz_cache_hit(orch, alice, content):
    a = orch.generate_quiz(alice, content, question_count=3)
    b = orch.generate_quiz(alice, content, question_count=3)
    assert not a.cached and b.cached and a.quiz_id == b.quiz_id


# -------------------------------------------------------------- access control
def test_students_cannot_see_each_others_data(orch, alice, bob, content):
    quiz = orch.generate_quiz(alice, content, question_count=3).quiz
    note = orch.generate_notes(alice, content)
    with pytest.raises(AccessDenied):
        orch.repo.get_content(bob, content)
    with pytest.raises(AccessDenied):
        orch.retriever.retrieve(bob, content, "chlorophyll")
    with pytest.raises(AccessDenied):
        orch.generate_notes(bob, content)
    with pytest.raises(AccessDenied):
        orch.repo.get_note(bob, note.note_id)
    with pytest.raises(PermissionError):
        orch.submit_quiz(bob, quiz.quiz_id, {})
    assert orch.repo.list_contents(bob) == []


def test_passwords_are_hashed(orch, alice):
    with orch.db.connect() as conn:
        stored = conn.execute("SELECT password_hash FROM users WHERE id = ?", (alice,)).fetchone()[0]
    assert "pass1234" not in stored
    assert orch.repo.authenticate("alice", "pass1234")["id"] == alice
    assert orch.repo.authenticate("alice", "wrong") is None


# ---------------------------------------------------------------------- tools
def test_tool_allowlist_and_validation(orch, alice, content):
    with pytest.raises(PermissionError, match="allowlist"):
        orch.tools.execute(alice, "delete_everything", {})
    with pytest.raises(Exception):
        orch.tools.execute(alice, "search_content_chunks", {"content_id": content, "query": "", "top_k": 99})
    meta = orch.tools.execute(alice, "get_source_metadata", {"content_id": content})
    assert meta["chunk_count"] >= 1


def test_tool_call_limit_per_task(orch, alice, content):
    session = orch.tools.session(alice, "task-1")
    for _ in range(orch.settings.max_tool_calls_per_task):
        session.call("get_source_metadata", reason="test", content_id=content)
    with pytest.raises(ToolCallLimitExceeded):
        session.call("get_source_metadata", reason="one too many", content_id=content)
    logged = [r for r in orch.repo.recent_runs(50) if r["kind"] == "tool" and r["task_id"] == "task-1"]
    assert len(logged) == orch.settings.max_tool_calls_per_task


def test_plan_cannot_be_saved_for_another_student(orch, alice, bob):
    plan = orch.plan_agent.run(__import__("orchestration.schemas", fromlist=["LearningPlanInput"])
                               .LearningPlanInput(student_id=bob, topic_stats=[]))
    with pytest.raises(PermissionError):
        orch.tools.execute(alice, "save_learning_plan", {"plan": plan.model_dump()})


# ------------------------------------------------------------------ workflow
def test_invalid_transitions_rejected(orch, alice):
    state = WorkflowState(orch.repo, alice)
    with pytest.raises(InvalidTransition):
        state.advance(Stage.QUIZ_READY, "skipping ingestion")
    state.advance(Stage.INGESTED, "ok")
    state.fail("boom")
    with pytest.raises(InvalidTransition):
        state.advance(Stage.INDEXED, "cannot continue after failure")


def test_workflow_step_limit(orch, alice):
    state = WorkflowState(orch.repo, alice, max_steps=1)
    state.advance(Stage.INGESTED, "1")
    with pytest.raises(InvalidTransition, match="exceeded"):
        state.advance(Stage.INDEXED, "2")


def test_failed_quiz_is_logged_as_failed_transition(orch, alice, content):
    state = WorkflowState(orch.repo, alice, stage=Stage.INDEXED)
    with pytest.raises(Exception):
        orch.generate_quiz(alice, content, topic="medieval castles", state=state)
    assert state.stage == Stage.FAILED


def test_migrations_are_idempotent(settings):
    db = Database(settings.database_path)
    assert db.migrate() == []
    assert db.health_check()["ok"]
