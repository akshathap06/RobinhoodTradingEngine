import { demoApi } from "./demo/demoApi";
export type Bias = "bullish" | "bearish" | "neutral";

export interface Candle {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface Quote {
  symbol: string;
  price: number;
  change: number;
  change_pct: number;
  currency: string;
  market_state: string;
}

export interface Fundamentals {
  symbol: string;
  name?: string;
  sector?: string;
  industry?: string;
  market_cap?: number;
  pe?: number;
  forward_pe?: number;
  peg?: number;
  price_to_book?: number;
  profit_margin?: number;
  revenue_growth?: number;
  earnings_growth?: number;
  debt_to_equity?: number;
  beta?: number;
  dividend_yield?: number;
  target_mean_price?: number;
  recommendation?: string;
  next_earnings_date?: string;
  avg_dollar_volume_20d?: number;
}

export interface FairValueGap {
  direction: "bullish" | "bearish";
  top: number;
  bottom: number;
  time: number;
  filled: boolean;
  displacement: boolean;
}
export interface LiquidityLevel {
  kind: "buy_side" | "sell_side";
  price: number;
  time: number;
  swept: boolean;
}
export interface OrderBlock {
  direction: "bullish" | "bearish";
  top: number;
  bottom: number;
  time: number;
}

export interface TechnicalSnapshot {
  symbol: string;
  timeframe: string;
  last_close: number;
  rsi?: number;
  macd?: number;
  macd_signal?: number;
  macd_hist?: number;
  ema_20?: number;
  ema_50?: number;
  ema_200?: number;
  bb_upper?: number;
  bb_lower?: number;
  bb_squeeze: boolean;
  atr?: number;
  trend: Bias;
  golden_cross: boolean;
  death_cross: boolean;
  support: number[];
  resistance: number[];
  fair_value_gaps: FairValueGap[];
  liquidity: LiquidityLevel[];
  order_blocks: OrderBlock[];
  notes: string[];
}

export interface NewsItem {
  title: string;
  source?: string;
  url?: string;
  published?: string;
  summary?: string;
  category?: string;
}

export interface AgentVerdict {
  agent: string;
  bias: Bias;
  confidence: number;
  summary: string;
  key_points: string[];
  risks: string[];
  evidence: string[];
}

export interface TradePlan {
  action: "buy" | "sell" | "hold";
  entry?: number;
  stop?: number;
  target?: number;
  quantity?: number;
  notional_usd?: number;
  rationale: string;
}

export interface Synthesis {
  symbol: string;
  bias: Bias;
  conviction: number;
  price_target_12m?: number;
  fair_value?: number;
  summary: string;
  plan: TradePlan;
}

export interface AnalysisResult {
  symbol: string;
  generated_at: string;
  quote?: Quote;
  fundamentals?: Fundamentals;
  technicals?: TechnicalSnapshot;
  candles: Candle[];
  news: NewsItem[];
  agents: AgentVerdict[];
  synthesis?: Synthesis;
  llm_used: boolean;
  warnings: string[];
  extraction?: { symbol?: string; context?: string; method?: string; error?: string };
}

export interface AppConfig {
  llm_enabled: boolean;
  llm_provider: string;
  live_trading_enabled: boolean;
  require_manual_approval: boolean;
  robinhood_authenticated: boolean;
  robinhood_mcp_url: string;
  risk: {
    max_position_usd: number;
    max_position_pct: number;
    max_daily_drawdown_pct: number;
    min_avg_dollar_volume: number;
    require_stop: boolean;
  };
}

export interface RiskCheck {
  approved: boolean;
  reasons: string[];
  adjusted_quantity?: number;
  adjusted_notional_usd?: number;
}

export interface OrderResult {
  status: "reviewed" | "placed" | "rejected" | "error" | "blocked";
  review?: any;
  order?: any;
  risk?: RiskCheck;
  message: string;
}

export interface AuditEvent {
  ts: string;
  type: string;
  payload: Record<string, any>;
}

export interface AgenticState {
  autopilot: boolean;
  live_trading: boolean;
  mode: "intraday" | "swing";
  intraday_interval: string;
  intraday_buy_score: number;
  auto_discover: boolean;
  max_share_price: number;
  universe: string[];
  include_watchlist: boolean;
  max_positions: number;
  risk_per_trade_pct: number;
  min_conviction: number;
  cadence_minutes: number;
  trade_on_bearish_exits: boolean;
  last_run?: string | null;
  last_summary?: any;
  live_trading_enabled: boolean;
  connected: boolean;
}

export interface AgenticAccount {
  connected: boolean;
  has_agentic?: boolean;
  funded?: boolean;
  account_number?: string;
  summary?: PortfolioSummary;
  orders?: any;
  message?: string;
  error?: string;
}

export interface CycleProposal {
  symbol: string;
  action: "buy" | "sell" | "hold";
  bias: Bias;
  conviction: number;
  price?: number;
  quantity?: number;
  notional?: number;
  stop?: number;
  target?: number;
  rationale: string;
  approved: boolean;
  risk: { approved: boolean; reasons: string[]; adjusted_quantity?: number; adjusted_notional_usd?: number };
  executed: boolean;
  order_result?: any;
}

export interface WatchlistIdea {
  symbol: string;
  price: number;
  bias: Bias;
  conviction: number;
  rec_shares: number;
  rec_notional: number;
  stop?: number;
  target?: number;
  rationale?: string;
  change_pct?: number;
}

export interface WatchlistResult {
  connected: boolean;
  buying_power: number;
  risk_profile: string;
  risk_per_trade_pct: number;
  ideas: WatchlistIdea[];
  generated_at: string;
}

export interface CycleResult {
  ok: boolean;
  funded?: boolean;
  dry_run?: boolean;
  live_enabled?: boolean;
  reason?: string;
  message?: string;
  summary?: PortfolioSummary;
  universe?: string[];
  proposals?: CycleProposal[];
  executed?: number;
  entries_allowed?: boolean;
  entry_block?: string | null;
  buying_power?: number;
  unsettled_cash?: number;
  settles_next_session?: number;
  ran_at?: string;
}

export interface PositionPnL {
  symbol: string;
  quantity: number;
  avg_cost: number;
  last_price?: number;
  market_value?: number;
  cost_basis: number;
  unrealized_pl?: number;
  unrealized_pl_pct?: number;
  day_change_pct?: number;
  weight_pct?: number;
}
export interface PortfolioSummary {
  total_value?: number;
  cash?: number;
  buying_power?: number;
  total_cost_basis: number;
  total_market_value: number;
  total_unrealized_pl: number;
  total_unrealized_pl_pct?: number;
  positions: PositionPnL[];
  agentic_value?: number;
  agentic_funded: boolean;
}
export interface PortfolioResponse {
  connected: boolean;
  message?: string;
  error?: string;
  summary?: PortfolioSummary | null;
}

export interface Idea {
  symbol: string;
  action: "buy" | "sell" | "hold";
  thesis: string;
  confidence: number;
  held: boolean;
}
export interface UpcomingEvent {
  symbol?: string | null;
  label: string;
  date?: string | null;
  note?: string | null;
}
export interface Consideration {
  text: string;
  severity: "info" | "watch" | "risk";
}
export interface AdvisorResult {
  query: string;
  intent: string;
  answer: string;
  focus_symbol?: string | null;
  ideas: Idea[];
  upcoming: UpcomingEvent[];
  considerations: Consideration[];
  portfolio?: PortfolioSummary | null;
  analysis?: AnalysisResult | null;
  llm_used: boolean;
  warnings: string[];
}

const BASE = "/api";

async function jpost<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || res.statusText);
  return res.json();
}

