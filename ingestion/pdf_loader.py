"""PDF text extraction with page numbers (pypdf)."""
from __future__ import annotations

import io

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from ingestion.models import ExtractedDocument, IngestionError, Segment


def load_pdf(data: bytes, filename: str, title: str) -> ExtractedDocument:
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception as exc:
                raise IngestionError("This PDF is password-protected. Please upload an unlocked copy.") from exc
        segments = []
        for page_no, page in enumerate(reader.pages, start=1):
            text = page.extract_text() or ""
            if text.strip():
                segments.append(Segment(text=text, page=page_no))
        page_count = len(reader.pages)
    except IngestionError:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError, OSError) as exc:
        raise IngestionError(f"Could not read the PDF (it may be corrupt): {type(exc).__name__}") from exc

    if not segments:
        raise IngestionError(
            "No selectable text was found in this PDF. It may be a scanned image; please upload a text-based PDF."
        )
    return ExtractedDocument("pdf", title, segments, upload_name=filename, page_count=page_count)
