"""Sweep tp/sl/horizon to find the most profitable risk bracket.

Features are expensive to compute (the ICT loop), so we build them ONCE per
symbol, then for each (tp, sl, horizon) we only recompute the cheap
triple-barrier labels and run a purged walk-forward LightGBM. For every config
we report the out-of-sample expectancy at the profit-maximizing gate — the same
honest metric the trainer uses.

Usage:
  python -m scripts.sweep_intraday --interval 5m --days 40
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.ml import dataset as DS, features as F, labeling  # noqa: E402


def _purged_folds(n: int, k: int, embargo: int):
    fold = n // (k + 1)
    for i in range(1, k + 1):
        val_start = i * fold
        val_end = (i + 1) * fold if i < k else n
        train_end = max(0, val_start - embargo)
        if train_end < fold:
            continue
        yield np.arange(0, train_end), np.arange(val_start, val_end)


def build_feature_store(symbols, interval, days):
    """Build features once per symbol; keep OHLC+atr for relabeling."""
    spy = DS._bars("SPY", interval, days)
    qqq = DS._bars("QQQ", interval, days)
    ctx = F.market_context(spy, qqq)
    print(f"Market context: {'built' if ctx is not None else 'unavailable'}", flush=True)
    store = []
    for sym in symbols:
        try:
            df = DS._bars(sym, interval, days)
            if df is None or len(df) < 120:
                continue
            feats = F.build_features(df, market_ctx=ctx)
            if feats.empty:
                continue
            store.append((sym, df, feats))
            print(f"  {sym:<6} bars={len(df)} setups={int(feats['setup'].sum())}", flush=True)
        except Exception as e:
            print(f"  {sym:<6} err {e}", flush=True)
    return store


def evaluate(store, tp, sl, horizon, cost_bps=15.0):
    import lightgbm as lgb
    from sklearn.metrics import roc_auc_score

    frames = []
    for sym, df, feats in store:
        labs = labeling.triple_barrier(df, feats["atr"], tp, sl, horizon)
        tbl = feats.join(labs)
        tbl["ts"] = tbl.index
        tbl = tbl.dropna(subset=["label"] + F.FEATURES)
        frames.append(tbl)
    data = pd.concat(frames).sort_values("ts").reset_index(drop=True)
    data = data[data["setup"] == 1].reset_index(drop=True)
    if len(data) < 800:
        return None

    X = data[F.FEATURES].astype(float).fillna(0.0)
    y = data["label"].astype(int)
    n = len(data)
    base = float(y.mean())
    pos_w = (1 - base) / max(base, 1e-6)
    breakeven = sl / (tp + sl)
    risk_ps = (sl * data["atr"]).replace(0, np.nan)
    cost_R = ((cost_bps / 1e4) * data["close"] / risk_ps).fillna(0.0).clip(0, 1.0).values

    params = dict(objective="binary", metric="auc", learning_rate=0.03,
                  num_leaves=48, min_data_in_leaf=60, feature_fraction=0.8,
                  bagging_fraction=0.8, bagging_freq=1, lambda_l1=0.5, lambda_l2=1.0,
                  scale_pos_weight=pos_w, verbose=-1)

    oos_p, oos_y, oos_c, aucs = [], [], [], []
    for tr, va in _purged_folds(n, 5, horizon * 3):
        if len(tr) < 300 or len(va) < 100:
            continue
        m = lgb.train(params, lgb.Dataset(X.iloc[tr], label=y.iloc[tr]),
                      num_boost_round=500, valid_sets=[lgb.Dataset(X.iloc[va], label=y.iloc[va])],
                      callbacks=[lgb.early_stopping(40, verbose=False)])
        p = m.predict(X.iloc[va]); yv = y.iloc[va].values
        try:
            aucs.append(roc_auc_score(yv, p))
        except ValueError:
            pass
        oos_p.extend(p.tolist()); oos_y.extend(yv.tolist()); oos_c.extend(cost_R[va].tolist())

    op, oy, oc = np.array(oos_p), np.array(oos_y), np.array(oos_c)
    best_net, gross_at, gate, gate_prec, share = -9.0, -9.0, None, base, 0.0
    for q in np.arange(0.50, 0.96, 0.025):
        thr = float(np.quantile(op, q)); sel = op >= thr
        if sel.sum() >= max(40, 0.04 * len(op)):
            prec = float(oy[sel].mean())
            gross = prec * tp - (1 - prec) * sl
            net = gross - float(oc[sel].mean())
            if net > best_net:
                best_net, gross_at, gate, gate_prec, share = net, gross, thr, prec, float(sel.mean())
    return {
        "tp": tp, "sl": sl, "h": horizon, "setups": n, "base": base,
        "breakeven": breakeven, "auc": float(np.mean(aucs)) if aucs else float("nan"),
        "gate": gate, "gate_prec": gate_prec, "share": share,
        "gross_R": gross_at, "net_R": best_net,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--interval", default="5m")
    ap.add_argument("--days", type=int, default=40)
    ap.add_argument("--cost-bps", type=float, default=15.0)
    args = ap.parse_args()

    syms = DS.default_universe(args.interval)
    print(f"Sweep · {len(syms)} symbols · {args.interval} · {args.days}d\n")
    store = build_feature_store(syms, args.interval, args.days)
    print(f"\nFeature store: {len(store)} symbols\n", flush=True)

    grid = []
    for tp in (1.8, 2.2, 2.6, 3.0, 3.5):
        for sl in (1.0, 1.3):
            for h in (10, 16):
                grid.append((tp, sl, h))

    rows = []
    print(f"{'TP':>4}{'SL':>5}{'H':>4}{'SETUPS':>8}{'AUC':>7}{'BREAK%':>8}{'WIN%':>7}{'SHARE%':>8}{'GROSS_R':>9}{'NET_R':>8}", flush=True)
    for tp, sl, h in grid:
        r = evaluate(store, tp, sl, h, args.cost_bps)
        if not r:
            continue
        rows.append(r)
        print(f"{tp:>4}{sl:>5}{h:>4}{r['setups']:>8}{r['auc']:>7.3f}"
              f"{r['breakeven']*100:>8.1f}{r['gate_prec']*100:>7.1f}{r['share']*100:>8.1f}"
              f"{r['gross_R']:>9.3f}{r['net_R']:>8.3f}", flush=True)

    rows.sort(key=lambda x: -x["net_R"])
    print("\n=== TOP 5 BY NET (after-cost) EXPECTANCY ===", flush=True)
    for r in rows[:5]:
        print(f"  tp={r['tp']} sl={r['sl']} h={r['h']} -> NET {r['net_R']:+.3f}R "
              f"(gross {r['gross_R']:+.3f}R, win {r['gate_prec']*100:.0f}%, "
              f"trades {r['share']*100:.0f}% of setups, gate p>={r['gate']:.3f})", flush=True)
    if rows:
        b = rows[0]
        print(f"\nBEST: --tp {b['tp']} --sl {b['sl']} --horizon {b['h']}", flush=True)


if __name__ == "__main__":
    main()
