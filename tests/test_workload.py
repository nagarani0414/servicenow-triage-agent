"""Workload scoring tests — run with:  pytest"""
from src.models import WorkItem
from src.triage.workload import pick_assignee, pick_balanced_assignee, weight_of


def test_picks_lowest_weighted_load():
    open_work = {
        "u1": [WorkItem("INC1", "incident", "2", "In Progress"),
               WorkItem("INC2", "incident", "3", "New")],
        "u2": [WorkItem("INC3", "incident", "4", "New")],
    }
    assignee, scores, _ = pick_assignee(open_work, ["u1", "u2"])
    assert assignee == "u2"
    assert scores["u1"] > scores["u2"]


def test_in_progress_weighs_more_than_new():
    a = weight_of(WorkItem("X", "incident", "3", "In Progress"))
    b = weight_of(WorkItem("X", "incident", "3", "New"))
    assert a > b


def test_high_priority_cap_skips_overloaded_member():
    open_work = {"u1": [WorkItem("A", "incident", "1", "In Progress"),
                        WorkItem("B", "incident", "2", "New")]}
    assignee, _, reasoning = pick_assignee(open_work, ["u1"], high_priority_cap=2)
    assert assignee is None
    assert "cap" in reasoning.lower()


def test_empty_group_returns_none():
    assignee, scores, _ = pick_assignee({}, [])
    assert assignee is None
    assert scores == {}


def test_pool_balances_by_open_count():
    open_work = {
        "u1": [WorkItem("INC1", "incident", "2", "In Progress"),
               WorkItem("INC2", "incident", "3", "New"),
               WorkItem("T1", "sctask", "4", "Open")],
        "u2": [WorkItem("INC3", "incident", "4", "New")],
        "u3": [],
    }
    assignee, counts, _ = pick_balanced_assignee(open_work, ["u1", "u2", "u3"])
    assert assignee == "u3"
    assert counts == {"u1": 3, "u2": 1, "u3": 0}


def test_pool_tie_break_prefers_fewer_high_priority():
    open_work = {
        "u1": [WorkItem("INC1", "incident", "1", "New"),
               WorkItem("INC2", "incident", "4", "New")],
        "u2": [WorkItem("INC3", "incident", "4", "New"),
               WorkItem("INC4", "incident", "3", "New")],
    }
    assignee, _, _ = pick_balanced_assignee(open_work, ["u1", "u2"])
    assert assignee == "u2"  # same count (2), but fewer P1/P2


def test_pool_ignores_non_pool_members():
    open_work = {
        "u1": [],
        "outsider": [],
    }
    assignee, counts, _ = pick_balanced_assignee(open_work, ["u1"])
    assert assignee == "u1"
    assert "outsider" not in counts


def test_empty_pool_returns_none():
    assignee, counts, _ = pick_balanced_assignee({}, [])
    assert assignee is None
