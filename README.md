🎓 Intelligent Learning Assistant
A multi-agent study assistant built on a RAG pipeline. You give it a PDF, a Word document, a text or Markdown file, pasted notes or a YouTube video's captions, and it:
1. 📒 Notes Agent: writes structured study notes with citations.
2. 📝 Question Agent: creates MCQ, true/false, short-answer and conceptual questions.
3. ✅ Evaluation Agent: grades your answers and explains your mistakes.
4. 🗺️ Learning Plan Agent: builds a personalised plan from your quiz history.
Every answer is grounded in your own material. When the material does not cover a topic, the assistant says "insufficient evidence" instead of making something up.
Quick start (VS Code, macOS/Linux)
cd intelligent-learning-assistant
python3 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
The browser opens at http://localhost:8501.
1. Create an account on the sign-in page, for example student1 / demo1234.
2. Open Add Material → Sample material and load one of the four demo files.
No API key is needed. Without one, the app runs in clearly-labelled offline demo mode: extractive agents and local embeddings, at no cost and with no internet.

To use a real LLM:
1. Run cp .env.example .env.
2. Set OPENAI_API_KEY in .env.
3. Restart the app.
Any OpenAI-compatible endpoint works through OPENAI_BASE_URL.

Python 3.9 or newer is required; 3.11 is recommended.
Tests and evaluation
python -m pytest -q                      # 67 tests, all model calls mocked
python -m evaluation.run_evaluation      # writes evaluation/results/report.md
Project layout
app.py                  Streamlit entry point (navigation + dashboard)
pages/                  Add Material, My Notes, Practice Quiz, Performance, Learning Plan, Settings
config.py               every setting (read from .env)
ingestion/              validate → extract (PDF/DOCX/text/YouTube) → clean → hash
rag/                    chunker, embeddings, vector store, retriever
agents/                 4 agents + shared BaseAgent (validation, retries, fallback, logging)
prompts/                versioned prompt files (editing one invalidates its cache)
orchestration/          orchestrator, workflow state machine, Pydantic schemas
tools/                  allowlisted tool registry (used by agents and the MCP server)
memory/                 student progress service
database/               SQLite connection, migrations, repository (ownership checks)
llm/                    provider adapter (OpenAI-compatible / offline)
mcp_server/             optional MCP server (Python 3.10+)
evaluation/             dataset, metrics, evaluation runner, results
tests/                  pytest suite
sample_data/            original demo material (PDF, DOCX, transcript, Markdown)
docs/                   architecture, RAG, agents, database, security, evaluation
deliverables/           PDF guides, presentation, screenshots
scripts/                generators for sample data and deliverables
Documentation
- [architecture.md](docs/architecture.md): diagrams and design decisions
- [rag_pipeline.md](docs/rag_pipeline.md)
- [agent_contracts.md](docs/agent_contracts.md)
- [database_schema.md](docs/database_schema.md)
- [security.md](docs/security.md)
- [evaluation_plan.md](docs/evaluation_plan.md) and [report.md](evaluation/results/report.md)
Presentation material in deliverables/: How_to_Run_and_Demo.pdf, How_It_Was_Built.pdf and
Intelligent_Learning_Assistant.pptx. Rebuild them (after re-running the evaluation) with
python scripts/make_deliverables.py.
Optional MCP server
This needs Python 3.10+ and pip install "mcp>=1.2". Run it with MCP_USER_ID=1 python -m mcp_server.server. It exposes search_content_chunks, get_source_metadata, get_student_performance and list_sources for one student, using the same ownership checks as the app.
Limitations
- Offline mode copies wording from the source, and its short-answer grading is a keyword heuristic that is always flagged for review.
- Scanned PDFs without a text layer are rejected; there is no OCR.
- The sign-in is for a local classroom demo and is not production authentication.
Video ingestion extension
Install updated requirements. PDF uploads are limited to 100 MiB by default (`MAX_PDF_MB`); MP4 uploads are limited to 1,024 MiB (`MAX_VIDEO_MB`). The Streamlit `server.maxUploadSize` setting in `.streamlit/config.toml` must be at least as large as the largest upload. Other file uploads use `MAX_UPLOAD_MB` (10 MiB by default). `MAX_VIDEO_MINUTES` defaults to 180. `WHISPER_MODEL` defaults to base (CPU int8); first use downloads public weights. YouTube captions are preferred; opt in to audio download only for authorized videos. If download is blocked, upload an authorized MP4 instead. Processing is synchronous; temporary media is deleted and existing transcript/chunk/embedding storage is reused. Duplicate detection occurs after extraction, so re-upload can repeat transcription. No database migration needed. Live media download and ASR were not tested; mocked ingestion tests passed. Existing PDF/PPT deliverables describe the original version.