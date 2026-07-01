import type { Synthesis } from "../api";
import { Badge, Card, biasColor } from "./ui";

export default function SynthesisCard({
  synth,
  onTrade,
}: {
  synth: Synthesis;
  onTrade: () => void;
}) {
  const p = synth.plan;
  const rr =
    p.entry && p.stop && p.target && p.entry !== p.stop
      ? Math.abs((p.target - p.entry) / (p.entry - p.stop))
      : undefined;
  return (
    <Card
      title="Desk Verdict"
      right={<Badge bias={synth.bias} />}
      className="ring-1 ring-white/5"
    >
      <div className="flex items-start justify-between gap-4">
        <div className="flex-1">
          <div className="flex items-baseline gap-3">
            <span className={`text-3xl font-bold ${biasColor[synth.bias]}`}>
              {synth.bias.toUpperCase()}
            </span>
            <span className="text-sm text-white/50">conviction {synth.conviction}%</span>
          </div>
          <p className="mt-2 text-sm leading-relaxed text-white/75">{synth.summary}</p>
        </div>
        <div className="text-right">
          <div className="text-[10px] uppercase text-white/40">12m Target</div>
          <div className="text-lg font-semibold text-white/90">
            {synth.price_target_12m ? `$${synth.price_target_12m.toFixed(2)}` : "—"}
          </div>
        </div>
      </div>

      <div className="mt-4 grid grid-cols-4 gap-2 text-sm">
        <PlanCell label="Action" value={p.action.toUpperCase()} accent />
        <PlanCell label="Entry" value={p.entry ? `$${p.entry}` : "—"} />
        <PlanCell label="Stop" value={p.stop ? `$${p.stop}` : "—"} tone="rose" />
        <PlanCell label="Target" value={p.target ? `$${p.target}` : "—"} tone="emerald" />
      </div>
      {p.rationale && (
        <p className="mt-3 rounded-lg bg-white/4 px-3 py-2 text-xs leading-relaxed text-white/60">
          {p.rationale}
          {rr ? `  ·  R:R ≈ ${rr.toFixed(2)}` : ""}
        </p>
      )}
      <button
        onClick={onTrade}
        disabled={p.action === "hold"}
        className="mt-4 w-full rounded-lg bg-emerald-500/90 py-2.5 text-sm font-semibold text-black transition hover:bg-emerald-400 disabled:cursor-not-allowed disabled:bg-white/8 disabled:text-white/40"
      >
        {p.action === "hold" ? "No actionable trade" : `Stage ${p.action.toUpperCase()} order →`}
      </button>
    </Card>
  );
}

function PlanCell({
  label,
  value,
  tone,
  accent,
}: {
  label: string;
  value: string;
  tone?: "rose" | "emerald";
  accent?: boolean;
}) {
  const color =
    tone === "rose" ? "text-rose-300" : tone === "emerald" ? "text-emerald-300" : "text-white/90";
  return (
    <div className={`rounded-lg px-2 py-2 ${accent ? "bg-white/8" : "bg-white/4"}`}>
      <div className="text-[10px] uppercase text-white/40">{label}</div>
      <div className={`mt-0.5 font-semibold ${color}`}>{value}</div>
    </div>
  );
}
