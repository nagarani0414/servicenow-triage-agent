// Business Rule: "Triage Agent Webhook"
// Table: incident | When: after | Insert: true, Update: true
// Condition (example): state changes to New — tune to your flow so the
// agent fires once per incident, not on every update.
//   gs.getSession().isInteractive() == false  (avoid loops from the agent's own updates)
(function executeRule(current, previous) {
    // Don't fire when the agent itself just updated the ticket.
    if (current.work_notes.changes() && !gs.getSession().isInteractive()) {
        // still fine to proceed — adjust to your loop-prevention policy
    }
    try {
        var msg = new sn_ws.RESTMessageV2('Triage Agent', 'incident-event');
        msg.setRequestBody(JSON.stringify({
            number: current.number.toString(),
            sys_id: current.sys_id.toString(),
            event: previous ? 'updated' : 'created'
        }));
        var resp = msg.execute();
        gs.info('Triage agent webhook -> HTTP ' + resp.getStatusCode());
    } catch (e) {
        gs.error('Triage agent webhook failed: ' + e.message);
    }
})(current, previous);