"""Specialist analyst agents.

Each analyst returns an AgentVerdict. The verdict is computed deterministically
from data first (so the desk works with no LLM key), then optionally enriched
with an LLM-written narrative + extra evidence.
"""
from __future__ import annotations

from typing import Optional

from ..models import (
    AgentVerdict,
    Fundamentals,
    NewsItem,
    Quote,
    TechnicalSnapshot,
)
from ..services import llm


def _clamp(v: int) -> int:
    return max(0, min(100, int(v)))


# --------------------------------------------------------------------------- #
# Technical analyst                                                            #
# --------------------------------------------------------------------------- #
def technical_agent(tech: TechnicalSnapshot) -> AgentVerdict:
    score = 0
    points: list[str] = []
    risks: list[str] = []
    evidence: list[str] = []

    if tech.trend == "bullish":
        score += 25; points.append("Price above rising 20/50 EMAs (uptrend).")
    elif tech.trend == "bearish":
        score -= 25; points.append("Price below falling 20/50 EMAs (downtrend).")

    if tech.macd_hist is not None:
        if tech.macd_hist > 0:
            score += 12; points.append("MACD histogram positive (momentum up).")
        else:
            score -= 12; points.append("MACD histogram negative (momentum down).")

    if tech.rsi is not None:
        evidence.append(f"RSI={tech.rsi:.1f}")
        if tech.rsi >= 70:
            score -= 8; risks.append("RSI overbought (>70) — pullback risk.")
        elif tech.rsi <= 30:
            score += 8; points.append("RSI oversold (<30) — bounce potential.")

    if tech.golden_cross:
        score += 15; points.append("Golden cross (50>200 EMA).")
    if tech.death_cross:
        score -= 15; risks.append("Death cross (50<200 EMA).")
    if tech.bb_squeeze:
        points.append("Bollinger squeeze — expect a volatility expansion move.")

    # ICT structure: unfilled, displacement-backed FVGs near price
    actionable_fvgs = [g for g in tech.fair_value_gaps if not g.filled and g.displacement]
    for g in actionable_fvgs[:3]:
        evidence.append(
            f"{g.direction} FVG {g.bottom}-{g.top} (displacement, unfilled)"
        )
        if g.direction == "bullish":
            score += 7
        else:
            score -= 7
    if actionable_fvgs:
        points.append(
            f"{len(actionable_fvgs)} unfilled displacement FVG(s) — potential magnet/entry zones."
        )

    unswept = [l for l in tech.liquidity if not l.swept]
    buy_side = [l for l in unswept if l.kind == "buy_side"]
    sell_side = [l for l in unswept if l.kind == "sell_side"]
    if buy_side:
        evidence.append(f"Unswept buy-side liquidity near {buy_side[0].price}")
        risks.append("Resting buy-side liquidity above — possible stop-run before continuation.")
    if sell_side:
        evidence.append(f"Unswept sell-side liquidity near {sell_side[0].price}")

    recent_ob = tech.order_blocks[0] if tech.order_blocks else None
    if recent_ob:
        evidence.append(
            f"{recent_ob.direction} order block {recent_ob.bottom}-{recent_ob.top}"
        )

    if tech.support:
        evidence.append(f"Support: {tech.support[:3]}")
    if tech.resistance:
        evidence.append(f"Resistance: {tech.resistance[:3]}")

    bias = "bullish" if score > 12 else "bearish" if score < -12 else "neutral"
    confidence = _clamp(40 + abs(score))
    summary = (
        f"Trend {tech.trend}; " + "; ".join(tech.notes[:3])
        if tech.notes else f"Trend {tech.trend}."
    )
    return AgentVerdict(agent="Technical", bias=bias, confidence=confidence,
                        summary=summary, key_points=points, risks=risks, evidence=evidence)


