"""Append-only assignment log (JSONL) — the audit trail.

Every assignment decision (and escalation) is appended here. This log is
what powers escalation checks, override detection, the queue digest, and
the weekly/monthly allocation reports. One JSON object per line:

    {"ts": "...", "kind": "assignment", "number": "INC...", "record_type":
     "incident", "app": "...", "project": "...", "offering": "...",
     "assignee": "...", "matched_rule": "...", "counts": {...}}

Path: data/assignment_log.jsonl at the repo root (override with the
TRIAGE_ASSIGNMENT_LOG env var).
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

LOG_PATH = Path(os.environ.get(
    "TRIAGE_ASSIGNMENT_LOG",
    str(Path(__file__).resolve().parents[2] / "data" / "assignment_log.jsonl")))


def log_event(entry: dict, path: Path | None = None) -> dict:
    """Append one event; stamps ts when absent. Returns the stored entry."""
    p = path or LOG_PATH
    entry = {"ts": datetime.now(timezone.utc).isoformat(), **entry}
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")
    return entry


def read_log(path: Path | None = None) -> list[dict]:
    """All logged events, oldest first. Missing file = empty log."""
    p = path or LOG_PATH
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return out
