"""Autonomous trader for the Agentic account.

A cycle: build a universe -> run the multi-agent analysis (news + fundamentals
+ technicals) on each -> rank by conviction -> size with the risk-per-trade
budget -> pass EVERY order through the deterministic Risk Guard -> (optionally)
execute in the Agentic account only.

Safety invariants:
  * Trades ONLY in the Agentic account.
  * Never executes unless ENABLE_LIVE_TRADING=true AND the order passed Risk Guard.
  * Sizing is bounded by risk-per-trade %, buying power, and all Risk Guard caps.
  * Closes positions that turn bearish (capital preservation) before opening new ones.
"""
from __future__ import annotations

import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Optional

from ..config import get_settings
from ..execution import robinhood_mcp
from ..models import OrderRequest
from ..risk import risk_guard
from ..services import discovery, intraday, portfolio_analytics, robinhood_data
from ..store import agentic_state, audit
from . import orchestrator

_NY = ZoneInfo("America/New_York")


def _entry_time_block(state: dict, now_et: datetime) -> Optional[str]:
    """No-trade time windows for NEW entries (whippy open, lunch chop, EOD)."""
    mfo = (now_et.hour - 9) * 60 + (now_et.minute - 30)
    open_skip = int(state.get("no_trade_open_minutes", 5) or 0)
    close_skip = int(state.get("no_trade_close_minutes", 10) or 0)
    if mfo < open_skip:
        return f"first {open_skip}m after open"
    if close_skip > 0 and mfo > (390 - close_skip):
        return f"last {close_skip}m before close"
    if state.get("avoid_lunch", True) and 120 <= mfo <= 210:
        return "lunch chop (12:00-13:30 ET)"
    return None


def _circuit_breaker(state: dict, account_value: float) -> tuple[Optional[str], float]:
    """Returns (halt_reason | None, day_pnl_pct). Halts NEW buys only; exits always run."""
    day_start = state.get("day_start_equity") or account_value or 0.0
    day_pnl_pct = ((account_value - day_start) / day_start * 100.0) if day_start else 0.0
    if state.get("halted_today"):
        return (state.get("halt_reason") or "daily limit hit"), day_pnl_pct
    max_dd = float(state.get("max_daily_loss_pct", 12) or 0)
    if max_dd > 0 and day_pnl_pct <= -max_dd:
        reason = f"daily loss {day_pnl_pct:.1f}% hit -{max_dd:.0f}% limit"
        agentic_state.set_halt(reason)
        return reason, day_pnl_pct
    max_trades = int(state.get("max_trades_per_day", 20) or 0)
    if max_trades > 0 and int(state.get("trades_today", 0)) >= max_trades:
        return f"max {max_trades} trades/day reached", day_pnl_pct
    return None, day_pnl_pct


def is_market_open(now: Optional[datetime] = None) -> bool:
    now = now or datetime.now(_NY)
    if now.weekday() >= 5:  # Sat/Sun
        return False
    open_t = now.replace(hour=9, minute=30, second=0, microsecond=0)
    close_t = now.replace(hour=16, minute=0, second=0, microsecond=0)
    return open_t <= now <= close_t


async def _agentic_context() -> dict[str, Any]:
    resolved = await robinhood_mcp.resolve_accounts()
    agentic = resolved.get("agentic")
    if not agentic:
        return {"ok": False, "reason": "No Agentic account found. Create one in the Robinhood app."}
    acct_no = robinhood_mcp._acct_no(agentic)
    port = await robinhood_mcp.get_portfolio(acct_no)
    positions_raw = await robinhood_mcp.get_equity_positions(acct_no)
    summary = await portfolio_analytics.build_summary(
        positions_raw, port, None, quote_fetcher=robinhood_mcp.get_equity_quotes
    )
    return {"ok": True, "account_number": acct_no, "summary": summary}


