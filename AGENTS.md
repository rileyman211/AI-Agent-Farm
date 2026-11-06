# ULTRON completion work

## Mandatory tool-and-model routing for EVERY new ULTRON prompt (owner instruction, 2026-11-06)

Before proposing, dispatching, or executing a task, write a compact **ROUTE CARD**. This is a required execution contract, not another audit or generic planning document. Every prompt must say **what tool/model does each step, why it is the least complicated capable choice, what it actually produces, how an independent check proves success, and the safe failure path.** Do not just say "ask ULTRON" or "let Qwen handle it." Don't create pointless chains of agents.

**Preferred roles and decision rules (not unverified claims of current installation):**

| Need | Chosen component | Why / boundary |
| --- | --- | --- |
| Difficult design, incident diagnosis, task requirements, review | ChatGPT; GitHub connector for available repo facts | Higher-quality interactive reasoning; no claim of shell access through GitHub itself |
| Durable tasks, review, approval, results transport | GitHub issue + Windows bridge | Auditable indirect channel, NOT inherently SSH or proof of local execution; preserve no-replay |
| Agent tools and controlled local process invocation | Existing OpenClaw gateway/native tool policy | Use when a model genuinely needs tools; check ACTUAL effective tool profile, provider path, permission, sandbox, call receipts |
| Hard local interpretation, writing, structured content | Ollama `qwen3:14b` if a real language model is needed | Already installed/observed; no inference-only response accepted as physical execution |
| Short simple local extraction/classification | Ollama `qwen3:8b` **only after task-level comparison/QA** | May save resources; do not assert it is faster or accurate without measurement; 1.7b not trusted for unsupervised business QA |
| Repeatable computations, XLSX, PDF, ZIP, rendering, hashing, tests | Deterministic Python/PowerShell, host-owned executor | Correctness, reproducibility and real bytes; do not hand arithmetic/formulas to language-model prose |
| Multi-stage business flow, restart/resume, file contracts | Existing ULTRON runner/workflow with ORACLE/VECTOR/FORGE/WATCHDOG/SHIPPING as needed | Use the engine only when multiple stages materially add value; a one-file task need not involve all five roles |
| Research about current public facts | Approved web research/search with original source URLs + review | Qwen's uncited memory is not real-time research; source verification is separate from copywriting |
| Design assets | Original rights-safe editable design/render workflow with human creative review | Text-only Qwen output is not a PNG, PDF, editable visual or Etsy-ready ZIP |
| Independent acceptance | Code assertions, reopen files, hash, rendered-page preview, manual review as needed | Agent self-evaluation or a Gateway status `ok` is insufficient |
| Publication, purchases, payments, contacting customers | **Owner-approved** channel/action | No auto send/publish/spend/price or payment changes |

**Required ROUTE CARD fields:**
- **Task & user-facing result:** exact finished file/service outcome, not a verb such as "improve."
- **Evidence/input:** current paths, GitHub issue, ground truth, missing sources. Never paste secrets.
- **Route sequence:** each step in `component → tool/model → specific action → why this tool (and why NOT an LLM if deterministic)`.
- **Model choice:** `none`, `qwen3:8b` (benchmarked), `qwen3:14b`, or ChatGPT; reasoning for model and context. No model by default for mechanical transformations.
- **Permissions / cost / safety:** local dev vs production, explicit allowed files and command types, free-only, no overlapping active GPU job, approvals, no focus-stealing Windows terminal.
- **Acceptance / independent QA:** exact outputs, valid schemas, reread checks, hashes, execution receipts, genuine rendered-file inspection, repeatability.
- **Failure policy:** max 1 bounded test then diagnose; never replay a dispatched issue; if tool missing or a task is text-only, mark FAILED/UNVERIFIED instead of silently rerouting, hallucinating files or widening command rights.
- **Report:** `Made / Verified / Failed / Actual next step / Owner approval needed` with GitHub links and factual native paths only.

**Specific current incident — do not speculate about the root cause.** GitHub #121/#122 previously observed native `exec`, while #126 returned from `ollama/qwen3:14b` after ~353 seconds and 56 assistant turns with zero reported bridge calls and no observed file creation. The local #126 receipt says the agent workspace was `C:\Users\S6-P5\.openclaw\workspace`; confirm service identity and effective local workdir before diagnosing. Troubleshoot the native Ollama adapter (must be native `api: "ollama"` on the local host without `/v1`), effective tool policy/tool search, and measured context pressure only **by read-only inspection first**. These are hypotheses, not confirmed root cause; do not onboard/reset/restart/change native OpenClaw config merely to test them. A response from an agent is not a tool action. Limit the next acceptance mission to one known-safe file-producing operation in a disposable development workspace, then separately test the ULTRON runner with an independently QA'd output. Avoid spinning 56 turns for a trivial CSV/PDF task.

