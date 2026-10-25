# Agent Supervisor v2

Agent Supervisor is the host-owned reliability and self-healing layer above ULTRON's durable automation queue.

## Milestone 1 — reliability supervision

- Observe recent automation jobs and mission steps.
- Produce per-agent health scores for ORACLE, VECTOR, FORGE, WATCHDOG, SHIPPING, and future agent IDs.
- Produce per-workflow-pack recent success/failure health.
- Normalize repeated failure messages into stable signatures.
- Classify transient provider/JSON/scope errors, QA churn, host-code failures, budget issues, auth/external gates, and review-required failures.
- Allow one bounded local second-chance retry after normal queue retries are exhausted for approved money workflows.
- Suppress duplicate recovery when an equivalent open or completed job already exists.

## Milestone 2 — quarantine + canary recovery

A repeated local engineering/review failure now enters a host-owned quarantine after two distinct failed jobs share the same normalized signature.

When that happens ULTRON:

1. pauses only enabled schedules for the affected workflow pack;
2. leaves unrelated schedules and workflows running;
3. writes a remediation record under `data/agent_remediation/<signature>.json`;
4. fingerprints workflow-affecting source/config files;
5. waits for a changed fingerprint to be loaded by a safely restarted runtime;
6. freezes the observed failure job identities for that version, then launches exactly one canary using the persisted source payload;
7. keeps the lane quarantined if the canary fails/cancels/skips;
8. releases that signature's hold when its canary completes without newer failure evidence; schedules resume only after every hold clears and no later operator pause revoked restoration.

The original failed job does not have to remain in the recent queue window because the supervisor persists the source params, inputs, priority, agent/stage and failure signature in `data/agent_supervisor.sqlite3`.

A resolved quarantine reopens only after a **new distinct failed job** with the same signature appears. Re-scanning old historical failures cannot reopen it.

Canary success covers only the distinct failure job IDs known before enqueue. The
supervisor persists this baseline before touching the queue. A new eligible job ID
for the same signature invalidates that attempt, even if the total failure count
stays the same or the job later changes classification. Invalidation survives
restart. The open canary remains tracked until terminal; its completion cannot
release the hold or certify those newer failures. Another loaded source/config
repair is required before a fresh canary can validate recovery.

If a crash interrupts the supervisor after the queue commits, it adopts the same
durable job by its versioned idempotency key before considering another attempt.
An older open job must finish before a newer loaded repair can be canaried. A
recorded canary remains inspectable after it leaves the bounded queue snapshot.
Legacy running canaries without a persisted baseline, or with malformed evidence,
cannot reopen schedules. Terminal rejection consumes that attempted version; a
newer loaded repair can establish fresh evidence. Remediation packets and
`CANARY_EVIDENCE_REJECTED` / `CANARY_ADOPTED` events expose these decisions.

Python source, workflows, agent definitions, workflow packs and the other fingerprinted
configuration participate in recovery identity. Startup pins the source/configuration
version before workers begin. Editing disk files does not update imported Python or
cached registries: recovery requires a full process restart after active work is safely
finished. There is no coordinated hot-reload procedure.

Status exposes loaded and current source fingerprints and reports `RUNTIME_RELOAD`
during active quarantine when they differ. Changed bytes are not consumed by a stale-runtime canary. A canary
completion for an older version cannot reopen schedules after another source edit;
a failed canary retains its attempted fingerprint so a newer repair remains eligible
after restart. `agent_policy_current` separately reports whether permissions match disk.
The engineering operator's checkpoint is excluded: updating progress must not trigger recovery jobs.

The durable queue owns `schedule_quarantine_holds` by pack and failure signature.
Every active signature acquires a hold before any completed canary releases one.
A signature discovered after the first host pause therefore shares ownership of the
pause. New schedules in a held pack start disabled, and explicit enabling is rejected
until all holds clear. Queue snapshots expose the active hold records.

The queue stores whether each held schedule may resume. Explicitly pausing an already
disabled schedule revokes automatic restoration; restart and later successful canaries
preserve that choice. Startup demand-lane helpers also preserve existing disabled
schedules and skip their bootstrap jobs. A failed release leaves the completed canary
pending, so reconciliation can retry the atomic, idempotent release after restart.

Migration is conservative: already-disabled schedules from an older queue lack reliable
pause ownership and remain disabled after recovery. They require an explicit resume
once holds clear. An exhausted `max_runs` schedule also remains disabled.

## Automatic behavior

Normal queue retries always run before Supervisor recovery.