const realApi = {
  config: () => fetch(`${BASE}/config`).then((r) => r.json() as Promise<AppConfig>),
  analyze: (body: { symbol?: string; context?: string; timeframe?: string; interval?: string; deep?: boolean }) =>
    jpost<AnalysisResult>("/analyze", body),
  analyzeScreenshot: async (file: File, context: string, timeframe: string) => {
    const fd = new FormData();
    fd.append("file", file);
    if (context) fd.append("context", context);
    fd.append("timeframe", timeframe);
    const res = await fetch(`${BASE}/analyze/screenshot`, { method: "POST", body: fd });
    if (!res.ok) throw new Error(res.statusText);
    return res.json() as Promise<AnalysisResult>;
  },
  portfolio: () => fetch(`${BASE}/portfolio`).then((r) => r.json() as Promise<PortfolioResponse>),
  advisor: (body: { prompt?: string; symbol?: string; timeframe?: string }) =>
    jpost<AdvisorResult>("/advisor", body),
  advisorScreenshot: async (file: File, prompt: string, timeframe: string) => {
    const fd = new FormData();
    fd.append("file", file);
    if (prompt) fd.append("prompt", prompt);
    fd.append("timeframe", timeframe);
    const res = await fetch(`${BASE}/advisor/screenshot`, { method: "POST", body: fd });
    if (!res.ok) throw new Error(res.statusText);
    return res.json() as Promise<AdvisorResult>;
  },
  reviewOrder: (env: any) => jpost<OrderResult>("/order/review", env),
  placeOrder: (env: any) => jpost<OrderResult>("/order/place", env),
  audit: () => fetch(`${BASE}/audit`).then((r) => r.json() as Promise<{ events: AuditEvent[] }>),
  agenticState: () => fetch(`${BASE}/agentic/state`).then((r) => r.json() as Promise<AgenticState>),
  updateAgenticState: (patch: Partial<AgenticState>) => jpost<AgenticState>("/agentic/state", patch),
  agenticAccount: () => fetch(`${BASE}/agentic/account`).then((r) => r.json() as Promise<AgenticAccount>),
  watchlist: (force = false) =>
    fetch(`${BASE}/watchlist?force=${force}`).then((r) => r.json() as Promise<WatchlistResult>),
  agenticRun: async (dryRun: boolean) => {
    const res = await fetch(`${BASE}/agentic/run?dry_run=${dryRun}`, { method: "POST" });
    if (!res.ok) throw new Error(res.statusText);
    return res.json() as Promise<CycleResult>;
  },
  mlStatus: () => fetch(`${BASE}/ml/status`).then((r) => r.json() as Promise<MlStatus>),
  mlTrain: () => fetch(`${BASE}/ml/train`, { method: "POST" }).then((r) => r.json()),
  journal: () => fetch(`${BASE}/agentic/journal`).then((r) => r.json() as Promise<JournalResponse>),
};

