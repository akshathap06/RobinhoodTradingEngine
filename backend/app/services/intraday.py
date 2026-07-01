"""Fast, deterministic intraday signal engine (1–5 minute scalping).

This is the HOT LOOP for the day-trading agent. It must be cheap and fast (no
LLM), so it is pure pandas/numpy. It blends momentum (VWAP, EMA9/EMA20, RSI)
with ICT structure (fair value gaps, liquidity sweeps) and sizes risk off ATR.

Long-only (cash account): we open with a buy and close with a sell.

Signal dict:
  symbol, price, score (0-100), action ('buy'|'avoid'), entry, stop, target,
  atr, vwap, rsi, reasons[], should_exit (for held positions), bearish
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import alpaca_data, indicators, market_data, robinhood_data


def _get_intraday_bars(symbol: str, interval: str) -> pd.DataFrame:
    """Prefer Robinhood (REAL consolidated volume) -> Alpaca -> yfinance."""
    if robinhood_data.is_configured():
        df = robinhood_data.get_bars(symbol, interval=interval, lookback_days=10)
        if df is not None and len(df) >= 20:
            return df
    if alpaca_data.is_configured():
        lookback = 3 if interval in ("1m", "2m") else 7
        df = alpaca_data.get_bars(symbol, timeframe=interval, lookback_days=lookback)
        if df is not None and len(df) >= 20:
            return df
    period = "1d" if interval in ("1m", "2m") else "5d"
    return market_data.get_history(symbol, period=period, interval=interval)


def _session_vwap(df: pd.DataFrame) -> float:
    """Volume-weighted average price for the most recent trading session."""
    last_date = pd.Timestamp(df.index[-1]).date()
    mask = [pd.Timestamp(t).date() == last_date for t in df.index]
    day = df[mask]
    if day.empty:
        day = df.tail(78)
    tp = (day["High"] + day["Low"] + day["Close"]) / 3.0
    cum_v = day["Volume"].cumsum().replace(0, np.nan)
    vwap = (tp * day["Volume"]).cumsum() / cum_v
    val = vwap.dropna()
    return float(val.iloc[-1]) if not val.empty else float(df["Close"].iloc[-1])


def compute_signal(symbol: str, interval: str = "5m", buy_score: int = 65,
                   df: pd.DataFrame | None = None, fundamentals: dict | None = None,
                   quote: dict | None = None, market_ctx=None) -> dict | None:
    if df is None:
        df = _get_intraday_bars(symbol, interval)
    if df is None or len(df) < 20:
        return None

    close = df["Close"]
    price = float(close.iloc[-1])
    ema9 = indicators.ema(close, 9)
    ema20 = indicators.ema(close, 20)
    rsi_s = indicators.rsi(close, 14)
    atr_s = indicators.atr(df, 14)

    e9 = float(ema9.iloc[-1])
    e20 = float(ema20.iloc[-1])
    r = float(rsi_s.dropna().iloc[-1]) if not rsi_s.dropna().empty else 50.0
    a = float(atr_s.dropna().iloc[-1]) if not atr_s.dropna().empty else max(price * 0.01, 0.01)
    vwap = _session_vwap(df)

    recent = df.tail(90)
    fvgs = indicators.detect_fair_value_gaps(recent)
    liqs = indicators.detect_liquidity(recent)
    vol = df["Volume"]
    vol_surge = float(vol.iloc[-1]) > 1.3 * float(vol.tail(20).mean() or vol.iloc[-1])

    # --- Long score --------------------------------------------------------- #
    score = 50
    reasons: list[str] = []
    if price > vwap:
        score += 15; reasons.append("above VWAP")
    else:
        score -= 15; reasons.append("below VWAP")
    if e9 > e20:
        score += 10; reasons.append("EMA9>EMA20 uptrend")
    else:
        score -= 10
    if price > e9:
        score += 5
    if 50 <= r <= 72:
        score += 10; reasons.append(f"RSI {r:.0f} momentum")
    elif r > 78:
        score -= 12; reasons.append(f"RSI {r:.0f} overbought")
    elif r < 30:
        score += 6; reasons.append(f"RSI {r:.0f} oversold bounce")

    bull_fvg = [g for g in fvgs
                if g.direction == "bullish" and not g.filled
                and g.bottom <= price and (price - g.bottom) <= 2 * a]
    if bull_fvg:
        score += 10; reasons.append("bullish FVG support")

    swept_sell = [lv for lv in liqs if lv.kind == "sell_side" and lv.swept]
    if swept_sell and price > vwap:
        score += 10; reasons.append("sell-side liquidity sweep reclaim")

    if vol_surge:
        score += 5; reasons.append("volume surge")

    # --- Real-data context: RVOL / float / gap / spread (Robinhood tape) --- #
    rvol = float_shares = gap_pct = spread_bps = None
    if fundamentals:
        rvol = fundamentals.get("rvol")
        float_shares = fundamentals.get("float")
        if rvol is not None:
            if rvol >= 3:
                score += 12; reasons.append(f"RVOL {rvol:.1f}x (in play)")
            elif rvol >= 1.5:
                score += 6; reasons.append(f"RVOL {rvol:.1f}x")
            elif rvol < 0.6:
                score -= 8; reasons.append(f"RVOL {rvol:.1f}x (dead)")
        if float_shares and float_shares < 50_000_000 and price > vwap:
            score += 6; reasons.append("low float")
    if quote:
        gap_pct = quote.get("gap_pct")
        spread_bps = quote.get("spread_bps")
        if gap_pct is not None and abs(gap_pct) >= 3 and price > vwap:
            score += 4; reasons.append(f"gap {gap_pct:+.0f}% + holding VWAP")
        # Wide spread during RTH = hard to fill; penalize only if clearly liquid hours.
        if spread_bps is not None and quote.get("state") == "active" and spread_bps > 60:
            score -= 8; reasons.append(f"wide spread {spread_bps:.0f}bps")

    score = int(max(0, min(100, score)))

    # --- ML meta-labeler: P(target before stop | setup) -------------------- #
    # The model's job is TRADE SELECTION: out-of-sample, only longs clearing the
    # trained gate are profitable, so a buy REQUIRES the gate (when a model
    # exists). The probability also nudges the score so candidates rank sensibly.
    ml_proba: float | None = None
    ml_gate_pass = True  # default true when no model, so rules still trade
    feature_snapshot: dict | None = None
    eff_gate: float | None = None
    try:
        from ..ml import model as ml_model, features as ml_feat
        if ml_model.is_available():
            ml_gate_pass = False
            spread_in = quote.get("spread_bps") if quote else None
            row = ml_feat.latest_row(df, market_ctx=market_ctx, spread_bps=spread_in)
            if row is not None:
                feature_snapshot = row
                ml_proba = ml_model.predict_proba(row)
                if ml_proba is not None:
                    base = float(ml_model.metadata().get("base_win_rate") or 0.37)
                    # Effective gate = the stricter of the trained gate and the
                    # gate LEARNED from our own realized trades (adaptive).
                    eff_gate = ml_model.effective_gate()
                    adj = int(max(-18, min(18, (ml_proba - base) * 130)))
                    score = int(max(0, min(100, score + adj)))
                    ml_gate_pass = eff_gate is None or ml_proba >= eff_gate
                    tag = "gate PASS" if ml_gate_pass else "below gate"
                    reasons.append(f"ML p={ml_proba:.2f} {tag} ({'+' if adj>=0 else ''}{adj})")
    except Exception:
        ml_gate_pass = True  # never let a model error block the rules engine

    # ATR-based risk bracket — use the SAME tp/sl the model was trained on so
    # live trades match the validated risk profile.
    sl_mult, tp_mult = 1.3, 1.8
    try:
        from ..ml import model as _m
        md = _m.metadata()
        sl_mult = float(md.get("sl_mult") or 1.3)
        tp_mult = float(md.get("tp_mult") or 1.8)
    except Exception:
        pass
    stop = round(price - sl_mult * a, 2)
    target = round(price + tp_mult * a, 2)
    if stop >= price:
        stop = round(price * 0.985, 2)

    bearish = price < vwap and e9 < e20
    # Split exits by URGENCY so a settlement-constrained cash account doesn't
    # dump still-healthy positions into T+1 limbo:
    #   protective = real capital risk (breakdown below VWAP-1.5ATR, or clear
    #                downtrend below the 20EMA) -> ALWAYS exit.
    #   soft       = momentum cooling (overbought, mild VWAP loss) -> only worth
    #                exiting if we can actually redeploy the freed cash.
    breakdown = price < (vwap - 1.5 * a)
    strong_bear = bearish and price < e20
    overbought = r > 80
    protective = bool(breakdown or strong_bear)
    soft = bool(overbought or (bearish and not protective))
    should_exit = bool(protective or soft)
    exit_kind = "protective" if protective else ("soft" if soft else None)

    return {
        "symbol": symbol.upper(),
        "price": round(price, 4),
        "score": score,
        "action": "buy" if (score >= buy_score and ml_gate_pass) else "avoid",
        "entry": round(price, 4),
        "stop": stop,
        "target": target,
        "atr": round(a, 4),
        "vwap": round(vwap, 4),
        "rsi": round(r, 1),
        "ml_proba": round(ml_proba, 3) if ml_proba is not None else None,
        "rvol": round(rvol, 2) if rvol is not None else None,
        "float": float_shares,
        "gap_pct": round(gap_pct, 2) if gap_pct is not None else None,
        "spread_bps": round(spread_bps, 1) if spread_bps is not None else None,
        "bid": quote.get("bid") if quote else None,
        "ask": quote.get("ask") if quote else None,
        "mid": quote.get("mid") if quote else None,
        "sl_mult": sl_mult,
        "tp_mult": tp_mult,
        "feature_snapshot": feature_snapshot,
        "reasons": reasons,
        "should_exit": should_exit,
        "exit_kind": exit_kind,
        "bearish": bearish,
    }


def _market_context(interval: str):
    """SPY/QQQ regime frame for relative-strength + market-context features."""
    try:
        from ..ml import features as ml_feat
        if robinhood_data.is_configured():
            ctx_bars = robinhood_data.get_historicals_multi(["SPY", "QQQ"], interval, lookback_days=10)
            return ml_feat.market_context(ctx_bars.get("SPY"), ctx_bars.get("QQQ"))
    except Exception:
        pass
    return None


def scan(symbols: list[str], interval: str = "5m", buy_score: int = 65) -> dict[str, dict]:
    """Batch-fetch real-volume bars + fundamentals + quotes once, then score each."""
    bars: dict[str, pd.DataFrame] = {}
    funds: dict[str, dict] = {}
    quotes: dict[str, dict] = {}
    if robinhood_data.is_configured():
        try:
            bars = robinhood_data.get_historicals_multi(symbols, interval, lookback_days=10)
        except Exception:
            bars = {}
        try:
            funds = robinhood_data.get_fundamentals_multi(symbols)
        except Exception:
            funds = {}
        try:
            quotes = robinhood_data.get_quotes_multi(symbols)
        except Exception:
            quotes = {}

    market_ctx = _market_context(interval)

    out: dict[str, dict] = {}
    for s in symbols:
        try:
            su = s.upper()
            sig = compute_signal(s, interval, buy_score, df=bars.get(su),
                                 fundamentals=funds.get(su), quote=quotes.get(su),
                                 market_ctx=market_ctx)
            if sig:
                out[s] = sig
        except Exception:
            continue
    return out
