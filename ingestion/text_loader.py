"""Pasted text and .txt / .md / .srt / .vtt transcript files."""
from __future__ import annotations

import re
from typing import Optional

from ingestion.models import ExtractedDocument, IngestionError, Segment
from ingestion.text_cleaner import clean_transcript


def decode_bytes(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-16", "latin-1"):
        try:
            text = data.decode(encoding)
            if "\x00" not in text:
                return text
        except UnicodeDecodeError:
            continue
    raise IngestionError("Could not decode the text file. Please save it as UTF-8.")


def load_text(text: str, title: str, source_type: str = "text", filename: Optional[str] = None) -> ExtractedDocument:
    if source_type == "transcript":
        text = clean_transcript(text)
    return ExtractedDocument(source_type, title, [Segment(text=text)], upload_name=filename)


_TIMESTAMP = re.compile(r"^\s*\[?\(?\d{1,2}:\d{2}(?::\d{2})?", re.MULTILINE)


def looks_like_transcript(text: str) -> bool:
    return len(_TIMESTAMP.findall(text)) >= 3


def load_text_file(data: bytes, filename: str, title: str) -> ExtractedDocument:
    text = decode_bytes(data)
    is_caption_file = filename.lower().endswith((".srt", ".vtt"))
    source_type = "transcript" if is_caption_file or looks_like_transcript(text) else "text"
    return load_text(text, title, source_type=source_type, filename=filename)
