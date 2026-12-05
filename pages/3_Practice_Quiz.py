"""Practice Quiz: generate a cited quiz, answer it, and get evaluated feedback."""
from __future__ import annotations

import streamlit as st

from agents.question_agent import InsufficientEvidence
from ui import common

orch = common.get_orchestrator()
uid = common.user_id()
TYPE_LABELS = {"mcq": "Multiple choice", "true_false": "True / False", "short_answer": "Short answer",
               "conceptual": "Conceptual"}

st.title("📝 Practice Quiz")
content = common.pick_content("quiz_content")
if content is None:
    st.stop()

with st.expander("⚙️ Create a new quiz", expanded=not orch.repo.list_quizzes(uid, content["id"])):
    with st.form("quiz_form"):
        c1, c2, c3 = st.columns([3, 1, 1])
        topic = c1.text_input("Topic (optional)", placeholder="Leave empty to cover the whole document")
        difficulty = c2.selectbox("Difficulty", ["easy", "medium", "hard"], index=1)
        count = c3.number_input("Questions", min_value=1, max_value=15, value=5)
        types = st.multiselect("Question types", list(TYPE_LABELS), default=["mcq", "true_false", "short_answer"],
                               format_func=TYPE_LABELS.get)
        b1, b2 = st.columns(2)
        go = b1.form_submit_button("✨ Generate quiz", type="primary", use_container_width=True)
        fresh = b2.form_submit_button("🔄 New questions (ignore cache)", use_container_width=True)
    if go or fresh:
        if not types:
            st.error("Pick at least one question type.")
        else:
            try:
                with st.spinner("Retrieving evidence and writing questions…"):
                    res = orch.generate_quiz(uid, content["id"], topic, difficulty, int(count), types, force=fresh)
                st.session_state["active_quiz"] = res.quiz_id
                st.session_state.pop("quiz_result", None)
                if res.cached:
                    st.toast("Served from cache – no model call needed.", icon="⚡")
                else:
                    st.toast("Quiz generated successfully.", icon="✅")
            except InsufficientEvidence as exc:
                st.warning(f"🔍 {exc} Try a different topic or leave the topic empty.")

quizzes = orch.repo.list_quizzes(uid, content["id"])
if not quizzes:
    st.info("No quizzes for this material yet.")
    st.stop()
ids = [q["id"] for q in quizzes]
active = st.session_state.get("active_quiz")
row = st.selectbox(
    "Quiz", quizzes, index=ids.index(active) if active in ids else 0,
    format_func=lambda q: f"{q['title']} · {q['difficulty']} · {q['question_count']} Qs · "
                          f"taken {q['attempt_count']}×",
)
if row["id"] != active:
    st.session_state["active_quiz"] = row["id"]
    st.session_state.pop("quiz_result", None)
_, quiz = orch.repo.get_quiz(uid, row["id"])
common.ai_disclaimer()

result = st.session_state.get("quiz_result")
if result is None or result.get("quiz_id") != quiz.quiz_id:
    with st.form(f"answers_{quiz.quiz_id}"):
        answers = {}
        for i, q in enumerate(quiz.questions, start=1):
            st.markdown(f"**Q{i}.** {q.question_text}")
            st.caption(f"{TYPE_LABELS[q.question_type]} · {q.difficulty} · topic: {q.topic}")
            if q.question_type in ("mcq", "true_false"):
                answers[q.question_id] = st.radio("Your answer", q.options, index=None, key=f"a_{quiz.quiz_id}_{i}",
                                                  label_visibility="collapsed") or ""
            else:
                answers[q.question_id] = st.text_area("Your answer", key=f"a_{quiz.quiz_id}_{i}",
                                                      label_visibility="collapsed")
            st.write("")
        if st.form_submit_button("📤 Submit answers", type="primary"):
            with st.spinner("Evaluating your answers…"):
                res = orch.submit_quiz(uid, quiz.quiz_id, answers)
            st.session_state["quiz_result"] = {"quiz_id": quiz.quiz_id, "result": res, "answers": answers}
            st.rerun()
else:
    res = result["result"]
    st.success(f"### Score: {res.score:g} / {res.max_score:g}  ({res.percentage}%)")
    icons = {"correct": "✅", "partially_correct": "🟡", "incorrect": "❌", "unanswered": "⚪"}
    for i, (q, ev) in enumerate(zip(quiz.questions, res.evaluations), start=1):
        with st.container(border=True):
            st.markdown(f"{icons[ev.correctness]} **Q{i}.** {q.question_text}")
            st.markdown(f"Your answer: _{result['answers'].get(q.question_id) or '(no answer)'}_ · "
                        f"score **{ev.score:g}/{ev.max_score:g}**")
            st.markdown(ev.feedback)
            if ev.missing_concepts and ev.correctness != "correct":
                st.caption("Missing: " + ", ".join(ev.missing_concepts))
            if ev.suggested_improvement and ev.correctness != "correct":
                st.caption("💡 " + ev.suggested_improvement)
            if ev.needs_review:
                st.caption(f"🔎 Low-confidence grade ({ev.evaluation_confidence:.0%}, {ev.method}) – flagged for review.")
            st.caption("Source: " + common.ref_badges(ev.source_references))
    c1, c2 = st.columns(2)
    if c1.button("🔁 Retake this quiz"):
        st.session_state.pop("quiz_result")
        st.rerun()
    c2.page_link("pages/5_Learning_Plan.py", label="Update my learning plan", icon="🗺️")
