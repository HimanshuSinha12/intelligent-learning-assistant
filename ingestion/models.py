"""Plain data containers produced by the ingestion loaders."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional


class IngestionError(ValueError):
    """User-facing ingestion problem (bad file, empty text, captions unavailable, ...)."""


class NonEducationalContentError(IngestionError):
    """Raised when uploaded/linked content is not genuine educational material."""

    def __init__(self, reason: str, category: str = "non_educational"):
        self.reason = reason
        self.category = category
        super().__init__(reason)


@dataclass
class Segment:
    """A piece of extracted text with its location in the source (page or transcript timestamp)."""

    text: str
    page: Optional[int] = None
    section: Optional[str] = None


@dataclass
class ExtractedDocument:
    source_type: str  # youtube | transcript | pdf | docx | text | video
    title: str
    segments: List[Segment]
    url: Optional[str] = None
    upload_name: Optional[str] = None
    page_count: Optional[int] = None
    metadata: dict = field(default_factory=dict)

    @property
    def full_text(self) -> str:
        return "\n\n".join(s.text for s in self.segments if s.text.strip())
