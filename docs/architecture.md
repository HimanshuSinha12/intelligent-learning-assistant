# Architecture

## Layers

```mermaid
flowchart TB
    subgraph UI["Streamlit UI (app.py + pages/)"]
        D[Dashboard] --- A[Add Material] --- N[My Notes] --- Q[Practice Quiz] --- P[Performance] --- L[Learning Plan] --- S[Settings]
    end
    UI --> O[Orchestrator<br/>orchestration/orchestrator.py]
    O --> WS[WorkflowState<br/>bounded transitions]
    O --> ING[Ingestion<br/>PDF · DOCX · text · YouTube captions]
    O --> RAG[RAG<br/>chunker · embeddings · vector store · retriever]
    O --> AG[Agents]
    AG --> NA[Notes Agent]
    AG --> QA[Question Agent]
    AG --> EA[Evaluation Agent]
    AG --> LA[Learning Plan Agent]
    AG --> LLM[LLM provider<br/>OpenAI-compatible or offline]
    O --> T[Tool registry<br/>allowlist · validation · limits]
    O --> MEM[Progress service<br/>student memory]
    T --> DB[(SQLite)]
    RAG --> DB
    MEM --> DB
    ING --> O
    MCP[Optional MCP server] --> T
```

## End-to-end workflow

```mermaid
sequenceDiagram
    actor S as Student
    participant UI as Streamlit
    participant O as Orchestrator
    participant R as Retriever
    participant NA as Notes Agent
    participant QA as Question Agent
    participant EA as Evaluation Agent
    participant M as Memory
    participant LA as Plan Agent
    S->>UI: upload PDF / paste text / YouTube URL
    UI->>O: ingest()
    O->>O: validate → extract → clean → hash (dedupe) → chunk → embed
    S->>UI: Generate notes
    O->>R: search_content_chunks (tool)
    R-->>O: top-k chunks + scores
    O->>NA: chunks → NotesOutput (cached)
    S->>UI: Generate quiz
    O->>QA: chunks → QuizOutput (cached)
    S->>UI: Submit answers
    O->>EA: each answer + cited chunks → EvaluationOutput
    O->>M: save attempt, update topic mastery
    S->>UI: Generate plan
    O->>M: get_student_performance (tool)
    O->>LA: stats → LearningPlanOutput → save_learning_plan (tool)
```

## Workflow states

```mermaid
stateDiagram-v2
    [*] --> START
    START --> INGESTED
    INGESTED --> INDEXED
    INDEXED --> NOTES_READY
    INDEXED --> QUIZ_READY
    NOTES_READY --> QUIZ_READY
    QUIZ_READY --> ANSWERED
    ANSWERED --> EVALUATED
    EVALUATED --> MEMORY_UPDATED
    MEMORY_UPDATED --> PLAN_READY
    PLAN_READY --> [*]
    INGESTED --> FAILED
    INDEXED --> FAILED
    QUIZ_READY --> FAILED
```

Any transition that is not listed raises `InvalidTransition`. A workflow can take at most 12 steps.
Every transition is written to `agent_runs` with `kind="transition"`.

## Design decisions

| Decision | Why |
|---|---|
| A deterministic orchestrator, not agents calling each other | It is predictable, testable and easy to explain. |
| SQLite and a NumPy vector store | No server is needed. The data stays on the student's machine. |
| Embeddings stored in the database and keyed by model | Re-indexing is never needed after a restart. Changing the model re-embeds lazily. |
| Offline mode (extractive agents and hashing embeddings) | The demo works with no API key, no internet and no cost, and it is clearly labelled. |
| MCQ and true/false graded in Python | These grades are deterministic, free and cannot be gamed by prompt injection. |
| References resolved from the database | The model cannot fabricate a page number, quote or chunk id. |