// VITE_DEMO=1 builds the hosted demo: same UI, recorded backend responses.
export const DEMO = import.meta.env.VITE_DEMO === "1";
export const api: typeof realApi = DEMO ? (demoApi as unknown as typeof realApi) : realApi;


export interface JournalTrade {
  id: string;
  symbol: string;
  interval: string;
  ts_open: string;
  ts_close?: string | null;
  entry: number;
  stop: number;
  target: number;
  qty: number;
  rule_score: number;
  ml_proba?: number | null;
  live: boolean;
  status: "open" | "win" | "loss" | "timeout";
  realized_R?: number | null;
  exit_reason?: string | null;
}

export interface BucketStat {
  trades: number;
  win_rate: number;
  expectancy_R: number;
}

export interface JournalStats {
  resolved: number;
  open: number;
  overall: (BucketStat & { total_R: number; live_trades: number }) | null;
  by_symbol: Record<string, BucketStat>;
  by_hour: Record<string, BucketStat>;
  by_score: Record<string, BucketStat>;
  recommended_gate: number | null;
}

export interface JournalResponse {
  stats: JournalStats;
  recent: JournalTrade[];
}

export interface MlStatus {
  available: boolean;
  training: boolean;
  data_source: string;
  interval?: string;
  rows?: number;
  meta_labeled?: boolean;
  setup_rate?: number;
  base_win_rate?: number;
  cv_auc?: number;
  cv_precision_top?: number | null;
  cv_lift_top?: number | null;
  breakeven_win_rate?: number;
  gate_precision?: number | null;
  gate_expectancy_R?: number | null;
  gate_gross_R?: number | null;
  avg_cost_R?: number | null;
  cost_bps?: number | null;
  gate_trade_share?: number | null;
  trained_at?: string;
  symbols?: string[];
  top_features?: { name: string; gain: number }[];
  own_trades_folded?: number | null;
  effective_gate?: number | null;
}
