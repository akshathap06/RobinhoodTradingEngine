"""Persistent autopilot settings + run state for the Agentic account.

Stored as JSON under backend/data/agentic_state.json so settings survive
restarts. This is the user's autonomy configuration — the engine reads it
every cycle.
"""
from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..config import REPO_ROOT

_FILE = REPO_ROOT / "backend" / "data" / "agentic_state.json"
_LOCK = threading.Lock()

DEFAULT_STATE: dict[str, Any] = {
    "autopilot": False,            # run cycles automatically on a schedule
    "live_trading": False,         # runtime kill-switch: place REAL orders (no .env edit needed)
    "mode": "intraday",            # "intraday" (1-5m day trading) or "swing" (daily)
    "intraday_interval": "5m",     # bar size for the day-trading engine (1m/2m/5m)
    "intraday_buy_score": 65,      # min intraday signal score (0-100) to open a trade
    "auto_discover": True,         # find cheap/liquid/bullish movers automatically (no tickers needed)
    "max_share_price": 0,          # affordability cap; 0 = auto (= current account value)
    "universe": [],                # optional extra tickers to always scan
    "include_watchlist": False,    # add the user's RH watchlist symbols
    "max_positions": 5,            # max concurrent agentic positions
    "risk_per_trade_pct": 15.0,    # % of agentic account value per new position
    "min_conviction": 60,          # only act on ideas at/above this conviction
    "cadence_minutes": 5,          # autopilot cycle interval (intraday: 1-5 min)
    "trade_on_bearish_exits": True,  # close agentic positions that turn bearish
    # --- Risk circuit breakers (protect a small account) ---------------------
    "max_daily_loss_pct": 12.0,    # halt NEW buys for the day if equity drops this % from day open
    "max_trades_per_day": 20,      # cap entries per day (avoids overtrading/churn)
    "no_trade_open_minutes": 5,    # skip the first N min after the open (whippy)
    "avoid_lunch": True,           # no NEW entries during the 12:00-13:30 ET lunch chop
    "no_trade_close_minutes": 10,  # no NEW entries in the last N min (avoid EOD risk)
    # --- Runtime daily tracking (managed by the engine) ----------------------
    "day": None,                   # ET date string the counters below belong to
    "day_start_equity": None,      # agentic equity at first cycle of the day
    "trades_today": 0,             # entries placed today
    "halted_today": False,         # tripped a breaker -> no more new buys today
    "halt_reason": None,
    "last_run": None,
    "last_summary": None,
}


def _read() -> dict[str, Any]:
    if _FILE.exists():
        try:
            data = json.loads(_FILE.read_text())
            return {**DEFAULT_STATE, **data}
        except Exception:
            pass
    return dict(DEFAULT_STATE)


def get_state() -> dict[str, Any]:
    with _LOCK:
        return _read()


def update_state(patch: dict[str, Any]) -> dict[str, Any]:
    with _LOCK:
        state = _read()
        # only allow known keys
        for k, v in patch.items():
            if k in DEFAULT_STATE:
                state[k] = v
        _FILE.parent.mkdir(parents=True, exist_ok=True)
        _FILE.write_text(json.dumps(state, indent=2, default=str))
        return state


def mark_run(summary: dict[str, Any]) -> None:
    update_state({
        "last_run": datetime.now(timezone.utc).isoformat(),
        "last_summary": summary,
    })


def roll_day(today_et: str, equity: float | None) -> dict[str, Any]:
    """Reset the daily counters when a new ET trading day begins."""
    with _LOCK:
        state = _read()
        if state.get("day") != today_et:
            state.update({
                "day": today_et,
                "day_start_equity": equity,
                "trades_today": 0,
                "halted_today": False,
                "halt_reason": None,
            })
            _FILE.parent.mkdir(parents=True, exist_ok=True)
            _FILE.write_text(json.dumps(state, indent=2, default=str))
        elif state.get("day_start_equity") in (None, 0) and equity:
            state["day_start_equity"] = equity
            _FILE.write_text(json.dumps(state, indent=2, default=str))
        return state


def bump_trades(n: int = 1) -> None:
    with _LOCK:
        state = _read()
        state["trades_today"] = int(state.get("trades_today", 0)) + n
        _FILE.write_text(json.dumps(state, indent=2, default=str))


def set_halt(reason: str) -> None:
    with _LOCK:
        state = _read()
        state["halted_today"] = True
        state["halt_reason"] = reason
        _FILE.write_text(json.dumps(state, indent=2, default=str))
