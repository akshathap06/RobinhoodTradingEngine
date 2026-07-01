"""Portfolio analytics: turn raw Robinhood positions into live P&L.

Uses Robinhood's own live quotes so values match the app, with a yfinance
fallback. Pure-ish (one MCP quote call); no LLM.
"""
from __future__ import annotations

from typing import Any, Optional

from ..models import PortfolioSummary, PositionPnL


def _f(v: Any) -> Optional[float]:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def extract_positions(positions_raw: Any) -> list[dict]:
    if isinstance(positions_raw, dict):
        data = positions_raw.get("data", positions_raw)
        if isinstance(data, dict) and isinstance(data.get("positions"), list):
            return data["positions"]
    if isinstance(positions_raw, list):
        return positions_raw
    return []


def extract_portfolio_values(portfolio_raw: Any) -> dict[str, Optional[float]]:
    data = {}
    if isinstance(portfolio_raw, dict):
        data = portfolio_raw.get("data", portfolio_raw) or {}
    bp = data.get("buying_power")
    bp_val = None
    if isinstance(bp, dict):
        bp_val = _f(bp.get("buying_power"))
    elif bp is not None:
        bp_val = _f(bp)
    return {
        "total_value": _f(data.get("total_value")),
        "cash": _f(data.get("cash")),
        "buying_power": bp_val,
    }


def parse_quote_prices(quotes_raw: Any) -> dict[str, dict]:
    """Map symbol -> {last, prev_close} from get_equity_quotes output."""
    out: dict[str, dict] = {}
    data = quotes_raw.get("data", quotes_raw) if isinstance(quotes_raw, dict) else {}
    results = data.get("results") if isinstance(data, dict) else None
    if not isinstance(results, list):
        return out
    for r in results:
        q = r.get("quote", r) if isinstance(r, dict) else {}
        sym = q.get("symbol")
        if not sym:
            continue
        out[sym.upper()] = {
            "last": _f(q.get("last_trade_price")),
            "prev_close": _f(q.get("previous_close") or q.get("adjusted_previous_close")),
        }
    return out


async def build_summary(positions_raw: Any, primary_portfolio_raw: Any,
                        agentic_portfolio_raw: Any = None,
                        quote_fetcher=None) -> PortfolioSummary:
    """quote_fetcher: async callable(symbols:list[str]) -> raw quotes payload."""
    positions = extract_positions(positions_raw)
    vals = extract_portfolio_values(primary_portfolio_raw)

    symbols = [p.get("symbol") for p in positions if p.get("symbol")]
    prices: dict[str, dict] = {}
    if symbols and quote_fetcher is not None:
        try:
            prices = parse_quote_prices(await quote_fetcher(symbols))
        except Exception:
            prices = {}
    if not prices and symbols:
        prices = _yf_prices(symbols)

    enriched: list[PositionPnL] = []
    total_cost = total_mv = 0.0
    for p in positions:
        sym = (p.get("symbol") or "").upper()
        qty = _f(p.get("quantity")) or 0.0
        avg = _f(p.get("average_buy_price")) or 0.0
        pinfo = prices.get(sym, {})
        last = pinfo.get("last")
        prev = pinfo.get("prev_close")
        cost_basis = qty * avg
        mv = qty * last if last is not None else None
        upl = (mv - cost_basis) if mv is not None else None
        upl_pct = (upl / cost_basis * 100.0) if (upl is not None and cost_basis) else None
        day_pct = ((last - prev) / prev * 100.0) if (last and prev) else None
        if mv is not None:
            total_mv += mv
        total_cost += cost_basis
        enriched.append(PositionPnL(
            symbol=sym, quantity=round(qty, 6), avg_cost=round(avg, 4),
            last_price=round(last, 4) if last else None,
            market_value=round(mv, 2) if mv is not None else None,
            cost_basis=round(cost_basis, 2),
            unrealized_pl=round(upl, 2) if upl is not None else None,
            unrealized_pl_pct=round(upl_pct, 2) if upl_pct is not None else None,
            day_change_pct=round(day_pct, 2) if day_pct is not None else None,
        ))

    for e in enriched:
        if e.market_value and total_mv:
            e.weight_pct = round(e.market_value / total_mv * 100.0, 1)

    enriched.sort(key=lambda x: (x.market_value or 0), reverse=True)
    total_upl = total_mv - total_cost
    agentic_vals = extract_portfolio_values(agentic_portfolio_raw) if agentic_portfolio_raw else {}
    agentic_value = agentic_vals.get("total_value")

    return PortfolioSummary(
        total_value=vals["total_value"],
        cash=vals["cash"],
        buying_power=vals["buying_power"],
        total_cost_basis=round(total_cost, 2),
        total_market_value=round(total_mv, 2),
        total_unrealized_pl=round(total_upl, 2),
        total_unrealized_pl_pct=round(total_upl / total_cost * 100.0, 2) if total_cost else None,
        positions=enriched,
        agentic_value=agentic_value,
        agentic_funded=bool(agentic_value and agentic_value > 0),
    )


def _yf_prices(symbols: list[str]) -> dict[str, dict]:
    import yfinance as yf
    out: dict[str, dict] = {}
    try:
        data = yf.download(symbols, period="5d", interval="1d", progress=False,
                           group_by="ticker", threads=True)
    except Exception:
        return out
    for sym in symbols:
        try:
            closes = data[sym]["Close"].dropna() if len(symbols) > 1 else data["Close"].dropna()
            if len(closes):
                last = float(closes.iloc[-1])
                prev = float(closes.iloc[-2]) if len(closes) > 1 else last
                out[sym.upper()] = {"last": last, "prev_close": prev}
        except Exception:
            continue
    return out
