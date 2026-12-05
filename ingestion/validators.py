"""Input validation for uploads, URLs and extracted text."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from ingestion.models import IngestionError

ALLOWED_EXTENSIONS = {".mp4": "video", ".pdf": "pdf", ".docx": "docx", ".txt": "text", ".md": "text", ".srt": "transcript", ".vtt": "transcript"}

_YT_PATTERNS = [
    r"^(?:https?://)?(?:www\.|m\.)?youtube\.com/watch\?(?:.*&)?v=([A-Za-z0-9_-]{11})",
    r"^(?:https?://)?(?:www\.)?youtu\.be/([A-Za-z0-9_-]{11})",
    r"^(?:https?://)?(?:www\.)?youtube\.com/(?:shorts|embed|live)/([A-Za-z0-9_-]{11})",
]


def validate_upload(filename: str, size_bytes: int, max_mb: float) -> str:
    """Check extension and size. Returns the detected source type."""
    if not filename:
        raise IngestionError("No file name supplied.")
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise IngestionError(
            f"Unsupported file type '{ext or 'none'}'. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}."
        )
    if size_bytes <= 0:
        raise IngestionError("The uploaded file is empty.")
    if size_bytes > max_mb * 1024 * 1024:
        raise IngestionError(f"File is {size_bytes / 1_048_576:.1f} MB; the limit is {max_mb:g} MB.")
    return ALLOWED_EXTENSIONS[ext]


def parse_youtube_id(url: str) -> str:
    url = (url or "").strip()
    if not url:
        raise IngestionError("Please enter a YouTube URL.")
    for pattern in _YT_PATTERNS:
        match = re.match(pattern, url)
        if match:
            return match.group(1)
    raise IngestionError("That does not look like a valid YouTube video URL (youtube.com/watch?v=… or youtu.be/…).")


def validate_text_length(text: str, min_chars: int, max_chars: int) -> None:
    length = len((text or "").strip())
    if length == 0:
        raise IngestionError("No text was found. Please paste or upload some learning material.")
    if length < min_chars:
        raise IngestionError(
            f"Only {length} characters of text were found; at least {min_chars} are needed to build useful notes."
        )
    if length > max_chars:
        raise IngestionError(f"The text is {length:,} characters; the limit is {max_chars:,}. Please split it.")


def validate_title(title: Optional[str], fallback: str) -> str:
    title = (title or "").strip()
    return title[:200] if title else fallback
