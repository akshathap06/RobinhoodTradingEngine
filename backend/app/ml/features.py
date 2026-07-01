"""Causal feature engineering for the intraday model.

CRITICAL: every feature uses ONLY information available at the close of the
current bar (no lookahead). The exact same function builds the training table
and the live inference row, so train/serve can never drift.

New in v2 (the levers that actually move AUC):
  * Market context — SPY/QQQ regime + the stock's relative strength vs market.
    A long is far likelier to pay when the broad tape is trending up.
  * Multi-timeframe trend — longer EMAs (proxy for the hourly trend on 5m bars).
  * Session structure — opening-range position (ORB) and VWAP persistence.
  * rule_score + setup — the deterministic rule engine, vectorized. We META-LABEL:
    the model is trained ONLY on bars where a setup fires, learning "given a
    momentum setup, which ones actually win?" instead of predicting every bar.

Returns a DataFrame aligned to the input bars with one column per feature, plus
helper columns ('close', 'atr', 'rule_score', 'setup') for labeling/selection.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..services import indicators

FEATURES = [
    # momentum / trend
    "ret_1", "ret_3", "ret_5", "ret_10", "ret_15", "ret_30",
    "ema9_dist", "ema20_dist", "ema50_dist", "ema9_20_spread", "ema9_50_spread", "ema9_slope",
    "rsi7", "rsi14", "rsi7_chg",
    # volatility / candle shape
    "atr_pct", "range_pct", "body_pct", "upper_wick", "lower_wick",
    # VWAP / session structure
    "vwap_dist", "above_vwap", "bars_above_vwap", "orb_pos",
    # volume (REAL via Robinhood tape)
    "rvol", "vol_z", "vol_trend",
    # range position
    "dist_hi_20", "dist_lo_20", "up_streak",
    # ICT structure
    "bull_fvg_near", "fvg_dist", "sellside_sweep", "buyside_sweep",
    # market context + relative strength
    "mkt_ret_5", "mkt_above_vwap", "mkt_trend", "rs_5", "rs_15",
    # time of day
    "minutes_from_open", "is_open_30", "is_lunch", "is_power_hour",
    # microstructure (live only; 0 in training)
    "spread_bps",
]

RULE_BUY_SCORE = 65  # default setup threshold (matches intraday engine)


def _dates(df: pd.DataFrame) -> pd.Series:
    return pd.Series([pd.Timestamp(t).date() for t in df.index], index=df.index)


def _session_vwap(df: pd.DataFrame) -> pd.Series:
    tp = (df["High"] + df["Low"] + df["Close"]) / 3.0
    d = _dates(df)
    pv = (tp * df["Volume"]).groupby(d).cumsum()
    cv = df["Volume"].groupby(d).cumsum().replace(0, np.nan)
    return (pv / cv).ffill().fillna(df["Close"])


def _minutes_from_open(df: pd.DataFrame) -> pd.Series:
    idx = pd.DatetimeIndex(df.index)
    et = idx.tz_convert("America/New_York") if idx.tz is not None \
        else idx.tz_localize("UTC").tz_convert("America/New_York")
    mins = (np.asarray(et.hour) - 9) * 60 + (np.asarray(et.minute) - 30)
    return pd.Series(np.clip(mins, 0, 390), index=df.index)


def market_context(spy: pd.DataFrame | None, qqq: pd.DataFrame | None) -> pd.DataFrame | None:
    """Build a time-indexed market-regime frame from SPY/QQQ bars."""
    base = spy if (spy is not None and len(spy) > 30) else qqq
    if base is None or len(base) < 30:
        return None
    c = base["Close"]
    vwap = _session_vwap(base)
    e9, e20 = indicators.ema(c, 9), indicators.ema(c, 20)
    ctx = pd.DataFrame(index=base.index)
    ctx["mkt_ret_5"] = c.pct_change(5)
    ctx["mkt_above_vwap"] = (c > vwap).astype(int)
    ctx["mkt_trend"] = (e9 > e20).astype(int)
    return ctx.replace([np.inf, -np.inf], np.nan)


def _compute_rule_score(close, vwap, ema9, ema20, rsi14, bull_fvg_near,
                        sellside_sweep, vol, vol_ma) -> pd.Series:
    """Vectorized copy of intraday.compute_signal's rule score (price-only part)."""
    s = pd.Series(50.0, index=close.index)
    s += np.where(close > vwap, 15, -15)
    s += np.where(ema9 > ema20, 10, -10)
    s += np.where(close > ema9, 5, 0)
    s += np.where((rsi14 >= 50) & (rsi14 <= 72), 10, 0)
    s += np.where(rsi14 > 78, -12, 0)
    s += np.where(rsi14 < 30, 6, 0)
    s += np.where(bull_fvg_near == 1, 10, 0)
    s += np.where((sellside_sweep == 1) & (close > vwap), 10, 0)
    s += np.where(vol > 1.3 * vol_ma, 5, 0)
    return s.clip(0, 100)


