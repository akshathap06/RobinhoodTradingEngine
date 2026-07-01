"""FastAPI application — the engine's HTTP surface.

Endpoints:
  GET  /api/health
  GET  /api/config            -> capability flags (llm/live-trading/auth)
  GET  /api/search?q=         -> symbol lookup
  POST /api/analyze           -> full multi-agent analysis (symbol or text)
  POST /api/analyze/screenshot-> analyze from an uploaded image
  GET  /api/portfolio         -> Robinhood account + positions (read)
  POST /api/order/review      -> Risk Guard + broker dry-run (review_equity_order)
  POST /api/order/place       -> gated live order (Risk Guard + flags)
  GET  /api/audit             -> recent audit log
"""
from __future__ import annotations

from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

import asyncio
from datetime import datetime, timezone

from .agents import advisor, autotrader, orchestrator
from .config import get_settings
from .execution import robinhood_mcp
from .models import (
    AdvisorRequest,
    AdvisorResult,
    AnalyzeRequest,
    Fundamentals,
    OrderRequest,
    OrderResult,
    PortfolioSummary,
    RiskCheck,
)
from .risk import risk_guard
from .services import discovery, market_data, portfolio_analytics, vision
from .store import agentic_state, audit

settings = get_settings()
app = FastAPI(title="Robinhood Trading Engine", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin, "http://localhost:5173",
                   "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# --------------------------------------------------------------------------- #
# Meta                                                                         #
# --------------------------------------------------------------------------- #
@app.get("/api/health")
def health():
    return {"status": "ok"}


def _data_source() -> str:
    """The feed the intraday engine actually leads with."""
    if robinhood_mcp.is_authenticated():
        return "robinhood (full tape)"
    if settings.alpaca_api_key:
        return "alpaca:" + settings.alpaca_data_feed
    return "yfinance"


@app.get("/api/config")
def config():
    from .services import llm
    return {
        "llm_enabled": llm.is_enabled(),
        "llm_provider": llm.provider_name(),
        "live_trading_enabled": settings.enable_live_trading,
        "require_manual_approval": settings.require_manual_approval,
        "robinhood_authenticated": robinhood_mcp.is_authenticated(),
        "robinhood_mcp_url": settings.robinhood_mcp_url,
        "data_source": _data_source(),
        "risk": {
            "max_position_usd": settings.risk_max_position_usd,
            "max_position_pct": settings.risk_max_position_pct,
            "max_daily_drawdown_pct": settings.risk_max_daily_drawdown_pct,
            "min_avg_dollar_volume": settings.risk_min_avg_dollar_volume,
            "require_stop": settings.risk_require_stop,
        },
    }


@app.get("/api/search")
def search(q: str):
    return {"results": market_data.search_symbol(q)}


# --------------------------------------------------------------------------- #
# Analysis                                                                     #
# --------------------------------------------------------------------------- #
@app.post("/api/analyze")
def analyze(req: AnalyzeRequest):
    symbol = req.symbol
    if not symbol and req.context:
        guess = vision.extract_from_text(req.context)
        symbol = guess.get("symbol")
    if not symbol:
        raise HTTPException(400, "No ticker provided or detected. Add a symbol or clearer text.")
    result = orchestrator.analyze(symbol, req.timeframe, req.interval, req.deep)
    audit.record("analysis", {"symbol": result.symbol,
                              "bias": result.synthesis.bias if result.synthesis else None,
                              "conviction": result.synthesis.conviction if result.synthesis else None,
                              "llm_used": result.llm_used})
    return result


@app.post("/api/analyze/screenshot")
async def analyze_screenshot(
    file: UploadFile = File(...),
    context: Optional[str] = Form(None),
    timeframe: str = Form("3mo"),
    interval: str = Form("1d"),
):
    raw = await file.read()
    media_type = file.content_type or "image/png"
    extracted = vision.extract_from_image(raw, media_type, context)
    symbol = extracted.get("symbol")
    if not symbol:
        return {
            "symbol": None,
            "extraction": extracted,
            "warnings": ["Could not identify a ticker in the screenshot. "
                         "Type the symbol manually." + (
                             "" if extracted.get("method") == "vision"
                             else " (Add an LLM API key to enable screenshot reading.)")],
        }
    result = orchestrator.analyze(symbol, timeframe, interval, True)
    payload = result.model_dump()
    payload["extraction"] = extracted
    audit.record("analysis_screenshot", {"symbol": symbol, "method": extracted.get("method")})
    return payload


# --------------------------------------------------------------------------- #
# Robinhood account (read)                                                     #
# --------------------------------------------------------------------------- #
async def build_portfolio_summary() -> Optional[PortfolioSummary]:
    """Resolve accounts + compute live P&L. None if not connected/unavailable."""
    if not robinhood_mcp.is_authenticated():
        return None
    resolved = await robinhood_mcp.resolve_accounts()
    primary = resolved.get("primary")
    agentic = resolved.get("agentic")
    if not primary:
        return None
    primary_no = robinhood_mcp._acct_no(primary)
    positions_raw = await robinhood_mcp.get_equity_positions(primary_no)
    primary_port = await robinhood_mcp.get_portfolio(primary_no)
    agentic_port = None
    if agentic and robinhood_mcp._acct_no(agentic) != primary_no:
        try:
            agentic_port = await robinhood_mcp.get_portfolio(robinhood_mcp._acct_no(agentic))
        except Exception:
            agentic_port = None
    return await portfolio_analytics.build_summary(
        positions_raw, primary_port, agentic_port,
        quote_fetcher=robinhood_mcp.get_equity_quotes,
    )


@app.get("/api/portfolio")
async def portfolio():
    if not robinhood_mcp.is_authenticated():
        return {"connected": False,
                "message": "Robinhood not connected. Run `python -m app.execution.login` "
                           "in backend/ to authorize your Agentic account."}
    try:
        summary = await build_portfolio_summary()
        return {"connected": True, "summary": summary.model_dump() if summary else None}
    except Exception as e:
        return {"connected": False, "error": str(e),
                "message": "Failed to reach Robinhood MCP. Re-run the login flow."}


@app.post("/api/advisor", response_model=AdvisorResult)
async def advisor_endpoint(req: AdvisorRequest):
    summary = None
    try:
        summary = await build_portfolio_summary()
    except Exception:
        summary = None
    focus = advisor.extract_focus(req.prompt, req.symbol)
    analysis = None
    if focus:
        try:
            analysis = orchestrator.analyze(focus, req.timeframe, "1d", deep=True)
            if analysis.warnings and not analysis.synthesis:
                analysis = None  # bad ticker guess; treat as general advice
                focus = None
        except Exception:
            analysis = None
    result = advisor.advise(req.prompt, focus, summary, analysis, req.timeframe)
    audit.record("advisor", {"query": result.query, "intent": result.intent,
                             "focus": result.focus_symbol, "ideas": len(result.ideas)})
    return result


@app.post("/api/advisor/screenshot", response_model=AdvisorResult)
async def advisor_screenshot(
    file: UploadFile = File(...),
    prompt: Optional[str] = Form(None),
    timeframe: str = Form("6mo"),
):
    raw = await file.read()
    media_type = file.content_type or "image/png"
    extracted = vision.extract_from_image(raw, media_type, prompt)
    focus = extracted.get("symbol")
    combined_prompt = prompt or extracted.get("context") or ""
    summary = None
    try:
        summary = await build_portfolio_summary()
    except Exception:
        summary = None
    analysis = None
    if focus:
        try:
            analysis = orchestrator.analyze(focus, timeframe, "1d", deep=True)
        except Exception:
            analysis = None
    result = advisor.advise(combined_prompt, focus, summary, analysis, timeframe)
    if extracted.get("error"):
        result.warnings.append(extracted["error"])
    audit.record("advisor_screenshot", {"focus": focus, "method": extracted.get("method")})
    return result


# --------------------------------------------------------------------------- #
# Orders                                                                       #
# --------------------------------------------------------------------------- #
class AccountState(BaseModel):
    account_value: float = 0.0
    buying_power: float = 0.0
    day_pnl_pct: float = 0.0


def _run_risk(order: OrderRequest, acct: AccountState,
              last_price: Optional[float]) -> tuple[RiskCheck, Fundamentals]:
    fundamentals = market_data.get_fundamentals(
        order.symbol, market_data.get_history(order.symbol, period="3mo")
    )
    if last_price is None:
        q = market_data.get_quote(order.symbol)
        last_price = q.price if q else None
    rc = risk_guard.evaluate(
        order,
        account_value=acct.account_value,
        buying_power=acct.buying_power,
        day_pnl_pct=acct.day_pnl_pct,
        last_price=last_price,
        fundamentals=fundamentals,
    )
    return rc, fundamentals


class OrderEnvelope(BaseModel):
    order: OrderRequest
    account: AccountState = AccountState()
    last_price: Optional[float] = None


@app.post("/api/order/review", response_model=OrderResult)
async def order_review(env: OrderEnvelope):
    rc, _ = _run_risk(env.order, env.account, env.last_price)
    audit.record("order_review", {"order": env.order.model_dump(),
                                  "risk_approved": rc.approved, "reasons": rc.reasons})
    if not rc.approved:
        return OrderResult(status="blocked", risk=rc,
                           message="Risk Guard blocked this order.")
    # Broker-side dry run (review_equity_order) if connected
    review = None
    msg = "Risk Guard approved. "
    if robinhood_mcp.is_authenticated():
        try:
            resolved = await robinhood_mcp.resolve_accounts()
            acct_no = robinhood_mcp._acct_no(resolved.get("agentic"))
            if not acct_no:
                msg += "No Agentic account found — fund one in the Robinhood app to trade."
            else:
                qty = rc.adjusted_quantity or env.order.quantity
                review = await robinhood_mcp.review_order(
                    acct_no, env.order.symbol, env.order.side, qty,
                    env.order.order_type, env.order.limit_price)
                msg += "Broker review complete."
        except Exception as e:
            msg += f"Broker review unavailable: {e}"
    else:
        msg += "Connect Robinhood for a broker-side review."
    return OrderResult(status="reviewed", risk=rc, review=review, message=msg)


@app.post("/api/order/place", response_model=OrderResult)
async def order_place(env: OrderEnvelope):
    # 1) Hard config gate
    if not settings.enable_live_trading:
        return OrderResult(status="blocked",
                           message="Live trading disabled. Set ENABLE_LIVE_TRADING=true "
                                   "in .env to allow real orders.")
    if not robinhood_mcp.is_authenticated():
        return OrderResult(status="blocked",
                           message="Robinhood not connected. Run the login flow first.")
    # 2) Risk Guard gate
    rc, _ = _run_risk(env.order, env.account, env.last_price)
    if not rc.approved:
        audit.record("order_place_blocked", {"order": env.order.model_dump(),
                                             "reasons": rc.reasons})
        return OrderResult(status="blocked", risk=rc,
                           message="Risk Guard blocked this order.")
    # 3) Resolve the Agentic account (only place trades there)
    try:
        resolved = await robinhood_mcp.resolve_accounts()
        acct_no = robinhood_mcp._acct_no(resolved.get("agentic"))
    except Exception as e:
        return OrderResult(status="error", risk=rc,
                           message=f"Could not resolve accounts: {e}")
    if not acct_no:
        return OrderResult(status="blocked", risk=rc,
                           message="No Agentic account found. Create and fund a Robinhood "
                                   "Agentic account to enable trading.")
    # 4) Place (using risk-adjusted quantity)
    qty = rc.adjusted_quantity or env.order.quantity
    try:
        placed = await robinhood_mcp.place_order(
            acct_no, env.order.symbol, env.order.side, qty,
            env.order.order_type, env.order.limit_price)
        audit.record("order_placed", {"order": env.order.model_dump(),
                                      "account": acct_no, "quantity": qty, "result": placed})
        return OrderResult(status="placed", risk=rc, order=placed,
                           message="Order placed in Agentic account.")
    except Exception as e:
        audit.record("order_error", {"order": env.order.model_dump(), "error": str(e)})
        return OrderResult(status="error", risk=rc, message=str(e))


@app.get("/api/audit")
def get_audit(limit: int = 100):
    return {"events": audit.tail(limit)}


# --------------------------------------------------------------------------- #
# Agentic autonomous trading                                                   #
# --------------------------------------------------------------------------- #
@app.get("/api/agentic/state")
def agentic_get_state():
    state = agentic_state.get_state()
    state["live_trading_enabled"] = settings.enable_live_trading
    state["connected"] = robinhood_mcp.is_authenticated()
    return state


@app.post("/api/agentic/state")
def agentic_set_state(patch: dict):
    return agentic_state.update_state(patch)


@app.get("/api/agentic/account")
async def agentic_account():
    if not robinhood_mcp.is_authenticated():
        return {"connected": False, "message": "Robinhood not connected."}
    try:
        resolved = await robinhood_mcp.resolve_accounts()
        agentic = resolved.get("agentic")
        if not agentic:
            return {"connected": True, "has_agentic": False,
                    "message": "No Agentic account found. Create one in the Robinhood app."}
        acct_no = robinhood_mcp._acct_no(agentic)
        port = await robinhood_mcp.get_portfolio(acct_no)
        positions_raw = await robinhood_mcp.get_equity_positions(acct_no)
        summary = await portfolio_analytics.build_summary(
            positions_raw, port, None, quote_fetcher=robinhood_mcp.get_equity_quotes)
        orders = None
        try:
            orders = await robinhood_mcp.get_equity_orders(acct_no)
        except Exception:
            orders = None
        return {"connected": True, "has_agentic": True, "account_number": acct_no,
                "funded": bool((summary.total_value or 0) > 0 or (summary.buying_power or 0) > 0),
                "summary": summary.model_dump(), "orders": orders}
    except Exception as e:
        return {"connected": False, "error": str(e)}


@app.post("/api/agentic/run")
async def agentic_run(dry_run: bool = True):
    return await autotrader.run_cycle(dry_run=dry_run, trigger="manual")


# --------------------------------------------------------------------------- #
# ML meta-labeler — status + on-demand retrain                                 #
# --------------------------------------------------------------------------- #
_ML_TRAINING = {"running": False}


@app.get("/api/ml/status")
def ml_status():
    from .ml import model as ml_model
    meta = ml_model.metadata()
    return {
        "available": ml_model.is_available(),
        "training": _ML_TRAINING["running"],
        "data_source": _data_source(),
        "interval": meta.get("interval"),
        "rows": meta.get("rows"),
        "meta_labeled": meta.get("meta_labeled"),
        "setup_rate": meta.get("setup_rate"),
        "base_win_rate": meta.get("base_win_rate"),
        "cv_auc": meta.get("cv_auc"),
        "cv_precision_top": meta.get("cv_precision_top"),
        "cv_lift_top": meta.get("cv_lift_top"),
        "breakeven_win_rate": meta.get("breakeven_win_rate"),
        "gate_precision": meta.get("gate_precision"),
        "gate_expectancy_R": meta.get("gate_expectancy_R"),
        "gate_gross_R": meta.get("gate_gross_R"),
        "avg_cost_R": meta.get("avg_cost_R"),
        "cost_bps": meta.get("cost_bps"),
        "gate_trade_share": meta.get("gate_trade_share"),
        "trained_at": meta.get("trained_at"),
        "symbols": meta.get("symbols"),
        "top_features": meta.get("top_features"),
        "own_trades_folded": meta.get("own_trades_folded"),
        "effective_gate": ml_model.effective_gate(),
    }


@app.get("/api/agentic/journal")
def agentic_journal(limit: int = 40):
    """Trade-memory: the engine's own learning record."""
    from .store import trade_memory
    recent = sorted(trade_memory._read_all(), key=lambda r: r.get("ts_open", ""), reverse=True)[:limit]
    for r in recent:
        r.pop("features", None)  # trim feature blob from the wire
    return {"stats": trade_memory.stats(), "recent": recent}


def _run_training(interval: str, days: int, horizon: int):
    from .ml import train as ml_train, dataset as ml_ds, model as ml_model
    _ML_TRAINING["running"] = True
    try:
        syms = ml_ds.default_universe(interval)
        # Best honest config from the cost-aware sweep: wider target (3.5R) where
        # the model is most predictive, tight 1.3R stop, 16-bar horizon.
        ml_train.train(syms, interval, days, horizon, 3.5, 1.3, cost_bps=12.0)
        ml_model.reload()
        audit.record("ml_trained", {"interval": interval, "days": days})
    except Exception as e:
        audit.record("ml_train_error", {"error": str(e)})
    finally:
        _ML_TRAINING["running"] = False


@app.post("/api/ml/train")
async def ml_train_endpoint(interval: str = "5m", days: int = 40, horizon: int = 16):
    if _ML_TRAINING["running"]:
        return {"started": False, "reason": "already training"}
    loop = asyncio.get_event_loop()
    loop.run_in_executor(None, _run_training, interval, days, horizon)
    return {"started": True, "interval": interval, "days": days,
            "note": "Training in background; check /api/ml/status in ~3-5 min."}


# --------------------------------------------------------------------------- #
# Advisor watchlist — moderate-risk "new buys" sized to your buying power       #
# --------------------------------------------------------------------------- #
_WATCHLIST_CACHE: dict = {"ts": 0.0, "data": None}


@app.get("/api/watchlist")
async def watchlist(force: bool = False):
    import time
    now = time.time()
    if not force and _WATCHLIST_CACHE["data"] and (now - _WATCHLIST_CACHE["ts"] < 600):
        return _WATCHLIST_CACHE["data"]

    # Buying power from the user's MAIN account (the money available to invest).
    buying_power = 0.0
    connected = robinhood_mcp.is_authenticated()
    if connected:
        try:
            resolved = await robinhood_mcp.resolve_accounts()
            primary = resolved.get("primary") or resolved.get("agentic")
            if primary:
                acct = robinhood_mcp._acct_no(primary)
                port = await robinhood_mcp.get_portfolio(acct)
                vals = portfolio_analytics.extract_portfolio_values(port)
                buying_power = vals.get("buying_power") or 0.0
        except Exception:
            pass

    # Moderate-risk profile: quality/liquid movers, higher conviction bar,
    # conservative 10%-of-buying-power sizing.
    RISK_PCT = 10.0
    MIN_CONVICTION = 60
    loop = asyncio.get_event_loop()
    symbols = await loop.run_in_executor(
        None, discovery.discover, 100000.0, 5.0, 20_000_000.0, 8, discovery._MODERATE_SCREENS
    )
    analyses = await loop.run_in_executor(None, autotrader._analyze_many, symbols)

    ideas = []
    for sym, a in analyses.items():
        syn = a.synthesis if a else None
        if not syn or syn.bias != "bullish" or syn.conviction < MIN_CONVICTION:
            continue
        price = a.quote.price if a.quote else (a.technicals.last_close if a.technicals else None)
        if not price:
            continue
        notional = buying_power * (RISK_PCT / 100.0)
        shares = round(notional / price, 4) if notional > 0 else 0.0
        plan = syn.plan
        ideas.append({
            "symbol": sym,
            "price": round(price, 2),
            "bias": syn.bias,
            "conviction": syn.conviction,
            "rec_shares": shares,
            "rec_notional": round(shares * price, 2),
            "stop": plan.stop if plan else None,
            "target": plan.target if plan else None,
            "rationale": (plan.rationale if plan else None) or syn.summary,
            "change_pct": (a.quote.change_pct if a.quote else None),
        })
    ideas.sort(key=lambda x: x["conviction"], reverse=True)

    data = {
        "connected": connected,
        "buying_power": round(buying_power, 2),
        "risk_profile": "moderate",
        "risk_per_trade_pct": RISK_PCT,
        "ideas": ideas,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    _WATCHLIST_CACHE["ts"] = now
    _WATCHLIST_CACHE["data"] = data
    return data


# --- Autopilot scheduler --------------------------------------------------- #
_autopilot_task: Optional[asyncio.Task] = None


_LAST_RETRAIN_DAY: dict = {"day": None}


async def _maybe_nightly_retrain(st: dict):
    """Retrain on fresh rolling data once a day after the close. Because the
    trainer re-fetches recent bars and rebuilds outcome labels from what price
    actually did, the model keeps learning from the latest market behavior."""
    if not st.get("autopilot"):
        return
    now = datetime.now(timezone.utc)
    et_hour = (now.hour - 4) % 24  # rough ET (DST-naive)
    today = now.date().isoformat()
    if et_hour >= 17 and _LAST_RETRAIN_DAY["day"] != today and not _ML_TRAINING["running"]:
        _LAST_RETRAIN_DAY["day"] = today
        interval = st.get("intraday_interval", "5m")
        loop = asyncio.get_event_loop()
        loop.run_in_executor(None, _run_training, interval, 40, 16)
        audit.record("ml_nightly_retrain_started", {"interval": interval})


async def _autopilot_loop():
    while True:
        try:
            st = agentic_state.get_state()
            await _maybe_nightly_retrain(st)
            if st.get("autopilot") and robinhood_mcp.is_authenticated() and autotrader.is_market_open():
                due = True
                last = st.get("last_run")
                if last:
                    try:
                        elapsed = (datetime.now(timezone.utc) - datetime.fromisoformat(last)).total_seconds() / 60
                        due = elapsed >= float(st.get("cadence_minutes", 60))
                    except Exception:
                        due = True
                if due:
                    await autotrader.run_cycle(dry_run=False, trigger="autopilot")
        except Exception as e:  # never let the loop die
            audit.record("autopilot_error", {"error": str(e)})
        await asyncio.sleep(60)


@app.on_event("startup")
async def _start_autopilot():
    global _autopilot_task
    _autopilot_task = asyncio.create_task(_autopilot_loop())


# --------------------------------------------------------------------------- #
# Serve the built frontend (single always-on process at :8000)                 #
# Mounted LAST so all /api/* routes take precedence.                           #
# --------------------------------------------------------------------------- #
from pathlib import Path as _Path  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

_DIST = _Path(__file__).resolve().parents[1].parent / "frontend" / "dist"
if _DIST.exists():
    app.mount("/", StaticFiles(directory=str(_DIST), html=True), name="frontend")
