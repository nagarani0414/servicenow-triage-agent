"""Dynatrace REST client (no MCP).

Token needs: problems.read, metrics.read, logs.read, events.read, entities.read
"""
from __future__ import annotations

import httpx

from ..config import settings
from ..models import CorrelatedSignal


class DynatraceClient:
    def __init__(self, env_url: str | None = None, token: str | None = None):
        self.base = (env_url or settings.dynatrace_env_url).rstrip("/")
        self._http = httpx.Client(
            base_url=self.base, timeout=30.0,
            headers={"Authorization": f"Api-Token {token or settings.dynatrace_api_token}"},
        )

    def active_problems(self, management_zone: str, minutes: int = 240) -> list[CorrelatedSignal]:
        """Open problems in the app's management zone over the last N minutes."""
        r = self._http.get("/api/v2/problems", params={
            "managementZoneSelector": f'name("{management_zone}")',
            "from": f"now-{minutes}m",
            "pageSize": 20,
        })
        r.raise_for_status()
        return [CorrelatedSignal(
            source="dynatrace",
            summary=(f"{p.get('displayId')}: {p.get('title')} "
                     f"(severity={p.get('severityLevel')}, status={p.get('status')})"),
        ) for p in r.json().get("problems", [])]

    def search_logs(self, dql: str, minutes: int = 60) -> list[dict]:
        """Run a DQL log query. TODO: verify the request shape against the
        Dynatrace Logs API v2 docs for your environment version."""
        r = self._http.post("/api/v2/logs/search", json={
            "query": dql, "from": f"now-{minutes}m", "limit": 50})
        r.raise_for_status()
        return r.json().get("results", [])
