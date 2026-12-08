# Scoped OAuth service account (ServiceNow side)

The agent gets its own identity — never reuse a human's credentials.

1. **Service account user** (System Security → Users): e.g. `svc.triage.agent`.
   - Active, no interactive login, strong random password in the vault.
   - Roles (least privilege for the pilot):
     - `rest_service` — call Table API
     - `itil` — read/write incidents (narrow further with ACLs if your
       instance supports per-table write ACLs for the account)
     - Read on `sc_task`, `sys_user_grmember`, `kb_knowledge`
   - No admin, no `security_admin`, no HR/finance table access.
2. **OAuth app** (System OAuth → Application Registry → New → OAuth API
   endpoint for external clients):
   - Name: `Triage Agent`
   - Copy the Client ID / Client Secret into the agent's `.env`
     (`SNOW_CLIENT_ID`, `SNOW_CLIENT_SECRET`) along with the service
     account username/password.
3. **Verify**: `curl` the token endpoint, then
   `GET /api/now/table/incident?sysparm_limit=1` with the bearer token.
4. **Review quarterly**: check the account's login history and the roles —
   this is the identity your auditors will ask about.
