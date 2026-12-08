servicenow-triage-agent — always-on project rules
What this is
Internal incident triage & enrichment service for the production support team.
ServiceNow incident (create/update) → Business Rule → outbound REST message →
FastAPI webhook → enrich (Dynatrace + Control-M + similar past incidents) →
post work note with suspected cause + confidence → assign via workload scoring.
Runs INSIDE the corporate network. Dry-run default.
Architecture — non-negotiable
REST-only. No MCP servers anywhere — ServiceNow is not on MCP (corporate restriction).
ServiceNow: Table API with scoped OAuth (src/clients/servicenow.py).
  Dynatrace: Problems API v2 + log search, REST (src/clients/dynatrace.py).
  Control-M: Automation API, REST (src/clients/controlm.py).
NEVER put real instance URLs, tokens, passwords, or sys_ids in the repo.
  All settings come from environment variables (src/config.py, see .env.example).
  DRY_RUN=true is the default: log every decision, change nothing in ServiceNow.
Code conventions
FastAPI app in src/api/webhook.py: GET /health, POST /api/v1/incident-event.
Thin endpoints; business logic in src/triage/ and src/clients/.
After every change: run pytest (must stay green, currently 8/8) and keep
  ruff/flake8 clean. New integrations need tests.
Update README.md when adding endpoints.
Assignment logic (do not "simplify" this)
14 apps in APP_ASSIGNMENT_MAP (src/triage/app_mapper.py): portico,
  statefiles, cenprov, icertis, capitation, pisces, fwa, orchestration, e4d,
  crp, amisys, wellcare, batch load, auto load.
Each app maps to an assignment group, a Dynatrace management zone
  (APP_MANAGEMENT_ZONE), and a Control-M application (APP_CTM_APPLICATION).
Per-app assignee pools (APP_ASSIGNEE_POOL): new incidents go to the pool
  member with the fewest currently-assigned open incidents + SCTasks.
  Tie-break: fewer P1/P2, then pool order. Empty pool → fall back to
  group-wide weighted scoring.
Workload weights (src/triage/workload.py): P1=10, P2=5, P3=2, P4=1,
  SCTask=2, in-progress ×1.25. High-priority cap skips overloaded members.
Guardrails for a healthcare payer
Logs and tickets can carry member data: keep all processing inside the
  corporate network; never send incident content to public AI APIs.
The agent suggests and enriches; it never auto-remediates. Assignment happens
  only when confident AND dry-run is off.