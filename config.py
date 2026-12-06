"""Central configuration for the Intelligent Learning Assistant.

Every tunable value lives here and is read from environment variables
(a local `.env` file or Streamlit secrets). Nothing else in the codebase
hardcodes a model name, a limit or a path.
"""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
PROMPTS_DIR = BASE_DIR / "prompts"
load_dotenv(BASE_DIR / ".env")


def _get(name: str, default: str) -> str:
    """Read a setting from the environment, then Streamlit secrets, then the default."""
    value = os.getenv(name)
    if value not in (None, ""):
        return value
    try:  # Streamlit secrets are optional; ignore if Streamlit/secrets are absent.
        import streamlit as st

        if name in st.secrets:
            return str(st.secrets[name])
    except Exception:
        pass
    return default


def prompt_version(prompt_file: str) -> str:
    """Short hash of a prompt file. Editing a prompt automatically invalidates its cache."""
    path = PROMPTS_DIR / prompt_file
    return hashlib.sha256(path.read_bytes()).hexdigest()[:10]


@dataclass
class Settings:
    # --- Generation model (chat LLM) ---
    llm_provider: str = field(default_factory=lambda: _get("LLM_PROVIDER", "auto").lower())
    openai_api_key: str = field(default_factory=lambda: _get("OPENAI_API_KEY", ""))
    openai_base_url: str = field(default_factory=lambda: _get("OPENAI_BASE_URL", ""))
    llm_api_key: str = field(default_factory=lambda: _get("LLM_API_KEY", ""))
    llm_base_url: str = field(default_factory=lambda: _get("LLM_BASE_URL", ""))
    llm_json_mode: bool = field(default_factory=lambda: _get("LLM_JSON_MODE", "true").lower() == "true")
    generation_model: str = field(default_factory=lambda: _get("GENERATION_MODEL", "gpt-4o-mini"))
    evaluation_model: str = field(default_factory=lambda: _get("EVALUATION_MODEL", "gpt-4o-mini"))
    temperature: float = field(default_factory=lambda: float(_get("LLM_TEMPERATURE", "0.2")))
    # Prices are USD per 1M tokens and only used for *estimated* cost reporting.
    input_cost_per_1m: float = field(default_factory=lambda: float(_get("MODEL_INPUT_COST_PER_1M", "0.15")))
    output_cost_per_1m: float = field(default_factory=lambda: float(_get("MODEL_OUTPUT_COST_PER_1M", "0.60")))

    # --- Embeddings (kept separate from generation) ---
    embedding_provider: str = field(default_factory=lambda: _get("EMBEDDING_PROVIDER", "auto").lower())
    embedding_model: str = field(default_factory=lambda: _get("EMBEDDING_MODEL", "text-embedding-3-small"))
    embedding_cost_per_1m: float = field(default_factory=lambda: float(_get("EMBEDDING_COST_PER_1M", "0.02")))
    local_embedding_dim: int = field(default_factory=lambda: int(_get("LOCAL_EMBEDDING_DIM", "1024")))

    # --- RAG ---
    chunk_size_tokens: int = field(default_factory=lambda: int(_get("CHUNK_SIZE_TOKENS", "5000")))
    chunk_overlap_tokens: int = field(default_factory=lambda: int(_get("CHUNK_OVERLAP_TOKENS", "120")))
    top_k: int = field(default_factory=lambda: int(_get("TOP_K", "5")))
    min_similarity: float = field(default_factory=lambda: float(_get("MIN_SIMILARITY", "0.05")))
    max_context_chars: int = field(default_factory=lambda: int(_get("MAX_CONTEXT_CHARS", "16000")))

    # --- Ingestion limits ---
    max_pdf_mb: float = field(default_factory=lambda: float(_get("MAX_PDF_MB", "100")))
    max_upload_mb: float = field(default_factory=lambda: float(_get("MAX_UPLOAD_MB", "10")))
    max_video_mb: float = field(default_factory=lambda: float(_get("MAX_VIDEO_MB", "1024")))
    min_text_chars: int = field(default_factory=lambda: int(_get("MIN_TEXT_CHARS", "200")))
    max_text_chars: int = field(default_factory=lambda: int(_get("MAX_TEXT_CHARS", "500000")))

    # --- Reliability and cost controls ---
    llm_timeout_seconds: float = field(default_factory=lambda: float(_get("LLM_TIMEOUT_SECONDS", "60")))
    llm_max_retries: int = field(default_factory=lambda: int(_get("LLM_MAX_RETRIES", "2")))
    retry_backoff_seconds: float = field(default_factory=lambda: float(_get("RETRY_BACKOFF_SECONDS", "1.0")))
    max_output_tokens: int = field(default_factory=lambda: int(_get("MAX_OUTPUT_TOKENS", "2500")))
    max_tool_calls_per_task: int = field(default_factory=lambda: int(_get("MAX_TOOL_CALLS_PER_TASK", "4")))
    daily_budget_usd: float = field(default_factory=lambda: float(_get("DAILY_BUDGET_USD", "1.00")))

    # --- Storage ---
    database_path: str = field(
        default_factory=lambda: _get("DATABASE_PATH", str(BASE_DIR / "data" / "learning_assistant.db"))
    )

    # ------------------------------------------------------------------
    def resolved_llm_provider(self) -> str:
        """'openai' when a key is available (or explicitly requested), otherwise 'offline'."""
        if self.llm_provider == "auto":
            return "compatible" if self.llm_base_url else ("openai" if self.openai_api_key else "offline")
        return self.llm_provider

    def resolved_embedding_provider(self) -> str:
        if self.embedding_provider == "auto":
            return "openai" if self.openai_api_key else "local"
        return self.embedding_provider

    def active_embedding_model(self) -> str:
        provider = self.resolved_embedding_provider()
        
        if provider in ("openai", "sentence_transformers"):
            return self.embedding_model
        
        return f"local-hashing-{self.local_embedding_dim}"

    def safe_summary(self) -> dict:
        """Configuration overview for the diagnostics page. Never includes secret values."""
        return {
            "LLM provider": self.resolved_llm_provider(),
            "Generation model": self.generation_model if self.resolved_llm_provider() != "offline" else "offline-extractive (demo mode)",
            "Evaluation model": self.evaluation_model if self.resolved_llm_provider() != "offline" else "offline-heuristic (demo mode)",
            "LLM API key configured": "yes" if (self.llm_api_key or (self.resolved_llm_provider() == "openai" and self.openai_api_key)) else "no",
            "OpenAI API key configured": "yes" if self.openai_api_key else "no",
            "Embedding provider": self.resolved_embedding_provider(),
            "Embedding model": self.active_embedding_model(),
            "PDF upload limit (MB)": self.max_pdf_mb,
            "MP4 upload limit (MB)": self.max_video_mb,
            "Other file upload limit (MB)": self.max_upload_mb,
            "Chunk size / overlap (tokens)": f"{self.chunk_size_tokens} / {self.chunk_overlap_tokens}",
            "Top-k": self.top_k,
            "Daily budget (USD)": self.daily_budget_usd,
            "Database": self.database_path,
        }


def get_settings(**overrides: Optional[object]) -> Settings:
    """Build settings from the environment; keyword overrides are used by tests and evaluation."""
    settings = Settings()
    for key, value in overrides.items():
        if value is not None:
            setattr(settings, key, value)
    return settings


# --- Independent LLM Judge ---

judge_model: str = field(
    default_factory=lambda: _get("JUDGE_MODEL", "")
)

judge_temperature: float = field(
    default_factory=lambda: float(
        _get("JUDGE_TEMPERATURE", "0")
    )
)

judge_max_tokens: int = field(
    default_factory=lambda: int(
        _get("JUDGE_MAX_TOKENS", "2000")
    )
)

judge_input_cost_per_1m: float = field(
    default_factory=lambda: float(
        _get("JUDGE_INPUT_COST_PER_1M", "0")
    )
)

judge_output_cost_per_1m: float = field(
    default_factory=lambda: float(
        _get("JUDGE_OUTPUT_COST_PER_1M", "0")
    )
)