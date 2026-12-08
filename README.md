# ServiceNow Incident Triage & Enrichment Agent

An internal agent service for the production support team. When a ServiceNow
incident is created or updated, the agent:

1. **Enriches** — pulls correlated Dynatrace problems, Control-M batch
   failures, similar past incidents, and posts a work note with a suspected
   root cause.
2. **Routes** — maps the app (Portico, Amisys, Capitation, …) to the owning
   assignment group.
3. **Assigns** — each app has a small pool of designated owners
   (`APP_ASSIGNEE_POOL` in `src/triage/app_mapper.py`); new incidents go to
   whoever in the pool has the fewest currently-assigned open items. Apps
   without a configured pool fall back to weighted scoring across the whole
   assignment group.

Architecture is **REST-only** (no MCP servers — restricted in this
environment). The agent runs **inside the corporate network** as a small
Python/FastAPI service.

```
ServiceNow incident (create/update)
   │  Business Rule → Outbound REST Message {number, sys_id}
   ▼
Agent service (FastAPI, internal network, DRY_RUN=true by default)
   ├─ ServiceNow client  → incident details, similar past incidents, open work
   ├─ Dynatrace client   → active problems in the app's management zone
   ├─ Control-M client   → failed jobs for the app
   ├─ Enricher           → work note + suggested group + confidence score
   └─ Workload scorer    → weighted assignment → assigned_to
   ▼
ServiceNow (enrichment work note; assignment only when confident
            AND dry-run is off)
```

## Layout

```
src/
  config.py            # all settings from env vars — no hardcoded secrets
  models.py            # dataclasses: IncidentRef, Enrichment, WorkItem, ...
  clients/
    servicenow.py      # Table API: read incidents/tasks, write notes/assignment
    dynatrace.py       # Problems API v2 + log search (REST)
    controlm.py        # Automation API: job status, logs (REST)
  triage/
    app_mapper.py      # app → assignment group / Dynatrace zone / CTM app
    enricher.py        # correlation + work-note rendering + confidence
    request_creation.py # Service Catalog order_now + SCTASK assignment
    description_parser.py # Project Name / Service Offering from descriptions
    routing.py         # per-record-type assignee routing (loads routing.json)
    policy.py          # load caps, PTO/unavailable, on-call preference
    priority.py        # priority validation (advisory suggestions)
    workload.py        # weighted workload scoring + assignee picking
    assignment_log.py  # append-only JSONL audit log of every decision
    escalation.py      # ack-timeout detection + re-route planning
    storm.py           # incident-burst (storm) detection
    batch_intake.py    # Control-M failure -> routed incident payload
    reports.py         # allocation reports, digest, override detection
  api/
    webhook.py         # FastAPI: POST /api/v1/incident-event, GET /health
                       #          POST /api/v1/create-request
                       #          POST /api/v1/route-assignment
                       #          POST /api/v1/controlm-failure
                       #          POST /api/v1/check-escalations
                       #          POST /api/v1/detect-storms
                       #          GET|POST /api/v1/report
config/
  routing.json         # PEOPLE FILE: projects, service offerings, names —
                       # edit this, not the code (schema below)
servicenow_config/
  business_rule.js       # incident trigger → calls the agent webhook
  outbound_rest_message.md  # REST message setup steps
  oauth_setup.md         # scoped OAuth service-account setup steps
tests/
  test_workload.py       # workload scoring tests (run: pytest)
  test_routing.py        # description parsing + routing rules
  test_routing_config.py # routing.json loader
```

## Assignment routing (config/routing.json)

Who gets a record depends on its type. Project Name and Service Offering
are parsed from the record's description (labeled lines like
`Project Name: ...` / `Service Offering: ...`):

