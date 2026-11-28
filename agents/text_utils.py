"""Small NLP helpers used by the agents' offline (extractive) mode.

Offline mode never invents content: every note bullet, definition and question is
built from sentences that literally appear in the retrieved chunks.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Dict, List, Optional, Sequence, Tuple

from rag.chunker import is_heading, split_sentences
from rag.embeddings import ENGLISH_STOP_WORDS, simple_stem

EXTRA_STOP = {
    "also", "however", "example", "called", "known", "used", "using", "use", "uses", "make", "makes", "made",
    "include", "includes", "including", "like", "way", "ways", "thing", "things", "important", "different",
    "many", "much", "more", "most", "often", "usually", "simply", "really", "just", "lot", "let", "say",
    "said", "going", "gonna", "okay", "today", "now", "right", "well", "actually", "basically", "kind", "one",
    "two", "first", "second", "new", "can", "will", "may", "might", "could", "would", "should", "means",
    "mean", "refers", "refer", "defined", "define", "type", "types", "called", "process", "every", "each",
    "something", "someone", "video", "lecture", "chapter", "section", "page", "student", "students",
}
STOP = set(ENGLISH_STOP_WORDS) | EXTRA_STOP

_DEF_PATTERNS = [
    re.compile(
        r"^(?:an?\s+|the\s+)?(?P<term>[A-Za-z][A-Za-z0-9\-\s()]{1,45}?)\s+"
        r"(?:is|are)\s+(?:defined as|known as|called)?\s*(?P<definition>(?:an?|the|one|any|when|how|what|a set|used)\b.+)$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^(?:an?\s+|the\s+)?(?P<term>[A-Za-z][A-Za-z0-9\-\s()]{1,45}?)\s+(?:refers to|means|describes|is defined as)\s+(?P<definition>.+)$",
        re.IGNORECASE,
    ),
]
_CALLED = re.compile(r"\b(?:is|are)\s+(?:called|known as|termed)\s+(?P<term>[a-z][a-z\-\s]{2,40}?)(?:[,.;]|$)", re.IGNORECASE)
_BAD_TERM_START = re.compile(
    r"^(this|that|these|those|it|they|there|he|she|we|you|i|which|what|here|so|but|and|one|its|their|our|some|all|most"
    r"|first|second|third|next|last|another|other|main|value|result|goal|aim|answer|reason|problem)\b",
    re.IGNORECASE,
)
_EXAMPLE = re.compile(r"\b(for example|for instance|e\.g\.|such as|consider|imagine)\b", re.IGNORECASE)
_IMPORTANT = re.compile(
    r"\b(important|key|essential|crucial|must|always|never|note that|remember|main|primary|critical)\b", re.IGNORECASE
)
_CAUSAL = re.compile(r"\b(because|therefore|so that|which means|as a result|in order to|this allows|this means)\b", re.IGNORECASE)


def words(text: str) -> List[str]:
    return re.findall(r"[A-Za-z][A-Za-z\-]+", text)


def content_words(text: str) -> List[str]:
    return [w.lower() for w in words(text) if w.lower() not in STOP and len(w) > 3]


def stems(text: str) -> set:
    return {simple_stem(w) for w in content_words(text)}


def top_keywords(text: str, n: int = 10) -> List[str]:
    """Most frequent content words, grouped by stem, returned in their most common surface form."""
    by_stem: Dict[str, Counter] = {}
    for w in content_words(text):
        by_stem.setdefault(simple_stem(w), Counter())[w] += 1
    ranked = sorted(by_stem.values(), key=lambda c: -sum(c.values()))
    return [c.most_common(1)[0][0] for c in ranked[:n]]


def section_blocks(text: str, default: Optional[str] = None) -> List[Tuple[Optional[str], str]]:
    """Split chunk text into (heading, body) blocks using the same heading rule as the chunker."""
    blocks: List[Tuple[Optional[str], str]] = []
    heading, buffer = default, []
    for line in text.split("\n"):
        if line.strip() and is_heading(line):
            if any(b.strip() for b in buffer):
                blocks.append((heading, "\n".join(buffer)))
            heading, buffer = line.strip().lstrip("#").strip(), []
        else:
            buffer.append(line)
    if any(b.strip() for b in buffer):
        blocks.append((heading, "\n".join(buffer)))
    return blocks


def sentence_index(chunks: Sequence) -> List[Tuple[str, object, Optional[str]]]:
    """(sentence, chunk, heading) for every sentence in source order, without the chunk-overlap duplicates."""
    seen, out = set(), []
    for c in chunks:
        default = c.section if c.section and not c.section.startswith("[") else None  # "[00:02:00]" is not a heading
        for heading, body in section_blocks(c.text, default):
            for s in sentences(body):
                if s not in seen:
                    seen.add(s)
                    out.append((s, c, heading))
    return out


def sentences(text: str) -> List[str]:
    out = []
    for para in re.split(r"\n+", text):
        if is_heading(para):
            continue
        for s in split_sentences(para):
            s = s.strip()
            if 6 <= len(s.split()) <= 60 and not s.endswith("?"):
                out.append(s)
    return out


def score_sentences(sents: Sequence[str], focus: str = "") -> List[Tuple[float, str]]:
    freq = Counter(simple_stem(w) for s in sents for w in content_words(s))
    focus_stems = stems(focus)
    scored = []
    for s in sents:
        st = [simple_stem(w) for w in content_words(s)]
        if not st:
            continue
        score = sum(freq[x] for x in st) / (len(st) ** 0.7)
        score *= 1 + 0.6 * len(focus_stems & set(st))
        if _DEF_PATTERNS[0].match(s) or _DEF_PATTERNS[1].match(s):
            score *= 1.3
        scored.append((score, s))
    return sorted(scored, key=lambda x: -x[0])


def clean_term(term: str) -> Optional[str]:
    term = re.sub(r"\s+", " ", term).strip(" -,:;")
    term = re.sub(r"^(an?|the)\s+", "", term, flags=re.IGNORECASE)
    if not term or _BAD_TERM_START.match(term):
        return None
    if len(term.split()) > 5 or len(term) < 3:
        return None
    if term.lower() in STOP:
        return None
    return term


def find_definitions(sents: Sequence[str]) -> List[Tuple[str, str]]:
    """Return (term, defining sentence) pairs, first occurrence of each term."""
    found: Dict[str, Tuple[str, str]] = {}
    for s in sents:
        term = None
        m = _CALLED.search(s)  # "... is called X" names X, not the subject
        if m:
            term = clean_term(m.group("term"))
        if not term:
            for pattern in _DEF_PATTERNS:
                m = pattern.match(s)
                if m:
                    term = clean_term(m.group("term"))
                    if term:
                        break
        if term and term.lower() not in found:
            found[term.lower()] = (term[0].upper() + term[1:], s)
    return list(found.values())


def example_sentences(sents: Sequence[str]) -> List[str]:
    return [s for s in sents if _EXAMPLE.search(s)]


def important_sentences(sents: Sequence[str]) -> List[str]:
    return [s for s in sents if _IMPORTANT.search(s)]


def causal_sentences(sents: Sequence[str]) -> List[str]:
    return [s for s in sents if _CAUSAL.search(s)]


def keyword_overlap(answer: str, expected: str) -> Tuple[float, List[str]]:
    """Share of the expected answer's key words present in the answer, and the missing ones."""
    expected_words = top_keywords(expected, n=8)
    if not expected_words:
        return 0.0, []
    answer_stems = stems(answer)
    missing = [w for w in expected_words if simple_stem(w) not in answer_stems]
    return 1 - len(missing) / len(expected_words), missing


def mask_term(sentence: str, term: str) -> str:
    return re.sub(re.escape(term), "_____", sentence, flags=re.IGNORECASE)
