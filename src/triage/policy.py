"""Assignment policy: load caps, availability, on-call preference.

Applied to a routing rule's candidate list BEFORE the balanced pick:

1. Availability — people on PTO (today listed under their name in the
   policy's pto map) or in the unavailable list are skipped.
2. Load cap — people at max_total_open open items are skipped; people at
   max_high_priority open P1/P2s are skipped for new P1/P2 work.
3. On-call preference — for PROD offerings, the app's on-call person
   (when eligible) takes the record ahead of balancing.

Policy comes from config/routing.json ("limits", "availability",
"on_call"). Null limits mean no cap. Every skip is reported with a reason
so decisions stay auditable.
"""
from __future__ import annotations

from ..models import WorkItem

DEFAULT_POLICY: dict = {
    "max_total_open": None,
    "max_high_priority": None,
    "pto": {},          # display name -> ["YYYY-MM-DD", ...]
    "unavailable": [],  # display names / ids currently unavailable
    "on_call": {},      # app -> display name / id
    "runbooks": {},     # app -> runbook URL
    "batch_mapping": {},  # app -> {"project_name": ..., "service_offering": ...}
}


def _high_priority_count(items: list[WorkItem]) -> int:
    return sum(1 for i in items
               if i.kind == "incident" and i.priority in ("1", "2"))


def apply_policy(candidates: list[str],
                 open_work: dict[str, list[WorkItem]],
                 policy: dict,
                 *,
                 app: str = "",
                 offering: str = "",
                 priority: str = "4",
                 today: str = "",
                 name_of=lambda ident: ident,
                 ) -> tuple[list[str], dict[str, str], str]:
    """Returns (eligible_candidates, skipped {id: reason}, note)."""
    skipped: dict[str, str] = {}
    pto = policy.get("pto") or {}
    unavailable = {str(u).lower() for u in (policy.get("unavailable") or [])}
    max_total = policy.get("max_total_open")
    max_hp = policy.get("max_high_priority")

    eligible: list[str] = []
    for cand in candidates:
        name = name_of(cand)
        if today and today in (pto.get(name) or []):
            skipped[cand] = f"{name} is on PTO on {today}"
            continue
        if cand.lower() in unavailable or name.lower() in unavailable:
            skipped[cand] = f"{name} is marked unavailable"
            continue
        items = open_work.get(cand, [])
        if max_total is not None and len(items) >= max_total:
            skipped[cand] = (f"{name} is at the load cap "
                             f"({len(items)}/{max_total} open)")
            continue
        if (max_hp is not None and priority in ("1", "2")
                and _high_priority_count(items) >= max_hp):
            skipped[cand] = (f"{name} is at the high-priority cap "
                             f"({_high_priority_count(items)}/{max_hp} P1/P2)")
            continue
        eligible.append(cand)

    note = ""
    on_call = (policy.get("on_call") or {}).get(app, "")
    if on_call and offering.endswith("prod") and eligible:
        match = [c for c in eligible
                 if c == on_call or name_of(c) == on_call]
        if match:
            eligible = match[:1]
            note = f"On-call preference for PROD: {name_of(eligible[0])}."
    return eligible, skipped, note
