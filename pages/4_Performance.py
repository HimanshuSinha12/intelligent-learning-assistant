"""Performance: scores over time, topic mastery, repeated mistakes and low-confidence grades."""
from __future__ import annotations

import json

import pandas as pd
import streamlit as st

from memory.progress_service import ProgressService
from ui import common

orch = common.get_orchestrator()
uid = common.user_id()

st.title("📊 Performance")
snap = ProgressService(orch.repo).snapshot(uid)
attempts = snap["attempts"]
if not attempts:
    st.info("No quiz attempts yet. Take a practice quiz to see your performance here.")
    st.page_link("pages/3_Practice_Quiz.py", label="Take a quiz", icon="📝")
    st.stop()

c = st.columns(4)
c[0].metric("Attempts", len(attempts))
c[1].metric("Average score", f"{sum(a['percentage'] for a in attempts) / len(attempts):.1f}%")
c[2].metric("Latest score", f"{attempts[-1]['percentage']}%",
            delta=f"{attempts[-1]['percentage'] - attempts[-2]['percentage']:+.1f} pts" if len(attempts) > 1 else None)
c[3].metric("Topics tracked", len(snap["topic_stats"]))

left, right = st.columns(2)
with left:
    st.subheader("Score history")
    st.line_chart(pd.DataFrame({"Score %": [a["percentage"] for a in attempts]},
                               index=pd.RangeIndex(1, len(attempts) + 1, name="Attempt")))
with right:
    st.subheader("Mastery by topic")
    st.bar_chart(pd.DataFrame([{"Topic": t.topic, "Mastery %": round(100 * t.mastery)}
                               for t in snap["topic_stats"]]).set_index("Topic"), horizontal=True)

st.subheader("Topic details")
st.caption("Mastery is an exponential moving average of your answer scores (recent answers count more). "
           "Weak < 60%, strong ≥ 80%.")
st.dataframe(pd.DataFrame([{
    "Topic": t.topic, "Answers": t.attempts, "Average": f"{t.average_score:.0%}", "Last": f"{t.last_score:.0%}",
    "Mastery": f"{t.mastery:.0%}",
    "Status": "🔴 weak" if t.mastery < 0.6 else "🟢 strong" if t.mastery >= 0.8 else "🟡 developing",
    "Most missed": ", ".join(k for k, _ in sorted(t.missed_concepts.items(), key=lambda x: -x[1])[:3]),
} for t in snap["topic_stats"]]), hide_index=True, use_container_width=True)

if snap["repeated_mistakes"]:
    st.subheader("🔁 Repeated mistakes")
    st.markdown("\n".join(f"- **{k}** – missed {n}×" for k, n in list(snap["repeated_mistakes"].items())[:10]))

st.subheader("Attempt history")
labels = {a["id"]: f"#{a['id']} · {a['quiz_title']} · {a['percentage']}% · {a['submitted_at'][:16].replace('T', ' ')}"
          for a in reversed(attempts)}
chosen = st.selectbox("Open an attempt", list(labels), format_func=labels.get)
evals = orch.repo.get_attempt_evaluations(uid, chosen)
st.dataframe(pd.DataFrame([{
    "Question": e["question_id"], "Topic": e["topic"], "Your answer": e["student_answer"],
    "Score": f"{e['score']:g}/{e['max_score']:g}", "Result": e["correctness"], "Method": e["method"],
    "Missing": ", ".join(json.loads(e["missing_concepts"])),
} for e in evals]), hide_index=True, use_container_width=True)

review = orch.repo.evaluations_needing_review(uid)
if review:
    with st.expander(f"🔎 Low-confidence grades to double-check ({len(review)})"):
        for e in review[:20]:
            st.markdown(f"- **{e['topic']}** · score {e['score']:g}/{e['max_score']:g} · "
                        f"confidence {e['evaluation_confidence']:.0%} – _{e['student_answer'][:120]}_")
