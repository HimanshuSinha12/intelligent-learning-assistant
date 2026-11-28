-- 001_initial.sql : initial schema for the Intelligent Learning Assistant.
-- All timestamps are stored as ISO-8601 strings in UTC.

CREATE TABLE IF NOT EXISTS users (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    username        TEXT NOT NULL UNIQUE,
    display_name    TEXT NOT NULL,
    password_hash   TEXT NOT NULL,
    preferences     TEXT NOT NULL DEFAULT '{}',
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS content_sources (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    source_type     TEXT NOT NULL,            -- youtube | transcript | pdf | docx | text
    title           TEXT NOT NULL,
    url             TEXT,
    upload_name     TEXT,
    content_hash    TEXT NOT NULL,
    char_count      INTEGER NOT NULL,
    page_count      INTEGER,
    metadata        TEXT NOT NULL DEFAULT '{}',
    clean_text      TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    UNIQUE (user_id, content_hash)
);
CREATE INDEX IF NOT EXISTS idx_content_user ON content_sources(user_id);

CREATE TABLE IF NOT EXISTS document_chunks (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    content_id      INTEGER NOT NULL REFERENCES content_sources(id) ON DELETE CASCADE,
    chunk_index     INTEGER NOT NULL,
    text            TEXT NOT NULL,
    page_start      INTEGER,
    page_end        INTEGER,
    section         TEXT,
    token_count     INTEGER NOT NULL,
    chunk_hash      TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    UNIQUE (content_id, chunk_index)
);
CREATE INDEX IF NOT EXISTS idx_chunks_content ON document_chunks(content_id);

CREATE TABLE IF NOT EXISTS embeddings (
    chunk_id        INTEGER NOT NULL REFERENCES document_chunks(id) ON DELETE CASCADE,
    model           TEXT NOT NULL,
    dim             INTEGER NOT NULL,
    vector          BLOB NOT NULL,            -- float32 array bytes
    created_at      TEXT NOT NULL,
    PRIMARY KEY (chunk_id, model)
);

-- Universal (non-student-specific) cache for generated notes and quizzes.
CREATE TABLE IF NOT EXISTS generation_cache (
    cache_key       TEXT PRIMARY KEY,
    kind            TEXT NOT NULL,            -- notes | quiz
    data            TEXT NOT NULL,
    model           TEXT NOT NULL,
    prompt_version  TEXT NOT NULL,
    hits            INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notes (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    content_id      INTEGER NOT NULL REFERENCES content_sources(id) ON DELETE CASCADE,
    topic           TEXT NOT NULL,
    depth           TEXT NOT NULL,
    cache_key       TEXT NOT NULL,
    version         INTEGER NOT NULL DEFAULT 1,
    data            TEXT NOT NULL,            -- NotesOutput JSON
    edited_markdown TEXT,                     -- student edits (optional)
    model           TEXT NOT NULL,
    prompt_version  TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_notes_user ON notes(user_id, content_id);

CREATE TABLE IF NOT EXISTS quizzes (
    id              TEXT PRIMARY KEY,         -- quiz_id (uuid)
    user_id         INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    content_id      INTEGER NOT NULL REFERENCES content_sources(id) ON DELETE CASCADE,
    title           TEXT NOT NULL,
    topic           TEXT NOT NULL,
    difficulty      TEXT NOT NULL,
    question_count  INTEGER NOT NULL,
    cache_key       TEXT NOT NULL,
    model           TEXT NOT NULL,
    prompt_version  TEXT NOT NULL,
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_quizzes_user ON quizzes(user_id, content_id);

CREATE TABLE IF NOT EXISTS questions (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    quiz_id           TEXT NOT NULL REFERENCES quizzes(id) ON DELETE CASCADE,
    question_id       TEXT NOT NULL,
    position          INTEGER NOT NULL,
    question_type     TEXT NOT NULL,
    question_text     TEXT NOT NULL,
    options           TEXT NOT NULL DEFAULT '[]',
    expected_answer   TEXT NOT NULL,
    explanation       TEXT NOT NULL,
    difficulty        TEXT NOT NULL,
    topic             TEXT NOT NULL,
    source_references TEXT NOT NULL DEFAULT '[]',
    UNIQUE (quiz_id, question_id)
);

CREATE TABLE IF NOT EXISTS quiz_attempts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    quiz_id         TEXT NOT NULL REFERENCES quizzes(id) ON DELETE CASCADE,
    score           REAL NOT NULL,
    max_score       REAL NOT NULL,
    percentage      REAL NOT NULL,
    submitted_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_attempts_user ON quiz_attempts(user_id, submitted_at);

CREATE TABLE IF NOT EXISTS answer_evaluations (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    attempt_id            INTEGER NOT NULL REFERENCES quiz_attempts(id) ON DELETE CASCADE,
    question_id           TEXT NOT NULL,
    topic                 TEXT NOT NULL,
    student_answer        TEXT NOT NULL,
    score                 REAL NOT NULL,
    max_score             REAL NOT NULL,
    correctness           TEXT NOT NULL,
    feedback              TEXT NOT NULL,
    missing_concepts      TEXT NOT NULL DEFAULT '[]',
    suggested_improvement TEXT NOT NULL DEFAULT '',
    source_references     TEXT NOT NULL DEFAULT '[]',
    evaluation_confidence REAL NOT NULL,
    needs_review          INTEGER NOT NULL DEFAULT 0,
    method                TEXT NOT NULL,
    created_at            TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_evals_attempt ON answer_evaluations(attempt_id);

CREATE TABLE IF NOT EXISTS student_topic_progress (
    user_id          INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    topic            TEXT NOT NULL,
    attempts         INTEGER NOT NULL DEFAULT 0,
    total_score      REAL NOT NULL DEFAULT 0,
    total_max        REAL NOT NULL DEFAULT 0,
    last_score       REAL NOT NULL DEFAULT 0,
    mastery          REAL NOT NULL DEFAULT 0,
    missed_concepts  TEXT NOT NULL DEFAULT '{}',   -- concept -> times missed
    content_id       INTEGER,
    updated_at       TEXT NOT NULL,
    PRIMARY KEY (user_id, topic)
);

CREATE TABLE IF NOT EXISTS learning_plans (
    id              TEXT PRIMARY KEY,          -- plan_id (uuid)
    user_id         INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    version         INTEGER NOT NULL,
    data            TEXT NOT NULL,             -- LearningPlanOutput JSON
    based_on_attempts INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_plans_user ON learning_plans(user_id, version);

-- Observability: every agent run, tool call and workflow transition.
CREATE TABLE IF NOT EXISTS agent_runs (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id           TEXT NOT NULL,
    kind              TEXT NOT NULL,           -- agent | tool | transition
    agent_name        TEXT NOT NULL,
    user_id           INTEGER,
    status            TEXT NOT NULL,           -- success | fallback | error | cache_hit
    reason            TEXT NOT NULL DEFAULT '',
    duration_ms       REAL NOT NULL DEFAULT 0,
    prompt_tokens     INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    cost_usd          REAL NOT NULL DEFAULT 0,
    retry_count       INTEGER NOT NULL DEFAULT 0,
    error_category    TEXT,
    schema_valid      INTEGER,
    cache_hit         INTEGER NOT NULL DEFAULT 0,
    model             TEXT,
    created_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_runs_created ON agent_runs(created_at);
CREATE INDEX IF NOT EXISTS idx_runs_agent ON agent_runs(agent_name);
