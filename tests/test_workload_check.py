"""Per-person workload check tests — run with:  pytest"""
import pytest

from src.clients.servicenow import ServiceNowClient
from src.triage import routing
from src.triage.routing import route_assignment

SYS_ID = "a" * 32


class FakeSnow(ServiceNowClient):
    """ServiceNowClient with _get stubbed to canned rows (no network)."""

    def __init__(self):
        self._user_id_cache = {}
        self.user_lookups = 0

    def _get(self, path, params):
        q = params.get("sysparm_query", "")
        if path.endswith("/sys_user"):
            self.user_lookups += 1
            if "name=Haritha" in q:
                return [{"sys_id": SYS_ID, "name": "Haritha"}]
            return []
        if path.endswith("/incident"):
            return [{"number": "INC1", "priority": "2", "state": "2"},
                    {"number": "INC2", "priority": "3", "state": "1"}]
        if path.endswith("/sc_task"):
            return [{"number": "SCTASK1", "priority": "4", "state": "1"}]
        if path.endswith("/incident_task"):
            return []
        return []


def test_workload_by_name_resolves_and_counts_all_tables():
    work = FakeSnow().get_open_work_for_users(["Haritha"])
    assert len(work["Haritha"]) == 3  # 2 incidents + 1 sctask + 0 inctask
    kinds = sorted(i.kind for i in work["Haritha"])
    assert kinds == ["incident", "incident", "sctask"]


def test_workload_by_sys_id_skips_name_lookup():
    snow = FakeSnow()
    work = snow.get_open_work_for_users([SYS_ID])
    assert snow.user_lookups == 0
    assert len(work[SYS_ID]) == 3


def test_workload_unknown_name_is_empty_not_error():
    work = FakeSnow().get_open_work_for_users(["Nobody Real"])
    assert work["Nobody Real"] == []


def test_routing_uses_checked_workload(monkeypatch):
    monkeypatch.setattr(routing, "INCIDENT_ROUTING",
                        {("pisces prod", "pisces"): ["Haritha", "Other"]})
    monkeypatch.setattr(routing, "APP_ASSIGNEE_POOL", {})
    open_work = FakeSnow().get_open_work_for_users(["Haritha"])
    open_work["Other"] = []
    d = route_assignment("incident", "pisces",
                         "Project Name: Pisces\nService Offering: Pisces PROD",
                         open_work)
    assert d.assignee == "Other"  # Haritha already carries 3 open items
    assert d.counts == {"Haritha": 3, "Other": 0}
