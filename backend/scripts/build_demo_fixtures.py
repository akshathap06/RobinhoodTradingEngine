"""Build the static fixtures behind the hosted demo (frontend/public/demo/).

Runs the REAL FastAPI app (agents, indicators, portfolio manager, risk guard)
in-process with every network dependency replaced:
  * yfinance  -> seeded random-walk OHLCV (simulated prices, not real quotes)
  * web/news  -> no results
  * LLM       -> disabled, so the deterministic agent path is used
  * broker    -> not connected
Each response is saved as JSON for the frontend's demo mode (VITE_DEMO=1).

usage (from backend/):  python scripts/build_demo_fixtures.py
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve()
BACKEND = HERE.parents[1]
OUT = BACKEND.parent / "frontend" / "public" / "demo"
sys.path.insert(0, str(BACKEND))

# No LLM keys, no live trading, regardless of any local .env.
for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "ALPACA_API_KEY", "ALPACA_SECRET_KEY"):
    os.environ[k] = ""
os.environ["LLM_PROVIDER"] = "none"
os.environ["ENABLE_LIVE_TRADING"] = "false"

SYMBOLS = {
    # symbol: (name, sector, last simulated close, recent regime, daily vol, seed)
    "NVDA": ("NVIDIA Corporation", "Technology", 182.0, "bull", 0.026, 12),
    "PLTR": ("Palantir Technologies Inc.", "Technology", 74.0, "bull", 0.032, 16),
    "MSFT": ("Microsoft Corporation", "Technology", 446.0, "bull", 0.013, 15),
    "AAPL": ("Apple Inc.", "Technology", 231.0, "chop", 0.015, 11),
    "AMD": ("Advanced Micro Devices, Inc.", "Technology", 138.0, "chop", 0.024, 14),
    "TSLA": ("Tesla, Inc.", "Consumer Cyclical", 241.0, "bear", 0.032, 13),
}
TIMEFRAMES = ["1mo", "3mo", "6mo", "1y", "2y"]
END = pd.Timestamp("2026-12-04 16:00", tz="America/New_York")
PERIOD_DAYS = {"1d": 1, "5d": 5, "1mo": 22, "3mo": 64, "6mo": 127, "1y": 252, "2y": 504, "5y": 1260,
               "60d": 60, "40d": 40, "10d": 10}


def _daily_path(sym: str, n: int) -> pd.DataFrame:
    _, _, last, regime, vol, seed = SYMBOLS.get(sym, (sym, None, 50.0, "chop", 0.02, 7))
    rng = np.random.default_rng(seed)
    total = 760  # fixed full history so every timeframe is a window of the same path
    rets = rng.normal(0.0002, vol, total)
    # regime over the last ~4 months so trends and MA crosses actually appear
    tilt = {"bull": 0.22, "bear": -0.22, "chop": 0.0}[regime] * vol
    rets[total - 85:] += tilt
    rets[total - 220: total - 150] -= tilt * 0.6  # earlier counter-move
    path = np.exp(np.cumsum(rets))
    close = last * path / path[-1]  # anchor the final close
    openp = close * np.exp(rng.normal(0, vol * 0.3, total))
    high = np.maximum(openp, close) * np.exp(np.abs(rng.normal(0, vol * 0.5, total)))
    low = np.minimum(openp, close) * np.exp(-np.abs(rng.normal(0, vol * 0.5, total)))
    volume = rng.lognormal(17.2, 0.35, total)
    idx = pd.bdate_range(end=END.normalize().tz_localize(None), periods=total).tz_localize("America/New_York")
    df = pd.DataFrame({"Open": openp, "High": high, "Low": low, "Close": close, "Volume": volume}, index=idx)
    return df.tail(n)


class FakeTicker:
    def __init__(self, symbol: str):
        self.symbol = symbol.upper()

    def history(self, period: str = "3mo", interval: str = "1d", **_):
        if interval not in ("1d", "1wk"):
            return pd.DataFrame()  # intraday not simulated in the demo
        return _daily_path(self.symbol, PERIOD_DAYS.get(period, 64))

    @property
    def info(self):
        name, sector = SYMBOLS.get(self.symbol, (self.symbol, None, 0, 0, 0, 0))[:2]
        return {"shortName": name, "sector": sector}

    @property
    def fast_info(self):
        return type("FI", (), {"market_state": "CLOSED"})()

    calendar = {}
    news = []


def patch_network():
    import yfinance as yf

    yf.Ticker = FakeTicker
    from app.services import web_search, discovery

    web_search.search_text = lambda *a, **k: []
    web_search.search_news = lambda *a, **k: []
    discovery.discover = lambda *a, **k: list(SYMBOLS)


def main() -> None:
    patch_network()
    from fastapi.testclient import TestClient

    from app import main as app_main

    app_main.app.router.on_startup.clear()  # don't start the autopilot loop
    client = TestClient(app_main.app)
    OUT.mkdir(parents=True, exist_ok=True)

    def save(name: str, data) -> None:
        (OUT / f"{name}.json").write_text(json.dumps(data, separators=(",", ":")))

    def get(path: str):
        r = client.get(path)
        r.raise_for_status()
        return r.json()

    def post(path: str, body=None):
        r = client.post(path, json=body)
        r.raise_for_status()
        return r.json()

    cfg = get("/api/config")
    save("config", cfg)
    save("agentic_state", get("/api/agentic/state"))
    save("agentic_account", get("/api/agentic/account"))
    save("ml_status", get("/api/ml/status"))
    save("journal", get("/api/agentic/journal"))
    save("portfolio", get("/api/portfolio"))
    save("watchlist", get("/api/watchlist?force=true"))

    for sym in SYMBOLS:
        for tf in TIMEFRAMES:
            save(f"advisor_{sym}_{tf}", post("/api/advisor", {"symbol": sym, "timeframe": tf}))
        print("built", sym)

    prompts = {
        "portfolio": "How is my portfolio doing?",
        "buy": "What should I buy this week?",
        "risks": "Any risks coming up in my holdings?",
    }
    for key, text in prompts.items():
        save(f"prompt_{key}", post("/api/advisor", {"prompt": text, "timeframe": "6mo"}))

    build_risk_parity_cases(cfg["risk"])
    manifest = {"symbols": list(SYMBOLS), "timeframes": TIMEFRAMES, "prompts": prompts,
                "as_of": str(END.date()), "note": "Simulated prices. Generated by backend/scripts/build_demo_fixtures.py"}
    save("manifest", manifest)
    print(f"wrote {len(list(OUT.glob('*.json')))} fixtures to {OUT}")


def build_risk_parity_cases(limits: dict, n: int = 600) -> None:
    """Random orders scored by the real Python Risk Guard. The demo's TypeScript
    port must reproduce every result (frontend/src/demo/riskGuard.parity.test.ts)."""
    from types import SimpleNamespace

    from app.models import Fundamentals, OrderRequest
    from app.risk import risk_guard

    settings = SimpleNamespace(
        risk_max_position_usd=limits["max_position_usd"],
        risk_max_position_pct=limits["max_position_pct"],
        risk_max_daily_drawdown_pct=limits["max_daily_drawdown_pct"],
        risk_min_avg_dollar_volume=limits["min_avg_dollar_volume"],
        risk_require_stop=limits["require_stop"],
    )
    risk_guard.get_settings = lambda: settings
    rng = np.random.default_rng(2026)
    cases = []
    for _ in range(n):
        price = round(float(rng.choice([rng.uniform(1, 20), rng.uniform(20, 600)])), 2)
        side = "buy" if rng.random() < 0.85 else "sell"
        qty = round(float(rng.choice([rng.integers(1, 40), rng.uniform(0.001, 30), 0.0000001])), 6)
        limit = price if rng.random() < 0.4 else None
        stop = None if rng.random() < 0.1 else round(price * float(rng.uniform(0.85, 1.05)), 2)
        target = None if rng.random() < 0.2 else round(price * float(rng.uniform(0.98, 1.4)), 2)
        acct = float(rng.choice([0.0, rng.uniform(500, 50_000)]))
        bp = float(rng.uniform(0, acct * 1.2 + 100))
        day = round(float(rng.uniform(-8, 3)), 2)
        adv = None if rng.random() < 0.2 else float(rng.choice([rng.uniform(1e5, 2e6), rng.uniform(2e6, 5e9)]))
        order = OrderRequest(symbol="TEST", side=side, quantity=qty, order_type="limit" if limit else "market",
                             limit_price=limit, stop=stop, target=target)
        rc = risk_guard.evaluate(order, account_value=acct, buying_power=bp, day_pnl_pct=day,
                                 last_price=price, fundamentals=Fundamentals(symbol="TEST", avg_dollar_volume_20d=adv))
        cases.append({
            "order": {"side": side, "quantity": qty, "limit_price": limit, "stop": stop, "target": target},
            "inputs": {"account_value": acct, "buying_power": bp, "day_pnl_pct": day, "last_price": price,
                       "avg_dollar_volume_20d": adv},
            "expected": rc.model_dump(),
        })
    out = BACKEND.parent / "frontend" / "src" / "demo" / "risk_parity_cases.json"
    out.write_text(json.dumps({"settings": limits, "cases": cases}))
    approved = sum(c["expected"]["approved"] for c in cases)
    print(f"wrote {n} risk parity cases ({approved} approved) to {out}")


if __name__ == "__main__":
    main()
