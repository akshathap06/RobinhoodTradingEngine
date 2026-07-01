# Setup — get it running with *your* accounts

A copy-paste checklist to run this on your own machine with your own keys. Full details are in
[`README.md`](./README.md). Should take ~10 minutes.

---

## 0. Prerequisites

- **Python 3.11+** → `python3 --version`
- **Node.js 18+** and npm → `node --version`
- A **Robinhood account** (and, for autonomous trading, a funded **Agentic** account)
- *(Optional)* an **OpenAI** or **Anthropic** API key, and/or a free **Alpaca** key

---

## 1. Get the code

```bash
git clone <REPO_URL> RobinhoodTradingEngine
cd RobinhoodTradingEngine
```

---

## 2. Install the backend

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cd ..
```

---

## 3. Add your keys

```bash
cp .env.example .env
```

Open `.env` in any editor and paste in **only what you have** (everything is optional except the
Robinhood URL, which is prefilled):

```ini
LLM_PROVIDER=auto
OPENAI_API_KEY=sk-...        # optional (or use ANTHROPIC_API_KEY instead)
ANTHROPIC_API_KEY=

ALPACA_API_KEY=              # optional, data only
ALPACA_SECRET_KEY=

ROBINHOOD_MCP_URL=https://agent.robinhood.com/mcp/trading
ENABLE_LIVE_TRADING=false    # leave OFF until you've watched it run
```

> 🔒 `.env` is gitignored — your keys never get committed or shared.

Where to get keys:
- **OpenAI:** https://platform.openai.com/api-keys
- **Anthropic:** https://console.anthropic.com/
- **Alpaca (free):** https://alpaca.markets/ → generate API keys (paper is fine; it's data only)

---

## 4. Run it

**Terminal 1 — backend:**
```bash
cd backend && source .venv/bin/activate
uvicorn app.main:app --reload --port 8000
```

**Terminal 2 — frontend:**
```bash
cd frontend
npm install
npm run dev
```

Open **http://localhost:5173**. Analysis works immediately.

---

## 5. Connect your Robinhood account (for portfolio + trading)

```bash
cd backend && source .venv/bin/activate
python -m app.execution.login
```

This opens your browser for Robinhood's one-time OAuth approval. Tokens are cached locally under
`backend/data/`. Restart the backend afterward — the header should say **“Robinhood connected.”**

---

## 6. (Optional) Turn on autonomous trading

1. Fund your **Agentic** account in the Robinhood app.
2. In the UI → **Agentic Autopilot** tab → flip the **master switch** on (confirm the prompt).
3. It now trades on its own during market hours, with the Risk Guard on every order.

To stop it: flip the switch off (or set `ENABLE_LIVE_TRADING=false` in `.env` and restart).

---

## Troubleshooting

| Problem | Fix |
| --- | --- |
| `ModuleNotFoundError` | Make sure the venv is active and `pip install -r requirements.txt` finished. |
| Header shows “Robinhood not connected” | Re-run `python -m app.execution.login`, then restart the backend. |
| “LLM off (deterministic)” | Add `OPENAI_API_KEY` or `ANTHROPIC_API_KEY` to `.env` and restart. Analysis still works without it. |
| Frontend can't reach API | Confirm the backend is running on port 8000. |
| It's not placing trades | Live trading must be armed (step 6) **and** the account funded; cash-account proceeds settle T+1. |

---

**Read [`README.md`](./README.md) for how it works, and the risk disclaimer. This can lose money —
start with live trading OFF.**
