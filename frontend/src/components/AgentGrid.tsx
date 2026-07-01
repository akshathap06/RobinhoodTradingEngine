import type { AgentVerdict } from "../api";
import { Badge, ConfidenceBar } from "./ui";

export default function AgentGrid({ agents }: { agents: AgentVerdict[] }) {
  return (
    <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
      {agents.map((a) => (
        <div key={a.agent} className="rounded-xl border border-white/8 bg-[#13151c] p-4">
          <div className="flex items-center justify-between">
            <h4 className="text-sm font-semibold text-white/90">{a.agent}</h4>
            <Badge bias={a.bias} />
          </div>
          <div className="mt-2 flex items-center gap-2">
            <ConfidenceBar value={a.confidence} bias={a.bias} />
            <span className="text-xs text-white/45">{a.confidence}%</span>
          </div>
          <p className="mt-2 text-xs leading-relaxed text-white/65">{a.summary}</p>

          {a.key_points.length > 0 && (
            <ul className="mt-2 space-y-1">
              {a.key_points.slice(0, 4).map((p, i) => (
                <li key={i} className="flex gap-1.5 text-xs text-white/70">
                  <span className="text-emerald-400">›</span>
                  {p}
                </li>
              ))}
            </ul>
          )}
          {a.risks.length > 0 && (
            <ul className="mt-2 space-y-1">
              {a.risks.slice(0, 3).map((r, i) => (
                <li key={i} className="flex gap-1.5 text-xs text-rose-300/80">
                  <span>⚠</span>
                  {r}
                </li>
              ))}
            </ul>
          )}
          {a.evidence.length > 0 && (
            <details className="mt-2">
              <summary className="cursor-pointer text-[11px] text-white/40 hover:text-white/60">
                Evidence ({a.evidence.length})
              </summary>
              <ul className="mt-1 space-y-0.5">
                {a.evidence.map((e, i) => (
                  <li key={i} className="truncate text-[11px] text-white/45">
                    • {e}
                  </li>
                ))}
              </ul>
            </details>
          )}
        </div>
      ))}
    </div>
  );
}