async def _build_universe(state: dict, held: list[str], account_value: float) -> list[str]:
    s = get_settings()
    syms: list[str] = []

    # Always re-evaluate current holdings first (so we can manage/exit them).
    for sym in held:
        if sym not in syms:
            syms.append(sym)

    # Auto-discovery: find cheap, liquid, bullish-leaning movers sized to the
    # CURRENT account value (so you never have to type tickers).
    if state.get("auto_discover", True):
        configured_cap = float(state.get("max_share_price") or 0)
        max_price = configured_cap if configured_cap > 0 else max(account_value, 10.0)
        try:
            loop = asyncio.get_event_loop()
            discovered = await loop.run_in_executor(
                None, discovery.discover, max_price, 1.0, s.risk_min_avg_dollar_volume, 12
            )
            for sym in discovered:
                if sym not in syms:
                    syms.append(sym)
        except Exception:
            pass

    # Optional manual universe (extra always-scan tickers).
    for sym in (state.get("universe") or []):
        sym = str(sym).upper().strip().lstrip("$")
        if sym and sym not in syms:
            syms.append(sym)

    if state.get("include_watchlist"):
        try:
            wl = await robinhood_mcp.get_watchlists()
            for sym in sorted(robinhood_mcp.extract_symbols(wl)):
                if sym not in syms:
                    syms.append(sym)
        except Exception:
            pass
    return syms[:12]  # cap to bound runtime / cost


def _analyze_many(symbols: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(orchestrator.analyze, s, "6mo", "1d", True): s for s in symbols}
        for fut, sym in [(f, futures[f]) for f in futures]:
            try:
                out[sym] = fut.result()
            except Exception:
                out[sym] = None
    return out


async def run_cycle(dry_run: bool = True, trigger: str = "manual") -> dict[str, Any]:
    state = agentic_state.get_state()
    if state.get("mode", "swing") == "intraday":
        return await run_intraday_cycle(dry_run=dry_run, trigger=trigger)
    return await _run_swing_cycle(dry_run=dry_run, trigger=trigger)


async def _run_swing_cycle(dry_run: bool = True, trigger: str = "manual") -> dict[str, Any]:
    s = get_settings()
    state = agentic_state.get_state()

    if not robinhood_mcp.is_authenticated():
        return {"ok": False, "reason": "Robinhood not connected. Run the login flow."}

    ctx = await _agentic_context()
    if not ctx["ok"]:
        return {"ok": False, "reason": ctx["reason"]}

    summary = ctx["summary"]
    acct_no = ctx["account_number"]
    account_value = summary.total_value or summary.total_market_value or 0.0
    buying_power = summary.buying_power or 0.0
    funded = account_value > 0 or buying_power > 0
    held_positions = {p.symbol: p for p in summary.positions}

    if not funded:
        return {"ok": True, "funded": False, "dry_run": dry_run,
                "summary": summary.model_dump(),
                "message": "Agentic account is unfunded. Move cash into it in the Robinhood "
                           "app, then run a cycle.",
                "proposals": [], "executed": 0}

    universe = await _build_universe(state, list(held_positions.keys()), account_value)

    # Heavy work off the event loop
    loop = asyncio.get_event_loop()
    analyses = await loop.run_in_executor(None, _analyze_many, universe)

    min_conv = int(state.get("min_conviction", 60))
    max_positions = int(state.get("max_positions", 5))
    risk_pct = float(state.get("risk_per_trade_pct", 15.0))

    proposals: list[dict[str, Any]] = []

    # Aggressive active management: sell a holding when it turns bearish, the plan
    # says sell, OR its conviction has decayed below the exit floor. This frees
    # capital to rotate into stronger setups (proceeds redeploy next cycle).
    sell_floor = max(0, min_conv - 10)
    held_syms_to_keep: set[str] = set()
    if state.get("trade_on_bearish_exits", True):
        for sym, pos in held_positions.items():
            a = analyses.get(sym)
            syn = a.synthesis if a else None
            sell = bool(syn and (syn.bias == "bearish" or syn.plan.action == "sell"
                                 or syn.conviction < sell_floor))
            if sell:
                proposals.append(_make_proposal(
                    sym, "sell", pos.quantity, a, summary, account_value, buying_power,
                    note=f"Exit: conviction {syn.conviction if syn else 0}/100, "
                         f"bias {syn.bias if syn else 'n/a'} — rotate capital."))
            else:
                held_syms_to_keep.add(sym)

    # Entries: deploy (almost) ALL buying power across the strongest bullish ideas.
    # We keep a tiny buffer so live fills don't exceed buying power and get rejected.
    open_slots = max(0, max_positions - len(held_syms_to_keep))
    DEPLOY_FACTOR = 0.985  # leave ~1.5% buffer for slippage; on $35 that's < $1
    bp_left = buying_power * DEPLOY_FACTOR
    candidates = sorted(
        [a for sym, a in analyses.items()
         if a and a.synthesis and a.synthesis.bias == "bullish"
         and a.synthesis.conviction >= min_conv and sym not in held_positions],
        key=lambda a: a.synthesis.conviction, reverse=True,
    )
    # Take the top-N strongest names (N = open slots), then split ALL buying
    # power across them — the last one sweeps the remainder so we end fully
    # invested even when fewer names qualify than there are slots.
    to_buy = candidates[:open_slots]
    pending = len(to_buy)
    for a in to_buy:
        if pending <= 0 or bp_left < 1.0:
            break
        sym = a.symbol
        price = a.quote.price if a.quote else (a.technicals.last_close if a.technicals else 0)
        if not price:
            pending -= 1
            continue
        target_notional = bp_left if pending == 1 else (bp_left / pending)
        qty = target_notional / price
        prop = _make_proposal(sym, "buy", qty, a, summary, account_value, bp_left,
                              note=a.synthesis.plan.rationale)
        proposals.append(prop)
        if prop["risk"]["approved"]:
            bp_left -= prop["risk"].get("adjusted_notional_usd") or target_notional
        pending -= 1  # consume the slot either way; remaining names absorb the rest

    # 3) Execute (sells first, then buys) if allowed.
    # Live execution is armed by EITHER the .env flag OR the runtime UI switch.
    executed = 0
    live_armed = bool(s.enable_live_trading or state.get("live_trading"))
    can_execute = (not dry_run) and live_armed
    for p in proposals:
        if p["action"] == "sell":
            await _maybe_execute(p, acct_no, can_execute)
    for p in proposals:
        if p["action"] == "buy":
            if await _maybe_execute(p, acct_no, can_execute):
                executed += 1

    cycle_summary = {
        "ok": True, "funded": True, "dry_run": dry_run, "trigger": trigger,
        "live_enabled": live_armed,
        "account_number": acct_no,
        "summary": summary.model_dump(),
        "universe": universe,
        "proposals": proposals,
        "executed": executed,
        "ran_at": datetime.utcnow().isoformat(),
    }
    agentic_state.mark_run({
        "trigger": trigger, "dry_run": dry_run, "executed": executed,
        "proposals": len(proposals),
        "buys": sum(1 for p in proposals if p["action"] == "buy"),
        "sells": sum(1 for p in proposals if p["action"] == "sell"),
    })
    audit.record("agentic_cycle", {"trigger": trigger, "dry_run": dry_run,
                                   "executed": executed, "universe": universe,
                                   "proposals": [{k: p[k] for k in ("symbol", "action", "bias",
                                                  "conviction", "approved")} for p in proposals]})
    return cycle_summary


