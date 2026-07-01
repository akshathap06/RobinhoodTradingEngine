import type { NewsItem } from "../api";
import { Card } from "./ui";

const catColor: Record<string, string> = {
  earnings: "bg-blue-500/15 text-blue-300",
  "m&a": "bg-purple-500/15 text-purple-300",
  analyst: "bg-amber-500/15 text-amber-300",
  macro: "bg-cyan-500/15 text-cyan-300",
  politics: "bg-rose-500/15 text-rose-300",
  general: "bg-white/8 text-white/50",
};

export default function NewsPanel({ news }: { news: NewsItem[] }) {
  return (
    <Card title={`Catalysts & News (${news.length})`}>
      {news.length === 0 ? (
        <div className="text-xs text-white/35">No recent headlines found.</div>
      ) : (
        <ul className="space-y-2.5">
          {news.slice(0, 12).map((n, i) => (
            <li key={i} className="flex gap-2">
              <span
                className={`mt-0.5 h-fit shrink-0 rounded px-1.5 py-0.5 text-[10px] uppercase ${
                  catColor[n.category || "general"] || catColor.general
                }`}
              >
                {n.category || "general"}
              </span>
              <div className="min-w-0">
                <a
                  href={n.url || "#"}
                  target="_blank"
                  rel="noreferrer"
                  className="block text-sm text-white/85 hover:text-white"
                >
                  {n.title}
                </a>
                <div className="text-[11px] text-white/35">
                  {n.source || "—"}
                  {n.published ? ` · ${n.published}` : ""}
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
