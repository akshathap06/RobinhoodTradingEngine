# Robinhood Trading Engine

[![CI](https://github.com/akshathap06/RobinhoodTradingEngine/actions/workflows/ci.yml/badge.svg)](https://github.com/akshathap06/RobinhoodTradingEngine/actions/workflows/ci.yml)

**Python · FastAPI · LightGBM · multi-agent LLMs (Claude / GPT) · MCP · React + TypeScript**

A local, self-hosted **AI trading desk** for Robinhood with two modes:

1. **Advisor** *(moderate risk)* — paste a ticker, a headline, or a **screenshot** of a
   chart/position and a team of specialist agents (technical, fundamental, news/catalyst,
   macro/politics, sentiment) return a verdict with entry/stop/target, plus a live
   **watchlist of new buy ideas** sized to your buying power.
2. **Agentic Autopilot** *(high risk)* — a fully autonomous **intraday day-trader** that
   scans cheap, volatile names on a 1–5 minute timeframe, selects trades with a machine-learning
   model, sizes them for maximum profit, executes through Robinhood, and **learns from every
   trade** — journaling each entry with its outcome and retraining itself nightly.

Every order — in both modes — passes a hard-coded **deterministic Risk Guard** before it can
reach the broker, and live trading is **OFF by default**.

> ⚠️ **Not financial advice. This can lose money.** You are responsible for every order placed.
> See the [honest performance note](#honest-performance-note) and [disclaimer](#disclaimer).

---

## Architecture

```mermaid
flowchart LR
    UI[React + Vite UI<br/>Advisor / Agentic tabs] -->|REST| API[FastAPI backend]
    API --> DATA[Market data<br/>Robinhood · Alpaca · yfinance · news]
    API --> DESK[Analyst desk<br/>technical · fundamental · news · macro · sentiment agents]
    DESK --> PM[Portfolio manager<br/>verdict + entry / stop / target]
    API --> AUTO[Autopilot<br/>intraday scanner]
    AUTO --> ML[LightGBM meta-labeler<br/>trade selection]
    PM --> RISK{{Deterministic<br/>Risk Guard}}
    ML --> RISK
    RISK -->|approved only| EXEC[Robinhood execution<br/>via MCP]
    EXEC --> MEM[(Trade memory<br/>journal + audit log)]
    MEM -->|nightly retrain| ML
```

No order can reach the broker without passing the Risk Guard, which is plain, unit-tested Python, not an LLM. It sizes or vetoes every trade using buying power, per-position caps, a daily-drawdown circuit breaker, a liquidity floor, and a mandatory stop loss.

---

## Table of contents
- [What you need](#what-you-need)
- [Quickstart](#quickstart) · or the step-by-step [`SETUP.md`](./SETUP.md)
- [Adding your own keys (`.env`)](#adding-your-own-keys-env)
- [Connecting your Robinhood account](#connecting-your-robinhood-account)
- [The two modes](#the-two-modes)
- [Turning on autonomous live trading](#turning-on-autonomous-live-trading)
- [How the learning works](#how-the-learning-works)
- [Always-on + desktop app (optional, macOS)](#always-on--desktop-app-optional-macos)
- [Project layout](#project-layout)
- [Testing](#testing)
- [Honest performance note](#honest-performance-note)
- [Disclaimer](#disclaimer)

---

## What you need

| Requirement | Needed for | Required? |
| --- | --- | --- |
| **Python 3.11+** and **Node 18+** | running the app | ✅ yes |
| A **Robinhood account** | reading your portfolio + trading | ✅ for anything account-related |
| A funded **Robinhood Agentic account** | autonomous execution | only for live autopilot |
| **OpenAI** *or* **Anthropic** API key | agent narratives + screenshot reading | optional |
| **Alpaca** API key (free) | extra intraday market data | optional |

**With zero API keys the app still runs** the full deterministic analysis engine (prices,
fundamentals, technicals incl. FVG/liquidity, free news). Keys only unlock extras.

---

## Quickstart

```bash
git clone <your-repo-url> RobinhoodTradingEngine
cd RobinhoodTradingEngine

# 1) Backend
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 2) Your keys (all optional — see next section)
cp ../.env.example ../.env
#   ...open ../.env and paste in whatever keys you have...

# 3) Run the backend
uvicorn app.main:app --reload --port 8000
```

```bash
# 4) Frontend (in a second terminal)
cd frontend
npm install
npm run dev        # opens http://localhost:5173
```

Open **http://localhost:5173**. That's it for analysis. To read your Robinhood account or
trade, do the one-time [login](#connecting-your-robinhood-account).

> Prefer a copy-paste checklist? See **[`SETUP.md`](./SETUP.md)**.

---

## Adding your own keys (`.env`)

Copy the template and edit it — this file is **gitignored and never committed**:

```bash
cp .env.example .env
```

Then fill in only what you have:

```ini
# --- LLM (optional): unlocks agent reasoning + screenshot vision ---
LLM_PROVIDER=auto            # auto | anthropic | openai | none
OPENAI_API_KEY=sk-...        # from https://platform.openai.com
ANTHROPIC_API_KEY=           # from https://console.anthropic.com (either one works)

# --- Alpaca market DATA (optional): extra intraday bars/quotes ---
ALPACA_API_KEY=              # free at https://alpaca.markets  (data only; NOT used to trade)
ALPACA_SECRET_KEY=
ALPACA_DATA_FEED=iex         # "iex" = free; "sip" = paid

# --- Robinhood execution ---
ROBINHOOD_MCP_URL=https://agent.robinhood.com/mcp/trading
ENABLE_LIVE_TRADING=false    # master safety switch — leave false to start
REQUIRE_MANUAL_APPROVAL=true # require a click before each Advisor-mode order
```

There is **nothing to hardcode** — every secret lives in `.env`. To share this project you
just send the repo; the recipient runs `cp .env.example .env` and pastes in *their* keys.

---

## Connecting your Robinhood account

The engine talks to Robinhood's official **Agentic Trading MCP**. Reads work across your
accounts; **orders only ever hit the separate, pre-funded Agentic account.**

1. In the **Robinhood app**, set up an **Agentic Trading account** and fund it (even $20 works).
2. Authorize this app once — it opens your browser for Robinhood's OAuth approval:
   ```bash
   cd backend && source .venv/bin/activate
   python -m app.execution.login
   ```
   Tokens are cached under `backend/data/` (also gitignored) and reused automatically.
3. Restart the backend. The header pill should flip to **“Robinhood connected.”**

Until you do this, the app stays in analysis-only mode.

---

## The two modes

### Advisor (moderate risk)
- Paste a **ticker**, free-text question, or a **screenshot** (⌘V) — vision extracts the ticker.
- Multi-agent desk: **Technical** (RSI/MACD/EMAs/Bollinger + **ICT: fair value gaps, liquidity,
  order blocks**), **Fundamental**, **News/Catalyst**, **Macro/Politics**, **Sentiment**.
- A **Portfolio-Manager** synthesizes bias, conviction, a 12-month target, and a trade plan.
- A live **watchlist of new buy ideas** sized to your buying power.
- Orders are **manual + risk-gated**: stage → Risk Guard + broker review → place.

### Agentic Autopilot (high risk)
A hands-off intraday day-trader for the Agentic account:
- **Auto-discovers** cheap, volatile, liquid names (defaults to **under $5**, hard ceiling $10) —
  or add your own tickers (e.g. `SMFA`).
- **Fast signal engine** on 1–5 min bars: VWAP, EMAs, RSI, ATR, opening-range breakout, and
  **ICT structure** (FVGs, liquidity sweeps).
- **ML meta-labeler** (LightGBM) picks only the setups with a real edge, and an **adaptive gate**
  tightens as it learns from its own results.
- **Deterministic risk + circuit breakers**: per-position caps, daily-loss halt, max trades/day,
  no-trade windows (open/lunch/close), earnings & halt guards, mandatory stops.
- **Settlement-aware** (cash accounts): won't dump healthy positions into a T+1 hold; deploys
  cash the moment it settles.
- **Conviction-weighted sizing**: concentrates on the single best setup when it clearly leads.
- The whole UI **auto-refreshes every 15s** seamlessly (no flicker).

---

## Turning on autonomous live trading

Live trading is disabled in multiple layers on purpose. To arm it:

1. Complete the [Robinhood login](#connecting-your-robinhood-account) and fund the Agentic account.
2. In the UI, open **Agentic Autopilot** and flip the **master switch** on (it asks you to confirm).
   This arms both the scheduler and live execution.
3. The engine now scans every few minutes during market hours, and each order still passes the
   Risk Guard.

To disarm, flip the switch off. You can also force `ENABLE_LIVE_TRADING=false` in `.env` as a
hard kill-switch regardless of the UI.

> **Cash account note:** without Robinhood Gold, sale proceeds settle **T+1** — they aren't
> spendable same-day. The engine handles this (it holds instead of churning into the hold and
> redeploys once cash settles), but same-day recycling of capital requires Gold’s instant settlement.

---

## How the learning works

Every entry the engine takes (paper in dry-run, or live) is written to an append-only
**trade journal** (`backend/data/trade_journal.jsonl`) with the full feature snapshot the model
saw. Each cycle it **reconciles** open trades against fresh market data (target hit / stop hit /
timeout) and records the realized R. That feedback drives three loops:

1. **Nightly retrain** folds resolved trades back into training (weighted 4×) so the live model
   learns from its actual results.
2. **Adaptive gate** raises the probability bar if its own win-rate slips below breakeven.
3. **Playbook stats** (per-symbol / hour / setup) surface in the **Trade Memory** card.

Because it works in dry-run too, it accumulates experience **before** a cent is risked.

---

## Always-on + desktop app (optional, macOS)

- **Always-on service:** a `launchd` agent can keep the backend running (with `caffeinate` so the
  Mac doesn’t sleep). See `desktop/` and `publish.sh`.
- **Native desktop app:** a thin Swift/WKWebView wrapper in `desktop/` opens the app in its own
  window. Rebuild the frontend and restart the service with `./publish.sh`.

These are conveniences for the author’s Mac; the app runs fine as plain `uvicorn` + `npm run dev`
on any OS.

---

## Project layout

```
backend/
  app/
    config.py            # env-driven settings (reads .env)
    main.py              # FastAPI endpoints (+ serves the built frontend)
    services/            # market data (Robinhood/Alpaca/yfinance), intraday engine, news, vision
    agents/              # analyst desk, portfolio manager, autotrader (autopilot)
    ml/                  # features, labeling, dataset, train, model (LightGBM meta-labeler)
    risk/risk_guard.py   # deterministic veto layer
    execution/           # robinhood_mcp (OAuth client) + `python -m app.execution.login`
    store/               # audit log, agentic state, trade_memory (learning journal)
  requirements.txt
frontend/
  src/                   # React + Vite + Tailwind UI (Advisor + Agentic tabs)
.env.example             # copy to .env and add your keys
SETUP.md                 # step-by-step onboarding
```

---

## Testing

```bash
cd backend
python -m pytest -q tests
```

The Risk Guard has offline unit tests covering every veto and sizing rule. They need no API keys or network, and CI runs them on every push alongside a frontend type-check and build.

---

## Honest performance note

This is a research tool, not a money printer. On the current small-cap universe, backtests show
the intraday edge is **roughly break-even to slightly negative after realistic spread + slippage
costs**. That’s exactly why live trading ships **off**, the model only takes its highest-conviction
setups, and the whole system is built to **learn and improve from real outcomes over time**. Treat
early live trading as paying tuition, keep the Agentic account funded with only what you can lose,
and watch the Trade Memory card before trusting it with more.

---

## Disclaimer

This software is for research and educational purposes only and is **not financial advice**.
Markets are risky; automated trading is riskier. Past performance does not indicate future
results. The authors accept no liability for any losses. Use the Agentic account’s funding limit
as your real risk cap, keep live trading off until you trust the system, and never deploy capital
you can’t afford to lose.