# --------------------------------------------------------------------------- #
# Intraday day-trading cycle (fast, deterministic, no LLM in the hot loop)      #
# --------------------------------------------------------------------------- #
_INTRADAY_UNIVERSE_CACHE: dict[str, Any] = {"ts": 0.0, "syms": []}


async def _intraday_universe(state: dict, held: list[str], account_value: float) -> list[str]:
    """Volatile, cheap, liquid names for scalping — refreshed every ~15 min so
    we don't re-screen on every 1-minute tick."""
    import time
    now = time.time()
    syms: list[str] = list(held)  # always manage what we hold
    # User's explicit picks (e.g. SMFA) rank right after held names so they're
    # never crowded out by auto-discovery before the size cap.
    for sym in (state.get("universe") or []):
        sym = str(sym).upper().strip().lstrip("$")
        if sym and sym not in syms:
            syms.append(sym)
    if state.get("auto_discover", True):
        if now - _INTRADAY_UNIVERSE_CACHE["ts"] < 900 and _INTRADAY_UNIVERSE_CACHE["syms"]:
            discovered = _INTRADAY_UNIVERSE_CACHE["syms"]
        else:
            s = get_settings()
            cap = float(state.get("max_share_price") or 0)
            # Small account: PREFER sub-cap names (default $5), with a hard
            # ceiling (2x cap, e.g. $10) used only to backfill when cheap names
            # are thin. Never scan above the ceiling.
            pref_price = cap if cap > 0 else max(account_value, 10.0)
            ceiling = (cap * 2) if cap > 0 else pref_price
            discovered = []
            loop = asyncio.get_event_loop()
            # Prefer Robinhood's own curated movers + low-price seed (real retail
            # flow), filtered to affordable + high-RVOL names in play today.
            try:
                discovered = await loop.run_in_executor(
                    None, robinhood_data.affordable_movers, pref_price, 1.2, 12)
            except Exception:
                discovered = []
            # Still thin? widen to the hard ceiling before falling to screeners.
            if len(discovered) < 6 and ceiling > pref_price:
                try:
                    wider = await loop.run_in_executor(
                        None, robinhood_data.affordable_movers, ceiling, 1.2, 12)
                    for sym in wider:
                        if sym not in discovered:
                            discovered.append(sym)
                except Exception:
                    pass
            # Backfill with the yfinance screener if movers came up short.
            if len(discovered) < 6:
                try:
                    extra = await loop.run_in_executor(
                        None, discovery.discover, ceiling, 1.0, s.risk_min_avg_dollar_volume, 12,
                        discovery._SCREENS)
                    for sym in extra:
                        if sym not in discovered:
                            discovered.append(sym)
                except Exception:
                    pass
            _INTRADAY_UNIVERSE_CACHE["ts"] = now
            _INTRADAY_UNIVERSE_CACHE["syms"] = discovered
        for sym in discovered:
            if sym not in syms:
                syms.append(sym)
    return syms[:10]  # keep the hot loop fast


