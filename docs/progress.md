# Progress log

| Area | Status | Evidence |
|---|---|---|
| Ingestion (PDF, DOCX, TXT/MD/SRT/VTT, paste, YouTube captions) | Done | `tests/test_ingestion.py` |
| RAG (chunk, embed, store, retrieve, threshold) | Done | `tests/test_rag.py`, evaluation report |
| Four agents with schema validation, retry, fallback and logging | Done | `tests/test_agents.py` |
| Orchestrator, workflow state, tools, memory, cache, access control | Done | `tests/test_workflow_and_security.py` |
| Streamlit UI (dashboard and 6 pages) | Done | `tests/test_streamlit_app.py` (AppTest renders every page), screenshots in `deliverables/screenshots/` |
| Evaluation and configuration comparison | Done (offline). The OpenAI run needs a key. | `evaluation/results/report.md` |
| Optional MCP server | Implemented, needs Python 3.10+ and `mcp`. It was not run in the build environment (Python 3.9). | `mcp_server/server.py` |

**Known limitations**
- Offline mode is extractive. Its wording is copied from the source, and its short-answer grading is a keyword heuristic that flags every grade for review.
- Real LLM quality has not been measured in this build because no API key was used.
- Scanned PDFs without a text layer are rejected; there is no OCR.
