"""Free web search via DuckDuckGo (ddgs). No API key required.

Used by the news/macro agents to hunt for catalysts, politics, mergers and
deals the broker feed won't surface.
"""
from __future__ import annotations

from typing import Optional


def search_text(query: str, max_results: int = 6, timelimit: Optional[str] = "m") -> list[dict]:
    """Return [{title, href, body}]. timelimit: d|w|m|y."""
    try:
        from ddgs import DDGS
    except Exception:
        return []
    try:
        with DDGS() as ddgs:
            return list(ddgs.text(query, max_results=max_results, timelimit=timelimit))
    except Exception:
        return []


def search_news(query: str, max_results: int = 8) -> list[dict]:
    """Return [{title, url, source, date, body}] from DDG news."""
    try:
        from ddgs import DDGS
    except Exception:
        return []
    try:
        with DDGS() as ddgs:
            return list(ddgs.news(query, max_results=max_results))
    except Exception:
        return []
