"""Run the evaluation and write evaluation/results/{results.json,report.md}.

    python -m evaluation.run_evaluation

Each configuration runs on a fresh temporary database. Every number in the report is
measured by this script; nothing is typed in by hand. The OpenAI configuration only
runs when OPENAI_API_KEY is set, otherwise it is reported as "not run".
"""
from __future__ import annotations

import json
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean, median

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agents.question_agent import InsufficientEvidence  # noqa: E402
from config import get_settings  # noqa: E402
from database.connection import Database  # noqa: E402
from evaluation import metrics as m  # noqa: E402
from orchestration.orchestrator import Orchestrator  # noqa: E402
from orchestration.schemas import EvaluationInput, Question, QuizOutput  # noqa: E402

DATASET = ROOT / "evaluation" / "test_dataset" / "dataset.json"
SAMPLES = ROOT / "sample_data"
OUT = ROOT / "evaluation" / "results"

CONFIGS = [
    {"name": "baseline-800/120-k5", "chunk_size_tokens": 800, "chunk_overlap_tokens": 120, "top_k": 5},
    {"name": "small-400/60-k3", "chunk_size_tokens": 400, "chunk_overlap_tokens": 60, "top_k": 3},
    {"name": "tiny-150/30-k3", "chunk_size_tokens": 150, "chunk_overlap_tokens": 30, "top_k": 3},
]


def notes_text(notes) -> str:
    parts = [notes.summary] + [b for s in notes.sections for b in s.bullets] + [s.heading for s in notes.sections]
    parts += [f"{t.term} {t.definition}" for t in notes.key_terms]
    return " ".join(parts)


def run_config(cfg: dict, data: dict, provider: str) -> dict:
    tmp = tempfile.mkdtemp()
    overrides = {k: v for k, v in cfg.items() if k != "name"}
    if provider == "offline":
        overrides.update(llm_provider="offline", embedding_provider="local")
    s = get_settings(database_path=f"{tmp}/eval.db", **overrides)
    orch = Orchestrator(s, Database(s.database_path))
    uid = orch.repo.create_user("evaluator", "Evaluator", "eval1234")

    recall, rr, coverage, grounded, schema_ok, q_grounded, chunk_counts = [], [], [], [], [], [], []
    pred, gold, grading_rows, refused, timings = [], [], [], [], {}
    cache_hits = cache_lookups = 0
    ids = {}

    for src in data["sources"]:
        path = SAMPLES / src["file"]
        t0 = time.perf_counter()
        ing = orch.ingest(uid, orch.ingestion.from_upload(src["file"], path.read_bytes()))
        timings.setdefault("ingest_ms", []).append((time.perf_counter() - t0) * 1000)
        ids[src["file"]] = ing.content_id
        chunk_counts.append(ing.chunk_count)
        source_text = orch.repo.get_content(uid, ing.content_id)["clean_text"]

        for item in src["retrieval"]:
            t0 = time.perf_counter()
            hits = orch.retriever.retrieve(uid, ing.content_id, item["query"], s.top_k)
            timings.setdefault("retrieve_ms", []).append((time.perf_counter() - t0) * 1000)
            texts = [h.text for h in hits]
            recall.append(m.recall_at_k(texts, item["relevant_phrase"], s.top_k))
            rr.append(m.reciprocal_rank(texts, item["relevant_phrase"]))

        t0 = time.perf_counter()
        notes = orch.generate_notes(uid, ing.content_id).notes
        timings.setdefault("notes_ms", []).append((time.perf_counter() - t0) * 1000)
        coverage.append(m.concept_coverage(notes_text(notes), src["notes_concepts"]))
        bullets = [b for sec in notes.sections for b in sec.bullets] + [t.definition for t in notes.key_terms]
        grounded.append(m.groundedness(bullets, source_text))
        cache_lookups += 1
        cache_hits += int(orch.generate_notes(uid, ing.content_id).cached)

        t0 = time.perf_counter()
        try:
            quiz = orch.generate_quiz(uid, ing.content_id, question_count=6,
                                      question_types=["mcq", "true_false", "short_answer", "conceptual"]).quiz
            timings.setdefault("quiz_ms", []).append((time.perf_counter() - t0) * 1000)
            QuizOutput.model_validate(quiz.model_dump())
            schema_ok.append(1.0)
            q_grounded += [1.0 if q.source_references else 0.0 for q in quiz.questions]
        except Exception:
            schema_ok.append(0.0)

        for g in src["grading"]:
            q = Question(question_id="g", question_type="short_answer", question_text=g["question"],
                         expected_answer=g["expected"], topic="eval")
            ev = orch.evaluation_agent.run(EvaluationInput(question=q, student_answer=g["answer"]), user_id=uid)
            pred.append(ev.score / ev.max_score)
            gold.append(g["human_score"])
            grading_rows.append({"answer": g["answer"], "human": g["human_score"], "system": round(pred[-1], 2),
                                 "method": ev.method, "needs_review": ev.needs_review})

    for u in data["unanswerable_topics"]:
        cid = ids[u["file"]]
        notes = orch.generate_notes(uid, cid, topic=u["topic"]).notes
        try:
            orch.generate_quiz(uid, cid, topic=u["topic"])
            quiz_refused = False
        except InsufficientEvidence:
            quiz_refused = True
        refused.append(1.0 if notes.evidence_status == "insufficient" and quiz_refused else 0.0)

    runs = [r for r in orch.repo.run_metrics(1) if r["kind"] == "agent"]
    total_runs = sum(r["runs"] for r in runs)
    return {
        "config": cfg["name"], "provider": provider, "embedding_model": orch.embedder.model_name,
        "generation_model": orch.notes_agent.model_label,
        "chunk_size": s.chunk_size_tokens, "overlap": s.chunk_overlap_tokens, "top_k": s.top_k,
        "avg_chunks_per_source": round(mean(chunk_counts), 2),
        "retrieval_queries": len(recall),
        "recall_at_k_pct": m.pct(recall), "mrr": round(mean(rr), 3),
        "notes_concept_coverage_pct": m.pct(coverage), "notes_groundedness_pct": m.pct(grounded),
        "quiz_schema_valid_pct": m.pct(schema_ok), "questions_with_citation_pct": m.pct(q_grounded),
        "grading_items": len(pred), "grading_mae": round(m.mean_absolute_error(pred, gold), 3),
        "grading_band_agreement_pct": m.pct([m.band_agreement([p], [g]) for p, g in zip(pred, gold)]),
        "unanswerable_correctly_refused_pct": m.pct(refused),
        "cache_hit_rate_on_repeat_pct": round(100 * cache_hits / cache_lookups, 1) if cache_lookups else 0.0,
        "agent_success_rate_pct": round(100 * sum(r["successes"] for r in runs) / total_runs, 1) if total_runs else 0.0,
        "median_latency_ms": {k: round(median(v), 1) for k, v in timings.items()},
        "estimated_cost_usd": round(sum(r["cost_usd"] or 0 for r in runs), 5),
        "tokens": {"prompt": sum(r["prompt_tokens"] or 0 for r in runs),
                   "completion": sum(r["completion_tokens"] or 0 for r in runs)},
        "grading_detail": grading_rows,
    }


