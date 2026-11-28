"""Optional MCP server exposing the same allowlisted tools the agents use.

Requires Python 3.10+ and `pip install "mcp>=1.2"`. Run:

    MCP_USER_ID=1 python -m mcp_server.server

The server acts for exactly one student (MCP_USER_ID); every tool still goes through
the ToolRegistry, so ownership checks and argument validation are identical to the app.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from orchestration.orchestrator import Orchestrator  # noqa: E402


def _jsonable(value):
    if hasattr(value, "model_dump"):
        return value.model_dump()
    if isinstance(value, list):
        return [_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    return value


def build_server():
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise SystemExit('The MCP server needs Python 3.10+ and `pip install "mcp>=1.2"`.') from exc

    user_id = int(os.environ.get("MCP_USER_ID", "0"))
    if user_id <= 0:
        raise SystemExit("Set MCP_USER_ID to the id of the student this server acts for.")
    orch = Orchestrator()
    server = FastMCP("intelligent-learning-assistant")

    def call(name: str, **args):
        return json.dumps(_jsonable(orch.tools.execute(user_id, name, args)), default=str)

    @server.tool()
    def search_content_chunks(content_id: int, query: str, top_k: int = 5) -> str:
        """Semantic search over one of the student's uploaded sources."""
        return call("search_content_chunks", content_id=content_id, query=query, top_k=top_k)

    @server.tool()
    def get_source_metadata(content_id: int) -> str:
        """Title, type, size and chunk count of a source."""
        return call("get_source_metadata", content_id=content_id)

    @server.tool()
    def get_student_performance() -> str:
        """Topic mastery and recent quiz scores for the student."""
        return call("get_student_performance")

    @server.tool()
    def list_sources() -> str:
        """The student's uploaded learning materials."""
        return json.dumps(orch.repo.list_contents(user_id), default=str)

    return server


if __name__ == "__main__":
    build_server().run()
