"""Load the trained meta-labeler and score p(success) for the latest bar.

Used live by the intraday engine to GATE trades: only take a long when the
model's probability of the target-before-stop outcome clears a threshold.
Gracefully no-ops (returns None) when no model is trained yet, so the rules
engine keeps working on day one.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from .features import FEATURES

_MODEL_DIR = Path(__file__).resolve().parents[2] / "data" / "models"
_MODEL_PATH = _MODEL_DIR / "intraday_meta.txt"
_META_PATH = _MODEL_DIR / "intraday_meta.json"

_booster = None
_meta: dict = {}
_loaded = False


def _load():
    global _booster, _meta, _loaded
    _loaded = True
    if not _MODEL_PATH.exists():
        return
    try:
        import lightgbm as lgb
        _booster = lgb.Booster(model_file=str(_MODEL_PATH))
        if _META_PATH.exists():
            _meta = json.loads(_META_PATH.read_text())
    except Exception:
        _booster = None


def is_available() -> bool:
    if not _loaded:
        _load()
    return _booster is not None


def metadata() -> dict:
    if not _loaded:
        _load()
    return dict(_meta)


def reload():
    """Force a reload after retraining."""
    global _loaded
    _loaded = False
    _load()


def gate_threshold() -> Optional[float]:
    """The probability cutoff (chosen at train time) above which a long is favored."""
    if not _loaded:
        _load()
    g = _meta.get("gate_threshold")
    return float(g) if g is not None else None


def effective_gate() -> Optional[float]:
    """Stricter of the trained gate and the gate LEARNED from our own trades.

    As the journal accumulates resolved trades, trade_memory recommends the
    lowest probability cutoff whose realized win-rate clears breakeven. We take
    the max so the live bar only rises with evidence — the system literally
    tightens itself based on how its own trades performed."""
    trained = gate_threshold()
    try:
        from ..store import trade_memory
        rec = trade_memory.stats().get("recommended_gate")
    except Exception:
        rec = None
    candidates = [g for g in (trained, rec) if g is not None]
    return max(candidates) if candidates else None


def predict_proba(feature_row: dict) -> Optional[float]:
    """Probability the long hits target before stop. None if no model."""
    if not is_available():
        return None
    try:
        feats = _meta.get("features", FEATURES)
        x = [[float(feature_row.get(k, 0.0) or 0.0) for k in feats]]
        p = _booster.predict(x)[0]
        return float(p)
    except Exception:
        return None
