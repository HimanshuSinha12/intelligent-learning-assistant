"""Structure-aware chunking.

Text is broken into sentence units that remember their page and section heading.
Units are packed greedily into chunks of ~`chunk_size` tokens, with the last
~`overlap` tokens repeated at the start of the next chunk. A new heading closes
the current chunk once it is at least half full, so chunks tend to follow the
document's own sections.

Token counts are estimated as words × 4/3, which is close enough for budgeting
and avoids a tokenizer dependency.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import List, Optional, Sequence

from ingestion.models import Segment

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[\"'(\[]?[A-Z0-9])")
_NUMBERED = re.compile(r"^(?:\d+(?:\.\d+)*\.?|chapter|section|unit|module|lesson|part)\s+\S", re.IGNORECASE)


def estimate_tokens(text: str) -> int:
    return max(1, round(len(text.split()) * 4 / 3))


def split_sentences(text: str) -> List[str]:
    return [s.strip() for s in _SENTENCE_END.split(text) if s.strip()]


def is_heading(line: str) -> bool:
    s = line.strip()
    if s.startswith("#"):
        return True
    if not (3 <= len(s) <= 80) or s[-1] in ".,;?!":
        return False
    words = s.split()
    if len(words) > 10:
        return False
    if _NUMBERED.match(s):
        return True
    alpha = [w for w in words if w[0].isalpha()]
    small = {"a", "an", "and", "of", "the", "in", "on", "for", "to", "vs", "with", "or"}
    capitalised = [w for w in alpha if w[0].isupper() or w.lower() in small]
    return bool(alpha) and len(capitalised) == len(alpha) and any(w[0].isupper() for w in alpha)


@dataclass
class _Unit:
    text: str
    page: Optional[int]
    section: Optional[str]
    tokens: int
    new_paragraph: bool = False
    heading: bool = False


def _units(segments: Sequence[Segment], chunk_size: int) -> List[_Unit]:
    units: List[_Unit] = []
    section: Optional[str] = None
    for seg in segments:
        section = seg.section or section
        for para in re.split(r"\n\s*\n", seg.text):
            buffer: List[str] = []

            def flush() -> None:
                if not buffer:
                    return
                first = True
                for sentence in split_sentences(" ".join(buffer)):
                    words = sentence.split()
                    step = max(1, int(chunk_size * 3 / 4))  # hard-split very long "sentences"
                    for i in range(0, len(words), step):
                        piece = " ".join(words[i : i + step])
                        units.append(_Unit(piece, seg.page, section, estimate_tokens(piece), new_paragraph=first))
                        first = False
                buffer.clear()

            for line in para.split("\n"):
                if not line.strip():
                    continue
                if is_heading(line):
                    flush()
                    section = line.strip().lstrip("#").strip()[:120]
                    units.append(_Unit(section, seg.page, section, estimate_tokens(section), True, heading=True))
                else:
                    buffer.append(line.strip())
            flush()
    return units


def _join(units: Sequence[_Unit]) -> str:
    out = ""
    for u in units:
        if not out:
            out = u.text
        elif u.heading:
            out += "\n\n" + u.text + "\n"
        elif u.new_paragraph:
            out += ("" if out.endswith("\n") else "\n\n") + u.text
        else:
            out += " " + u.text
    return out.strip()


def chunk_segments(segments: Sequence[Segment], chunk_size: int = 800, overlap: int = 120) -> List[dict]:
    """Return chunk dicts: chunk_index, text, page_start, page_end, section, token_count, chunk_hash."""
    if overlap >= chunk_size:
        raise ValueError("overlap must be smaller than chunk_size")
    units = _units(segments, chunk_size)
    chunks: List[dict] = []
    seen_hashes = set()
    current: List[_Unit] = []
    fresh = 0  # tokens in `current` that are not overlap carried from the previous chunk

    def emit() -> None:
        nonlocal current, fresh
        if fresh == 0:
            return
        body = [u for u in current]
        text = _join(body)
        digest = hashlib.sha256(" ".join(text.lower().split()).encode()).hexdigest()[:16]
        if digest not in seen_hashes:  # skip exact duplicate chunks
            seen_hashes.add(digest)
            pages = [u.page for u in body if u.page is not None]
            content_units = [u for u in body if not u.heading] or body
            chunks.append(
                {
                    "chunk_index": len(chunks),
                    "text": text,
                    "page_start": min(pages) if pages else None,
                    "page_end": max(pages) if pages else None,
                    "section": content_units[0].section,
                    "token_count": estimate_tokens(text),
                    "chunk_hash": digest,
                }
            )
        # carry the tail of this chunk forward as overlap (never a dangling heading)
        tail, tokens = [], 0
        for u in reversed(body):
            if tokens + u.tokens > overlap or u.heading:
                break
            tail.insert(0, u)
            tokens += u.tokens
        current, fresh = tail, 0

    for unit in units:
        size = sum(u.tokens for u in current)
        if unit.heading and fresh >= chunk_size // 2:
            emit()
            current = []  # a new section starts cleanly, without overlap from the previous one
        elif size + unit.tokens > chunk_size and fresh > 0:
            emit()
        current.append(unit)
        fresh += unit.tokens
    emit()
    return chunks
