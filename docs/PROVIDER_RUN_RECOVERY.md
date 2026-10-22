# Provider run recovery

An unresolved provider request blocks automatic retries, STEP, RESUME and auto
startup. Sending a stop request does not prove that remote work stopped.

`POST /api/missions/{mission_id}/provider-reconcile` performs an operator-triggered
status check. It reads the mission's saved request ledger; request body fields
cannot supply a replacement provider, endpoint, credential, run ID or terminal
claim. No background polling or model generation is added.

For a known native StarNet async run, the adapter uses the existing authenticated
`GET /v1/runs/{run_id}` contract. Each invocation checks at most eight pending
requests, rotating the saved selection so unresolved identities do not starve
later known runs. Each GET has a three-second I/O timeout, deadline checks between body
chunks and a one-MiB response limit. Redirects are refused. An already admitted
I/O read can take its timeout before the next deadline check; this is not a
remote cancellation guarantee.

Before a new generation POST, the host saves its request/session identity,
transport, model and a SHA-256 binding to the exact configured endpoint and
credential scope. The binding contains no plaintext credential or endpoint.
Changing either makes old evidence ineligible for this automatic lookup. This
binding identifies the configured access scope; it does not verify a human
account, establish key-rotation equivalence or attest a provider installation.

| Observation | Local result |
| --- | --- |
| Matching run ID and recognized terminal status under the original scope | Save lifecycle proof and require manual recovery review |
| Matching recognized nonterminal status | Save observation; retain pending/stop facts and retry fence |
| Missing or different run ID, conflicting status, echoed session/model mismatch | Keep uncertainty; report BLOCKED |
| HTTP/authentication failure, 404, timeout, redirect or oversized response | Keep uncertainty; absence or termination is not inferred |
| Unknown creation outcome without a run ID | Keep uncertainty; no supported request-ID lookup is assumed |
| Sync completion ID or legacy run without saved access scope | Keep uncertainty; do not treat it as a native async run |
| Request/provider changes during the GET | Discard stale observation |
| State persistence failure | Keep the in-memory retry fence; do not accept undurable proof |

The response includes `read_only`, bounded per-request outcomes,
`remaining_pending` and `recovery_review_required`. The durable receipt is in the
mission's `provider_reconciliation` field; accepted terminal facts also remain
in the corresponding `provider_runs` entry. Raw provider output and error bodies
are excluded from this receipt. A check does not apply model output, add token
estimates, mark a mission complete, restart a worker or requeue a job.

A terminal observation sets a durable queue recovery hold. For an eligible
nonterminal mission, an operator may separately choose STEP or RESUME after
review; existing cancellation, QA, budget and artifact/action approval gates
still apply. Terminal missions remain terminal, and failed queue jobs are not
automatically replayed by this check or a runtime restart.

Unknown creation outcomes, old runs without scope evidence, changed credentials
and external account identity still need a provider-supported identity/lookup
bridge and verified acceptance. There is no force-clear or caller-attested
terminal shortcut. Cloud fixtures verify this local contract using loopback
HTTP, actual state reconstruction and SQLite; live providers and installed
Windows behavior remain unverified.
