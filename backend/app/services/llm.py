"""Provider-agnostic LLM wrapper (Anthropic or OpenAI), JSON-first.

If no key is configured, callers should fall back to deterministic logic.
Use `is_enabled()` to branch. All methods are safe to call even without a
key (they raise LLMUnavailable, which callers catch)."""
from __future__ import annotations

import base64
import json
from typing import Any, Optional

from ..config import get_settings


class LLMUnavailable(RuntimeError):
    pass


def is_enabled() -> bool:
    return get_settings().llm_enabled


def provider_name() -> str:
    return get_settings().resolved_provider


def _extract_json(text: str) -> Any:
    """Best-effort parse of a JSON object/array from a model response."""
    text = text.strip()
    if text.startswith("```"):
        text = text.split("```", 2)[1] if "```" in text else text
        if text.startswith("json"):
            text = text[4:]
    text = text.strip().strip("`").strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = min((i for i in (text.find("{"), text.find("[")) if i != -1), default=-1)
        end = max(text.rfind("}"), text.rfind("]"))
        if start != -1 and end != -1 and end > start:
            return json.loads(text[start : end + 1])
        raise


def complete_json(system: str, user: str, max_tokens: int = 1500) -> Any:
    """Single-shot completion that must return JSON. Raises LLMUnavailable."""
    s = get_settings()
    provider = s.resolved_provider
    if provider == "anthropic":
        return _anthropic_json(s, system, user, max_tokens)
    if provider == "openai":
        return _openai_json(s, system, user, max_tokens)
    raise LLMUnavailable("No LLM provider configured")


def vision_extract(system: str, user: str, image_b64: str, media_type: str,
                   max_tokens: int = 800) -> Any:
    """Send an image + prompt, expect JSON back. Raises LLMUnavailable."""
    s = get_settings()
    provider = s.resolved_provider
    if provider == "anthropic":
        return _anthropic_vision(s, system, user, image_b64, media_type, max_tokens)
    if provider == "openai":
        return _openai_vision(s, system, user, image_b64, media_type, max_tokens)
    raise LLMUnavailable("No LLM provider configured")


# --------------------------------------------------------------------------- #
# Anthropic                                                                    #
# --------------------------------------------------------------------------- #
def _anthropic_client(s):
    try:
        from anthropic import Anthropic
    except Exception as e:  # pragma: no cover
        raise LLMUnavailable(f"anthropic sdk missing: {e}")
    return Anthropic(api_key=s.anthropic_api_key)


def _anthropic_json(s, system, user, max_tokens):
    client = _anthropic_client(s)
    msg = client.messages.create(
        model=s.anthropic_model,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": user}],
    )
    return _extract_json("".join(b.text for b in msg.content if b.type == "text"))


def _anthropic_vision(s, system, user, image_b64, media_type, max_tokens):
    client = _anthropic_client(s)
    msg = client.messages.create(
        model=s.anthropic_model,
        max_tokens=max_tokens,
        system=system,
        messages=[{
            "role": "user",
            "content": [
                {"type": "image", "source": {"type": "base64",
                 "media_type": media_type, "data": image_b64}},
                {"type": "text", "text": user},
            ],
        }],
    )
    return _extract_json("".join(b.text for b in msg.content if b.type == "text"))


# --------------------------------------------------------------------------- #
# OpenAI                                                                       #
# --------------------------------------------------------------------------- #
def _openai_client(s):
    try:
        from openai import OpenAI
    except Exception as e:  # pragma: no cover
        raise LLMUnavailable(f"openai sdk missing: {e}")
    return OpenAI(api_key=s.openai_api_key)


def _openai_json(s, system, user, max_tokens):
    client = _openai_client(s)
    resp = client.chat.completions.create(
        model=s.openai_model,
        max_tokens=max_tokens,
        response_format={"type": "json_object"},
        messages=[{"role": "system", "content": system},
                  {"role": "user", "content": user}],
    )
    return _extract_json(resp.choices[0].message.content or "{}")


def _openai_vision(s, system, user, image_b64, media_type, max_tokens):
    client = _openai_client(s)
    data_url = f"data:{media_type};base64,{image_b64}"
    resp = client.chat.completions.create(
        model=s.openai_model,
        max_tokens=max_tokens,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": [
                {"type": "text", "text": user},
                {"type": "image_url", "image_url": {"url": data_url}},
            ]},
        ],
    )
    return _extract_json(resp.choices[0].message.content or "{}")


def encode_image(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")
