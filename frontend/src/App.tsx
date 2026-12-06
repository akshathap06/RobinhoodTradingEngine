import { useCallback, useEffect, useState } from "react";
import { api, DEMO, type AdvisorResult, type AnalysisResult, type AppConfig } from "./api";
import { DEMO_SYMBOLS } from "./demo/demoApi";
import PriceChart from "./components/PriceChart";
import SynthesisCard from "./components/SynthesisCard";
import AgentGrid from "./components/AgentGrid";
import TechnicalsPanel from "./components/TechnicalsPanel";
import NewsPanel from "./components/NewsPanel";
import ExecutionPanel from "./components/ExecutionPanel";
import AuditPanel from "./components/AuditPanel";
import PortfolioPanel from "./components/PortfolioPanel";
import AdvisorView from "./components/AdvisorView";
import AgenticPage from "./components/AgenticPage";
import WatchlistPanel from "./components/WatchlistPanel";
import { Card, Stat, fmtNum, fmtPct } from "./components/ui";

const TIMEFRAMES = ["1mo", "3mo", "6mo", "1y", "2y"];
const SUGGESTIONS = [
  "How is my portfolio doing?",
  "What should I buy this week?",
  "Any risks coming up in my holdings?",
  "Is NVDA a buy right now?",
];

export default function App() {
  const [config, setConfig] = useState<AppConfig | null>(null);
  const [prompt, setPrompt] = useState("");
  const [timeframe, setTimeframe] = useState("6mo");
  const [file, setFile] = useState<File | null>(null);
  const [filePreview, setFilePreview] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [advisor, setAdvisor] = useState<AdvisorResult | null>(null);
  const [showExec, setShowExec] = useState(false);
  const [auditKey, setAuditKey] = useState(0);
  const [tab, setTab] = useState<"advisor" | "agentic">("advisor");
  const [liveArmed, setLiveArmed] = useState(false);

  useEffect(() => {
    const poll = () =>
      api
        .agenticState()
        .then((st) => setLiveArmed(st.live_trading || st.live_trading_enabled))
        .catch(() => {});
    poll();
    const id = setInterval(poll, 15000);
    return () => clearInterval(id);
  }, []);

  const analysis: AnalysisResult | null = advisor?.analysis || null;

  useEffect(() => {
    api.config().then(setConfig).catch(() => {});
  }, []);

  const attachFile = useCallback((f: File | null) => {
    setFile(f);
    setFilePreview(f ? URL.createObjectURL(f) : null);
  }, []);

  useEffect(() => {
    const onPaste = (e: ClipboardEvent) => {
      const item = Array.from(e.clipboardData?.items || []).find((i) =>
        i.type.startsWith("image/")
      );
      if (item) {
        const f = item.getAsFile();
        if (f) attachFile(f);
      }
    };
    window.addEventListener("paste", onPaste);
    return () => window.removeEventListener("paste", onPaste);
  }, [attachFile]);

  const run = async (opts?: { symbol?: string; promptText?: string }) => {
    const text = opts?.promptText ?? prompt;
    setError(null);
    setLoading(true);
    setAdvisor(null);
    try {
      let r: AdvisorResult;
      if (file && !opts?.symbol) {
        r = await api.advisorScreenshot(file, text, timeframe);
      } else if (opts?.symbol) {
        r = await api.advisor({ symbol: opts.symbol, timeframe });
      } else {
        r = await api.advisor({ prompt: text || undefined, timeframe });
      }
      setAdvisor(r);
      setAuditKey((k) => k + 1);
    } catch (e: any) {
      setError(String(e.message || e));
    } finally {
      setLoading(false);
    }
  };

  const analyzeSymbol = (sym: string) => {
    setPrompt(sym);
    attachFile(null);
    window.scrollTo({ top: 0, behavior: "smooth" });
    run({ symbol: sym });
  };

  return (
    <div className="mx-auto min-h-screen max-w-7xl px-4 py-6">
      {DEMO && <DemoBanner />}
      <Header config={config} liveArmed={liveArmed} />

      {/* Nav */}
      <nav className="mt-5 flex gap-1 rounded-xl bg-white/5 p-1 ring-1 ring-white/8 w-fit">
        {([
          ["advisor", "Advisor", "Moderate risk"],
          ["agentic", "Agentic Autopilot", "High risk"],
        ] as const).map(([id, label, risk]) => (
          <button
            key={id}
            onClick={() => setTab(id)}
            className={`flex items-center gap-2 rounded-lg px-4 py-1.5 text-sm font-semibold transition ${
              tab === id ? "bg-emerald-500 text-black" : "text-white/55 hover:text-white"
            }`}
          >
            {label}
            <span
              className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                tab === id
                  ? "bg-black/20 text-black/70"
                  : id === "agentic"
                  ? "bg-rose-500/15 text-rose-300"
                  : "bg-amber-500/15 text-amber-300"
              }`}
            >
              {risk}
            </span>
          </button>
        ))}
      </nav>

      {/* Both tabs stay mounted so switching is instant (no reload). */}
      <div className={tab === "agentic" ? "" : "hidden"}>
        <AgenticPage />
      </div>

      <div className={tab === "advisor" ? "" : "hidden"}>
      {/* Smart input */}
      <div className="mt-5">
        <Card>
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex min-w-[260px] flex-1 items-center gap-2 rounded-lg border border-white/10 bg-white/5 px-3 focus-within:border-emerald-500/50">
              <span className="text-white/30">✦</span>
              <input
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && run()}
                placeholder="Ask anything, enter a ticker, or paste a screenshot (⌘V)…"
                className="w-full bg-transparent py-2.5 text-sm outline-none"
              />
            </div>
            <select
              value={timeframe}
              onChange={(e) => setTimeframe(e.target.value)}
              className="rounded-lg border border-white/10 bg-white/5 px-3 py-2.5 text-sm outline-none"
            >
              {TIMEFRAMES.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
            <button
              onClick={() => run()}
              disabled={loading}
              className="rounded-lg bg-emerald-500 px-6 py-2.5 text-sm font-semibold text-black hover:bg-emerald-400 disabled:opacity-50"
            >
              {loading ? "Thinking…" : "Ask"}
            </button>
          </div>

          {/* attachment + suggestions */}
          <div className="mt-2 flex flex-wrap items-center gap-2">
            {filePreview ? (
              <span className="flex items-center gap-2 rounded-lg bg-white/5 px-2 py-1 text-xs">
                <img src={filePreview} className="h-7 w-7 rounded object-cover" />
                {file?.name || "screenshot"}
                <button onClick={() => attachFile(null)} className="text-white/40 hover:text-white">
                  ✕
                </button>
              </span>
            ) : (
              <label className="cursor-pointer rounded-lg bg-white/5 px-2.5 py-1 text-xs text-white/50 hover:bg-white/10">
                📎 Attach screenshot
                <input
                  type="file"
                  accept="image/*"
                  className="hidden"
                  onChange={(e) => attachFile(e.target.files?.[0] || null)}
                />
              </label>
            )}
            {DEMO && DEMO_SYMBOLS.map((sym) => (
              <button
                key={sym}
                onClick={() => analyzeSymbol(sym)}
                className="rounded-full border border-emerald-500/25 bg-emerald-500/5 px-2.5 py-1 text-xs font-semibold text-emerald-300/90 hover:border-emerald-400/50 hover:text-emerald-200"
              >
                {sym}
              </button>
            ))}
            {!DEMO && SUGGESTIONS.map((s) => (
              <button
                key={s}
                onClick={() => {
                  setPrompt(s);
                  run({ promptText: s });
                }}
                className="rounded-full border border-white/10 px-2.5 py-1 text-xs text-white/55 hover:border-emerald-500/30 hover:text-white/80"
              >
                {s}
              </button>
            ))}
          </div>
          {error && <div className="mt-2 text-sm text-rose-400">{error}</div>}
        </Card>
      </div>

      {/* Portfolio */}
      {config?.robinhood_authenticated && (
        <div className="mt-4">
          <PortfolioPanel refreshKey={auditKey} onAnalyze={analyzeSymbol} />
        </div>
      )}

      {/* Watchlist of new buy ideas (moderate risk) */}
      <div className="mt-4">
        <WatchlistPanel onAnalyze={analyzeSymbol} />
      </div>

      {/* Advisor answer */}
      {advisor && (
        <div className="mt-6">
          <AdvisorView result={advisor} onAnalyze={analyzeSymbol} />
        </div>
      )}

      {/* Detailed analysis (when a ticker is in focus) */}
      {analysis && analysis.synthesis && (
        <div className="mt-6 space-y-4">
          <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-white/45">
            <span className="h-px flex-1 bg-white/10" />
            Deep Analysis · {analysis.symbol}
            <span className="h-px flex-1 bg-white/10" />
          </div>
          <QuoteBar result={analysis} />

          <div className="grid grid-cols-1 gap-4 xl:grid-cols-[1fr_380px]">
            <Card title={`${analysis.symbol} · ${analysis.technicals?.timeframe ?? timeframe}`}>
              <PriceChart result={analysis} />
            </Card>
            <SynthesisCard synth={analysis.synthesis} onTrade={() => setShowExec(true)} />
          </div>

          {analysis.technicals && <TechnicalsPanel t={analysis.technicals} />}

          <div>
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-white/45">
              Analyst Desk
            </h3>
            <AgentGrid agents={analysis.agents} />
          </div>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-[1fr_380px]">
            <NewsPanel news={analysis.news} />
            <div className="space-y-4">
              {analysis.fundamentals && <FundamentalsCard f={analysis.fundamentals} />}
              <AuditPanel refreshKey={auditKey} />
            </div>
          </div>
        </div>
      )}

      {!advisor && !loading && (
        <EmptyState
          llmKnownOff={!DEMO && !!config && !config.llm_enabled}
          connected={config?.robinhood_authenticated}
        />
      )}

      {showExec && analysis && config && (
        <ExecutionPanel
          result={analysis}
          config={config}
          onClose={() => setShowExec(false)}
          onPlaced={() => setAuditKey((k) => k + 1)}
        />
      )}
      </div>
    </div>
  );
}

function Header({ config, liveArmed }: { config: AppConfig | null; liveArmed?: boolean }) {
  const Pill = ({ on, label, offLabel }: { on: boolean; label: string; offLabel: string }) => (
    <span
      className={`rounded-full px-2.5 py-1 text-[11px] font-medium ring-1 ${
        on ? "bg-emerald-500/15 text-emerald-300 ring-emerald-500/30" : "bg-white/5 text-white/45 ring-white/10"
      }`}
    >
      {on ? label : offLabel}
    </span>
  );
  return (
    <header className="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h1 className="text-xl font-bold tracking-tight">Robinhood Trading Engine</h1>
        <p className="text-xs text-white/45">
          Personalized AI desk · portfolio P&amp;L · ICT structure · risk-gated execution
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-1.5">
        <Pill on={!!config?.llm_enabled} label={`LLM: ${config?.llm_provider}`} offLabel="LLM off (deterministic)" />
        <Pill on={!!config?.robinhood_authenticated} label="Robinhood connected" offLabel="Robinhood not connected" />
        <Pill on={!!liveArmed} label="Live trading ON" offLabel="Live trading off" />
      </div>
    </header>
  );
}

function QuoteBar({ result }: { result: AnalysisResult }) {
  const q = result.quote;
  if (!q) return null;
  const up = q.change_pct >= 0;
  return (
    <div className="flex flex-wrap items-end gap-4 rounded-xl border border-white/8 bg-[#13151c] px-4 py-3">
      <div>
        <div className="text-xs text-white/45">{result.fundamentals?.name || result.symbol}</div>
        <div className="flex items-baseline gap-2">
          <span className="text-2xl font-bold">${q.price.toFixed(2)}</span>
          <span className={up ? "text-emerald-400" : "text-rose-400"}>
            {up ? "▲" : "▼"} {q.change.toFixed(2)} ({q.change_pct.toFixed(2)}%)
          </span>
        </div>
      </div>
      <div className="ml-auto text-[11px] text-white/35">
        {result.llm_used ? "agentic synthesis" : "deterministic synthesis"} ·{" "}
        {new Date(result.generated_at).toLocaleTimeString()}
      </div>
    </div>
  );
}

function FundamentalsCard({ f }: { f: AnalysisResult["fundamentals"] }) {
  if (!f) return null;
  return (
    <Card title="Fundamentals">
      <div className="grid grid-cols-3 gap-2">
        <Stat label="Mkt Cap" value={f.market_cap ? `$${fmtNum(f.market_cap)}` : "—"} />
        <Stat label="P/E" value={fmtNum(f.pe)} />
        <Stat label="Fwd P/E" value={fmtNum(f.forward_pe)} />
        <Stat label="Rev Growth" value={fmtPct(f.revenue_growth)} />
        <Stat label="Margin" value={fmtPct(f.profit_margin)} />
        <Stat label="Beta" value={fmtNum(f.beta)} />
        <Stat label="Target" value={f.target_mean_price ? `$${f.target_mean_price.toFixed(2)}` : "—"} />
        <Stat label="Rating" value={f.recommendation || "—"} />
        <Stat label="Earnings" value={f.next_earnings_date || "—"} />
      </div>
    </Card>
  );
}

function DemoBanner() {
  return (
    <div className="mb-4 rounded-xl border border-amber-400/25 bg-amber-400/[0.06] px-4 py-2.5 text-xs text-amber-100/80">
      <span className="font-semibold text-amber-300">Live demo · simulated market data.</span>{" "}
      Every result is real output from this repo's agents, indicators, portfolio manager and Risk Guard,
      recorded on seeded, simulated prices (not real quotes) with the LLM off. No broker is connected and no
      orders are sent. Pick a ticker below to run the desk.{" "}
      <a className="underline decoration-amber-300/40 hover:text-amber-200" href="https://github.com/akshathap06/RobinhoodTradingEngine" target="_blank" rel="noreferrer">
        Source on GitHub ↗
      </a>
    </div>
  );
}

function EmptyState({ llmKnownOff, connected }: { llmKnownOff?: boolean; connected?: boolean }) {
  return (
    <div className="mt-16 text-center text-white/40">
      <div className="text-5xl">✦</div>
      <p className="mt-3 text-lg text-white/70">Ask your trading desk anything</p>
      <p className="mx-auto mt-1 max-w-lg text-sm">
        Type a question, a ticker, or paste a screenshot. The advisor reads
        {connected ? " your live portfolio," : ""} the latest news, macro & politics, earnings, and
        technical structure (fair value gaps, liquidity, order blocks) to tell you what to consider,
        what to buy, and what's coming up.
      </p>
      {llmKnownOff && (
        <p className="mx-auto mt-3 max-w-md text-xs text-amber-300/60">
          No LLM key set — running deterministic mode. Add an API key in .env for full agentic
          reasoning and screenshot reading.
        </p>
      )}
    </div>
  );
}