Supervisor second-chance retries are limited to:
- `active_cash_buyer_scout`
- `direct_employer_application_pack`
- `active_cash_microservice`
- `active_cash_white_label`

Quarantine/canary applies only to local engineering/review/budget failure classes. Auth, payment, approval and other human/external gates are never canaried or bypassed.

Context-admission refusals have their own `CONTEXT` failure kind and
`CONTEXT_GATE` disposition. They remain failed jobs with a visible
`CONTEXT_BLOCKED` recovery state. A refusal is not an observed model failure:
the host may have rejected it before any generation request. Transient words,
numeric sizes resembling HTTP status codes and exhausted retry counters do not
make the refusal retryable.

At the ordinary repeated-failure threshold, only that pack's schedules acquire a
durable `CONTEXT_BLOCKED` hold. It is exposed through `context_holds`, separate
from active engineering quarantines. Source/config fingerprint changes never
launch its canary or release the hold. Legacy active/running context quarantines
retain their hold IDs and any in-flight job identity; migration neither cancels
that job nor certifies its output. Resolved historical holds need their valid,
fingerprint-bound persisted canary job identities; a failure count alone cannot
certify which refusals were resolved. A distinct additional job remains blocked
even after its predecessors leave the queue snapshot. Missing/invalid legacy
identity proof requires review. Other packs and user-paused schedules keep their
state.

Context gate counts use all durable rows in one SQLite read transaction. Display
bodies remain bounded separately; older unresolved holds/refusals cannot fall
out of `next_action` just because newer history fills those windows.

Verify complete-request eligibility and the exact selected model before an
explicit retest. Decomposition or a calibrated capacity decision needs its own
acceptance evidence; code changes, test counts and metadata alone are insufficient.
The existing queue hold-release operation remains separate and must preserve all
other owners and user pause intent. This classification does not enlarge context,
download a model, run a model or resolve the 21 policy-heavy default context gates.

## Safety boundary

Agent Supervisor does **not**:

- send outreach;
- submit a job application;
- answer work-authorization/legal attestations;
- approve external actions;
- publish externally;
- accept a contract;
- spend money;
- create or falsify a payment/settlement record.

Human and external-action gates remain authoritative.

## Health and status

Runtime database:

`data/agent_supervisor.sqlite3`

Remediation packets:

`data/agent_remediation/`

Runtime endpoint:

`GET /api/agent-supervisor`

Normal `ULTRON_CHAT_CONTROL_WINDOWS.py --json status` includes:
- supervisor version;
- code fingerprint;
- agent health;
- pack health;
- active quarantines;
- current next action;
- recent bounded recoveries;
- recent Supervisor events.

Default reconcile cadence is 20 seconds and can be changed with:

`ULTRON_AGENT_SUPERVISOR_SECONDS`

## Health states

### Agent health
- **GREEN**: 80–100
- **AMBER**: 55–79
- **RED**: below 55

### Pack health
- **GREEN**: >= 75% completed among recent completed/failed observations
- **AMBER**: 40–74%
- **RED**: below 40% when enough observations exist
- **LEARNING**: fewer than three recent terminal observations

These are engineering signals, not claims about business performance.

## Regression tests

Focused tests:

`python -m unittest tests.test_agent_supervisor tests.test_agent_supervisor_wiring -q`

Real SQLite queue/supervisor integration, including shared holds, operator intent,
concurrent pause, restart, release failure, migration and startup behavior:

`python -m unittest tests.test_schedule_quarantine_holds tests.test_automation -q`

Canary evidence, restart, interrupted launch, migration and snapshot-window acceptance:

`python -m unittest tests.test_supervisor_canary_evidence -q`

The manually dispatched direct-employer yield workflow also includes Supervisor tests in:

`.github/workflows/direct-employer-yield.yml`


## Milestone 3 — yield observability

The conservative yield funnel in `engine/agent_yield.py` is available through
`GET /api/agent-supervisor` under `yield` and in the regular Chat Control status.

For the current direct-employer/life-science packs it reports:

- recent observed jobs, completed, failed, open and terminal completion rate;
- QA revision-limit churn;
- human-approval gates;
- direct-employer application packs ready for human review **only** when job COMPLETE,
  host QA PASS, and all four required output audit paths are present;
- a prioritized list of recent blocked jobs (QA churn ahead of other failures).

This is **read-only** and bounded to the queue snapshot. Completing a generated
application pack never counts as an application submitted. The supervisor leaves
`verified_applications_submitted` and `verified_revenue` as unknown unless a
separate trusted confirmation source is integrated. It never invents income or
conversion counts.

Regression tests: `python -m unittest tests.test_agent_yield -q`.
