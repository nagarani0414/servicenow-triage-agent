"""FastAPI entrypoint.

ServiceNow calls POST /api/v1/incident-event on incident create/update
(see servicenow_config/). The agent enriches, optionally assigns, and
always reports what it did. DRY_RUN=true (default) changes nothing.
"""
from __future__ import annotations

import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from ..config import settings
from ..clients.controlm import ControlMClient
from ..clients.dynatrace import DynatraceClient
from ..clients.servicenow import ServiceNowClient
from ..triage.enricher import enrich
from ..triage.assignment_log import log_event, read_log
from ..triage.batch_intake import build_batch_incident
from ..triage.escalation import find_unacknowledged, plan_escalation
from ..triage.priority import validate_priority
from ..triage.reports import build_report
from ..triage.request_creation import build_plan, create_request
from ..triage.routing import POLICY, route_assignment
from ..triage.storm import detect_storms
from ..triage.workload import pick_assignee

log = logging.getLogger("triage-agent")
logging.basicConfig(level=settings.log_level.upper())

app = FastAPI(title="Incident Triage Agent")


class IncidentEvent(BaseModel):
    number: str
    sys_id: str
    event: str = "created"  # created | updated


class CreateRequestBody(BaseModel):
    app: str                               # e.g. "portico"
    catalog_item_sys_id: str               # sc_cat_item sys_id to order
    variables: dict = {}                   # catalog item variables
    requested_for: str = ""                # user sys_id, "" = service account


class RouteAssignmentBody(BaseModel):
    record_type: str        # incident | inctask | change | ctask | approval | sctask
    app: str = ""           # resolved app name, e.g. "portico"
    description: str = ""   # full description text (labels are parsed)
    short_description: str = ""
    priority: str = "4"     # filed priority, for policy caps + advice
    assignment_group: str = ""  # optional; used only for workload counts


class ControlMFailureBody(BaseModel):
    job_name: str
    app: str                # e.g. "batch load" (needs a batch_mapping entry)
    detail: str = ""


class EscalationCheckBody(BaseModel):
    # Each: number, sys_id, assignee, assigned_at (ISO), state, priority,
    # plus record_type / app / description for re-routing.
    assignments: list[dict] = []


class StormCheckBody(BaseModel):
    incidents: list[dict] = []   # each: number, app, offering, opened_at
    window_minutes: int = 30
    threshold: int = 5


class ReportBody(BaseModel):
    period: str = "weekly"       # daily | weekly | monthly
    current_assignments: dict = {}  # number -> current assigned_to (overrides)


@app.post("/api/v1/create-request")
def handle_create_request(body: CreateRequestBody,
                          x_agent_secret: str | None = Header(default=None)):
    """Order a catalog item and assign its SCTASKs to the app's team.

    Runs in-network only, dry-run by default (see triage/request_creation).
    """
    if settings.agent_shared_secret and x_agent_secret != settings.agent_shared_secret:
        raise HTTPException(401, "bad shared secret")
    plan = build_plan(body.app, body.catalog_item_sys_id,
                      body.variables, body.requested_for)
    if plan.blocked:
        raise HTTPException(400, plan.blocked_reason)
    snow = ServiceNowClient()
    try:
        result = create_request(snow, plan)
    except Exception as e:
        raise HTTPException(502, f"ServiceNow request creation failed: {e}")
    return {"app": body.app, "action": result.action,
            "request": result.request_number or result.request_sys_id,
            "tasks": result.task_numbers,
            "assignment_group": result.assignment_group,
            "note": result.note, "dry_run": settings.dry_run}


@app.get("/health")
def health():
    return {"status": "ok", "dry_run": settings.dry_run}


@app.post("/api/v1/route-assignment")
def handle_route_assignment(body: RouteAssignmentBody,
                            x_agent_secret: str | None = Header(default=None)):
    """Recommend an assignee by record type (see triage/routing).

    incident/inctask: Service Offering + Project Name parsed from the text;
    change: Project Name; sctask: the separate per-app SCTASK pool.
    Each candidate's CURRENT open workload is checked in ServiceNow
    (incidents + tasks, across all groups) before the pick is made.
    Recommend-only — this endpoint never writes to ServiceNow.
    """
    if settings.agent_shared_secret and x_agent_secret != settings.agent_shared_secret:
        raise HTTPException(401, "bad shared secret")
    text = f"{body.short_description}\n{body.description}"
    decision = route_assignment(body.record_type, body.app, text, {},
                                priority=body.priority)
    workload_checked = False
    if decision.candidates:
        try:
            open_work = ServiceNowClient().get_open_work_for_users(
                decision.candidates)
        except Exception as e:
            raise HTTPException(502, f"ServiceNow workload check failed: {e}")
        decision = route_assignment(body.record_type, body.app, text, open_work,
                                    priority=body.priority)
        workload_checked = True
    advice = validate_priority(body.priority, decision.offering, text)
    log_event({"kind": "recommendation", "record_type": body.record_type,
               "app": body.app, "project": decision.project,
               "offering": decision.offering,
               "assignee": decision.assignee,
               "matched_rule": decision.matched_rule,
               "counts": decision.counts})
    return {"record_type": body.record_type, "app": body.app,
            "project": decision.project, "offering": decision.offering,
            "assignee": decision.assignee,
            "assignee_name": decision.assignee_name,
            "candidates": decision.candidates,
            "counts": decision.counts, "matched_rule": decision.matched_rule,
            "skipped": decision.skipped, "runbook": decision.runbook,
            "priority_advice": {"filed": advice.filed,
                                "suggested": advice.suggested,
                                "reasons": advice.reasons},
            "workload_checked": workload_checked,
            "reasoning": decision.reasoning, "action": "recommend-only"}


