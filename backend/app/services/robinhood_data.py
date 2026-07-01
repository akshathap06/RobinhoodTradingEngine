"""Robinhood market-DATA helpers (read-only, full consolidated tape).

Why this exists: the free Alpaca IEX feed reports only ~2-3% of real volume,
which cripples RVOL / volume features. Robinhood's MCP returns the REAL
consolidated tape — true intraday volume, SIP bid/ask, and daily fundamentals
(average volume, float, market cap, 52-week range). That is the single biggest
lever on model quality, and it's already authenticated.

Everything here is batched (one MCP round-trip per call covers many symbols)
and TTL-cached, because each MCP session costs ~1-2s. Returns OHLCV DataFrames
with the same shape as market_data.get_history so the engine is drop-in.

The MCP client is async; this module bridges to sync (the feature/scan code is
sync and runs in worker threads) by running each coroutine on a private loop in
a dedicated thread, which is safe whether or not an event loop is already
running on the calling thread.
"""
from __future__ import annotations

import asyncio
import threading
import time
from datetime import datetime, timedelta, timezone

import pandas as pd

from ..execution import robinhood_mcp as rh

_BAR_TTL = 45.0        # intraday bars: refresh ~ every bar
_FUND_TTL = 300.0      # fundamentals change daily
_QUOTE_TTL = 8.0       # quotes: near real-time

_bars_cache: dict[tuple, tuple[float, pd.DataFrame]] = {}
_fund_cache: dict[str, tuple[float, dict]] = {}
_quote_cache: dict[str, tuple[float, dict]] = {}

_RH_INTERVAL = {"1m": "5minute", "2m": "5minute", "5m": "5minute",
                "15m": "10minute", "1h": "hour", "1d": "day"}


def is_configured() -> bool:
    return rh.is_authenticated()


def _run(coro):
    """Run an async coroutine to completion from sync code on a private loop."""
    box: dict = {}

    def worker():
        loop = asyncio.new_event_loop()
        try:
            box["v"] = loop.run_until_complete(coro)
        except Exception as e:  # noqa: BLE001
            box["e"] = e
        finally:
            loop.close()

    t = threading.Thread(target=worker, daemon=True)
    t.start()
    t.join()
    if "e" in box:
        raise box["e"]
    return box.get("v")


def _f(x, default=None):
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


# --------------------------------------------------------------------------- #
# Intraday OHLCV bars (REAL volume)                                            #
# --------------------------------------------------------------------------- #
def _bars_to_frame(bars: list[dict], regular_only: bool = True) -> pd.DataFrame:
    if not bars:
        return pd.DataFrame()
    rows = []
    for b in bars:
        if regular_only and b.get("session") not in (None, "reg"):
            continue
        rows.append({
            "t": pd.to_datetime(b["begins_at"], utc=True),
            "Open": _f(b["open_price"]), "High": _f(b["high_price"]),
            "Low": _f(b["low_price"]), "Close": _f(b["close_price"]),
            "Volume": _f(b.get("volume"), 0.0),
        })
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows).set_index("t").sort_index()
    return df


def get_historicals_multi(symbols: list[str], interval: str = "5m",
                          lookback_days: int = 40) -> dict[str, pd.DataFrame]:
    """Real-volume OHLCV bars for many symbols (batched + cached)."""
    if not symbols or not is_configured():
        return {}
    iv = _RH_INTERVAL.get(interval, "5minute")
    now = time.time()
    out: dict[str, pd.DataFrame] = {}
    need: list[str] = []
    for s in symbols:
        key = (s.upper(), iv)
        hit = _bars_cache.get(key)
        if hit and now - hit[0] < _BAR_TTL:
            out[s.upper()] = hit[1]
        else:
            need.append(s.upper())

    if need:
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=lookback_days)
        try:
            res = _run(rh._call("get_equity_historicals", {
                "symbols": need, "interval": iv,
                "start_time": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "end_time": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
            }))
            results = (res or {}).get("data", {}).get("results", []) if isinstance(res, dict) else []
            got = {r.get("symbol"): _bars_to_frame(r.get("bars", [])) for r in results
                   if isinstance(r, dict)}
            for s in need:
                df = got.get(s, pd.DataFrame())
                _bars_cache[(s, iv)] = (now, df)
                out[s] = df
        except Exception:
            for s in need:
                out.setdefault(s, pd.DataFrame())
    return out


def get_bars(symbol: str, interval: str = "5m", lookback_days: int = 40) -> pd.DataFrame:
    return get_historicals_multi([symbol], interval, lookback_days).get(symbol.upper(), pd.DataFrame())


