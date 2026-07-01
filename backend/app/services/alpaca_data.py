"""Alpaca Market Data v2 client (data only — trades execute via Robinhood).

Returns OHLCV DataFrames with the SAME column shape as market_data.get_history
(Open/High/Low/Close/Volume, tz-aware DatetimeIndex) so the rest of the engine
works unchanged. Also exposes latest NBBO quotes for microstructure features.

Free "Basic" plan uses the IEX feed. Historical bars work; the most recent ~15
min of SIP is restricted on the free plan, so we trade off slightly delayed
fills until/if the user upgrades to SIP.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

import pandas as pd
import requests

from ..config import get_settings

_DATA_URL = "https://data.alpaca.markets/v2"
_TF_MAP = {"1m": "1Min", "2m": "2Min", "5m": "5Min", "15m": "15Min", "1h": "1Hour", "1d": "1Day"}


def is_configured() -> bool:
    s = get_settings()
    return bool(s.alpaca_api_key and s.alpaca_secret_key)


def _headers() -> dict:
    s = get_settings()
    return {
        "APCA-API-KEY-ID": s.alpaca_api_key,
        "APCA-API-SECRET-KEY": s.alpaca_secret_key,
    }


def _to_frame(bars: list[dict]) -> pd.DataFrame:
    if not bars:
        return pd.DataFrame()
    df = pd.DataFrame(bars)
    df["t"] = pd.to_datetime(df["t"], utc=True)
    df = df.rename(columns={"o": "Open", "h": "High", "l": "Low", "c": "Close",
                            "v": "Volume", "vw": "VWAP_bar", "n": "Trades"})
    df = df.set_index("t").sort_index()
    keep = [c for c in ["Open", "High", "Low", "Close", "Volume", "VWAP_bar", "Trades"] if c in df]
    return df[keep]


def get_bars(symbol: str, timeframe: str = "5m", lookback_days: int = 5,
             limit: int = 10000) -> pd.DataFrame:
    """Historical OHLCV bars for one symbol."""
    tf = _TF_MAP.get(timeframe, timeframe)
    s = get_settings()
    start = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    params = {"timeframe": tf, "start": start, "limit": limit, "feed": s.alpaca_data_feed,
              "adjustment": "raw"}
    try:
        r = requests.get(f"{_DATA_URL}/stocks/{symbol.upper()}/bars",
                         headers=_headers(), params=params, timeout=15)
        if r.status_code != 200:
            return pd.DataFrame()
        return _to_frame(r.json().get("bars", []))
    except Exception:
        return pd.DataFrame()


def get_bars_multi(symbols: list[str], timeframe: str = "5m", lookback_days: int = 5,
                   limit: int = 10000) -> dict[str, pd.DataFrame]:
    """Historical bars for many symbols in one request (paginated)."""
    if not symbols:
        return {}
    tf = _TF_MAP.get(timeframe, timeframe)
    s = get_settings()
    start = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    out: dict[str, list] = {}
    page_token: Optional[str] = None
    try:
        while True:
            params = {"symbols": ",".join(sym.upper() for sym in symbols), "timeframe": tf,
                      "start": start, "limit": limit, "feed": s.alpaca_data_feed,
                      "adjustment": "raw"}
            if page_token:
                params["page_token"] = page_token
            r = requests.get(f"{_DATA_URL}/stocks/bars", headers=_headers(), params=params, timeout=20)
            if r.status_code != 200:
                break
            data = r.json()
            for sym, bars in (data.get("bars") or {}).items():
                out.setdefault(sym, []).extend(bars)
            page_token = data.get("next_page_token")
            if not page_token:
                break
    except Exception:
        pass
    return {sym: _to_frame(bars) for sym, bars in out.items()}


def latest_quotes(symbols: list[str]) -> dict[str, dict]:
    """Latest NBBO bid/ask per symbol (for spread / order-flow features)."""
    if not symbols:
        return {}
    s = get_settings()
    try:
        r = requests.get(f"{_DATA_URL}/stocks/quotes/latest",
                         headers=_headers(),
                         params={"symbols": ",".join(sym.upper() for sym in symbols),
                                 "feed": s.alpaca_data_feed}, timeout=10)
        if r.status_code != 200:
            return {}
        out = {}
        for sym, q in (r.json().get("quotes") or {}).items():
            bid, ask = q.get("bp"), q.get("ap")
            mid = (bid + ask) / 2 if bid and ask else None
            out[sym] = {
                "bid": bid, "ask": ask, "bid_size": q.get("bs"), "ask_size": q.get("as"),
                "mid": mid,
                "spread": (ask - bid) if (bid and ask) else None,
                "spread_bps": ((ask - bid) / mid * 10000) if (mid and bid and ask) else None,
            }
        return out
    except Exception:
        return {}