**Current product sequence:** #126 Excel/CSV physical file + deterministic QA → #127 formatted DOCX/PDF + render QA → #130 one human-reviewed original Etsy kit + buyer ZIP QA; then #128 verified public B2B buyers, drafts only. #123 prior audit not dispatched; do not re-enable or collide with existing labels. Drafting and building offline do not authorize marketplace changes. The twelve-lane market research is #129.


## Current owner-selected top 3 money-making product tests (November 6)

1. #126 — CSV/XLSX cleanup: real finished file + independent QA.
2. #127 — PDF/DOCX formatting: real finished document + independent QA.
3. #130 — **Etsy**: inspect and improve ONE of the four existing 12-post/
   12-story business-template kits with truthful previews and individual
   human creative review; never automatically edit or publish the store.

#128 — ten publicly grounded potential business buyers plus UNSENT drafts —
is now the **supporting demand/distribution pilot after the three products**, not
a substitute for the explicitly requested Etsy product work. This most recent
owner choice supersedes older text describing the three pilots as Excel, PDF,
lead scouting. Work on #126 → #127 → #130 sequentially, only when the preceding
native OpenClaw session has returned or been safely reconciled. No bulk expansion
or user-facing claims of success until physical outputs have independent tests.


The current goal is a verified usable ULTRON vertical and one existing offer ready
for approved selling. Engineering tests, native operation, offer readiness,
publication, payment and delivery are separate evidence states. Never invent a
sale, a completed installation, or continuously running agents.

## November 6 owner expansion: Etsy is IN the plan

The owner explicitly wants an in-depth twelve-income-stream shortlist and **Etsy
product production** included, alongside the three validation pilots. This
supersedes earlier wording to *avoid Etsy entirely*; it does NOT authorize a new
fee, new listing, bot-generated mass listings, or publishing without individual
human review. Priority is #126 CSV/XLSX, #127 PDF/document and #130 ONE existing Etsy
kit; use #128 buyer research after those product tests. Once physical outputs
pass, work on ONE original Etsy-friendly niche worksheet or service-business template at a time,
and review/improve existing Plumbing, Pool Service, HVAC, General Marketing
12-post/12-story listings before creating more. Compare actual competing price,
quantity, utility and buyer demand. Require human creative input on every design.
Etsy forbids entirely bot-generated products and AI prompt bundles; disclose
AI use where required; preserve third-party IP. Etsy listing fee is $0.20 each,
transaction and processing fees apply and a setup fee may apply. **No new listings,
renewals, paid ads, pricing/account changes or publication without approval.**
Source/research, scoring and full twelve-lane shortlist in GitHub issue #129.
Keep production jobs sequential; don't label a new local OpenClaw issue while
an older local run such as #123 remains active/unknown. Report the actual bridge
state and no-replay fence before starting the next job. Stage approved, verified
file outputs only; send no customer outreach without approval.

## Owner's November 2026 revenue-first decision

