"""Builds the enrichment: correlated signals + suggested routing + work note."""
from __future__ import annotations

import re

from ..models import CorrelatedSignal, Enrichment, IncidentRef
from ..clients.controlm import ControlMClient
from ..clients.dynatrace import DynatraceClient
from ..clients.servicenow import ServiceNowClient
from .app_mapper import (
    APP_CTM_APPLICATION,
    APP_MANAGEMENT_ZONE,
    resolve_app,
    resolve_group,
)

_STOPWORDS = {"with", "from", "this", "that", "have", "failed", "error",
              "issue", "incident", "please", "check"}


def _keywords(text: str, n: int = 5) -> str:
    words = re.findall(r"[a-zA-Z]{4,}", text.lower())
    seen, out = set(), []
    for w in words:
        if w not in _STOPWORDS and w not in seen:
            seen.add(w)
            out.append(w)
        if len(out) == n:
            break
    return " ".join(out)


def enrich(incident: IncidentRef,
           snow: ServiceNowClient,
           dt: DynatraceClient,
           ctm: ControlMClient) -> Enrichment:
    app = resolve_app(incident)
    incident.app_name = app
    signals: list[CorrelatedSignal] = []

    if app:
        try:
            signals += dt.active_problems(APP_MANAGEMENT_ZONE.get(app, app))
        except Exception as e:  # never let a signal source kill triage
            signals.append(CorrelatedSignal("dynatrace", f"lookup failed: {e}"))
        try:
            signals += ctm.failed_jobs(APP_CTM_APPLICATION.get(app, app))
        except Exception as e:
            signals.append(CorrelatedSignal("control-m", f"lookup failed: {e}"))

    similar: list[dict] = []
    if incident.cmdb_ci:
        try:
            similar = snow.find_similar_incidents(
                incident.cmdb_ci, _keywords(incident.short_description))
        except Exception:
            pass
    for s in similar:
        signals.append(CorrelatedSignal(
            "servicenow",
            f"Similar resolved {s.get('number')}: {s.get('short_description')}"))

    group = resolve_group(app, incident)
    n_dt = sum(1 for s in signals if s.source == "dynatrace" and "failed" not in s.summary)
    n_ctm = sum(1 for s in signals if s.source == "control-m" and "failed" not in s.summary)
    confidence = min(0.95, 0.4 + 0.15 * n_dt + 0.2 * n_ctm + (0.1 if similar else 0))

    suspected = "Unclassified — needs engineer review."
    if n_ctm:
        suspected = (f"Likely batch failure in {app or 'an upstream job'} — "
                     "check the Control-M job log before anything else.")
    elif n_dt:
        suspected = (f"Likely application/infra anomaly in {app or 'the affected service'} — "
                     "see the linked Dynatrace problem.")

    lines = [
        f"**Triage enrichment** (app: {app or 'unknown'}, confidence: {confidence:.0%})",
        f"**Suspected cause:** {suspected}",
        "",
        "**Correlated signals:**",
    ]
    lines += [f"- [{s.source}] {s.summary}" for s in signals] or ["- none found"]
    if similar:
        lines += ["", "**Similar past incidents:**"]
        lines += [f"- {s.get('number')}: {(s.get('close_notes') or '')[:200]}"
                  for s in similar]

    return Enrichment(
        incident_number=incident.number,
        suspected_cause=suspected,
        signals=signals,
        suggested_group=group,
        confidence=confidence,
        work_note="\n".join(lines),
    )
