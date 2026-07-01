import type { ReactNode } from "react";
import type { Bias } from "../api";

export const biasColor: Record<Bias, string> = {
  bullish: "text-emerald-400",
  bearish: "text-rose-400",
  neutral: "text-amber-300",
};
export const biasBg: Record<Bias, string> = {
  bullish: "bg-emerald-500/15 text-emerald-300 ring-emerald-500/30",
  bearish: "bg-rose-500/15 text-rose-300 ring-rose-500/30",
  neutral: "bg-amber-500/15 text-amber-200 ring-amber-500/30",
};

export function Card({
  title,
  right,
  children,
  className = "",
}: {
  title?: string;
  right?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <div className={`rounded-xl border border-white/8 bg-[#13151c] ${className}`}>
      {title && (
        <div className="flex items-center justify-between border-b border-white/8 px-4 py-2.5">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-white/55">{title}</h3>
          {right}
        </div>
      )}
      <div className="p-4">{children}</div>
    </div>
  );
}

export function Badge({ bias, children }: { bias: Bias; children?: ReactNode }) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-xs font-semibold uppercase ring-1 ${biasBg[bias]}`}
    >
      {children ?? bias}
    </span>
  );
}

export function Stat({ label, value, hint }: { label: string; value: ReactNode; hint?: string }) {
  return (
    <div className="rounded-lg bg-white/4 px-3 py-2">
      <div className="text-[10px] uppercase tracking-wider text-white/40">{label}</div>
      <div className="mt-0.5 text-sm font-semibold text-white/90">{value ?? "—"}</div>
      {hint && <div className="text-[10px] text-white/35">{hint}</div>}
    </div>
  );
}

export function ConfidenceBar({ value, bias }: { value: number; bias: Bias }) {
  const color =
    bias === "bullish" ? "bg-emerald-500" : bias === "bearish" ? "bg-rose-500" : "bg-amber-400";
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/8">
      <div className={`h-full ${color}`} style={{ width: `${Math.max(4, value)}%` }} />
    </div>
  );
}

export function fmtNum(n?: number, digits = 2): string {
  if (n === undefined || n === null || Number.isNaN(n)) return "—";
  if (Math.abs(n) >= 1e12) return `${(n / 1e12).toFixed(2)}T`;
  if (Math.abs(n) >= 1e9) return `${(n / 1e9).toFixed(2)}B`;
  if (Math.abs(n) >= 1e6) return `${(n / 1e6).toFixed(2)}M`;
  return n.toFixed(digits);
}
export function fmtPct(n?: number): string {
  if (n === undefined || n === null) return "—";
  return `${(n * 100).toFixed(1)}%`;
}
