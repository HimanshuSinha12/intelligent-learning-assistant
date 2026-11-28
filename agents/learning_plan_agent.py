"""Agent 4 – Personalized Learning Plan Agent: performance memory → prioritised study plan."""
from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import List

from agents.base_agent import BaseAgent, resolve_refs
from orchestration.schemas import LearningPlanInput, LearningPlanOutput, PlanTask, RetrievedChunk

WEAK, STRONG = 0.6, 0.8


def data_sufficiency(inp: LearningPlanInput) -> str:
    answered = sum(t.attempts for t in inp.topic_stats)
    if answered == 0:
        return "insufficient"
    return "limited" if answered < 5 else "sufficient"


class LearningPlanAgent(BaseAgent[LearningPlanInput, LearningPlanOutput]):
    name = "learning_plan_agent"
    prompt_file = "learning_plan_prompt.md"
    output_model = LearningPlanOutput

    def skip_llm(self, inp: LearningPlanInput) -> bool:
        return data_sufficiency(inp) == "insufficient"  # never personalise without evidence

    def build_user_message(self, inp: LearningPlanInput) -> str:
        stats = [
            {"topic": t.topic, "answers": t.attempts, "average_score": round(t.average_score, 2),
             "last_score": round(t.last_score, 2), "mastery": round(t.mastery, 2),
             "missed_concepts": dict(sorted(t.missed_concepts.items(), key=lambda x: -x[1])[:5])}
            for t in inp.topic_stats
        ]
        hints = {topic: [{"chunk_id": r.chunk_id, "where": r.label()} for r in refs]
                 for topic, refs in inp.source_hints.items()}
        return (
            f"student_id: {inp.student_id}\nToday: {date.today().isoformat()}\n"
            f"Available minutes per day: {inp.available_minutes_per_day or 'not specified'}\n"
            f"Recent quiz scores (%, oldest→newest): {inp.recent_scores[-10:]}\n"
            f"Learning objectives: {inp.learning_objectives or 'not specified'}\n\n"
            f"Topic statistics:\n{json.dumps(stats, indent=1)}\n\n"
            f"Source sections available per topic:\n{json.dumps(hints, indent=1)}\n\nReturn the plan JSON now."
        )

    def postprocess(self, out: LearningPlanOutput, inp: LearningPlanInput) -> LearningPlanOutput:
        known = {t.topic.lower(): t.topic for t in inp.topic_stats}
        hint_chunks = {
            r.chunk_id: RetrievedChunk(chunk_id=r.chunk_id, content_id=0, chunk_index=0, text=r.quote,
                                       source_title=r.source_title, page=r.page, section=r.section)
            for refs in inp.source_hints.values() for r in refs
        }
        tasks = []
        for task in out.tasks:
            if inp.topic_stats and task.topic.lower() not in known and task.topic != "Getting started":
                continue  # drop tasks about topics with no evidence
            task.topic = known.get(task.topic.lower(), task.topic)
            task.source_references = resolve_refs(task.source_references, list(hint_chunks.values())) \
                or inp.source_hints.get(task.topic, [])[:2]
            tasks.append(task)
        for i, task in enumerate(tasks, start=1):
            task.task_id, task.status = f"t{i}", "pending"
        out.tasks = tasks
        out.student_id = inp.student_id
        out.plan_id = uuid.uuid4().hex
        out.generated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        out.data_sufficiency = data_sufficiency(inp)  # type: ignore[assignment]
        out.strengths = [s for s in out.strengths if any(k in s.lower() for k in known)] or out.strengths
        try:
            if out.next_review_date:
                date.fromisoformat(out.next_review_date)
        except ValueError:
            out.next_review_date = (date.today() + timedelta(days=2)).isoformat()
        if out.data_sufficiency == "limited" and not out.overall_summary.startswith("Early estimate"):
            out.overall_summary = "Early estimate (few answers so far): " + out.overall_summary
        return out

    # ------------------------------------------------------------------ offline
    def offline(self, inp: LearningPlanInput) -> LearningPlanOutput:
        if data_sufficiency(inp) == "insufficient":
            return LearningPlanOutput(
                student_id=inp.student_id,
                overall_summary=(
                    "There is not enough performance data yet to personalise a plan. "
                    "Complete at least one practice quiz and the plan will be built from your results."
                ),
                tasks=[PlanTask(topic="Getting started", recommended_action="Generate notes and take a practice quiz",
                                reason="No quiz answers have been recorded yet.", estimated_minutes=15,
                                priority="high")],
                data_sufficiency="insufficient",
            )

        stats = sorted(inp.topic_stats, key=lambda t: t.mastery)
        weak = [t for t in stats if t.mastery < WEAK]
        strong = [t for t in stats if t.mastery >= STRONG]
        middle = [t for t in stats if WEAK <= t.mastery < STRONG]
        tasks: List[PlanTask] = []

        for t in weak:
            refs = inp.source_hints.get(t.topic, [])[:2]
            evidence = f"Mastery {t.mastery:.0%} after {t.attempts} answer(s); last score {t.last_score:.0%}."
            high = t.mastery < 0.4
            tasks.append(PlanTask(
                topic=t.topic, recommended_action=f"Re-read the cited source section and your notes on {t.topic}.",
                reason=evidence, source_references=refs, estimated_minutes=15 if high else 10,
                priority="high" if high else "medium",
            ))
            missed = [c for c, _ in sorted(t.missed_concepts.items(), key=lambda x: -x[1]) if c.lower() != t.topic.lower()][:3]
            if missed:
                tasks.append(PlanTask(
                    topic=t.topic,
                    recommended_action="Write a 3-sentence explanation in your own words of: " + ", ".join(missed),
                    reason="These ideas were missing from your answers: "
                           + ", ".join(f"{c} (×{t.missed_concepts[c]})" for c in missed),
                    source_references=refs, estimated_minutes=10, priority="high" if high else "medium",
                ))
            tasks.append(PlanTask(
                topic=t.topic, recommended_action=f"Retake a practice quiz on {t.topic} to check your progress.",
                reason="Re-testing soon after revision strengthens memory (retrieval practice).",
                source_references=refs, estimated_minutes=10, priority="medium",
            ))
        for t in middle:
            tasks.append(PlanTask(
                topic=t.topic, recommended_action=f"Quick review of the key terms for {t.topic}.",
                reason=f"Mastery {t.mastery:.0%}: good, but not yet secure.",
                source_references=inp.source_hints.get(t.topic, [])[:1], estimated_minutes=5, priority="low",
            ))
        if not tasks:
            tasks.append(PlanTask(
                topic=strong[0].topic if strong else "Review",
                recommended_action="Try a hard-difficulty quiz or add new material to keep progressing.",
                reason="All measured topics are at 80%+ mastery.", estimated_minutes=15, priority="low",
            ))

        if inp.available_minutes_per_day:  # keep the plan to about two days of study
            limit, total, kept = inp.available_minutes_per_day * 2, 0, []
            for task in sorted(tasks, key=lambda x: {"high": 0, "medium": 1, "low": 2}[x.priority]):
                if total + task.estimated_minutes <= limit or not kept:
                    kept.append(task)
                    total += task.estimated_minutes
            tasks = [t for t in tasks if t in kept]

        answered = sum(t.attempts for t in stats)
        avg = sum(t.average_score * t.attempts for t in stats) / answered
        trend = ""
        if len(inp.recent_scores) >= 2:
            delta = inp.recent_scores[-1] - inp.recent_scores[0]
            trend = f" Your quiz scores have {'improved' if delta > 0 else 'dropped' if delta < 0 else 'held steady'} " \
                    f"from {inp.recent_scores[0]:.0f}% to {inp.recent_scores[-1]:.0f}%."
        focus = ", ".join(t.topic for t in weak[:3])
        summary = (
            f"Based on {answered} answered question(s) across {len(stats)} topic(s), your average score is {avg:.0%}."
            + trend + (f" Focus first on: {focus}." if focus else " No weak topics right now – keep practising.")
        )
        days = 1 if any(t.mastery < 0.4 for t in weak) else 2 if weak else 4
        return LearningPlanOutput(
            student_id=inp.student_id, overall_summary=summary,
            strengths=[f"{t.topic} ({t.mastery:.0%} mastery)" for t in strong],
            topics_to_improve=[t.topic for t in weak], tasks=tasks,
            next_review_date=(date.today() + timedelta(days=days)).isoformat(),
        )
