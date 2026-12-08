"""Record-type routing: who should get a record, by type.

Rules (keys normalized lowercase):

- incident : by Service Offering + Project Name parsed from the description
- inctask  : by Service Offering + Project Name (its OWN table — different
             people from incidents even for the same offering/project)
- change   : by Project Name only
- sctask   : a separate per-app pool — a different set of individuals from
             the incident pool for the same app

People are captured in config/routing.json (project details + service
offering + individual names/sys_ids) and loaded into the tables below at
import — edit the JSON, not this file. For offering/project tables, "" in
a key is a wildcard ("*" in the JSON). Lookup order for incidents and
incident tasks: (offering, project) -> (offering, "") -> ("", project).
If no rule matches, incidents / inctasks / changes fall back to the per-app
incident pool (APP_ASSIGNEE_POOL); sctasks do not — they stay unassigned
rather than leaking into the incident pool.

When a rule names several people, the assignee is whoever has the fewest
currently-assigned open items (pick_balanced_assignee).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from ..models import WorkItem
from .app_mapper import APP_ASSIGNEE_POOL as _BASE_APP_POOL
from .app_mapper import APP_ASSIGNMENT_MAP
from .description_parser import extract_routing_fields
from .policy import DEFAULT_POLICY, apply_policy
from .workload import pick_balanced_assignee

# (service_offering, project_name) -> user sys_ids. "" = wildcard.
INCIDENT_ROUTING: dict[tuple[str, str], list[str]] = {}
INCTASK_ROUTING: dict[tuple[str, str], list[str]] = {}

# project_name -> user sys_ids (change requests route on project only).
CHANGE_ROUTING: dict[str, list[str]] = {}

# project_name -> approver ids (approvals route on project only).
APPROVAL_ROUTING: dict[str, list[str]] = {}

# Policy from routing.json: load caps, PTO/unavailable, on-call, runbooks,
# batch mapping. See triage/policy.py.
POLICY: dict = dict(DEFAULT_POLICY)

# Per-app SCTASK pool: a DIFFERENT set of individuals from APP_ASSIGNEE_POOL.
SCTASK_POOL: dict[str, list[str]] = {app: [] for app in APP_ASSIGNMENT_MAP}

# Fallback per-app incident pool (JSON app_pools merge over app_mapper's).
APP_ASSIGNEE_POOL: dict[str, list[str]] = dict(_BASE_APP_POOL)

# assignee id -> display name, from the JSON's "name" fields.
NAME_MAP: dict[str, str] = {}

CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "routing.json"


def _norm_key(value: str | None) -> str:
    v = (value or "").strip().lower()
    return "" if v == "*" else v


def _assignee_id(entry) -> str:
    """An assignee entry is {"name": ..., "sys_id": ...} (or a bare string).
    The sys_id is the id when present; otherwise the name is the id."""
    if isinstance(entry, str):
        return entry.strip()
    return (entry.get("sys_id") or entry.get("name") or "").strip()


def _register_names(entries) -> None:
    for e in entries or []:
        if isinstance(e, dict) and e.get("name"):
            ident = _assignee_id(e)
            if ident:
                NAME_MAP[ident] = e["name"]


def _ids(entries) -> list[str]:
    _register_names(entries)
    return [i for i in (_assignee_id(e) for e in entries or []) if i]


def load_routing_config(path: str | Path | None = None) -> dict:
    """Parse routing.json into routing tables (merged over the defaults)."""
    p = Path(path) if path else CONFIG_PATH
    data = json.loads(p.read_text(encoding="utf-8"))

    def _offering_project(rows) -> dict[tuple[str, str], list[str]]:
        table: dict[tuple[str, str], list[str]] = {}
        for row in rows or []:
            key = (_norm_key(row.get("service_offering")),
                   _norm_key(row.get("project_name")))
            ids = _ids(row.get("assignees"))
            if ids:
                table[key] = ids
        return table

    changes: dict[str, list[str]] = {}
    for row in data.get("changes") or []:
        ids = _ids(row.get("assignees"))
        if ids:
            changes[_norm_key(row.get("project_name"))] = ids

    approvals: dict[str, list[str]] = {}
    for row in data.get("approvals") or []:
        ids = _ids(row.get("assignees"))
        if ids:
            approvals[_norm_key(row.get("project_name"))] = ids

    policy = dict(DEFAULT_POLICY)
    limits = data.get("limits") or {}
    policy["max_total_open"] = limits.get("max_total_open")
    policy["max_high_priority"] = limits.get("max_high_priority")
    availability = data.get("availability") or {}
    policy["pto"] = availability.get("pto") or {}
    policy["unavailable"] = availability.get("unavailable") or []
    policy["on_call"] = {_norm_key(k): v
                         for k, v in (data.get("on_call") or {}).items()}
    policy["runbooks"] = {_norm_key(k): v
                          for k, v in (data.get("runbooks") or {}).items()}
    policy["batch_mapping"] = {
        _norm_key(k): v for k, v in (data.get("batch_mapping") or {}).items()}

    sctask_pools = {app: list(v) for app, v in SCTASK_POOL.items()}
    for app, people in (data.get("sctask_pools") or {}).items():
        sctask_pools[_norm_key(app)] = _ids(people)

    app_pools = {app: list(v) for app, v in APP_ASSIGNEE_POOL.items()}
    for app, people in (data.get("app_pools") or {}).items():
        app_pools[_norm_key(app)] = _ids(people)

    return {"incident_routing": _offering_project(data.get("incidents")),
            "inctask_routing": _offering_project(data.get("incident_tasks")),
            "change_routing": changes,
            "approval_routing": approvals,
            "policy": policy,
            "sctask_pools": sctask_pools,
            "app_pools": app_pools}


def _apply_config() -> None:
    """Load config/routing.json over the defaults; missing file = defaults."""
    global INCIDENT_ROUTING, INCTASK_ROUTING, CHANGE_ROUTING
    global APPROVAL_ROUTING, POLICY, SCTASK_POOL, APP_ASSIGNEE_POOL
    try:
        tables = load_routing_config()
    except (FileNotFoundError, json.JSONDecodeError):
        return
    if tables["incident_routing"]:
        INCIDENT_ROUTING = tables["incident_routing"]
    if tables["inctask_routing"]:
        INCTASK_ROUTING = tables["inctask_routing"]
    if tables["change_routing"]:
        CHANGE_ROUTING = tables["change_routing"]
    if tables["approval_routing"]:
        APPROVAL_ROUTING = tables["approval_routing"]
    POLICY = tables["policy"]
    SCTASK_POOL = tables["sctask_pools"]
    APP_ASSIGNEE_POOL = tables["app_pools"]


_apply_config()

_RECORD_TYPES = {
    "incident": "incident", "inc": "incident",
    "inctask": "inctask", "incident_task": "inctask",
    "incident task": "inctask",
    "change": "change", "change_request": "change",
    "change request": "change", "chg": "change",
    "ctask": "ctask", "change_task": "ctask", "change task": "ctask",
    "approval": "approval", "approver": "approval",
    "sctask": "sctask", "sc_task": "sctask", "catalog task": "sctask",
}


@dataclass
class RoutingDecision:
    assignee: str | None = None
    assignee_name: str = ""      # display name from routing.json, if known
    candidates: list[str] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    skipped: dict[str, str] = field(default_factory=dict)  # policy skips
    runbook: str = ""            # runbook URL for the app, if configured
    matched_rule: str = "none"   # e.g. "incident: offering+project"
    project: str = ""
    offering: str = ""
    reasoning: str = ""


def _lookup_offering_project(table: dict[tuple[str, str], list[str]],
                             offering: str, project: str
                             ) -> tuple[list[str], str]:
    """Returns (candidates, which-key-matched)."""
    if offering and project and table.get((offering, project)):
        return table[(offering, project)], "offering+project"
    if offering and table.get((offering, "")):
        return table[(offering, "")], "offering"
    if project and table.get(("", project)):
        return table[("", project)], "project"
    return [], ""


def route_assignment(record_type: str,
                     app_name: str,
                     description: str,
                     open_work: dict[str, list[WorkItem]] | None = None,
                     *,
                     priority: str = "4",
                     exclude: set[str] | None = None,
                     today: str | None = None
                     ) -> RoutingDecision:
    """Recommend an assignee for a record. Recommend-only: writes nothing.

    After the rule resolves candidates, policy is applied (PTO /
    unavailable, load caps, on-call preference for PROD) and the pick is
    balanced by current open count. `exclude` removes specific people
    (used by escalation re-routing).
    """
    open_work = open_work or {}
    rtype = _RECORD_TYPES.get((record_type or "").strip().lower())
    if rtype is None:
        return RoutingDecision(reasoning=f"Unknown record type: {record_type!r}")

    project, offering = extract_routing_fields(description or "")
    decision = RoutingDecision(project=project, offering=offering)
    decision.runbook = (POLICY.get("runbooks") or {}).get(app_name, "")
    candidates: list[str] = []
    matched = ""

    if rtype in ("incident", "inctask"):
        table = INCIDENT_ROUTING if rtype == "incident" else INCTASK_ROUTING
        candidates, matched = _lookup_offering_project(table, offering, project)
        if candidates:
            decision.matched_rule = f"{rtype}: {matched}"
    elif rtype in ("change", "ctask"):
        if project and CHANGE_ROUTING.get(project):
            candidates = CHANGE_ROUTING[project]
            decision.matched_rule = f"{rtype}: project"
    elif rtype == "approval":
        if project and APPROVAL_ROUTING.get(project):
            candidates = APPROVAL_ROUTING[project]
            decision.matched_rule = "approval: project"
    elif rtype == "sctask":
        candidates = SCTASK_POOL.get(app_name, [])
        if candidates:
            decision.matched_rule = "sctask: app pool"

    if not candidates and rtype != "sctask":
        # Fall back to the per-app incident pool (never for sctasks — they
        # have their own people and stay unassigned if that pool is empty).
        candidates = APP_ASSIGNEE_POOL.get(app_name, [])
        if candidates:
            decision.matched_rule = "fallback: app pool"

    if exclude:
        candidates = [c for c in candidates if c not in exclude]

    if not candidates:
        decision.reasoning = (f"No routing rule matched {rtype} "
                              f"(app={app_name!r}, project={project!r}, "
                              f"offering={offering!r}) and no fallback pool "
                              f"is configured.")
        return decision

    eligible, skipped, policy_note = apply_policy(
        candidates, open_work, POLICY, app=app_name, offering=offering,
        priority=priority, today=today or date.today().isoformat(),
        name_of=lambda ident: NAME_MAP.get(ident, ident))
    decision.skipped = skipped
    if not eligible:
        decision.candidates = candidates
        decision.reasoning = (f"All {len(candidates)} candidate(s) for "
                              f"{rtype} were skipped by policy: "
                              + "; ".join(skipped.values()))
        return decision

    assignee, counts, reasoning = pick_balanced_assignee(open_work, eligible)
    decision.assignee = assignee
    decision.assignee_name = NAME_MAP.get(assignee or "", "")
    decision.candidates = eligible
    decision.counts = counts
    decision.reasoning = f"[{decision.matched_rule}] {reasoning}"
    if policy_note:
        decision.reasoning += f" {policy_note}"
    if skipped:
        decision.reasoning += (f" Skipped: "
                               + "; ".join(skipped.values()) + ".")
    return decision
