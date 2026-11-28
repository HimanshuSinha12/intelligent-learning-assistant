# Requirements traceability

| Requirement | Implementation |
|---|---|
| Ingest YouTube, PDF, DOCX and text | `ingestion/` and the Add Material page (upload, paste, YouTube and sample tabs) |
| RAG with chunking, embeddings, retrieval and citations | `rag/`, `agents/base_agent.py::resolve_refs` |
| Notes Generation Agent | `agents/notes_agent.py`, My Notes page |
| Question Generation Agent (MCQ, true/false, short answer, conceptual) | `agents/question_agent.py`, Practice Quiz page |
| Answer Evaluation Agent | `agents/evaluation_agent.py`, quiz results |
| Learning Plan Agent | `agents/learning_plan_agent.py`, Learning Plan page |
| Orchestration and bounded workflow | `orchestration/orchestrator.py`, `workflow_state.py` |
| Student memory and progress | `memory/progress_service.py`, Performance page |
| Caching with invalidation | `Orchestrator._cache_key`, `generation_cache` table |
| Cost, latency and token tracking, daily budget | `agent_runs` table, Settings page |
| Tools and MCP | `tools/registry.py`, `mcp_server/server.py` |
| Security and guardrails | `docs/security.md` |
| Evaluation | `evaluation/` |
| Tests | `tests/` (pytest; all model calls are mocked) |
