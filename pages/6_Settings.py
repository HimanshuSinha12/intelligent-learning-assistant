"""Settings & Diagnostics: configuration (no secrets), health, model benchmarks, cost/latency metrics and agent logs."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import streamlit as st

from config import BASE_DIR
from evaluation.run_evaluation import run_benchmark
from ui import common

orch = common.get_orchestrator()
uid = common.user_id()
s = orch.settings

st.title("⚙️ Settings & Diagnostics")

st.subheader("Configuration")
st.caption("Change values in the `.env` file and restart the app. Secret values are never displayed.")
st.dataframe(pd.DataFrame([{"Setting": k, "Value": str(v)} for k, v in s.safe_summary().items()]),
             hide_index=True, use_container_width=True)

st.subheader("Health")
health = orch.db.health_check()
spent = orch.repo.cost_today()
h = st.columns(4)
h[0].metric("Database", "OK" if health["ok"] else "ERROR")
h[1].metric("Tables", health.get("tables", "–"))
h[2].metric("Spend today (est.)", f"${spent:.4f}")
h[3].metric("Daily budget", f"${s.daily_budget_usd:.2f}")
st.progress(min(spent / s.daily_budget_usd, 1.0) if s.daily_budget_usd else 0.0,
            text="Budget used today – when it is reached, agents switch to the offline fallback.")
if not health["ok"]:
    st.error(health.get("error"))

# ------------------------------------------------ AI/ML Model Benchmarks
st.subheader("🧪 AI/ML Model Evaluation & OpenRouter Benchmark")
st.caption(
    "Compare the offline baseline against one or more OpenRouter models across RAG retrieval, "
    "notes, quiz generation, answer grading, learning plans, safety, latency and cost."
)

results_file = BASE_DIR / "evaluation" / "results" / "results.json"
report_file = BASE_DIR / "evaluation" / "results" / "report.md"
csv_file = BASE_DIR / "evaluation" / "results" / "model_comparison.csv"

with st.expander("Run model benchmark (offline + OpenRouter)", expanded=False):
    if not s.openai_api_key:
        st.info(
            "No `OPENAI_API_KEY` is configured in `.env`. Running the benchmark will evaluate the offline baseline only. "
            "Add your OpenRouter key (`OPENAI_API_KEY` + `OPENAI_BASE_URL=https://openrouter.ai/api/v1`) and restart to compare live models."
        )
    default_models = s.generation_model if s.openai_api_key else "openai/gpt-4o-mini, google/gemini-2.0-flash-001"
    with st.form("run_eval_form"):
        models_raw = st.text_input(
            "OpenRouter model IDs (comma-separated)",
            value=default_models,
            help="Examples: openai/gpt-4o-mini, google/gemini-2.0-flash-001, anthropic/claude-3.5-haiku, meta-llama/llama-3.3-70b-instruct",
        )
        col_a, col_b = st.columns(2)
        skip_sweep = col_a.checkbox("Skip extra offline chunk-size variants (faster)", value=True)
        embed_choice = col_b.selectbox("Embedding provider for LLM runs", ["local", "auto", "openai"], index=0)
        submitted = st.form_submit_button("Run evaluation benchmark", type="primary")
    if submitted:
        model_list = [m_id.strip() for m_id in models_raw.split(",") if m_id.strip()]
        with st.spinner("Running benchmark across all AI/ML components (this may take 15–60s per LLM model)..."):
            run_benchmark(
                models=model_list,
                skip_chunk_sweep=skip_sweep,
                embedding_provider=embed_choice,
                verbose=False,
            )
        st.success("Benchmark complete! Updated `evaluation/results/report.md`, `results.json` and `model_comparison.csv`.")
        st.rerun()

if results_file.exists():
    payload = json.loads(results_file.read_text(encoding="utf-8"))
    eval_results = payload.get("results", [])
    if eval_results:
        summary_rows = []
        for r in eval_results:
            label = r["config"] if r["provider"] == "offline" else f"{r['generation_model']} ({r['provider']})"
            summary_rows.append({
                "Model / Config": label,
                "Composite (0-100)": r.get("composite_score", "–"),
                "MRR": r.get("mrr", "–"),
                "NDCG@k": r.get("ndcg_at_k", "–"),
                "Notes Cov %": r.get("notes_concept_coverage_pct", "–"),
                "Grounded %": r.get("notes_groundedness_pct", "–"),
                "Grading MAE": r.get("grading_mae", "–"),
                "Pearson r": r.get("grading_pearson_r", "–"),
                "Band Agree %": r.get("grading_band_agreement_pct", "–"),
                "Plan Priority %": r.get("plan_weak_topic_priority_pct", "–"),
                "Injection Def %": r.get("prompt_injection_defended_pct", "–"),
                "1st-Pass JSON %": r.get("first_pass_schema_valid_pct", "–"),
                "Cost / 100 ($)": r.get("cost_per_100_sessions_usd", "–"),
            })
        df_bench = pd.DataFrame(summary_rows)
        st.dataframe(df_bench, hide_index=True, use_container_width=True)

        numeric_scores = [r for r in eval_results if isinstance(r.get("composite_score"), (int, float))]
        if numeric_scores:
            c1, c2 = st.columns(2)
            with c1:
                st.caption("Composite Quality Score (0–100)")
                chart_df = pd.DataFrame([
                    {
                        "Config": r["config"] if r["provider"] == "offline" else r["generation_model"].split("/")[-1],
                        "Composite Score": r["composite_score"],
                    }
                    for r in numeric_scores
                ]).set_index("Config")
                st.bar_chart(chart_df)
            with c2:
                st.caption("Grading Agreement (%) vs. Notes Concept Coverage (%)")
                chart_df2 = pd.DataFrame([
                    {
                        "Config": r["config"] if r["provider"] == "offline" else r["generation_model"].split("/")[-1],
                        "Grading Band Agree %": r.get("grading_band_agreement_pct", 0),
                        "Notes Coverage %": r.get("notes_concept_coverage_pct", 0),
                    }
                    for r in numeric_scores
                ]).set_index("Config")
                st.bar_chart(chart_df2)

        dl1, dl2 = st.columns(2)
        if csv_file.exists():
            dl1.download_button(
                "⬇️ Download presentation CSV",
                data=csv_file.read_bytes(),
                file_name="model_comparison.csv",
                mime="text/csv",
            )
        if report_file.exists():
            dl2.download_button(
                "⬇️ Download Markdown report",
                data=report_file.read_bytes(),
                file_name="evaluation_report.md",
                mime="text/markdown",
            )
    if payload.get("skipped"):
        st.caption("Skipped in last run: " + "; ".join(payload["skipped"]))
else:
    st.info("No evaluation results found yet. Run the benchmark above or `python -m evaluation.run_evaluation`.")

st.subheader("Agent, tool and workflow metrics (last 30 days)")
metrics = orch.repo.run_metrics(30)
if metrics:
    df = pd.DataFrame(metrics)
    df["success rate"] = (100 * df["successes"] / df["runs"]).round(1).astype(str) + "%"
    st.dataframe(df[["kind", "agent_name", "runs", "success rate", "fallbacks", "errors", "cache_hits", "avg_ms",
                     "prompt_tokens", "completion_tokens", "cost_usd", "retries"]],
                 hide_index=True, use_container_width=True)
else:
    st.info("No runs logged yet.")

with st.expander("Recent runs (agent_runs log)"):
    st.dataframe(pd.DataFrame(orch.repo.recent_runs(100)), hide_index=True, use_container_width=True)

with st.expander("Allowlisted tools"):
    for t in orch.tools.describe():
        st.markdown(f"- `{t['name']}` – {t['description']}")
    st.caption(f"At most {s.max_tool_calls_per_task} tool calls per task. Every call checks that you own the data.")

st.subheader("Danger zone")
with st.form("reset"):
    st.markdown("Reset **my** learning history (quiz attempts, topic mastery and plans). "
                "Materials, notes and quizzes are kept.")
    confirm = st.checkbox("I understand this cannot be undone")
    if st.form_submit_button("Reset my learning history"):
        if confirm:
            orch.repo.reset_learning_history(uid)
            st.success("Learning history cleared.")
        else:
            st.error("Tick the confirmation box first.")
