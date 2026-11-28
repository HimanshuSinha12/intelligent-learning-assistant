# Database schema (SQLite, `database/migrations/001_initial.sql`)

```mermaid
erDiagram
    users ||--o{ content_sources : owns
    content_sources ||--o{ document_chunks : split_into
    document_chunks ||--o{ embeddings : has
    users ||--o{ notes : owns
    users ||--o{ quizzes : owns
    quizzes ||--o{ questions : contains
    users ||--o{ quiz_attempts : makes
    quiz_attempts ||--o{ answer_evaluations : graded_as
    users ||--o{ student_topic_progress : tracks
    users ||--o{ learning_plans : receives
    users ||--o{ agent_runs : logs
```

| Table | Purpose |
|---|---|
| users | Username, display name and a salted PBKDF2 password hash. |
| content_sources | One row per uploaded material: type, title, URL or file name, `content_hash` (used for duplicate detection), clean text and metadata. |
| document_chunks | Chunk text, index, token estimate, page range, section and chunk hash. |
| embeddings | float32 vector blob per (chunk_id, model). |
| generation_cache | Generated notes or quiz JSON keyed by a SHA-256 of content hash, prompt version, model, embedding model, chunking settings, top-k and parameters. |
| notes | The student's saved notes, plus an optional hand-edited Markdown version. |
| quizzes / questions | Generated quizzes and their questions with references. |
| quiz_attempts / answer_evaluations | Every submission and each per-question grade. |
| student_topic_progress | Mastery per topic as an exponential moving average, plus counts of missed concepts. |
| learning_plans | A versioned plan JSON with task status. |
| agent_runs | One row per agent run, tool call, workflow transition or cache hit, with latency, tokens, estimated cost, retries and error category. |

Every read takes a `user_id` and checks ownership (`AccessDenied`). Migrations are applied automatically on start-up and are idempotent.
