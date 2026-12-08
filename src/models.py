"""Shared data shapes passed between the clients, triage engine, and webhook."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class IncidentRef:
    number: str
    sys_id: str
    short_description: str = ""
    description: str = ""
    priority: str = "4"          # ServiceNow priority: 1 (highest) .. 4
    state: str = ""
    cmdb_ci: str = ""            # CI display name
    assignment_group: str = ""   # sys_id, "" if unassigned
    assigned_to: str = ""        # sys_id, "" if unassigned
    app_name: str = ""           # resolved by triage/app_mapper


@dataclass
class CorrelatedSignal:
    source: str                  # "dynatrace" | "control-m" | "servicenow"
    summary: str


@dataclass
class Enrichment:
    incident_number: str
    suspected_cause: str
    signals: list[CorrelatedSignal] = field(default_factory=list)
    suggested_group: str = ""    # assignment group sys_id
    confidence: float = 0.0      # 0..1
    work_note: str = ""          # rendered note posted to the incident


@dataclass
class WorkItem:
    id: str                      # e.g. INC0012345
    kind: str                    # "incident" | "sctask"
    priority: str                # incidents only
    state: str
