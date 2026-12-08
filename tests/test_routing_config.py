"""routing.json loader tests — run with:  pytest"""
import json

import pytest

from src.triage import routing
from src.triage.routing import load_routing_config, route_assignment

SAMPLE = {
    "incidents": [
        {"service_offering": "Provider Data Services",
         "project_name": "Claims Modernization",
         "assignees": [{"name": "Priya Nair", "sys_id": "u_priya"},
                       {"name": "Tom Reed", "sys_id": ""}]},
        {"service_offering": "*",
         "project_name": "Portal Rebuild",
         "assignees": [{"name": "Sam Ortiz", "sys_id": "u_sam"}]},
    ],
    "incident_tasks": [
        {"service_offering": "Provider Data Services",
         "project_name": "Claims Modernization",
         "assignees": [{"name": "inctask Person", "sys_id": "u_it"}]},
    ],
    "changes": [
        {"project_name": "Claims Modernization",
         "assignees": [{"name": "Change Owner", "sys_id": "u_chg"}]},
    ],
    "sctask_pools": {"Portico": [{"name": "Task Person", "sys_id": "u_task"}]},
    "app_pools": {"Portico": [{"name": "Pool Person", "sys_id": "u_pool"}]},
}


@pytest.fixture()
def config_file(tmp_path):
    p = tmp_path / "routing.json"
    p.write_text(json.dumps(SAMPLE))
    return p


@pytest.fixture(autouse=True)
def fresh_name_map(monkeypatch):
    monkeypatch.setattr(routing, "NAME_MAP", {})


def test_loader_normalizes_keys_and_wildcard(config_file):
    tables = load_routing_config(config_file)
    assert tables["incident_routing"][("provider data services",
                                       "claims modernization")] == ["u_priya",
                                                                    "Tom Reed"]
    # "*" offering became the "" wildcard; name-only assignee id = the name
    assert tables["incident_routing"][("", "portal rebuild")] == ["u_sam"]
    assert tables["change_routing"]["claims modernization"] == ["u_chg"]


def test_loader_pools_merge_and_names(config_file):
    tables = load_routing_config(config_file)
    assert tables["sctask_pools"]["portico"] == ["u_task"]
    assert tables["sctask_pools"]["pisces"] == []  # untouched apps stay empty
    assert tables["app_pools"]["portico"] == ["u_pool"]
    assert routing.NAME_MAP["u_priya"] == "Priya Nair"
    assert routing.NAME_MAP["Tom Reed"] == "Tom Reed"


def test_loaded_tables_drive_routing(config_file, monkeypatch):
    tables = load_routing_config(config_file)
    monkeypatch.setattr(routing, "INCIDENT_ROUTING", tables["incident_routing"])
    monkeypatch.setattr(routing, "INCTASK_ROUTING", tables["inctask_routing"])
    monkeypatch.setattr(routing, "CHANGE_ROUTING", tables["change_routing"])
    desc = ("Project Name: Claims Modernization\n"
            "Service Offering: Provider Data Services")
    d = route_assignment("incident", "portico", desc, {})
    assert d.assignee in ("u_priya", "Tom Reed")  # tie at 0 -> first listed
    assert d.assignee_name == routing.NAME_MAP[d.assignee]
    d2 = route_assignment("inctask", "portico", desc, {})
    assert d2.assignee == "u_it"