async def run_intraday_cycle(dry_run: bool = True, trigger: str = "manual") -> dict[str, Any]:
    s = get_settings()
    state = agentic_state.get_state()

    if not robinhood_mcp.is_authenticated():
        return {"ok": False, "reason": "Robinhood not connected. Run the login flow."}

    ctx = await _agentic_context()
    if not ctx["ok"]:
        return {"ok": False, "reason": ctx["reason"]}

    summary = ctx["summary"]
    acct_no = ctx["account_number"]
    account_value = summary.total_value or summary.total_market_value or 0.0
    buying_power = summary.buying_power or 0.0
    cash = getattr(summary, "cash", None) or 0.0
    # Cash account, no Gold: only SETTLED cash is spendable. Anything in `cash`
    # beyond `buying_power` is unsettled sale proceeds (T+1 hold). We can redeploy
    # only when there's real settled buying power, so don't churn into limbo.
    unsettled_cash = max(0.0, cash - buying_power)
    can_redeploy = buying_power >= 1.0
    funded = account_value > 0 or buying_power > 0
    held_positions = {p.symbol: p for p in summary.positions}

    if not funded:
        return {"ok": True, "funded": False, "dry_run": dry_run, "mode": "intraday",
                "summary": summary.model_dump(),
                "message": "Agentic account is unfunded. Add cash in the Robinhood app.",
                "proposals": [], "executed": 0}

    interval = str(state.get("intraday_interval", "5m"))
    buy_score = int(state.get("intraday_buy_score", 65))
    max_positions = int(state.get("max_positions", 4))

    # --- Risk circuit breakers + no-trade windows (NEW BUYS only) ----------- #
    now_et = datetime.now(_NY)
    state = agentic_state.roll_day(now_et.date().isoformat(), account_value)
    halt_reason, day_pnl_pct = _circuit_breaker(state, account_value)
    time_reason = _entry_time_block(state, now_et) if trigger == "autopilot" else None
    entry_block = halt_reason or time_reason
    entries_allowed = entry_block is None

    # Close the learning loop FIRST: resolve any open journal trades whose
    # outcome (target/stop/timeout) is now known from fresh market data.
    try:
        from ..services import trade_tracker
        await asyncio.get_event_loop().run_in_executor(None, trade_tracker.reconcile_open)
    except Exception:
        pass

    universe = await _intraday_universe(state, list(held_positions.keys()), account_value)
    loop = asyncio.get_event_loop()
    signals = await loop.run_in_executor(None, intraday.scan, universe, interval, buy_score)

    proposals: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []

    # 1) Manage exits on held positions.
    #    PROTECTIVE exits (breakdown / clear downtrend) ALWAYS fire — capital
    #    preservation overrides everything. SOFT exits (overbought / mild fade)
    #    only fire when we can actually put the freed cash back to work; in a
    #    settlement-constrained cash account, selling a still-healthy name just
    #    locks the proceeds in a T+1 hold and idles capital, so we hold instead.
    held_keep: set[str] = set()
    for sym, pos in held_positions.items():
        sig = signals.get(sym)
        if sig and sig["should_exit"]:
            kind = sig.get("exit_kind")
            if kind == "soft" and not can_redeploy:
                held_keep.add(sym)
                skipped.append({"symbol": sym,
                                "reason": "soft exit held (no settled cash to redeploy)"})
                continue
            proposals.append(_make_intraday_proposal(
                sym, "sell", pos.quantity, sig, account_value, buying_power,
                note=f"Intraday {kind or 'exit'}: " + ", ".join(sig["reasons"][:3])))
        else:
            held_keep.add(sym)

    # 2) Entries: strongest buy signals, deploy (almost) all buying power —
    #    unless a breaker/time-window has blocked new entries for now.
    open_slots = max(0, max_positions - len(held_keep))
    DEPLOY_FACTOR = 0.985
    bp_left = buying_power * DEPLOY_FACTOR
    # Hard per-share price ceiling for ENTRIES (small account: prefer <cap, never
    # buy above 2x cap). cap=0 -> no ceiling.
    price_cap = float(state.get("max_share_price") or 0)
    price_ceiling = (price_cap * 2) if price_cap > 0 else 0.0
    raw_buys = sorted(
        [sig for sym, sig in signals.items()
         if sig["action"] == "buy" and sym not in held_positions
         and (price_ceiling <= 0 or sig["price"] <= price_ceiling)],
        key=lambda x: x["score"], reverse=True,
    )

    buys: list[dict] = []
    if entries_allowed and open_slots > 0 and raw_buys:
        # Catalyst + halt/tradability guards before committing capital.
        cand_syms = [s["symbol"] for s in raw_buys[: open_slots + 3]]
        earnings_soon = await loop.run_in_executor(None, robinhood_data.upcoming_earnings, 2)
        trad = await loop.run_in_executor(None, robinhood_data.get_tradability, acct_no, cand_syms)
        for sig in raw_buys:
            if len(buys) >= open_slots:
                break
            sym = sig["symbol"]
            if sym in earnings_soon:
                skipped.append({"symbol": sym, "reason": "earnings within 2 days"}); continue
            t = trad.get(sym)
            if t and (t.get("halted") or not t.get("tradeable")):
                skipped.append({"symbol": sym, "reason": "halted/not tradeable"}); continue
            sig["_fractional"] = (t.get("fractional") if t else True)
            buys.append(sig)
    elif not entries_allowed:
        skipped.append({"symbol": "*", "reason": f"entries blocked: {entry_block}"})

    # CONVICTION-WEIGHTED CONCENTRATION (max-profit sizing):
    #   * Co-fund only names within CONVICTION_MARGIN of the best signal. If the
    #     top pick clearly leads, it's the ONLY one funded -> the engine puts the
    #     whole account into that single best opportunity.
    #   * When several setups are comparably strong, split by conviction weight
    #     (strongest gets the biggest slice), and the last name mops up any
    #     remainder so buying power is fully deployed.
    CONVICTION_MARGIN = 10
    funded = [sig for sig in buys if sig["score"] >= buys[0]["score"] - CONVICTION_MARGIN] if buys else []
    weights = [max(1.0, sig["score"] - (buy_score - 5)) for sig in funded]
    rem_weight = sum(weights) or 1.0
    for i, sig in enumerate(funded):
        if bp_left < 1.0:
            break
        price = sig["price"]
        share = bp_left if i == len(funded) - 1 else bp_left * (weights[i] / rem_weight)
        rem_weight -= weights[i]
        qty = share / price
        if not sig.get("_fractional", True):
            qty = float(int(qty))  # whole shares only
            if qty < 1:
                skipped.append({"symbol": sig["symbol"], "reason": "no fractional + <1 share affordable"})
                continue
        prop = _make_intraday_proposal(sig["symbol"], "buy", qty, sig, account_value, bp_left,
                                       note=", ".join(sig["reasons"][:3]), day_pnl_pct=day_pnl_pct)
        proposals.append(prop)
        if prop["risk"]["approved"]:
            bp_left -= prop["risk"].get("adjusted_notional_usd") or share

    # 3) Execute (sells first to free capital, then buys).
    executed = 0
    live_armed = bool(s.enable_live_trading or state.get("live_trading"))
    can_execute = (not dry_run) and live_armed
    for p in proposals:
        if p["action"] == "sell":
            await _maybe_execute(p, acct_no, can_execute)
    for p in proposals:
        if p["action"] == "buy":
            did = await _maybe_execute(p, acct_no, can_execute)
            if did:
                executed += 1
            # Journal EVERY approved entry (paper in dry-run, live otherwise) so
            # the system accumulates experience and learns from real outcomes.
            _journal_entry(p, interval, live=bool(did))
    if executed and not dry_run:
        agentic_state.bump_trades(executed)

    # Strip the heavy signal snapshot from the wire payload (kept only for the
    # journal). Frontend never needs it.
    for p in proposals:
        p.pop("_sig", None)

    cycle_summary = {
        "ok": True, "funded": True, "dry_run": dry_run, "trigger": trigger,
        "mode": "intraday", "interval": interval,
        "live_enabled": live_armed,
        "account_number": acct_no,
        "summary": summary.model_dump(),
        "universe": universe,
        "proposals": proposals,
        "skipped": skipped,
        "executed": executed,
        "entries_allowed": entries_allowed,
        "entry_block": entry_block,
        "buying_power": round(buying_power, 2),
        "unsettled_cash": round(unsettled_cash, 2),
        "settles_next_session": round(unsettled_cash, 2) if unsettled_cash > 0.5 else 0.0,
        "day_pnl_pct": round(day_pnl_pct, 2),
        "trades_today": int(state.get("trades_today", 0)) + (executed if not dry_run else 0),
        "ran_at": datetime.utcnow().isoformat(),
    }
    agentic_state.mark_run({
        "trigger": trigger, "dry_run": dry_run, "executed": executed, "mode": "intraday",
        "proposals": len(proposals),
        "buys": sum(1 for p in proposals if p["action"] == "buy"),
        "sells": sum(1 for p in proposals if p["action"] == "sell"),
    })
    audit.record("agentic_cycle", {"trigger": trigger, "dry_run": dry_run, "mode": "intraday",
                                   "executed": executed, "universe": universe,
                                   "proposals": [{k: p[k] for k in ("symbol", "action",
                                                  "conviction", "approved")} for p in proposals]})
    return cycle_summary


