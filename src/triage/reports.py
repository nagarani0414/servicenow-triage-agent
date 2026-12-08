"""Allocation review: digest + weekly/monthly reports from the log.

Reads the assignment log (triage/assignment_log) and answers the review
questions:

- Who got how much? (per-person counts + share)
- Which projects drove the work? (per-project counts)
- Which rules fired? (matched_rule breakdown — and how often nothing did)
- How fair was the balance? (spread between most/least loaded)
- Where did humans override the agent? (log assignee vs current assignee)
- How many escalations and unassigned records?

build_report(entries, period_days, now) returns metrics + a rendered
markdown report. The daily digest is the same builder at period_days=1.
"""
from __future__ import annotations

import statistics
from collections import Counter
from datetime import datetime, timedelta, timezone


def _parse_ts(value: str) -> datetime:
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def detect_overrides(entries: list[dict],
                     current_assignments: dict[str, str]) -> list[dict]:
    """Records whose current assignee differs from the agent's last call.

    current_assignments maps record number -> current assigned_to.
    An override is feedback: either the rule was wrong or the load picture
    changed — either way it belongs in the review.
    """
    last_by_number: dict[str, dict] = {}
    for e in entries:
        # The standing agent decision is the last assignment/recommendation;
        # escalation entries are plans, not the standing assignment.
        if e.get("kind") not in ("assignment", "recommendation"):
            continue
        if e.get("number") and e.get("assignee"):
            last_by_number[e["number"]] = e
    overrides = []
    for number, current in current_assignments.items():
        logged = last_by_number.get(number)
        if logged and current and current != logged["assignee"]:
            overrides.append({
                "number": number,
                "agent_assignee": logged["assignee"],
                "current_assignee": current,
                "matched_rule": logged.get("matched_rule", ""),
                "project": logged.get("project", ""),
            })
    return overrides


def build_report(entries: list[dict],
                 period_days: int = 7,
                 now: datetime | None = None,
                 current_assignments: dict[str, str] | None = None,
                 title: str | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    since = now - timedelta(days=period_days)
    window = []
    for e in entries:
        try:
            if _parse_ts(e.get("ts", "")) >= since:
                window.append(e)
        except (ValueError, TypeError):
            continue

    assignments = [e for e in window
                   if e.get("kind") in ("assignment", "recommendation")]
    escalations = [e for e in window if e.get("kind") == "escalation"]
    assigned = [e for e in assignments if e.get("assignee")]
    unassigned = [e for e in assignments if not e.get("assignee")]

    per_person = Counter(e["assignee"] for e in assigned)
    per_project = Counter(e.get("project") or "(unknown)" for e in assignments)
    per_rule = Counter(e.get("matched_rule") or "none" for e in assignments)
    total = len(assigned)
    shares = {p: round(100 * c / total, 1) for p, c in per_person.items()} \
        if total else {}
    counts = list(per_person.values())
    fairness = {
        "min": min(counts) if counts else 0,
        "max": max(counts) if counts else 0,
        "spread": (max(counts) - min(counts)) if counts else 0,
        "stdev": round(statistics.pstdev(counts), 2) if len(counts) > 1 else 0.0,
    }
    overrides = detect_overrides(window, current_assignments or {})

    metrics = {
        "period_days": period_days,
        "total_decisions": len(assignments),
        "assigned": total,
        "unassigned": len(unassigned),
        "escalations": len(escalations),
        "per_person": dict(per_person.most_common()),
        "share_pct": shares,
        "per_project": dict(per_project.most_common()),
        "per_rule": dict(per_rule.most_common()),
        "fairness": fairness,
        "overrides": overrides,
    }
    metrics["report_md"] = _render(metrics, title or
                                   f"Assignment allocation report — "
                                   f"last {period_days} day(s)")
    return metrics


def _render(m: dict, title: str) -> str:
    lines = [f"# {title}", "",
             f"Decisions: {m['total_decisions']} "
             f"(assigned {m['assigned']}, unassigned {m['unassigned']}, "
             f"escalations {m['escalations']})", "",
             "## Load per person"]
    for person, count in m["per_person"].items():
        lines.append(f"- {person}: {count} "
                     f"({m['share_pct'].get(person, 0)}%)")
    f = m["fairness"]
    lines += ["",
              f"Balance spread: min {f['min']} / max {f['max']} "
              f"(spread {f['spread']}, stdev {f['stdev']})",
              "", "## Per project"]
    for project, count in m["per_project"].items():
        lines.append(f"- {project}: {count}")
    lines += ["", "## Rules that fired"]
    for rule, count in m["per_rule"].items():
        lines.append(f"- {rule}: {count}")
    lines += ["", f"## Overrides by humans: {len(m['overrides'])}"]
    for o in m["overrides"]:
        lines.append(f"- {o['number']} ({o['project']}): agent -> "
                     f"{o['agent_assignee']}, current -> "
                     f"{o['current_assignee']} [{o['matched_rule']}]")
    return "\n".join(lines) + "\n"
