// Hosted-demo implementation of the `api` object (enabled with VITE_DEMO=1).
// Responses are fixtures recorded from the real FastAPI backend running on
// simulated prices (backend/scripts/build_demo_fixtures.py). Order review runs
// a TypeScript port of the Risk Guard that is parity-tested against Python.
import type {
  AdvisorResult, AgenticAccount, AgenticState, AppConfig, AuditEvent, CycleResult,
  JournalResponse, MlStatus, OrderResult, PortfolioResponse, WatchlistResult,
} from "../api";
import { evaluate } from "./riskGuard";

const base = `${import.meta.env.BASE_URL}demo/`;
const cache = new Map<string, Promise<any>>();
const load = <T,>(name: string): Promise<T> => {
  if (!cache.has(name)) {
    cache.set(name, fetch(`${base}${name}.json`).then((r) => {
      if (!r.ok) throw new Error(`demo fixture ${name} missing`);
      return r.json();
    }));
  }
  return cache.get(name)!;
};
const delay = <T,>(v: T, ms = 450) => new Promise<T>((r) => setTimeout(() => r(v), ms));

interface Manifest { symbols: string[]; timeframes: string[]; prompts: Record<string, string>; as_of: string }
export const DEMO_SYMBOLS = ["NVDA", "PLTR", "MSFT", "AAPL", "AMD", "TSLA"];
const audit: AuditEvent[] = [];
let agentic: AgenticState | null = null;

function findSymbol(text: string | undefined, symbols: string[]): string | undefined {
  if (!text) return undefined;
  const tokens = text.toUpperCase().match(/\$?[A-Z]{2,5}/g) || [];
  return tokens.map((t) => t.replace("$", "")).find((t) => symbols.includes(t));
}

async function advisor(body: { prompt?: string; symbol?: string; timeframe?: string }): Promise<AdvisorResult> {
  const m = await load<Manifest>("manifest");
  const tf = m.timeframes.includes(body.timeframe || "") ? body.timeframe! : "6mo";
  const sym = body.symbol?.toUpperCase().replace("$", "") || findSymbol(body.prompt, m.symbols);
  if (sym) {
    if (!m.symbols.includes(sym)) throw new Error(demoOnlyMessage(m.symbols));
    const r = await load<AdvisorResult>(`advisor_${sym}_${tf}`);
    audit.unshift({ ts: new Date().toISOString(), type: "advisor", payload: { symbol: sym, timeframe: tf } });
    return delay({ ...r, query: body.prompt || sym });
  }
  const key = Object.entries(m.prompts).find(([, p]) => p.toLowerCase() === (body.prompt || "").trim().toLowerCase())?.[0];
  if (key) return delay(await load<AdvisorResult>(`prompt_${key}`));
  throw new Error(demoOnlyMessage(m.symbols));
}

const demoOnlyMessage = (symbols: string[]) =>
  `This hosted demo replays the engine on simulated data for ${symbols.join(", ")}. Try one of those tickers, or run it locally for any symbol.`;

async function review(env: any, place: boolean): Promise<OrderResult> {
  const cfg = await load<AppConfig>("config");
  if (place) {
    // Same gate and message as backend/app/main.py when live trading is off.
    return delay({ status: "blocked", message: "Live trading disabled. Set ENABLE_LIVE_TRADING=true in .env to allow real orders." }, 250);
  }
  const sym = String(env.order.symbol).toUpperCase();
  const analysis = (await load<AdvisorResult>(`advisor_${sym}_3mo`)).analysis;
  const risk = evaluate(env.order, {
    account_value: env.account.account_value,
    buying_power: env.account.buying_power,
    day_pnl_pct: env.account.day_pnl_pct,
    last_price: env.last_price,
    avg_dollar_volume_20d: analysis?.fundamentals?.avg_dollar_volume_20d ?? null,
  }, cfg.risk);
  audit.unshift({ ts: new Date().toISOString(), type: "order_review", payload: { order: env.order, risk_approved: risk.approved, reasons: risk.reasons } });
  if (!risk.approved) return delay({ status: "blocked", risk, message: "Risk Guard blocked this order." }, 250);
  return delay({ status: "reviewed", risk, message: "Risk Guard approved. Demo mode: no broker is connected, so nothing is sent." }, 250);
}

export const demoApi = {
  config: () => load<AppConfig>("config"),
  analyze: async (body: { symbol?: string; context?: string; timeframe?: string }) =>
    (await advisor({ symbol: body.symbol, prompt: body.context, timeframe: body.timeframe })).analysis!,
  analyzeScreenshot: async (): Promise<never> => {
    throw new Error("Screenshot reading uses a vision LLM, which the hosted demo doesn't run. Clone the repo and add an API key to try it.");
  },
  portfolio: () => load<PortfolioResponse>("portfolio"),
  advisor,
  advisorScreenshot: async (): Promise<never> => {
    throw new Error("Screenshot reading uses a vision LLM, which the hosted demo doesn't run. Clone the repo and add an API key to try it.");
  },
  reviewOrder: (env: any) => review(env, false),
  placeOrder: (env: any) => review(env, true),
  audit: async () => ({ events: audit.slice(0, 100) }),  // this visitor's session only
  agenticState: async () => (agentic ??= await load<AgenticState>("agentic_state")),
  updateAgenticState: async (patch: Partial<AgenticState>) => {
    agentic = { ...(agentic ?? (await load<AgenticState>("agentic_state"))), ...patch, live_trading: false };
    return agentic;
  },
  agenticAccount: () => load<AgenticAccount>("agentic_account"),
  watchlist: (_force = false) => load<WatchlistResult>("watchlist"),
  agenticRun: async (_dryRun: boolean): Promise<CycleResult> =>
    delay({ ok: false, reason: "not_connected", message: "Autopilot cycles need a connected Robinhood Agentic account and live intraday data, so they don't run in the hosted demo." }),
  mlStatus: () => load<MlStatus>("ml_status"),
  mlTrain: async () => ({ ok: false, message: "Training needs live intraday bars; run locally." }),
  journal: () => load<JournalResponse>("journal"),
};
