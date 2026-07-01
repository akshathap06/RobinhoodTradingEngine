import { useEffect, useState } from "react";
import { api, type WatchlistResult } from "../api";
import { Card } from "./ui";

const money = (v?: number, dp = 2) =>
  v === undefined || v === null ? "—" : `$${v.toLocaleString(undefined, { maximumFractionDigits: dp })}`;

// Module-level cache so switching tabs never refetches.
let _cache: WatchlistResult | null = null;

export default function WatchlistPanel({ onAnalyze }: { onAnalyze: (s: string) => void }) {
  const [data, setData] = useState<WatchlistResult | null>(_cache);
  const [loading, setLoading] = useState(false);

  const load = (force = false) => {
    setLoading(true);
    api
      .watchlist(force)
      .then((d) => {
        _cache = d;
        setData(d);
      })
      .catch(() => {})
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    if (!_cache) load(false);
  }, []);

  return (
    <Card
      title="New Buy Ideas · Moderate Risk"
      right={
        <button
          onClick={() => load(true)}
          disabled={loading}
          className="rounded-md bg-white/10 px-2.5 py-1 text-[11px] font-semibold hover:bg-white/15 disabled:opacity-50"
        >
          {loading ? "Scanning…" : "Refresh"}
        </button>
      }
    >
      <p className="mb-3 text-xs text-white/50">
        Auto-discovered, liquid, bullish names. Recommended shares are sized to{" "}
        <b className="text-white/70">{money(data?.buying_power)}</b> buying power at{" "}
        {data?.risk_per_trade_pct ?? 10}% per idea.
      </p>

      {loading && !data ? (
        <div className="py-6 text-center text-sm text-white/40">
          Scanning the market for fresh setups… (first load can take ~30s)
        </div>
      ) : !data || data.ideas.length === 0 ? (
        <div className="py-6 text-center text-sm text-white/40">
          {data && !data.connected
            ? "Connect Robinhood to size recommendations to your buying power."
            : "No strong bullish setups right now — check back shortly."}
        </div>
      ) : (
        <div className="space-y-2">
          {data.ideas.map((i) => {
            const up = (i.change_pct ?? 0) >= 0;
            return (
              <div key={i.symbol} className="rounded-xl border border-white/8 bg-white/4 p-3">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-semibold text-white/90">{i.symbol}</span>
                  <span className="text-xs text-white/50">${i.price.toFixed(2)}</span>
                  {i.change_pct !== undefined && i.change_pct !== null && (
                    <span className={`text-xs ${up ? "text-emerald-400" : "text-rose-400"}`}>
                      {up ? "▲" : "▼"} {Math.abs(i.change_pct).toFixed(2)}%
                    </span>
                  )}
                  <span className="rounded-md bg-emerald-500/15 px-2 py-0.5 text-[10px] font-bold text-emerald-300">
                    {i.conviction}% conviction
                  </span>
                  <div className="ml-auto text-right">
                    <div className="text-sm font-semibold text-white/90">
                      Buy {i.rec_shares} sh
                    </div>
                    <div className="text-[11px] text-white/45">≈ {money(i.rec_notional)}</div>
                  </div>
                </div>
                {(i.stop || i.target) && (
                  <div className="mt-1 flex gap-3 text-[11px] text-white/55">
                    {i.stop && <span className="text-rose-300">stop ${i.stop}</span>}
                    {i.target && <span className="text-emerald-300">target ${i.target}</span>}
                  </div>
                )}
                {i.rationale && <p className="mt-1 text-xs text-white/55">{i.rationale}</p>}
                <button
                  onClick={() => onAnalyze(i.symbol)}
                  className="mt-2 rounded-md bg-white/10 px-3 py-1 text-[11px] font-semibold hover:bg-white/15"
                >
                  Deep analyze →
                </button>
              </div>
            );
          })}
        </div>
      )}
    </Card>
  );
}
