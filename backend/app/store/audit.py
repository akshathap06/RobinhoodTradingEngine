"""Append-only audit log (JSONL) for every decision and order.

Every analysis, risk check, and order attempt is recorded so you can replay
why the engine did what it did. Stored locally under backend/data/audit.jsonl.
"""
from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..config import REPO_ROOT

_AUDIT_FILE = REPO_ROOT / "backend" / "data" / "audit.jsonl"
_LOCK = threading.Lock()


def _ensure():
    _AUDIT_FILE.parent.mkdir(parents=True, exist_ok=True)


def record(event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    _ensure()
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "type": event_type,
        "payload": payload,
    }
    with _LOCK:
        with _AUDIT_FILE.open("a") as f:
            f.write(json.dumps(entry, default=str) + "\n")
    return entry


def tail(limit: int = 100) -> list[dict[str, Any]]:
    _ensure()
    if not _AUDIT_FILE.exists():
        return []
    with _AUDIT_FILE.open() as f:
        lines = f.readlines()
    out = []
    for line in lines[-limit:]:
        try:
            out.append(json.loads(line))
        except Exception:
            continue
    return list(reversed(out))
