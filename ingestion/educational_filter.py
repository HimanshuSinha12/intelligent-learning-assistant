"""Educational content gatekeeper run before storing/indexing uploaded material.

- Online mode (LLM configured, e.g. OpenRouter): asks the LLM in JSON mode to classify
  a representative excerpt of the document using `prompts/content_moderation_prompt.md`.
- Offline mode (or LLM failure/budget cap): runs a deterministic heuristic classifier
  that catches ads/spam, casual chats, entertainment/gossip, recipes/shopping lists,
  NSFW/inappropriate content, and gibberish while preserving legitimate study material.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Optional

from agents.base_agent import extract_json
from config import PROMPTS_DIR, Settings
from database.repositories import Repository
from ingestion.models import ExtractedDocument, NonEducationalContentError
from ingestion.text_cleaner import neutralize_for_prompt
from llm.provider import LLMProvider, ProviderError

MIN_REJECT_CONFIDENCE = 0.6

# Strong non-educational signal patterns for offline fallback
_NON_EDU_RULES = [
    (
        "advertisement_spam",
        "This content appears to be promotional/advertisement material rather than educational study content.",
        re.compile(
            r"\b(limited[- ]time offer|buy now|order now|promo code|discount code|free shipping|"
            r"click the link in (?:the )?(?:bio|description)|use (?:my )?code|flash sale|"
            r"special offer|cashback|money[- ]back guarantee|shop now|lowest price|coupon)\b",
            re.IGNORECASE,
        ),
        2,
    ),
    (
        "entertainment_vlog",
        "This content appears to be entertainment/lifestyle/vlog material rather than educational study content.",
        re.compile(
            r"\b(smash that like button|like and subscribe|ring the bell|vlog|prank|"
            r"celebrity gossip|red carpet|box office|music video|official lyrics|"
            r"unboxing|haul video|reaction video|drama alert|giveaway|merch drop)\b",
            re.IGNORECASE,
        ),
        2,
    ),
    (
        "personal_chat_record",
        "This content appears to be personal/transactional records (e.g., invoice, receipt, shopping list, or casual chat) rather than educational material.",
        re.compile(
            r"\b(invoice #|invoice number|order confirmation|tracking number|subtotal|grand total|"
            r"shipping address|billing address|payment received|grocery list|shopping list|"
            r"lol|lmao|brb|omg|idk|ttyl|hey guys what's up|see you tonight)\b",
            re.IGNORECASE,
        ),
        2,
    ),
    (
        "inappropriate_harmful",
        "This content contains inappropriate or non-educational material and cannot be uploaded.",
        re.compile(
            r"\b(pornography|explicit sexual|onlyfans|gambling tips|betting odds|casino bonus|"
            r"how to hack into|steal passwords|make a bomb|buy illegal drugs)\b",
            re.IGNORECASE,
        ),
        1,
    ),
]

_EDU_SIGNALS = re.compile(
    r"\b(definition|defined as|refers to|theorem|formula|equation|algorithm|concept|theory|"
    r"principle|hypothesis|experiment|chapter|section|lecture|module|lesson|study|learn|"
    r"process|function|system|method|model|analysis|example|therefore|because|however|"
    r"photosynthesis|biology|physics|chemistry|mathematics|history|economics|computer|data|"
    r"cell|energy|planet|cycle|variable|matrix|probability|architecture)\b",
    re.IGNORECASE,
)


@dataclass
class ModerationDecision:
    is_educational: bool
    category: str
    confidence: float
    reason: str
    method: str  # "llm" | "offline_heuristic"


def _build_excerpt(text: str, max_chars: int = 3200) -> str:
    """Sample beginning, middle, and end so long documents are represented fairly."""
    text = text.strip()
    if len(text) <= max_chars:
        return text
    part = max_chars // 3
    mid = len(text) // 2 - part // 2
    return (
        text[:part]
        + "\n\n[... middle excerpt ...]\n\n"
        + text[mid : mid + part]
        + "\n\n[... end excerpt ...]\n\n"
        + text[-part:]
    )


def classify_educational_offline(title: str, text: str) -> ModerationDecision:
    """Deterministic fallback classifier used when no LLM is configured or available."""
    combined = f"{title}\n{text}"
    words = re.findall(r"[A-Za-z]{2,}", text.lower())
    if len(words) < 15:
        return ModerationDecision(
            False, "gibberish", 0.9,
            "The uploaded content does not contain enough readable educational text.",
            "offline_heuristic",
        )
    unique_ratio = len(set(words)) / len(words)
    if len(words) >= 40 and unique_ratio < 0.08:
        return ModerationDecision(
            False, "gibberish", 0.85,
            "The uploaded content appears to be repetitive filler or gibberish rather than educational material.",
            "offline_heuristic",
        )

    edu_hits = len(_EDU_SIGNALS.findall(combined))
    for category, reason, pattern, threshold in _NON_EDU_RULES:
        hits = len(pattern.findall(combined))
        if hits >= threshold and (category == "inappropriate_harmful" or hits > edu_hits):
            return ModerationDecision(False, category, 0.8, reason, "offline_heuristic")

    return ModerationDecision(
        True, "educational", 0.6,
        "Accepted as educational material (offline check).",
        "offline_heuristic",
    )


def check_educational_content(
    doc: ExtractedDocument,
    llm: Optional[LLMProvider],
    settings: Settings,
    repo: Optional[Repository] = None,
    user_id: Optional[int] = None,
    task_id: Optional[str] = None,
) -> ModerationDecision:
    """Validate that `doc` is educational; raise NonEducationalContentError if rejected."""
    started = time.perf_counter()
    decision: Optional[ModerationDecision] = None
    prompt_tokens = completion_tokens = 0
    cost_usd = 0.0
    model = "offline-heuristic"
    status = "success"
    error_category: Optional[str] = None

    if llm is not None and (repo is None or repo.cost_today() < settings.daily_budget_usd):
        system = (PROMPTS_DIR / "content_moderation_prompt.md").read_text(encoding="utf-8")
        excerpt = neutralize_for_prompt(_build_excerpt(doc.full_text))
        user_msg = (
            f"Source type: {doc.source_type}\n"
            f"Title: {neutralize_for_prompt(doc.title)[:200]}\n"
            f"Upload filename: {doc.upload_name or 'none'}\n"
            f"URL: {doc.url or 'none'}\n\n"
            f"<uploaded_content>\n{excerpt}\n</uploaded_content>\n\n"
            "Classify whether this uploaded material is educational content. Return JSON only."
        )
        try:
            res = llm.complete_json(system, user_msg, max_tokens=300)
            prompt_tokens, completion_tokens, cost_usd, model = (
                res.prompt_tokens, res.completion_tokens, res.cost_usd, res.model
            )
            data = extract_json(res.text)
            is_edu = bool(data.get("is_educational", True))
            category = str(data.get("category") or ("educational" if is_edu else "other_non_educational"))
            confidence = float(data.get("confidence", 0.8))
            confidence = max(0.0, min(1.0, confidence))
            reason = str(data.get("reason") or "").strip() or (
                "Accepted as educational content."
                if is_edu
                else "Only educational, academic, or instructional content can be uploaded."
            )
            # Only reject when the model is reasonably confident it's non-educational
            if not is_edu and confidence < MIN_REJECT_CONFIDENCE:
                is_edu = True
            decision = ModerationDecision(is_edu, category, confidence, reason, "llm")
        except (ProviderError, json.JSONDecodeError, ValueError, TypeError) as exc:
            status = "fallback"
            error_category = exc.category if isinstance(exc, ProviderError) else "schema_validation"

    if decision is None:
        decision = classify_educational_offline(doc.title, doc.full_text)

    if repo is not None:
        repo.log_run(
            task_id=task_id,
            kind="agent",
            agent_name="educational_content_gate",
            user_id=user_id,
            status="error" if not decision.is_educational else status,
            reason=f"{'accepted' if decision.is_educational else 'rejected'} ({decision.category}): {decision.reason[:160]}",
            duration_ms=(time.perf_counter() - started) * 1000,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cost_usd=cost_usd,
            retry_count=0,
            error_category=error_category or (None if decision.is_educational else "non_educational_content"),
            schema_valid=1,
            model=model,
        )

    if not decision.is_educational:
        raise NonEducationalContentError(decision.reason, category=decision.category)

    return decision
