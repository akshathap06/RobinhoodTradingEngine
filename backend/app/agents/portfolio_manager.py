"""Portfolio-manager synthesis: combine analyst verdicts into one decision.

Deterministic weighting always runs. When an LLM is available it produces the
narrative + can refine the plan, but the trade levels are sanity-checked
against ATR/structure regardless.
"""
from __future__ import annotations

from typing import Optional

from ..models import (
    AgentVerdict,
    Fundamentals,
    Synthesis,
    TechnicalSnapshot,
    TradePlan,
)
from ..services import llm

# Desk weights: technicals/news drive near-term; fundamentals anchor.
_WEIGHTS = {
    "Technical": 0.30,
    "News/Catalyst": 0.25,
    "Fundamental": 0.20,
    "Macro/Politics": 0.10,
    "Sentiment": 0.15,
}
_BIAS_VAL = {"bullish": 1.0, "neutral": 0.0, "bearish": -1.0}


def _weighted_score(verdicts: list[AgentVerdict]) -> float:
    num = den = 0.0
    for v in verdicts:
        w = _WEIGHTS.get(v.agent, 0.1)
        num += w * _BIAS_VAL[v.bias] * (v.confidence / 100.0)
        den += w
    return num / den if den else 0.0


# A structural level is only used for the stop if it sits within this many ATRs;
# beyond that the stop falls back to a volatility (ATR) stop.
_MAX_STOP_ATR = 3.0
_MIN_STOP_ATR = 1.0
_MIN_REWARD_RISK = 2.0


def _build_plan(score: float, tech: Optional[TechnicalSnapshot],
                last_price: float) -> TradePlan:
    if not tech or not last_price:
        return TradePlan(action="hold", rationale="Insufficient data for a plan.")

    atr = tech.atr or (last_price * 0.02)
    # Levels arrive sorted ascending, so pick the *nearest* level on each side
    # explicitly rather than relying on list position.
    supports = [s for s in tech.support if s < last_price]
    resistances = [r for r in tech.resistance if r > last_price]
    nearest_support = max(supports) if supports else None
    nearest_resistance = min(resistances) if resistances else None

    if score > 0.18:
        # Long: stop just under the nearest support if it is close enough,
        # otherwise 1.5x ATR; never tighter than 1x ATR.
        stop = last_price - 1.5 * atr
        if nearest_support is not None and last_price - nearest_support <= _MAX_STOP_ATR * atr:
            stop = nearest_support - 0.1 * atr
        stop = min(stop, last_price - _MIN_STOP_ATR * atr)
        risk = last_price - stop
        # Target: first resistance that pays at least 2R, else a 2R objective.
        target = last_price + _MIN_REWARD_RISK * risk
        for r in sorted(resistances):
            if r - last_price >= _MIN_REWARD_RISK * risk:
                target = r
                break
        return TradePlan(action="buy", entry=round(last_price, 2), stop=round(stop, 2),
                         target=round(target, 2),
                         rationale="Desk net-bullish; entry near market, stop under the "
                                   "nearest support (or 1.5x ATR), target at the first "
                                   "resistance paying >= 2R.")
    if score < -0.18:
        stop = last_price + 1.5 * atr
        if nearest_resistance is not None and nearest_resistance - last_price <= _MAX_STOP_ATR * atr:
            stop = nearest_resistance + 0.1 * atr
        stop = max(stop, last_price + _MIN_STOP_ATR * atr)
        risk = stop - last_price
        target = last_price - _MIN_REWARD_RISK * risk
        for s_ in sorted(supports, reverse=True):
            if last_price - s_ >= _MIN_REWARD_RISK * risk:
                target = s_
                break
        return TradePlan(action="sell", entry=round(last_price, 2), stop=round(stop, 2),
                         target=round(max(target, 0.01), 2),
                         rationale="Desk net-bearish; reduce/avoid. (Note: agentic MCP "
                                   "supports long equities; 'sell' = trim/exit existing.)")
    return TradePlan(action="hold",
                     rationale="Mixed signals; no edge. Wait for confirmation "
                               "(FVG fill, liquidity sweep, or trend alignment).")


def synthesize(symbol: str, verdicts: list[AgentVerdict],
               tech: Optional[TechnicalSnapshot], fundamentals: Optional[Fundamentals],
               last_price: float) -> Synthesis:
    score = _weighted_score(verdicts)
    bias = "bullish" if score > 0.12 else "bearish" if score < -0.12 else "neutral"
    conviction = min(100, int(abs(score) * 100) + 25)

    fair_value = None
    for v in verdicts:
        fv = getattr(v, "_fair_value", None)
        if fv:
            fair_value = fv
    price_target = fundamentals.target_mean_price if fundamentals else None

    plan = _build_plan(score, tech, last_price)

    summary = (
        f"Desk consensus {bias} (score {score:+.2f}). "
        + "; ".join(f"{v.agent}:{v.bias}" for v in verdicts)
    )

    synth = Synthesis(symbol=symbol.upper(), bias=bias, conviction=conviction,
                      price_target_12m=price_target, fair_value=fair_value,
                      summary=summary, plan=plan)

    if llm.is_enabled():
        try:
            desk = "\n".join(
                f"{v.agent}: {v.bias} ({v.confidence}%) — {v.summary} "
                f"| points: {'; '.join(v.key_points[:3])} "
                f"| risks: {'; '.join(v.risks[:2])}"
                for v in verdicts
            )
            data = llm.complete_json(
                system=(
                    "You are the portfolio manager of an AI trading desk. Synthesize "
                    "specialist analysts into one disciplined decision. Respect the "
                    "deterministic trade levels provided; you may refine the rationale "
                    "but keep risk:reward >= 1.5 and never remove the stop."
                ),
                user=(
                    f"Stock {symbol} @ ${last_price:.2f}.\nAnalyst desk:\n{desk}\n\n"
                    f"Deterministic plan: action={plan.action}, entry={plan.entry}, "
                    f"stop={plan.stop}, target={plan.target}.\n\n"
                    "Return STRICT JSON: {\"summary\": 2-3 sentence thesis, "
                    "\"conviction\": 0-100, \"rationale\": string}."
                ),
            )
            if isinstance(data, dict):
                synth.summary = data.get("summary", synth.summary)
                synth.conviction = max(0, min(100, int(data.get("conviction", conviction))))
                synth.plan.rationale = data.get("rationale", synth.plan.rationale)
        except Exception:
            pass

    return synth