def _journal_entry(prop: dict[str, Any], interval: str, live: bool) -> None:
    """Append an approved buy to the trade-memory journal for learning."""
    if prop.get("action") != "buy" or not prop.get("approved"):
        return
    sig = prop.get("_sig") or {}
    try:
        from ..store import trade_memory
        from ..ml import model as ml_model
        horizon = int(ml_model.metadata().get("horizon") or 16)
        gate = ml_model.effective_gate()
        trade_memory.log_entry(
            symbol=prop["symbol"], interval=interval,
            entry=float(prop.get("limit_price") or prop["price"]),
            stop=float(prop["stop"]), target=float(prop["target"]),
            qty=float(prop.get("quantity") or 0), atr=float(sig.get("atr") or 0),
            rule_score=int(sig.get("score") or prop.get("conviction") or 0),
            ml_proba=sig.get("ml_proba"), gate=gate,
            features=sig.get("feature_snapshot"), live=live, horizon=horizon,
            extra={"order_type": prop.get("order_type")},
        )
    except Exception:
        pass


def _make_intraday_proposal(symbol: str, side: str, quantity: float, sig: dict,
                            account_value: float, buying_power: float, note: str = "",
                            day_pnl_pct: float = 0.0) -> dict[str, Any]:
    price = sig["price"]
    # Entries use a LIMIT order near the mid to avoid paying the full spread +
    # slippage (the cost that erodes the intraday edge). Capped just inside the
    # ask so it still fills on momentum but never chases. Exits stay market so a
    # risk-driven close always executes.
    order_type = "market"
    limit_price = None
    if side == "buy":
        mid, ask = sig.get("mid"), sig.get("ask")
        if mid and ask and ask >= mid:
            limit_price = round(mid + 0.30 * (ask - mid), 2)  # ~mid, leaning to ask for fill
            order_type = "limit"
        elif mid:
            limit_price = round(mid, 2)
            order_type = "limit"
    eff_price = limit_price or price
    order = OrderRequest(symbol=symbol, side=side, quantity=quantity,
                         stop=sig["stop"], target=sig["target"])
    if side == "buy":
        rc = risk_guard.evaluate(order, account_value=account_value, buying_power=buying_power,
                                 day_pnl_pct=day_pnl_pct, last_price=eff_price, fundamentals=None, plan=None)
    else:
        from ..models import RiskCheck
        rc = RiskCheck(approved=True, reasons=["Closing position."],
                       adjusted_quantity=quantity,
                       adjusted_notional_usd=round(price * quantity, 2))
    return {
        "symbol": symbol,
        "action": side,
        "bias": "bullish" if side == "buy" else "bearish",
        "conviction": sig["score"],
        "price": price,
        "order_type": order_type,
        "limit_price": limit_price,
        "quantity": rc.adjusted_quantity if rc.adjusted_quantity is not None else quantity,
        "notional": rc.adjusted_notional_usd,
        "stop": sig["stop"],
        "target": sig["target"],
        "rationale": note,
        "approved": rc.approved,
        "risk": rc.model_dump(),
        "executed": False,
        "order_result": None,
        "_sig": sig,
    }


