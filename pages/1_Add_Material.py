"""Add Material: upload a file, paste text/transcript, or import YouTube captions."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st

from ingestion.models import IngestionError, NonEducationalContentError
from ingestion.service import PreparedDocument
from ui import common

SAMPLES = Path(__file__).resolve().parent.parent / "sample_data"

orch = common.get_orchestrator()
uid = common.user_id()

st.title("📥 Add Material")
st.caption("Supported (educational content only): PDF, DOCX, TXT/MD, SRT/VTT transcripts, pasted text, MP4 recordings, and YouTube videos (captions or authorized audio transcription).")


@st.dialog("❌ Non-Educational Content Rejected")
def show_non_educational_popup(reason: str, category: str) -> None:
    st.error(reason)
    st.markdown(f"**Detected category:** `{category.replace('_', ' ')}`")
    st.info(
        "Only **educational content** can be uploaded (lecture notes, textbooks, academic PDFs/DOCX, "
        "study guides, technical tutorials, or educational YouTube/MP4 lectures). "
        "Please upload genuine learning material and try again."
    )
    if st.button("Got it", type="primary", use_container_width=True):
        st.rerun()


def ingest(make_doc) -> None:
    """Validate → extract → clean → educational check → chunk → embed, with friendly errors."""
    try:
        with st.spinner("Extracting, verifying educational content, chunking and indexing… Long videos may take a while."):
            prepared: PreparedDocument = make_doc()
            result = orch.ingest(uid, prepared)
    except NonEducationalContentError as exc:
        st.error(f"🚫 Upload rejected — only educational content is allowed: {exc.reason}")
        show_non_educational_popup(exc.reason, exc.category)
        return
    except IngestionError as exc:
        st.error(f"❌ {exc}")
        return
    except Exception as exc:  # e.g. embedding API unavailable
        st.error(f"❌ Could not index the material ({type(exc).__name__}). Please try again. Details: {exc}")
        return
    st.session_state["selected_content"] = result.content_id
    if result.duplicate:
        st.info(f"ℹ️ This material is already in your library (#{result.content_id}). Nothing was duplicated.")
    else:
        st.success(f"✅ Added **{prepared.document.title}** – {result.chunk_count} chunks indexed "
                   f"({len(prepared.document.full_text):,} characters).")
    for w in result.warnings:
        st.warning("🛡️ " + w)
    st.page_link("pages/2_My_Notes.py", label="Next: generate notes", icon="📒")


upload_tab, paste_tab, yt_tab, sample_tab = st.tabs(["📄 Upload file", "✍️ Paste text", "▶️ YouTube", "🧪 Sample material"])

with upload_tab:
    with st.form("upload"):
        file = st.file_uploader("Choose a file", type=["pdf", "docx", "txt", "md", "srt", "vtt", "mp4"])
        title = st.text_input("Title (optional)")
        if st.form_submit_button("Add file", type="primary") and file is not None:
            ingest(lambda: orch.ingestion.from_upload(file.name, file.getvalue(), title))

with paste_tab:
    with st.form("paste"):
        title = st.text_input("Title", placeholder="e.g. Lecture 3 – Photosynthesis")
        text = st.text_area("Paste a passage or a transcript", height=260)
        is_transcript = st.checkbox("This is a lecture/video transcript (remove timestamps and [Music] tags)")
        if st.form_submit_button("Add text", type="primary"):
            ingest(lambda: orch.ingestion.from_text(text, title, is_transcript))

with yt_tab:
    st.markdown("Existing captions are preferred. If unavailable, authorized audio can be downloaded and transcribed locally.")
    with st.form("yt"):
        url = st.text_input("YouTube URL", placeholder="https://www.youtube.com/watch?v=…")
        title = st.text_input("Title (optional)", key="yt_title")
        allow_audio = st.checkbox("I have permission to download and transcribe this video if captions are unavailable.")
        if st.form_submit_button("Import video", type="primary"):
            ingest(lambda: orch.ingestion.from_youtube(url, title, allow_audio=allow_audio))

with sample_tab:
    st.markdown("Original sample material shipped with the project – handy for a live demo.")
    files = sorted(p for p in SAMPLES.glob("*") if p.suffix.lower() in {".pdf", ".docx", ".txt", ".md", ".srt", ".vtt"})
    if not files:
        st.info("No sample files found in `sample_data/`.")
    for p in files:
        c1, c2 = st.columns([4, 1])
        c1.markdown(f"**{p.name}**  ·  {p.stat().st_size / 1024:.1f} KB")
        if c2.button("Add", key=f"sample_{p.name}"):
            ingest(lambda p=p: orch.ingestion.from_upload(p.name, p.read_bytes(), p.stem.replace("_", " ").title()))

st.divider()
st.subheader("📚 My library")
contents = orch.repo.list_contents(uid)
if not contents:
    st.info("Your library is empty.")
else:
    st.dataframe(
        pd.DataFrame([{"#": c["id"], "Title": c["title"], "Type": c["source_type"], "Characters": c["char_count"],
                       "Pages": c["page_count"] or "–", "Chunks": c["chunk_count"],
                       "Added": c["created_at"][:16].replace("T", " ")} for c in contents]),
        hide_index=True, use_container_width=True,
    )
    chosen = common.pick_content("inspect_content", "Inspect the chunks of")
    if chosen:
        for ch in orch.repo.get_chunks(chosen["id"])[:30]:
            where = " · ".join(x for x in [f"p.{ch['page_start']}" if ch["page_start"] else "", ch["section"] or ""] if x)
            with st.expander(f"Chunk {ch['id']} – {ch['token_count']} tokens {('· ' + where) if where else ''}"):
                st.text(ch["text"])
