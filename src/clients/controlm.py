"""Control-M Automation API client (no MCP).

TODO: verify endpoint shapes against your Control-M version's AAPI docs —
job listing is typically POST /run/jobs/status with a criteria body.
Remediation actions (rerun / setToOk) are intentionally NOT implemented yet;
add them behind an explicit flag when the team approves that autonomy level.
"""
from __future__ import annotations

import httpx

from ..config import settings
from ..models import CorrelatedSignal


class ControlMClient:
    def __init__(self, aapi_url: str | None = None, token: str | None = None):
        self.base = (aapi_url or settings.ctm_aapi_url).rstrip("/")
        tok = token or settings.ctm_api_token
        self._http = httpx.Client(
            base_url=self.base, timeout=30.0,
            headers={"Authorization": f"Bearer {tok}"} if tok else {},
        )

    def failed_jobs(self, application: str, hours: int = 12) -> list[CorrelatedSignal]:
        """Jobs for the app that ended not-OK recently."""
        r = self._http.post("/run/jobs/status", json={
            "application": application,
            "status": ["Ended Not OK"],
        })
        r.raise_for_status()
        return [CorrelatedSignal(
            source="control-m",
            summary=(f"Job {j.get('name')} ({j.get('jobId')}) ended "
                     f"{j.get('status')}: {j.get('description', '')}"),
        ) for j in r.json().get("statuses", [])]

    def job_log(self, job_id: str) -> str:
        r = self._http.get(f"/run/job/{job_id}/log")
        r.raise_for_status()
        return r.json().get("output", "")
