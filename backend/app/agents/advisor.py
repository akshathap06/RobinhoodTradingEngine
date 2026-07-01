"""Advisor agent: free-form prompt -> personalized guidance.

Accepts any combination of {prompt, ticker, screenshot-derived context} —
including none — and produces an answer plus structured best-buys, upcoming
catalysts, and considerations, grounded in the user's live portfolio.

Works without an LLM (deterministic summary); much richer with one.
"""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

from ..models import (
    AdvisorResult,
    Consideration,
    Idea,
    PortfolioSummary,
    UpcomingEvent,
)
from ..services import indicators, llm, market_data, news as news_svc

_TICKER_RE = re.compile(r"\$([A-Za-z]{1,5})\b")
_BARE_RE = re.compile(r"\b([A-Z]{2,5})\b")
_STOP = {"USD", "CEO", "ETF", "IPO", "GDP", "CPI", "FED", "AI", "EPS", "ATH", "PE",
         "USA", "SEC", "FTC", "DOJ", "P", "L", "PM", "AM", "EST", "PT", "RSI", "MACD"}


def extract_focus(prompt: Optional[str], explicit: Optional[str]) -> Optional[str]:
    if explicit:
        return explicit.upper().lstrip("$")
    if not prompt:
        return None
    m = _TICKER_RE.findall(prompt)
    if m:
        return m[0].upper()
    # Only treat a bare uppercase token as a ticker if the user clearly typed one
    for c in _BARE_RE.findall(prompt):
        if c not in _STOP:
            return c
    return None


def quick_snapshot(symbol: str) -> Optional[dict]:
    """Lightweight per-symbol read for advisor context (no full agent run)."""
    try:
        df = market_data.get_history(symbol, period="3mo", interval="1d")
        if df.empty:
            return None
        tech = indicators.build_snapshot(symbol, df, "3mo")
        fund = market_data.get_fundamentals(symbol, df)
        quote = market_data.get_quote(symbol, df)
        return {
            "symbol": symbol.upper(),
            "name": fund.name,
            "price": quote.price if quote else tech.last_close,
            "day_change_pct": quote.change_pct if quote else None,
            "trend": tech.trend,
            "rsi": tech.rsi,
            "next_earnings": fund.next_earnings_date,
            "target": fund.target_mean_price,
            "recommendation": fund.recommendation,
            "notes": tech.notes,
            "support": tech.support[:2],
            "resistance": tech.resistance[:2],
        }
    except Exception:
        return None


def _detect_intent(prompt: Optional[str], focus: Optional[str]) -> str:
    p = (prompt or "").lower()
    if focus and (not prompt or len(prompt) < 24):
        return "ticker"
    if any(k in p for k in ["my portfolio", "my holdings", "how am i", "p&l", "profit",
                            "how's my", "my positions", "rebalance"]):
        return "portfolio"
    if any(k in p for k in ["buy", "best", "ideas", "what should i", "opportunit",
                            "add", "pick"]):
        return "ideas"
    return "general"


def advise(prompt: Optional[str], focus_symbol: Optional[str],
           portfolio: Optional[PortfolioSummary], analysis=None,
           timeframe: str = "6mo") -> AdvisorResult:
    intent = _detect_intent(prompt, focus_symbol)

    # Symbols to gather context on: holdings + focus
    held = [p.symbol for p in (portfolio.positions if portfolio else [])]
    context_syms: list[str] = []
    for s in ([focus_symbol] if focus_symbol else []) + held:
        if s and s not in context_syms:
            context_syms.append(s)
    context_syms = context_syms[:8]

    snapshots: dict[str, dict] = {}
    if context_syms:
        with ThreadPoolExecutor(max_workers=6) as pool:
            for sym, snap in zip(context_syms, pool.map(quick_snapshot, context_syms)):
                if snap:
                    snapshots[sym] = snap

    macro = news_svc.get_macro_context()

    result = AdvisorResult(
        query=prompt or (focus_symbol or "portfolio review"),
        intent=intent,
        focus_symbol=focus_symbol,
        portfolio=portfolio,
        analysis=analysis,
        llm_used=llm.is_enabled(),
    )

    # Deterministic scaffold (always present, also a fallback)
    _fill_deterministic(result, snapshots, portfolio, macro)

    # LLM enrichment
    if llm.is_enabled():
        try:
            _fill_llm(result, prompt, snapshots, portfolio, macro, analysis)
        except Exception as e:
            result.warnings.append(f"LLM advisor enrichment failed: {e}")

    return result


