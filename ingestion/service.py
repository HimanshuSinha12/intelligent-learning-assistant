"""Ingestion service: validate → extract → clean → hash. Produces a ready-to-index document."""
from __future__ import annotations

import hashlib
from ingestion.video_loader import load_video, load_youtube_audio
from dataclasses import dataclass, field
from typing import List, Optional

from config import Settings
from ingestion.docx_loader import load_docx
from ingestion.models import ExtractedDocument, IngestionError, Segment
from ingestion.pdf_loader import load_pdf
from ingestion.text_cleaner import detect_injection, normalize_text, remove_repeated_lines
from ingestion.text_loader import load_text, load_text_file
from ingestion.validators import validate_text_length, validate_title, validate_upload
from ingestion.youtube_transcript import load_youtube


@dataclass
class PreparedDocument:
    document: ExtractedDocument
    content_hash: str
    warnings: List[str] = field(default_factory=list)


def content_hash(text: str) -> str:
    """Hash of the normalised text, insensitive to case and whitespace, for duplicate detection."""
    canonical = " ".join(text.lower().split())
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class IngestionService:
    def __init__(self, settings: Settings):
        self.settings = settings

    # ---- extractors for each input type -----------------------------------
    def from_text(self, text: str, title: Optional[str] = None, is_transcript: bool = False) -> PreparedDocument:
        source_type = "transcript" if is_transcript else "text"
        doc = load_text(text or "", validate_title(title, "Pasted passage"), source_type=source_type)
        return self._prepare(doc)

    def from_upload(self, filename: str, data: bytes, title: Optional[str] = None) -> PreparedDocument:
        if filename.lower().endswith(".mp4"):
            max_size_mb = self.settings.max_video_mb
        elif filename.lower().endswith(".pdf"):
            max_size_mb = self.settings.max_pdf_mb
        else:
            max_size_mb = self.settings.max_upload_mb
        source_type = validate_upload(filename, len(data or b""), max_size_mb)
        title = validate_title(title, filename.rsplit(".", 1)[0])
        if source_type == "video":
            doc = load_video(data, filename, title)
        elif source_type == "pdf":
            doc = load_pdf(data, filename, title)
        elif source_type == "docx":
            doc = load_docx(data, filename, title)
        else:
            doc = load_text_file(data, filename, title)
        return self._prepare(doc)

    def from_youtube(self, url: str, title: Optional[str] = None, allow_audio: bool = False) -> PreparedDocument:
        title = validate_title(title, "") or None
        try:
            return self._prepare(load_youtube(url, title))
        except IngestionError:
            if not allow_audio:
                raise
            return self._prepare(load_youtube_audio(url, title, self.settings.max_video_mb))

    # ---- shared cleaning + validation ---------------------------------------
    def _prepare(self, doc: ExtractedDocument) -> PreparedDocument:
        segments = remove_repeated_lines(doc.segments)
        segments = [Segment(normalize_text(s.text), s.page, s.section) for s in segments]
        doc.segments = [s for s in segments if s.text]
        text = doc.full_text
        validate_text_length(text, self.settings.min_text_chars, self.settings.max_text_chars)

        warnings = []
        suspicious = detect_injection(text)
        if suspicious:
            warnings.append(
                "The material contains instruction-like phrases (e.g. "
                + "; ".join(f"'{s}'" for s in suspicious[:3])
                + "). They are treated as plain data and will not change how the assistant behaves."
            )
            doc.metadata["injection_flags"] = suspicious
        return PreparedDocument(doc, content_hash(text), warnings)


__all__ = ["IngestionService", "PreparedDocument", "IngestionError", "content_hash"]
