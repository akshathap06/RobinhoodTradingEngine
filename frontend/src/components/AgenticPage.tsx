import { useEffect, useState } from "react";
import {
  api,
  type AgenticAccount,
  type AgenticState,
  type CycleResult,
  type CycleProposal,
  type MlStatus,
  type JournalResponse,
} from "../api";
import { Card } from "./ui";

function money(v?: number, dp = 2) {
  if (v === undefined || v === null || Number.isNaN(v)) return "—";
  return `$${v.toLocaleString(undefined, { maximumFractionDigits: dp })}`;
}
const plColor = (v?: number) =>
  v === undefined || v === null ? "text-white/60" : v >= 0 ? "text-emerald-400" : "text-rose-400";

export default function AgenticPage() {
  const [state, setState] = useState<AgenticState | null>(null);
  const [account, setAccount] = useState<AgenticAccount | null>(null);
  const [cycle, setCycle] = useState<CycleResult | null>(null);
  const [running, setRunning] = useState(false);
  const [saving, setSaving] = useState(false);
  const [universeText, setUniverseText] = useState("");

  const load = () => {
    api.agenticState().then((s) => {
      setState(s);
      setUniverseText((s.universe || []).join(", "));
    });
    api.agenticAccount().then(setAccount).catch(() => {});
  };
  useEffect(load, []);

  // Seamless live refresh: pull fresh state + account every 15s in the
  // background and swap them in atomically once BOTH have loaded — no spinner,
  // no view reset. We deliberately don't touch `universeText` so in-progress
  // edits to the ticker box are never clobbered mid-typing.
  useEffect(() => {
    let active = true;
    const id = setInterval(() => {
      Promise.all([api.agenticState(), api.agenticAccount().catch(() => null)])
        .then(([s, acct]) => {
          if (!active) return;
          setState(s);
          if (acct) setAccount(acct);
        })
        .catch(() => {});
    }, 15000);
    return () => {
      active = false;
      clearInterval(id);
    };
  }, []);

  if (!state) return <div className="mt-10 text-center text-white/40">Loading…</div>;

  const patch = (p: Partial<AgenticState>) => {
    setState({ ...state, ...p });
  };
  const save = async (extra?: Partial<AgenticState>) => {
    setSaving(true);
    try {
      const universe = universeText
        .split(/[,\s]+/)
        .map((s) => s.trim().toUpperCase())
        .filter(Boolean);
      const next = await api.updateAgenticState({ ...state, ...extra, universe });
      setState(next);
      setUniverseText((next.universe || []).join(", "));
    } finally {
      setSaving(false);
    }
  };
  // Master switch: arms BOTH the scheduler (autopilot) and live execution.
  const armed = state.live_trading || state.live_trading_enabled;
  const toggleAutonomous = async () => {
    if (!armed) {
      const ok = window.confirm(
        "Turn ON autonomous trading?\n\nThe AI will place and manage REAL orders in your " +
          "Agentic account automatically — buying high-conviction setups and closing positions " +
          "that turn bearish, every " +
          state.cadence_minutes +
          " minutes during market hours. Every order still passes the Risk Guard.\n\nProceed?"
      );
      if (!ok) return;
      await save({ live_trading: true, autopilot: true });
    } else {
      await save({ live_trading: false, autopilot: false });
    }
  };
  const run = async (dryRun: boolean) => {
    setRunning(true);
    setCycle(null);
    try {
      const r = await api.agenticRun(dryRun);
      setCycle(r);
      load();
    } catch (e: any) {
      setCycle({ ok: false, reason: String(e) });
    } finally {
      setRunning(false);
    }
  };

  const s = account?.summary;
  const funded = account?.funded;
  const liveLocked = !armed;

  return (
    <div className="mt-5 space-y-4">
      {/* Master switch */}
      <div
        className={`flex flex-wrap items-center justify-between gap-4 rounded-2xl p-5 ring-1 ${
          armed
            ? "bg-emerald-500/10 ring-emerald-500/40"
            : "bg-white/4 ring-white/10"
        }`}
      >
        <div>
          <div className="flex items-center gap-2 text-lg font-bold">
            <span
              className={`inline-block h-2.5 w-2.5 rounded-full ${
                armed ? "animate-pulse bg-emerald-400" : "bg-white/25"
              }`}
            />
            Autonomous Trading {armed ? "is ON" : "is OFF"}
          </div>
          <p className="mt-1 max-w-xl text-sm text-white/55">
            {armed
              ? `The AI is managing your Agentic account — scanning every ${state.cadence_minutes}m during market hours, buying high-conviction setups and closing bearish positions. Every order passes the Risk Guard.`
              : "Flip this on and the AI will place and manage real trades in your funded Agentic account automatically."}
          </p>
        </div>
        <button
          onClick={toggleAutonomous}
          disabled={saving || !account?.has_agentic}
          className={`rounded-xl px-6 py-3 text-sm font-bold transition disabled:cursor-not-allowed disabled:opacity-40 ${
            armed
              ? "bg-rose-500/90 text-white hover:bg-rose-500"
              : "bg-emerald-500 text-black hover:bg-emerald-400"
          }`}
        >
          {saving ? "…" : armed ? "Turn OFF" : "Turn ON autonomous trading"}
        </button>
      </div>

      {/* Account header */}
      <Card
        title="Agentic Account"
        right={
          <span
            className={`rounded-full px-2.5 py-1 text-[11px] font-semibold ring-1 ${
              armed
                ? "bg-emerald-500/15 text-emerald-300 ring-emerald-500/30"
                : "bg-white/5 text-white/50 ring-white/10"
            }`}
          >
            {armed ? "● LIVE" : "OFF"}
          </span>
        }
      >
        {!account?.connected ? (
          <div className="text-sm text-white/55">{account?.message || "Robinhood not connected."}</div>
        ) : !account.has_agentic ? (
          <div className="rounded-lg bg-amber-500/10 px-3 py-2 text-sm text-amber-200/80 ring-1 ring-amber-500/20">
            No Agentic account detected. In the Robinhood app, create an Agentic Trading account and
            fund it, then refresh.
          </div>
        ) : (
          <>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              <Metric label="Account Value" value={money(s?.total_value)} />
              <Metric label="Buying Power" value={money(s?.buying_power)} />
              <Metric
                label="Unrealized P/L"
                value={money(s?.total_unrealized_pl)}
                tone={plColor(s?.total_unrealized_pl)}
              />
              <Metric label="Positions" value={String(s?.positions?.length ?? 0)} />
            </div>
            {!funded && (
              <div className="mt-3 rounded-lg bg-amber-500/10 px-3 py-2 text-sm text-amber-200/80 ring-1 ring-amber-500/20">
                💸 This account is <b>unfunded ($0)</b>. Open the Robinhood app → your Agentic
                account → add funds. Once money lands here, turn on Autopilot (or run a cycle) and
                the AI will start trading it.
              </div>
            )}
            {s && s.positions.length > 0 && (
              <div className="mt-3 overflow-hidden rounded-lg ring-1 ring-white/8">
                <table className="w-full text-sm">
                  <thead className="bg-white/5 text-[10px] uppercase text-white/40">
                    <tr>
                      <th className="px-3 py-1.5 text-left">Symbol</th>
                      <th className="px-3 py-1.5 text-right">Shares</th>
                      <th className="px-3 py-1.5 text-right">Avg / Last</th>
                      <th className="px-3 py-1.5 text-right">P/L</th>
                    </tr>
                  </thead>
                  <tbody>
                    {s.positions.map((p) => (
                      <tr key={p.symbol} className="border-t border-white/5">
                        <td className="px-3 py-1.5 font-semibold">{p.symbol}</td>
                        <td className="px-3 py-1.5 text-right text-white/70">{p.quantity.toFixed(3)}</td>
                        <td className="px-3 py-1.5 text-right text-white/60">
                          ${p.avg_cost.toFixed(2)} / ${p.last_price?.toFixed(2) ?? "—"}
                        </td>
                        <td className={`px-3 py-1.5 text-right ${plColor(p.unrealized_pl)}`}>
                          {money(p.unrealized_pl)} ({p.unrealized_pl_pct?.toFixed(1)}%)
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </>
        )}
      </Card>

      {liveLocked && (
        <div className="rounded-lg bg-white/5 px-4 py-2.5 text-sm text-white/55 ring-1 ring-white/10">
          Autonomous trading is off. Use <b>Dry run</b> below to preview what the AI would do, or
          flip the master switch above to let it trade for real.
        </div>
      )}

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[360px_1fr]">
        {/* Strategy settings */}
        <Card title="Strategy">
          <div className="space-y-3">
            <div>
              <div className="mb-1 text-[10px] uppercase tracking-wide text-white/40">
                Trading mode
              </div>
              <div className="flex gap-1 rounded-lg bg-white/5 p-1">
                {(["intraday", "swing"] as const).map((m) => (
                  <button
                    key={m}
                    onClick={() => patch({ mode: m })}
                    className={`flex-1 rounded-md px-2 py-1.5 text-xs font-semibold transition ${
                      state.mode === m ? "bg-emerald-500 text-black" : "text-white/55 hover:text-white"
                    }`}
                  >
                    {m === "intraday" ? "Intraday (day trade)" : "Swing (daily)"}
                  </button>
                ))}
              </div>
            </div>
            {state.mode === "intraday" && (
              <>
                <div className="flex items-center justify-between">
                  <div className="text-sm text-white/85">Bar timeframe</div>
                  <select
                    value={state.intraday_interval}
                    onChange={(e) => patch({ intraday_interval: e.target.value })}
                    className="rounded-lg border border-white/10 bg-white/5 px-2 py-1.5 text-sm outline-none"
                  >
                    {["1m", "2m", "5m"].map((t) => (
                      <option key={t} value={t}>{t}</option>
                    ))}
                  </select>
                </div>
                <NumRow label="Min signal score (0-100)" value={state.intraday_buy_score}
                  min={40} max={95} onChange={(v) => patch({ intraday_buy_score: v })} />
              </>
            )}
            <ToggleRow
              label="Auto-discover tickers"
              hint="Finds cheap, liquid, bullish movers automatically — no tickers needed"
              checked={state.auto_discover}
              onChange={(v) => patch({ auto_discover: v })}
            />
            <NumRow
              label="Max share price ($, 0=auto)"
              value={state.max_share_price}
              min={0}
              max={100000}
              onChange={(v) => patch({ max_share_price: v })}
            />
            <ToggleRow
              label="Include my watchlist"
              checked={state.include_watchlist}
              onChange={(v) => patch({ include_watchlist: v })}
            />
            <ToggleRow
              label="Exit on bearish turn"
              hint="Close held positions that flip bearish"
              checked={state.trade_on_bearish_exits}
              onChange={(v) => patch({ trade_on_bearish_exits: v })}
            />
            <NumRow label="Max positions" value={state.max_positions} min={1} max={20}
              onChange={(v) => patch({ max_positions: v })} />
            <NumRow label="Risk / trade (%)" value={state.risk_per_trade_pct} min={1} max={100}
              onChange={(v) => patch({ risk_per_trade_pct: v })} />
            <NumRow label="Min conviction" value={state.min_conviction} min={0} max={100}
              onChange={(v) => patch({ min_conviction: v })} />
            <NumRow label="Cadence (min)" value={state.cadence_minutes} min={1} max={1440}
              onChange={(v) => patch({ cadence_minutes: v })} />
            <div>
              <div className="mb-1 text-[10px] uppercase tracking-wide text-white/40">
                Extra tickers (optional)
              </div>
              <textarea
                value={universeText}
                onChange={(e) => setUniverseText(e.target.value)}
                rows={2}
                className="w-full rounded-lg border border-white/10 bg-white/5 px-3 py-2 text-sm outline-none focus:border-emerald-500/50"
                placeholder="Leave blank — it finds tickers for you. Add any must-watch names here."
              />
            </div>
            <button
              onClick={() => save()}
              disabled={saving}
              className="w-full rounded-lg bg-white/10 py-2 text-sm font-semibold hover:bg-white/15 disabled:opacity-50"
            >
              {saving ? "Saving…" : "Save strategy"}
            </button>
          </div>
        </Card>

        {/* Run + proposals */}
        <div className="space-y-4">
          <ModelCard />
          <LearningCard />
          <Card title="Trading Cycle">
            <div className="flex flex-wrap items-center gap-2">
              <button
                onClick={() => run(true)}
                disabled={running}
                className="rounded-lg bg-white/10 px-4 py-2.5 text-sm font-semibold hover:bg-white/15 disabled:opacity-50"
              >
                {running ? "Scanning…" : "Dry run (propose only)"}
              </button>
              <button
                onClick={() => run(false)}
                disabled={running || liveLocked || !funded}
                title={
                  liveLocked ? "Live trading is locked" : !funded ? "Fund the account first" : ""
                }
                className="rounded-lg bg-emerald-500 px-4 py-2.5 text-sm font-semibold text-black hover:bg-emerald-400 disabled:cursor-not-allowed disabled:bg-white/8 disabled:text-white/40"
              >
                Run &amp; Execute
              </button>
              {state.last_run && (
                <span className="text-[11px] text-white/40">
                  Last run: {new Date(state.last_run).toLocaleString()}
                </span>
              )}
            </div>

            {cycle && <CycleResultView cycle={cycle} />}
          </Card>
        </div>
      </div>
    </div>
  );
}

function ModelCard() {
  const [ml, setMl] = useState<MlStatus | null>(null);
  const [busy, setBusy] = useState(false);

  const refresh = () => api.mlStatus().then(setMl).catch(() => {});
  useEffect(() => {
    refresh();
    const t = setInterval(refresh, 15000);
    return () => clearInterval(t);
  }, []);

  const train = async () => {
    setBusy(true);
    try {
      await api.mlTrain();
      setTimeout(refresh, 1500);
    } finally {
      setBusy(false);
    }
  };

  const exp = ml?.gate_expectancy_R;
  const gatePrec = ml?.gate_precision;
  const breakeven = ml?.breakeven_win_rate;
  const profitable = exp !== undefined && exp !== null && exp > 0;
  const expColor = profitable ? "text-emerald-400" : "text-rose-300";
  const precColor =
    gatePrec && breakeven ? (gatePrec > breakeven ? "text-emerald-400" : "text-amber-300") : "text-white/80";

  return (
    <Card
      title="Prediction Model"
      right={
        <button
          onClick={train}
          disabled={busy || ml?.training}
          className="rounded-md bg-white/10 px-2.5 py-1 text-[11px] font-semibold hover:bg-white/15 disabled:opacity-50"
        >
          {ml?.training ? "Training…" : busy ? "Starting…" : "Retrain"}
        </button>
      }
    >
      {!ml ? (
        <div className="text-sm text-white/40">Loading…</div>
      ) : !ml.available ? (
        <div className="text-sm text-white/50">
          No model trained yet. Click <b>Retrain</b> to build one from{" "}
          {ml.data_source} data (~5 min). Until then the engine runs on pure rules.
        </div>
      ) : (
        <div className="space-y-3">
          <div className="grid grid-cols-3 gap-2">
            <Stat
              label="Edge / trade"
              value={exp !== undefined && exp !== null ? `${exp >= 0 ? "+" : ""}${exp.toFixed(3)}R` : "—"}
              cls={expColor}
            />
            <Stat
              label="Gate win-rate"
              value={gatePrec ? `${(gatePrec * 100).toFixed(0)}%` : "—"}
              cls={precColor}
            />
            <Stat
              label="Breakeven"
              value={breakeven ? `${(breakeven * 100).toFixed(0)}%` : "—"}
            />
          </div>
          <div className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-white/45">
            <span>AUC {ml.cv_auc?.toFixed(3)}</span>
            <span>
              gross {ml.gate_gross_R !== undefined && ml.gate_gross_R !== null ? `${ml.gate_gross_R >= 0 ? "+" : ""}${ml.gate_gross_R.toFixed(3)}R` : "—"}
              {" − cost "}
              {ml.avg_cost_R != null ? `${ml.avg_cost_R.toFixed(3)}R` : "—"}
              {ml.cost_bps != null ? ` @${ml.cost_bps}bps` : ""}
            </span>
            <span>trades top {ml.gate_trade_share ? (ml.gate_trade_share * 100).toFixed(0) : "—"}% of setups</span>
            <span>data: {ml.data_source}</span>
            {ml.trained_at && <span>trained: {new Date(ml.trained_at).toLocaleString()}</span>}
          </div>
          {ml.top_features && ml.top_features.length > 0 && (
            <div className="text-[11px] text-white/55">
              <span className="text-white/40">Top drivers: </span>
              {ml.top_features.slice(0, 6).map((f) => f.name).join(" · ")}
            </div>
          )}
          <div
            className={`rounded-lg px-3 py-2 text-[11px] ${
              profitable ? "bg-emerald-500/10 text-emerald-200/80" : "bg-rose-500/10 text-rose-200/80"
            }`}
          >
            {profitable ? (
              <>
                Out-of-sample, the model is <b>selective</b>: it only buys the strongest setups
                (top {ml.gate_trade_share ? (ml.gate_trade_share * 100).toFixed(0) : "~5"}%), where the
                win-rate ({gatePrec ? (gatePrec * 100).toFixed(0) : "—"}%) clears breakeven net of costs —
                a positive edge of {exp?.toFixed(3)}R per trade.
              </>
            ) : (
              <>
                <b>Backtest is net-negative after costs ({exp?.toFixed(3)}R/trade).</b> The gross signal
                is real (AUC {ml.cv_auc?.toFixed(2)}), but spread + slippage (~{ml.avg_cost_R?.toFixed(2)}R)
                exceed the edge on this universe. <b>Keep autonomous trading OFF</b> and watch it in dry-run.
                Limit-order entries (added) cut costs; more history + tighter-spread names are the path to
                a real edge. Retrains nightly.
              </>
            )}
          </div>
        </div>
      )}
    </Card>
  );
}

function LearningCard() {
  const [j, setJ] = useState<JournalResponse | null>(null);
  useEffect(() => {
    const refresh = () => api.journal().then(setJ).catch(() => {});
    refresh();
    const t = setInterval(refresh, 15000);
    return () => clearInterval(t);
  }, []);

  const o = j?.stats.overall;
  const resolved = j?.stats.resolved ?? 0;
  const open = j?.stats.open ?? 0;
  const recGate = j?.stats.recommended_gate;
  const expColor = o && o.expectancy_R >= 0 ? "text-emerald-400" : "text-rose-300";

  const topRows = (rec: Record<string, { trades: number; win_rate: number; expectancy_R: number }>) =>
    Object.entries(rec)
      .filter(([, v]) => v.trades >= 2)
      .sort((a, b) => b[1].expectancy_R - a[1].expectancy_R)
      .slice(0, 4);

  return (
    <Card title="Trade Memory · Learning">
      {!j ? (
        <div className="text-sm text-white/40">Loading…</div>
      ) : resolved === 0 && open === 0 ? (
        <div className="text-sm text-white/50">
          No trades logged yet. Every entry the engine takes (paper in dry-run, or live) is
          journaled with its full feature snapshot, then scored against real price action and{" "}
          <b>folded back into the nightly retrain</b> — so it compounds experience each day.
        </div>
      ) : (
        <div className="space-y-3">
          <div className="grid grid-cols-3 gap-2">
            <Stat label="Resolved" value={`${resolved}`} />
            <Stat label="Win rate" value={o ? `${(o.win_rate * 100).toFixed(0)}%` : "—"} />
            <Stat
              label="Avg edge"
              value={o ? `${o.expectancy_R >= 0 ? "+" : ""}${o.expectancy_R.toFixed(2)}R` : "—"}
              cls={expColor}
            />
          </div>
          <div className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-white/45">
            <span>{open} open</span>
            {o && <span>total {o.total_R >= 0 ? "+" : ""}{o.total_R.toFixed(1)}R</span>}
            {o && <span>{o.live_trades} live · {resolved - o.live_trades} paper</span>}
            {recGate != null && (
              <span className="text-amber-300/80">learned gate ≥ {recGate.toFixed(2)}</span>
            )}
          </div>
          {j.stats.by_symbol && topRows(j.stats.by_symbol).length > 0 && (
            <div className="text-[11px] text-white/55">
              <span className="text-white/40">Best symbols: </span>
              {topRows(j.stats.by_symbol)
                .map(([s, v]) => `${s} ${v.expectancy_R >= 0 ? "+" : ""}${v.expectancy_R.toFixed(1)}R`)
                .join(" · ")}
            </div>
          )}
          {j.recent && j.recent.length > 0 && (
            <div className="overflow-hidden rounded-lg border border-white/8">
              <table className="w-full text-[11px]">
                <thead className="bg-white/5 text-white/40">
                  <tr>
                    <th className="px-2 py-1 text-left">Symbol</th>
                    <th className="px-2 py-1 text-left">p</th>
                    <th className="px-2 py-1 text-left">Result</th>
                    <th className="px-2 py-1 text-right">R</th>
                  </tr>
                </thead>
                <tbody>
                  {j.recent.slice(0, 8).map((t) => (
                    <tr key={t.id} className="border-t border-white/5">
                      <td className="px-2 py-1 font-semibold">
                        {t.symbol}
                        {t.live ? "" : <span className="ml-1 text-white/30">(paper)</span>}
                      </td>
                      <td className="px-2 py-1 text-white/60">
                        {t.ml_proba != null ? t.ml_proba.toFixed(2) : "—"}
                      </td>
                      <td className="px-2 py-1">
                        <span
                          className={
                            t.status === "win"
                              ? "text-emerald-400"
                              : t.status === "open"
                              ? "text-white/50"
                              : "text-rose-300"
                          }
                        >
                          {t.status}
                        </span>
                      </td>
                      <td
                        className={`px-2 py-1 text-right ${
                          t.realized_R == null ? "text-white/30" : t.realized_R >= 0 ? "text-emerald-400" : "text-rose-300"
                        }`}
                      >
                        {t.realized_R == null ? "—" : `${t.realized_R >= 0 ? "+" : ""}${t.realized_R.toFixed(2)}`}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <div className="rounded-lg bg-sky-500/10 px-3 py-2 text-[11px] text-sky-200/80">
            The engine reconciles open trades against live price each cycle, then learns: the{" "}
            <b>gate auto-tightens</b> if its own win-rate slips below breakeven, and resolved trades
            are <b>re-fed into training nightly at 4× weight</b>. Works in dry-run, so it improves
            before a cent is risked.
          </div>
        </div>
      )}
    </Card>
  );
}

function Stat({ label, value, cls = "text-white/90" }: { label: string; value: string; cls?: string }) {
  return (
    <div className="rounded-lg border border-white/8 bg-white/4 px-3 py-2">
      <div className="text-[10px] uppercase tracking-wide text-white/40">{label}</div>
      <div className={`text-lg font-semibold ${cls}`}>{value}</div>
    </div>
  );
}

function CycleResultView({ cycle }: { cycle: CycleResult }) {
  if (!cycle.ok) {
    return <div className="mt-3 text-sm text-rose-400">{cycle.reason || "Cycle failed."}</div>;
  }
  if (cycle.funded === false) {
    return (
      <div className="mt-3 rounded-lg bg-amber-500/10 px-3 py-2 text-sm text-amber-200/80">
        {cycle.message}
      </div>
    );
  }
  const props = cycle.proposals || [];

  // Detect Robinhood's investor-profile gate (blocks 2nd+ trade until completed)
  const profileBlocked = props.find((p) => {
    const err = String(p.order_result?.error || "");
    return err.includes("investment_profile") || err.toLowerCase().includes("investing goals");
  });
  let profileUrl = "https://robinhood.com/account/investing";
  if (profileBlocked) {
    const m = String(profileBlocked.order_result?.error || "").match(
      /https:\/\/applink\.robinhood\.com\/investment_profile[^"\s}]*/
    );
    if (m) profileUrl = m[0];
  }

  return (
    <div className="mt-3">
      {profileBlocked && (
        <div className="mb-3 rounded-xl bg-amber-500/12 p-4 ring-1 ring-amber-500/30">
          <div className="text-sm font-semibold text-amber-200">
            ⚠️ Robinhood needs your investor profile before more trades
          </div>
          <p className="mt-1 text-xs text-amber-100/70">
            Your first trade went through. By law, Robinhood must collect your investing goals for
            this account before the second trade. Complete it once and the AI will trade freely.
          </p>
          <a
            href={profileUrl}
            target="_blank"
            rel="noreferrer"
            className="mt-2 inline-block rounded-lg bg-amber-400 px-4 py-2 text-sm font-bold text-black hover:bg-amber-300"
          >
            Complete investor profile →
          </a>
          <p className="mt-2 text-[11px] text-amber-100/50">
            Easiest on your phone: open the Robinhood app → your Agentic account → finish the
            investing-goals questions.
          </p>
        </div>
      )}
      {(cycle.settles_next_session ?? 0) > 0.5 && (
        <div className="mb-3 rounded-xl bg-sky-500/12 p-3 ring-1 ring-sky-500/25">
          <div className="text-sm font-semibold text-sky-200">
            ⏳ ${cycle.settles_next_session?.toFixed(2)} settling (cash account, T+1)
          </div>
          <p className="mt-1 text-[11px] text-sky-100/70">
            Sale proceeds aren't spendable until they settle next session — only $
            {cycle.buying_power?.toFixed(2)} is buyable now. The engine is holding healthy positions
            (no churning into the settlement hold) and will auto-deploy this cash the moment it
            settles. Robinhood Gold would make it instant.
          </p>
        </div>
      )}
      <div className="mb-2 text-xs text-white/50">
        Scanned {cycle.universe?.length ?? 0} symbols · {props.length} proposals ·{" "}
        <span className="text-emerald-300">{cycle.executed ?? 0} executed</span>
        {cycle.dry_run && " · dry run (nothing placed)"}
      </div>
      {props.length === 0 ? (
        <div className="text-sm text-white/40">No actionable setups met your thresholds.</div>
      ) : (
        <div className="space-y-2">
          {props.map((p, i) => (
            <ProposalRow key={i} p={p} />
          ))}
        </div>
      )}
    </div>
  );
}

function ProposalRow({ p }: { p: CycleProposal }) {
  const actionColor =
    p.action === "buy"
      ? "bg-emerald-500/15 text-emerald-300"
      : p.action === "sell"
      ? "bg-rose-500/15 text-rose-300"
      : "bg-amber-500/15 text-amber-200";
  return (
    <div className="rounded-xl border border-white/8 bg-white/4 p-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className={`rounded-md px-2 py-0.5 text-[10px] font-bold uppercase ${actionColor}`}>
          {p.action}
        </span>
        <span className="font-semibold text-white/90">{p.symbol}</span>
        <span className="text-xs text-white/50">
          {p.bias} · conviction {p.conviction}%
        </span>
        <span className="ml-auto text-xs text-white/60">
          {p.quantity ? `${p.quantity} sh` : ""} {p.notional ? `· ${money(p.notional)}` : ""}
        </span>
        {p.executed ? (
          <span className="rounded bg-emerald-500/20 px-2 py-0.5 text-[10px] text-emerald-300">
            EXECUTED
          </span>
        ) : p.approved ? (
          <span className="rounded bg-blue-500/15 px-2 py-0.5 text-[10px] text-blue-300">
            approved
          </span>
        ) : (
          <span className="rounded bg-rose-500/15 px-2 py-0.5 text-[10px] text-rose-300">
            blocked
          </span>
        )}
      </div>
      {(p.stop || p.target) && (
        <div className="mt-1 flex gap-3 text-[11px] text-white/55">
          {p.price && <span>entry ~${p.price.toFixed(2)}</span>}
          {p.stop && <span className="text-rose-300">stop ${p.stop}</span>}
          {p.target && <span className="text-emerald-300">target ${p.target}</span>}
        </div>
      )}
      {p.rationale && <p className="mt-1 text-xs text-white/55">{p.rationale}</p>}
      {!p.approved && p.risk?.reasons?.length > 0 && (
        <p className="mt-1 text-[11px] text-rose-300/80">{p.risk.reasons.join(" · ")}</p>
      )}
      {p.order_result?.error && (
        <p className="mt-1 text-[11px] text-rose-300/80">Order error: {String(p.order_result.error)}</p>
      )}
    </div>
  );
}

function Metric({ label, value, tone }: { label: string; value: string; tone?: string }) {
  return (
    <div className="rounded-lg bg-white/4 px-3 py-2">
      <div className="text-[10px] uppercase tracking-wider text-white/40">{label}</div>
      <div className={`mt-0.5 text-base font-semibold ${tone || "text-white/90"}`}>{value}</div>
    </div>
  );
}

function ToggleRow({
  label,
  hint,
  checked,
  onChange,
}: {
  label: string;
  hint?: string;
  checked: boolean;
  onChange: (v: boolean) => void;
}) {
  return (
    <div className="flex items-center justify-between">
      <div>
        <div className="text-sm text-white/85">{label}</div>
        {hint && <div className="text-[10px] text-white/40">{hint}</div>}
      </div>
      <button
        onClick={() => onChange(!checked)}
        className={`relative h-6 w-11 rounded-full transition ${
          checked ? "bg-emerald-500" : "bg-white/15"
        }`}
      >
        <span
          className={`absolute top-0.5 h-5 w-5 rounded-full bg-white transition ${
            checked ? "left-[22px]" : "left-0.5"
          }`}
        />
      </button>
    </div>
  );
}

function NumRow({
  label,
  value,
  min,
  max,
  onChange,
}: {
  label: string;
  value: number;
  min: number;
  max: number;
  onChange: (v: number) => void;
}) {
  return (
    <div className="flex items-center justify-between">
      <div className="text-sm text-white/85">{label}</div>
      <input
        type="number"
        value={value}
        min={min}
        max={max}
        onChange={(e) => onChange(Number(e.target.value))}
        className="w-24 rounded-lg border border-white/10 bg-white/5 px-2 py-1.5 text-right text-sm outline-none focus:border-emerald-500/50"
      />
    </div>
  );
}