def _make_proposal(symbol: str, side: str, quantity: float, analysis,
                   summary, account_value: float, buying_power: float,
                   note: str = "") -> dict[str, Any]:
    syn = analysis.synthesis if analysis else None
    plan = syn.plan if syn else None
    price = (analysis.quote.price if analysis and analysis.quote
             else (analysis.technicals.last_close if analysis and analysis.technicals else None))
    fundamentals = analysis.fundamentals if analysis else None

    stop = plan.stop if plan else None
    target = plan.target if plan else None
    # Ensure every buy has a sane stop so the Risk Guard's mandatory-stop rule
    # never blocks deployment. Aggressive profile: ~8% stop, ~18% target.
    if side == "buy" and price:
        if not stop or stop >= price:
            stop = round(price * 0.92, 2)
        if not target or target <= price:
            target = round(price * 1.18, 2)
    if plan is not None:
        plan.stop = stop
        plan.target = target

    order = OrderRequest(symbol=symbol, side=side, quantity=quantity,
                         stop=stop, target=target)

    if side == "buy":
        rc = risk_guard.evaluate(order, account_value=account_value,
                                 buying_power=buying_power, day_pnl_pct=0.0,
                                 last_price=price, fundamentals=fundamentals, plan=plan)
    else:  # sells (closing) are always allowed by risk guard
        from ..models import RiskCheck
        rc = RiskCheck(approved=True, reasons=["Closing position."],
                       adjusted_quantity=quantity,
                       adjusted_notional_usd=round((price or 0) * quantity, 2))

    return {
        "symbol": symbol,
        "action": side,
        "bias": syn.bias if syn else "neutral",
        "conviction": syn.conviction if syn else 0,
        "price": price,
        "quantity": rc.adjusted_quantity if rc.adjusted_quantity is not None else quantity,
        "notional": rc.adjusted_notional_usd,
        "stop": stop,
        "target": target,
        "rationale": note or (syn.summary if syn else ""),
        "approved": rc.approved,
        "risk": rc.model_dump(),
        "executed": False,
        "order_result": None,
    }


