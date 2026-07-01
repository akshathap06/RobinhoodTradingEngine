"""Trade memory — the system's long-term experience.

Every entry the engine takes (paper in dry-run, or live) is journaled with the
FULL feature snapshot the model saw at decision time, plus the rule score, the
model probability, and the risk bracket. When price later resolves the trade
(target hit, stop hit, or horizon timeout) we record the outcome and realized R.

This append-only journal is the ground truth of the system's own behavior. It
powers three forms of learning:
  1. Nightly retrain folds resolved trades back in as labeled examples (with
     extra weight) so the model learns from its ACTUAL setups + outcomes.
  2. An adaptive gate recalibrates from realized win-rate vs breakeven.
  3. Per-symbol / per-hour / per-score performance stats build a "playbook".

Stored as JSON Lines at backend/data/trade_journal.jsonl (one record per line)
so it is durable, appendable, and easy to inspect.
"""
from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from ..config import REPO_ROOT

_FILE = REPO_ROOT / "backend" / "data" / "trade_journal.jsonl"
_LOCK = threading.RLock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _read_all() -> list[dict]:
    if not _FILE.exists():
        return []
    out: list[dict] = []
    for line in _FILE.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception:
            continue
    return out


def _rewrite(records: list[dict]) -> None:
    _FILE.parent.mkdir(parents=True, exist_ok=True)
    _FILE.write_text("\n".join(json.dumps(r, default=str) for r in records) + ("\n" if records else ""))


def log_entry(symbol: str, interval: str, entry: float, stop: float, target: float,
              qty: float, atr: float, rule_score: int, ml_proba: Optional[float],
              gate: Optional[float], features: Optional[dict], live: bool,
              horizon: int = 16, extra: Optional[dict] = None) -> str:
    """Record a new open trade (paper or live). Returns the trade id.

    De-dupes: if an OPEN trade already exists for this symbol, we don't double
    log (one position per symbol at a time)."""
    risk = (entry - stop) if (entry and stop and entry > stop) else None
    with _LOCK:
        records = _read_all()
        for r in records:
            if r.get("symbol") == symbol.upper() and r.get("status") == "open":
                return r["id"]  # already tracking this position
        tid = uuid.uuid4().hex[:12]
        rec = {
            "id": tid, "symbol": symbol.upper(), "interval": interval,
            "ts_open": _now(), "entry": round(float(entry), 4),
            "stop": round(float(stop), 4), "target": round(float(target), 4),
            "risk": round(float(risk), 4) if risk else None,
            "qty": round(float(qty), 6), "atr": round(float(atr), 4) if atr else None,
            "rule_score": int(rule_score), "ml_proba": ml_proba, "gate": gate,
            "horizon": int(horizon), "features": features or {}, "live": bool(live),
            "status": "open", "ts_close": None, "exit_price": None,
            "realized_R": None, "bars_held": None, "exit_reason": None,
        }
        if extra:
            rec.update({k: v for k, v in extra.items() if k not in rec})
        with _FILE.open("a") as fh:
            fh.write(json.dumps(rec, default=str) + "\n")
        return tid


def open_trades() -> list[dict]:
    return [r for r in _read_all() if r.get("status") == "open"]


def resolve(tid: str, status: str, exit_price: float, realized_R: float,
            bars_held: int, exit_reason: str) -> None:
    with _LOCK:
        records = _read_all()
        for r in records:
            if r.get("id") == tid:
                r.update({
                    "status": status, "ts_close": _now(),
                    "exit_price": round(float(exit_price), 4),
                    "realized_R": round(float(realized_R), 4),
                    "bars_held": int(bars_held), "exit_reason": exit_reason,
                })
                break
        _rewrite(records)


def resolved_trades(live_only: bool = False) -> list[dict]:
    out = [r for r in _read_all()
           if r.get("status") in ("win", "loss", "timeout") and r.get("realized_R") is not None]
    if live_only:
        out = [r for r in out if r.get("live")]
    return out


