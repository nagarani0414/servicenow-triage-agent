"""Priority validation: does the filed priority match the content?

Advisory only — it suggests, never silently changes the record.

- PROD offering + outage language ("down", "outage", "unavailable",
  "all users", "cannot access", ...) suggests at least P2.
- Severe language ("complete outage", "data loss", "security breach",
  "patient safety") suggests P1.
- A P1/P2 with no supporting signal is flagged for review, not downgraded.
"""
from __future__ import annotations

from dataclasses import dataclass, field

_P1_SIGNALS = ("complete outage", "total outage", "data loss",
               "security breach", "patient safety", "ransomware",
               "system down", "production down")
_P2_SIGNALS = ("outage", "down", "unavailable", "all users",
               "cannot access", "can't access", "unable to login",
               "cannot login", "degraded", "failing", "errors for all")


@dataclass
class PriorityAdvice:
    filed: str
    suggested: str
    reasons: list[str] = field(default_factory=list)

    @property
    def mismatch(self) -> bool:
        return self.suggested != self.filed


def validate_priority(priority: str, offering: str, text: str) -> PriorityAdvice:
    filed = (priority or "4").strip()
    t = (text or "").lower()
    is_prod = (offering or "").lower().endswith("prod")
    reasons: list[str] = []
    suggested = filed

    p1_hits = [s for s in _P1_SIGNALS if s in t]
    p2_hits = [s for s in _P2_SIGNALS if s in t]
    if p1_hits:
        suggested = "1"
        reasons.append(f"Severe signal(s) in description: {', '.join(p1_hits)}")
    elif p2_hits and is_prod:
        if filed in ("3", "4"):
            suggested = "2"
        reasons.append(f"PROD offering with outage signal(s): "
                       f"{', '.join(p2_hits)}")
    elif p2_hits:
        reasons.append(f"Outage signal(s) present ({', '.join(p2_hits)}) "
                       f"but offering is not PROD — priority left as filed")

    if filed in ("1", "2") and not p1_hits and not p2_hits:
        reasons.append("High priority filed with no outage signal in the "
                       "description — worth a second look (not downgraded)")
    return PriorityAdvice(filed=filed, suggested=suggested, reasons=reasons)
