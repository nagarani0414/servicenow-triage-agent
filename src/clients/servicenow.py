"""ServiceNow Table API client (REST-only, no MCP).

Auth: OAuth password-grant with a scoped service account is preferred;
falls back to basic auth for local development against a PDI.
"""
from __future__ import annotations

import httpx

from ..config import settings
from ..models import IncidentRef, WorkItem

# States that count as "still somebody's problem"
OPEN_INCIDENT = "stateNOT IN6,7,8"      # not Resolved / Closed / Canceled
OPEN_SCTASK = "stateNOT IN3,4,7"        # not Closed Complete / Incomplete / Cancelled


class ServiceNowClient:
    def __init__(self, instance_url: str | None = None):
        base = (instance_url or settings.snow_instance_url).rstrip("/")
        self.base = base
        self._token: str | None = None
        self._http = httpx.Client(base_url=base, timeout=30.0)
        self._user_id_cache: dict[str, str] = {}

    # ------------------------------------------------------------------ auth
    def _oauth_token(self) -> str:
        if self._token:
            return self._token
        resp = self._http.post("/oauth_token.do", data={
            "grant_type": "password",
            "client_id": settings.snow_client_id,
            "client_secret": settings.snow_client_secret,
            "username": settings.snow_username,
            "password": settings.snow_password,
        })
        resp.raise_for_status()
        self._token = resp.json()["access_token"]
        return self._token

    def _headers(self) -> dict:
        if settings.snow_client_id:
            return {"Authorization": f"Bearer {self._oauth_token()}"}
        return {}

    def _auth(self):
        if settings.snow_client_id:
            return None
        return (settings.snow_username, settings.snow_password)

    def _get(self, path: str, params: dict):
        r = self._http.get(path, params=params, headers=self._headers(), auth=self._auth())
        r.raise_for_status()
        return r.json().get("result", [])

    # ------------------------------------------------------------------ reads
    def get_incident(self, sys_id: str) -> IncidentRef:
        """Fetch one incident with the fields the triage engine needs."""
        r = self._http.get(
            f"/api/now/table/incident/{sys_id}",
            params={"sysparm_fields":
                    "number,sys_id,short_description,description,priority,"
                    "state,cmdb_ci,assignment_group,assigned_to",
                    "sysparm_display_value": "true"},
            headers=self._headers(), auth=self._auth(),
        )
        r.raise_for_status()
        d = r.json()["result"]

        def _ref(v):
            return v.get("display_value", "") if isinstance(v, dict) else str(v or "")

        return IncidentRef(
            number=d.get("number", ""), sys_id=d.get("sys_id", ""),
            short_description=d.get("short_description", "") or "",
            description=d.get("description", "") or "",
            priority=str(d.get("priority", "4")),
            state=_ref(d.get("state")),
            cmdb_ci=_ref(d.get("cmdb_ci")),
            assignment_group=d.get("assignment_group", "") if isinstance(d.get("assignment_group"), str) else "",
            assigned_to=d.get("assigned_to", "") if isinstance(d.get("assigned_to"), str) else "",
        )

    def find_similar_incidents(self, ci_name: str, keywords: str, limit: int = 3) -> list[dict]:
        """Recently resolved incidents on the same CI — the agent's memory."""
        q = (f"cmdb_ciLIKE{ci_name}^short_descriptionLIKE{keywords}"
             f"^stateIN6,7^ORDERBYDESCresolved_at")
        return self._get("/api/now/table/incident", {
            "sysparm_query": q,
            "sysparm_fields": "number,short_description,close_notes",
            "sysparm_limit": limit,
        })

    def get_group_open_work(self, group_sys_id: str) -> dict[str, list[WorkItem]]:
        """Active incidents + SCTASKs in a group, bucketed by assignee sys_id."""
        items: dict[str, list[WorkItem]] = {}
        for table, state_filter, kind in (
            ("incident", OPEN_INCIDENT, "incident"),
            ("sc_task", OPEN_SCTASK, "sctask"),
        ):
            rows = self._get(f"/api/now/table/{table}", {
                "sysparm_query": f"assignment_group={group_sys_id}^{state_filter}",
                "sysparm_fields": "number,priority,state,assigned_to",
                "sysparm_limit": 500,
            })
            for row in rows:
                user = row.get("assigned_to") or "__unassigned__"
                items.setdefault(user, []).append(WorkItem(
                    id=row.get("number", ""), kind=kind,
                    priority=str(row.get("priority", "4")),
                    state=str(row.get("state", "")),
                ))
        return items

    def get_group_members(self, group_sys_id: str) -> list[str]:
        """Sys_ids of users in the assignment group."""
        rows = self._get("/api/now/table/sys_user_grmember", {
            "sysparm_query": f"group={group_sys_id}",
            "sysparm_fields": "user",
            "sysparm_limit": 200,
        })
        return [r.get("user") for r in rows if r.get("user")]

    def resolve_user_sys_id(self, name: str) -> str:
        """Look up a sys_user sys_id by display name ('' if not found)."""
        if name in self._user_id_cache:
            return self._user_id_cache[name]
        rows = self._get("/api/now/table/sys_user", {
            "sysparm_query": f"name={name}",
            "sysparm_fields": "sys_id,name",
            "sysparm_limit": 1,
        })
        sys_id = rows[0].get("sys_id", "") if rows else ""
        self._user_id_cache[name] = sys_id
        return sys_id

    def get_open_work_for_users(self, user_ids: list[str]
                                ) -> dict[str, list[WorkItem]]:
        """Each person's CURRENT open workload, across all groups.

        Counts open incidents, SCTASKs, and incident tasks assigned to the
        person — checked before assigning so balancing uses real load, not
        just work inside one group. Keys are the ids passed in; an id that
        is a display name (routing.json sys_id left blank) is resolved via
        sys_user first. Unresolvable ids return an empty list.
        """
        items: dict[str, list[WorkItem]] = {u: [] for u in user_ids}
        for uid in user_ids:
            is_sys_id = len(uid) == 32 and all(
                c in "0123456789abcdef" for c in uid.lower())
            sys_id = uid if is_sys_id else self.resolve_user_sys_id(uid)
            if not sys_id:
                continue
            for table, state_filter, kind in (
                ("incident", OPEN_INCIDENT, "incident"),
                ("sc_task", OPEN_SCTASK, "sctask"),
                ("incident_task", OPEN_SCTASK, "inctask"),
            ):
                rows = self._get(f"/api/now/table/{table}", {
                    "sysparm_query": f"assigned_to={sys_id}^{state_filter}",
                    "sysparm_fields": "number,priority,state",
                    "sysparm_limit": 500,
                })
                for row in rows:
                    items[uid].append(WorkItem(
                        id=row.get("number", ""), kind=kind,
                        priority=str(row.get("priority", "4")),
                        state=str(row.get("state", "")),
                    ))
        return items

    # ----------------------------------------------------------------- writes
    def create_incident(self, fields: dict) -> dict:
        """Create an incident via the Table API (used by Control-M intake)."""
        r = self._http.post("/api/now/table/incident", json=fields,
                            headers=self._headers(), auth=self._auth())
        r.raise_for_status()
        return r.json().get("result", {})

    def add_work_note(self, sys_id: str, note: str) -> None:
        r = self._http.patch(f"/api/now/table/incident/{sys_id}",
                             json={"work_notes": note},
                             headers=self._headers(), auth=self._auth())
        r.raise_for_status()

    # ------------------------------------------- service catalog requests
    def order_catalog_item(self, item_sys_id: str, variables: dict,
                           requested_for: str = "") -> dict:
        """Order a catalog item via the Service Catalog API.

        This is the only supported way to create a request: it builds the
        REQ → RITM → SCTASK chain with catalog workflow and approvals.
        Never create raw sc_request rows via the Table API.
        """
        body: dict = {"sysparm_quantity": 1, "variables": variables}
        if requested_for:
            body["requested_for"] = requested_for
        r = self._http.post(
            f"/api/sn/sc/v1/servicecatalog/items/{item_sys_id}/order_now",
            json=body, headers=self._headers(), auth=self._auth())
        r.raise_for_status()
        return r.json().get("result", {})

    def get_request_tasks(self, request_sys_id: str) -> list[dict]:
        """SCTASKs belonging to a request (via their RITM's request)."""
        return self._get("/api/now/table/sc_task", {
            "sysparm_query": f"request_item.request={request_sys_id}",
            "sysparm_fields": "number,sys_id,assignment_group,state",
            "sysparm_limit": 50,
        })

    def update_sc_task(self, sys_id: str, fields: dict) -> None:
        r = self._http.patch(f"/api/now/table/sc_task/{sys_id}",
                             json=fields,
                             headers=self._headers(), auth=self._auth())
        r.raise_for_status()

    def update_incident(self, sys_id: str, fields: dict) -> None:
        r = self._http.patch(f"/api/now/table/incident/{sys_id}",
                             json=fields,
                             headers=self._headers(), auth=self._auth())
        r.raise_for_status()