# --------------------------------------------------------------------------- #
# Fundamentals (REAL RVOL, float, market cap, 52w range)                       #
# --------------------------------------------------------------------------- #
def get_fundamentals_multi(symbols: list[str]) -> dict[str, dict]:
    if not symbols or not is_configured():
        return {}
    now = time.time()
    out: dict[str, dict] = {}
    need: list[str] = []
    for s in symbols:
        hit = _fund_cache.get(s.upper())
        if hit and now - hit[0] < _FUND_TTL:
            out[s.upper()] = hit[1]
        else:
            need.append(s.upper())

    if need:
        try:
            res = _run(rh._call("get_equity_fundamentals", {"symbols": need}))
            results = (res or {}).get("data", {}).get("results", []) if isinstance(res, dict) else []
            for r in results:
                if not isinstance(r, dict):
                    continue
                sym = (r.get("symbol") or "").upper()
                vol = _f(r.get("volume"), 0.0) or 0.0
                avg30 = _f(r.get("average_volume_30_days")) or _f(r.get("average_volume")) or 0.0
                hi52 = _f(r.get("high_52_weeks"))
                lo52 = _f(r.get("low_52_weeks"))
                day_open = _f(r.get("open"))
                fund = {
                    "volume": vol,
                    "avg_volume_30d": avg30,
                    "rvol": (vol / avg30) if avg30 else None,
                    "float": _f(r.get("float")),
                    "market_cap": _f(r.get("market_cap")),
                    "shares_outstanding": _f(r.get("shares_outstanding")),
                    "high_52w": hi52, "low_52w": lo52,
                    "day_open": day_open, "day_high": _f(r.get("high")),
                    "day_low": _f(r.get("low")),
                    "pe_ratio": _f(r.get("pe_ratio")),
                }
                _fund_cache[sym] = (now, fund)
                out[sym] = fund
        except Exception:
            pass
    return out


# --------------------------------------------------------------------------- #
# Real-time quotes (SIP bid/ask + previous close)                              #
# --------------------------------------------------------------------------- #
_earn_cache: dict = {"ts": 0.0, "days": 0, "syms": set()}
_trad_cache: dict[str, tuple[float, dict]] = {}
_EARN_TTL = 3 * 3600.0
_TRAD_TTL = 1800.0


def upcoming_earnings(days: int = 2) -> set[str]:
    """Symbols reporting earnings within `days` (today inclusive). Cached ~3h.

    Intraday longs into an earnings print are a coin-flip gap risk, so the engine
    skips fresh entries on these names."""
    if not is_configured():
        return set()
    now = time.time()
    if now - _earn_cache["ts"] < _EARN_TTL and _earn_cache["days"] == days:
        return _earn_cache["syms"]
    from datetime import date
    try:
        res = _run(rh._call("get_earnings_calendar", {
            "start_date": date.today().isoformat(), "days": max(1, days)}))
        results = (res or {}).get("data", {}).get("results", []) if isinstance(res, dict) else []
        syms = {(r.get("symbol") or "").upper() for r in results
                if isinstance(r, dict) and r.get("symbol")}
        _earn_cache.update({"ts": now, "days": days, "syms": syms})
        return syms
    except Exception:
        return _earn_cache["syms"]


def get_tradability(account_number: str, symbols: list[str]) -> dict[str, dict]:
    """Per-symbol tradability/halt check (batched, <=10 symbols/call, cached)."""
    if not symbols or not is_configured() or not account_number:
        return {}
    now = time.time()
    out: dict[str, dict] = {}
    need: list[str] = []
    for s in symbols:
        hit = _trad_cache.get(s.upper())
        if hit and now - hit[0] < _TRAD_TTL:
            out[s.upper()] = hit[1]
        else:
            need.append(s.upper())
    for i in range(0, len(need), 10):
        chunk = need[i:i + 10]
        try:
            res = _run(rh._call("get_equity_tradability",
                                {"account_number": account_number, "symbols": chunk}))
            results = (res or {}).get("data", {}).get("results", []) if isinstance(res, dict) else []
            for r in results:
                if not isinstance(r, dict):
                    continue
                sym = (r.get("symbol") or "").upper()
                info = {
                    "tradeable": bool(r.get("tradeable")),
                    "state": r.get("state"),
                    "fractional": r.get("fractional_tradability") == "tradable",
                    "halted": r.get("state") not in (None, "active"),
                }
                _trad_cache[sym] = (now, info)
                out[sym] = info
        except Exception:
            pass
    return out


