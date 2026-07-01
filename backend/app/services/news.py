"""News + catalyst aggregation from free sources.

Combines yfinance's per-ticker news feed with DuckDuckGo news/web search,
then does lightweight keyword categorization (earnings / M&A / analyst /
macro / politics) so downstream agents can reason over catalysts.
"""
from __future__ import annotations

import yfinance as yf

from ..models import NewsItem
from . import web_search

_CATEGORY_KEYWORDS = {
    "earnings": ["earnings", "eps", "revenue", "guidance", "quarter", "beats", "misses"],
    "m&a": ["merger", "acquisition", "acquire", "buyout", "takeover", "deal", "stake"],
    "analyst": ["upgrade", "downgrade", "price target", "initiates", "rating", "overweight",
                "underweight", "buy rating", "sell rating"],
    "macro": ["fed", "inflation", "cpi", "rates", "interest rate", "jobs", "gdp",
              "recession", "tariff", "yields"],
    "politics": ["congress", "senate", "white house", "regulation", "antitrust", "sanction",
                 "election", "policy", "lawsuit", "doj", "ftc", "sec "],
}


def _categorize(text: str) -> str:
    low = (text or "").lower()
    for cat, kws in _CATEGORY_KEYWORDS.items():
        if any(k in low for k in kws):
            return cat
    return "general"


def _from_yfinance(symbol: str) -> list[NewsItem]:
    items: list[NewsItem] = []
    try:
        raw = yf.Ticker(symbol).news or []
    except Exception:
        raw = []
    for n in raw:
        content = n.get("content", n)  # newer yfinance nests under "content"
        title = content.get("title") or n.get("title")
        if not title:
            continue
        url = None
        if isinstance(content.get("canonicalUrl"), dict):
            url = content["canonicalUrl"].get("url")
        url = url or n.get("link")
        provider = content.get("provider", {})
        source = provider.get("displayName") if isinstance(provider, dict) else n.get("publisher")
        published = content.get("pubDate") or n.get("providerPublishTime")
        summary = content.get("summary") or content.get("description")
        items.append(
            NewsItem(
                title=title,
                source=source,
                url=url,
                published=str(published) if published else None,
                summary=summary,
                category=_categorize(f"{title} {summary or ''}"),
            )
        )
    return items


def _from_web(symbol: str, name: str | None) -> list[NewsItem]:
    label = name or symbol
    query = f"{label} stock news earnings merger acquisition analyst rating"
    items: list[NewsItem] = []
    for n in web_search.search_news(query, max_results=8):
        title = n.get("title")
        if not title:
            continue
        items.append(
            NewsItem(
                title=title,
                source=n.get("source"),
                url=n.get("url"),
                published=n.get("date"),
                summary=n.get("body"),
                category=_categorize(f"{title} {n.get('body', '')}"),
            )
        )
    return items


def get_news(symbol: str, name: str | None = None, deep: bool = True) -> list[NewsItem]:
    seen: set[str] = set()
    out: list[NewsItem] = []
    for item in _from_yfinance(symbol) + (_from_web(symbol, name) if deep else []):
        key = (item.title or "").strip().lower()[:80]
        if key and key not in seen:
            seen.add(key)
            out.append(item)
    return out[:20]


def get_macro_context() -> list[dict]:
    """Top-level market/macro/political headlines, ticker-agnostic."""
    return web_search.search_news(
        "stock market today fed interest rates inflation economy policy", max_results=6
    )