@app.post("/api/v1/controlm-failure")
def handle_controlm_failure(body: ControlMFailureBody,
                            x_agent_secret: str | None = Header(default=None)):
    """A failed Control-M job becomes an incident, routed like any other.

    Dry-run (default): returns the incident payload + routing decision,
    creates nothing. Live: creates the incident with the chosen assignee.
    """
    if settings.agent_shared_secret and x_agent_secret != settings.agent_shared_secret:
        raise HTTPException(401, "bad shared secret")
    plan = build_batch_incident(body.job_name, body.app,
                                POLICY.get("batch_mapping") or {},
                                body.detail)
    if plan.blocked:
        raise HTTPException(400, plan.blocked_reason)
    text = plan.fields["description"]
    decision = route_assignment("incident", body.app, text, {})
    if decision.candidates:
        try:
            open_work = ServiceNowClient().get_open_work_for_users(
                decision.candidates)
            decision = route_assignment("incident", body.app, text, open_work)
        except Exception as e:
            raise HTTPException(502, f"ServiceNow workload check failed: {e}")
    result = {"action": "dry-run" if settings.dry_run else "created",
              "incident_fields": plan.fields,
              "assignee": decision.assignee,
              "matched_rule": decision.matched_rule,
              "dry_run": settings.dry_run}
    number = ""
    if not settings.dry_run:
        snow = ServiceNowClient()
        fields = dict(plan.fields)
        if decision.assignee:
            resolved = snow.resolve_user_sys_id(decision.assignee)
            fields["assigned_to"] = resolved or decision.assignee
        created = snow.create_incident(fields)
        number = created.get("number", "")
        result["incident"] = number
    log_event({"kind": "assignment", "number": number,
               "record_type": "incident", "app": body.app,
               "project": decision.project, "offering": decision.offering,
               "assignee": decision.assignee,
               "matched_rule": decision.matched_rule,
               "counts": decision.counts, "source": "control-m"})
    return result


@app.post("/api/v1/check-escalations")
def handle_check_escalations(body: EscalationCheckBody,
                             x_agent_secret: str | None = Header(default=None)):
    """Find unacknowledged assignments past their window and plan re-routing.

    Planning only — nothing is reassigned by this endpoint.
    """
    if settings.agent_shared_secret and x_agent_secret != settings.agent_shared_secret:
        raise HTTPException(401, "bad shared secret")
    unacked = find_unacknowledged(body.assignments)
    by_number = {a.get("number"): a for a in body.assignments}
    plans = []
    for item in unacked:
        src = by_number.get(item.number, {})
        decision = plan_escalation(
            item, src.get("record_type", "incident"), src.get("app", ""),
            src.get("description", ""), {})
        plans.append({"number": item.number,
                      "current_assignee": item.assignee,
                      "priority": item.priority,
                      "minutes_waiting": item.minutes_waiting,
                      "new_assignee": decision.assignee,
                      "matched_rule": decision.matched_rule,
                      "reasoning": decision.reasoning})
        if decision.assignee:
            log_event({"kind": "escalation", "number": item.number,
                       "record_type": src.get("record_type", "incident"),
                       "app": src.get("app", ""),
                       "project": decision.project,
                       "offering": decision.offering,
                       "assignee": decision.assignee,
                       "matched_rule": decision.matched_rule,
                       "counts": decision.counts})
    return {"unacknowledged": len(unacked), "plans": plans,
            "action": "recommend-only"}


@app.post("/api/v1/detect-storms")
def handle_detect_storms(body: StormCheckBody,
                         x_agent_secret: str | None = Header(default=None)):
    """Group bursts of similar incidents into storms (major-incident candidates)."""
    if settings.agent_shared_secret and x_agent_secret != settings.agent_shared_secret:
        raise HTTPException(401, "bad shared secret")
    storms = detect_storms(body.incidents, body.window_minutes, body.threshold)
    return {"storms": storms, "count": len(storms)}


