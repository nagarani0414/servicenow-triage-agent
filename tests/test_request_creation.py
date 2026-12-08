"""Request-creation module tests — run with:  pytest

The fake client records every call, so the tests prove the safety
properties, not just the happy path: dry-run makes zero ServiceNow calls,
blocked plans raise before any call, and no code path ever creates a raw
sc_request row (the module only calls order_catalog_item + sc_task PATCH).
"""
import pytest

from src.triage import request_creation as rc


class FakeClient:
    def __init__(self, tasks=None):
        self.calls: list[tuple] = []
        self.tasks = tasks if tasks is not None else [
            {"sys_id": "task1", "number": "SCTASK0010001"},
            {"sys_id": "task2", "number": "SCTASK0010002"},
        ]

    def order_catalog_item(self, item_sys_id, variables, requested_for=""):
        self.calls.append(("order_now", item_sys_id, variables, requested_for))
        return {"sys_id": "req-sys-id", "number": "REQ0010001"}

    def get_request_tasks(self, request_sys_id):
        self.calls.append(("get_tasks", request_sys_id))
        return list(self.tasks)

    def update_sc_task(self, sys_id, fields):
        self.calls.append(("patch_sctask", sys_id, fields))


@pytest.fixture(autouse=True)
def _group(monkeypatch):
    # The repo ships with empty group sys_ids (TODO placeholders); give
    # one app a group for these tests without editing the real map.
    monkeypatch.setitem(rc.APP_ASSIGNMENT_MAP, "portico", "group-sys-id")
    yield


def test_dry_run_makes_no_calls():
    client = FakeClient()
    plan = rc.build_plan("portico", "item-sys-id", {"short_description": "x"})
    assert not plan.blocked
    result = rc.create_request(client, plan, dry_run=True)
    assert result.action == "dry-run"
    assert client.calls == []
    assert result.assignment_group == "group-sys-id"


def test_blocked_when_no_group(monkeypatch):
    monkeypatch.setitem(rc.APP_ASSIGNMENT_MAP, "portico", "")
    plan = rc.build_plan("portico", "item-sys-id")
    assert plan.blocked
    client = FakeClient()
    with pytest.raises(ValueError):
        rc.create_request(client, plan, dry_run=False)
    assert client.calls == []


def test_blocked_when_no_catalog_item():
    plan = rc.build_plan("portico", "")
    assert plan.blocked
    assert "catalog item" in plan.blocked_reason


def test_live_orders_then_assigns_sctasks():
    client = FakeClient()
    plan = rc.build_plan("portico", "item-sys-id",
                         {"short_description": "reset access"})
    result = rc.create_request(client, plan, dry_run=False)
    assert result.action == "created"
    assert result.request_number == "REQ0010001"
    assert result.task_numbers == ["SCTASK0010001", "SCTASK0010002"]
    kinds = [c[0] for c in client.calls]
    assert kinds == ["order_now", "get_tasks", "patch_sctask", "patch_sctask"]
    # Variables pass through to order_now; group lands on the SCTASKs.
    assert client.calls[0][2] == {"short_description": "reset access"}
    assert client.calls[2][2] == {"assignment_group": "group-sys-id"}
    # And nothing ever touches the sc_request table directly.
    assert not any("sc_request" in str(c) for c in client.calls)


def test_no_sctask_yet_returns_pending():
    client = FakeClient(tasks=[])
    plan = rc.build_plan("portico", "item-sys-id")
    result = rc.create_request(client, plan, dry_run=False)
    assert result.action == "created-assignment-pending"
    assert result.request_number == "REQ0010001"
    assert [c[0] for c in client.calls] == ["order_now", "get_tasks"]
