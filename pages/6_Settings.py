"""Settings & Diagnostics: configuration (no secrets), health, cost/latency metrics and agent logs."""
from __future__ import annotations

import pandas as pd
import streamlit as st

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
