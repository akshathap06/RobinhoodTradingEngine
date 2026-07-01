import { api, type PortfolioResponse } from "../api";
import { useLivePoll } from "../hooks";
import { Card } from "./ui";

function money(v?: number, dp = 2): string {
  if (v === undefined || v === null || Number.isNaN(v)) return "—";
  return `$${v.toLocaleString(undefined, { maximumFractionDigits: dp })}`;
}
function pct(v?: number): string {
  if (v === undefined || v === null) return "—";
  return `${v >= 0 ? "+" : ""}${v.toFixed(2)}%`;
}
const plColor = (v?: number) =>
  v === undefined || v === null ? "text-white/60" : v >= 0 ? "text-emerald-400" : "text-rose-400";

export default function PortfolioPanel({
  refreshKey,
  onAnalyze,
}: {
  refreshKey: number;
  onAnalyze: (symbol: string) => void;
}) {
  // Seamless: refreshes every 15s in the background AND immediately when
  // refreshKey changes (e.g. after a trade). Old data stays visible until the
  // new payload arrives, so nothing flickers or collapses.
  const { data } = useLivePoll<PortfolioResponse>(api.portfolio, 15000, [refreshKey]);

  if (!data) return null; // only null on the very first load
  if (!data.connected || !data.summary) {
    return (
      <Card title="Portfolio">
        <div className="text-sm text-white/55">{data.message || "Robinhood not connected."}</div>
      </Card>
    );
  }

  const s = data.summary;
  return (
    <Card
      title="Your Portfolio"
      right={
        <span className={`text-sm font-semibold ${plColor(s.total_unrealized_pl)}`}>
          {s.total_unrealized_pl >= 0 ? "▲" : "▼"} {money(Math.abs(s.total_unrealized_pl))} (
          {pct(s.total_unrealized_pl_pct)})
        </span>
      }
    >
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <Metric label="Equity Value" value={money(s.total_market_value)} />
        <Metric label="Cost Basis" value={money(s.total_cost_basis)} />
        <Metric label="Buying Power" value={money(s.buying_power)} />
        <Metric
          label="Agentic Acct"
          value={money(s.agentic_value ?? 0)}
          sub={!s.agentic_funded ? "unfunded" : undefined}
        />
      </div>

      {!s.agentic_funded && (
        <div className="mt-3 rounded-lg bg-amber-500/10 px-3 py-2 text-xs text-amber-200/80 ring-1 ring-amber-500/20">
          Agentic trading account is unfunded ($0). Fund it in the Robinhood app to let the engine
          execute trades — analysis & advice work regardless.
        </div>
      )}

      <div className="mt-3 overflow-hidden rounded-lg ring-1 ring-white/8">
        <table className="w-full text-sm">
          <thead className="bg-white/5 text-[10px] uppercase text-white/40">
            <tr>
              <th className="px-3 py-1.5 text-left">Symbol</th>
              <th className="px-3 py-1.5 text-right">Shares</th>
              <th className="px-3 py-1.5 text-right">Avg / Last</th>
              <th className="px-3 py-1.5 text-right">Mkt Value</th>
              <th className="px-3 py-1.5 text-right">Unreal. P/L</th>
              <th className="px-3 py-1.5 text-right">Wt</th>
              <th className="px-3 py-1.5"></th>
            </tr>
          </thead>
          <tbody>
            {s.positions.map((p) => (
              <tr key={p.symbol} className="border-t border-white/5 hover:bg-white/4">
                <td className="px-3 py-2 font-semibold">
                  {p.symbol}
                  {p.day_change_pct !== undefined && p.day_change_pct !== null && (
                    <span className={`ml-1.5 text-[10px] ${plColor(p.day_change_pct)}`}>
                      {pct(p.day_change_pct)}
                    </span>
                  )}
                </td>
                <td className="px-3 py-2 text-right text-white/70">{p.quantity.toFixed(3)}</td>
                <td className="px-3 py-2 text-right text-white/60">
                  ${p.avg_cost.toFixed(2)} / ${p.last_price?.toFixed(2) ?? "—"}
                </td>
                <td className="px-3 py-2 text-right text-white/80">{money(p.market_value)}</td>
                <td className={`px-3 py-2 text-right font-medium ${plColor(p.unrealized_pl)}`}>
                  {money(p.unrealized_pl)}
                  <span className="ml-1 text-[10px] opacity-80">({pct(p.unrealized_pl_pct)})</span>
                </td>
                <td className="px-3 py-2 text-right text-white/45">{p.weight_pct?.toFixed(0)}%</td>
                <td className="px-3 py-2 text-right">
                  <button
                    onClick={() => onAnalyze(p.symbol)}
                    className="rounded bg-emerald-500/15 px-2 py-0.5 text-xs text-emerald-300 hover:bg-emerald-500/25"
                  >
                    Analyze
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

function Metric({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="rounded-lg bg-white/4 px-3 py-2">
      <div className="text-[10px] uppercase tracking-wider text-white/40">{label}</div>
      <div className="mt-0.5 text-base font-semibold text-white/90">{value}</div>
      {sub && <div className="text-[10px] text-amber-300/70">{sub}</div>}
    </div>
  );
}
