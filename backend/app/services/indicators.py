"""Technical analysis: classic indicators + ICT-style structure.

Everything here is deterministic (pure pandas/numpy) so the numbers are
reproducible and auditable. The LLM agents read these outputs; they never
invent them.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..models import (
    FairValueGap,
    LiquidityLevel,
    OrderBlock,
    TechnicalSnapshot,
)


# --------------------------------------------------------------------------- #
# Classic indicators                                                           #
# --------------------------------------------------------------------------- #
def ema(series: pd.Series, span: int) -> pd.Series:
    return series.ewm(span=span, adjust=False).mean()


def rsi(series: pd.Series, period: int = 14) -> pd.Series:
    delta = series.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def macd(series: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9):
    macd_line = ema(series, fast) - ema(series, slow)
    signal_line = ema(macd_line, signal)
    hist = macd_line - signal_line
    return macd_line, signal_line, hist


def bollinger(series: pd.Series, period: int = 20, mult: float = 2.0):
    mid = series.rolling(period).mean()
    std = series.rolling(period).std()
    return mid + mult * std, mid, mid - mult * std, std


def atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    high, low, close = df["High"], df["Low"], df["Close"]
    prev_close = close.shift(1)
    tr = pd.concat(
        [high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1
    ).max(axis=1)
    return tr.ewm(alpha=1 / period, adjust=False).mean()


# --------------------------------------------------------------------------- #
# Support / resistance via swing pivots                                        #
# --------------------------------------------------------------------------- #
def _swing_points(df: pd.DataFrame, left: int = 3, right: int = 3):
    highs, lows = [], []
    h, l = df["High"].values, df["Low"].values
    n = len(df)
    for i in range(left, n - right):
        window_h = h[i - left : i + right + 1]
        window_l = l[i - left : i + right + 1]
        if h[i] == window_h.max() and (window_h == h[i]).sum() == 1:
            highs.append((i, float(h[i])))
        if l[i] == window_l.min() and (window_l == l[i]).sum() == 1:
            lows.append((i, float(l[i])))
    return highs, lows


def _cluster_levels(prices: list[float], tol_pct: float = 0.75) -> list[float]:
    """Collapse nearby levels into representative prices."""
    if not prices:
        return []
    prices = sorted(prices)
    clusters: list[list[float]] = [[prices[0]]]
    for p in prices[1:]:
        if abs(p - clusters[-1][-1]) / clusters[-1][-1] * 100 <= tol_pct:
            clusters[-1].append(p)
        else:
            clusters.append([p])
    return [round(float(np.mean(c)), 4) for c in clusters]


# --------------------------------------------------------------------------- #
# ICT structure: Fair Value Gaps, Liquidity, Order Blocks                      #
# --------------------------------------------------------------------------- #
def detect_fair_value_gaps(df: pd.DataFrame, max_results: int = 12) -> list[FairValueGap]:
    """A 3-candle FVG: gap between candle[i-1] and candle[i+1] around the
    displacement candle[i]. Bullish gap = low[i+1] > high[i-1].
    Flagged 'displacement' when the middle candle's range/volume is elevated.
    """
    gaps: list[FairValueGap] = []
    if len(df) < 3:
        return gaps

    rng = (df["High"] - df["Low"])
    avg_rng = rng.rolling(14, min_periods=3).mean()
    avg_vol = df["Volume"].rolling(14, min_periods=3).mean()
    idx = df.index

    closes_after = df["Close"].values

    for i in range(1, len(df) - 1):
        h_prev = float(df["High"].iloc[i - 1])
        l_prev = float(df["Low"].iloc[i - 1])
        h_next = float(df["High"].iloc[i + 1])
        l_next = float(df["Low"].iloc[i + 1])
        t = int(pd.Timestamp(idx[i]).timestamp())

        disp = bool(
            rng.iloc[i] > 1.5 * (avg_rng.iloc[i] or rng.iloc[i])
            and (df["Volume"].iloc[i] > 1.2 * (avg_vol.iloc[i] or df["Volume"].iloc[i]))
        )

        # Bullish FVG
        if l_next > h_prev:
            top, bottom = l_next, h_prev
            filled = bool((closes_after[i + 1 :] <= bottom).any())
            gaps.append(
                FairValueGap(direction="bullish", top=round(top, 4),
                             bottom=round(bottom, 4), time=t, filled=filled,
                             displacement=disp)
            )
        # Bearish FVG
        elif h_next < l_prev:
            top, bottom = l_prev, h_next
            filled = bool((closes_after[i + 1 :] >= top).any())
            gaps.append(
                FairValueGap(direction="bearish", top=round(top, 4),
                             bottom=round(bottom, 4), time=t, filled=filled,
                             displacement=disp)
            )

    # Prefer recent, unfilled, displacement-backed gaps
    gaps.sort(key=lambda g: (g.filled, not g.displacement, -g.time))
    return gaps[:max_results]


def detect_liquidity(df: pd.DataFrame, left: int = 3, right: int = 3,
                     max_results: int = 10) -> list[LiquidityLevel]:
    """Resting liquidity sits above equal/swing highs (buy-side) and below
    swing lows (sell-side). Marked 'swept' if price later traded through it.
    """
    highs, lows = _swing_points(df, left, right)
    levels: list[LiquidityLevel] = []
    last_high = float(df["High"].max())
    last_low = float(df["Low"].min())

    for i, price in highs:
        t = int(pd.Timestamp(df.index[i]).timestamp())
        swept = bool((df["High"].iloc[i + 1 :] > price).any())
        levels.append(LiquidityLevel(kind="buy_side", price=round(price, 4),
                                     time=t, swept=swept))
    for i, price in lows:
        t = int(pd.Timestamp(df.index[i]).timestamp())
        swept = bool((df["Low"].iloc[i + 1 :] < price).any())
        levels.append(LiquidityLevel(kind="sell_side", price=round(price, 4),
                                     time=t, swept=swept))

    # Recent + unswept levels are the most actionable
    levels.sort(key=lambda x: (x.swept, -x.time))
    return levels[:max_results]


def detect_order_blocks(df: pd.DataFrame, max_results: int = 6) -> list[OrderBlock]:
    """Order block = last opposite-color candle before a strong displacement.
    Bullish OB: last down candle before an up displacement leg.
    """
    blocks: list[OrderBlock] = []
    if len(df) < 5:
        return blocks
    rng = (df["High"] - df["Low"])
    avg_rng = rng.rolling(14, min_periods=3).mean()
    o, c = df["Open"].values, df["Close"].values

    for i in range(1, len(df) - 1):
        strong_up = c[i] > o[i] and rng.iloc[i] > 1.5 * (avg_rng.iloc[i] or rng.iloc[i])
        strong_down = c[i] < o[i] and rng.iloc[i] > 1.5 * (avg_rng.iloc[i] or rng.iloc[i])
        prev_down = c[i - 1] < o[i - 1]
        prev_up = c[i - 1] > o[i - 1]
        t = int(pd.Timestamp(df.index[i - 1]).timestamp())
        if strong_up and prev_down:
            blocks.append(OrderBlock(direction="bullish",
                                     top=round(float(df["High"].iloc[i - 1]), 4),
                                     bottom=round(float(df["Low"].iloc[i - 1]), 4),
                                     time=t))
        elif strong_down and prev_up:
            blocks.append(OrderBlock(direction="bearish",
                                     top=round(float(df["High"].iloc[i - 1]), 4),
                                     bottom=round(float(df["Low"].iloc[i - 1]), 4),
                                     time=t))
    blocks.sort(key=lambda b: -b.time)
    return blocks[:max_results]


# --------------------------------------------------------------------------- #
# Orchestration                                                                #
# --------------------------------------------------------------------------- #
def _last(series: pd.Series):
    val = series.dropna()
    return round(float(val.iloc[-1]), 4) if not val.empty else None


def build_snapshot(symbol: str, df: pd.DataFrame, timeframe: str) -> TechnicalSnapshot:
    close = df["Close"]
    last_close = float(close.iloc[-1])

    rsi_s = rsi(close)
    macd_line, signal_line, hist = macd(close)
    ema20, ema50, ema200 = ema(close, 20), ema(close, 50), ema(close, 200)
    bb_u, bb_m, bb_l, bb_std = bollinger(close)
    atr_s = atr(df)

    # Trend from EMA stack
    e20, e50, e200 = _last(ema20), _last(ema50), _last(ema200)
    trend = "neutral"
    if e20 and e50 and last_close:
        if last_close > e20 > e50:
            trend = "bullish"
        elif last_close < e20 < e50:
            trend = "bearish"

    # Golden / death cross in the last ~5 bars
    golden = death = False
    if len(df) > 200:
        diff = (ema50 - ema200)
        recent = diff.tail(5).dropna()
        if len(recent) >= 2:
            golden = bool(recent.iloc[0] <= 0 and recent.iloc[-1] > 0)
            death = bool(recent.iloc[0] >= 0 and recent.iloc[-1] < 0)

    # Bollinger squeeze: bandwidth in lowest 20% of last 6 months
    squeeze = False
    bandwidth = ((bb_u - bb_l) / bb_m).dropna()
    if len(bandwidth) > 20:
        squeeze = bool(bandwidth.iloc[-1] <= bandwidth.quantile(0.2))

    highs, lows = _swing_points(df)
    resistance = _cluster_levels([p for _, p in highs if p >= last_close])
    support = _cluster_levels([p for _, p in lows if p <= last_close])

    notes: list[str] = []
    rsi_val = _last(rsi_s)
    if rsi_val is not None:
        if rsi_val >= 70:
            notes.append(f"RSI {rsi_val:.0f}: overbought")
        elif rsi_val <= 30:
            notes.append(f"RSI {rsi_val:.0f}: oversold")
    if _last(hist) is not None:
        notes.append("MACD bullish" if _last(hist) > 0 else "MACD bearish")
    if squeeze:
        notes.append("Bollinger squeeze: volatility expansion likely")
    if golden:
        notes.append("Golden cross (50/200 EMA)")
    if death:
        notes.append("Death cross (50/200 EMA)")

    return TechnicalSnapshot(
        symbol=symbol.upper(),
        timeframe=timeframe,
        last_close=round(last_close, 4),
        rsi=rsi_val,
        macd=_last(macd_line),
        macd_signal=_last(signal_line),
        macd_hist=_last(hist),
        ema_20=e20,
        ema_50=e50,
        ema_200=e200,
        bb_upper=_last(bb_u),
        bb_lower=_last(bb_l),
        bb_squeeze=squeeze,
        atr=_last(atr_s),
        trend=trend,
        golden_cross=golden,
        death_cross=death,
        support=support[:5],
        resistance=resistance[:5],
        fair_value_gaps=detect_fair_value_gaps(df),
        liquidity=detect_liquidity(df),
        order_blocks=detect_order_blocks(df),
        notes=notes,
    )