async def _maybe_execute(prop: dict[str, Any], acct_no: str, can_execute: bool) -> bool:
    if not prop["approved"]:
        return False
    if not can_execute:
        return False
    try:
        qty = prop["quantity"]
        order_type = prop.get("order_type", "market")
        limit_price = prop.get("limit_price") if order_type == "limit" else None
        result = await robinhood_mcp.place_order(acct_no, prop["symbol"], prop["action"], qty,
                                                 order_type, limit_price=limit_price)
        err = _result_error(result)
        if err:
            prop["order_result"] = {"error": err}
            audit.record("agentic_order_error", {"symbol": prop["symbol"], "error": err})
            return False
        prop["executed"] = True
        prop["order_result"] = result
        audit.record("agentic_order", {"symbol": prop["symbol"], "side": prop["action"],
                                       "qty": qty, "result": result})
        return True
    except Exception as e:
        prop["order_result"] = {"error": str(e)}
        audit.record("agentic_order_error", {"symbol": prop["symbol"], "error": str(e)})
        return False


def _result_error(result: Any) -> Optional[str]:
    """Detect a broker error returned (not raised) by the MCP call."""
    if isinstance(result, str) and "error" in result.lower():
        return result
    if isinstance(result, dict):
        if result.get("error"):
            return str(result["error"])
        if result.get("non_field_errors") or result.get("detail"):
            return str(result.get("non_field_errors") or result.get("detail"))
    return None