# --------------------------------------------------------------------------- #
# Aggregate performance ("playbook")                                           #
# --------------------------------------------------------------------------- #
def _bucket_stats(rows: list[dict], key_fn) -> dict[str, dict]:
    groups: dict[str, list[dict]] = {}
    for r in rows:
        k = key_fn(r)
        if k is None:
            continue
        groups.setdefault(str(k), []).append(r)
    out = {}
    for k, rs in groups.items():
        rmults = [r["realized_R"] for r in rs]
        wins = sum(1 for r in rs if r["status"] == "win")
        out[k] = {
            "trades": len(rs),
            "win_rate": round(wins / len(rs), 3) if rs else 0.0,
            "expectancy_R": round(sum(rmults) / len(rmults), 4) if rmults else 0.0,
        }
    return out


def stats() -> dict[str, Any]:
    rows = resolved_trades()
    openc = len(open_trades())
    if not rows:
        return {"resolved": 0, "open": openc, "overall": None,
                "by_symbol": {}, "by_hour": {}, "by_score": {}, "recommended_gate": None}

    rmults = [r["realized_R"] for r in rows]
    wins = sum(1 for r in rows if r["status"] == "win")
    overall = {
        "trades": len(rows),
        "win_rate": round(wins / len(rows), 3),
        "expectancy_R": round(sum(rmults) / len(rmults), 4),
        "total_R": round(sum(rmults), 2),
        "live_trades": sum(1 for r in rows if r.get("live")),
    }

    def hour_of(r):
        try:
            from zoneinfo import ZoneInfo
            t = datetime.fromisoformat(r["ts_open"]).astimezone(ZoneInfo("America/New_York"))
            return f"{t.hour:02d}:00"
        except Exception:
            return None

    def score_bucket(r):
        p = r.get("ml_proba")
        if p is None:
            return None
        return f"{int(p*10)/10:.1f}-{int(p*10)/10+0.1:.1f}"

    # Recommended gate: the lowest ml_proba cutoff where realized win-rate clears
    # breakeven on a meaningful sample — i.e. learned from our OWN trades.
    rec_gate = _recommended_gate(rows)

    return {
        "resolved": len(rows), "open": openc, "overall": overall,
        "by_symbol": _bucket_stats(rows, lambda r: r.get("symbol")),
        "by_hour": _bucket_stats(rows, hour_of),
        "by_score": _bucket_stats(rows, score_bucket),
        "recommended_gate": rec_gate,
    }


def training_rows(features: list[str]) -> tuple[list[dict], list[int]]:
    """Resolved own-trades as supervised examples for retraining.

    Label follows the same meta-label convention as the historical dataset:
    1 = target hit before stop (win), 0 = stop/timeout. Only rows with a full
    feature snapshot are usable."""
    X: list[dict] = []
    y: list[int] = []
    for r in resolved_trades():
        snap = r.get("features") or {}
        if not snap or not all(k in snap for k in features):
            continue
        X.append({k: float(snap.get(k, 0.0) or 0.0) for k in features})
        y.append(1 if r.get("status") == "win" else 0)
    return X, y


def _recommended_gate(rows: list[dict], min_trades: int = 25) -> Optional[float]:
    """Lowest p-cutoff whose realized trades clear their breakeven win-rate."""
    usable = [r for r in rows if r.get("ml_proba") is not None and r.get("risk")]
    if len(usable) < min_trades:
        return None
    # breakeven from the bracket actually used (target/stop distances)
    def breakeven(r):
        up = abs(r["target"] - r["entry"]); dn = abs(r["entry"] - r["stop"])
        return dn / (up + dn) if (up + dn) > 0 else 0.5
    best = None
    for cut in [x / 100 for x in range(40, 81, 2)]:
        sel = [r for r in usable if r["ml_proba"] >= cut]
        if len(sel) < min_trades:
            continue
        wr = sum(1 for r in sel if r["status"] == "win") / len(sel)
        be = sum(breakeven(r) for r in sel) / len(sel)
        if wr >= be:
            best = cut
            break
    return best
