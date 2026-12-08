"""Storm detection: a burst of similar incidents is one problem, not many.

Groups incidents by (app, service offering); when >= threshold incidents
land inside any sliding window of window_minutes, they form a storm —
route/assign once as a major incident instead of N separate assignments.
"""
from __future__ import annotations

from datetime import datetime, timezone


def _parse_ts(value: str) -> datetime:
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def detect_storms(incidents: list[dict],
                  window_minutes: int = 30,
                  threshold: int = 5) -> list[dict]:
    """Each incident dict: number, app, offering, opened_at (ISO)."""
    groups: dict[tuple[str, str], list[dict]] = {}
    for inc in incidents:
        try:
            opened = _parse_ts(inc.get("opened_at", ""))
        except (ValueError, TypeError):
            continue
        key = ((inc.get("app") or "").lower(),
               (inc.get("offering") or "").lower())
        groups.setdefault(key, []).append(
            {"number": inc.get("number", ""), "opened": opened})

    storms: list[dict] = []
    for (app, offering), items in groups.items():
        items.sort(key=lambda i: i["opened"])
        best: list[dict] = []
        left = 0
        for right in range(len(items)):
            while (items[right]["opened"] - items[left]["opened"]
                   ).total_seconds() > window_minutes * 60:
                left += 1
            if right - left + 1 > len(best):
                best = items[left:right + 1]
        if len(best) >= threshold:
            storms.append({
                "app": app, "offering": offering, "count": len(best),
                "numbers": [i["number"] for i in best],
                "first": best[0]["opened"].isoformat(),
                "last": best[-1]["opened"].isoformat(),
                "window_minutes": window_minutes,
            })
    return storms
