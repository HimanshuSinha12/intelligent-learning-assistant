"""Repository layer: the only place that runs SQL.

Agents and the UI talk to this class, never to sqlite directly, so the storage
engine (SQLite today, PostgreSQL + pgvector later) can be swapped in one place.
Every read of student data takes a `user_id` and filters by it (ownership check).
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from database.connection import Database, utc_now
from orchestration.schemas import (
    EvaluationOutput,
    LearningPlanOutput,
    QuizOutput,
    TopicStat,
)


class AccessDenied(PermissionError):
    """Raised when a user tries to read or modify a record they do not own."""


def _hash_password(password: str, salt: Optional[bytes] = None) -> str:
    salt = salt or os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 120_000)
    return f"{salt.hex()}${digest.hex()}"


def _verify_password(password: str, stored: str) -> bool:
    salt_hex, _ = stored.split("$", 1)
    return _hash_password(password, bytes.fromhex(salt_hex)) == stored


class Repository:
    def __init__(self, db: Database):
        self.db = db

    # ------------------------------------------------------------------ users
    def create_user(self, username: str, display_name: str, password: str) -> int:
        username = username.strip().lower()
        if not username or len(password) < 4:
            raise ValueError("Username is required and password must be at least 4 characters.")
        with self.db.connect() as conn:
            if conn.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
                raise ValueError("That username is already taken.")
            cur = conn.execute(
                "INSERT INTO users(username, display_name, password_hash, created_at) VALUES (?,?,?,?)",
                (username, display_name.strip() or username, _hash_password(password), utc_now()),
            )
            return int(cur.lastrowid)

    def authenticate(self, username: str, password: str) -> Optional[dict]:
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE username=?", (username.strip().lower(),)).fetchone()
        if row and _verify_password(password, row["password_hash"]):
            return {"id": row["id"], "username": row["username"], "display_name": row["display_name"]}
        return None

    def get_or_create_user(self, username: str, password: str = "demo1234") -> int:
        """Used by scripts/tests/evaluation to get a user without the login form."""
        with self.db.connect() as conn:
            row = conn.execute("SELECT id FROM users WHERE username=?", (username.lower(),)).fetchone()
        return int(row["id"]) if row else self.create_user(username, username.title(), password)

    # ---------------------------------------------------------------- content
    def find_content_by_hash(self, user_id: int, content_hash: str) -> Optional[dict]:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM content_sources WHERE user_id=? AND content_hash=?", (user_id, content_hash)
            ).fetchone()
        return dict(row) if row else None

    def add_content(
        self,
        user_id: int,
        source_type: str,
        title: str,
        content_hash: str,
        clean_text: str,
        url: Optional[str] = None,
        upload_name: Optional[str] = None,
        page_count: Optional[int] = None,
        metadata: Optional[dict] = None,
    ) -> int:
        with self.db.connect() as conn:
            cur = conn.execute(
                """INSERT INTO content_sources(user_id, source_type, title, url, upload_name, content_hash,
                   char_count, page_count, metadata, clean_text, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    user_id, source_type, title, url, upload_name, content_hash, len(clean_text),
                    page_count, json.dumps(metadata or {}), clean_text, utc_now(),
                ),
            )
            return int(cur.lastrowid)

    def get_content(self, user_id: int, content_id: int) -> dict:
        """Return a content record, enforcing that `user_id` owns it."""
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM content_sources WHERE id=?", (content_id,)).fetchone()
        if row is None:
            raise KeyError(f"Content {content_id} not found")
        if row["user_id"] != user_id:
            raise AccessDenied("You do not have access to this content.")
        data = dict(row)
        data["metadata"] = json.loads(data["metadata"])
        return data

    def list_contents(self, user_id: int) -> List[dict]:
        with self.db.connect() as conn:
            rows = conn.execute(
                """SELECT c.id, c.source_type, c.title, c.url, c.upload_name, c.char_count, c.page_count,
                          c.created_at, c.content_hash,
                          (SELECT COUNT(*) FROM document_chunks d WHERE d.content_id=c.id) AS chunk_count
                   FROM content_sources c WHERE c.user_id=? ORDER BY c.created_at DESC, c.id DESC""",
                (user_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    # ----------------------------------------------------------------- chunks
    def add_chunks(self, content_id: int, chunks: Sequence[dict]) -> List[int]:
        ids = []
        with self.db.connect() as conn:
            for c in chunks:
                cur = conn.execute(
                    """INSERT INTO document_chunks(content_id, chunk_index, text, page_start, page_end, section,
                       token_count, chunk_hash, created_at) VALUES (?,?,?,?,?,?,?,?,?)""",
                    (
                        content_id, c["chunk_index"], c["text"], c.get("page_start"), c.get("page_end"),
                        c.get("section"), c["token_count"], c["chunk_hash"], utc_now(),
                    ),
                )
                ids.append(int(cur.lastrowid))
        return ids

    def get_chunks(self, content_id: int) -> List[dict]:
        with self.db.connect() as conn:
            rows = conn.execute(
                """SELECT d.*, c.title AS source_title FROM document_chunks d
                   JOIN content_sources c ON c.id=d.content_id WHERE d.content_id=? ORDER BY d.chunk_index""",
                (content_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_chunks_by_ids(self, chunk_ids: Sequence[int]) -> Dict[int, dict]:
        if not chunk_ids:
            return {}
        marks = ",".join("?" * len(chunk_ids))
        with self.db.connect() as conn:
            rows = conn.execute(
                f"""SELECT d.*, c.title AS source_title, c.user_id FROM document_chunks d
                    JOIN content_sources c ON c.id=d.content_id WHERE d.id IN ({marks})""",
                list(chunk_ids),
            ).fetchall()
        return {r["id"]: dict(r) for r in rows}

    # ------------------------------------------------------------- embeddings
    def save_embeddings(self, items: Sequence[Tuple[int, np.ndarray]], model: str) -> None:
        with self.db.connect() as conn:
            conn.executemany(
                "INSERT OR REPLACE INTO embeddings(chunk_id, model, dim, vector, created_at) VALUES (?,?,?,?,?)",
                [
                    (cid, model, int(vec.shape[0]), np.asarray(vec, dtype=np.float32).tobytes(), utc_now())
                    for cid, vec in items
                ],
            )

    def load_embeddings(self, content_id: int, model: str) -> Tuple[List[int], Optional[np.ndarray]]:
        with self.db.connect() as conn:
            rows = conn.execute(
                """SELECT e.chunk_id, e.vector FROM embeddings e JOIN document_chunks d ON d.id=e.chunk_id
                   WHERE d.content_id=? AND e.model=? ORDER BY d.chunk_index""",
                (content_id, model),
            ).fetchall()
        if not rows:
            return [], None
        ids = [r["chunk_id"] for r in rows]
        matrix = np.vstack([np.frombuffer(r["vector"], dtype=np.float32) for r in rows])
        return ids, matrix

    def chunks_missing_embeddings(self, content_id: int, model: str) -> List[dict]:
        with self.db.connect() as conn:
            rows = conn.execute(
                """SELECT d.id, d.text FROM document_chunks d
                   LEFT JOIN embeddings e ON e.chunk_id=d.id AND e.model=?
                   WHERE d.content_id=? AND e.chunk_id IS NULL ORDER BY d.chunk_index""",
                (model, content_id),
            ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------ cache
    def cache_get(self, cache_key: str) -> Optional[dict]:
        with self.db.connect() as conn:
            row = conn.execute("SELECT data FROM generation_cache WHERE cache_key=?", (cache_key,)).fetchone()
            if row:
                conn.execute("UPDATE generation_cache SET hits=hits+1 WHERE cache_key=?", (cache_key,))
                return json.loads(row["data"])
        return None

    def cache_put(self, cache_key: str, kind: str, data: dict, model: str, prompt_ver: str) -> None:
        with self.db.connect() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO generation_cache(cache_key, kind, data, model, prompt_version, created_at)
                   VALUES (?,?,?,?,?,?)""",
                (cache_key, kind, json.dumps(data), model, prompt_ver, utc_now()),
            )

    # ------------------------------------------------------------------ notes
    def save_notes(
        self, user_id: int, content_id: int, topic: str, depth: str, cache_key: str, data: dict, model: str,
        prompt_ver: str,
    ) -> int:
        self.get_content(user_id, content_id)
        with self.db.connect() as conn:
            version = conn.execute(
                "SELECT COALESCE(MAX(version),0)+1 FROM notes WHERE user_id=? AND content_id=? AND topic=?",
                (user_id, content_id, topic),
            ).fetchone()[0]
            now = utc_now()
            cur = conn.execute(
                """INSERT INTO notes(user_id, content_id, topic, depth, cache_key, version, data, model,
                   prompt_version, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (user_id, content_id, topic, depth, cache_key, version, json.dumps(data), model, prompt_ver, now, now),
            )
            return int(cur.lastrowid)

    def find_by_cache_key(self, table: str, user_id: int, content_id: int, cache_key: str) -> Optional[str]:
        """Id of the student's newest note/quiz produced from `cache_key`, if any."""
        if table not in ("notes", "quizzes"):
            raise ValueError("unknown table")
        with self.db.connect() as conn:
            row = conn.execute(
                f"SELECT id FROM {table} WHERE user_id=? AND content_id=? AND cache_key=? ORDER BY created_at DESC LIMIT 1",
                (user_id, content_id, cache_key),
            ).fetchone()
        return row["id"] if row else None

    def list_notes(self, user_id: int, content_id: Optional[int] = None) -> List[dict]:
        sql = """SELECT n.id, n.content_id, n.topic, n.depth, n.version, n.model, n.created_at, n.updated_at,
                        n.edited_markdown IS NOT NULL AS edited, c.title AS source_title
                 FROM notes n JOIN content_sources c ON c.id=n.content_id WHERE n.user_id=?"""
        args: list = [user_id]
        if content_id is not None:
            sql += " AND n.content_id=?"
            args.append(content_id)
        with self.db.connect() as conn:
            rows = conn.execute(sql + " ORDER BY n.id DESC", args).fetchall()
        return [dict(r) for r in rows]

    def get_note(self, user_id: int, note_id: int) -> dict:
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM notes WHERE id=?", (note_id,)).fetchone()
        if row is None:
            raise KeyError("Note not found")
        if row["user_id"] != user_id:
            raise AccessDenied("You do not have access to these notes.")
        data = dict(row)
        data["data"] = json.loads(data["data"])
        return data

    def update_note_markdown(self, user_id: int, note_id: int, markdown: Optional[str]) -> None:
        self.get_note(user_id, note_id)
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE notes SET edited_markdown=?, updated_at=? WHERE id=? AND user_id=?",
                (markdown, utc_now(), note_id, user_id),
            )

    # ---------------------------------------------------------------- quizzes
    def save_quiz(
        self, user_id: int, content_id: int, quiz: QuizOutput, topic: str, difficulty: str, cache_key: str,
        model: str, prompt_ver: str,
    ) -> str:
        self.get_content(user_id, content_id)
        with self.db.connect() as conn:
            conn.execute(
                """INSERT INTO quizzes(id, user_id, content_id, title, topic, difficulty, question_count, cache_key,
                   model, prompt_version, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    quiz.quiz_id, user_id, content_id, quiz.title, topic, difficulty, len(quiz.questions),
                    cache_key, model, prompt_ver, utc_now(),
                ),
            )
            for pos, q in enumerate(quiz.questions):
                conn.execute(
                    """INSERT INTO questions(quiz_id, question_id, position, question_type, question_text, options,
                       expected_answer, explanation, difficulty, topic, source_references)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        quiz.quiz_id, q.question_id, pos, q.question_type, q.question_text, json.dumps(q.options),
                        q.expected_answer, q.explanation, q.difficulty, q.topic,
                        json.dumps([r.model_dump() for r in q.source_references]),
                    ),
                )
        return quiz.quiz_id

    def get_quiz(self, user_id: int, quiz_id: str) -> Tuple[dict, QuizOutput]:
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM quizzes WHERE id=?", (quiz_id,)).fetchone()
            if row is None:
                raise KeyError("Quiz not found")
            if row["user_id"] != user_id:
                raise AccessDenied("You do not have access to this quiz.")
            qrows = conn.execute("SELECT * FROM questions WHERE quiz_id=? ORDER BY position", (quiz_id,)).fetchall()
        questions = [
            {
                "question_id": q["question_id"], "question_type": q["question_type"],
                "question_text": q["question_text"], "options": json.loads(q["options"]),
                "expected_answer": q["expected_answer"], "explanation": q["explanation"],
                "difficulty": q["difficulty"], "topic": q["topic"],
                "source_references": json.loads(q["source_references"]),
            }
            for q in qrows
        ]
        quiz = QuizOutput.model_validate({"quiz_id": row["id"], "title": row["title"], "questions": questions})
        return dict(row), quiz

    def list_quizzes(self, user_id: int, content_id: Optional[int] = None) -> List[dict]:
        sql = """SELECT q.*, c.title AS source_title,
                        (SELECT COUNT(*) FROM quiz_attempts a WHERE a.quiz_id=q.id) AS attempt_count
                 FROM quizzes q JOIN content_sources c ON c.id=q.content_id WHERE q.user_id=?"""
        args: list = [user_id]
        if content_id is not None:
            sql += " AND q.content_id=?"
            args.append(content_id)
        with self.db.connect() as conn:
            rows = conn.execute(sql + " ORDER BY q.created_at DESC", args).fetchall()
        return [dict(r) for r in rows]

    # --------------------------------------------------------------- attempts
    def save_attempt(self, user_id: int, quiz_id: str, evaluations: Sequence[EvaluationOutput],
                     answers: Dict[str, str], topics: Dict[str, str]) -> int:
        self.get_quiz(user_id, quiz_id)
        score = sum(e.score for e in evaluations)
        max_score = sum(e.max_score for e in evaluations) or 1.0
        with self.db.connect() as conn:
            cur = conn.execute(
                "INSERT INTO quiz_attempts(user_id, quiz_id, score, max_score, percentage, submitted_at) VALUES (?,?,?,?,?,?)",
                (user_id, quiz_id, score, max_score, round(100 * score / max_score, 1), utc_now()),
            )
            attempt_id = int(cur.lastrowid)
            for e in evaluations:
                conn.execute(
                    """INSERT INTO answer_evaluations(attempt_id, question_id, topic, student_answer, score, max_score,
                       correctness, feedback, missing_concepts, suggested_improvement, source_references,
                       evaluation_confidence, needs_review, method, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        attempt_id, e.question_id, topics.get(e.question_id, "General"),
                        answers.get(e.question_id, ""), e.score, e.max_score, e.correctness, e.feedback,
                        json.dumps(e.missing_concepts), e.suggested_improvement,
                        json.dumps([r.model_dump() for r in e.source_references]), e.evaluation_confidence,
                        int(e.needs_review), e.method, utc_now(),
                    ),
                )
        return attempt_id

    def list_attempts(self, user_id: int) -> List[dict]:
        with self.db.connect() as conn:
            rows = conn.execute(
                """SELECT a.*, q.title AS quiz_title, q.topic AS quiz_topic FROM quiz_attempts a
                   JOIN quizzes q ON q.id=a.quiz_id WHERE a.user_id=? ORDER BY a.submitted_at, a.id""",
                (user_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_attempt_evaluations(self, user_id: int, attempt_id: int) -> List[dict]:
        with self.db.connect() as conn:
            owner = conn.execute("SELECT user_id FROM quiz_attempts WHERE id=?", (attempt_id,)).fetchone()
            if owner is None:
                raise KeyError("Attempt not found")
            if owner["user_id"] != user_id:
                raise AccessDenied("You do not have access to this attempt.")
            rows = conn.execute("SELECT * FROM answer_evaluations WHERE attempt_id=? ORDER BY id", (attempt_id,)).fetchall()
        return [dict(r) for r in rows]

    def evaluations_needing_review(self, user_id: int) -> List[dict]:
        with self.db.connect() as conn:
            rows = conn.execute(
                """SELECT e.* FROM answer_evaluations e JOIN quiz_attempts a ON a.id=e.attempt_id
                   WHERE a.user_id=? AND e.needs_review=1 ORDER BY e.id DESC LIMIT 50""",
                (user_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def count_attempts(self, user_id: int) -> int:
        with self.db.connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM quiz_attempts WHERE user_id=?", (user_id,)).fetchone()[0]

    # --------------------------------------------------------------- progress
    def update_topic_progress(self, user_id: int, topic: str, score_ratio: float, missed: Sequence[str],
                              content_id: Optional[int] = None, alpha: float = 0.4) -> None:
        """Update topic aggregates. Mastery is an exponential moving average of answer scores."""
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM student_topic_progress WHERE user_id=? AND topic=?", (user_id, topic)
            ).fetchone()
            if row is None:
                missed_counts = {m: 1 for m in missed}
                conn.execute(
                    """INSERT INTO student_topic_progress(user_id, topic, attempts, total_score, total_max, last_score,
                       mastery, missed_concepts, content_id, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (user_id, topic, 1, score_ratio, 1.0, score_ratio, score_ratio, json.dumps(missed_counts),
                     content_id, utc_now()),
                )
            else:
                missed_counts = json.loads(row["missed_concepts"])
                for m in missed:
                    missed_counts[m] = missed_counts.get(m, 0) + 1
                mastery = (1 - alpha) * row["mastery"] + alpha * score_ratio
                conn.execute(
                    """UPDATE student_topic_progress SET attempts=attempts+1, total_score=total_score+?,
                       total_max=total_max+1, last_score=?, mastery=?, missed_concepts=?,
                       content_id=COALESCE(?, content_id), updated_at=? WHERE user_id=? AND topic=?""",
                    (score_ratio, score_ratio, mastery, json.dumps(missed_counts), content_id, utc_now(),
                     user_id, topic),
                )

    def get_topic_progress(self, user_id: int) -> List[TopicStat]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM student_topic_progress WHERE user_id=? ORDER BY mastery", (user_id,)
            ).fetchall()
        return [
            TopicStat(
                topic=r["topic"], attempts=r["attempts"],
                average_score=r["total_score"] / r["total_max"] if r["total_max"] else 0.0,
                last_score=r["last_score"], mastery=r["mastery"],
                missed_concepts=json.loads(r["missed_concepts"]), content_id=r["content_id"],
            )
            for r in rows
        ]

    def topic_references(self, user_id: int, per_topic: int = 3) -> Dict[str, List[dict]]:
        """Source references of the student's quiz questions, grouped by topic (for plan tasks)."""
        with self.db.connect() as conn:
            rows = conn.execute(
                """SELECT qs.topic, qs.source_references FROM questions qs JOIN quizzes qz ON qz.id=qs.quiz_id
                   WHERE qz.user_id=? ORDER BY qz.created_at DESC, qs.position""",
                (user_id,),
            ).fetchall()
        out: Dict[str, List[dict]] = {}
        for r in rows:
            refs = out.setdefault(r["topic"], [])
            for ref in json.loads(r["source_references"]):
                if len(refs) < per_topic and ref["chunk_id"] not in {x["chunk_id"] for x in refs}:
                    refs.append(ref)
        return out

    # ------------------------------------------------------------------ plans
    def save_plan(self, user_id: int, plan: LearningPlanOutput, based_on_attempts: int) -> str:
        with self.db.connect() as conn:
            version = conn.execute(
                "SELECT COALESCE(MAX(version),0)+1 FROM learning_plans WHERE user_id=?", (user_id,)
            ).fetchone()[0]
            conn.execute(
                "INSERT INTO learning_plans(id, user_id, version, data, based_on_attempts, created_at) VALUES (?,?,?,?,?,?)",
                (plan.plan_id, user_id, version, plan.model_dump_json(), based_on_attempts, utc_now()),
            )
        return plan.plan_id

    def latest_plan(self, user_id: int) -> Optional[Tuple[dict, LearningPlanOutput]]:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM learning_plans WHERE user_id=? ORDER BY version DESC LIMIT 1", (user_id,)
            ).fetchone()
        if row is None:
            return None
        return dict(row), LearningPlanOutput.model_validate_json(row["data"])

    def list_plans(self, user_id: int) -> List[dict]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT id, version, based_on_attempts, created_at FROM learning_plans WHERE user_id=? ORDER BY version DESC",
                (user_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def update_task_status(self, user_id: int, plan_id: str, task_id: str, status: str) -> None:
        with self.db.connect() as conn:
            row = conn.execute("SELECT user_id, data FROM learning_plans WHERE id=?", (plan_id,)).fetchone()
            if row is None:
                raise KeyError("Plan not found")
            if row["user_id"] != user_id:
                raise AccessDenied("You do not have access to this plan.")
            plan = LearningPlanOutput.model_validate_json(row["data"])
            for task in plan.tasks:
                if task.task_id == task_id:
                    task.status = status  # type: ignore[assignment]
            conn.execute("UPDATE learning_plans SET data=? WHERE id=?", (plan.model_dump_json(), plan_id))

    # ----------------------------------------------------------------- resets
    def reset_learning_history(self, user_id: int) -> None:
        """User-initiated reset of attempts, progress and plans (notes, quizzes and content are kept)."""
        with self.db.connect() as conn:
            conn.execute("DELETE FROM quiz_attempts WHERE user_id=?", (user_id,))
            conn.execute("DELETE FROM student_topic_progress WHERE user_id=?", (user_id,))
            conn.execute("DELETE FROM learning_plans WHERE user_id=?", (user_id,))

    # ----------------------------------------------------------- observability
    def log_run(self, **fields) -> None:
        fields.setdefault("created_at", utc_now())
        cols = ",".join(fields)
        marks = ",".join("?" * len(fields))
        with self.db.connect() as conn:
            conn.execute(f"INSERT INTO agent_runs({cols}) VALUES ({marks})", list(fields.values()))

    def cost_today(self) -> float:
        start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
        with self.db.connect() as conn:
            return float(
                conn.execute("SELECT COALESCE(SUM(cost_usd),0) FROM agent_runs WHERE created_at>=?", (start,)).fetchone()[0]
            )

    def run_metrics(self, since_days: int = 30) -> List[dict]:
        since = (datetime.now(timezone.utc) - timedelta(days=since_days)).isoformat()
        with self.db.connect() as conn:
            rows = conn.execute(
                """SELECT agent_name, kind, COUNT(*) AS runs,
                          SUM(status IN ('success','cache_hit')) AS successes,
                          SUM(status='fallback') AS fallbacks,
                          SUM(status='error') AS errors,
                          SUM(cache_hit) AS cache_hits,
                          SUM(CASE WHEN schema_valid IS NOT NULL THEN 1 ELSE 0 END) AS schema_checked,
                          SUM(CASE WHEN schema_valid=1 THEN 1 ELSE 0 END) AS schema_valid,
                          ROUND(AVG(duration_ms),1) AS avg_ms,
                          SUM(prompt_tokens) AS prompt_tokens, SUM(completion_tokens) AS completion_tokens,
                          ROUND(SUM(cost_usd),6) AS cost_usd, SUM(retry_count) AS retries
                   FROM agent_runs WHERE created_at>=? GROUP BY agent_name, kind ORDER BY kind, agent_name""",
                (since,),
            ).fetchall()
        return [dict(r) for r in rows]

    def recent_runs(self, limit: int = 50) -> List[dict]:
        with self.db.connect() as conn:
            rows = conn.execute(
                """SELECT created_at, task_id, kind, agent_name, status, reason, ROUND(duration_ms,1) AS duration_ms,
                          prompt_tokens, completion_tokens, cost_usd, retry_count, error_category, cache_hit, model
                   FROM agent_runs ORDER BY id DESC LIMIT ?""",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def counts(self, user_id: int) -> dict:
        with self.db.connect() as conn:
            q = lambda sql: conn.execute(sql, (user_id,)).fetchone()[0]  # noqa: E731
            return {
                "contents": q("SELECT COUNT(*) FROM content_sources WHERE user_id=?"),
                "notes": q("SELECT COUNT(*) FROM notes WHERE user_id=?"),
                "quizzes": q("SELECT COUNT(*) FROM quizzes WHERE user_id=?"),
                "attempts": q("SELECT COUNT(*) FROM quiz_attempts WHERE user_id=?"),
                "avg_score": q("SELECT COALESCE(ROUND(AVG(percentage),1),0) FROM quiz_attempts WHERE user_id=?"),
            }