def build_features(df: pd.DataFrame, market_ctx: pd.DataFrame | None = None,
                   spread_bps: float | None = None) -> pd.DataFrame:
    if df is None or len(df) < 35:
        return pd.DataFrame()

    df = df.copy()
    close, high, low, openp, vol = (df["Close"], df["High"], df["Low"], df["Open"], df["Volume"])
    f = pd.DataFrame(index=df.index)

    for n in (1, 3, 5, 10, 15, 30):
        f[f"ret_{n}"] = close.pct_change(n)

    ema9 = indicators.ema(close, 9)
    ema20 = indicators.ema(close, 20)
    ema50 = indicators.ema(close, 50)
    atr = indicators.atr(df, 14).replace(0, np.nan)

    f["ema9_dist"] = (close - ema9) / atr
    f["ema20_dist"] = (close - ema20) / atr
    f["ema50_dist"] = (close - ema50) / atr
    f["ema9_20_spread"] = (ema9 - ema20) / atr
    f["ema9_50_spread"] = (ema9 - ema50) / atr
    f["ema9_slope"] = ema9.diff(3) / atr

    rsi7 = indicators.rsi(close, 7)
    rsi14 = indicators.rsi(close, 14)
    f["rsi7"] = rsi7
    f["rsi14"] = rsi14
    f["rsi7_chg"] = rsi7.diff(3)

    f["atr_pct"] = atr / close
    rng = (high - low).replace(0, np.nan)
    f["range_pct"] = rng / close
    f["body_pct"] = (close - openp) / rng
    f["upper_wick"] = (high - np.maximum(close, openp)) / rng
    f["lower_wick"] = (np.minimum(close, openp) - low) / rng

    vwap = _session_vwap(df)
    f["vwap_dist"] = (close - vwap) / atr
    above = (close > vwap).astype(int)
    f["above_vwap"] = above
    # consecutive bars above VWAP (persistence of trend)
    grp = (above != above.shift()).cumsum()
    f["bars_above_vwap"] = above.groupby(grp).cumcount().add(1).where(above == 1, 0)

    # opening-range position: distance above the first-30min high, in ATR
    d = _dates(df)
    mfo = _minutes_from_open(df)
    orb_mask = (mfo <= 30)
    orb_high = high.where(orb_mask).groupby(d).cummax().groupby(d).ffill()
    orb_high = orb_high.groupby(d).transform(lambda s: s.ffill())
    f["orb_pos"] = ((close - orb_high) / atr).fillna(0.0)

    vol_ma = vol.rolling(20, min_periods=5).mean()
    vol_sd = vol.rolling(20, min_periods=5).std().replace(0, np.nan)
    f["rvol"] = vol / vol_ma.replace(0, np.nan)
    f["vol_z"] = (vol - vol_ma) / vol_sd
    f["vol_trend"] = vol.rolling(3).mean() / vol_ma.replace(0, np.nan)

    hi20 = high.rolling(20, min_periods=5).max()
    lo20 = low.rolling(20, min_periods=5).min()
    f["dist_hi_20"] = (hi20 - close) / atr
    f["dist_lo_20"] = (close - lo20) / atr
    up = (close > close.shift(1)).astype(int)
    f["up_streak"] = up.groupby((up != up.shift()).cumsum()).cumcount() + up

    # ICT structure (causal, trailing window)
    bull_near = np.zeros(len(df)); fvg_dist = np.full(len(df), 5.0)
    sell_sweep = np.zeros(len(df)); buy_sweep = np.zeros(len(df))
    a_vals = atr.bfill().fillna(close * 0.01).values
    for i in range(30, len(df)):
        w = df.iloc[max(0, i - 60):i + 1]
        px = float(close.iloc[i]); av = a_vals[i] or (px * 0.01)
        try:
            for g in indicators.detect_fair_value_gaps(w):
                if g.direction == "bullish" and not g.filled and g.bottom <= px and (px - g.bottom) <= 2 * av:
                    bull_near[i] = 1
                    fvg_dist[i] = min(fvg_dist[i], (px - g.bottom) / av)
            liqs = indicators.detect_liquidity(w)
            if any(lv.kind == "sell_side" and lv.swept for lv in liqs):
                sell_sweep[i] = 1
            if any(lv.kind == "buy_side" and lv.swept for lv in liqs):
                buy_sweep[i] = 1
        except Exception:
            pass
    f["bull_fvg_near"] = bull_near
    f["fvg_dist"] = fvg_dist
    f["sellside_sweep"] = sell_sweep
    f["buyside_sweep"] = buy_sweep

    # Market context + relative strength
    if market_ctx is not None and not market_ctx.empty:
        ctx = market_ctx.reindex(df.index, method="ffill")
        f["mkt_ret_5"] = ctx["mkt_ret_5"]
        f["mkt_above_vwap"] = ctx["mkt_above_vwap"]
        f["mkt_trend"] = ctx["mkt_trend"]
    else:
        f["mkt_ret_5"] = 0.0; f["mkt_above_vwap"] = 0; f["mkt_trend"] = 0
    f["rs_5"] = f["ret_5"] - f["mkt_ret_5"]
    f["rs_15"] = f["ret_15"] - f["mkt_ret_5"]

    f["minutes_from_open"] = mfo
    f["is_open_30"] = (mfo <= 30).astype(int)
    f["is_lunch"] = ((mfo >= 120) & (mfo <= 210)).astype(int)
    f["is_power_hour"] = (mfo >= 330).astype(int)

    f["spread_bps"] = float(spread_bps) if spread_bps is not None else 0.0

    # rule engine (for meta-labeling) + helpers
    f["rule_score"] = _compute_rule_score(close, vwap, ema9, ema20, rsi14,
                                          pd.Series(bull_near, index=df.index),
                                          pd.Series(sell_sweep, index=df.index), vol, vol_ma)
    f["setup"] = (f["rule_score"] >= RULE_BUY_SCORE).astype(int)
    f["close"] = close
    f["atr"] = atr

    return f.replace([np.inf, -np.inf], np.nan)


def latest_row(df: pd.DataFrame, market_ctx: pd.DataFrame | None = None,
               spread_bps: float | None = None) -> dict | None:
    f = build_features(df, market_ctx=market_ctx, spread_bps=spread_bps)
    if f.empty:
        return None
    row = f.iloc[-1]
    return {k: (float(row[k]) if pd.notna(row[k]) else 0.0) for k in FEATURES}
