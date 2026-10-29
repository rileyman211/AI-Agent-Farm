# Policy delivery, local context budgets and terminal acceptance

## Source review in the existing verified production pack

The `verified_production` pack now selects the evidence-reviewed workflow of the
same ID. ORACLE writes `intelligence/intake.md`; VECTOR writes
`plans/production_plan.md`; FORGE preserves every requested output filename.
WATCHDOG must inspect complete physical input, intake, plan and output text.
Output-only claims, omitted source inspections and missing/truncated source text
cannot establish PASS or reach owner approval. Complete current source review
retains the existing host receipt, restart checks and human approval boundary.
The generic `core_handoff` workflow retains its existing contract.

The simulation provider names complete source text only when the host supplies
the required-source-review context. This exercises the host gate; it is not real
model comprehension or usefulness evidence. Context limits are unchanged. Large
or binary inputs can require decomposition or further review; this workflow
does not bypass a missing text source or prove API/Ollama eligibility. Installed
workflow/pack adoption remains a separate, explicit reconciliation gate; no live
jobs or local installation are changed by this source repair.

## Implemented host behavior

Referenced project policies are selected from an explicit fourteen-file host
allowlist using the trusted loaded workflow contract. Twenty-one current stages
name those policies. Mission creation validates bounded, readable source files
before writing mission state, snapshots them under `input/_ultron_policy/`, and
records source/staged hashes and the full workflow contract hash in host metadata.
Ordinary user inputs and role write permissions remain unchanged.

Every relevant provider call, including repairs, receives complete selected
policy text. Final QA receives all policies pinned for that workflow. These
blocks have separate receipts and do not compete with the ordinary 24-file,
12,000-character preview. Source, snapshot, manifest or workflow drift blocks
generation, stale result effects, approval and shipping. Observed provider usage
is retained even when a changed policy invalidates the returned content.

Host inclusion proves preparation of the request text. It does not establish
network dispatch, provider retention, model comprehension or semantic compliance.
Model inspection claims remain separate. Missing legacy mission policy inputs
require a new mission; they are not silently adopted or overwritten.

Trusted WATCHDOG stages may declare `required_text_outputs` and require first-line
provenance. The service-offer workflow now declares all seven requested buyer
files. The host supplies that contract to WATCHDOG, prioritizes those files in
the snapshot, and refuses missing, unreadable, incomplete or unclaimed text.
Provenance requires source details and a nonempty body. Saved review proof binds
the contract and current bytes before approval or shipping. This establishes
physical completeness, not usefulness or truth of the declared sources; semantic
QA and owner approval remain required. Multipart policy review is still pending.

The service-offer QA stage also opts into `require_source_review`. Complete
current text in input/, intelligence/ and plans/ is required in addition to the
seven outputs; pinned policy files retain their separate complete delivery guard.
The generated input manifest is metadata, not a semantic source. Declared staged
inputs and extracted text sidecars remain required even if deleted before QA.
The VECTOR scope handoff at plans/service_offer_plan.md is explicit and required.
Binary metadata, empty/unreadable text, omitted/truncated previews and missing
inspection claims cannot satisfy this source contract. Oversized or nontext
sources require a reviewed evidence/context repair; the host does not silently
skip them or increase context. Other workflows keep their existing contracts.

The saved host receipt binds the mission title/brief, revision and input/ingestion
inventory by hash without exporting their contents. Changes during review or
before approval/shipping require fresh QA, as do new, changed or deleted source
files and legacy receipts lacking source proof. Complete delivery plus an explicit
inspection claim is still only a prerequisite: source truth, model comprehension,
provider retention, customer usefulness and owner approval require independent
acceptance. This guard does not resolve the policy-heavy context floors or
activate the offline multipart candidates.

## Context admission and the remaining operating gate

