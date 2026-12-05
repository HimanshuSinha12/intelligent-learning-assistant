"""My Notes: generate, read, edit and download cited study notes."""
from __future__ import annotations

import streamlit as st

from orchestration.schemas import NotesOutput
from ui import common

orch = common.get_orchestrator()
uid = common.user_id()

st.title("📒 My Notes")
content = common.pick_content("notes_content")
if content is None:
    st.stop()

with st.form("notes_form"):
    c1, c2 = st.columns([3, 1])
    topic = c1.text_input("Topic (optional – leave empty for the whole document)", placeholder="e.g. Calvin cycle")
    beginner = c2.checkbox("Beginner friendly", value=True)
    depth = "brief"
    b1, b2 = st.columns(2)
    generate = b1.form_submit_button("✨ Generate notes", type="primary", use_container_width=True)
    regenerate = b2.form_submit_button("🔄 Regenerate (ignore cache)", use_container_width=True)

if generate or regenerate:
    with st.spinner("Retrieving evidence and writing notes…"):
        result = orch.generate_notes(uid, content["id"], topic, depth, beginner, force=regenerate)
    st.session_state["open_note"] = result.note_id
    if result.cached:
        st.toast("Served from cache – no model call needed.", icon="⚡")
    else:
        st.toast("Notes generated successfully.", icon="✅")

history = orch.repo.list_notes(uid, content["id"])
if not history:
    st.info("No notes yet for this material. Click **Generate notes**.")
    st.stop()

ids = [n["id"] for n in history]
open_id = st.session_state.get("open_note")
note_row = st.selectbox(
    "Saved notes", history, index=ids.index(open_id) if open_id in ids else 0,
    format_func=lambda n: f"{n['topic']} · {n['depth']} · v{n['version']} · {n['created_at'][:16].replace('T', ' ')}"
                          + (" · edited" if n["edited"] else ""),
)
note = orch.repo.get_note(uid, note_row["id"])
notes = NotesOutput.model_validate(note["data"])
markdown = note["edited_markdown"] or common.notes_to_markdown(notes)

common.ai_disclaimer()
status = {"supported": "🟢 Supported by the source", "partial": "🟡 Partially supported",
          "insufficient": "🔴 Insufficient evidence"}[notes.evidence_status]
st.caption(f"{status} · confidence {notes.confidence:.0%} · model `{note['model']}`")

if notes.evidence_status == "insufficient":
    st.warning(notes.summary)
    st.stop()

read_tab, edit_tab = st.tabs(["📖 Read", "✏️ Edit"])
with read_tab:
    if note["edited_markdown"]:
        st.info("Showing your edited version.")
        st.markdown(note["edited_markdown"])
    else:
        st.header(notes.title)
        st.markdown(notes.summary)
        if notes.learning_objectives:
            st.subheader("🎯 Learning objectives")
            st.markdown("\n".join(f"- {o}" for o in notes.learning_objectives))
        for s in notes.sections:
            st.subheader(s.heading)
            if s.explanation:
                st.markdown(s.explanation)
            st.markdown("\n".join(f"- {b}" for b in s.bullets))
            st.caption("Source: " + common.ref_badges(s.source_references))
        if notes.key_terms:
            st.subheader("🔑 Key terms")
            for k in notes.key_terms:
                st.markdown(f"**{k.term}** – {k.definition}  {common.ref_badges(k.source_references)}")
        if notes.examples:
            st.subheader("💡 Examples")
            st.markdown("\n".join(f"- {e}" for e in notes.examples))
        if notes.important_points:
            st.subheader("⭐ Important points")
            st.markdown("\n".join(f"- {p}" for p in notes.important_points))
        common.render_refs(notes.source_references, "All cited source sections")
with edit_tab:
    edited = st.text_area("Edit your notes (Markdown)", value=markdown, height=420)
    e1, e2 = st.columns(2)
    if e1.button("💾 Save edits", type="primary"):
        orch.repo.update_note_markdown(uid, note["id"], edited)
        st.success("Saved.")
        st.rerun()
    if e2.button("↩️ Restore generated version"):
        orch.repo.update_note_markdown(uid, note["id"], None)
        st.rerun()

st.download_button("⬇️ Download as Markdown", markdown, file_name=f"notes_{note['id']}.md", mime="text/markdown")