# --------------------------------------------------------------------------- #
# Deterministic                                                                #
# --------------------------------------------------------------------------- #
def _fill_deterministic(result: AdvisorResult, snaps: dict[str, dict],
                        portfolio: Optional[PortfolioSummary], macro: list[dict]):
    held_syms = {p.symbol for p in (portfolio.positions if portfolio else [])}

    # Upcoming: earnings dates
    for sym, s in snaps.items():
        if s.get("next_earnings"):
            result.upcoming.append(UpcomingEvent(
                symbol=sym, label="Earnings", date=str(s["next_earnings"]),
                note=f"{sym} reports — expect volatility."))
    for m in macro[:3]:
        if m.get("title"):
            result.upcoming.append(UpcomingEvent(symbol=None, label="Macro",
                                                 date=m.get("date"), note=m["title"]))

    # Ideas from technical/analyst bias
    for sym, s in snaps.items():
        action = "hold"
        thesis_bits = []
        if s["trend"] == "bullish":
            action = "buy"; thesis_bits.append("uptrend (price above rising EMAs)")
        elif s["trend"] == "bearish":
            action = "sell" if sym in held_syms else "hold"
            thesis_bits.append("downtrend")
        if s.get("rsi") is not None:
            if s["rsi"] >= 70:
                thesis_bits.append(f"RSI {s['rsi']:.0f} overbought")
            elif s["rsi"] <= 30:
                thesis_bits.append(f"RSI {s['rsi']:.0f} oversold")
        if s.get("target") and s.get("price"):
            up = (s["target"] - s["price"]) / s["price"] * 100
            thesis_bits.append(f"street target {up:+.0f}%")
        result.ideas.append(Idea(symbol=sym, action=action, held=sym in held_syms,
                                 confidence=55,
                                 thesis="; ".join(thesis_bits) or f"{s['trend']} setup"))

    # Considerations
    if portfolio:
        if portfolio.buying_power is not None and portfolio.buying_power < 25:
            result.considerations.append(Consideration(
                text=f"Low buying power (${portfolio.buying_power:.2f}) — limited room to add.",
                severity="watch"))
        if not portfolio.agentic_funded:
            result.considerations.append(Consideration(
                text="Agentic account is unfunded — the engine can analyze but not execute.",
                severity="info"))
        losers = [p for p in portfolio.positions if (p.unrealized_pl_pct or 0) < -10]
        for p in losers:
            result.considerations.append(Consideration(
                text=f"{p.symbol} down {p.unrealized_pl_pct:.1f}% — review thesis / stop.",
                severity="risk"))
        # concentration
        for p in portfolio.positions:
            if (p.weight_pct or 0) > 50:
                result.considerations.append(Consideration(
                    text=f"{p.symbol} is {p.weight_pct:.0f}% of equity — concentrated.",
                    severity="watch"))

    # Deterministic answer
    lines = []
    if portfolio and portfolio.positions:
        pl = portfolio.total_unrealized_pl
        plp = portfolio.total_unrealized_pl_pct
        sign = "up" if pl >= 0 else "down"
        lines.append(
            f"Your equity is worth ~${portfolio.total_market_value:,.0f}, "
            f"{sign} ${abs(pl):,.0f} ({plp:+.1f}%) unrealized on cost basis.")
        winners = sorted(portfolio.positions, key=lambda x: x.unrealized_pl_pct or 0, reverse=True)
        if winners:
            best = winners[0]; worst = winners[-1]
            lines.append(
                f"Best: {best.symbol} ({best.unrealized_pl_pct:+.1f}%). "
                f"Weakest: {worst.symbol} ({worst.unrealized_pl_pct:+.1f}%).")
    if result.focus_symbol and result.focus_symbol in snaps:
        s = snaps[result.focus_symbol]
        lines.append(f"{result.focus_symbol}: ${s['price']:.2f}, {s['trend']} trend"
                     + (f", RSI {s['rsi']:.0f}" if s.get("rsi") else "") + ".")
    if not lines:
        lines.append("Enter a ticker, a question, or a screenshot to get tailored guidance.")
    result.answer = " ".join(lines)


