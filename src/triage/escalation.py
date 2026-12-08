"""Ack timeout + escalation: assignments nobody picked up get re-routed.

An assignment counts as acknowledged once the record leaves the "New"
state. If it is still New past its priority's ack window, plan an
escalation: re-route to the next candidate, excluding the current
assignee. Planning only — applying the change stays with the caller
(and with DRY_RUN / human approval in production).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from ..models import WorkItem
from .routing import RoutingDecision, route_assignment

# Minutes allowed before an unacknowledged assignment escalates.
ACK_WINDOWS_MINUTES = {"1": 15, "2": 30, "3": 120, "4": 240}
NEW_STATES = {"1", "new", "New", ""}


@dataclass
class UnackedAssignment:
    number: str
    sys_id: str
    assignee: str
    priority: str
    assigned_at: str
    minutes_waiting: float


def _parse_ts(value: str) -> datetime:
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def find_unacknowledged(assignments: list[dict],
                        now: datetime | None = None,
                        windows: dict[str, int] | None = None
                        ) -> list[UnackedAssignment]:
    """Assignments still in New state past their ack window.

    Each assignment dict: number, sys_id, assignee, assigned_at (ISO),
    state, priority.
    """
    now = now or datetime.now(timezone.utc)
    windows = windows or ACK_WINDOWS_MINUTES
    out: list[UnackedAssignment] = []
    for a in assignments:
        if str(a.get("state", "")) not in NEW_STATES:
            continue  # any movement = acknowledged
        try:
            waited = (now - _parse_ts(a.get("assigned_at", ""))).total_seconds() / 60
        except (ValueError, TypeError):
            continue
        window = windows.get(str(a.get("priority", "4")), 240)
        if waited > window:
            out.append(UnackedAssignment(
                number=a.get("number", ""), sys_id=a.get("sys_id", ""),
                assignee=a.get("assignee", ""),
                priority=str(a.get("priority", "4")),
                assigned_at=a.get("assigned_at", ""),
                minutes_waiting=round(waited, 1)))
    return out


def plan_escalation(item: UnackedAssignment,
                    record_type: str,
                    app: str,
                    description: str,
                    open_work: dict[str, list[WorkItem]] | None = None
                    ) -> RoutingDecision:
    """Re-route excluding the person who didn't acknowledge."""
    return route_assignment(record_type, app, description, open_work or {},
                            exclude={item.assignee})
