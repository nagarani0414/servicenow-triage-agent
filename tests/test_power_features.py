"""Power-feature tests: policy, priority, escalation, storm, reports,
batch intake, assignment log, ctask/approval routing — run with: pytest"""
from datetime import datetime, timedelta, timezone

import pytest

from src.models import WorkItem
from src.triage import routing
from src.triage.assignment_log import log_event, read_log
from src.triage.batch_intake import build_batch_incident
from src.triage.escalation import find_unacknowledged, plan_escalation
from src.triage.policy import apply_policy
from src.triage.priority import validate_priority
from src.triage.reports import build_report, detect_overrides
from src.triage.routing import route_assignment
from src.triage.storm import detect_storms

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
DESC = "Project Name: Portico\nService Offering: Portico PROD"


def wi(n, kind="incident", prio="3"):
    return [WorkItem(f"X{i}", kind, prio, "New") for i in range(n)]


# ------------------------------------------------------------------ policy
def test_load_cap_skips_loaded_person():
    policy = {"max_total_open": 10, "max_high_priority": None,
              "pto": {}, "unavailable": [], "on_call": {}, "runbooks": {}}
    eligible, skipped, _ = apply_policy(
        ["busy", "free"], {"busy": wi(10), "free": wi(2)}, policy,
        app="portico", offering="portico prod", today="2026-12-06")
    assert eligible == ["free"]
    assert "load cap" in skipped["busy"]


def test_high_priority_cap_only_for_high_priority_work():
    policy = {"max_total_open": None, "max_high_priority": 2,
              "pto": {}, "unavailable": [], "on_call": {}, "runbooks": {}}
    work = {"senior": wi(2, prio="1")}
    eligible, skipped, _ = apply_policy(["senior"], work, policy,
                                        priority="1", today="2026-12-06")
    assert eligible == [] and "high-priority cap" in skipped["senior"]
    eligible, _, _ = apply_policy(["senior"], work, policy,
                                  priority="4", today="2026-12-06")
    assert eligible == ["senior"]  # cap doesn't block low-priority work


def test_pto_and_on_call_preference():
    policy = {"max_total_open": None, "max_high_priority": None,
              "pto": {"Mahes": ["2026-12-06"]}, "unavailable": [],
              "on_call": {"portico": "Naga"}, "runbooks": {}}
    eligible, skipped, note = apply_policy(
        ["Naga", "Mahes"], {}, policy, app="portico",
        offering="portico prod", today="2026-12-06",
        name_of=lambda i: i)
    assert eligible == ["Naga"]           # Mahes on PTO; Naga on-call + PROD
    assert "PTO" in skipped["Mahes"]
    assert "On-call" in note


# ---------------------------------------------------------------- priority
def test_priority_prod_outage_suggests_p2():
    advice = validate_priority("4", "portico prod",
                               "Portal is down, all users cannot access")
    assert advice.suggested == "2" and advice.mismatch


def test_priority_severe_suggests_p1():
    advice = validate_priority("3", "portico prod", "Complete outage reported")
    assert advice.suggested == "1"


def test_priority_quiet_text_unchanged():
    advice = validate_priority("3", "portico non-prod", "Question about a report")
    assert advice.suggested == "3" and not advice.mismatch


# -------------------------------------------------------------- escalation
def test_find_unacknowledged_respects_windows_and_state():
    old = (NOW - timedelta(minutes=45)).isoformat()
    recent = (NOW - timedelta(minutes=5)).isoformat()
    items = [
        {"number": "INC1", "sys_id": "s1", "assignee": "Naga",
         "assigned_at": old, "state": "1", "priority": "2"},      # 45m > 30m
        {"number": "INC2", "sys_id": "s2", "assignee": "Naga",
         "assigned_at": recent, "state": "1", "priority": "2"},   # too soon
        {"number": "INC3", "sys_id": "s3", "assignee": "Naga",
         "assigned_at": old, "state": "2", "priority": "2"},      # acked
    ]
    unacked = find_unacknowledged(items, now=NOW)
    assert [u.number for u in unacked] == ["INC1"]


def test_plan_escalation_excludes_current_assignee(monkeypatch):
    monkeypatch.setattr(routing, "INCIDENT_ROUTING",
                        {("portico prod", "portico"): ["Naga", "Mahes"]})
    monkeypatch.setattr(routing, "POLICY", dict(routing.POLICY,
                                                max_total_open=None))
    item = find_unacknowledged(
        [{"number": "INC1", "sys_id": "s1", "assignee": "Naga",
          "assigned_at": (NOW - timedelta(hours=3)).isoformat(),
          "state": "1", "priority": "3"}], now=NOW)[0]
    d = plan_escalation(item, "incident", "portico", DESC, {})
    assert d.assignee == "Mahes"


