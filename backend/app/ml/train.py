"""Train the intraday meta-labeler (LightGBM) with purged walk-forward CV.

Why this design:
  * Tabular microstructure/technical features -> gradient boosting beats deep nets.
  * Meta-labeling: predict P(target-before-stop) for a long entry, then GATE.
  * Purged walk-forward CV: train on the past, validate on the future, with an
    embargo gap so a label's lookahead window can't leak into the train set.

Usage:
  python -m app.ml.train --interval 5m --days 45 --horizon 12
  python -m app.ml.train --symbols TSLA,AMD,SOFI,MARA --interval 1m --days 7
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from .features import FEATURES
from . import dataset as DS

_MODEL_DIR = Path(__file__).resolve().parents[2] / "data" / "models"


def _purged_folds(n: int, k: int, embargo: int):
    """Yield (train_idx, val_idx) for k time-ordered folds with an embargo gap."""
    fold = n // (k + 1)
    for i in range(1, k + 1):
        val_start = i * fold
        val_end = (i + 1) * fold if i < k else n
        train_end = max(0, val_start - embargo)
        if train_end < fold:  # not enough history yet
            continue
        yield np.arange(0, train_end), np.arange(val_start, val_end)


def train(symbols: list[str], interval: str, days: int, horizon: int,
          tp_mult: float, sl_mult: float, cost_bps: float = 15.0) -> dict:
    import lightgbm as lgb
    from sklearn.metrics import roc_auc_score

    print(f"Building dataset · {len(symbols)} symbols · {interval} · {days}d lookback")
    full = DS.build_dataset(symbols, interval=interval, lookback_days=days,
                            tp_mult=tp_mult, sl_mult=sl_mult, horizon=horizon)
    if full.empty:
        print("Not enough data to train.")
        return {}

    # META-LABELING: train only on bars where a setup actually fires. The model
    # learns "given a momentum setup, which ones win?" — a far cleaner problem
    # than predicting every bar, which is what lifts precision on real trades.
    data = full[full["setup"] == 1].sort_values("ts").reset_index(drop=True)
    setup_rate = len(data) / max(1, len(full))
    if len(data) < 500:
        print(f"Not enough setup rows to train (setups={len(data)} of {len(full)}).")
        return {}

    X = data[FEATURES].astype(float).fillna(0.0)
    y = data["label"].astype(int)
    n = len(data)
    base = y.mean()
    pos_weight = (1 - base) / max(base, 1e-6)

    # Per-trade round-trip cost in R units: (cost_bps of price) / (risk per share).
    # Risk/share = sl_mult * ATR, so cheap/wide-spread names cost more in R.
    risk_per_share = (sl_mult * data["atr"]).replace(0, np.nan)
    cost_R = ((cost_bps / 1e4) * data["close"] / risk_per_share).fillna(0.0).clip(0, 1.0).values
    print(f"\nSetup dataset: {n} rows ({setup_rate*100:.0f}% of bars) · "
          f"setup win-rate {base*100:.1f}% · {len(FEATURES)} features")

    params = dict(objective="binary", metric="auc", learning_rate=0.03,
                  num_leaves=48, min_data_in_leaf=60, feature_fraction=0.8,
                  bagging_fraction=0.8, bagging_freq=1, lambda_l1=0.5, lambda_l2=1.0,
                  scale_pos_weight=pos_weight, verbose=-1)

    # Walk-forward: collect OUT-OF-SAMPLE predictions (train past -> predict
    # future). All metrics + the live gate are derived from these OOS preds, so
    # nothing is measured on data the model trained on.
    aucs = []
    oos_p: list[float] = []
    oos_y: list[int] = []
    oos_c: list[float] = []
    embargo = horizon * 3
    for tr, va in _purged_folds(n, 5, embargo):
        if len(tr) < 300 or len(va) < 100:
            continue
        dtr = lgb.Dataset(X.iloc[tr], label=y.iloc[tr])
        dva = lgb.Dataset(X.iloc[va], label=y.iloc[va])
        m = lgb.train(params, dtr, num_boost_round=500, valid_sets=[dva],
                      callbacks=[lgb.early_stopping(40, verbose=False)])
        p = m.predict(X.iloc[va])
        yv = y.iloc[va].values
        try:
            aucs.append(roc_auc_score(yv, p))
        except ValueError:
            pass
        oos_p.extend(p.tolist())
        oos_y.extend(yv.tolist())
        oos_c.extend(cost_R[va].tolist())

    cv_auc = float(np.mean(aucs)) if aucs else float("nan")
    op = np.array(oos_p); oy = np.array(oos_y); oc = np.array(oos_c)
    breakeven = sl_mult / (tp_mult + sl_mult)  # gross win rate needed to break even

    # Pick the live gate on OOS preds, maximizing expectancy NET OF COSTS
    # (spread+slippage). This is the number that actually lands in the account.
    gate, gate_prec, gate_share = float(np.quantile(op, 0.90)), base, 0.10
    best_net, best_gross = -9.0, -9.0
    for q in np.arange(0.50, 0.96, 0.025):
        thr = float(np.quantile(op, q))
        sel = op >= thr
        if sel.sum() >= max(40, 0.04 * len(op)):
            prec = float(oy[sel].mean())
            gross = prec * tp_mult - (1 - prec) * sl_mult
            net = gross - float(oc[sel].mean())
            if net > best_net:
                best_net, best_gross, gate, gate_prec, gate_share = net, gross, thr, prec, float(sel.mean())
    top_q = op >= np.quantile(op, 0.75)
    cv_prec = float(oy[top_q].mean()) if top_q.sum() else float("nan")
    cv_lift = cv_prec - base
    avg_cost = float(oc[op >= gate].mean()) if (op >= gate).any() else 0.0

    print(f"\nWalk-forward OOS (meta-labeled): AUC={cv_auc:.3f} · "
          f"top-quartile precision={cv_prec*100:.1f}% (base {base*100:.1f}%, lift +{cv_lift*100:.1f}pts)")
    print(f"Breakeven win-rate (tp{tp_mult}/sl{sl_mult}) = {breakeven*100:.1f}%")
    print(f"Live gate p>={gate:.3f} -> trades ~{gate_share*100:.0f}% of setups · "
          f"OOS win {gate_prec*100:.1f}% · gross {best_gross:+.3f}R · "
          f"cost {avg_cost:.3f}R · NET {best_net:+.3f}R "
          f"({'PROFITABLE' if best_net > 0 else 'NOT profitable after costs'})")
    best_exp = best_net

    # Final model on all setup rows + the system's OWN resolved trades (folded
    # in with extra weight). This is the "learns from each trade" loop: real
    # entries the engine took, with their true outcomes, steer the live model.
    X_fin, y_fin = X.copy(), y.copy()
    w_fin = np.ones(len(X), dtype=float)
    own_n = 0
    try:
        from ..store import trade_memory
        ox, oy_ = trade_memory.training_rows(FEATURES)
        if ox:
            own_df = pd.DataFrame(ox)[FEATURES].astype(float).fillna(0.0)
            X_fin = pd.concat([X, own_df], ignore_index=True)
            y_fin = pd.concat([y, pd.Series(oy_, dtype=int)], ignore_index=True)
            JOURNAL_WEIGHT = 4.0  # own trades count 4x a historical bar
            w_fin = np.concatenate([w_fin, np.full(len(ox), JOURNAL_WEIGHT)])
            own_n = len(ox)
            print(f"Folded {own_n} of the engine's own resolved trades into the "
                  f"final fit (weight {JOURNAL_WEIGHT}x)")
    except Exception as e:
        print(f"(journal fold-in skipped: {e})")

    dfull = lgb.Dataset(X_fin, label=y_fin, weight=w_fin)
    final = lgb.train(params, dfull, num_boost_round=400)
    best = gate_prec

    imp = sorted(zip(FEATURES, final.feature_importance(importance_type="gain")),
                 key=lambda t: -t[1])
    print("\nTop features (gain):")
    for name, val in imp[:12]:
        print(f"  {name:<18}{val:10.0f}")

    _MODEL_DIR.mkdir(parents=True, exist_ok=True)
    final.save_model(str(_MODEL_DIR / "intraday_meta.txt"))
    meta = {
        "features": FEATURES, "interval": interval, "horizon": horizon,
        "tp_mult": tp_mult, "sl_mult": sl_mult, "rows": n,
        "meta_labeled": True, "setup_rate": round(setup_rate, 3),
        "base_win_rate": round(base, 4), "cv_auc": round(cv_auc, 4),
        "cv_precision_top": round(cv_prec, 4) if not np.isnan(cv_prec) else None,
        "cv_lift_top": round(cv_lift, 4) if not np.isnan(cv_lift) else None,
        "breakeven_win_rate": round(float(breakeven), 4),
        "gate_threshold": round(float(gate), 4), "gate_precision": round(float(gate_prec), 4),
        "gate_expectancy_R": round(float(best_exp), 4), "gate_trade_share": round(float(gate_share), 4),
        "gate_gross_R": round(float(best_gross), 4), "cost_bps": cost_bps,
        "avg_cost_R": round(float(avg_cost), 4),
        "own_trades_folded": own_n,
        "symbols": symbols, "trained_at": datetime.now(timezone.utc).isoformat(),
        "top_features": [{"name": n_, "gain": float(v)} for n_, v in imp[:15]],
    }
    (_MODEL_DIR / "intraday_meta.json").write_text(json.dumps(meta, indent=2))
    print(f"\nSaved model -> {_MODEL_DIR/'intraday_meta.txt'}")
    return meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default="", help="comma list; blank = default universe")
    ap.add_argument("--interval", default="5m")
    ap.add_argument("--days", type=int, default=45)
    ap.add_argument("--horizon", type=int, default=12)
    ap.add_argument("--tp", type=float, default=1.8)
    ap.add_argument("--sl", type=float, default=1.3)
    ap.add_argument("--cost-bps", type=float, default=15.0)
    args = ap.parse_args()

    syms = [s.strip().upper() for s in args.symbols.split(",") if s.strip()] \
        or DS.default_universe(args.interval)
    train(syms, args.interval, args.days, args.horizon, args.tp, args.sl, args.cost_bps)


if __name__ == "__main__":
    main()
