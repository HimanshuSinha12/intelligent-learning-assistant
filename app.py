"""Intelligent Learning Assistant – Streamlit entry point.

Run with:  streamlit run app.py
"""
from __future__ import annotations

import pandas as pd
import streamlit as st
from monitoring.prometheus_metrics import (
    start_metrics_server
)
from memory.progress_service import ProgressService
from ui import common

st.set_page_config(page_title="Intelligent Learning Assistant", page_icon="🎓", layout="wide")

@st.cache_resource
def initialize_metrics():
    return start_metrics_server()


initialize_metrics()

def dashboard() -> None:
    orch = common.get_orchestrator()
    uid = common.user_id()
    user = common.current_user()
    st.title(f"🎓 Welcome, {user['display_name']}")
    st.caption("Add material → generate cited notes → practise with a quiz → follow your personalised plan.")

    c = orch.repo.counts(uid)
    cols = st.columns(5)
    for col, (label, value) in zip(cols, [("Materials", c["contents"]), ("Notes", c["notes"]), ("Quizzes", c["quizzes"]),
                                          ("Attempts", c["attempts"]), ("Average score", f"{c['avg_score']}%")]):
        col.metric(label, value)

    snap = ProgressService(orch.repo).snapshot(uid)
    left, right = st.columns([3, 2])
    with left:
        st.subheader("📈 Topic mastery")
        if snap["topic_stats"]:
            df = pd.DataFrame([{"Topic": t.topic, "Mastery %": round(100 * t.mastery)} for t in snap["topic_stats"]])
            st.bar_chart(df.set_index("Topic"), horizontal=True)
        else:
            st.info("Take a practice quiz to see your mastery per topic.")
    with right:
        st.subheader("✅ Next study tasks")
        if snap["pending_tasks"]:
            for t in snap["pending_tasks"][:5]:
                st.markdown(f"- **{t.topic}** · {t.recommended_action} _({t.estimated_minutes} min, {t.priority})_")
            st.page_link("pages/5_Learning_Plan.py", label="Open learning plan", icon="🗺️")
        else:
            st.info("No pending tasks. Generate a learning plan after a quiz.")

    st.subheader("🚀 Quick start")
    steps = st.columns(4)
    steps[0].page_link("pages/1_Add_Material.py", label="1. Add material", icon="📥")
    steps[1].page_link("pages/2_My_Notes.py", label="2. Generate notes", icon="📒")
    steps[2].page_link("pages/3_Practice_Quiz.py", label="3. Take a quiz", icon="📝")
    steps[3].page_link("pages/5_Learning_Plan.py", label="4. Get a plan", icon="🗺️")

    recent = orch.repo.list_contents(uid)[:5]
    if recent:
        st.subheader("📚 Recent materials")
        st.dataframe(
            pd.DataFrame([{"Title": r["title"], "Type": r["source_type"], "Chunks": r["chunk_count"],
                           "Added": r["created_at"][:16].replace("T", " ")} for r in recent]),
            hide_index=True, use_container_width=True,
        )


if common.current_user() is None:
    nav = st.navigation([st.Page(common.login_page, title="Sign in", icon="🔐")])
else:
    common.sidebar_user()
    nav = st.navigation({
        "Home": [st.Page(dashboard, title="Dashboard", icon="🏠", default=True)],
        "Learn": [
            st.Page("pages/1_Add_Material.py", title="Add Material", icon="📥"),
            st.Page("pages/2_My_Notes.py", title="My Notes", icon="📒"),
            st.Page("pages/3_Practice_Quiz.py", title="Practice Quiz", icon="📝"),
        ],
        "Progress": [
            st.Page("pages/4_Performance.py", title="Performance", icon="📊"),
            st.Page("pages/5_Learning_Plan.py", title="Learning Plan", icon="🗺️"),
        ],
        "System": [st.Page("pages/6_Settings.py", title="Settings & Diagnostics", icon="⚙️")],
    })
nav.run()