# --------------------------------------------------------------------------- #
# Fundamental analyst                                                          #
# --------------------------------------------------------------------------- #
def fundamental_agent(f: Fundamentals, last_price: Optional[float]) -> AgentVerdict:
    score = 0
    points: list[str] = []
    risks: list[str] = []
    evidence: list[str] = []
    fair_value = None

    if f.revenue_growth is not None:
        evidence.append(f"Rev growth {f.revenue_growth*100:.1f}%")
        score += 12 if f.revenue_growth > 0.10 else (-8 if f.revenue_growth < 0 else 0)
        if f.revenue_growth > 0.10:
            points.append(f"Revenue growing {f.revenue_growth*100:.0f}% YoY.")
        elif f.revenue_growth < 0:
            risks.append("Revenue contracting YoY.")

    if f.earnings_growth is not None:
        evidence.append(f"Earnings growth {f.earnings_growth*100:.1f}%")
        score += 10 if f.earnings_growth > 0 else -10

    if f.profit_margin is not None:
        evidence.append(f"Net margin {f.profit_margin*100:.1f}%")
        if f.profit_margin > 0.15:
            score += 8; points.append("Strong net margins (>15%).")
        elif f.profit_margin < 0:
            score -= 8; risks.append("Unprofitable (negative margin).")

    if f.forward_pe is not None:
        evidence.append(f"Fwd P/E {f.forward_pe:.1f}")
        if 0 < f.forward_pe < 18:
            score += 8; points.append("Reasonable forward valuation (P/E <18).")
        elif f.forward_pe > 45:
            score -= 8; risks.append("Rich valuation (fwd P/E >45).")

    if f.debt_to_equity is not None and f.debt_to_equity > 200:
        score -= 6; risks.append("High leverage (D/E >2x).")

    # Analyst consensus as a fair-value anchor
    if f.target_mean_price and last_price:
        fair_value = f.target_mean_price
        upside = (f.target_mean_price - last_price) / last_price * 100
        evidence.append(f"Street target ${f.target_mean_price:.2f} ({upside:+.1f}%)")
        score += 12 if upside > 10 else (-12 if upside < -10 else 0)
        points.append(f"Analyst mean target implies {upside:+.0f}% vs price.")
    if f.recommendation:
        evidence.append(f"Consensus: {f.recommendation}")

    if f.next_earnings_date:
        risks.append(f"Earnings on {f.next_earnings_date} — event risk.")
        evidence.append(f"Next earnings: {f.next_earnings_date}")

    bias = "bullish" if score > 10 else "bearish" if score < -10 else "neutral"
    confidence = _clamp(40 + abs(score))
    summary = f"{f.name or f.symbol}: {f.sector or 'n/a'} / {f.industry or 'n/a'}."
    verdict = AgentVerdict(agent="Fundamental", bias=bias, confidence=confidence,
                           summary=summary, key_points=points, risks=risks, evidence=evidence)
    verdict_fair_value = fair_value  # surfaced via synthesis
    setattr(verdict, "_fair_value", verdict_fair_value)
    return verdict


