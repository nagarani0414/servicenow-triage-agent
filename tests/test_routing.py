"""Routing tests — run with:  pytest"""
import pytest

from src.models import WorkItem
from src.triage import routing
from src.triage.description_parser import extract_routing_fields
from src.triage.routing import route_assignment

DESC = ("Load failure in nightly job.\n"
        "Project Name: Claims Modernization\n"
        "Service Offering: Provider Data Services\n"
        "Please investigate.")


@pytest.fixture(autouse=True)
def clean_tables(monkeypatch):
    monkeypatch.setattr(routing, "INCIDENT_ROUTING", {})
    monkeypatch.setattr(routing, "INCTASK_ROUTING", {})
    monkeypatch.setattr(routing, "CHANGE_ROUTING", {})
    monkeypatch.setattr(routing, "SCTASK_POOL", {"portico": []})
    monkeypatch.setattr(routing, "APP_ASSIGNEE_POOL", {"portico": []})


def test_parser_extracts_labels():
    project, offering = extract_routing_fields(DESC)
    assert project == "claims modernization"
    assert offering == "provider data services"


def test_parser_missing_labels():
    assert extract_routing_fields("just a failure, no labels") == ("", "")


def test_parser_variants():
    project, offering = extract_routing_fields(
        "project: Alpha Build, offering = Data Feeds")
    assert project == "alpha build"
    assert offering == "data feeds"


def test_incident_offering_plus_project(monkeypatch):
    monkeypatch.setitem(routing.INCIDENT_ROUTING,
                        ("provider data services", "claims modernization"),
                        ["inc_owner"])
    monkeypatch.setitem(routing.INCIDENT_ROUTING,
                        ("", "claims modernization"), ["project_only_owner"])
    d = route_assignment("incident", "portico", DESC, {})
    assert d.assignee == "inc_owner"
    assert d.matched_rule == "incident: offering+project"


def test_incident_project_only_wildcard(monkeypatch):
    monkeypatch.setitem(routing.INCIDENT_ROUTING,
                        ("", "claims modernization"), ["project_owner"])
    d = route_assignment("incident", "portico", DESC, {})
    assert d.assignee == "project_owner"
    assert d.matched_rule == "incident: project"


def test_inctask_uses_its_own_table(monkeypatch):
    key = ("provider data services", "claims modernization")
    monkeypatch.setitem(routing.INCIDENT_ROUTING, key, ["inc_person"])
    monkeypatch.setitem(routing.INCTASK_ROUTING, key, ["inctask_person"])
    d = route_assignment("inctask", "portico", DESC, {})
    assert d.assignee == "inctask_person"
    assert d.matched_rule.startswith("inctask:")


def test_change_routes_on_project_only(monkeypatch):
    monkeypatch.setitem(routing.CHANGE_ROUTING,
                        "claims modernization", ["change_owner"])
    # A change table keyed by offering must NOT exist / be consulted:
    d = route_assignment("change", "portico", DESC, {})
    assert d.assignee == "change_owner"
    assert d.matched_rule == "change: project"


def test_sctask_uses_separate_pool(monkeypatch):
    monkeypatch.setitem(routing.SCTASK_POOL, "portico", ["sctask_person"])
    monkeypatch.setitem(routing.APP_ASSIGNEE_POOL, "portico", ["inc_person"])
    d = route_assignment("sctask", "portico", "any text", {})
    assert d.assignee == "sctask_person"
    assert d.matched_rule == "sctask: app pool"


def test_sctask_never_falls_back_to_incident_pool(monkeypatch):
    monkeypatch.setitem(routing.APP_ASSIGNEE_POOL, "portico", ["inc_person"])
    d = route_assignment("sctask", "portico", "any text", {})
    assert d.assignee is None  # sctask pool empty -> stays unassigned


def test_incident_falls_back_to_app_pool(monkeypatch):
    monkeypatch.setitem(routing.APP_ASSIGNEE_POOL, "portico", ["pool_person"])
    d = route_assignment("incident", "portico", "no labels here", {})
    assert d.assignee == "pool_person"
    assert d.matched_rule == "fallback: app pool"


def test_balancing_within_rule_candidates(monkeypatch):
    monkeypatch.setitem(routing.CHANGE_ROUTING,
                        "claims modernization", ["busy", "free"])
    open_work = {"busy": [WorkItem("C1", "incident", "3", "New"),
                          WorkItem("C2", "incident", "3", "New")],
                 "free": []}
    d = route_assignment("change", "portico", DESC, open_work)
    assert d.assignee == "free"
    assert d.counts == {"busy": 2, "free": 0}


def test_unknown_record_type():
    d = route_assignment("problem", "portico", DESC, {})
    assert d.assignee is None
    assert "Unknown record type" in d.reasoning
