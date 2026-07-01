import type { AdvisorResult, Idea } from "../api";
import { Badge, Card } from "./ui";

const actionStyle: Record<Idea["action"], string> = {
  buy: "bg-emerald-500/15 text-emerald-300 ring-emerald-500/30",
  sell: "bg-rose-500/15 text-rose-300 ring-rose-500/30",
  hold: "bg-amber-500/15 text-amber-200 ring-amber-500/30",
};
const sevStyle = {
  risk: "border-rose-500/30 bg-rose-500/8 text-rose-200",
  watch: "border-amber-500/30 bg-amber-500/8 text-amber-100",
  info: "border-white/10 bg-white/4 text-white/70",
};
const labelEmoji: Record<string, string> = {
  Earnings: "📊",
  Macro: "🌐",
  Catalyst: "⚡",
  Event: "📅",
};

export default function AdvisorView({
  result,
  onAnalyze,
}: {
  result: AdvisorResult;
  onAnalyze: (symbol: string) => void;
}) {
  return (
    <div className="space-y-4">
      {/* Answer */}
      <div className="rounded-2xl border border-emerald-500/20 bg-gradient-to-br from-[#13241c] to-[#13151c] p-5">
        <div className="mb-1 flex items-center gap-2 text-[11px] uppercase tracking-wider text-emerald-300/70">
          <span className="inline-block h-2 w-2 animate-pulse rounded-full bg-emerald-400" />
          Advisor
          <span className="text-white/30">· {result.intent}</span>
          {!result.llm_used && <span className="text-amber-300/60">(deterministic)</span>}
        </div>
        <p className="text-[15px] leading-relaxed text-white/90">{result.answer}</p>
        {result.warnings.length > 0 && (
          <p className="mt-2 text-xs text-amber-300/60">{result.warnings.join(" · ")}</p>
        )}
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        {/* Ideas / best buys */}
        <Card title="Best Ideas" className="lg:col-span-2">
          {result.ideas.length === 0 ? (
            <div className="text-sm text-white/40">No specific ideas right now.</div>
          ) : (
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              {result.ideas.map((i, k) => (
                <button
                  key={k}
                  onClick={() => onAnalyze(i.symbol)}
                  className="group rounded-xl border border-white/8 bg-white/4 p-3 text-left transition hover:border-emerald-500/30 hover:bg-white/6"
                >
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-white/90">
                      {i.symbol}
                      {i.held && (
                        <span className="ml-1.5 rounded bg-white/10 px-1.5 py-0.5 text-[9px] uppercase text-white/50">
                          held
                        </span>
                      )}
                    </span>
                    <span
                      className={`rounded-md px-2 py-0.5 text-[10px] font-bold uppercase ring-1 ${actionStyle[i.action]}`}
                    >
                      {i.action}
                    </span>
                  </div>
                  <p className="mt-1.5 text-xs leading-relaxed text-white/65">{i.thesis}</p>
                  <div className="mt-2 flex items-center gap-2">
                    <div className="h-1 flex-1 overflow-hidden rounded-full bg-white/8">
                      <div
                        className="h-full bg-emerald-500/70"
                        style={{ width: `${i.confidence}%` }}
                      />
                    </div>
                    <span className="text-[10px] text-white/40">{i.confidence}%</span>
                  </div>
                </button>
              ))}
            </div>
          )}
        </Card>

        {/* Upcoming factors */}
        <Card title="Coming Up">
          {result.upcoming.length === 0 ? (
            <div className="text-sm text-white/40">Nothing scheduled.</div>
          ) : (
            <ul className="space-y-2">
              {result.upcoming.slice(0, 8).map((u, k) => (
                <li key={k} className="flex gap-2 text-sm">
                  <span>{labelEmoji[u.label] || "•"}</span>
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5">
                      <span className="font-medium text-white/85">
                        {u.symbol ? `${u.symbol} ` : ""}
                        {u.label}
                      </span>
                      {u.date && <span className="text-[11px] text-emerald-300/70">{u.date}</span>}
                    </div>
                    {u.note && <div className="text-[11px] text-white/50">{u.note}</div>}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      {/* Considerations */}
      {result.considerations.length > 0 && (
        <Card title="What to Consider">
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {result.considerations.map((c, k) => (
              <div
                key={k}
                className={`rounded-lg border px-3 py-2 text-xs leading-relaxed ${sevStyle[c.severity]}`}
              >
                <span className="mr-1.5 font-bold uppercase opacity-60">{c.severity}</span>
                {c.text}
              </div>
            ))}
          </div>
        </Card>
      )}
    </div>
  );
}