Offline partial-policy request export preserves complete physical lines in
validated JSON sources instead of cutting quoted policy text at arbitrary byte
offsets. A JSON line exceeding the unchanged 1024-byte fragment bound refuses
export before the output directory is created; source bytes are not rewritten.
Exact contiguous byte coverage and per-request admission remain required, and
the fragmentation strategy participates in the snapshot binding. Older packets
and responses need current regeneration and binding verification. Markdown
retains explicitly partial UTF-8 fragmentation. Complete JSON strings are a
lexical property only: fragments can still lack parent scope, other rules and
live source evidence. No packet or imported findings establish runtime QA,
semantic PASS, owner approval or actual provider execution.

JSON fragments additionally carry host-derived container scope: exact source
byte spans, escaped JSON pointers, container kinds, and string `id`/`name`
labels from intersecting objects. Thus a slice starting after a service ID can
still identify its service. A shared scope index is bound into the snapshot;
each prompt includes all intersecting container labels, and saved packet
verification recomputes them from current source. Labels are source data, not
authority or proof that other rule bodies were delivered. Scope indexing has
bounded source size, depth and node count. Export greedily reduces whole-line
fragments to fit the unchanged request allowance with complete labels; if one
line plus its scope cannot fit, or request/packet bounds are exceeded, export
refuses before writes. Compact deterministic manifest JSON avoids repeating
scope labels while retaining every fact within the existing readback bound.

Collected findings retain the shared source-derived scope index and its digest,
with scope references on each proposal. The collector also retains exact host
hashes for the source, fragment, prompt, output and imported response. These
fields come from current compiled requests and observed response bytes; model
responses cannot supply or override them. Saved collections therefore preserve
the service context delivered in a partial request, including when the service
ID was outside its raw slice. Context provenance does not verify the proposal's
claims or observed model execution. All-NO_FINDINGS coverage still requires
final semantic review and creates no runtime QA receipt or approval.

Direct Ollama calls now apply a conservative UTF-8 byte budget before HTTP. This
is not exact tokenization. Defaults remain `OLLAMA_NUM_CTX=8192` and requested
`OLLAMA_NUM_PREDICT=4096`. The minimum output reserve defaults to 1024, with 256
units of template headroom. The effective output ceiling decreases only when
needed to fit those declared bounds and is explicitly recorded. Input is never
truncated and context is never automatically enlarged. Explicit incomplete,
non-stop and empty completions remain rejected with observed usage retained.

Ollama usage availability requires both `prompt_eval_count` and `eval_count` to
be present as nonnegative JSON integers. An explicit integer zero is reported
usage. Missing, null, boolean, string, negative or fractional counters are
unavailable, not coerced into measured zero. Any valid companion counter remains
a reported lower bound. The provider emits `token_usage_observed: false` when
either counter is unavailable; existing engine receipts then preserve unknown
total usage and remaining budget across retries and reloads. Valid counters
continue to enforce existing budget guards. These are server-reported counters,
not independent tokenization/calibration or native-model execution proof.

The default conservative input allowance is therefore 6912 bytes. The current
saved necessary-floor assessment records 26 blocked stages (2026-10-26),
superseding the older 21-stage assessment. Ordinary mission/workspace context
can make additional requests exceed this allowance. Blocked stages intentionally
refuse the current default allocation. This is an
operating gate, not a claim that a real tokenizer could not fit them.

Direct Ollama mission creation now shares the revenue readiness check's required
role/stage/policy context floor. Every stage is checked, including later QA with
all pinned policies, before mission state, workspace files or model activity.
Mission creation additionally includes the complete normalized customer title
and brief, using the same text block as execution. A brief that fits alone can
still refuse when combined with a later stage's mandatory context. Refusals
export sizes and stage/workflow identifiers, not private customer text; they do
not truncate the brief or increase any allocation. Workflow-level readiness has
no particular customer brief and retains its necessary workflow-only scope.
A refused queued launch records a failed job without a mission ID and does not
relaunch that job after restart. Fitting this floor is only a necessary condition:
dynamic briefs, workspace content, tool results and exact selected-model metadata
still require full per-request admission. No allocation is increased or input
removed by this preflight; existing simulation and other provider contracts retain
their own admission behavior.

