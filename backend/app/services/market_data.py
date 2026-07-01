"""Market data + fundamentals via yfinance (free, no key required)."""
from __future__ import annotations

import math
from typing import Optional

import pandas as pd
import yfinance as yf

from ..models import Candle, Fundamentals, Quote


def _clean(value) -> Optional[float]:
    """Coerce yfinance values into JSON-safe floats (drop NaN/inf)."""
    if value is None:
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return f


def get_history(symbol: str, period: str = "3mo", interval: str = "1d") -> pd.DataFrame:
    """Return an OHLCV DataFrame indexed by datetime. May be empty on bad symbol."""
    ticker = yf.Ticker(symbol)
    df = ticker.history(period=period, interval=interval, auto_adjust=False)
    if df is None or df.empty:
        return pd.DataFrame()
    df = df.dropna(subset=["Open", "High", "Low", "Close"])
    return df


def history_to_candles(df: pd.DataFrame) -> list[Candle]:
    candles: list[Candle] = []
    for ts, row in df.iterrows():
        candles.append(
            Candle(
                time=int(pd.Timestamp(ts).timestamp()),
                open=round(float(row["Open"]), 4),
                high=round(float(row["High"]), 4),
                low=round(float(row["Low"]), 4),
                close=round(float(row["Close"]), 4),
                volume=float(row.get("Volume", 0) or 0),
            )
        )
    return candles


def get_quote(symbol: str, df: Optional[pd.DataFrame] = None) -> Optional[Quote]:
    if df is None or df.empty:
        df = get_history(symbol, period="5d", interval="1d")
    if df.empty:
        return None
    last = float(df["Close"].iloc[-1])
    prev = float(df["Close"].iloc[-2]) if len(df) > 1 else last
    change = last - prev
    change_pct = (change / prev * 100.0) if prev else 0.0
    market_state = "UNKNOWN"
    try:
        info = yf.Ticker(symbol).fast_info
        market_state = str(getattr(info, "market_state", "") or "UNKNOWN")
    except Exception:
        pass
    return Quote(
        symbol=symbol.upper(),
        price=round(last, 4),
        change=round(change, 4),
        change_pct=round(change_pct, 2),
        market_state=market_state,
    )


def get_fundamentals(symbol: str, df: Optional[pd.DataFrame] = None) -> Fundamentals:
    ticker = yf.Ticker(symbol)
    info: dict = {}
    try:
        info = ticker.info or {}
    except Exception:
        info = {}

    # 20d average dollar volume from history (liquidity gate input)
    avg_dollar_vol = None
    if df is not None and not df.empty and "Volume" in df:
        tail = df.tail(20)
        if not tail.empty:
            dv = (tail["Close"] * tail["Volume"]).mean()
            avg_dollar_vol = _clean(dv)

    next_earnings = None
    try:
        cal = ticker.calendar
        if isinstance(cal, dict):
            dates = cal.get("Earnings Date")
            if dates:
                next_earnings = str(dates[0]) if isinstance(dates, list) else str(dates)
        elif hasattr(cal, "empty") and not cal.empty and "Earnings Date" in cal.index:
            next_earnings = str(cal.loc["Earnings Date"].iloc[0])
    except Exception:
        pass

    return Fundamentals(
        symbol=symbol.upper(),
        name=info.get("shortName") or info.get("longName"),
        sector=info.get("sector"),
        industry=info.get("industry"),
        market_cap=_clean(info.get("marketCap")),
        pe=_clean(info.get("trailingPE")),
        forward_pe=_clean(info.get("forwardPE")),
        peg=_clean(info.get("pegRatio") or info.get("trailingPegRatio")),
        price_to_book=_clean(info.get("priceToBook")),
        profit_margin=_clean(info.get("profitMargins")),
        revenue_growth=_clean(info.get("revenueGrowth")),
        earnings_growth=_clean(info.get("earningsGrowth")),
        debt_to_equity=_clean(info.get("debtToEquity")),
        beta=_clean(info.get("beta")),
        dividend_yield=_clean(info.get("dividendYield")),
        target_mean_price=_clean(info.get("targetMeanPrice")),
        recommendation=info.get("recommendationKey"),
        next_earnings_date=next_earnings,
        avg_dollar_volume_20d=avg_dollar_vol,
    )


def search_symbol(query: str) -> list[dict]:
    """Lightweight symbol search using yfinance's lookup endpoint."""
    try:
        res = yf.Search(query, max_results=8)
        quotes = res.quotes or []
        return [
            {
                "symbol": q.get("symbol"),
                "name": q.get("shortname") or q.get("longname"),
                "exchange": q.get("exchange"),
                "type": q.get("quoteType"),
            }
            for q in quotes
            if q.get("symbol")
        ]
    except Exception:
        return []
