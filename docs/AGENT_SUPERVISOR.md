# Agent Supervisor v1

Agent Supervisor is the host-owned reliability layer above ULTRON's durable automation queue.

## What it does

- Observes recent automation jobs and mission steps.
- Produces per-agent health scores for ORACLE, VECTOR, FORGE, WATCHDOG, SHIPPING, and any future agent IDs seen in mission history.
- Produces per-workflow-pack recent success/failure health.
- Normalizes repeated failure messages into stable signatures.
- Classifies failures as transient, QA churn, host-code, budget, auth/external gate, or review-required.
- Allows one bounded local **second-chance** retry after the normal queue retry budget is exhausted for:
  - `active_cash_buyer_scout`
  - `direct_employer_application_pack`
  - `active_cash_microservice`
  - `active_cash_white_label`
- Suppresses duplicate recovery when an equivalent open or completed job already exists.
- Marks repeated engineering/review signatures as **advisory quarantine** so more workload is not blindly piled onto the same failing path.
- Exposes a single next engineering/operator action through `GET /api/agent-supervisor`.
- Adds the supervisor summary to `ULTRON_CHAT_CONTROL_WINDOWS.py status`.

## What it never does

Agent Supervisor does **not**:

- send outreach;
- submit job applications;
- approve external actions;
- answer legal attestations;
- publish externally;
- spend money;
- accept contracts;
- record a payment that was not independently verified.

Existing human and external-action gates remain authoritative.

## Recovery policy

The durable queue gets the first opportunity to recover transient failures.

Agent Supervisor only adds a second chance when:

1. the job is `FAILED`;
2. the failure is one of the approved transient classes;
3. the queue's normal transient retry allowance has already been exhausted;
4. the workflow pack is in the bounded second-chance allowlist;
5. no equivalent open or completed job already exists; and
6. the source job has not already received a supervisor recovery.

QA revision loops, host-code bugs, budget failures, auth failures, payment/external gates, and unknown failures are **not** blindly retried.

## Health states

### Agent health

- **GREEN**: score 80–100.
- **AMBER**: score 55–79.
- **RED**: score below 55.

The score is derived from recent observed mission failures and revision pressure. It is an engineering signal, not a performance claim.

### Pack health

The supervisor looks at recent terminal jobs for each pack.

- **GREEN**: recent completed-vs-failed success rate >= 75%.
- **AMBER**: 40–74%.
- **RED**: below 40% when enough observations exist.
- **LEARNING**: fewer than three recent completed/failed observations.

## Runtime integration

Runtime creates:

`data/agent_supervisor.sqlite3`

The supervisor starts as a daemon thread after the automation queue starts. Default reconcile cadence is 20 seconds and can be changed with:

`ULTRON_AGENT_SUPERVISOR_SECONDS`

The runtime endpoint is:

`GET /api/agent-supervisor`

Normal remote status includes:

- agent health;
- pack health;
- current next action;
- advisory quarantine count;
- recent bounded recoveries.

## Tests

Focused tests:

`python -m unittest tests.test_agent_supervisor tests.test_agent_supervisor_wiring -q`

Agent Supervisor is also included in `.github/workflows/direct-employer-yield.yml`.
