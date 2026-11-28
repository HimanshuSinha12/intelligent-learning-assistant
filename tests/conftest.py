"""Shared fixtures. Every test uses a temporary database and never calls a real model."""
from __future__ import annotations

import json
from typing import List, Union

import pytest

from config import get_settings
from database.connection import Database
from llm.provider import LLMResult
from orchestration.orchestrator import Orchestrator
from rag.embeddings import LocalHashingEmbedder

SAMPLE_TEXT = """Photosynthesis is the process by which green plants use sunlight, water and carbon dioxide to make glucose and oxygen.
It happens mainly in the leaves, inside small organelles called chloroplasts.
Chlorophyll is the green pigment inside chloroplasts that absorbs light energy.
The light-dependent reactions take place in the thylakoid membranes of the chloroplast.
In these reactions light energy is used to split water molecules, and this splitting is called photolysis.
The Calvin cycle is the second stage and it uses ATP and NADPH to fix carbon dioxide into glucose.
Carbon fixation is the process of turning carbon dioxide from the air into organic molecules.
A limiting factor is the condition that is in shortest supply and controls the rate of photosynthesis.
For example, a sunflower converts carbon dioxide from the air into sugars that it stores in its seeds.
"""


class FakeLLM:
    """Scripted stand-in for a model provider (MOCK – used only in tests)."""

    name = "fake"

    def __init__(self, replies: List[Union[str, dict, Exception]], model: str = "fake-model-1"):
        self.replies = list(replies)
        self.model = model
        self.calls = 0

    def complete_json(self, system: str, user: str, max_tokens: int) -> LLMResult:
        self.calls += 1
        reply = self.replies.pop(0) if self.replies else self.replies_exhausted()
        if isinstance(reply, Exception):
            raise reply
        text = reply if isinstance(reply, str) else json.dumps(reply)
        return LLMResult(text, prompt_tokens=100, completion_tokens=50, cost_usd=0.001, model=self.model)

    @staticmethod
    def replies_exhausted():
        raise AssertionError("FakeLLM was called more times than scripted")


@pytest.fixture
def settings(tmp_path):
    return get_settings(database_path=str(tmp_path / "test.db"), llm_provider="offline", embedding_provider="local",
                        retry_backoff_seconds=0.0, openai_api_key="")


@pytest.fixture
def make_orch(settings):
    def _make(llm=None, eval_llm=None, **overrides):
        s = get_settings(**{**settings.__dict__, **overrides})
        return Orchestrator(s, Database(s.database_path), llm=llm, eval_llm=eval_llm,
                            embedder=LocalHashingEmbedder(s.local_embedding_dim))
    return _make


@pytest.fixture
def orch(make_orch):
    return make_orch()


@pytest.fixture
def alice(orch):
    return orch.repo.create_user("alice", "Alice", "pass1234")


@pytest.fixture
def bob(orch):
    return orch.repo.create_user("bob", "Bob", "pass1234")


@pytest.fixture
def content(orch, alice):
    prepared = orch.ingestion.from_text(SAMPLE_TEXT, "Photosynthesis")
    return orch.ingest(alice, prepared).content_id