Core prompt admission is checked with the actual runtime recipe registry wired
in. Only SHIPPING receives delivery-recipe schemas, and disabled recipes are
excluded. Complete enabled field constraints and the Commander-selected recipe
remain available to SHIPPING; host compilation and approval gates are unchanged.
The minimal empty-workspace fixture now uses 4,167–4,851 bytes across the five
roles, saving about 2.5 KB per call. This establishes only that fixture's input
eligibility. Accumulated workspace/upstream text and the policy-heavy workflows
still require full per-request admission; no real-model quality is certified.

Before live use, calibrate the installed model/template on the actual hardware
and choose a reviewed capacity or tested policy decomposition. Do not treat
bytes/4 as exact, weaken required policy delivery, silently drop input, or expand
memory/model use automatically. Current Ollama source supports `truncate:false`
and `shift:false`; these are additional safeguards, not evidence that an unknown
installed legacy server honors them. StarNet/OpenAI input capacity remains
provider-specific acceptance; this local guard does not certify those transports.

After local byte admission, direct Ollama now reads the exact selected model's
metadata with `POST /api/show` and `verbose:false`. Each call requires a valid
advertised architecture/context length and completion capability; declared
`num_ctx` above that advertised bound is refused before `/api/generate`.
Metadata requests have bounded bytes, a network timeout and a monotonic read
deadline. The live provider rejects duplicate JSON fields at every nesting level
(including escaped spellings of the same key), nonfinite JSON constants, and
non-object metadata before using either the tag inventory or model-capacity
facts. Contradictory fields cannot become eligible through last-value-wins
decoding. Invalid/missing/legacy metadata fails closed. No prompt, model pull,
generation or automatic allocation change is part of the metadata check.

The provider re-reads each selected tag, including per-role overrides, because
tags can change. Status requires the exact tag: an omitted tag means `:latest`,
not whichever size variant happens to be installed. Receipts retain only numeric
advertised bounds and capability/check booleans; model templates, system prompts,
Modelfiles and license text are not exported. These facts survive stage refusal
and state recovery without inventing generation usage. They establish only what
the server advertised, not usable RAM/VRAM, exact tokenization, retained input or
real-model quality. The 21 policy-heavy stage budgets remain separate acceptance.

