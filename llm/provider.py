"""Provider-independent LLM adapter.

Agents only see the `LLMProvider` protocol. `OpenAIProvider` works with OpenAI and
with any OpenAI-compatible endpoint (set OPENAI_BASE_URL, e.g. Groq, Together or a
local Ollama server). When no provider is configured, `get_llm` returns None and the
agents run their clearly-labelled offline (extractive) implementation instead.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Protocol

from config import Settings


class ProviderError(Exception):
    """A failed model call. `category` is one of: timeout, rate_limit, api, auth, budget."""

    def __init__(self, category: str, message: str = ""):
        super().__init__(message or category)
        self.category = category


@dataclass
class LLMResult:
    text: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    model: str
    cost_estimated: bool = True  # computed from configured per-token prices


class LLMProvider(Protocol):
    name: str
    model: str

    def complete_json(self, system: str, user: str, max_tokens: int) -> LLMResult: ...


class OpenAIProvider:
    name = "openai"

    def __init__(self, settings: Settings, model: str):
        import openai

        self._openai = openai
        self.model = model
        self.settings = settings
        # Retries are handled (and bounded) by the agent, so the SDK must not retry on its own.
        self._client = openai.OpenAI(
            api_key=settings.openai_api_key, base_url=settings.openai_base_url or None,
            timeout=settings.llm_timeout_seconds, max_retries=0,
        )

    def complete_json(self, system: str, user: str, max_tokens: int) -> LLMResult:
        oa = self._openai
        kwargs = dict(
            model=self.model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            response_format={"type": "json_object"},
            temperature=self.settings.temperature,
            max_tokens=max_tokens,
        )
        try:
            try:
                response = self._client.chat.completions.create(**kwargs)
            except oa.BadRequestError as exc:  # newer reasoning models use different parameter names
                if "max_tokens" not in str(exc) and "temperature" not in str(exc):
                    raise
                kwargs.pop("temperature", None)
                kwargs["max_completion_tokens"] = kwargs.pop("max_tokens")
                response = self._client.chat.completions.create(**kwargs)
        except oa.APITimeoutError as exc:
            raise ProviderError("timeout", "The model provider timed out.") from exc
        except oa.RateLimitError as exc:
            raise ProviderError("rate_limit", "The model provider rate-limited the request.") from exc
        except oa.AuthenticationError as exc:
            raise ProviderError("auth", "The API key was rejected by the provider.") from exc
        except oa.APIError as exc:
            raise ProviderError("api", f"Provider error: {type(exc).__name__}") from exc

        usage = response.usage
        prompt_tokens = getattr(usage, "prompt_tokens", 0) or 0
        completion_tokens = getattr(usage, "completion_tokens", 0) or 0
        cost = (prompt_tokens * self.settings.input_cost_per_1m + completion_tokens * self.settings.output_cost_per_1m) / 1e6
        return LLMResult(response.choices[0].message.content or "", prompt_tokens, completion_tokens, cost, self.model)


def get_llm(settings: Settings, purpose: str = "generation") -> Optional[LLMProvider]:
    """Return the configured provider, or None for offline demo mode."""
    provider = settings.resolved_llm_provider()
    if provider == "offline":
        return None
    if provider == "openai":
        if not settings.openai_api_key:
            return None
        model = settings.evaluation_model if purpose == "evaluation" else settings.generation_model
        return OpenAIProvider(settings, model)
    raise ValueError(f"Unknown LLM_PROVIDER '{provider}'. Use auto, openai or offline.")
