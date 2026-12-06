"""Common machinery for all four agents.

BaseAgent.run() manages validation, bounded retries, cost tracking,
offline fallback and execution logging.
"""
from __future__ import annotations

import json
import re
import time
import uuid
import mlflow
from typing import Any, Generic, List, Optional, Tuple, Type, TypeVar

from pydantic import BaseModel, ValidationError

from config import PROMPTS_DIR, Settings, prompt_version
from database.repositories import Repository
from ingestion.text_cleaner import neutralize_for_prompt
from llm.provider import LLMProvider, ProviderError
from orchestration.schemas import RetrievedChunk, SourceReference

InT = TypeVar("InT", bound=BaseModel)
OutT = TypeVar("OutT", bound=BaseModel)

OFFLINE_MODEL = "offline-extractive-v1"


def format_chunks(chunks: List[RetrievedChunk]) -> str:
    """Wrap each chunk in delimiters to distinguish data from instructions."""
    blocks = []
    for c in chunks:
        attrs = f'id="{c.chunk_id}"'
        if c.page:
            attrs += f' page="{c.page}"'
        if c.section:
            attrs += f' section="{neutralize_for_prompt(c.section)[:80]}"'
        blocks.append(f"<source_chunk {attrs}>\n{neutralize_for_prompt(c.text)}\n</source_chunk>")
    return "\n\n".join(blocks) if blocks else "(no source chunks were retrieved)"


def extract_json(text: str) -> Any:
    """Parse a JSON object, tolerating JSON fences or stray prose."""
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise json.JSONDecodeError("no JSON object found", text, 0)
    return json.loads(text[start : end + 1])


def coerce_refs(obj: Any) -> Any:
    """Accept numeric source references as well as chunk_id objects."""
    if isinstance(obj, dict):
        out = {}
        for key, value in obj.items():
            if key == "source_references" and isinstance(value, list):
                value = [{"chunk_id": v} if isinstance(v, (int, str)) and str(v).isdigit() else v for v in value]
                value = [v for v in value if isinstance(v, dict) and str(v.get("chunk_id", "")).isdigit()]
            out[key] = coerce_refs(value)
        return out
    if isinstance(obj, list):
        return [coerce_refs(v) for v in obj]
    return obj


def resolve_refs(refs: List[SourceReference], chunks: List[RetrievedChunk]) -> List[SourceReference]:
    """Keep retrieved chunk IDs only and fill in actual source metadata."""
    by_id = {c.chunk_id: c for c in chunks}
    out, seen = [], set()
    for ref in refs:
        chunk = by_id.get(ref.chunk_id)
        if chunk and chunk.chunk_id not in seen:
            seen.add(chunk.chunk_id)
            out.append(chunk.as_reference())
    return out


