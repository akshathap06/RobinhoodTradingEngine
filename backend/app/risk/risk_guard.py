"""Deterministic Risk Guard.

This is plain, auditable code — NOT the LLM. It is the last gate before any
order reaches the broker. It can shrink or outright veto a trade. The
execution layer must call `evaluate()` and refuse to place anything that is
not approved.
"""
from __future__ import annotations

from typing import Optional

from ..config import get_settings
from ..models import Fundamentals, OrderRequest, RiskCheck, TradePlan


def evaluate(
    order: OrderRequest,
    *,
    account_value: float,
    buying_power: float,
    day_pnl_pct: float = 0.0,
    last_price: Optional[float] = None,
    fundamentals: Optional[Fundamentals] = None,
    plan: Optional[TradePlan] = None,
) -> RiskCheck:
    s = get_settings()
    reasons: list[str] = []
    approved = True

    price = order.limit_price or last_price
    if not price or price <= 0:
        return RiskCheck(approved=False, reasons=["No valid price to size the order."])

    qty = order.quantity
    notional = qty * price

    # --- Hard vetoes ------------------------------------------------------- #
    if order.side == "buy":
        # Daily drawdown circuit breaker
        if day_pnl_pct <= -abs(s.risk_max_daily_drawdown_pct):
            return RiskCheck(
                approved=False,
                reasons=[f"VETO: account down {day_pnl_pct:.1f}% today "
                         f"(>{s.risk_max_daily_drawdown_pct}% limit). No new buys."],
            )

        # Buying power
        if notional > buying_power:
            scaled = max(0.0, buying_power / price)
            reasons.append(f"Reduced size: ${notional:.0f} exceeded buying power "
                           f"${buying_power:.0f}.")
            qty = _round_qty(scaled)
            notional = qty * price

        # Per-position dollar cap
        if notional > s.risk_max_position_usd:
            scaled = s.risk_max_position_usd / price
            reasons.append(f"Reduced size: capped at ${s.risk_max_position_usd:.0f} "
                           f"max position.")
            qty = _round_qty(scaled)
            notional = qty * price

        # Per-position % of account cap
        max_pct_usd = account_value * (s.risk_max_position_pct / 100.0)
        if account_value > 0 and notional > max_pct_usd:
            scaled = max_pct_usd / price
            reasons.append(f"Reduced size: capped at {s.risk_max_position_pct}% "
                           f"of account (${max_pct_usd:.0f}).")
            qty = _round_qty(scaled)
            notional = qty * price

        # Liquidity gate
        if fundamentals and fundamentals.avg_dollar_volume_20d is not None:
            if fundamentals.avg_dollar_volume_20d < s.risk_min_avg_dollar_volume:
                return RiskCheck(
                    approved=False,
                    reasons=[f"VETO: 20d avg $vol ${fundamentals.avg_dollar_volume_20d:,.0f} "
                             f"below ${s.risk_min_avg_dollar_volume:,.0f} liquidity floor."],
                )

        # Stop-loss requirement
        if s.risk_require_stop:
            stop = (plan.stop if plan else None) or order.stop
            if not stop:
                return RiskCheck(
                    approved=False,
                    reasons=["VETO: a stop loss is required for every buy "
                             "(RISK_REQUIRE_STOP=true)."],
                )
            if stop >= price:
                return RiskCheck(
                    approved=False,
                    reasons=[f"VETO: stop ${stop:.2f} is not below entry ${price:.2f}."],
                )
            # Risk:reward sanity if a target exists
            target = (plan.target if plan else None) or order.target
            if target:
                rr = (target - price) / (price - stop) if price > stop else 0
                if rr < 1.2:
                    reasons.append(f"Warning: risk:reward {rr:.2f} is below 1.2.")

    # Always normalize to a broker-safe precision (Robinhood rejects >8 dp).
    qty = _round_qty(qty)
    notional = qty * price

    if qty <= 0:
        return RiskCheck(approved=False,
                         reasons=reasons + ["VETO: sized quantity rounded to zero."])

    if not reasons:
        reasons.append("All risk checks passed.")

    return RiskCheck(approved=approved, reasons=reasons,
                     adjusted_quantity=qty, adjusted_notional_usd=round(notional, 2))


def _round_qty(qty: float) -> float:
    """Robinhood fractional shares allow <=8 decimals; use 6 for safety."""
    return round(qty, 6)
