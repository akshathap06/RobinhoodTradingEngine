"""Resolve open journal trades against real market data.

For each open trade we replay the bars AFTER entry and apply the exact same
triple-barrier the model was trained on: target hit first = win, stop hit first
= loss, neither within the horizon = timeout (scored by drift). This closes the
learning loop — every paper/live entry gets a truthful outcome and realized R.
"""
from __future__ import annotations

import pandas as pd

from ..store import trade_memory
from . import robinhood_data


def reconcile_open() -> int:
    """Resolve any open trades whose outcome is now known. Returns # resolved."""
    open_trades = trade_memory.open_trades()
    if not open_trades:
        return 0

    # Fetch bars per interval in one batch each.
    by_iv: dict[str, list[str]] = {}
    for t in open_trades:
        by_iv.setdefault(t.get("interval", "5m"), []).append(t["symbol"])
    bars_cache: dict[tuple[str, str], pd.DataFrame] = {}
    for iv, syms in by_iv.items():
        try:
            got = robinhood_data.get_historicals_multi(sorted(set(syms)), iv, lookback_days=10)
            for s, df in got.items():
                bars_cache[(s, iv)] = df
        except Exception:
            continue

    resolved = 0
    for t in open_trades:
        df = bars_cache.get((t["symbol"], t.get("interval", "5m")))
        if df is None or df.empty:
            continue
        try:
            if _resolve_one(t, df):
                resolved += 1
        except Exception:
            continue
    return resolved


def _resolve_one(t: dict, df: pd.DataFrame) -> bool:
    ts_open = pd.Timestamp(t["ts_open"])
    if ts_open.tzinfo is None:
        ts_open = ts_open.tz_localize("UTC")
    after = df[df.index > ts_open]
    if after.empty:
        return False

    entry, stop, target = t["entry"], t["stop"], t["target"]
    risk = t.get("risk") or (entry - stop)
    if not risk or risk <= 0:
        return False
    horizon = int(t.get("horizon", 16))

    highs = after["High"].values
    lows = after["Low"].values
    closes = after["Close"].values
    n = len(after)

    for i in range(n):
        if lows[i] <= stop:
            trade_memory.resolve(t["id"], "loss", stop, (stop - entry) / risk, i + 1, "stop")
            return True
        if highs[i] >= target:
            trade_memory.resolve(t["id"], "win", target, (target - entry) / risk, i + 1, "target")
            return True
        if i + 1 >= horizon:
            px = float(closes[i])
            status = "win" if (px - entry) / risk >= 0 else "loss"
            # horizon timeout is recorded as 'timeout' for stats clarity
            trade_memory.resolve(t["id"], "timeout", px, (px - entry) / risk, i + 1, "timeout")
            return True
    return False  # not enough bars yet; still open
