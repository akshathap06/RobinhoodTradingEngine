"""Extract a ticker + context from a pasted screenshot.

Tries the LLM vision path first. If no LLM key is set, falls back to a
regex scan of any user-provided text. Returns a dict the API can use.
"""
from __future__ import annotations

import re
from typing import Optional

from . import llm

_VISION_SYSTEM = (
    "You read screenshots from trading apps (Robinhood, TradingView, brokerages), "
    "news headlines, and chat. Extract the primary stock being discussed."
)

_VISION_USER = (
    "Identify the single primary US-listed stock ticker shown. "
    "Return STRICT JSON: {\"symbol\": \"AAPL\" or null, \"company\": string|null, "
    "\"context\": short string describing what the image shows (price, chart pattern, "
    "headline, position P/L, etc.), \"sentiment_hint\": \"bullish\"|\"bearish\"|\"neutral\"}. "
    "If no ticker is identifiable, set symbol to null."
)

# Common false positives to reject if we regex-guess a ticker from text.
_STOPWORDS = {"USD", "CEO", "CFO", "ETF", "IPO", "GDP", "CPI", "FED", "SEC", "USA",
              "AI", "EPS", "P/E", "YOY", "ATH", "PM", "AM", "EST", "PT"}


def extract_from_image(raw: bytes, media_type: str,
                       user_text: Optional[str] = None) -> dict:
    if llm.is_enabled():
        try:
            b64 = llm.encode_image(raw)
            prompt = _VISION_USER
            if user_text:
                prompt += f"\n\nUser also wrote: {user_text}"
            data = llm.vision_extract(_VISION_SYSTEM, prompt, b64, media_type)
            if isinstance(data, dict):
                sym = data.get("symbol")
                if isinstance(sym, str):
                    data["symbol"] = sym.strip().upper().lstrip("$") or None
                data["method"] = "vision"
                return data
        except Exception as e:
            return {"symbol": _guess_from_text(user_text), "context": user_text,
                    "method": "fallback", "error": str(e)}
    return {"symbol": _guess_from_text(user_text), "context": user_text,
            "method": "fallback",
            "error": "LLM vision not configured; add an API key to read screenshots."}


def extract_from_text(text: str) -> dict:
    if llm.is_enabled():
        try:
            data = llm.complete_json(
                _VISION_SYSTEM,
                f"{_VISION_USER}\n\nText: {text}",
            )
            if isinstance(data, dict):
                sym = data.get("symbol")
                if isinstance(sym, str):
                    data["symbol"] = sym.strip().upper().lstrip("$") or None
                data["method"] = "llm"
                return data
        except Exception:
            pass
    return {"symbol": _guess_from_text(text), "context": text, "method": "regex"}


def _guess_from_text(text: Optional[str]) -> Optional[str]:
    if not text:
        return None
    # $TICKER takes priority
    dollar = re.findall(r"\$([A-Za-z]{1,5})\b", text)
    if dollar:
        return dollar[0].upper()
    candidates = re.findall(r"\b([A-Z]{1,5})\b", text)
    for c in candidates:
        if c not in _STOPWORDS:
            return c
    return None
