import { useState } from "react";
import { api, type AnalysisResult, type AppConfig, type OrderResult } from "../api";

export default function ExecutionPanel({
  result,
  config,
  onClose,
  onPlaced,
}: {
  result: AnalysisResult;
  config: AppConfig;
  onClose: () => void;
  onPlaced: () => void;
}) {
  const plan = result.synthesis?.plan;
  const price = result.quote?.price || result.technicals?.last_close || 0;
  const side = plan?.action === "sell" ? "sell" : "buy";

  const [quantity, setQuantity] = useState(1);
  const [orderType, setOrderType] = useState<"market" | "limit">("market");
  const [limitPrice, setLimitPrice] = useState(price);
  const [accountValue, setAccountValue] = useState(config.risk.max_position_usd * 5);
  const [buyingPower, setBuyingPower] = useState(config.risk.max_position_usd * 5);
  const [dayPnl, setDayPnl] = useState(0);
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<OrderResult | null>(null);

  const envelope = () => ({
    order: {
      symbol: result.symbol,
      side,
      quantity,
      order_type: orderType,
      limit_price: orderType === "limit" ? limitPrice : null,
      stop: plan?.stop ?? null,
      target: plan?.target ?? null,
    },
    account: { account_value: accountValue, buying_power: buyingPower, day_pnl_pct: dayPnl },
    last_price: price,
  });

  const review = async () => {
    setBusy(true);
    try {
      setRes(await api.reviewOrder(envelope()));
    } catch (e: any) {
      setRes({ status: "error", message: String(e) });
    } finally {
      setBusy(false);
    }
  };
  const place = async () => {
    if (!confirm(`Place a REAL ${side.toUpperCase()} order for ${quantity} ${result.symbol}?`))
      return;
    setBusy(true);
    try {
      const r = await api.placeOrder(envelope());
      setRes(r);
      if (r.status === "placed") onPlaced();
    } catch (e: any) {
      setRes({ status: "error", message: String(e) });
    } finally {
      setBusy(false);
    }
  };

  const liveAllowed = config.live_trading_enabled && config.robinhood_authenticated;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
      <div className="w-full max-w-lg rounded-2xl border border-white/10 bg-[#13151c] p-5 shadow-2xl">
        <div className="flex items-center justify-between">
          <h3 className="text-lg font-semibold">
            Stage {side.toUpperCase()} · {result.symbol}
          </h3>
          <button onClick={onClose} className="text-white/40 hover:text-white">
            ✕
          </button>
        </div>

        <div className="mt-4 grid grid-cols-2 gap-3 text-sm">
          <Field label="Quantity (shares)">
            <input
              type="number"
              min={0}
              step="any"
              value={quantity}
              onChange={(e) => setQuantity(+e.target.value)}
              className={inputCls}
            />
          </Field>
          <Field label="Order type">
            <select
              value={orderType}
              onChange={(e) => setOrderType(e.target.value as any)}
              className={inputCls}
            >
              <option value="market">Market</option>
              <option value="limit">Limit</option>
            </select>
          </Field>
          {orderType === "limit" && (
            <Field label="Limit price">
              <input
                type="number"
                step="any"
                value={limitPrice}
                onChange={(e) => setLimitPrice(+e.target.value)}
                className={inputCls}
              />
            </Field>
          )}
          <Field label="Est. notional">
            <div className="rounded-lg bg-white/5 px-3 py-2 font-semibold">
              ${(quantity * (orderType === "limit" ? limitPrice : price)).toFixed(2)}
            </div>
          </Field>
        </div>

        <details className="mt-3">
          <summary className="cursor-pointer text-xs text-white/45">
            Account context (for Risk Guard sizing)
          </summary>
          <div className="mt-2 grid grid-cols-3 gap-2 text-sm">
            <Field label="Acct value $">
              <input type="number" value={accountValue} onChange={(e) => setAccountValue(+e.target.value)} className={inputCls} />
            </Field>
            <Field label="Buying power $">
              <input type="number" value={buyingPower} onChange={(e) => setBuyingPower(+e.target.value)} className={inputCls} />
            </Field>
            <Field label="Day P/L %">
              <input type="number" value={dayPnl} onChange={(e) => setDayPnl(+e.target.value)} className={inputCls} />
            </Field>
          </div>
        </details>

        {plan && (
          <div className="mt-3 flex gap-3 rounded-lg bg-white/4 px-3 py-2 text-xs text-white/60">
            <span>Stop: <b className="text-rose-300">{plan.stop ?? "—"}</b></span>
            <span>Target: <b className="text-emerald-300">{plan.target ?? "—"}</b></span>
          </div>
        )}

        {res && <ResultBox res={res} />}

        <div className="mt-4 flex gap-2">
          <button
            onClick={review}
            disabled={busy}
            className="flex-1 rounded-lg bg-white/10 py-2.5 text-sm font-semibold hover:bg-white/15 disabled:opacity-50"
          >
            {busy ? "…" : "Run Risk Guard + Broker Review"}
          </button>
          <button
            onClick={place}
            disabled={busy || !liveAllowed || res?.status !== "reviewed"}
            title={
              !config.live_trading_enabled
                ? "Set ENABLE_LIVE_TRADING=true in .env"
                : !config.robinhood_authenticated
                ? "Connect Robinhood first"
                : res?.status !== "reviewed"
                ? "Review first"
                : ""
            }
            className="flex-1 rounded-lg bg-emerald-500 py-2.5 text-sm font-semibold text-black hover:bg-emerald-400 disabled:cursor-not-allowed disabled:bg-white/8 disabled:text-white/40"
          >
            Place Live Order
          </button>
        </div>
        {!liveAllowed && (
          <p className="mt-2 text-center text-[11px] text-amber-300/70">
            Live trading is locked. Reviews are safe (dry-run only).
          </p>
        )}
      </div>
    </div>
  );
}

const inputCls =
  "w-full rounded-lg border border-white/10 bg-white/5 px-3 py-2 text-white/90 outline-none focus:border-emerald-500/50";

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block">
      <div className="mb-1 text-[10px] uppercase tracking-wide text-white/40">{label}</div>
      {children}
    </label>
  );
}

function ResultBox({ res }: { res: OrderResult }) {
  const tone =
    res.status === "placed"
      ? "bg-emerald-500/15 text-emerald-200 ring-emerald-500/30"
      : res.status === "blocked" || res.status === "error"
      ? "bg-rose-500/15 text-rose-200 ring-rose-500/30"
      : "bg-blue-500/15 text-blue-200 ring-blue-500/30";
  return (
    <div className={`mt-3 rounded-lg px-3 py-2 text-xs ring-1 ${tone}`}>
      <div className="font-semibold uppercase">{res.status}</div>
      <div className="mt-0.5">{res.message}</div>
      {res.risk && (
        <ul className="mt-1.5 space-y-0.5">
          {res.risk.reasons.map((r, i) => (
            <li key={i}>• {r}</li>
          ))}
          {res.risk.adjusted_quantity !== undefined && (
            <li className="font-semibold">
              → Approved size: {res.risk.adjusted_quantity} sh (${res.risk.adjusted_notional_usd})
            </li>
          )}
        </ul>
      )}
    </div>
  );
}
