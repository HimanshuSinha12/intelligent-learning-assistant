"""Shared Streamlit helpers: cached orchestrator, sign-in, source picker and rendering."""
from __future__ import annotations

from typing import List, Optional

import streamlit as st
import monitoring.mlflow_config
from orchestration.orchestrator import Orchestrator
from orchestration.schemas import NotesOutput, SourceReference

SOURCE_ICONS = {"pdf": "📕", "docx": "📘", "text": "📝", "transcript": "🎙️", "youtube": "▶️", "markdown": "📝"}


@st.cache_resource(show_spinner=False)
def get_orchestrator() -> Orchestrator:
    """One orchestrator (database, embedder, agents) per Streamlit server process."""
    return Orchestrator()


def current_user() -> Optional[dict]:
    return st.session_state.get("user")


def user_id() -> int:
    user = current_user()
    if not user:
        st.warning("Please sign in first.")
        st.stop()
    return int(user["id"])


def login_page() -> None:
    st.title("🎓 Intelligent Learning Assistant")
    st.caption("Turn your lecture material into cited notes, practice quizzes and a personal study plan.")
    repo = get_orchestrator().repo
    sign_in, register = st.tabs(["Sign in", "Create account"])
    with sign_in:
        with st.form("login"):
            username = st.text_input("Username")
            password = st.text_input("Password", type="password")
            if st.form_submit_button("Sign in", type="primary"):
                user = repo.authenticate(username, password)
                if user:
                    st.session_state["user"] = user
                    st.rerun()
                st.error("Unknown username or wrong password.")
    with register:
        with st.form("register"):
            username = st.text_input("Choose a username")
            display = st.text_input("Display name")
            password = st.text_input("Password (min. 4 characters)", type="password")
            if st.form_submit_button("Create account", type="primary"):
                try:
                    uid = repo.create_user(username, display or username, password)
                    st.session_state["user"] = {"id": uid, "username": username.lower(), "display_name": display or username}
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))
    st.info("Tip for the demo: create any account, e.g. **student1** / **demo1234**. "
            "Each account only ever sees its own materials and progress.")


def sidebar_user() -> None:
    user = current_user()

    if not user:
        return

    with st.sidebar:
        st.markdown(f"**👤 {user['display_name']}**")
        st.caption(f"@{user['username']}")

        mode = get_orchestrator().settings.resolved_llm_provider()

        if mode == "offline":
            st.caption("🟡 Offline demo mode")
        else:
            st.caption(
                f"🟢 LLM mode – "
                f"{get_orchestrator().settings.generation_model}"
            )

        st.divider()

        if st.button(
            "🚪 Log out",
            key="edusync_logout",
            use_container_width=True,
            type="primary"
        ):
            st.session_state.clear()
            st.rerun()


def ai_disclaimer() -> None:
    st.caption("⚠️ AI-generated study aid. Check important facts against the cited source sections.")


def pick_content(key: str, label: str = "Study material") -> Optional[dict]:
    """Select box over the signed-in student's own materials. Remembers the last choice."""
    contents = get_orchestrator().repo.list_contents(user_id())
    if not contents:
        st.info("You have not added any material yet.")
        st.page_link("pages/1_Add_Material.py", label="➕ Add material", icon="📥")
        return None
    ids = [c["id"] for c in contents]
    default = st.session_state.get("selected_content")
    index = ids.index(default) if default in ids else 0
    chosen = st.selectbox(
        label, contents, index=index, key=key,
        format_func=lambda c: f"{SOURCE_ICONS.get(c['source_type'], '📄')} {c['title']}  ({c['chunk_count']} chunks)",
    )
    st.session_state["selected_content"] = chosen["id"]
    return chosen


def render_refs(refs: List[SourceReference], label: str = "Sources") -> None:
    if not refs:
        return
    with st.expander(f"📎 {label} ({len(refs)})"):
        for r in refs:
            st.markdown(f"**{r.source_title or 'Source'}** — {r.label()}")
            if r.quote:
                st.caption(f"“{r.quote}”")


def ref_badges(refs: List[SourceReference]) -> str:
    return " ".join(f"`[{r.label()}]`" for r in refs)


def notes_to_markdown(notes: NotesOutput) -> str:
    def cite(refs: List[SourceReference]) -> str:
        return (" _(" + "; ".join(r.label() for r in refs) + ")_") if refs else ""

    lines = [f"# {notes.title}", "", notes.summary, ""]
    if notes.learning_objectives:
        lines += ["## Learning objectives", *[f"- {o}" for o in notes.learning_objectives], ""]
    for s in notes.sections:
        lines += [f"## {s.heading}{cite(s.source_references)}"]
        if s.explanation:
            lines += ["", s.explanation]
        lines += ["", *[f"- {b}" for b in s.bullets], ""]
    if notes.key_terms:
        lines += ["## Key terms", *[f"- **{k.term}** – {k.definition}{cite(k.source_references)}" for k in notes.key_terms], ""]
    if notes.examples:
        lines += ["## Examples", *[f"- {e}" for e in notes.examples], ""]
    if notes.important_points:
        lines += ["## Important points", *[f"- {p}" for p in notes.important_points], ""]
    if notes.source_references:
        lines += ["## Sources", *[f"- {r.source_title} – {r.label()}" for r in notes.source_references]]
    return "\n".join(lines)
