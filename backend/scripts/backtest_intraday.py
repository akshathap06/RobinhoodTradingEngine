"""Backtest the intraday signal engine on historical bars.

This is how you "train"/validate the rules-based model: replay the exact same
signal logic over past 1–5 minute data and measure the edge (win rate,
expectancy in R, profit factor, max drawdown). Use it to tune the buy-score
threshold, ATR multiples, and the universe BEFORE risking real money.

Usage:
  python -m scripts.backtest_intraday --symbols TSLA,AMD,SOFI --interval 5m --buy-score 65
  python -m scripts.backtest_intraday --symbols MARA,RIOT --interval 1m --days 5
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services import indicators, market_data  # noqa: E402


def _session_vwap_at(df: pd.DataFrame, upto: int) -> float:
    sub = df.iloc[: upto + 1]
    last_date = pd.Timestamp(sub.index[-1]).date()
    mask = [pd.Timestamp(t).date() == last_date for t in sub.index]
    day = sub[mask]
    tp = (day["High"] + day["Low"] + day["Close"]) / 3.0
    cum_v = day["Volume"].cumsum().replace(0, np.nan)
    vwap = (tp * day["Volume"]).cumsum() / cum_v
    v = vwap.dropna()
    return float(v.iloc[-1]) if not v.empty else float(sub["Close"].iloc[-1])


def signal_at(df: pd.DataFrame, i: int, buy_score: int) -> dict | None:
    """Recompute the long score using only bars up to index i (no lookahead)."""
    if i < 25:
        return None
    window = df.iloc[: i + 1]
    close = window["Close"]
    price = float(close.iloc[-1])
    e9 = float(indicators.ema(close, 9).iloc[-1])
    e20 = float(indicators.ema(close, 20).iloc[-1])
    rsi_s = indicators.rsi(close, 14).dropna()
    r = float(rsi_s.iloc[-1]) if not rsi_s.empty else 50.0
    atr_s = indicators.atr(window, 14).dropna()
    a = float(atr_s.iloc[-1]) if not atr_s.empty else max(price * 0.01, 0.01)
    vwap = _session_vwap_at(df, i)

    score = 50
    if price > vwap: score += 15
    else: score -= 15
    if e9 > e20: score += 10
    else: score -= 10
    if price > e9: score += 5
    if 50 <= r <= 72: score += 10
    elif r > 78: score -= 12
    elif r < 30: score += 6
    vol = window["Volume"]
    if float(vol.iloc[-1]) > 1.3 * float(vol.tail(20).mean() or vol.iloc[-1]):
        score += 5
    score = int(max(0, min(100, score)))

    stop = price - 1.3 * a
    target = price + 1.8 * a
    return {"price": price, "score": score, "stop": stop, "target": target, "atr": a,
            "vwap": vwap, "rsi": r, "e9": e9, "e20": e20, "buy": score >= buy_score}


def backtest_symbol(symbol: str, interval: str, period: str, buy_score: int) -> dict:
    df = market_data.get_history(symbol, period=period, interval=interval)
    if df is None or len(df) < 50:
        return {"symbol": symbol, "trades": 0, "note": "insufficient data"}

    trades: list[float] = []  # R-multiples
    in_pos = False
    entry = stop = target = 0.0
    n = len(df)
    for i in range(25, n - 1):
        sig = signal_at(df, i, buy_score)
        if sig is None:
            continue
        nxt_high = float(df["High"].iloc[i + 1])
        nxt_low = float(df["Low"].iloc[i + 1])
        if not in_pos:
            if sig["buy"]:
                in_pos = True
                entry, stop, target = sig["price"], sig["stop"], sig["target"]
        else:
            risk = entry - stop
            if risk <= 0:
                in_pos = False
                continue
            # exits checked on the NEXT bar's range + signal deterioration
            if nxt_low <= stop:
                trades.append((stop - entry) / risk)  # ~ -1R
                in_pos = False
            elif nxt_high >= target:
                trades.append((target - entry) / risk)  # ~ +1.38R
                in_pos = False
            elif sig["price"] < sig["vwap"] and sig["e9"] < sig["e20"]:
                trades.append((sig["price"] - entry) / risk)  # momentum exit
                in_pos = False

    arr = np.array(trades) if trades else np.array([])
    wins = arr[arr > 0]
    losses = arr[arr <= 0]
    win_rate = (len(wins) / len(arr) * 100) if len(arr) else 0.0
    expectancy = float(arr.mean()) if len(arr) else 0.0
    gross_win = float(wins.sum()) if len(wins) else 0.0
    gross_loss = float(-losses.sum()) if len(losses) else 0.0
    profit_factor = (gross_win / gross_loss) if gross_loss > 0 else float("inf") if gross_win else 0.0
    equity = np.cumsum(arr) if len(arr) else np.array([0.0])
    peak = np.maximum.accumulate(equity)
    max_dd = float((peak - equity).max()) if len(equity) else 0.0
    return {
        "symbol": symbol, "trades": len(arr), "win_rate": round(win_rate, 1),
        "expectancy_R": round(expectancy, 3), "profit_factor": round(profit_factor, 2),
        "total_R": round(float(arr.sum()), 2) if len(arr) else 0.0,
        "max_dd_R": round(max_dd, 2),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default="TSLA,AMD,SOFI,MARA,RIOT")
    ap.add_argument("--interval", default="5m")
    ap.add_argument("--buy-score", type=int, default=65)
    ap.add_argument("--days", type=int, default=0, help="override lookback in days")
    args = ap.parse_args()

    if args.days:
        period = f"{args.days}d"
    else:
        period = "7d" if args.interval in ("1m", "2m") else "60d"

    syms = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    print(f"Backtest · interval={args.interval} · period={period} · buy_score={args.buy_score}\n")
    rows = [backtest_symbol(s, args.interval, period, args.buy_score) for s in syms]

    tot_R = 0.0
    tot_trades = 0
    print(f"{'SYM':<6}{'TRADES':>8}{'WIN%':>8}{'EXP(R)':>9}{'PF':>7}{'TOTAL_R':>10}{'MAXDD_R':>10}")
    for r in rows:
        if r.get("trades"):
            print(f"{r['symbol']:<6}{r['trades']:>8}{r['win_rate']:>8}{r['expectancy_R']:>9}"
                  f"{r['profit_factor']:>7}{r['total_R']:>10}{r['max_dd_R']:>10}")
            tot_R += r["total_R"]; tot_trades += r["trades"]
        else:
            print(f"{r['symbol']:<6}{'—':>8}  {r.get('note','')}")
    print(f"\nTOTAL trades={tot_trades}  total_R={round(tot_R,2)}  "
          f"(1R = the per-trade risk = entry - stop)")
    print("Interpretation: expectancy_R > 0 and profit_factor > 1.3 across many "
          "trades = a real edge. Tune --buy-score / symbols to improve it.")


if __name__ == "__main__":
    main()