# --------------------------------------------------------------------------- #
# News / catalyst analyst (LLM-enriched when available)                        #
# --------------------------------------------------------------------------- #
def news_agent(symbol: str, news: list[NewsItem]) -> AgentVerdict:
    if not news:
        return AgentVerdict(agent="News/Catalyst", bias="neutral", confidence=30,
                            summary="No recent headlines found.")

    cats = {}
    for n in news:
        cats[n.category or "general"] = cats.get(n.category or "general", 0) + 1
    evidence = [f"{n.title}" + (f" — {n.source}" if n.source else "") for n in news[:6]]
    points = [f"Catalyst mix: {', '.join(f'{k}:{v}' for k, v in cats.items())}."]
    risks = []
    if cats.get("m&a"):
        points.append("M&A/deal chatter present.")
    if cats.get("earnings"):
        points.append("Earnings-related coverage present.")
    if cats.get("analyst"):
        points.append("Analyst rating activity present.")

    # Deterministic default; LLM refines if available
    verdict = AgentVerdict(agent="News/Catalyst", bias="neutral", confidence=45,
                           summary=f"{len(news)} recent items.", key_points=points,
                           risks=risks, evidence=evidence)

    if llm.is_enabled():
        try:
            headlines = "\n".join(
                f"- [{n.category}] {n.title} ({n.source or '?'}) {n.summary or ''}"[:300]
                for n in news[:14]
            )
            data = llm.complete_json(
                system=(
                    "You are a sell-side catalyst analyst. Judge near-term directional "
                    "impact of news on a stock. Be skeptical of stale or low-quality items."
                ),
                user=(
                    f"Stock: {symbol}. Recent headlines:\n{headlines}\n\n"
                    "Return STRICT JSON: {\"bias\":\"bullish|bearish|neutral\","
                    "\"confidence\":0-100,\"summary\":string,"
                    "\"key_points\":[..],\"risks\":[..]}. "
                    "Base everything ONLY on the headlines provided; do not invent facts."
                ),
            )
            if isinstance(data, dict):
                verdict.bias = data.get("bias", verdict.bias)
                verdict.confidence = _clamp(data.get("confidence", verdict.confidence))
                verdict.summary = data.get("summary", verdict.summary)
                verdict.key_points = data.get("key_points", verdict.key_points) or verdict.key_points
                verdict.risks = data.get("risks", verdict.risks) or verdict.risks
        except Exception:
            pass
    return verdict


# --------------------------------------------------------------------------- #
# Macro / politics analyst                                                     #
# --------------------------------------------------------------------------- #
def macro_agent(symbol: str, macro_headlines: list[dict]) -> AgentVerdict:
    evidence = [h.get("title", "") for h in macro_headlines[:5] if h.get("title")]
    verdict = AgentVerdict(
        agent="Macro/Politics", bias="neutral", confidence=35,
        summary="Broad market backdrop.", evidence=evidence,
    )
    if llm.is_enabled() and evidence:
        try:
            data = llm.complete_json(
                system="You assess macro and political backdrop risk for equities.",
                user=(
                    f"Stock: {symbol}. Macro/political headlines today:\n"
                    + "\n".join(f"- {e}" for e in evidence)
                    + "\n\nReturn STRICT JSON: {\"bias\":\"bullish|bearish|neutral\","
                    "\"confidence\":0-100,\"summary\":string,\"key_points\":[..],\"risks\":[..]}."
                ),
            )
            if isinstance(data, dict):
                verdict.bias = data.get("bias", verdict.bias)
                verdict.confidence = _clamp(data.get("confidence", verdict.confidence))
                verdict.summary = data.get("summary", verdict.summary)
                verdict.key_points = data.get("key_points", []) or []
                verdict.risks = data.get("risks", []) or []
        except Exception:
            pass
    return verdict


# --------------------------------------------------------------------------- #
# Sentiment analyst (price-action + news tone proxy)                           #
# --------------------------------------------------------------------------- #
def sentiment_agent(quote: Optional[Quote], news: list[NewsItem]) -> AgentVerdict:
    score = 0
    points: list[str] = []
    if quote:
        if quote.change_pct > 2:
            score += 15; points.append(f"Up {quote.change_pct:.1f}% on the session.")
        elif quote.change_pct < -2:
            score -= 15; points.append(f"Down {quote.change_pct:.1f}% on the session.")
    # crude tone proxy from news categories
    pos_kw = sum(1 for n in news if n.category in ("earnings", "m&a", "analyst"))
    if pos_kw >= 3:
        points.append("Active flow of catalyst headlines (attention/momentum).")
    bias = "bullish" if score > 8 else "bearish" if score < -8 else "neutral"
    return AgentVerdict(agent="Sentiment", bias=bias, confidence=_clamp(40 + abs(score)),
                        summary="Short-term sentiment from price action + news flow.",
                        key_points=points)
