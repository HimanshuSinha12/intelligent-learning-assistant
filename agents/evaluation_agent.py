"""Agent 3 – Answer Evaluation Agent.

MCQ and true/false answers are scored deterministically in Python (no LLM call).
Short-answer and conceptual answers are graded by the LLM against the model answer
and source evidence, or by a transparent keyword-coverage heuristic in offline mode.
"""
from __future__ import annotations

from agents import text_utils as tu
from agents.base_agent import BaseAgent, format_chunks
from orchestration.schemas import EvaluationInput, EvaluationOutput

REVIEW_CONFIDENCE = 0.6  # below this, an evaluation is flagged for human review


def _norm(text: str) -> str:
    return " ".join(text.lower().strip().rstrip(".").split())


class EvaluationAgent(BaseAgent[EvaluationInput, EvaluationOutput]):
    name = "evaluation_agent"
    prompt_file = "evaluation_prompt.md"
    output_model = EvaluationOutput
    purpose = "evaluation"

    def skip_llm(self, inp: EvaluationInput) -> bool:
        objective = inp.question.question_type in ("mcq", "true_false")
        return objective or not inp.student_answer.strip()

    def build_user_message(self, inp: EvaluationInput) -> str:
        q = inp.question
        return (
            f"question_id: {q.question_id}\nQuestion type: {q.question_type}\nQuestion: {q.question_text}\n"
            f"Model answer / rubric: {q.expected_answer}\nmax_score: {inp.max_score}\n\n"
            f"Source evidence:\n{format_chunks(inp.chunks)}\n\n"
            f"<student_answer>\n{inp.student_answer[:3000]}\n</student_answer>\n\nReturn the evaluation JSON now."
        )

    def postprocess(self, out: EvaluationOutput, inp: EvaluationInput) -> EvaluationOutput:
        out.question_id = inp.question.question_id
        out.max_score = inp.max_score
        out.score = max(0.0, min(out.score, inp.max_score))
        allowed = {c.chunk_id for c in inp.chunks} | {r.chunk_id for r in inp.question.source_references}
        refs = [r for r in out.source_references if r.chunk_id in allowed]
        out.source_references = [r for r in inp.question.source_references if r.chunk_id in {x.chunk_id for x in refs}] \
            or list(inp.question.source_references)
        ratio = out.score / out.max_score
        inconsistent = (out.correctness == "correct" and ratio < 0.5) or (out.correctness == "incorrect" and ratio > 0.5)
        if out.evaluation_confidence < REVIEW_CONFIDENCE or inconsistent:
            out.needs_review = True
        return out

    # ------------------------------------------------------------------ offline
    def offline(self, inp: EvaluationInput) -> EvaluationOutput:
        q, answer, max_score = inp.question, inp.student_answer.strip(), inp.max_score
        base = dict(question_id=q.question_id, max_score=max_score, source_references=list(q.source_references))

        if not answer:
            return EvaluationOutput(
                score=0.0, correctness="unanswered", feedback="No answer was submitted for this question.",
                missing_concepts=[q.topic], suggested_improvement=f"Review the material on {q.topic} and try again.",
                evaluation_confidence=1.0, method="deterministic", **base,
            )

        if q.question_type in ("mcq", "true_false"):
            correct = _norm(answer) == _norm(q.expected_answer)
            feedback = ("Correct! " if correct else f"Not quite. The correct answer is '{q.expected_answer}'. ") + q.explanation
            return EvaluationOutput(
                score=max_score if correct else 0.0, correctness="correct" if correct else "incorrect",
                feedback=feedback.strip(), missing_concepts=[] if correct else [q.topic],
                suggested_improvement="" if correct else f"Re-read the cited source section on {q.topic}.",
                evaluation_confidence=1.0, method="deterministic", **base,
            )

        coverage, missing = tu.keyword_overlap(answer, q.expected_answer)
        score = round(coverage * max_score * 4) / 4  # quarter-point steps
        if coverage >= 0.75:
            correctness = "correct"
        elif coverage >= 0.3:
            correctness = "partially_correct"
        else:
            correctness = "incorrect"
        too_short = len(answer.split()) < 4
        feedback = (
            f"Your answer covers about {coverage:.0%} of the key ideas in the model answer. "
            f"Model answer: \"{q.expected_answer}\""
        )
        return EvaluationOutput(
            score=score, correctness=correctness, feedback=feedback, missing_concepts=missing[:5],
            suggested_improvement=("Try to mention: " + ", ".join(missing[:5])) if missing else "Well covered.",
            evaluation_confidence=0.5 if too_short else 0.55,
            needs_review=too_short or 0.3 <= coverage < 0.75,
            method="offline_heuristic", **base,
        )
