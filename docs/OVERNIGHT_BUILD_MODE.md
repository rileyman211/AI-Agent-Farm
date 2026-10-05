# ULTRON Overnight / Vacation Mode

Use this mode when the operator is away but wants ULTRON to continue doing useful local work.

## Safety boundary

ULTRON may research, plan, draft, build, package, QA, retry transient local/provider failures, and continue QA-passed local-only missions.

ULTRON must **not** autonomously:
- send outreach or applications;
- publish externally;
- accept marketplace/workplace terms;
- create or connect external accounts;
- spend money;
- charge a buyer;
- move money;
- complete identity/tax/payout setup;
- claim a sale, payment, payout, bank arrival, or publication without observed evidence.

Those remain operator gates.

## Current unattended money lanes

### 1. Active Cash Buyer Scout — priority 100

Runs initially, then every 12 hours while Vacation Mode is active.

Purpose:
- find current public buyer/job/freelance/agency-overflow demand;
- require a real professional contact/application path;
- favor fast-turn digital work ULTRON can fulfill;
- prepare verified opportunities locally;
- never submit/apply/send without approval.

Current batch target: up to 8 found + 8 prepared.

### 2. Money Opportunity Scout — priority 92

Runs initially, then every 24 hours.

Purpose:
- find additional realistic zero/low-upfront income paths;
- prioritize actual buyer demand before speculative ideas;
- compare active cash, direct digital products, reusable products, content/distribution and other evidence-backed routes;
- exclude Price Marketing and Etsy unless the operator explicitly switches those back on.

### 3. Passive Income Factory — priority 72

Runs initially, then every 24 hours.

Purpose:
- research one evidence-backed audience/problem;
- build Product 1 + Product 2 + lead magnet;
- build the content/traffic cluster;
- render customer PDFs/ZIPs;
- run host QA;
- after safe local approval, auto-queue storefront/distribution preparation and content follow-up;
- stop at external provider/account/publish/payment gates.

## Duplicate suppression

Vacation Mode does not intentionally stack another copy of a lane when an earlier job for that pack is still open.

Recurring schedules use `SKIP_IF_OPEN`.

On startup, existing open Buyer Scout / Money Scout / Passive Factory jobs are reused rather than duplicated.

## Local auto-continue

Only allowlisted, QA-PASS, local-only missions created during the current Vacation window may auto-continue through the local SHIPPING step.

Anything with an external action plan, delivery recipe, external receipt, or external-action approval state is excluded from local auto-approval.

## Keep-awake and recovery

Vacation Mode:
- suppresses Windows sleep while its watchdog is alive;
- installs a 5-minute ULTRON Vacation watchdog task;
- restarts the local ULTRON runtime if its health check fails;
- relies on the queue's bounded transient retry/recovery logic;
- stops and pauses Vacation schedules automatically at the end of the seven-day window.

## Phone / ChatGPT control

Vacation Mode also installs a 5-minute **ULTRON Remote Chat Bridge** watchdog when Desktop Commander Remote prerequisites are available.

The bridge:
- starts Desktop Commander Remote if it is not already running;
- avoids launching a duplicate bridge when one is observed;
- lets ChatGPT read/control ULTRON from the operator's phone through the authorized Desktop Commander connection;
- is removed as a scheduled watchdog when Vacation Mode ends;
- does not weaken ULTRON's external-action gates.

Useful phone commands through the safe chat-control surface:

- `check ultron`
- `status`
- `approvals` / `what needs me`
- `logs`
- `buyer scout`
- `money scout`
- `passive`
- `vacation status`
- `commander <instruction>`

Arbitrary shell execution is not exposed through ULTRON's chat-control command parser.

## Truth hierarchy

1. Current GitHub `main` + green CI = code truth.
2. Local ULTRON runtime/status files = local execution truth.
3. Provider/public receipts = external publication/payment truth.
4. Prepared drafts/packages are not sales or cash.
