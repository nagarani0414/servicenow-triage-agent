"""Weighted workload scoring for assignment decisions.

score(user) = sum of task weights over their open work.
Lower is better. Members at the high-priority cap are skipped entirely.

Tune PRIORITY_WEIGHT from your own history (see PROMPTS.md step 5) —
weights below are starting points, not truth.
"""
from __future__ import annotations

from ..config import settings
from ..models import WorkItem

PRIORITY_WEIGHT = {"1": 10.0, "2": 5.0, "3": 2.0, "4": 1.0}
SCTASK_WEIGHT = 2.0
IN_PROGRESS_MULTIPLIER = 1.25  # actively-worked tickets weigh more


def weight_of(item: WorkItem) -> float:
    if item.kind == "sctask":
        return SCTASK_WEIGHT
    base = PRIORITY_WEIGHT.get(item.priority, 1.0)
    if item.state.lower() in ("in progress", "on hold"):
        base *= IN_PROGRESS_MULTIPLIER
    return base


def pick_assignee(open_work: dict[str, list[WorkItem]],
                 members: list[str],
                 high_priority_cap: int | None = None
                 ) -> tuple[str | None, dict[str, float], str]:
    """Weighted scoring across a whole assignment group.

    Returns (assignee_sys_id | None, scores, reasoning)."""
    cap = high_priority_cap if high_priority_cap is not None \
        else settings.max_active_p1_p2_per_person
    scores: dict[str, float] = {}
    for user in members:
        items = open_work.get(user, [])
        hp = sum(1 for i in items if i.kind == "incident" and i.priority in ("1", "2"))
        if hp >= cap:
            continue  # at cap — skip, don't pile on
        scores[user] = round(sum(weight_of(i) for i in items), 1)
    if not scores:
        return None, {}, "No eligible members (all at high-priority cap or group empty)."
    best = min(scores, key=scores.get)
    reasoning = (f"{best} has the lowest weighted load "
                 f"({scores[best]} pts across {len(open_work.get(best, []))} open items).")
    return best, scores, reasoning


def pick_balanced_assignee(open_work: dict[str, list[WorkItem]],
                           pool: list[str]
                           ) -> tuple[str | None, dict[str, int], str]:
    """Count-based balancing within a small per-app pool.

    Assigns to the pool member with the fewest currently-assigned open
    items (incidents + SCTASKs). Ties break toward fewer high-priority
    incidents, then pool order (stable).

    Returns (assignee_sys_id | None, counts, reasoning).
    """
    if not pool:
        return None, {}, "Assignee pool is empty — falling back to group scoring."
    counts = {u: len(open_work.get(u, [])) for u in pool}

    def _sort_key(u: str):
        hp = sum(1 for i in open_work.get(u, [])
                 if i.kind == "incident" and i.priority in ("1", "2"))
        return (counts[u], hp)

    best = min(pool, key=_sort_key)
    reasoning = (f"{best} has the fewest open items in the pool "
                 f"({counts[best]} assigned).")
    return best, counts, reasoning
