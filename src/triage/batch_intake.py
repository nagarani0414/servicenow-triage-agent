"""Control-M failure intake: a failed batch job becomes a routed incident.

The CTM failure event is turned into an incident payload with the
Project Name / Service Offering labels injected into the description —
so the normal routing pipeline (offering + project -> person, workload
check, policy) assigns it exactly like a hand-filed incident.

The app -> project/offering labels come from config/routing.json
("batch_mapping"). Creation goes through the Table API only when not in
dry-run; the plan is always returned either way.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class BatchIncidentPlan:
    blocked: bool = False
    blocked_reason: str = ""
    fields: dict = field(default_factory=dict)


def build_batch_incident(job_name: str,
                         app: str,
                         batch_mapping: dict,
                         detail: str = "") -> BatchIncidentPlan:
    mapping = (batch_mapping or {}).get((app or "").lower())
    if not mapping or not mapping.get("project_name"):
        return BatchIncidentPlan(
            blocked=True,
            blocked_reason=(f"No batch_mapping for app {app!r} in "
                            f"config/routing.json — add its project_name "
                            f"and service_offering first."))
    project = mapping["project_name"]
    offering = mapping.get("service_offering", "")
    description = (f"Project Name: {project}\n"
                   f"Service Offering: {offering}\n"
                   f"Control-M job failed: {job_name}\n{detail}").strip()
    return BatchIncidentPlan(fields={
        "short_description": f"Control-M job failure: {job_name} ({app})",
        "description": description,
        "urgency": "2",
        "impact": "2",
        "comments": f"Auto-created by triage agent from a Control-M "
                    f"failure event for job {job_name}.",
    })
