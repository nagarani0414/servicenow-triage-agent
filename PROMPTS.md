# Build prompts — paste into Copilot Chat or Devin

The repo is a working scaffold. Each prompt below finishes one piece.
Work in order; run `pytest` after each step.

## Option A — Copilot Chat (VS Code, repo open)

### 1. Harden the ServiceNow client
> In `src/clients/servicenow.py`: add retry with exponential backoff on
> 429/5xx, add a `get_kb_articles(ci_name, keywords)` method hitting
> `/api/now/table/kb_knowledge` (workflow state = published), and add request
> logging that redacts the Authorization header. Keep everything REST-only —
> no MCP. Add unit tests with mocked httpx responses.

### 2. Finish the Dynatrace client
> In `src/clients/dynatrace.py`: the `search_logs` DQL call is a stub.
> Implement it against the real Dynatrace Logs API v2 for our environment,
> add an `active_problems` variant that filters by entity tags
> (e.g. `app:amisys`), and handle pagination. Verify response shapes against
> the Dynatrace API docs; don't guess field names.

### 3. Finish the Control-M client
> In `src/clients/controlm.py`: verify the AAPI endpoints against our
> Control-M version's Automation API docs and correct them — I believe job
> listing is `POST /run/jobs/status` with a criteria body, log fetch is
> `GET /run/job/{jobId}/log`. Add `rerun_job` / `set_job_ok` methods but gate
> them behind an explicit `allow_remediation=False` flag (default off).

### 4. Enrichment quality
> In `src/triage/enricher.py`: improve `_keywords` (TF-IDF-ish against past
> incident corpus or a simple noun-phrase extractor), add KB article lookup
> into the work note, and make confidence a weighted blend with the weights
> in `src/config.py` so they're tunable without code changes.

### 5. Workload policy from real data
> In `src/triage/workload.py`: replace the hardcoded `PRIORITY_WEIGHT` with
> weights derived from our historical data — write a script
> `scripts/derive_weights.py` that queries resolved incidents from the last
> 90 days via the ServiceNow client and sets each priority's weight to its
> median resolution time in hours, normalized so P4 = 1.0.

### 6. ServiceNow-side config
> Review `servicenow_config/`. Generate the exact Outbound REST Message +
> Business Rule for our instance, including a shared-secret header
> (`X-Agent-Secret`) validated in `src/api/webhook.py`. Add the secret check
> to the webhook.

## Option B — Devin (one-shot handoff)

> You have a scaffold for an internal ServiceNow incident triage agent at
> `servicenow-triage-agent/` (Python/FastAPI, REST-only — MCP is not allowed
> in this environment). Your job:
> 1. Implement every TODO and stub across `src/` so the service runs end to
>    end against mocked clients.
> 2. Add `tests/` coverage for the enricher, workload scorer, and webhook
>    (mock all three external clients with the fixtures in
>    `tests/fixtures/`).
> 3. `pytest` must pass; `ruff` (or flake8) must be clean.
> 4. Keep `DRY_RUN=true` as the default — the agent must never write to
>    ServiceNow unless explicitly configured otherwise.
> 5. Do not invent API field names: verify ServiceNow Table API, Dynatrace
>    API v2, and Control-M AAPI shapes from their official docs and note any
>    assumption in code comments.
> 6. Summarize what you changed, what you couldn't verify without access to
>    our internal instances, and what the human must configure (env vars,
>    sys_ids in `app_mapper.py`, ServiceNow business rule).
>
> Constraints: no PHI in logs or fixtures — use synthetic data only. No
> hardcoded secrets. Small, reviewable commits.
