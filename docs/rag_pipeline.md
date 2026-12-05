# RAG pipeline

```mermaid
flowchart LR
    A[Raw source] --> B[Validate<br/>type · size · length]
    B --> C[Extract<br/>pypdf · python-docx · captions]
    C --> D[Clean<br/>whitespace · page numbers ·<br/>headers/footers · timestamps]
    D --> E[Hash<br/>SHA-256 → duplicate check]
    E --> F[Chunk<br/>recursive text splitting,<br/>heading-aware with overlap]
    F --> G[Embed<br/>OpenAI or local hashing]
    G --> H[(SQLite<br/>chunks + vectors)]
    Q[Topic / question] --> QE[Embed query]
    QE --> S[Cosine similarity<br/>top-k ≥ min_similarity]
    H --> S
    S --> X[Dedupe + context budget]
    X --> P[Prompt with<br/>&lt;source_chunk id=…&gt;]
    P --> LLM[Agent]
    LLM --> V[Pydantic validation<br/>+ reference resolution]
```

| Step | File | Details |
|---|---|---|
| Validate | `ingestion/validators.py` | The allowed file types are .pdf, .docx, .txt, .md, .srt and .vtt. PDF, MP4, and other uploads use `MAX_PDF_MB`, `MAX_VIDEO_MB`, and `MAX_UPLOAD_MB` respectively; Streamlit's `server.maxUploadSize` must cover the largest upload. Text must be between MIN_TEXT_CHARS and MAX_TEXT_CHARS. |
| Extract | `ingestion/pdf_loader.py`, `docx_loader.py`, `text_loader.py`, `youtube_transcript.py` | PDFs keep their page numbers. DOCX headings become sections. YouTube captions are read only through the public caption interface and grouped into 2-minute windows. |
| Clean | `ingestion/text_cleaner.py` | Removes noise only and never rewrites the meaning. Also flags prompt-injection phrases. |
| Chunk | `rag/chunker.py` | Uses LangChain's recursive character splitter with the project's approximate token counter and configurable overlap. Heading boundaries are kept separate; each chunk stores its heading in `section` metadata and prefixes it to the chunk text, alongside its page range. |
| Embed | `rag/embeddings.py` | Uses `text-embedding-3-small` when a key is available. Otherwise uses a 1024-dimension hashing vectoriser over stemmed unigrams and bigrams. |
| Store | `rag/vector_store.py` | Vectors are stored as float32 blobs keyed by (chunk, model). The matrix is loaded per content item, and search is a dot product. |
| Retrieve | `rag/retriever.py` | Checks ownership first, then applies top-k, the similarity threshold, de-duplication and the context-character budget. |
| Insufficient evidence | agents | When no chunk passes the threshold, notes come back with `evidence_status="insufficient"` and the quiz is refused. |

The measured retrieval results are in `evaluation/results/report.md`.
