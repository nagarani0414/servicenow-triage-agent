"""Maps an incident to an application and its owning assignment group.

Resolution order:
1. CMDB CI's support group (when populated — best source)
2. This mapping table (fill in your real assignment-group sys_ids)
3. DEFAULT_GROUP fallback

Also maps each app to its Dynatrace management zone and Control-M
application name for signal correlation.
"""
from __future__ import annotations

from ..models import IncidentRef

# TODO: replace the empty strings with real assignment-group sys_ids
# from your ServiceNow instance (sys_user_group table).
APP_ASSIGNMENT_MAP: dict[str, str] = {
    "portico": "",
    "statefiles": "",
    "cenprov": "",
    "icertis": "",
    "capitation": "",
    "pisces": "",
    "fwa": "",
    "orchestration": "",
    "e4d": "",
    "crp": "",
    "amisys": "",
    "wellcare": "",
    "batch load": "",
    "auto load": "",
}
DEFAULT_GROUP = ""  # fallback assignment-group sys_id

# Adjust where your Dynatrace zones / Control-M application names differ
# from the app names above.
APP_MANAGEMENT_ZONE: dict[str, str] = {app: app for app in APP_ASSIGNMENT_MAP}
APP_CTM_APPLICATION: dict[str, str] = {app: app for app in APP_ASSIGNMENT_MAP}

# Per-application assignee pools: the few individuals who own each app.
# Fill in real user sys_ids (sys_user table). New incidents for the app are
# balanced across THIS pool by currently-assigned open count — not across
# the whole assignment group. Empty list = fall back to group-wide scoring.
APP_ASSIGNEE_POOL: dict[str, list[str]] = {app: [] for app in APP_ASSIGNMENT_MAP}


def resolve_app(incident: IncidentRef) -> str:
    """Resolve the application from the CI name, falling back to keyword scan."""
    ci = (incident.cmdb_ci or "").lower()
    text = f"{incident.short_description} {incident.description}".lower()
    for app in APP_ASSIGNMENT_MAP:
        if app and (app in ci or app in text):
            return app
    return ""


def resolve_group(app: str, incident: IncidentRef) -> str:
    if incident.assignment_group:
        return incident.assignment_group  # already routed — don't fight it
    return APP_ASSIGNMENT_MAP.get(app, "") or DEFAULT_GROUP
