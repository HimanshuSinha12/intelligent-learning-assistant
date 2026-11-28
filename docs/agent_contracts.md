# Agent contracts

All schemas are in `orchestration/schemas.py`. Every agent extends `BaseAgent` (`agents/base_agent.py`), which does the following:

1. Skips the LLM when there is no evidence or no provider.
2. Refuses to call the LLM once the daily budget is spent.
3. Calls the model in JSON mode, parses the reply and validates it with Pydantic.
4. Retries malformed output with the validation error as feedback. Retries are bounded by `LLM_MAX_RETRIES`.
5. Backs off on timeouts and rate limits. Auth errors are not retried.
6. Falls back to the offline implementation when every attempt fails (status `fallback`).
7. Logs status, latency, tokens, estimated cost, retries, schema validity and model to `agent_runs`.

| Agent | Input | Output | Rules |
|---|---|---|---|
| Notes | `NotesInput`: content_id, topic, depth, beginner_friendly, chunks | `NotesOutput`: title, summary, objectives, sections[], key_terms[], examples, important_points, references, evidence_status, confidence | References are resolved against the retrieved chunks only. Notes with no traceable reference become `partial`. With no chunks the status is `insufficient`. |
| Question | `QuizInput`: topic, difficulty, count (1–15), question types, chunks | `QuizOutput`: questions[] (type, text, options, expected answer, explanation, topic, references) | An MCQ needs 4 distinct options that include the answer. True/false answers must be True or False. Ungrounded questions are dropped. Raises `InsufficientEvidence` when no chunks were retrieved. |
| Evaluation | `EvaluationInput`: question, student_answer, cited chunks | `EvaluationOutput`: score, max_score, correctness, feedback, missing_concepts, improvement, confidence, needs_review, method | MCQ, true/false and blank answers are graded in Python. Scores are clamped. An inconsistent or low-confidence grade is flagged with `needs_review`. |
| Learning plan | `LearningPlanInput`: student_id, topic_stats, recent_scores, objectives, minutes/day, source_hints | `LearningPlanOutput`: summary, strengths, topics_to_improve, tasks[], next_review_date, data_sufficiency | Weak topics are ranked first. Tasks cite sources from earlier questions. With no history the plan says the data is `insufficient` and does not invent weaknesses. |

**Offline mode** (no API key): every agent has an `offline()` method.
- Notes and quizzes are built only from sentences that literally appear in the retrieved chunks.
- Short answers are graded by coverage of keywords from the model answer, and the grade is marked for review.
- Plans are rule-based and use mastery scores.
- The model label is `offline-extractive-v1`, and the sidebar shows "Offline demo mode".
