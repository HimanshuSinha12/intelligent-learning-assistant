"""Linear, heading-aware word-window chunking."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Iterator, List, Optional, Sequence, Tuple

from ingestion.models import Segment
from langchain_text_splitters import RecursiveCharacterTextSplitter

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[\"'(\[]?[A-Z0-9])")
_NUMBERED = re.compile(r"^(?:\d+(?:\.\d+)*\.?|chapter|section|unit|module|lesson|part)\s+\S", re.IGNORECASE)


def estimate_tokens(text: str) -> int:
    return max(1, round(len(text.split()) * 4 / 3))


def _word_count(text: str) -> int:
    return len(text.split())


def split_sentences(text: str) -> List[str]:
    return [sentence.strip() for sentence in _SENTENCE_END.split(text) if sentence.strip()]


def is_heading(line: str) -> bool:
    text = line.strip()
    if text.startswith("#"):
        return True
    if not (3 <= len(text) <= 80) or text[-1] in ".,;?!":
        return False
    words = text.split()
    if len(words) > 10:
        return False
    if _NUMBERED.match(text):
        return True
    alpha = [word for word in words if word[0].isalpha()]
    small = {"a", "an", "and", "of", "the", "in", "on", "for", "to", "vs", "with", "or"}
    capitalised = [word for word in alpha if word[0].isupper() or word.lower() in small]
    return bool(alpha) and len(capitalised) == len(alpha) and any(word[0].isupper() for word in alpha)


@dataclass(frozen=True)
class _Block:
    text: str
    page: Optional[int]
    section: Optional[str]


def _blocks(segments: Sequence[Segment]) -> Iterator[_Block]:
    section: Optional[str] = None
    for segment in segments:
        if segment.section:
            section = segment.section.strip()[:120] or section
        for paragraph in re.split(r"\n\s*\n", segment.text):
            body: List[str] = []
            for line in paragraph.splitlines():
                line = line.strip()
                if not line:
                    continue
                if is_heading(line):
                    if body:
                        yield _Block("\n".join(body), segment.page, section)
                        body = []
                    heading = line.lstrip("#").strip()[:120]
                    if heading:
                        section = heading
                else:
                    body.append(line)
            if body:
                yield _Block("\n".join(body), segment.page, section)


def _section_groups(
    segments: Sequence[Segment],
) -> Iterator[Tuple[Optional[str], Optional[int], List[_Block]]]:
    section: Optional[str] = None
    page: Optional[int] = None
    blocks: List[_Block] = []
    for block in _blocks(segments):
        if blocks and (block.section != section or block.page != page):
            completed = blocks
            blocks = []
            yield section, page, completed
        if not blocks:
            section = block.section
            page = block.page
        blocks.append(block)
    if blocks:
        yield section, page, blocks


def _chunk_by_structure(segments: Sequence[Segment], chunk_size: int = 800, overlap: int = 120) -> List[dict]:
    """Return chunk dicts with text, page range, section header, token count and hash."""
    if chunk_size < 1 or overlap < 0 or overlap >= chunk_size:
        raise ValueError("chunk_size must be positive and overlap must be between zero and chunk_size - 1.")

    chunks: List[dict] = []
    seen_hashes = set()
    for section, page, blocks in _section_groups(segments):
        source_text = "\n\n".join(block.text for block in blocks)
        header_tokens = estimate_tokens(section) if section else 0
        body_chunk_size = max(1, chunk_size - header_tokens)
        body_chunk_words = max(1, body_chunk_size * 3 // 4)
        body_overlap_words = min((overlap * 3) // 4, body_chunk_words - 1)
        splitter = RecursiveCharacterTextSplitter(
            chunk_size=body_chunk_words,
            chunk_overlap=body_overlap_words,
            length_function=_word_count,
            separators=["\n\n", "\n", " ", ""],
        )

        for body in splitter.split_text(source_text):
            text = f"{section}\n\n{body}" if section else body
            digest = hashlib.sha256(" ".join(text.lower().split()).encode()).hexdigest()[:16]
            if digest not in seen_hashes:
                seen_hashes.add(digest)
                chunks.append(
                    {
                        "chunk_index": len(chunks),
                        "text": text,
                        "page_start": page,
                        "page_end": page,
                        "section": section,
                        "token_count": estimate_tokens(text),
                        "chunk_hash": digest,
                    }
                )

    return chunks

def recursive_split(
    text: str,
    chunk_size: int
) -> List[str]:

    text = text.strip()

    if not text:
        return []

    if estimate_tokens(text) <= chunk_size:
        return [text]

    separators = [
        "\n\n",
        "\n",
        ". ",
        " "
    ]

    for separator in separators:

        parts = text.split(separator)

        if len(parts) <= 1:
            continue

        middle = len(parts) // 2

        left = separator.join(parts[:middle])
        right = separator.join(parts[middle:])

        return (
            recursive_split(left, chunk_size)
            + recursive_split(right, chunk_size)
        )

    # Existing estimator treats an unbroken word
    # as one token, so this is a defensive fallback.
    return [text]


def chunk_pdf_pages(
    segments: Sequence[Segment],
    chunk_size: int = 800
) -> List[dict]:

    pages = {}

    for segment in segments:

        pages.setdefault(
            segment.page, []
        ).append(segment)

    chunks = []

    for page, page_segments in pages.items():

        page_text = "\n\n".join(
            s.text for s in page_segments
            if s.text.strip()
        )

        if not page_text.strip():
            continue

        section = next(
            (
                s.section for s in page_segments
                if s.section
            ),
            None
        )

        if not section:
            section = next(
                (
                    line.strip()
                    for line in page_text.splitlines()
                    if is_heading(line)
                ),
                None
            )

        page_chunks = recursive_split(
            page_text,
            chunk_size
        )

        for text in page_chunks:

            digest = hashlib.sha256(
                " ".join(
                    text.lower().split()
                ).encode()
            ).hexdigest()[:16]

            chunks.append({
                "chunk_index": len(chunks),
                "text": text,
                "page_start": page,
                "page_end": page,
                "section": section,
                "token_count": estimate_tokens(text),
                "chunk_hash": digest
            })

    return chunks


def chunk_segments(
    segments: Sequence[Segment],
    chunk_size: int = 800,
    overlap: int = 120,
    source_type: Optional[str] = None
) -> List[dict]:

    if chunk_size <= 0:
        raise ValueError(
            "chunk_size must be positive"
        )

    if not 0 <= overlap < chunk_size:
        raise ValueError(
            "Invalid overlap"
        )

    if source_type == "pdf":

        return chunk_pdf_pages(
            segments,
            chunk_size
        )

    return _chunk_by_structure(
        segments,
        chunk_size,
        overlap
    )