"""Tests for the educational-content ingestion gate (offline & LLM modes)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from config import get_settings
from database.connection import Database
from ingestion.models import NonEducationalContentError
from llm.provider import LLMResult
from orchestration.orchestrator import Orchestrator
from tests.conftest import SAMPLE_TEXT


class _FakeLLM:
    name = "fake"
    model = "openrouter/test-model"

    def __init__(self, payload: dict):
        self._payload = payload

    def complete_json(self, system: str, user: str, max_tokens: int) -> LLMResult:
        return LLMResult(json.dumps(self._payload), 120, 40, 0.0001, self.model)


def test_offline_rejects_promotional_spam_and_blocks_storage(orch, alice):
    ad_text = (
        "Flash sale! Limited time offer — buy now and get free shipping on every order! "
        "Use promo code SAVE50 at checkout for a huge discount code and cashback deal. "
        "Order now before the lowest price expires and click the link in the bio to shop now! "
        "Special offer with a money-back guarantee on all items this weekend only."
    )
    prepared = orch.ingestion.from_text(ad_text, "Weekend Deals")
    with pytest.raises(NonEducationalContentError) as exc:
        orch.ingest(alice, prepared)
    assert exc.value.category == "advertisement_spam"
    assert orch.repo.list_contents(alice) == []


def test_offline_rejects_entertainment_vlog(orch, alice):
    vlog = (
        "Hey everyone welcome back to my unboxing and haul video! Don't forget to smash that like button, "
        "like and subscribe, and ring the bell for our huge merch drop and giveaway! "
        "Today we are doing a crazy prank reaction video and reacting to celebrity gossip from the red carpet."
    )
    prepared = orch.ingestion.from_text(vlog, "My Vlog")
    with pytest.raises(NonEducationalContentError) as exc:
        orch.ingest(alice, prepared)
    assert exc.value.category == "entertainment_vlog"
    assert orch.repo.list_contents(alice) == []


def test_offline_accepts_all_sample_educational_files(orch, alice):
    samples = Path("sample_data")
    for fname in ("machine_learning_basics.pdf", "photosynthesis_lecture_transcript.txt",
                  "water_cycle_notes.docx", "solar_system.md"):
        res = orch.ingest(alice, orch.ingestion.from_upload(fname, (samples / fname).read_bytes()))
        assert res.chunk_count >= 1


def test_llm_gate_rejects_non_educational_with_reason(tmp_path):
    s = get_settings(database_path=str(tmp_path / "mod.db"), llm_provider="offline", embedding_provider="local")
    fake_llm = _FakeLLM({
        "is_educational": False,
        "category": "entertainment_vlog",
        "confidence": 0.95,
        "reason": "This transcript is a gaming livestream chat with no instructional content.",
    })
    orch = Orchestrator(s, Database(s.database_path), llm=fake_llm, eval_llm=fake_llm)
    uid = orch.repo.create_user("student", "Student", "pass1234")
    prepared = orch.ingestion.from_text(SAMPLE_TEXT, "Gaming Stream")
    with pytest.raises(NonEducationalContentError, match="gaming livestream") as exc:
        orch.ingest(uid, prepared)
    assert exc.value.category == "entertainment_vlog"
    assert orch.repo.list_contents(uid) == []
    runs = orch.repo.recent_runs(10)
    assert any(r["agent_name"] == "educational_content_gate" and r["error_category"] == "non_educational_content" for r in runs)