# --------------------------------------------------------------------------- #
# LLM                                                                          #
# --------------------------------------------------------------------------- #
def _fill_llm(result: AdvisorResult, prompt: Optional[str], snaps: dict[str, dict],
              portfolio: Optional[PortfolioSummary], macro: list[dict], analysis):
    port_lines = []
    if portfolio:
        port_lines.append(
            f"Equity value ${portfolio.total_market_value:,.0f}, unrealized "
            f"{portfolio.total_unrealized_pl:+,.0f} ({portfolio.total_unrealized_pl_pct:+.1f}%), "
            f"cash ${portfolio.cash or 0:,.0f}, buying power ${portfolio.buying_power or 0:,.0f}, "
            f"agentic funded: {portfolio.agentic_funded}.")
        for p in portfolio.positions:
            port_lines.append(
                f"  {p.symbol}: {p.quantity} sh @ ${p.avg_cost} -> ${p.last_price} "
                f"({p.unrealized_pl_pct:+.1f}% unreal, {p.weight_pct or 0:.0f}% wt)")
    snap_lines = [
        f"  {s['symbol']}: ${s.get('price')}, {s['trend']}, RSI "
        f"{(s.get('rsi') or 0):.0f}, earnings {s.get('next_earnings') or 'n/a'}, "
        f"target {s.get('target') or 'n/a'}, notes: {'; '.join(s.get('notes', [])[:3])}"
        for s in snaps.values()
    ]
    macro_lines = [f"  - {m.get('title')}" for m in macro[:6] if m.get("title")]
    focus_block = ""
    if analysis and analysis.synthesis:
        syn = analysis.synthesis
        focus_block = (f"\nDeep analysis of {analysis.symbol}: desk {syn.bias} "
                       f"({syn.conviction}%), plan {syn.plan.action} "
                       f"entry {syn.plan.entry} stop {syn.plan.stop} target {syn.plan.target}.")

    user = f"""User request: {prompt or '(no text — give a portfolio review and best ideas)'}

Portfolio:
{chr(10).join(port_lines) or '  (not connected)'}

Live snapshots (holdings + focus):
{chr(10).join(snap_lines) or '  (none)'}

Macro/news headlines:
{chr(10).join(macro_lines) or '  (none)'}{focus_block}

Answer the user. Be concrete and personalized to THIS portfolio. Only use the
data above — do not invent prices or facts. Return STRICT JSON:
{{
 "answer": "2-5 sentence direct, helpful response to the user",
 "ideas": [{{"symbol":"X","action":"buy|sell|hold","thesis":"why (cite data)","confidence":0-100}}],
 "upcoming": [{{"symbol":"X or null","label":"Earnings|Macro|Catalyst","date":"str or null","note":"str"}}],
 "considerations": [{{"text":"factor to weigh","severity":"info|watch|risk"}}]
}}"""

    data = llm.complete_json(
        system=("You are a sharp, candid portfolio advisor for a retail trader. You weigh "
                "technicals, fundamentals, news, macro and risk. You are not a fiduciary and "
                "always frame ideas as considerations, never guarantees."),
        user=user, max_tokens=1600,
    )
    if not isinstance(data, dict):
        return
    held = {p.symbol for p in (portfolio.positions if portfolio else [])}
    if data.get("answer"):
        result.answer = data["answer"]
    if isinstance(data.get("ideas"), list):
        result.ideas = [
            Idea(symbol=str(i.get("symbol", "")).upper(),
                 action=i.get("action", "hold") if i.get("action") in ("buy", "sell", "hold") else "hold",
                 thesis=i.get("thesis", ""), confidence=int(i.get("confidence", 50) or 50),
                 held=str(i.get("symbol", "")).upper() in held)
            for i in data["ideas"] if i.get("symbol")
        ] or result.ideas
    if isinstance(data.get("upcoming"), list) and data["upcoming"]:
        result.upcoming = [
            UpcomingEvent(symbol=(u.get("symbol") or None), label=u.get("label", "Event"),
                          date=u.get("date"), note=u.get("note"))
            for u in data["upcoming"]
        ]
    if isinstance(data.get("considerations"), list) and data["considerations"]:
        result.considerations = [
            Consideration(text=c.get("text", ""),
                          severity=c.get("severity", "info") if c.get("severity") in ("info", "watch", "risk") else "info")
            for c in data["considerations"] if c.get("text")
        ]
