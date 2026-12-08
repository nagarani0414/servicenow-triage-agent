# Outbound REST Message setup (ServiceNow side)

Creates the `Triage Agent / incident-event` message the Business Rule calls.

1. Go to **System Web Services → Outbound → REST Message** → New.
   - Name: `Triage Agent`
   - Endpoint: `https://<agent-host>:8000/api/v1/incident-event`
   - Authentication: None (we use a shared-secret header instead —
     simpler to rotate than mutual TLS for a pilot).
2. In **HTTP Request** (child table), New:
   - Name: `incident-event`
   - HTTP Method: POST
   - Endpoint: (inherits parent)
3. In **HTTP Headers** for that request, add:
   - `Content-Type: application/json`
   - `X-Agent-Secret: <same value as AGENT_SHARED_SECRET in the agent .env>`
4. Test with **Test** → paste a sample body:
   ```json
   {"number": "INC0012345", "sys_id": "abc123...", "event": "created"}
   ```
   Expect `200` and a JSON decision payload.
5. Attach the Business Rule in `business_rule.js` to the `incident` table.

**Loop prevention:** the agent's own `update_incident` writes a work note,
which fires the Business Rule again. Guard with a condition on the rule
(e.g. only fire when `state` is New, or skip when the last work note is from
the agent's service account). Pick one before go-live.