The owner now expressly authorizes planning and **isolated offline prototypes** for a
cash-first productized CSV/Excel cleanup service and one original, useful niche
spreadsheet download. Details, market evidence and spending gates: [revenue plan
Issue #125](https://github.com/rileyman211/AI-Agent-Farm/issues/125). Follow the latest owner-selected three-product order in [Issue #124](https://github.com/rileyman211/AI-Agent-Farm/issues/124):
(1) usable, independently checked CSV/XLSX sample, (2) usable, inspected PDF/document
sample, (3) improved Etsy kit with owner review; #128 ten sourced buyer prospects with UNSENT drafts follows.
After these pass, repurpose the verified spreadsheet logic into ONE saleable
owner-operator job-cost/quote/profit template, not a volume content farm.

This is an explicit narrow exception to the prior instruction against creating
new products merely for activity: one reviewed sample is allowed; no new storefront,
account creation, platform terms acceptance, publication, payments, client intake,
automated sending, paid services, ad spending, or production deployment is approved.
Fiverr is the cash-first channel to evaluate; Payhip's $0/month plan is the
candidate digital-download channel. Verify actual eligibility/fees before launch.
Separate product QA from listing, independent customer payment and realized profit.
Do not expand to additional niches until a real external buyer has paid and the
first fulfillment is independently checked. Require >=3 non-self purchases or
>= $100 documented positive net receipts before broadening beyond one adjacent
experiment. These are expansion *rules*, not revenue projections. Human sign-off
remains required for all external-facing actions. Use local Ollama/Qwen, $0 upfront
and one local job at a time. If installed-state audit #123 has an uncertain or
running local execution, don't concurrently dispatch a second local GPU mission.

## Work cadence and scope

- The user selected one hourly ULTRON completion task. Keep other hourly tasks
  paused; do not create duplicate schedules or reactivate business/job-search lanes.
  The current task is `6ad862f40d048191bf3280897ddb1250` (ULTRON Completion Operator).
- Canonical repository: `rileyman211/AI-Agent-Farm`; cloud checkout:
  `/workspace/AI-Agent-Farm`. Known installed path, still requiring native proof:
  `F:\Documents\Ultron\ULTRON_CURRENT\src`. Prefer local terminal acceptance;
  do not consume Desktop Commander calls for recurring status checks.
- Start from `config/ultron_engineering_state.json` and
  `docs/ULTRON_COMPLETION_AUDIT.md`. Reuse the recorded branch and local work.
  Parse only current branch/base, current item, next actions, pending calls,
  context-budget timestamp and latest verification. Read the matching ledger rows.
  Do not dump the complete historical checkpoint, inventories or audit each run.
- Choose one critical-path blocker per session and a concrete acceptance check.
  Reproduce it, repair it, verify real artifacts and leave a durable next step.
  Do not restart a broad audit, spawn new product ideas or count another plan as
  implementation progress.
- Aim for 20–30 minutes of productive work per scheduled run. Finish an already
  justified bounded check and checkpoint; do not start another unrelated item.
  This is a work instruction, not a platform-enforced runtime or billing cap.
- If a prior session is still active, do not edit concurrently or launch duplicate
  work. Resolve pending side-effecting calls before retrying. Preserve newer work.
- After two unsuccessful approaches to the same blocker, record the evidence and
  exact missing bridge. Continue independent authorized critical-path work; do not
  repeat unchanged failures, PC polls or provider calls.

## Agents in this chat

Use at most two active engineering agents including the lead. The lead normally
implements and integrates; use one supporting implementer or independent reviewer
only for a distinct useful task. Supporting agents do not spawn more agents.
Source review should happen against an actual candidate, not another abstract
plan. This controls chat delegation; the five ULTRON mission roles remain intact.

For a ULTRON mission, keep a single outcome through the existing handoffs:

1. **ORACLE:** collect only facts needed for the acceptance check; preserve sources
   and unknowns. No endless research lists or invented demand.
2. **VECTOR:** define exact stage files, acceptance criteria and blockers. Preserve
   required multi-file contracts while keeping the mission scope fixed.
3. **FORGE:** produce physically usable deliverables and resolve QA findings.
   Outlines and placeholders do not replace required finished customer files.
4. **WATCHDOG:** inspect actual content, usefulness, provenance and required files.
   Give specific corrections; test counts and model self-reports do not prove quality.
5. **SHIPPING:** package only approved current bytes. Distinguish local package,
   approved publication, observed payment and verified fulfillment.

Do not treat 152 logical worker slots as 152 running models or assign separate
hourly prompts to each role. Do not increase physical concurrency or download
models without the required authorization and native evidence.

## Completion order

Close the nearest verified blocker to a usable vertical: truthful readiness and
context eligibility; native/source acceptance and safe configuration reconciliation;
one real representative model mission; physical customer-ready package; then one
existing offer's approved sales channel, checkout and delivery acceptance.
When Windows is unavailable, advance an independent cloud acceptance criterion.
Do not let a PC access problem become a claim that source work is impossible.

The sales target is one existing offer with verified buyer files and a legitimate
approved route to customers. Do not create another store or product merely to
show activity. Separate offer readiness, actual distribution, checkout, payment
and delivery. Every external publication, send, purchase, fee, account/terms action
or financial change still requires its specific authorization. This instruction
does not authorize outreach or reactivate paused revenue schedules.

## Cost and evidence

Use the existing cloud workspace. Focused tests first; a broad suite only for
integration changes or unresolved failures. Use `tools/cloud_runtime_smoke.py`
for bounded isolated simulation and reap all test processes. No routine Actions
dispatches, artifact uploads, metadata-only hourly commits or PR polling.

Background Gmail/Calendar/Drive/Notion/Slack reads are capped to once per rolling
24 hours using the checkpoint's persisted attempt timestamp. Reuse saved context.
Do not repeat the separate daily PriceMarketing tasks. Keep logs/checkpoints local
and batch reviewed verified changes into GitHub backups.

Report a closed acceptance gate, meaningful tested repair, useful artifact or an
indispensable new decision. Leave unchanged blockers quiet. No sale promise or
uninterrupted-execution promise is supported by a schedule.