| Record type | Routed by | People source in routing.json |
|---|---|---|
| Incident | Service Offering + Project Name | `incidents[]` |
| Incident Task | Service Offering + Project Name (own table) | `incident_tasks[]` |
| Change Request | Project Name only | `changes[]` |
| Catalog Task (SCTASK) | Application — separate pool, different people | `sctask_pools{}` |

Each entry lists `assignees` as `{"name": ..., "sys_id": ...}` — the sys_id
may stay blank until known (the name is then used as the id). Use `"*"` for
an offering/project that should match anything. Lookup order for
incidents/incident tasks: exact offering+project → offering only →
project only → per-app pool (`app_pools{}` / `APP_ASSIGNEE_POOL`). SCTASKs
never fall back to the incident pool. When a rule names several people,
the one with the fewest currently-assigned open items wins. Query it live
via `POST /api/v1/route-assignment` (recommend-only, never writes).

## Policy, escalation, storms, reports

All configured in `config/routing.json`, all recommend-only by default:

- **Load caps & availability** — `limits.max_total_open` /
  `max_high_priority` (null = no cap), `availability.pto` /
  `unavailable`, and `on_call` (preferred for PROD offerings). Skipped
  people are reported with reasons in every decision.
- **Priority validation** — PROD + outage language suggests a priority
  bump (advisory only, returned as `priority_advice`).
- **Ack escalation** — `POST /api/v1/check-escalations` finds assignments
  still in New state past their window (P1 15m, P2 30m, P3 2h, P4 4h) and
  plans a re-route excluding the current assignee.
- **Storm detection** — `POST /api/v1/detect-storms` groups bursts
  (default ≥5 same app+offering within 30 min) as major-incident
  candidates.
- **Control-M intake** — `POST /api/v1/controlm-failure` turns a failed
  job into an incident payload stamped with the project/offering labels
  from `batch_mapping{}`, routes it, and (live mode only) creates it.
- **Change tasks & approvals** — record types `ctask` and `approval`
  route on Project Name like changes do.
- **Audit log & reports** — every decision is appended to
  `data/assignment_log.jsonl`. `GET /api/v1/report?period=daily|weekly|monthly`
  renders the allocation review: per-person load + share, per-project
  volume, rule hit-rates, balance spread, escalations, unassigned count.
  `POST /api/v1/report` with current ServiceNow assignees adds human
  override detection — the feedback that shows which rules are wrong.

## Quick start (local, mocked)

```bash
cd servicenow-triage-agent
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # fill in real values only inside the corporate network
uvicorn src.api.webhook:app --reload --port 8000
curl localhost:8000/health
```

`DRY_RUN=true` is the default: the agent logs every decision and changes
nothing in ServiceNow. Flip it only after the pilot review.

## Continuing the build

Open the repo in VS Code and paste prompts from **PROMPTS.md** into
Copilot Chat — one per module — or hand the whole repo to Devin with the
one-shot handoff prompt there.

## Guardrails (non-negotiable for a healthcare payer)

- **Dry-run first.** Read-only enrichment for the pilot; assignment and any
  remediation stay behind `DRY_RUN=false` + confidence threshold.
- **Least privilege.** One scoped service account per integration
  (ServiceNow OAuth app, Dynatrace token with only
  `problems.read/metrics.read/logs.read/events.read`, Control-M role limited
  to the team's applications).
- **No PHI in prompts/logs.** The agent consumes operational metadata (job
  names, error codes, ticket fields) — treat any log payload that *could*
  contain member data as PHI by default.
- **Audit everything.** Every assignment decision is posted as a work note
  with its reasoning and load snapshot.
- **Never auto-close.** The agent enriches, recommends, and assigns — it
  never resolves or closes tickets.
- **Requests go through the catalog only.** Creating a request means
  ordering a catalog item (`order_now`, REQ → RITM → SCTASK) and assigning
  the SCTASK(s) to the app's group — never creating raw `sc_request` rows.
  The calls execute from this in-network service, not from a Devin session
  (see `src/triage/request_creation.py`).
