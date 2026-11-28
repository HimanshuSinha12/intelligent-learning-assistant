"""Learning Plan: a personalised, evidence-based study plan built from quiz performance."""
from __future__ import annotations

import streamlit as st

from ui import common

orch = common.get_orchestrator()
uid = common.user_id()

st.title("🗺️ Learning Plan")
st.caption("Built from your own quiz results: weak topics first, each task explains *why* and links to the source.")

with st.form("plan_form"):
    minutes = st.slider("Study time available per day (minutes)", 10, 180, 45, step=5)
    if st.form_submit_button("✨ Generate / update my plan", type="primary"):
        with st.spinner("Analysing your performance…"):
            orch.generate_learning_plan(uid, minutes)
        st.rerun()

latest = orch.repo.latest_plan(uid)
if latest is None:
    st.info("No plan yet. Take at least one practice quiz, then generate your plan.")
    st.stop()
row, plan = latest
attempts_now = orch.repo.count_attempts(uid)
if attempts_now > row["based_on_attempts"]:
    st.warning(f"You have taken {attempts_now - row['based_on_attempts']} quiz(zes) since this plan was made – "
               "regenerate it to include your latest results.")

common.ai_disclaimer()
badge = {"sufficient": "🟢 enough data", "limited": "🟡 limited data (early estimate)",
         "insufficient": "🔴 not enough data yet"}[plan.data_sufficiency]
st.caption(f"Plan v{row['version']} · {badge} · based on {row['based_on_attempts']} attempt(s) · "
           f"generated {plan.generated_at[:16].replace('T', ' ')}")
st.markdown(f"#### {plan.overall_summary}")

c1, c2, c3 = st.columns(3)
c1.markdown("**💪 Strengths**\n\n" + ("\n".join(f"- {s}" for s in plan.strengths) or "_none yet_"))
c2.markdown("**🎯 Topics to improve**\n\n" + ("\n".join(f"- {t}" for t in plan.topics_to_improve) or "_none_"))
c3.markdown(f"**📅 Next review**\n\n{plan.next_review_date or '–'}")

done = sum(t.status == "done" for t in plan.tasks)
st.progress(done / len(plan.tasks) if plan.tasks else 0.0, text=f"{done}/{len(plan.tasks)} tasks done · "
            f"~{sum(t.estimated_minutes for t in plan.tasks)} min in total")

priority_icon = {"high": "🔴", "medium": "🟠", "low": "🟢"}
for t in plan.tasks:
    with st.container(border=True):
        left, right = st.columns([6, 1])
        left.markdown(f"{priority_icon[t.priority]} **{t.topic}** – {t.recommended_action}  \n"
                      f"_Why:_ {t.reason}  \n⏱️ {t.estimated_minutes} min")
        if t.source_references:
            left.caption("Read: " + common.ref_badges(t.source_references))
        checked = right.checkbox("Done", value=t.status == "done", key=f"task_{plan.plan_id}_{t.task_id}")
        if checked != (t.status == "done"):
            orch.repo.update_task_status(uid, plan.plan_id, t.task_id, "done" if checked else "pending")
            st.rerun()

history = orch.repo.list_plans(uid)
if len(history) > 1:
    with st.expander(f"Plan history ({len(history)} versions)"):
        for h in history:
            st.markdown(f"- v{h['version']} · {h['created_at'][:16].replace('T', ' ')} · "
                        f"based on {h['based_on_attempts']} attempt(s)")
