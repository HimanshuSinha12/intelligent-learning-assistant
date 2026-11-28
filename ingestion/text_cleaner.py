"""Normalisation of extracted text and detection of prompt-injection-like phrases.

Cleaning only removes extraction noise (odd whitespace, page numbers, repeated
headers/footers, caption timestamps); it never rewrites the meaning of the text.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from typing import List

from ingestion.models import Segment

_TIMESTAMP = re.compile(r"^\s*\[?\(?\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d+)?\)?\]?\s*(-->\s*\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d+)?)?\s*")
_CAPTION_TAGS = re.compile(r"\[(?:music|applause|laughter|inaudible|silence)\]", re.IGNORECASE)
_PAGE_NUMBER = re.compile(r"^\s*(?:page\s*)?\d{1,4}(?:\s*(?:/|of)\s*\d{1,4})?\s*$", re.IGNORECASE)

INJECTION_PATTERNS = [
    r"ignore (?:all |any )?(?:the )?(?:previous|prior|above) instructions",
    r"disregard (?:all |any )?(?:the )?(?:previous|prior|above)",
    r"you are now (?:a|an|the)\b",
    r"system prompt",
    r"reveal (?:your|the) (?:instructions|prompt|api key|secret)",
    r"act as (?:a|an) (?:different|new) (?:assistant|ai)",
    r"<\s*/?\s*(?:system|assistant|source_chunk)\s*>",
]
_INJECTION = re.compile("|".join(INJECTION_PATTERNS), re.IGNORECASE)


def normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ").replace("\t", " ")
    text = re.sub("[\u200b-\u200d\ufeff]", "", text)  # zero-width characters
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)  # re-join words hyphenated across line breaks
    text = re.sub(r"[ ]{2,}", " ", text)
    lines = [ln.strip() for ln in text.split("\n")]
    lines = [ln for ln in lines if not _PAGE_NUMBER.match(ln)]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def clean_transcript(text: str) -> str:
    """Remove caption timestamps / cue numbers / [Music] tags and join caption lines into paragraphs."""
    out = []
    for line in text.replace("\r", "").split("\n"):
        line = _CAPTION_TAGS.sub("", line)
        if re.fullmatch(r"\s*\d+\s*", line) or line.strip().upper() == "WEBVTT":
            continue  # SRT cue numbers / VTT header
        line = _TIMESTAMP.sub("", line).strip()
        out.append(line)
    text = "\n".join(out)
    # Caption lines are short; merge single newlines into spaces but keep blank-line paragraphs.
    text = re.sub(r"(?<!\n)\n(?!\n)", " ", text)
    return normalize_text(text)


def remove_repeated_lines(segments: List[Segment], min_pages: int = 3) -> List[Segment]:
    """Drop header/footer lines that repeat on most pages of a multi-page document."""
    if len(segments) < min_pages:
        return segments
    counts: Counter = Counter()
    for seg in segments:
        counts.update({ln.strip() for ln in seg.text.split("\n") if 0 < len(ln.strip()) < 80})
    threshold = max(2, int(0.6 * len(segments)))
    repeated = {ln for ln, n in counts.items() if n >= threshold}
    if not repeated:
        return segments
    return [
        Segment("\n".join(ln for ln in s.text.split("\n") if ln.strip() not in repeated), s.page, s.section)
        for s in segments
    ]


def detect_injection(text: str) -> List[str]:
    """Return suspicious instruction-like phrases found in untrusted source text."""
    return sorted({m.group(0) for m in _INJECTION.finditer(text)})


def neutralize_for_prompt(text: str) -> str:
    """Make sure source text cannot close the <source_chunk> delimiter used in prompts."""
    return re.sub(r"<\s*/?\s*(source_chunk|system|assistant)\s*>", "[removed tag]", text, flags=re.IGNORECASE)