_movers_cache: dict = {"ts": 0.0, "syms": []}
_MOVERS_TTL = 900.0
_MOVER_KEYWORDS = ("mover", "popular", "active", "gainer", "volatile", "trending", "upcoming")


def curated_movers(limit: int = 25) -> list[str]:
    """Symbols from Robinhood's own curated lists (Daily Movers, Most Popular,
    etc.) — a real-time, retail-flow view of what's in play today. Cached ~15m."""
    if not is_configured():
        return []
    now = time.time()
    if now - _movers_cache["ts"] < _MOVERS_TTL and _movers_cache["syms"]:
        return _movers_cache["syms"]
    syms: list[str] = []
    try:
        res = _run(rh._call("get_popular_watchlists", {}))
        lists = (res or {}).get("data", {}).get("lists", []) if isinstance(res, dict) else []
        picked = [lst.get("id") for lst in lists
                  if isinstance(lst, dict) and lst.get("id")
                  and any(k in str(lst.get("display_name", "")).lower() for k in _MOVER_KEYWORDS)]
        for lid in picked[:3]:
            try:
                items = _run(rh._call("get_watchlist_items", {"list_id": lid}))
                for sym in sorted(rh.extract_symbols(items)):
                    if sym not in syms:
                        syms.append(sym)
            except Exception:
                continue
    except Exception:
        pass
    _movers_cache.update({"ts": now, "syms": syms[:limit]})
    return _movers_cache["syms"]


# Liquid, frequently-volatile names that usually trade under $5 — a small-account
# seed pool so the scanner always has cheap candidates even when RH's movers skew
# expensive. The price/RVOL filters below still decide what's actually tradable.
_LOW_PRICE_SEED = [
    "SMFA", "SOFI", "MARA", "RIOT", "PLUG", "NIO", "F", "SNAP", "LCID", "RIVN",
    "BBAI", "SOUN", "CLSK", "WULF", "IQ", "GRAB", "PCG", "AAL", "NOK", "RIG",
    "VALE", "KGC", "HBAN", "GOLD", "CIFR", "OPEN", "CHPT", "AMCR",
]


def affordable_movers(max_price: float, min_rvol: float = 1.2, limit: int = 12) -> list[str]:
    """Curated movers + low-price seed, filtered to affordable price and elevated
    RVOL (in play). Geared to a small account hunting cheap, volatile names."""
    syms = curated_movers(40)
    for s in _LOW_PRICE_SEED:
        if s not in syms:
            syms.append(s)
    if not syms:
        return []
    quotes = get_quotes_multi(syms)
    funds = get_fundamentals_multi(syms)
    scored = []
    for s in syms:
        q = quotes.get(s, {}); fnd = funds.get(s, {})
        last = q.get("last")
        if not last or last > max_price or last < 0.5:
            continue
        rvol = fnd.get("rvol") or 0
        if rvol < min_rvol:
            continue
        scored.append((s, rvol))
    scored.sort(key=lambda t: -t[1])
    return [s for s, _ in scored[:limit]]


def get_quotes_multi(symbols: list[str]) -> dict[str, dict]:
    if not symbols or not is_configured():
        return {}
    now = time.time()
    out: dict[str, dict] = {}
    need: list[str] = []
    for s in symbols:
        hit = _quote_cache.get(s.upper())
        if hit and now - hit[0] < _QUOTE_TTL:
            out[s.upper()] = hit[1]
        else:
            need.append(s.upper())

    if need:
        try:
            res = _run(rh._call("get_equity_quotes", {"symbols": need}))
            results = (res or {}).get("data", {}).get("results", []) if isinstance(res, dict) else []
            for r in results:
                q = (r or {}).get("quote", {}) if isinstance(r, dict) else {}
                sym = (q.get("symbol") or "").upper()
                if not sym:
                    continue
                bid, ask = _f(q.get("bid_price")), _f(q.get("ask_price"))
                last = _f(q.get("last_trade_price")) or _f(q.get("last_non_reg_trade_price"))
                prev = _f(q.get("previous_close"))
                mid = (bid + ask) / 2 if (bid and ask) else last
                quote = {
                    "bid": bid, "ask": ask, "last": last, "previous_close": prev,
                    "mid": mid, "state": q.get("state"),
                    "spread": (ask - bid) if (bid and ask) else None,
                    "spread_bps": ((ask - bid) / mid * 10000) if (mid and bid and ask and mid > 0) else None,
                    "gap_pct": ((last - prev) / prev * 100) if (last and prev) else None,
                }
                _quote_cache[sym] = (now, quote)
                out[sym] = quote
        except Exception:
            pass
    return out
