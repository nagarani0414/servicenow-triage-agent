"""Create and assign ServiceNow requests from inside the corporate network.

This is the module offered after the Devin question: Devin has no native
ServiceNow connector, and ticket text sent into a Devin session leaves the
network (Devin's brain stays in Cognition's cloud). So the create-and-assign
calls live here, in the in-network FastAPI agent — Devin or Copilot may
*build* this module, but execution stays inside Centene's network.

Route (the only supported one):
  1. Order a catalog item via the Service Catalog API (`order_now`) — this
     creates the REQ → RITM → SCTASK chain with catalog workflow and
     approvals. Raw `sc_request` rows via the Table API are never created:
     they bypass workflow and approvals.
  2. Assignment lands on the SCTASK(s), not the REQ — the REQ itself is
     often not assigned to a group. The owning group comes from the same
     app → assignment-group map the triage engine uses
     (`triage/app_mapper.py`); fill in real sys_ids there.

Safety: dry-run is the default, inherited from `settings.dry_run`. In
dry-run mode nothing is ordered and nothing is patched — the plan is
returned so it can be reviewed first. Live mode also requires the scoped
OAuth service account (`sn_request_write` role) configured in
`servicenow_config/oauth_setup.md`.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

from ..config import settings
from .app_mapper import APP_ASSIGNMENT_MAP, DEFAULT_GROUP

log = logging.getLogger("triage-agent")


@dataclass
class RequestCreationPlan:
    app: str
    catalog_item_sys_id: str
    assignment_group: str = ""       # sys_id resolved from the app map
    variables: dict = field(default_factory=dict)
    requested_for: str = ""          # user sys_id, "" = the service account
    blocked_reason: str = ""         # non-empty = do not execute

    @property
    def blocked(self) -> bool:
        return bool(self.blocked_reason)


@dataclass
class CreatedRequest:
    action: str                      # "dry-run" | "created" | "created-assignment-pending"
    request_number: str = ""
    request_sys_id: str = ""
    task_numbers: list[str] = field(default_factory=list)
    assignment_group: str = ""
    note: str = ""


def resolve_request_group(app: str) -> str:
    """Owning assignment group for an app, same map as incident triage."""
    return APP_ASSIGNMENT_MAP.get(app, "") or DEFAULT_GROUP


def build_plan(app: str, catalog_item_sys_id: str, variables: dict | None = None,
               requested_for: str = "") -> RequestCreationPlan:
    """Validate everything that can be checked before touching ServiceNow."""
    plan = RequestCreationPlan(
        app=app, catalog_item_sys_id=catalog_item_sys_id,
        variables=dict(variables or {}), requested_for=requested_for)
    if not catalog_item_sys_id:
        plan.blocked_reason = ("no catalog item sys_id given — pass the "
                               "catalog item to order (sys_id from the "
                               "sc_cat_item table)")
    elif not resolve_request_group(app):
        plan.blocked_reason = (f"no assignment group configured for app "
                               f"'{app}' — fill in APP_ASSIGNMENT_MAP in "
                               f"src/triage/app_mapper.py")
    else:
        plan.assignment_group = resolve_request_group(app)
    return plan


def create_request(client, plan: RequestCreationPlan,
                   dry_run: bool | None = None) -> CreatedRequest:
    """Execute a plan. `client` is a ServiceNowClient (duck-typed in tests).

    Dry-run (default): returns the plan with no HTTP calls at all.
    Live: orders the catalog item, then patches each SCTASK's
    assignment_group to the resolved group. If no SCTASK exists yet
    (workflow still running), the request is returned as
    "created-assignment-pending" so the caller can re-check / retry
    assignment rather than silently assuming it landed.
    """
    if plan.blocked:
        raise ValueError(plan.blocked_reason)
    if dry_run is None:
        dry_run = settings.dry_run
    if dry_run:
        log.info("DRY RUN — would order catalog item %s for app %s, "
                 "assign SCTASKs to group %s, variables=%s",
                 plan.catalog_item_sys_id, plan.app,
                 plan.assignment_group, plan.variables)
        return CreatedRequest(action="dry-run",
                              assignment_group=plan.assignment_group,
                              note="dry-run: nothing ordered, nothing assigned")

    result = client.order_catalog_item(plan.catalog_item_sys_id,
                                       plan.variables, plan.requested_for)
    request_sys_id = result.get("sys_id", "")
    request_number = result.get("number", "") or result.get("request_number", "")
    tasks = client.get_request_tasks(request_sys_id) if request_sys_id else []
    task_numbers = [t.get("number", "") for t in tasks if t.get("number")]
    if not tasks:
        log.warning("Request %s created but no SCTASK found yet — "
                    "assignment pending (workflow may still be running)",
                    request_number or request_sys_id)
        return CreatedRequest(action="created-assignment-pending",
                              request_number=request_number,
                              request_sys_id=request_sys_id,
                              assignment_group=plan.assignment_group,
                              note="request created; no SCTASK found yet — "
                                   "re-check and assign once tasks exist")
    for task in tasks:
        client.update_sc_task(task["sys_id"],
                              {"assignment_group": plan.assignment_group})
    log.info("Request %s created; %d SCTASK(s) assigned to group %s",
             request_number or request_sys_id, len(tasks),
             plan.assignment_group)
    return CreatedRequest(action="created", request_number=request_number,
                          request_sys_id=request_sys_id,
                          task_numbers=task_numbers,
                          assignment_group=plan.assignment_group)
