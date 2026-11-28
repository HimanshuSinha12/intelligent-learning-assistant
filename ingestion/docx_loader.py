"""DOCX extraction (python-docx). Headings become section labels for citations."""
from __future__ import annotations

import io
import zipfile

import docx

from ingestion.models import ExtractedDocument, IngestionError, Segment


def load_docx(data: bytes, filename: str, title: str) -> ExtractedDocument:
    try:
        document = docx.Document(io.BytesIO(data))
    except (zipfile.BadZipFile, KeyError, ValueError) as exc:
        raise IngestionError("Could not read the DOCX file (it may be corrupt or not a real .docx).") from exc

    segments, section, buffer = [], None, []

    def flush() -> None:
        if buffer:
            segments.append(Segment(text="\n\n".join(buffer), section=section))
            buffer.clear()

    for para in document.paragraphs:
        text = para.text.strip()
        if not text:
            continue
        style = (para.style.name or "").lower() if para.style is not None else ""
        if style.startswith("heading") or style == "title":
            flush()
            section = text[:120]
            buffer.append(text)
        else:
            buffer.append(text)
    for table in document.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                buffer.append(" | ".join(cells))
    flush()

    if not segments:
        raise IngestionError("The DOCX file does not contain any text.")
    return ExtractedDocument("docx", title, segments, upload_name=filename)
