# Security and responsible-AI controls

| Risk | Control | Where | Test |
|---|---|---|---|
| API key leakage | Keys are read only from `.env` or Streamlit secrets. `.env` is git-ignored, and the Settings page shows only "configured: yes/no". | `config.py` | – |
| Prompt injection in source material | Instruction-like phrases are detected and the user is warned. Chunks are wrapped in `<source_chunk>` delimiters, and closing tags are neutralised. The guardrail prompt says to treat chunks as data. | `ingestion/text_cleaner.py`, `prompts/guardrails.md` | `test_prompt_injection_is_flagged_and_neutralised` |
| Prompt injection in answers | Answers are wrapped in `<student_answer>`. MCQ and true/false are graded in Python. Scores are clamped. | `agents/evaluation_agent.py` | `test_student_answer_injection_cannot_change_grade` |
| Fabricated citations | References are resolved against the retrieved chunk ids, and quotes and pages come from the database. | `agents/base_agent.py::resolve_refs` | `test_llm_notes_fabricated_references_are_removed` |
| Hallucinated content | Retrieval threshold, the `insufficient` evidence status, and the AI disclaimer on every generated page. | agents, UI | `test_missing_topic_returns_insufficient_evidence` |
| Cross-student data access | Every repository read checks ownership. Tools receive the signed-in user id. | `database/repositories.py`, `tools/registry.py` | `test_students_cannot_see_each_others_data` |
| Unbounded agent behaviour | Tool allowlist with Pydantic arguments, at most 4 tool calls per task, at most 12 workflow steps, and bounded retries. | `tools/registry.py`, `orchestration/workflow_state.py` | `test_tool_call_limit_per_task`, `test_invalid_transitions_rejected` |
| Cost overrun | Daily budget check before every LLM call. | `agents/base_agent.py` | `test_budget_limit_blocks_llm_calls` |
| Malicious uploads | Extension allowlist, size limit, and graceful errors for corrupted files. | `ingestion/validators.py` | `test_unsupported_and_oversized_files_rejected` |
| Platform terms (YouTube) | Only published captions are read through the caption interface. The video is never downloaded. If captions fail, the user is asked to paste or upload a transcript. | `ingestion/youtube_transcript.py` | `test_youtube_captions_unavailable_asks_for_fallback` |
| Passwords | Salted PBKDF2-SHA256 hashes; plaintext is never stored. | `database/repositories.py` | `test_passwords_are_hashed` |

**Limitations.** This is a local single-machine prototype. The sign-in is suitable for a classroom demo, but it is not production authentication.