class BaseAgent(Generic[InT, OutT]):
    name: str = "base"
    prompt_file: str = ""
    output_model: Type[BaseModel] = BaseModel
    purpose: str = "generation"

    def __init__(self, repo: Repository, settings: Settings, llm: Optional[LLMProvider] = None):
        self.repo = repo
        self.settings = settings
        self.llm = llm
        self.last_run: dict = {}

    # ---- hooks implemented by each agent -----------------------------------
    def build_user_message(self, inp: InT) -> str:
        raise NotImplementedError

    def offline(self, inp: InT) -> OutT:
        raise NotImplementedError

    def postprocess(self, out: OutT, inp: InT) -> OutT:
        return out

    def skip_llm(self, inp: InT) -> bool:
        """Return True when the LLM is not needed."""
        return False

    # ---- shared helpers ----------------------------------------------------
    @property
    def prompt_version(self) -> str:
        return prompt_version(self.prompt_file) + "-" + prompt_version("guardrails.md")[:4]

    @property
    def model_label(self) -> str:
        return self.llm.model if self.llm else OFFLINE_MODEL

    def system_prompt(self) -> str:
        return (PROMPTS_DIR / "guardrails.md").read_text() + "\n\n" + (PROMPTS_DIR / self.prompt_file).read_text()

    # ---- main entry point --------------------------------------------------
    @mlflow.trace(name="agent_execution", span_type="AGENT")
    def run(self, inp: InT, user_id: Optional[int] = None, task_id: Optional[str] = None) -> OutT:
        task_id = task_id or uuid.uuid4().hex[:12]
        started = time.perf_counter()
        stats = {"prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0.0, "retry_count": 0}
        status, error_category, schema_valid, reason = "success", None, None, "offline mode"
        out: Optional[OutT] = None

        if self.llm is not None and not self.skip_llm(inp):
            if self.repo.cost_today() >= self.settings.daily_budget_usd:
                error_category, reason = "budget_exceeded", "daily budget reached; used offline fallback"
            else:
                out, error_category, schema_valid = self._call_llm(inp, stats)
                reason = "LLM generation" if out is not None else f"LLM failed ({error_category}); used offline fallback"
        elif self.llm is not None:
            reason = "LLM not needed for this input (deterministic path)"

        model = self.model_label if out is not None else OFFLINE_MODEL
        if out is None:
            out = self.postprocess(self.offline(inp), inp)
            schema_valid = True if schema_valid is None else schema_valid
            if self.llm is not None and not self.skip_llm(inp):
                status = "fallback"

        self.last_run = {
            "task_id": task_id, "status": status, "model": model, "error_category": error_category,
            "duration_ms": (time.perf_counter() - started) * 1000, **stats,
        }
        self.repo.log_run(
            task_id=task_id, kind="agent", agent_name=self.name, user_id=user_id, status=status, reason=reason,
            duration_ms=self.last_run["duration_ms"], prompt_tokens=stats["prompt_tokens"],
            completion_tokens=stats["completion_tokens"], cost_usd=stats["cost_usd"],
            retry_count=stats["retry_count"], error_category=error_category,
            schema_valid=None if schema_valid is None else int(schema_valid), model=model,
        )
        return out

    @mlflow.trace(name="agent_llm_execution", span_type="CHAIN")
    def _call_llm(self, inp: InT, stats: dict) -> Tuple[Optional[OutT], Optional[str], Optional[bool]]:
        assert self.llm is not None
        system, user = self.system_prompt(), self.build_user_message(inp)
        feedback, error_category, schema_valid = "", None, None

        for attempt in range(self.settings.llm_max_retries + 1):
            stats["retry_count"] = attempt
            try:
                result = self.llm.complete_json(system, user + feedback, self.settings.max_output_tokens)
                stats["prompt_tokens"] += result.prompt_tokens
                stats["completion_tokens"] += result.completion_tokens
                stats["cost_usd"] += result.cost_usd
                data = coerce_refs(extract_json(result.text))
                out = self.postprocess(self.output_model.model_validate(data), inp)  # type: ignore[arg-type]
                return out, None, True

            except (json.JSONDecodeError, ValidationError, ValueError) as exc:
                error_category = "schema_validation"
                schema_valid = False

                print(
                    f"[SCHEMA VALIDATION FAILED] "
                    f"Agent: {self.__class__.__name__} | "
                    f"Attempt: {attempt + 1} | "
                    f"Error Type: {type(exc).__name__} | "
                    f"Error: {str(exc)}",
                    flush=True,
                )

                feedback = (
                    "\n\nYour previous response failed validation.\n"
                    f"Validation error: {str(exc)[:1000]}\n"
                    "Correct all reported validation errors.\n"
                    "Include every required field.\n"
                    "Populate all conditionally required fields and arrays.\n"
                    "Return the complete corrected JSON object, not just the corrected fields.\n"
                    "Return valid JSON only."
                )

                if self.name == "notes_agent":
                    feedback += (
                        "\nAlways include a non-empty summary.\n"
                        "Always include the sections array.\n"
                        "If evidence_status is supported or partial, "
                        "sections must contain at least one complete section.\n"
                        "Only use empty sections when the source evidence is genuinely insufficient."
                    )

            except ProviderError as exc:
                error_category = exc.category
                print(
                    f"[LLM API FAILED] "
                    f"Agent: {self.__class__.__name__} | "
                    f"Attempt: {attempt + 1} | "
                    f"Error Type: {type(exc).__name__} | "
                    f"Error: {str(exc)}",
                    flush=True,
                )
                if exc.category not in ("timeout", "rate_limit"):
                    break
                if attempt < self.settings.llm_max_retries:
                    time.sleep(min(self.settings.retry_backoff_seconds * (2 ** attempt), 8))

        return None, error_category, schema_valid