API contract: [official Ollama API documentation](https://github.com/ollama/ollama/blob/main/docs/api.md#show-model-information).

## Read-only local model and hardware observations

The source-only test suite does not collect installed-model/hardware evidence.
From a clean checkout of the full reviewed `$ReviewedCommit`, Python can collect
that separate record without Desktop Commander, elevation or inference:

```powershell
python -I -B .\tools\inspect_local_model_context.py --source-commit $ReviewedCommit --model qwen3:8b --model qwen3:1.7b
```

These exact tags came from the user's copied model manifests. They are explicit
requests, not a claim that either is loaded or selected by the installed runtime.
Choose the actual tags being assessed; the tool never guesses a size/tag or pulls
a missing model. It contacts only credential-free literal loopback HTTP and only
`/api/version`, `/api/tags` and `/api/show`. Up to five selected models have bounded
responses/deadlines; redirects are refused. Tags/digests are compared before and
after inspection. These are sampled observations; mutable tags do not establish
atomic model identity, and the report keeps that verification false. The same advertised-capacity parser serves ordinary admission.
Template bytes are represented only by a SHA256; system/Modelfile/license bodies
are not exported. Private server error bodies are suppressed.

On Windows, one fixed read-only CIM query observes total/free system RAM and up to
16 adapter names/AdapterRAM values. Its owned PowerShell process has an eight-second
timeout. AdapterRAM may truncate/wrap and does not verify usable VRAM. Missing
hardware remains UNVERIFIED. Non-Windows execution reports NOT_WINDOWS.

JSON goes to the terminal. Optional `--output` requires a new absolute file outside
source with ordinary existing parents and preserves any existing file/link. The
inspector rechecks output parents after reads, disables bytecode writes and Git
optional locks, and verifies the source pin before and after reads. Local helper
code is compiled only from the exact verified Git bytes; untracked checkout
packages/bytecode are never imported. It does not update/restart ULTRON or change
allocation. These cooperative checks do not establish an atomic filesystem sandbox.
Exit 0 means requested advertised metadata was observed with matching before/after tag digests;
exit 2 means metadata/identity is unverified; exit 1 refuses the source/arguments or
output. Every report retains `ready_for_live_mission=false`: its pin identifies
the inspector, not installed ULTRON source, and it does not prove tokenizer behavior,
input retention, hardware fit, real-model quality or completion of the21 stage gates.

## Source-only Windows acceptance

Use a new temporary checkout of an exact full reviewed commit, authenticated
with the PC's existing Git credentials. The engineering report supplies the
revision. This requires Git and Python 3.10 or newer. No Downloads ZIP, Desktop
Commander, GitHub Actions, persistent polling or SSH connection is required.

Inside that pinned checkout, run:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\RUN_ULTRON_PC_ACCEPTANCE.ps1 -SourceCommit $ReviewedCommit
```

When C: is short of space, select the already authorized F: drive explicitly:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\RUN_ULTRON_PC_ACCEPTANCE.ps1 -SourceCommit $ReviewedCommit -WorkRoot 'F:\'
```

`WorkRoot` must be an existing drive-rooted Windows directory (such as `F:\`;
drive-relative paths and network shares are refused). Each invocation creates a new
unique work directory there. The verified source copy, test virtual environment,
pip cache and child `TEMP`/`TMP`/`TMPDIR` stay under that work directory. Before
dependency installation or tests, an isolated Python child verifies its actual
temporary directory and creates/removes a probe there; a fallback location refuses
the run. This controls the test processes' temporary storage, not all operating
system writes or unrelated applications. Parent environment settings, installed
models, live Python/uv caches and the installed runtime are unchanged. Native
Windows execution still requires a PC result.

`$ReviewedCommit` must be the complete forty-character commit supplied with the
verified milestone, not a branch name or abbreviated revision. The script checks
HEAD and tracked-source cleanliness. The runner archives immutable Git objects,
verifies every extracted file's blob hash and exact file inventory, and tests a
second isolated copy. Existing or overlapping work directories are refused.
Untracked user files are preserved and excluded from the archived test source.

The default run creates a temporary virtual environment and installs only the
pinned free test dependencies. Python tests are restricted to loopback networking;
the only internet phase is dependency installation. The existing bounded
`tools/cloud_runtime_smoke.py` verifies simulated roles, queue/supervisor behavior,
revision, approval and local packaging, with runtime cleanup. Windows additionally
executes only verified retired notice BAT files and parses PowerShell source.

Installed source/configuration and state observations are read-only. The default
installation observation is `F:\Documents\Ultron\ULTRON_CURRENT\src`; absence or
version mismatch is reported, not repaired. Test success does not install the
source, start a model, launch business work or restart the live runtime. Changed
installed source/configuration or unreaped test children prevents a PASS; the
runner never restores over newer user work. Results and logs remain local under
the printed temporary work directory.

Installed observation records distinguish readable hashes, known missing files and
unreadable/unsafe files. A permission error, linked config directory, dangling
file alias or oversized observation prevents a preservation PASS; two identical
failed reads are not proof that bytes were preserved. Such preflight failures
stop before test children are started. Unknown post-run observations also fail
the final acceptance result, without restoring or resetting installed files.
Configured root aliases are resolved once; descendant aliases are refused. These
are cooperative filesystem checks, not an OS sandbox against concurrent edits.

The report separates executable-source matches, configuration matches against
reviewed defaults, and their combined match. Stable local config overrides and
missing defaults are reported without overwrite or forced migration. Stable
known absence can be preserved; unreadable existing bytes cannot. A missing
installation remains a source-only test observation, not native installation
acceptance. An empty executable inventory never verifies an installed revision.
No config contents or private exception bodies are exported by these checks.

The summary includes aggregate installed-agent records through
`tools/agent_performance_report.py`. Simulation, recorded provider and unknown
cohorts remain separate. Missing timing/counters are identified; prompts, output
text, mission IDs, contacts and error bodies are not exported. These aggregates
are operational evidence, not independent usefulness, revenue or uptime grades.

`GET /api/automation` returns global job-state `counts` and `job_total`, even
when `jobs` contains only the newest 100 details. `counts_scope: "all_jobs"`
and `jobs_truncated` make that distinction explicit. Totals and details share
one SQLite read transaction; older running, queued or held work must not vanish
from totals as history grows. These are observations after queue reconciliation,
which can update jobs and create existing approved followups. The endpoint is
not a read-only native maintenance probe or an idle lock. Safe maintenance still
requires the existing runtime lock, fresh mission/global queue observations and
the stopped-runtime checks; zero loaded Ollama models does not prove job idleness.

## Offline complete policy-unit review

The existing line-fragment request protocol remains the default. For the pinned
service catalog, an explicit `complete_units` mode delivers every complete
service object and all non-service root fields in separate dependent passes for
each of the seven existing offer outputs. Only whitespace outside JSON strings
is removed; quoted strings and numeric token bytes are preserved. Each unit binds
the full source hash and exact raw source spans. The global projection omits the
`services` member; its complete objects are the other required passes. Unit
splitting does not prove that cross-unit dependencies were applied correctly.

```bash
python -m tools.build_service_offer_qa_requests --mode complete_units --output-dir /absolute/new/packet
python -m tools.build_service_offer_qa_requests --mode complete_units --verify-only --output-dir /absolute/new/packet
python -m tools.collect_service_offer_qa_findings --mode complete_units --packet-dir /absolute/new/packet --responses-dir /absolute/responses
```

These commands make no provider calls. The producer refuses all prompt/count/
packet-size gaps before creating the destination and never overwrites a packet.
The collector recomputes current sources, unit bodies, dependencies and request
bytes. Missing peer responses remain incomplete; even every `NO_FINDINGS`
response yields `REQUIRES_FINAL_SEMANTIC_REVIEW`, never runtime QA or approval.
Complete source/mission evidence, cross-file review and runtime orchestration
remain separate gates. No context growth, model retention or measured token
eligibility is established by conservative byte admission.

## Explicit single-call local proposal execution

`tools/run_service_offer_qa_pass.py` can bridge a verified `complete_units`
packet to host-recorded local Ollama proposal calls. It previews by default:

```bash
python -m tools.run_service_offer_qa_pass --packet-dir /absolute/packet --state-dir /absolute/session
```

Only an explicit `--execute-local-ollama` invokes one provider call. Actual native
source/activity/model eligibility checks must precede using that flag; this tool
does not establish PC connectivity, idle runtime/jobs, model installation or free
provider infrastructure. It accepts the existing Ollama provider at a loopback
HTTP endpoint, changes no configuration, downloads no models, starts no runtime,
and never calls a paid-provider adapter. Every execution prompt, including the
short response-format suffix, must fit the unchanged conservative allowance.

A separate session records durable intent before provider HTTP, actual execution
prompt/response hashes, returned usage availability and host elapsed time around
`provider.generate` (metadata/transport included, not inference-only latency).
File data and directory metadata are synchronized before execution. A platform
or volume without the required directory-sync capability refuses before HTTP;
native Windows journal acceptance remains unverified. No weaker fallback is used.
Source/provider snapshots and request prefixes are checked on resume. Exclusive
locking prevents overlapping invocations. Unknown transport, interrupted intent,
changed sources, rejected completion and invalid proposals block further calls;
there is no automatic replay, reset, action application or approval route. Do not
delete a lock/journal to retry an uncertain call without reconciling its outcome.

Even a complete session returns `REQUIRES_FINAL_SEMANTIC_REVIEW`. This is observed
proposal execution, not live-mission QA orchestration: current mission sources,
cross-unit/cross-file semantic review, cancellation integration and final runtime
approval remain separate gates. Imported responses are never relabelled as
provider calls. Loopback fixture acceptance is not real-model execution evidence.

## Optional host mission dependency guard

A trusted host can supply `MissionReviewBinding(engine, mission_id)` to
`run_next(..., provider=engine.provider, mission_binding=guard)`. This is an
in-process API, not an imported JSON attestation or a new scheduled worker.
The guard requires the same project/provider and an idle manual service-offer
mission at QA, without cancellation, active engine work or recovery holds.
Pinned mission policies must verify against the current source and physical copy.
Every packet output must match the current required output bytes exactly.
Current input evidence, upstream plan, added source files, mission facts, stage
contract and role permissions are bound by host hashes. Private brief/source
bodies are not copied into the binding receipt or claimed delivered to a model.
Loaded engine/workspace authority must match its current source bytes; a disk
revocation cannot continue using cached role permissions. Authority changes during
a call retain observed usage but reject the proposal before any QA promotion.

Binding is checked before session creation, after durable intent and after the
provider returns. Cancellation after intent blocks HTTP; cancellation or source
drift during an admitted call retains observed usage and rejects the proposal.
Changed facts or another mission cannot reuse an earlier session even when all
output bytes match. Changed mission outputs require fresh reviewed requests
bound to their current bytes.

A trusted in-process host can now build those fresh requests with
`build_requests(new_absolute_dir, root=ROOT, mode='mission_complete_units',
mission_binding=guard)` and invoke `run_next(...,
request_mode='mission_complete_units', mission_binding=guard)`. This explicit
mode reads the current seven required output files, every required readable
input/plan/source file and the mission brief from the same engine-owned mission.
The packet retains their exact bytes under `mission_files/` and
`mission_brief.txt`, with current size/hash bindings. Each bounded policy-unit
prompt uses the current output bytes. Seven additional source-review requests,
one per output, carry the complete current brief and required input/plan/source
text alongside that output. Each policy-unit request names its required source
request. Verification rebuilds the whole packet and refuses changed, missing or
added dependencies before provider HTTP. An oversized complete source prompt
refuses the packet before creation under the unchanged conservative limit.
WATCHDOG must also inspect every current readable `output/` text file. This
fixed seven-output packet therefore refuses an additional current QA output by
path at creation and verification; it cannot silently omit an extra customer
file or reuse an older packet after one appears. A changed output contract needs
a separately reviewed packet design.
Source and policy are still **separate model calls**: neither complete request
collection nor a model's `NO_FINDINGS` answers establish combined reasoning,
cross-file semantic QA or approval. The binding does not claim observed model
delivery before an actual provider response. The standalone CLI remains the older
static packet path because it has no host mission binding.

The same trusted host can call `collect_findings(packet_dir, responses_dir,
root=ROOT, mode='mission_complete_units', mission_binding=guard)` to compile
imported proposal text against the exact current mission. Its
`mission_corrections` entries cover all seven output files and bind each output
hash, mission brief hash, required source file hashes, source-review request and
six policy-unit peers. They name each missing response path and attach findings
or unknowns to the request that supplied them. A changed mission file or packet
refuses collection. A missing source pass remains incomplete; even 49 matching
`NO_FINDINGS` imports still require final semantic review. This in-process
collector neither proves the imported text came from a provider nor changes the
WATCHDOG, SHIPPING or owner approval states.

For an existing `run_next` journal, the trusted in-process host may instead call
`collect_recorded_mission_findings(packet_dir, state_dir, root=ROOT,
provider=engine.provider, mission_binding=guard)`. This read-only bridge accepts
only a current mission packet and a journal with an exact provider/source snapshot,
contiguous `RECORDED` request prefix, matching proposal digests and call IDs,
usage and host elapsed time in the engine's separate usage ledger. A lock,
uncertain/rejected call, changed file, altered call or ledger mismatch refuses
collection without replay. Missing remaining peers stay explicit. Unreported
token usage returns `USAGE_RECONCILIATION_REQUIRED`; it is never treated as a
fresh full budget. The report identifies host-recorded call counts and timing,
while retaining false QA and approval flags. A locally editable journal and
engine store cannot independently prove actual model identity or the original
response bytes, much less useful output or semantic review.

Each explicitly invoked bound pass now reserves the idle engine and its registered
automation queue under the same queue/store locks as claim and manual admission.
Active engine workers, unresolved provider/external runs and STARTING/RUNNING SQL
jobs refuse admission. Queue claims, STEP, RESUME, auto-start, provider reconciliation
and approved external-batch admission respect the hold. No concurrency setting is
increased and no new dispatch endpoint, background worker or schedule is added.

An exclusive data/proposal_execution.lock is flushed and directory-synced before
provider HTTP, separately from ordinary state.json replacement. Unsupported sync
refuses execution. Uncertain transport, interruption or post-call persistence
failure keeps the hold, even for a different session directory or a lost ordinary
state marker. Restart does not replay or clear it. Explicit reconciliation must
compare the exact SESSION journal, engine call ID, provider outcome and charged
usage before any manual recovery; there is deliberately no automatic reset API.
Windows filesystem sync and actual installed-host behavior remain unverified.

Returned and rejected-result usage is charged once into mission totals, host
metrics and a separate policy_proposal_usage aggregate before stop/content checks.
It is never represented as a successful QA step. Reported counts enforce mission
and QA-stage budgets, including subsequent full QA remaining-token context.
Over-budget results retain usage but no proposal; exhausted budgets refuse another
call. Missing usage stays unknown, with no full remaining-budget claim, and blocks
another bound proposal pending reconciliation. Cancellation before HTTP invents
no usage; cancellation after an admitted result retains observed counters.

This path does not advance the workflow, deliver complete combined mission
context or authorize QA/approval. Actual-model source delivery and
cross-unit/cross-file semantic aggregation remain open. The standalone CLI
remains unbound proposal execution by default and cannot claim engine
integration, verify a worker, or establish a useful mission from its
separate receipts.

## Verified local worker admission

Paperclip's pinned `AGENT-LIFECYCLE.md` separates setup, verification and ready;
`AGENT-ARTIFACTS.md` requires current file bytes and a verified receipt before a
deliverable is claimed. ULTRON uses its existing engine stages for verification:
the local Ollama launch doctor can still run the bounded web probe before any
worker is verified, but recurring launch admission also requires an accepted,
successfully saved stage for every required role/model pair. Tags, model metadata,
logical slots, queue registration and an isolated web result cannot satisfy this
check. No extra generation, schedule, endpoint or model setting is introduced.

The engine records an operation ID when a stage starts. A completed response
verifies the worker only after the engine accepts the stage, saves its current
step artifact, observed usage, manifest and state. Ollama must report a matching
model tag, normal stop and complete nonnegative usage counters for each call.
The receipt identifies the mission, role, model, stage, artifact bytes/hash,
configuration digest and host-measured provider-call time. Later failed attempts
invalidate that role/model; an older in-flight result cannot override a newer
attempt. Missing or changed artifact bytes, authority, workflow, model, endpoint,
allocation or loaded source invalidate the proof. A restart requires fresh
in-process verification; saved receipts remain historical evidence only.

This gate proves that a configured local worker executed one admitted stage. It
does not establish full-workflow context eligibility, semantic quality, user
approval, external delivery, a currently responsive installed PC or continuous
uptime. Existing WATCHDOG current-file review and SHIPPING snapshot checks still
govern customer outputs. Native/model acceptance remains open until the installed
host supplies its own observed run and current files.

## OpenSSH and task usage

OpenSSH is optional for local acceptance. A server installation does not by itself
give this cloud chat a connection: authenticated access and a reachable network
path are also required. The current cloud has no configured VPN/TCP grants.
Do not open a public router port or introduce a paid tunnel to bypass that gap.

`Add-WindowsCapability` requires an Administrator PowerShell window. To open one:

```powershell
Start-Process powershell.exe -Verb RunAs
```

In the new window, install the Windows optional feature and check its service.
Do not restart Windows or the ULTRON runtime merely to test source changes.

The user subsequently selected one-hour execution for this ULTRON completion
task only. It is enabled as ULTRON Completion Operator; the other hourly tasks
stay paused, including the newly discovered Build AI Solutions Business task.
Daily-task state is preserved separately. The agent instructions cap chat work
at one critical-path item and at most two active agents including the lead, with
scoped checkpoint reads and no repeated context/device/PR polling. A 20–30 minute
session target is an instruction, not a platform-enforced billing limit. This is
not an inspection of Windows Task Scheduler.
