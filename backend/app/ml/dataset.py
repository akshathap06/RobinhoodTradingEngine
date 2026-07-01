"""Build a supervised training table from Alpaca historical bars.

For every symbol: fetch bars -> build causal features -> triple-barrier labels
-> concat. Each row also carries the symbol + timestamp so the trainer can do a
time-ordered, purged walk-forward split (no leakage across the embargo gap).
"""
from __future__ import annotations

import pandas as pd

from ..services import alpaca_data, discovery, market_data, robinhood_data
from . import features as F
from . import labeling


def _bars(symbol: str, interval: str, lookback_days: int) -> pd.DataFrame:
    # Robinhood = REAL consolidated volume (best for volume/RVOL features).
    if robinhood_data.is_configured():
        df = robinhood_data.get_bars(symbol, interval=interval, lookback_days=lookback_days)
        if df is not None and len(df) >= 60:
            return df
    if alpaca_data.is_configured():
        df = alpaca_data.get_bars(symbol, timeframe=interval, lookback_days=lookback_days)
        if df is not None and len(df) >= 60:
            return df
    period = f"{min(lookback_days, 7)}d" if interval in ("1m", "2m") else f"{min(lookback_days, 59)}d"
    return market_data.get_history(symbol, period=period, interval=interval)


def build_dataset(symbols: list[str], interval: str = "5m", lookback_days: int = 45,
                  tp_mult: float = 1.8, sl_mult: float = 1.3, horizon: int = 12,
                  verbose: bool = True) -> pd.DataFrame:
    # Market-context frame (SPY/QQQ) shared across all symbols.
    spy = _bars("SPY", interval, lookback_days)
    qqq = _bars("QQQ", interval, lookback_days)
    market_ctx = F.market_context(spy, qqq)
    if verbose:
        print(f"Market context: {'built' if market_ctx is not None else 'unavailable'}")

    frames: list[pd.DataFrame] = []
    for sym in symbols:
        try:
            df = _bars(sym, interval, lookback_days)
            if df is None or len(df) < 80:
                if verbose:
                    print(f"  {sym:<6} skip (insufficient bars)")
                continue
            feats = F.build_features(df, market_ctx=market_ctx)
            if feats.empty:
                continue
            labs = labeling.triple_barrier(df, feats["atr"], tp_mult, sl_mult, horizon)
            tbl = feats.join(labs)
            tbl["symbol"] = sym.upper()
            tbl["ts"] = tbl.index
            tbl = tbl.dropna(subset=["label"] + F.FEATURES)
            frames.append(tbl)
            if verbose:
                setups = tbl[tbl["setup"] == 1]
                wr = setups["label"].mean() * 100 if len(setups) else 0
                print(f"  {sym:<6} rows={len(tbl):<5} setups={len(setups):<5} setup_win%={wr:4.1f}")
        except Exception as e:
            if verbose:
                print(f"  {sym:<6} error: {e}")
            continue
    if not frames:
        return pd.DataFrame()
    data = pd.concat(frames).sort_values("ts").reset_index(drop=True)
    return data


def default_universe(interval: str = "5m") -> list[str]:
    """Liquid, volatile, mostly low-priced movers + a couple of context names."""
    base = ["TSLA", "AMD", "NVDA", "SOFI", "PLTR", "MARA", "RIOT", "NIO", "F",
            "AAL", "INTC", "LCID", "RIVN", "PLUG", "HOOD", "AMC", "BBAI", "SPY", "QQQ"]
    try:
        for s in (discovery.discover(max_price=30, limit=20) or []):
            if s and s not in base:
                base.append(s)
    except Exception:
        pass
    return base
