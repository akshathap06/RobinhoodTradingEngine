import type { TechnicalSnapshot } from "../api";
import { Card, Stat } from "./ui";

export default function TechnicalsPanel({ t }: { t: TechnicalSnapshot }) {
  const activeFvgs = t.fair_value_gaps.filter((g) => !g.filled);
  const unswept = t.liquidity.filter((l) => !l.swept);
  return (
    <Card title="Technicals & Market Structure">
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <Stat label="Trend" value={t.trend} />
        <Stat label="RSI(14)" value={t.rsi?.toFixed(1)} />
        <Stat label="MACD hist" value={t.macd_hist?.toFixed(2)} />
        <Stat label="ATR" value={t.atr?.toFixed(2)} />
        <Stat label="EMA 20" value={t.ema_20?.toFixed(2)} />
        <Stat label="EMA 50" value={t.ema_50?.toFixed(2)} />
        <Stat label="EMA 200" value={t.ema_200?.toFixed(2)} />
        <Stat
          label="Signals"
          value={
            [t.golden_cross && "Golden✕", t.death_cross && "Death✕", t.bb_squeeze && "Squeeze"]
              .filter(Boolean)
              .join(" ") || "—"
          }
        />
      </div>

      <div className="mt-3 grid grid-cols-1 gap-3 lg:grid-cols-3">
        <StructList
          title="Fair Value Gaps"
          empty="No open FVGs"
          rows={activeFvgs.slice(0, 6).map((g) => ({
            tone: g.direction === "bullish" ? "emerald" : "rose",
            label: `${g.direction === "bullish" ? "Bull" : "Bear"} ${g.bottom}–${g.top}`,
            tag: g.displacement ? "displacement" : "",
          }))}
        />
        <StructList
          title="Liquidity (unswept)"
          empty="No resting liquidity"
          rows={unswept.slice(0, 6).map((l) => ({
            tone: l.kind === "buy_side" ? "rose" : "emerald",
            label: `${l.kind === "buy_side" ? "Buy-side" : "Sell-side"} @ ${l.price}`,
            tag: l.kind === "buy_side" ? "stops above" : "stops below",
          }))}
        />
        <StructList
          title="Order Blocks"
          empty="None detected"
          rows={t.order_blocks.slice(0, 6).map((o) => ({
            tone: o.direction === "bullish" ? "emerald" : "rose",
            label: `${o.direction === "bullish" ? "Bull" : "Bear"} OB ${o.bottom}–${o.top}`,
            tag: "",
          }))}
        />
      </div>

      <div className="mt-3 flex flex-wrap gap-1.5">
        {t.support.map((s) => (
          <span key={`s${s}`} className="rounded bg-emerald-500/10 px-2 py-0.5 text-xs text-emerald-300">
            S {s}
          </span>
        ))}
        {t.resistance.map((r) => (
          <span key={`r${r}`} className="rounded bg-rose-500/10 px-2 py-0.5 text-xs text-rose-300">
            R {r}
          </span>
        ))}
      </div>
    </Card>
  );
}

function StructList({
  title,
  rows,
  empty,
}: {
  title: string;
  empty: string;
  rows: { tone: "emerald" | "rose"; label: string; tag: string }[];
}) {
  return (
    <div className="rounded-lg bg-white/4 p-3">
      <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-wide text-white/45">
        {title}
      </div>
      {rows.length === 0 ? (
        <div className="text-xs text-white/35">{empty}</div>
      ) : (
        <ul className="space-y-1">
          {rows.map((r, i) => (
            <li key={i} className="flex items-center justify-between text-xs">
              <span className={r.tone === "emerald" ? "text-emerald-300" : "text-rose-300"}>
                {r.label}
              </span>
              {r.tag && <span className="text-[10px] text-white/35">{r.tag}</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
