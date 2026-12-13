"""Canonical token accounting across provider dialects.

Every OpenAI-shaped endpoint returns the same three numbers under slightly
different names — Chat Completions says `prompt_tokens` / `completion_tokens`,
the Responses API says `input_tokens` / `output_tokens` — and each provider
adds its own spelling for the cache split. The harness stores the provider's
dict verbatim for audit, and this module adds the canonical fields the rest of
Neuman reads: `prompt_tokens`, `completion_tokens`, `total_tokens`,
`prompt_tokens_details.cached_tokens` and
`completion_tokens_details.reasoning_tokens`.

The alternative — every reader knowing DeepSeek's `prompt_cache_hit_tokens`,
OpenAI's `prompt_tokens_details.cached_tokens`, and whichever spelling the next
endpoint invents — is how one figure gets counted twice or not at all. The
canonical fields are additive: raw provider keys stay in the dict so an audit
read still sees exactly what the provider said.
"""

from __future__ import annotations

from typing import Any

__all__ = [
    "cached_input_tokens",
    "input_tokens",
    "normalise_usage",
    "output_tokens",
    "reasoning_tokens",
    "total_tokens",
]


def _int(value: Any) -> int:
    """A non-negative integer from JSON, or 0.

    Providers type these loosely: a count can arrive as a number, a numeric
    string, or a float with no fraction. A bad field must not raise after the
    tokens have already been spent, which is the failure mode the pricing code
    already guards against.
    """

    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return max(value, 0)
    if isinstance(value, float):
        return max(int(value), 0)
    if isinstance(value, str):
        text = value.strip()
        if text.isdigit():
            return int(text)
    return 0


def input_tokens(usage: dict[str, Any] | None) -> int:
    """Input tokens, including the cached subset (OpenAI's `prompt_tokens`)."""

    if not usage:
        return 0
    return _int(usage.get("prompt_tokens")) or _int(usage.get("input_tokens"))


def output_tokens(usage: dict[str, Any] | None) -> int:
    """Output tokens, including reasoning (OpenAI's `completion_tokens`)."""

    if not usage:
        return 0
    return _int(usage.get("completion_tokens")) or _int(usage.get("output_tokens"))


def total_tokens(usage: dict[str, Any] | None) -> int:
    """The provider's total when it sent one, otherwise input plus output."""

    if not usage:
        return 0
    return _int(usage.get("total_tokens")) or input_tokens(usage) + output_tokens(usage)


def cached_input_tokens(usage: dict[str, Any] | None) -> int:
    """The part of the input that hit a provider cache.

    OpenAI-style endpoints put it in `prompt_tokens_details.cached_tokens`; a
    DeepSeek-style pair calls it `prompt_cache_hit_tokens`. Both are subsets of
    the input, never an additional count, so the result is clamped to the
    input. Anthropic's `cache_read_input_tokens` is accepted for the same
    reason, even though every endpoint Neuman ships is OpenAI-shaped today.
    """

    if not usage:
        return 0
    cached = 0
    for parent in ("prompt_tokens_details", "input_tokens_details"):
        details = usage.get(parent)
        if not isinstance(details, dict):
            continue
        for key in ("cached_tokens", "cache_read_tokens", "cache_read_input_tokens"):
            cached = _int(details.get(key))
            if cached:
                break
        if cached:
            break
    if not cached:
        for key in ("prompt_cache_hit_tokens", "cache_read_input_tokens", "cached_tokens"):
            cached = _int(usage.get(key))
            if cached:
                break
    return min(cached, input_tokens(usage))


def reasoning_tokens(usage: dict[str, Any] | None) -> int:
    """The part of the output the model spent thinking, when reported.

    Chat Completions calls it `completion_tokens_details`; the Responses API
    calls it `output_tokens_details`. Both are subsets of the output count.
    """

    if not usage:
        return 0
    for parent in ("completion_tokens_details", "output_tokens_details"):
        details = usage.get(parent)
        if isinstance(details, dict):
            return min(_int(details.get("reasoning_tokens")), output_tokens(usage))
    return 0


def normalise_usage(usage: dict[str, Any] | None) -> dict[str, Any]:
    """Return `usage` with the canonical fields filled in.

    The provider's own keys are preserved. The canonical fields are the ones
    every reader in Neuman uses, so a local llama.cpp that reports only
    prompt/completion/total and a hosted DeepSeek that adds a cache split end
    up with the same shape by the time they reach the log.
    """

    if not isinstance(usage, dict):
        return {}

    result = dict(usage)
    prompt = input_tokens(result)
    completion = output_tokens(result)
    total = total_tokens(result)

    if prompt or "prompt_tokens" in result or "input_tokens" in result:
        result["prompt_tokens"] = prompt
    if completion or "completion_tokens" in result or "output_tokens" in result:
        result["completion_tokens"] = completion
    if total or "total_tokens" in result:
        result["total_tokens"] = total

    cached = cached_input_tokens(result)
    details = result.get("prompt_tokens_details")
    if cached or isinstance(details, dict):
        result["prompt_tokens_details"] = {
            **(details if isinstance(details, dict) else {}),
            "cached_tokens": cached,
        }

    reasoning = reasoning_tokens(result)
    completion_details = result.get("completion_tokens_details")
    if reasoning or isinstance(completion_details, dict):
        result["completion_tokens_details"] = {
            **(completion_details if isinstance(completion_details, dict) else {}),
            "reasoning_tokens": reasoning,
        }

    return result