# -------------------------------------------------------------------- storm
def test_detect_storms_groups_burst():
    base = NOW
    incidents = [{"number": f"INC{i}", "app": "portico",
                  "offering": "portico prod",
                  "opened_at": (base + timedelta(minutes=i * 4)).isoformat()}
                 for i in range(5)]
    incidents.append({"number": "INCX", "app": "pisces", "offering": "x",
                      "opened_at": base.isoformat()})
    storms = detect_storms(incidents, window_minutes=30, threshold=5)
    assert len(storms) == 1
    assert storms[0]["count"] == 5 and storms[0]["app"] == "portico"


def test_detect_storms_below_threshold():
    incidents = [{"number": "INC1", "app": "portico", "offering": "p",
                  "opened_at": NOW.isoformat()}]
    assert detect_storms(incidents) == []


# ------------------------------------------------------------------ reports
def _entries():
    ts = NOW.isoformat()
    return [
        {"ts": ts, "kind": "assignment", "number": "INC1",
         "record_type": "incident", "project": "portico",
         "assignee": "Naga", "matched_rule": "incident: offering+project"},
        {"ts": ts, "kind": "assignment", "number": "INC2",
         "record_type": "incident", "project": "portico",
         "assignee": "Mahes", "matched_rule": "incident: offering+project"},
        {"ts": ts, "kind": "assignment", "number": "INC3",
         "record_type": "incident", "project": "cenprov",
         "assignee": "Naga", "matched_rule": "incident: offering+project"},
        {"ts": ts, "kind": "recommendation", "number": "",
         "record_type": "incident", "project": "pisces",
         "assignee": None, "matched_rule": "none"},
        {"ts": ts, "kind": "escalation", "number": "INC1",
         "assignee": "Mahes", "matched_rule": "incident: offering+project"},
    ]


def test_report_metrics_and_render():
    m = build_report(_entries(), period_days=7, now=NOW)
    assert m["assigned"] == 3 and m["unassigned"] == 1
    assert m["escalations"] == 1
    assert m["per_person"] == {"Naga": 2, "Mahes": 1}
    assert m["fairness"]["spread"] == 1
    assert "Naga: 2" in m["report_md"]


def test_detect_overrides():
    overrides = detect_overrides(_entries(), {"INC1": "SomeoneElse",
                                              "INC2": "Mahes"})
    assert len(overrides) == 1
    assert overrides[0]["number"] == "INC1"
    assert overrides[0]["agent_assignee"] == "Naga"


# ------------------------------------------------------------- batch intake
def test_batch_incident_stamps_labels():
    plan = build_batch_incident(
        "PORTICO_NIGHTLY_LOAD", "batch load",
        {"batch load": {"project_name": "Portico",
                        "service_offering": "Portico PROD"}},
        detail="exit code 8")
    assert not plan.blocked
    assert "Project Name: Portico" in plan.fields["description"]
    assert "Service Offering: Portico PROD" in plan.fields["description"]


def test_batch_incident_blocked_without_mapping():
    plan = build_batch_incident("JOB1", "batch load", {})
    assert plan.blocked and "batch_mapping" in plan.blocked_reason


# ------------------------------------------------------------- log + routing
def test_assignment_log_roundtrip(tmp_path):
    p = tmp_path / "log.jsonl"
    log_event({"kind": "assignment", "number": "INC1", "assignee": "Naga"},
              path=p)
    entries = read_log(path=p)
    assert len(entries) == 1 and entries[0]["assignee"] == "Naga"
    assert "ts" in entries[0]


def test_ctask_and_approval_routing(monkeypatch):
    monkeypatch.setattr(routing, "CHANGE_ROUTING", {"portico": ["chg_person"]})
    monkeypatch.setattr(routing, "APPROVAL_ROUTING", {"portico": ["approver"]})
    monkeypatch.setattr(routing, "APP_ASSIGNEE_POOL", {})
    d = route_assignment("ctask", "portico", "Project Name: Portico", {})
    assert d.assignee == "chg_person" and d.matched_rule == "ctask: project"
    d = route_assignment("approval", "portico", "Project Name: Portico", {})
    assert d.assignee == "approver" and d.matched_rule == "approval: project"
