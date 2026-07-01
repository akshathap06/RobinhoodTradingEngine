import { useEffect, useState } from "react";
import { api, type AuditEvent } from "../api";
import { Card } from "./ui";

export default function AuditPanel({ refreshKey }: { refreshKey: number }) {
  const [events, setEvents] = useState<AuditEvent[]>([]);
  useEffect(() => {
    api.audit().then((r) => setEvents(r.events)).catch(() => {});
  }, [refreshKey]);

  return (
    <Card title={`Audit Trail (${events.length})`}>
      {events.length === 0 ? (
        <div className="text-xs text-white/35">No activity yet.</div>
      ) : (
        <ul className="max-h-72 space-y-1.5 overflow-y-auto">
          {events.map((e, i) => (
            <li key={i} className="rounded-lg bg-white/4 px-3 py-1.5 text-[11px]">
              <div className="flex justify-between">
                <span className="font-semibold text-white/75">{e.type}</span>
                <span className="text-white/35">{new Date(e.ts).toLocaleTimeString()}</span>
              </div>
              <code className="block truncate text-white/45">{JSON.stringify(e.payload)}</code>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