_PERIOD_DAYS = {"daily": 1, "weekly": 7, "monthly": 30}


@app.get("/api/v1/report")
def handle_report(period: str = "weekly"):
    """Allocation review from the assignment log (daily = queue digest)."""
    days = _PERIOD_DAYS.get(period, 7)
    title = ("Daily queue digest" if days == 1 else
             f"Assignment allocation report — {period}")
    return build_report(read_log(), days, title=title)


@app.post("/api/v1/report")
def handle_report_with_overrides(body: ReportBody,
                                 x_agent_secret: str | None = Header(default=None)):
    """Same report, plus override detection vs current ServiceNow assignees."""
    if settings.agent_shared_secret and x_agent_secret != settings.agent_shared_secret:
        raise HTTPException(401, "bad shared secret")
    days = _PERIOD_DAYS.get(body.period, 7)
    return build_report(read_log(), days,
                        current_assignments=body.current_assignments,
                        title=f"Assignment allocation report — {body.period}")


@app.post("/api/v1/incident-event")
def handle_event(evt: IncidentEvent,
                 x_agent_secret: str | None = Header(default=None)):
    if settings.agent_shared_secret and x_agent_secret != settings.agent_shared_secret:
        raise HTTPException(401, "bad shared secret")

    snow, dt, ctm = ServiceNowClient(), DynatraceClient(), ControlMClient()
    try:
        incident = snow.get_incident(evt.sys_id)
    except Exception as e:
        raise HTTPException(502, f"ServiceNow lookup failed: {e}")

    enrichment = enrich(incident, snow, dt, ctm)
    log.info("Enriched %s app=%s confidence=%.2f signals=%d",
             incident.number, incident.app_name,
             enrichment.confidence, len(enrichment.signals))

    assignment: dict = {"action": "recommend-only"}
    confident = (enrichment.confidence >= settings.assignment_confidence_threshold
                 and enrichment.suggested_group)
    if confident:
        open_work = snow.get_group_open_work(enrichment.suggested_group)
        # Offering + Project routing first (falls back to the per-app pool
        # inside route_assignment); group-weighted scoring only if no
        # routing rule and no pool produced a candidate.
        text = f"{incident.short_description}\n{incident.description}"
        decision = route_assignment("incident", incident.app_name,
                                    text, open_work, priority=incident.priority)
        if decision.candidates:
            # Check each candidate's TOTAL current workload (all groups,
            # incidents + tasks) before assigning — not just this group's.
            try:
                user_work = snow.get_open_work_for_users(decision.candidates)
                decision = route_assignment("incident", incident.app_name,
                                            text, user_work,
                                            priority=incident.priority)
            except Exception as e:
                log.warning("Workload check failed for %s, using group "
                            "counts: %s", incident.number, e)
        advice = validate_priority(incident.priority, decision.offering, text)
        if decision.assignee:
            assignee, reasoning = decision.assignee, decision.reasoning
            assignment = {"action": "recommend-only", "assignee": assignee,
                          "assignee_name": decision.assignee_name,
                          "counts": decision.counts, "reasoning": reasoning,
                          "mode": decision.matched_rule,
                          "project": decision.project,
                          "offering": decision.offering,
                          "skipped": decision.skipped,
                          "runbook": decision.runbook,
                          "priority_advice": {
                              "filed": advice.filed,
                              "suggested": advice.suggested,
                              "reasons": advice.reasons}}
        else:
            members = snow.get_group_members(enrichment.suggested_group)
            assignee, scores, reasoning = pick_assignee(open_work, members)
            assignment = {"action": "recommend-only", "assignee": assignee,
                          "scores": scores, "reasoning": reasoning,
                          "mode": "group-weighted"}
        log_event({"kind": "assignment", "number": incident.number,
                   "record_type": "incident", "app": incident.app_name,
                   "project": decision.project,
                   "offering": decision.offering,
                   "assignee": assignment.get("assignee"),
                   "matched_rule": assignment.get("mode", ""),
                   "counts": assignment.get("counts", {})})
        log.info("Assignment decision for %s: %s", incident.number, assignment)
        if assignee and not settings.dry_run:
            snow.update_incident(incident.sys_id, {
                "assignment_group": enrichment.suggested_group,
                "assigned_to": assignee,
                "work_notes": (f"Auto-assigned by triage agent "
                               f"({enrichment.confidence:.0%} confidence). {reasoning}"),
            })
            assignment["action"] = "assigned"

    if not settings.dry_run:
        snow.add_work_note(incident.sys_id, enrichment.work_note)
    else:
        log.info("DRY RUN — would post work note to %s:\n%s",
                 incident.number, enrichment.work_note)

    return {"incident": incident.number, "app": incident.app_name,
            "confidence": round(enrichment.confidence, 2),
            "assignment": assignment, "dry_run": settings.dry_run}