def write_report(results: list, skipped: list) -> str:
    lines = [
        "# Evaluation report", "",
        f"Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} by `python -m evaluation.run_evaluation`.",
        "", "All numbers below were measured by the script on the labelled dataset in "
        "`evaluation/test_dataset/dataset.json` (4 sources, "
        f"{results[0]['retrieval_queries']} retrieval queries, {results[0]['grading_items']} human-graded answers).",
        "The dataset is small and was written by the project author, so treat the numbers as a sanity check, "
        "not as a benchmark.", "",
        "## Configuration comparison", "",
        "| Metric | " + " | ".join(r["config"] + f" ({r['provider']})" for r in results) + " |",
        "|---|" + "---|" * len(results),
    ]
    rows = [
        ("Avg chunks per source", "avg_chunks_per_source"), ("Recall@k (%)", "recall_at_k_pct"), ("MRR", "mrr"),
        ("Notes concept coverage (%)", "notes_concept_coverage_pct"), ("Notes groundedness (%)", "notes_groundedness_pct"),
        ("Quiz schema valid (%)", "quiz_schema_valid_pct"), ("Questions with citation (%)", "questions_with_citation_pct"),
        ("Grading MAE vs human (0-1)", "grading_mae"), ("Grading band agreement (%)", "grading_band_agreement_pct"),
        ("Unanswerable topics refused (%)", "unanswerable_correctly_refused_pct"),
        ("Cache hit rate on repeat (%)", "cache_hit_rate_on_repeat_pct"), ("Agent success rate (%)", "agent_success_rate_pct"),
        ("Estimated cost (USD)", "estimated_cost_usd"),
    ]
    for label, key in rows:
        lines.append(f"| {label} | " + " | ".join(str(r[key]) for r in results) + " |")
    for key in ("ingest_ms", "retrieve_ms", "notes_ms", "quiz_ms"):
        lines.append(f"| Median {key.replace('_ms', '')} latency (ms) | "
                     + " | ".join(str(r["median_latency_ms"].get(key, "–")) for r in results) + " |")
    if skipped:
        lines += ["", "**Not run:** " + "; ".join(skipped)]
    base = results[0]
    lines += ["", "## Grading agreement detail (baseline)", "", "| Student answer | Human | System | Method | Review flag |",
              "|---|---|---|---|---|"]
    for g in base["grading_detail"]:
        lines.append(f"| {g['answer'][:70]} | {g['human']} | {g['system']} | {g['method']} | {g['needs_review']} |")
    lines += ["", "## How to read this", "",
              "* **Recall@k**: share of questions where a chunk containing the answer passage was in the top-k results.",
              "* **Concept coverage**: share of expected key concepts that appear in the generated notes.",
              "* **Groundedness**: share of note bullets/definitions whose content words mostly appear in the source.",
              "* **Grading agreement**: system score vs. the author's human score, by band (correct ≥0.75, partial ≥0.25).",
              "* **Unanswerable refused**: topics absent from the material must give 'insufficient evidence' and no quiz.",
              "* In offline mode the generator is extractive, so groundedness is expected to be near 100% by design; "
              "the interesting comparison is retrieval and grading. Run again with an API key to evaluate the LLM.",
              "* Latency is wall-clock on the machine that ran the script; cost is estimated from configured prices.", ""]
    return "\n".join(lines)


def main() -> None:
    data = json.loads(DATASET.read_text())
    env = get_settings()
    results, skipped = [], []
    for cfg in CONFIGS:
        print(f"running {cfg['name']} (offline) ...", flush=True)
        results.append(run_config(cfg, data, "offline"))
    if env.resolved_llm_provider() != "offline":
        print("running baseline with configured LLM ...", flush=True)
        results.append(run_config({**CONFIGS[0], "name": "baseline-800/120-k5"}, data, env.resolved_llm_provider()))
    else:
        skipped.append("Offline configuration (no LLM endpoint configured) – no LLM numbers are reported")
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "results.json").write_text(json.dumps({"results": results, "skipped": skipped}, indent=2))
    report = write_report(results, skipped)
    (OUT / "report.md").write_text(report)
    print(report)


if __name__ == "__main__":
    main()
