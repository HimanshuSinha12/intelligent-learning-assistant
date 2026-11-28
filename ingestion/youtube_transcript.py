"""YouTube captions via the public caption interface (youtube-transcript-api).

Only captions that YouTube already publishes for a video are read. The video
itself is never downloaded and no access control is bypassed. If captions are
disabled or unavailable, the user is asked to paste or upload a transcript.
"""
from __future__ import annotations

from typing import List, Optional, Tuple

from ingestion.models import ExtractedDocument, IngestionError, Segment
from ingestion.validators import parse_youtube_id

WINDOW_SECONDS = 120  # group captions into 2-minute segments so citations carry a timestamp


def _fmt(seconds: float) -> str:
    seconds = int(seconds)
    return f"{seconds // 3600:02d}:{(seconds % 3600) // 60:02d}:{seconds % 60:02d}"


def _fetch_snippets(video_id: str, languages: List[str]) -> List[Tuple[float, str]]:
    from youtube_transcript_api import YouTubeTranscriptApi  # imported lazily: optional at test time

    if hasattr(YouTubeTranscriptApi, "get_transcript"):  # library versions < 1.0
        items = YouTubeTranscriptApi.get_transcript(video_id, languages=languages)
        return [(float(i["start"]), i["text"]) for i in items]
    fetched = YouTubeTranscriptApi().fetch(video_id, languages=languages)  # versions >= 1.0
    return [(float(s.start), s.text) for s in fetched]


def load_youtube(url: str, title: Optional[str] = None, languages: Optional[List[str]] = None) -> ExtractedDocument:
    video_id = parse_youtube_id(url)
    try:
        snippets = _fetch_snippets(video_id, languages or ["en", "en-US", "en-GB", "hi"])
    except Exception as exc:
        raise IngestionError(
            "Captions for this video could not be accessed (they may be disabled, private, or blocked). "
            "Please paste the transcript or upload it as a .txt/.srt/.vtt file instead. "
            f"[{type(exc).__name__}]"
        ) from exc
    if not snippets:
        raise IngestionError("This video has no captions. Please paste or upload a transcript.")

    segments, buffer, window_start = [], [], snippets[0][0]
    for start, text in snippets:
        if start - window_start >= WINDOW_SECONDS and buffer:
            segments.append(Segment(" ".join(buffer), section=f"[{_fmt(window_start)}]"))
            buffer, window_start = [], start
        cleaned = text.replace("\n", " ").strip()
        if cleaned and cleaned.lower() not in ("[music]", "[applause]"):
            buffer.append(cleaned)
    if buffer:
        segments.append(Segment(" ".join(buffer), section=f"[{_fmt(window_start)}]"))

    return ExtractedDocument(
        "youtube",
        title or f"YouTube video {video_id}",
        segments,
        url=f"https://www.youtube.com/watch?v={video_id}",
        metadata={"video_id": video_id, "caption_segments": len(snippets)},
    )
