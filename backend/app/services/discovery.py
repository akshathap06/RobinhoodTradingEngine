"""Auto-discovery of tradable candidates.

Instead of forcing the user to type tickers, we pull live candidates from free
Yahoo Finance screeners (gainers, most-active, small-cap momentum), then filter
to names that are AFFORDABLE for the current account size and liquid enough to
trade. The autotrader then runs full multi-agent analysis on the result and only
buys the genuinely bullish ones.
"""
from __future__ import annotations

import yfinance as yf

# Momentum / activity screeners that tend to surface bullish movers.
_SCREENS = ["day_gainers", "small_cap_gainers", "aggressive_small_caps", "most_actives"]


# Larger / steadier names for a moderate-risk profile.
_MODERATE_SCREENS = [
    "day_gainers", "most_actives", "undervalued_growth_stocks", "growth_technology_stocks",
]


def discover(
    max_price: float,
    min_price: float = 1.0,
    min_dollar_volume: float = 2_000_000.0,
    limit: int = 12,
    screens: list[str] | None = None,
) -> list[str]:
    """Return up to `limit` symbols that are bullish-leaning, affordable
    (min_price <= price <= max_price), and liquid (price*vol >= floor)."""
    found: dict[str, dict] = {}
    for key in (screens or _SCREENS):
        try:
            res = yf.screen(key, count=25)
        except Exception:
            continue
        quotes = res.get("quotes", []) if isinstance(res, dict) else []
        for q in quotes:
            sym = (q.get("symbol") or "").upper()
            price = q.get("regularMarketPrice")
            vol = q.get("regularMarketVolume") or 0
            if not sym or not price:
                continue
            if not sym.isalpha() or len(sym) > 5:  # skip warrants/ADRs/odd tickers
                continue
            if price < min_price or price > max_price:
                continue
            dollar_vol = price * vol
            if dollar_vol < min_dollar_volume:
                continue
            if sym not in found or dollar_vol > found[sym]["dv"]:
                found[sym] = {"price": price, "dv": dollar_vol, "src": key}
    ranked = sorted(found.items(), key=lambda kv: kv[1]["dv"], reverse=True)
    return [sym for sym, _ in ranked[:limit]]
