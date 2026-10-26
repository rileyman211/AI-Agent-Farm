# ULTRON completion audit

Initial audit: 2026-10-21T07:44:48.467624+00:00. Baseline GitHub main: `3ec6657a46f392e545ff02346bab046e7356e390`.

## Operating contract

ULTRON engineering continues in this chat. The latest explicit user choice is one hourly ULTRON Completion Operator task. Its existing task was resumed with a bounded completion prompt; all eight other visible hourly tasks are paused, including the newly discovered Build AI Solutions Business task. Daily automation state is preserved; only Etsy Demand & Traffic Scout was enabled in the latest inventory. Gmail, Calendar, Drive, Notion and Slack are checked at most once per rolling 24 hours. The newest user instruction makes completing ULTRON the active priority. Existing paused marketing, job-search and MarketBot schedules are not reactivated by this engineering task. Slack access was verified; the Windows Desktop Commander device was offline.

The **ULTRON Completion Operator** separates hourly implementation from checkpoint-gated background context checks. It uses saved context between daily scans. Read and update `config/ultron_engineering_state.json` in the active local checkout; it records the continuation branch and the preceding merged milestone. Routine checkpoint updates stay local until a meaningful verified code backup. Persist `last_context_check_attempt_at_utc` before a due background scan, then record per-source results. If persistence fails, skip background scans and continue engineering. A bounded daily context scan completed after the attempt timestamp was committed on 2026-10-21 at 09:05 UTC. A second due scan persisted its attempt at 2026-10-22T13:18:25Z and completed at 13:19:43Z, with a bounded six-hour overlap from the preceding success; all five sources returned no relevant results. The four Gmail accounts, next-24-hour primary Calendar, recent Drive files, Notion and public Slack returned no results for the recorded scope. The checkpoint records exact scope and timestamps; this does not imply every item in each account was read.

## Cloud testing and GitHub usage policy

The existing cloud workspace is the primary Python engineering/test environment. Windows access is optional for Windows-specific installation, PowerShell, local device and live-provider acceptance; it does not block Python changes or regression tests.

- Run `sh run_tests_mac_linux.sh` for a justified integration baseline. Use focused tests after individual repairs; avoid repeating unchanged full suites.
- Run `python tools/cloud_runtime_smoke.py` for a bounded, disposable, simulation-only HTTP/runtime check. The harness uses copied working code, fresh mutable state, disabled automatic business lanes and no provider credentials. It terminates the test process and does not install a permanent service.
- Keep routine logs and checkpoints in the workspace. Batch verified milestones into GitHub backups; avoid hourly metadata commits, repeated API polling and artifact uploads.
- All GitHub Actions workflows are manual-only under this policy. They remain available for a deliberate platform-specific check, but routine cloud tests never dispatch them.
- Only the existing ULTRON completion task is enabled hourly under the latest explicit user choice. Other hourly tasks stay paused. See [the exact active prompt](ULTRON_COMPLETION_OPERATOR_PROMPT.md) and [repository work instructions](../AGENTS.md). ORACLE, VECTOR, FORGE, WATCHDOG and SHIPPING are mission-driven roles; 152 logical slots do not mean 152 running models. Queue and supervisor threads remain active only while their runtime process is alive.
- A bounded simulated test establishes orchestration behavior, not real-model quality, permanent 24/7 hosting or execution between scheduled task runs. No live cloud model/provider has been verified in this environment.

## Acceptance ledger

| ID | Requirement or bridge | Implementation/evidence | Current status and next action |
| --- | --- | --- | --- |
| ENG-001 | A repaired agent policy must trigger bounded quarantine recovery | `engine/agent_supervisor.py`; `tests/test_agent_supervisor.py` exercises actual file fingerprints and one canary before schedule reopening | Fixed in engineering branch; changed policy must be loaded before canary; `RUNTIME_RELOAD` status prevents stale-policy recovery; 16 focused tests pass; Windows deployment unverified |
| ENG-002 | Fresh local test runs need the same generated buyer-package prerequisite as CI | `run_tests_mac_linux.sh`, `run_tests_windows.bat`, existing `digital_product_launch/build_buyer_download.py` and structural validator | Launchers repaired; generation now runs in isolated temporary staging and atomically replaces the ZIP; 17 builder/downstream tests pass; generated buyer ZIP remains untracked |
| ENG-003 | Every workflow stage must resolve to an agent and every pack to a workflow | 23 workflow files, 28 packs, five configured roles; static cross-reference inspection found no missing workflow pack target | Fixed invalid-stage latch and transactional reload; all 23 shipped workflows validate; 12 new regressions cover repair-and-retry with real artifacts and invalid QA routes |
| ENG-004 | Agent roles and specialized workers must preserve end-to-end contracts | `config/agents.json`, `config/swarm.json`, `engine/runner.py`, `engine/permissions.py`, `engine/workspace.py` | All 123 current stage-role pairs across 23 workflows reach 23 pools with no default fallback. Physical boundaries, QA context, stage cancellation, provider deadlines and observed usage repaired under ENG-022/023/024/025. Approved external-batch recovery is verified under ENG-027; known native provider reconciliation is verified under ENG-026, with unknown identity/account acceptance still open. Full semantic lane acceptance and live model suitability remain unverified |
| ENG-005 | Semantic QA evidence must remain distinct from file existence | `engine/runner.py`, `tests/test_watchdog_review_coverage.py` | Removed host-fabricated coverage in buyer scout and application QA; 11 real-engine regressions preserve raw/step/lineage evidence, reject empty/partial coverage and retain valid empty-result handling; 50 focused tests pass |
| ENG-006 | Release/setup plans must link to real implementation and handoff documents | `README.md`, `docs/CONNECTOR_SETTLEMENT_CONTRACTS.md` map current modules/endpoints and evidence limits | Replaced six absent references with an inspected source contract guide; all relative links resolve; the missing external worker and live provider/account acceptance remain ENG-014 |
| ENG-007 | Installed runtime must match tested source and survive recovery without replay | Windows path `F:\Documents\Ultron\ULTRON_CURRENT\src`; device `f381c7c3-3bd1-4990-976c-5d6dd6f7d001` offline | Blocked only for live verification; continue isolated repository work; no deployment or uptime claim |
| ENG-008 | Every plan must map to implemented, tested acceptance criteria | Plan manifest below and checkpoint hashes | Docs, execution configuration, root entrypoints and engineering tools are now fingerprinted in the checkpoint; individual semantic reviews remain pending unless explicitly evidenced |
| ENG-009 | Evidence-to-artifact-to-approval-to-packaging must work end to end | Existing core engine, connectors, provenance, approval, artifact and supervisor suites | Establish prepared full-suite baseline and preserve truth gates; real external outcomes require separate evidence |
| ENG-010 | A rejected service-offer draft must return to production | `config/workflows/service_offer_factory.json`, real-engine regression in `tests/test_workflow_contracts.py` | Fixed `on_revise: build`; rejection no longer routes toward SHIPPING or an impossible approval state |
| ENG-011 | Recovery must execute repaired source, not merely observe new bytes | `engine/source_identity.py`, `runtime.py`, `engine/agent_supervisor.py` pin loaded source and compare canary versions | Fixed: stale Python/workflow/pack caches defer canaries; old COMPLETE/FAILED outcomes cannot validate a newer repair. 18 focused tests include actual startup subprocesses for boot normalization and source-edit races; 715 integrated tests pass |
| ENG-012 | Python/runtime tests must work without Windows or routine GitHub runners | `tools/cloud_runtime_smoke.py`, `tests/test_cloud_runtime_smoke.py`, manual-only workflow triggers | Cloud HTTP smoke passes through all five simulated roles and local outbox; child reaped and state removed; three safety regressions pass; nine workflow job definitions preserved |
| ENG-013 | A schedule must remain paused until every quarantine holding its pack is clear | `engine/queueing.py` durable pack/signature holds; `engine/agent_supervisor.py` acquires all owners before releasing any; `tests/test_schedule_quarantine_holds.py` | Fixed with atomic shared ownership, explicit-pause preservation, restart/retry recovery, blocked premature enable and conservative legacy migration. Twelve real SQLite regressions and 49 focused tests pass; 727 broad tests pass |
| ENG-014 | Connector and settlement bridges need verified workers and restart acceptance | `engine/connector_work.py`, `engine/payment_connector.py`, contract guide | Draft recovery is verified under ENG-017; payment-link/settlement recovery is verified under ENG-018. No in-repository lease consumer was found; authorized worker, account identity and real provider-receipt acceptance remain outstanding |
| ENG-015 | Routine tests must preserve the working dashboard | `tests/test_active_cash_apply_queue.py`, `tests/test_application_proof_samples.py` | Integration run exposed writes to tracked `active_cash/APPLY_NOW.html`; restored known generated output, patched both tests to temporary destinations, and verified unchanged dashboard SHA-256 across all five focused tests |
| ENG-016 | Startup must preserve existing paused demand schedules and their bootstrap boundary | `_ensure_etsy_demand_lane` / `_ensure_service_demand_lane` in `runtime.py`; real queue + extracted startup-function regressions | Fixed: disabled stored schedules remain disabled and produce no bootstrap job; this also avoids bypassing or failing on active quarantine holds |
| ENG-017 | Unknown connector outcomes must not replay, and receipts must survive bridge/queue crashes | `engine/connector_work.py`, hash-bound `OutreachConnectorBridge`, runtime reconcile endpoint, `tests/test_connector_work.py` | Fixed: uncertainty fencing, immutable receipt journal/completion, explicit no-action retry evidence, legacy retry fencing and transactional handoff/lease claims. 23 new SQLite regressions and 53 focused tests pass; 750 broad tests pass |
| ENG-018 | Payment-link and settlement replay must repair every local projection before fulfillment | `engine/payment_connector.py`, `engine/payment_router.py`, `tests/test_payment_connector.py` | Repaired identical-link replay, cash payment/status projection, legacy APPLIED repair and idempotent queue recovery; reject conflicting or reused payment evidence, nonfinite amounts and non-boolean live flags. Real provider/account validation remains separate |
| ENG-019 | Canary completion must not absorb newer distinct failure evidence or duplicate interrupted launches | `engine/agent_supervisor.py` freezes fingerprint/job-ID evidence before enqueue; `engine/queueing.py` provides durable idempotency lookup; `tests/test_supervisor_canary_evidence.py` | Reproduced false recovery with real SQLite; new evidence invalidates the attempt durably, holds stay owned, legacy evidence fails closed, and an interrupted queue commit is adopted before a newer attempt |
| ENG-020 | Repair launchers must honor the active production model and maintenance policy | Ten retired legacy BATs; `tools/configure_starnet_ollama_farm.py` CLI; `tests/test_retired_local_launchers.py`; [path guide](LOCAL_LAUNCHER_SAFETY.md) | Fixed in source: literal notices/exit2, no automatic handoff, migration refuses before discovery/writes. 26 focused tests and isolated simulation smoke pass; installed copies/native Windows unverified |
| ENG-021 | Canonical updates must preserve active jobs and local configuration/checkpoints | `ULTRON_GET_LATEST_PYTHON.py:maintenance`, `apply_update`, `recover_interrupted_update`; early `RuntimeSingletonLock` in `runtime.py`; `tests/test_updater_maintenance.py`; [maintenance guide](LOCAL_LAUNCHER_SAFETY.md) | Offline maintenance repair verified in cloud fixtures: active-job refusal, local-state exclusions, source/ancestry checks, transactional owned-file rollback and startup fencing after a crash. ENG-036 also verifies explicit workflow-only reconciliation and recovery; legacy protocol, other configuration and native Windows acceptance remain open |
| ENG-022 | Role/host file boundaries and approved packaging must follow physical files, not aliases | `engine/fs_safety.py`, `engine/workspace.py`, `engine/artifacts.py`, failure persistence in `engine/runner.py`; workspace/artifact boundary suites | Fixed for static/cooperative paths: reject aliases/special files, inventory/hash-bound staging, copied approval verification, ordinary-exception rollback and safe terminal-state persistence. 36 new acceptance cases, 81 focused and 877 broad tests pass |
| ENG-023 | WATCHDOG must receive the current physical text behind its claimed inspection | `engine/review_context.py`; role-prioritized context, actual fs.read prompt delivery, final/phase guard and approval continuation in `engine/runner.py` | Fixed for bounded host request delivery: complete current required text plus separate binary metadata, preserved raw claims, durable proof/report/lineage and legacy/stale QA rerouting. 26 new acceptance cases, 106 focused and 903 broad tests pass. Model comprehension/provider retention remain separate acceptance |
| ENG-024 | Cancellation and provider deadlines must prevent late execution/results | Stage admission/result/effect guards and durable cancellation in `engine/runner.py`; `engine/providers.py`; shared `engine/provider_lifecycle.py`; queue retry gates | Stage/provider repair verified: no pending writes/repairs/late success after accepted cancellation; active-line deadlines, one stop attempt with honest outcome, creation-only compatibility fallback, matching run IDs and restart-safe retry fences. 50 new cases, 157 focused and 953 broad tests pass. Remote terminal proof/reconciliation remains ENG-026; approved external-batch cancellation is verified under ENG-027 |
| ENG-025 | Failed provider generations must retain observed usage and stop retries at limits | `_generate_stage_result` and `_record_stage_result`; `ProviderResultRejected`; budget-aware StarNet retry | Every observed result is saved before parsing/effects/rejection, including syntax/scope/required-file repairs, known failed native results and retry usage. Exact/exceeded budgets block further calls. Real StateStore reconstruction preserves counters without double accounting; unknown remote usage is not invented |
| ENG-026 | Unresolved remote provider requests need verified status and identity reconciliation | `engine/providers.py`, `engine/provider_lifecycle.py`, `WorkflowEngine.reconcile_provider_runs`, queue recovery hold and runtime mission endpoint; [recovery contract](PROVIDER_RUN_RECOVERY.md) | Known native runs verified in loopback/state/SQLite acceptance: exact access-scope binding before POST, strict read-only status proof, bounded fair batches, no late output or automatic replay, durable manual review. 29 new cases, 141 focused and 992 broad tests pass. Unknown creation, legacy/changed scope, external account identity and live-provider acceptance remain open |
| ENG-027 | Approved connector batches must stop further actions, retain every observed receipt and avoid concurrent/restart replay | `ExternalActionBroker.execute_plan` admission and receipt hooks; durable `external_execution` ownership and engine control/restart guards; `tests/test_external_batch_cancellation.py` | Verified in actual-engine/loopback fixtures: cancellation, uncertain results or receipt-write failures stop further admissions; concurrent controls cannot ship/resume/reapprove an active batch; interrupted batches require review. 10 new acceptance cases, 99 focused and 963 broad tests pass. Admitted remote effects are not reversed; unknown effects remain fenced |
| ENG-028 | Host-delivered QA/role context must fit the actual provider input contract | Direct Ollama pre-HTTP conservative byte admission, bounded output ceiling/minimum reserve and durable admission receipts;12 new acceptance methods | Host admission verified. Latest ENG-061 necessary-floor assessment finds26policy-bearing stage floors blocked at unchanged6912-byte allowance (same set before/after); older21count is historical. Full dynamic prompts,tokenizer/retention,semantic workflow acceptance and native calibration remain separate. |
| ENG-029 | Native Windows test preparation must stop/reap owned test runtimes and preserve installation state | `_reap_test_runtime` in `tools/cloud_runtime_smoke.py`, six smoke safety tests, joined revenue fixture workers and an isolated terminal test package | Cloud preparation verified: unsupported interrupt and timeout cleanup; 14 focused and 995 broad tests pass. User requested PowerShell to conserve Desktop Commander usage. Actual Windows/CMD/PowerShell and installed-version results await the local terminal report |
| ENG-030 | Prompts, role inputs and actual tools must agree | Five role prompts, mission-local read access, exact revenue v1 handoff, existing revision-policy references, current host tool listing and audited SHIPPING network denial; `tests/test_agent_prompt_handoffs.py` | Six new acceptance methods verified; read expansion preserves role writes/meta restrictions. Memory wording now distinguishes completed/internal runs from human-approved shipping. Full live output quality remains unmeasured |
| ENG-031 | Demand ranking must cross role boundaries without invented changes | VECTOR plans → FORGE existing output filename → WATCHDOG; typed canonical JSON host gate; `tests/test_demand_role_handoffs.py` | Both exact prior workflow configs reproduce rank failures; six new actual-engine/host-gate cases pass. All 1,016 broad tests and bounded five-role smoke pass with cleanup; no business lane enabled |
| ENG-032 | Referenced project policies must actually reach model context | Fourteen allowlisted policy/doc inputs and21 explicit stages; immutable source/staged/full-workflow bindings, complete per-call/final-QA blocks and drift fences;24 new policy tests | Host delivery verified with source/alias/restart/approval acceptance. No fabricated model inspections. Model capacity and semantic compliance remain separate; oversized input is refused |
| ENG-033 | Windows tests and real performance evidence must work without hosted Commander quota | Source-only pinned-Git runner, PowerShell entrypoint, exact blob verification, guarded suite/smoke and sanitized aggregate report | Cloud pinned575-file runner passes1078 broad tests75.804s and smoke3.260s with cleanup;19 PC runner and7 performance-report acceptance methods included. Actual Windows, dependency bootstrap, installed source and live usefulness pending |
| ENG-034 | Readiness must not arm work whose required local context already cannot fit | Loaded workflow/permission/policy preflight in `engine/readiness.py`; six acceptance methods in `tests/test_readiness_context_eligibility.py` | Fixed as a necessary context floor: default oversize, invalid settings and missing/unsafe metadata refuse before schedule/mission/model creation. Full dynamic admission and real quality remain separate; 57 focused, 1,084 broad tests and bounded five-role smoke pass |
| ENG-035 | Runtime recipe catalogs must not exhaust context for roles unable to use them | SHIPPING-only enabled recipe bay in `engine/runner.py`; actual registry/admission/physical-output acceptance in `tests/test_role_recipe_context.py` | Fixed: saves 2,504–2,569 bytes in the minimal core fixture; five role prompts admit under unchanged limits, actual first stage writes research. Full enabled SHIPPING schemas and existing approval/host gates retained; 67 focused and 1,089 broad tests pass. Policy-heavy capacity and live usefulness remain open |
| ENG-036 | Reviewed workflow definitions must reach unchanged installations without overwriting local configuration | Explicit --reconcile-workflows in canonical Python updater; exact Git defaults, workflow-only scope, shared transaction and retained compatible recovery bundle;22 new real-Git/OS/subprocess methods | Cloud verified:74 focused and1,111 broad tests pass. User edits/conflicts and unsafe paths refuse; packs/activation, permissions, policies/checkpoint/.env preserved. Native install, legacy bootstrap and other config reconciliation remain open |
| ENG-037 | Declared context and model suitability must match the exact selected model | Fresh bounded /api/show gate, exact tag status and durable sanitized admission receipts;12 new loopback/StateStore/readiness methods | Cloud verified:52 focused and1,123 broad tests pass. Unknown metadata, noncompletion or oversized allocation refuses before generation/arming. Advertised facts are not hardware/tokenizer/retention/quality proof; native calibration and21policy-heavy stage budgets remain open |
| ENG-038 | Model demand rankings must not redefine existing offer facts | Catalog validation in `engine/queueing.py`; 7 real SQLite/compiled-pack/restart methods in `tests/test_service_offer_authority.py` | Cloud verified: host name/prices/channels only; malformed facts refuse, zero/optional prices persist and proposed optimization stays labeled. Configured catalog does not prove live listing, channel approval, publication, payment or sale |
| ENG-039 | Direct/API/queue mission creation must reject a known-impossible local context floor | Shared `workflow_context_floors` in `engine/provider_context.py`, early `WorkflowEngine.create_mission` guard and readiness reuse;7 actual-engine/SQLite methods | Cloud verified: reject before mission state/files/model requests, including later QA. Queue failure is durable without mission/relaunch. Passing the floor is only necessary; native capacity, dynamic admission and useful output remain separate |
| ENG-040 | An existing service packet must contain every requested buyer file before owner approval | Trusted seven-file `required_text_outputs` contract, registry validation and `ReviewContext` prompt/receipt/current-proof enforcement;8 actual-engine/registry methods | Cloud verified: missing/provenance/body/coverage failures return to FORGE; all seven current files reach only approval; deletion/drift blocks approval or shipping. Physical completeness is a prerequisite for bounded QA, not semantic usefulness or sale |
| ENG-041 | One existing offer needs finished, reviewable sales/proof/fulfillment material | Seven chat-authored `local_promo_copy` drafts and fictional sample; offline builder/validator;9 new actual-file/ZIP/CLI methods | Local review artifact verified with exact hashes and independent chat quality review. Owner scope/public-copy approval, actual channel/checkout, paid conversion and delivery remain separate; no installed/live-model mission or sale claim |
| ENG-042 | Bounded service-offer QA needs exact policy/output coverage without weakening existing runtime proof | `tools/build_service_offer_qa_requests.py`, usage/limit guide,7 actual-file/CLI regressions;56 unexecuted requests pair complete drafts with all exact pinned policy bytes | Offline mechanical export/byte coverage and default-budget admission verified. Runtime semantic dependency/cross-file/evidence aggregation, cancellation/recovery and all21 policy-heavy stage refusals remain open; no provider or approval claim |
| ENG-043 | Native acceptance must not turn failed installed-file reads into preservation or revision proof | `tools/pc_acceptance.py`;13 new actual-file/orchestration cases; separate source/config matches and static ancestor guards | Cloud verified: unreadable/unsafe bytes stop before children or invalidate final PASS; known absence/custom defaults remain explicit and untouched. Native Windows/model/SSH and F: model migration remain unverified |
| ENG-044 | Queue totals must retain older active/held work outside the bounded detail history | `engine/queueing.py:snapshot`;4 new actual SQLite/mission tests; global HTTP fixture in `tools/cloud_runtime_smoke.py` | Cloud verified: global counts, explicit scope/total/truncation and one consistent read transaction.29 focused/1178 broad tests and bounded HTTP smoke pass; point observations do not authorize native maintenance |
| ENG-045 | Offline maintenance must not interpret unknown native activity as idle | `ULTRON_GET_LATEST_PYTHON.py`;17 new file/SQLite/CLI methods; strict state/path/sidecar/status checks | Cloud verified: refuse unsafe/unreadable/malformed/unknown activity before archive/update; preserve valid empty/inactive records.78 focused/1195 broad tests and HTTP smoke pass; installed updater/native migration remains separate |
| ENG-046 | Reviewed role permissions need an explicit source-to-installation transaction | `--reconcile-agents` in canonical updater; separate exact-Git role baseline; retained v3 recovery;15 new real-Git/file/CLI/OS-exit methods | Cloud verified: opt-in only config/agents.json, combined source/workflow/role update, conflict refusal and exact rollback. Registry receives intended reads while writes/SHIPPING denial hold. Native protocol/installation and other config remain open |

## Verification evidence

- Provider reconciliation milestone: **992 broad tests pass in 70.570 seconds**, **141 focused tests pass in 23.496 seconds**, including **29 new actual-engine/HTTP/SQLite acceptance methods**. Exact preceding source fails the original 28 methods with 45 assertion failures and no errors; a separate fixture reproduces and verifies repair of batch starvation. The final broad run follows fair rotation; the earlier 991-test success remains local. Frozen source, checkpoint and dashboard hashes stayed unchanged during tests. Five-role runtime smoke, including the actual read-only reconciliation HTTP route, passes in **3.527 seconds** with reaping and temporary-state cleanup.

- Approved connector-batch recovery milestone: **963 broad tests pass in 61.303 seconds**, **99 focused tests pass in 25.340 seconds**, including **10 new actual-engine/broker acceptance methods**. Nine of those ten fail against exact preceding source `71c5d153` with no errors. The normal three-action path also completes with one receipt/metric per action. Checkpoint/dashboard bytes and frozen execution-source hashes stayed unchanged during testing. Bounded simulation HTTP/queue/supervisor/five-role smoke passes in **4.723 seconds**, with process reaping and temporary-state removal.

- Cancellation/deadline/usage milestone: **953 broad tests pass in 49.109 seconds**, **157 focused tests pass in 24.979 seconds**, including **50 new acceptance methods** (27 actual-engine, 19 provider and 4 real-SQLite queue cases). The final integrated run includes the request ledger/retry and manual-restart repairs. The earlier 940-test passing run preceded those integration additions. Checkpoint/dashboard bytes and the frozen tested source hashes were preserved. Simulation HTTP/queue/supervisor/five-role smoke passes in **3.711 seconds**, with process reaping and temporary-state removal.

- QA-context milestone: **903 broad tests passed in 47.286 seconds**; **106 focused checks passed in 22.650 seconds**, including 26 new actual-engine acceptance cases. Independent acceptance passed all 26 in 6.841 seconds. The original 24-input starvation probe reproduces unseen-output PASS and its exact source hashes match baseline `b7a8cf3`. Final simulation smoke passed in 3.533 seconds with reaping/cleanup; checkpoint/dashboard bytes were unchanged. Initial integration failures were corrected: preserve the early Commander-approval precheck, and require fresh QA after artifact tampering rather than reapproval of an unreviewed version. Initial logs stay local.

- Physical agent/artifact boundary milestone: **877 broad tests passed in 40.391 seconds**; **81 focused checks passed in 6.281 seconds**, including18 new workspace and 18 new artifact acceptance cases. Prior-source workspace checks reproduce five failures with no errors; a real approved-engine baseline packages unapproved outside bytes through a symlink. The repaired path refuses aliases and verifies staged hashes before publishing. Simulation smoke passed in 3.506 seconds with reaping/cleanup; checkpoint/dashboard bytes stayed unchanged. No model, external action or installed runtime was used.

- Offline updater milestone: **841 broad tests passed in 36.076 seconds**; **56 focused tests passed in 2.192 seconds**, including 38 new acceptance cases. Independent maintenance acceptance passed all 38 cases in 0.989 seconds. Baseline fixtures reproduce configuration/checkpoint overwrite, introduced-file rollback leakage and stop/requeue despite `--no-start` with durable active work. Real local Git, SQLite, OS locks, hard-exit recovery and fresh imports verify the repair. The bounded simulation smoke passed in **3.415 seconds** with reaping/cleanup. Checkpoint/dashboard bytes were unchanged during the final suite. No installed Windows update or network/provider download was performed.

- Legacy launcher retirement milestone: **26 focused tests passed in 0.121 seconds**, including five new test methods protecting ten complete literal BAT command contracts and actual Python CLI refusal. Previous source produces **14 subtest failures across five tests**, with no errors. Fixture workspaces/home are isolated, Python children are bounded/reaped, and user files remain byte-identical with no backup artifacts. The simulation smoke passed in **3.370 seconds** with cleanup. Runtime engine/canonical starter code did not change; the previous 798-test broad baseline was retained rather than rerun. Native Windows remains unverified.

- Canary evidence milestone: **798 broad tests passed in 35.704 seconds**; **64 focused tests passed in 4.050 seconds**, including 15 new real-SQLite acceptance cases. A disposable copy of previous source `d44b1d8` reproduces seven failures across eight selected cases with no errors. The simulated HTTP/runtime smoke passed in **3.356 seconds**, with child reaping and temporary-state removal. Dashboard/checkpoint bytes were preserved during testing.

- Payment recovery milestone: **782 broad tests passed in 36.460 seconds**; the production modules stayed unchanged while one final real-store reconstruction test was added. The final focused run passed **54 tests in 0.240 seconds**, including all **33 new payment regressions**. Five projection failures reproduce against prior source `a687fe5` in a disposable copy. The real-store case rebuilds cash, queue, state, registry, router and bridge, then reconciles twice while retaining one durable QUEUED job. Checkpoint/dashboard bytes were preserved across the broad suite.

- Connector receipt/recovery milestone: **750 tests passed in 34.642 seconds** via `sh run_tests_mac_linux.sh`; 53 focused connector/outreach tests passed in 0.230 seconds, including 23 new actual-SQLite regressions. Previous connector source reproduced expired-lease replay, invalid-token downgrade of COMPLETED, and requeue without reconciliation. Independent prior-source checks also reproduced both bridge transaction races. No external draft/provider call was made. Broad checks preserved dashboard and checkpoint bytes.

- Shared schedule-hold milestone: **727 tests passed in 35.217 seconds** via `sh run_tests_mac_linux.sh`; 49 focused queue/supervisor/startup tests passed in 1.931 seconds. A disposable copy of the previous source failed the overlap, later-user-pause and both startup-pause cases as expected (three test methods, four assertions). Tracked dashboard and checkpoint hashes remained unchanged during the broad run.

- Recovery/QA milestone: `sh run_tests_mac_linux.sh` passed **715 tests in 33.638 seconds**. The 18 focused supervisor/startup tests and 50 focused QA/engine tests passed. After the broad run exposed a pre-existing dashboard-output side effect, a test-only isolation repair passed five focused tests with the actual tracked dashboard byte hash unchanged; production source was unchanged after the broad validation.
- The direct-employer preparation fixture now mocks its synthetic ATS probe and asserts the exact URL handoff, removing an external-network dependency without changing production verification.

- Initial unprepared restricted run: 674 tests, two failures and 25 errors. This included unavailable loopback sockets and a missing generated buyer package; it is not evidence of 27 product defects.
- Network-enabled unprepared run: 681 tests, one failure and 13 errors, all remaining reported failures/errors tied to the missing generated buyer package and its dependent SQLite-hygiene subprocess.
- Focused supervisor/wiring/yield run after review: 16 tests passed, including real-registry stale-policy deferral, reload, and one-canary recovery.
- Workflow/engine/routing/thread run: 50 tests passed, including 12 new workflow regressions.
- Isolated builder and downstream digital-product/marketplace/SQLite run: 17 tests passed.
- Final integrated post-review suite via `sh run_tests_mac_linux.sh`: **695 tests passed in 33.828 seconds**. Changed Python modules compile, frontend JavaScript syntax passes, JSON parses and `git diff --check` passes.
- Prepared full-suite run via `sh run_tests_mac_linux.sh`: **681 tests passed in 34.826 seconds**; buyer ZIP structural validation passed. Loopback/network permissions were enabled for the HTTP test servers. Windows batch execution and the installed runtime are not verified on this Linux environment.

### Cloud runtime verification

`python tools/cloud_runtime_smoke.py --timeout 45` passed on the provider-reconciliation continuation in 3.527 seconds, including the read-only mission reconciliation endpoint. The real HTTP runtime reported an active queue and supervisor with no seeded jobs or schedules. The simulated mission exercised ORACLE, VECTOR, FORGE, WATCHDOG, one QA revision, the approval gate, and explicitly approved local SHIPPING. The outbox ZIP and integrity manifest were verified. The child process was reaped and temporary state removed.

Three focused safety regressions pass: working-source/state preservation, application-credential exclusion, and blocking non-loopback Python connections before connect. All nine workflow definitions validate as manual-only, with their job steps unchanged. The current broad regression baseline is 992 passing tests in 70.570 seconds; the provider-reconciliation repair passed 141 focused tests (29 new acceptance cases). These cloud checks do not claim real-model quality or permanent hosting. The latest result JSON stays at `/workspace/ultron-test-results/provider-reconciliation-smoke.json` and is not uploaded as a GitHub artifact.

## Agent and handoff inventory

| Role | Writes | Reads | Implementation and verification |
| --- | --- | --- | --- |
| ORACLE | intelligence | input, intelligence | `config/agents.json`, `engine/runner.py`; role tests exist, live performance pending |
| VECTOR | plans | input, intelligence, plans | `config/agents.json`, `engine/runner.py`; role tests exist, live performance pending |
| FORGE | output | input, intelligence, plans, output, qa | `config/agents.json`, `engine/runner.py`; role tests exist, live performance pending |
| WATCHDOG | qa | input, intelligence, plans, output, qa | `config/agents.json`, `engine/runner.py`; role tests exist, live performance pending |
| SHIPPING | shipping | input, intelligence, plans, output, qa, shipping | `config/agents.json`, `engine/runner.py`; role tests exist, live performance pending |

The swarm declares 23 specialized pools and 152 logical slots with physical concurrency 2. Logical slots are routing identities, not proof of concurrently running agents.

## Workflow inventory

| Workflow | Agent handoff | Packs referencing it |
| --- | --- | --- |
| `active_cash_buyer_scout` | oracle:discover → vector:qualify → oracle:verify → forge:shortlist → watchdog:qa → shipper:ship | active_cash_buyer_scout |
| `active_cash_fulfillment` | oracle:scope_lock → vector:plan → forge:production → watchdog:qa → shipper:ship | active_cash_paid_fulfillment |
| `active_cash_service` | oracle:research → watchdog:research_qa → vector:strategy → watchdog:scope_qa → forge:production → watchdog:qa → shipper:ship | active_cash_white_label, active_cash_microservice |
| `autonomous_output` | oracle:recon → vector:route → forge:build → watchdog:qa → shipper:ship | No workflow pack |
| `competitor_lab` | oracle:recon → vector:route → forge:build → watchdog:qa → shipper:ship | No workflow pack |
| `content_affiliate_pilot` | oracle:research → vector:strategy → forge:drafts → watchdog:qa → shipper:ship | content_affiliate_pilot |
| `core_handoff` | oracle:recon → vector:route → forge:build → watchdog:qa → shipper:ship | verified_production, automation_handoff_pack, resource_revision |
| `direct_digital_product` | oracle:recon → vector:route → forge:build → watchdog:qa → shipper:ship | digital_product_pilot |
| `direct_employer_application` | oracle:verify_role → vector:fit_plan → forge:build → watchdog:qa → shipper:ship | direct_employer_application_pack |
| `etsy_demand_monitor` | oracle:research → vector:rank → forge:build → watchdog:qa | etsy_demand_monitor |
| `etsy_production` | oracle:recon → vector:route → forge:build → watchdog:qa → shipper:ship | etsy_product_factory |
| `fiverr_etsy_launch` | oracle:research → vector:strategy → forge:build → watchdog:qa → shipper:ship | fiverr_etsy_launch |
| `fiverr_profile_quick_services` | oracle:research → vector:strategy → forge:build → watchdog:qa → shipper:ship | fiverr_profile_quick_services |
| `money_opportunity_scout` | oracle:research → vector:strategy → forge:production → watchdog:qa → shipper:ship | money_opportunity_scout |
| `passive_distribution_prep` | oracle:research → watchdog:research_qa → vector:strategy → forge:build → watchdog:qa → shipper:ship | passive_distribution_prep |
| `passive_income_factory` | oracle:research → watchdog:research_qa → vector:strategy → watchdog:scope_qa → forge:production → watchdog:qa → shipper:ship | passive_income_factory |
| `price_client_acquisition` | oracle:recon → vector:route → forge:build → watchdog:qa → shipper:ship | price_client_acquisition, price_marketing_online_outreach |
| `price_marketing_fulfillment` | oracle:recon → vector:route → forge:build → watchdog:qa → shipper:ship | pm_brand_refresh, pm_lead_generation_pro, pm_growth_engine_suite, pm_market_leader |
| `price_marketing_revenue` | oracle:prospect_research → vector:opportunity_audit → forge:sales_pack → vector:revision_strategy → forge:conversion_revision → oracle:adversarial_critique → forge:approval_packet → watchdog:qa → shipper:ship | price_marketing_prospect |
| `price_marketing_scout` | oracle:discover → vector:screen → oracle:second_pass → forge:shortlist → watchdog:qa → shipper:ship | price_marketing_scout |
| `service_demand_monitor` | oracle:research → vector:rank → forge:build → watchdog:qa | service_demand_monitor |
| `service_offer_factory` | vector:route → forge:build → watchdog:qa → shipper:ship | service_offer_factory |
| `short_video_media_farm` | oracle:research → vector:strategy → forge:production → watchdog:qa → shipper:ship | short_video_media_farm |

## Plan inventory

Inventory proves files were found and fingerprinted. It does not claim that all plan requirements are implemented or that all plans have been semantically audited. Current architecture documentation spans historical versions; resolve conflicts using newest user instructions and verified implementation.

| Plan | Review status |
| --- | --- |
| [ACTIVE_CASH_NOW_PROMPT.md](ACTIVE_CASH_NOW_PROMPT.md) | Inventoried; requirement-by-requirement audit pending |
| [AGENT_SUPERVISOR.md](AGENT_SUPERVISOR.md) | Requirements traced below; shared schedule holds verified under ENG-013 |
| [APPLICATION_CONVERSION.md](APPLICATION_CONVERSION.md) | Inventoried; requirement-by-requirement audit pending |
| [APPLICATION_FOLLOWTHROUGH.md](APPLICATION_FOLLOWTHROUGH.md) | Inventoried; requirement-by-requirement audit pending |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Historical v0.16 execution/authority spine inspected; full feature audit pending |
| [CROSS_CHAT_SYNC_PROTOCOL.md](CROSS_CHAT_SYNC_PROTOCOL.md) | Inventoried; requirement-by-requirement audit pending |
| [DIGITAL_PRODUCT_FACTORY_PROMPT.md](DIGITAL_PRODUCT_FACTORY_PROMPT.md) | Inventoried; requirement-by-requirement audit pending |
| [ETSY_FIRST_LISTING_EXACT_PUBLISH_PACKET.md](ETSY_FIRST_LISTING_EXACT_PUBLISH_PACKET.md) | Inventoried; requirement-by-requirement audit pending |
| [ETSY_LAUNCH_SYSTEM.md](ETSY_LAUNCH_SYSTEM.md) | Inventoried; requirement-by-requirement audit pending |
| [ETSY_LISTING_DRAFTS.md](ETSY_LISTING_DRAFTS.md) | Inventoried; requirement-by-requirement audit pending |
| [ETSY_SHOP_PROFILE.md](ETSY_SHOP_PROFILE.md) | Inventoried; requirement-by-requirement audit pending |
| [FIRST_CASH_BRIDGE_PROMPT.md](FIRST_CASH_BRIDGE_PROMPT.md) | Inventoried; requirement-by-requirement audit pending |
| [FIRST_DOLLAR_OPERATIONS.md](FIRST_DOLLAR_OPERATIONS.md) | Inventoried; requirement-by-requirement audit pending |
| [FIVERR_ETSY_LAUNCH_TODAY.md](FIVERR_ETSY_LAUNCH_TODAY.md) | Inventoried; requirement-by-requirement audit pending |
| [FIVERR_FIRST_GIG_EXACT_PUBLISH_PACKET.md](FIVERR_FIRST_GIG_EXACT_PUBLISH_PACKET.md) | Inventoried; requirement-by-requirement audit pending |
| [FIVERR_PROFILE_AND_ETSY_SHOPS_SETUP.md](FIVERR_PROFILE_AND_ETSY_SHOPS_SETUP.md) | Inventoried; requirement-by-requirement audit pending |
| [FIVERR_PROMO_COPY_CATEGORY_FIELD_MAP_20261008.md](FIVERR_PROMO_COPY_CATEGORY_FIELD_MAP_20261008.md) | Inventoried; requirement-by-requirement audit pending |
| [MARKETPLACE_NICHE_ATTACK_RESEARCH_2026-10-08.md](MARKETPLACE_NICHE_ATTACK_RESEARCH_2026-10-08.md) | Inventoried; requirement-by-requirement audit pending |
| [MONETIZATION_MODE_PROMPT.md](MONETIZATION_MODE_PROMPT.md) | Inventoried; requirement-by-requirement audit pending |
| [OVERNIGHT_BUILD_MODE.md](OVERNIGHT_BUILD_MODE.md) | Inventoried; requirement-by-requirement audit pending |
| [PASSIVE_INCOME_COMMANDER_PROMPT.md](PASSIVE_INCOME_COMMANDER_PROMPT.md) | Inventoried; requirement-by-requirement audit pending |
| [PASSIVE_INCOME_RUNBOOK.md](PASSIVE_INCOME_RUNBOOK.md) | Inventoried; requirement-by-requirement audit pending |
| [PASSIVE_TRAFFIC_FLYWHEEL_PROMPT.md](PASSIVE_TRAFFIC_FLYWHEEL_PROMPT.md) | Inventoried; requirement-by-requirement audit pending |
| [PRICE_MARKETING_ASSET_MASTER_V2026_10_08.md](PRICE_MARKETING_ASSET_MASTER_V2026_10_08.md) | Inventoried; requirement-by-requirement audit pending |
| [PRICE_MARKETING_CURRENT_MASTER_STANDARD.md](PRICE_MARKETING_CURRENT_MASTER_STANDARD.md) | Inventoried; requirement-by-requirement audit pending |
| [PRICE_MARKETING_FIVERR_2X2_LAUNCH_V3_20261008.md](PRICE_MARKETING_FIVERR_2X2_LAUNCH_V3_20261008.md) | Inventoried; requirement-by-requirement audit pending |
| [PRICE_MARKETING_FIVERR_GALLERY_PDF_PROOF_STANDARD_20261008.md](PRICE_MARKETING_FIVERR_GALLERY_PDF_PROOF_STANDARD_20261008.md) | Inventoried; requirement-by-requirement audit pending |
| [PRICE_MARKETING_FIVERR_TWO_GIG_PRICE_PROOF_20261008.md](PRICE_MARKETING_FIVERR_TWO_GIG_PRICE_PROOF_20261008.md) | Inventoried; requirement-by-requirement audit pending |
| [PRICE_MARKETING_MARKETPLACE_INDIVIDUAL_UPLOAD_STANDARD_20261008.md](PRICE_MARKETING_MARKETPLACE_INDIVIDUAL_UPLOAD_STANDARD_20261008.md) | Inventoried; requirement-by-requirement audit pending |
| [PRICE_MARKETING_MULTIMARKET_GOLD_STANDARD_20261008.md](PRICE_MARKETING_MULTIMARKET_GOLD_STANDARD_20261008.md) | Inventoried; requirement-by-requirement audit pending |
| [PRICE_MARKETING_ONLINE_OUTREACH.md](PRICE_MARKETING_ONLINE_OUTREACH.md) | Inventoried; requirement-by-requirement audit pending |
| [PRICE_MARKETING_SCOUT_PDF_HANDOFF.md](PRICE_MARKETING_SCOUT_PDF_HANDOFF.md) | Inventoried; requirement-by-requirement audit pending |
| [PRICE_MARKETING_WIX_PASSIVE_FUNNEL.md](PRICE_MARKETING_WIX_PASSIVE_FUNNEL.md) | Inventoried; requirement-by-requirement audit pending |
| [QUICK_CASH_MODE.md](QUICK_CASH_MODE.md) | Inventoried; requirement-by-requirement audit pending |
| [SHORT_VIDEO_MEDIA_FARM_PROMPT.md](SHORT_VIDEO_MEDIA_FARM_PROMPT.md) | Inventoried; requirement-by-requirement audit pending |
| [SHORT_VIDEO_PUBLISH_FEEDBACK.md](SHORT_VIDEO_PUBLISH_FEEDBACK.md) | Inventoried; requirement-by-requirement audit pending |
| [SHORT_VIDEO_RENDERER_SETUP_WINDOWS.md](SHORT_VIDEO_RENDERER_SETUP_WINDOWS.md) | Inventoried; requirement-by-requirement audit pending |
| [SHORT_VIDEO_SOCIAL_CONNECTORS.md](SHORT_VIDEO_SOCIAL_CONNECTORS.md) | Inventoried; requirement-by-requirement audit pending |
| [ULTRON_CANONICAL_CASH_MACHINE_PROMPT.md](ULTRON_CANONICAL_CASH_MACHINE_PROMPT.md) | Inventoried; requirement-by-requirement audit pending |
| [ULTRON_CAPITAL_FLEXIBLE_LAUNCH_SPRINT.md](ULTRON_CAPITAL_FLEXIBLE_LAUNCH_SPRINT.md) | Inventoried; requirement-by-requirement audit pending |
| [ULTRON_FIRST_DOLLAR_MARKETPLACE_MISSION.md](ULTRON_FIRST_DOLLAR_MARKETPLACE_MISSION.md) | Inventoried; requirement-by-requirement audit pending |
| [ULTRON_FIVERR_GALLERY_FACTORY_MASTER_20261008.md](ULTRON_FIVERR_GALLERY_FACTORY_MASTER_20261008.md) | Inventoried; requirement-by-requirement audit pending |
| [USER_ACTION_QUEUE.md](USER_ACTION_QUEUE.md) | Inventoried; requirement-by-requirement audit pending |

## Supervision plan trace

[AGENT_SUPERVISOR.md](AGENT_SUPERVISOR.md) is mapped here at requirement level.
Source/test evidence establishes local behavior; no row establishes installed uptime
or live-provider performance.

| Planned requirement | Implementation / acceptance evidence | Status / next action |
| --- | --- | --- |
| Observe durable jobs, stable failure signatures and role/pack health | `AgentSupervisor.reconcile`, `_failure_signature`, `_agent_health`, `_pack_health`; `tests/test_agent_supervisor.py` | Existing focused coverage; bounded snapshots remain engineering signals |
| One bounded second chance, deduplicated against equivalent work | `_queue_second_chance`, `_equivalent_success_or_open`; supervisor retry/dedup regressions | Covered locally; queue retries still precede supervisor recovery |
| Two distinct failures quarantine only the affected scheduled pack | `_create_or_update_quarantines`, `_pause_matching_schedules`; repeated-failure and unrelated-schedule regressions | Shared queue-owned holds, later user pauses and startup boundaries covered by ENG-013/016 |
| Persist remediation/source payload when the queue window expires | SQLite quarantine payloads and remediation JSON; aged-out-source regression | Covered locally; files and queue state provide evidence rather than agent claims |
| Execute a repair before treating canary completion as recovery proof | Startup/loaded fingerprints and version-aware lifecycle, ENG-011 | Full idle restart required; 18 focused tests and the 715-test integration suite pass |
| Reopen a resolved quarantine only for a new distinct failed job | `resolved_failure_count` and distinct-failure regression | Covered locally; historical scans must not reactivate it |
| A canary may validate only failure identities known before dispatch | Durable `canary_baseline_json`, sticky new-ID invalidation and queue idempotency lookup; `tests/test_supervisor_canary_evidence.py` | ENG-019 covers restart, same-cycle completion, equal counts, reclassification, legacy migration and interrupted launches; schedule holds cannot be transiently released on rejection |
| Keep auth, external actions, approval and payment gates authoritative | `_classify` / human-gate regression, unchanged host QA and approval tests | Local recovery cannot authorize external work |
| Report yield without claiming submissions or revenue | `engine/agent_yield.py`, `tests/test_agent_yield.py` | Queue/artifact readiness only; external outcomes remain unknown |

## Additional inspected entrypoints

| Document | Mapping / remaining acceptance |
| --- | --- |
| [README.md](../README.md) | Current engineering priority reconciled with newest user instructions; six absent handoff references replaced |
| [START_HERE_V050.md](../START_HERE_V050.md) | Startup and offline-update behavior reconciled with current source; ENG-021 legacy protocol/bootstrap/config reconciliation and ENG-007 installed Windows acceptance remain open |
| [CONNECTOR_SETTLEMENT_CONTRACTS.md](CONNECTOR_SETTLEMENT_CONTRACTS.md) | Draft recovery accepted under ENG-017 and settlement recovery under ENG-018; external-worker/account acceptance remains ENG-014 |

## Recovery/QA saved milestone

[PR #43](https://github.com/rileyman211/AI-Agent-Farm/pull/43) merged as `feeec907c074bbea0de4536b30cca949dd9da87c`. Its tree matches the tested engineering head exactly. The next local branch is `codex/ultron-schedule-holds-20261021`, beginning with the reproduced ENG-013 shared schedule-hold repair. Post-merge branch/checkpoint bookkeeping remains local until the next meaningful code backup.

## Shared schedule-hold acceptance

The queue now owns pack/signature holds and each schedule's restoration intent in the same SQLite transaction. All active signatures acquire ownership before any canary release. Final release alone can restore a host-paused schedule; explicit operator pauses, exhausted schedules and unowned legacy pauses stay disabled. Release failure rolls back and keeps the canary pending for retry after restart. New schedules in a held pack cannot bypass it. Startup respects existing disabled demand schedules and skips their bootstrap jobs.

Evidence: `tests/test_schedule_quarantine_holds.py` uses actual queue/supervisor SQLite databases without starting workers or executing a model. The bounded HTTP smoke separately verifies the running simulation queue, supervisor, role handoff, approval and packaging. These checks do not verify Windows installation, live-provider quality or continuous hosting.

## Shared-hold saved milestone

[PR #44](https://github.com/rileyman211/AI-Agent-Farm/pull/44) merged as `85b613dbfccc93bc1f82374c6fb7bc5e919843d7`. Its tree matches the 727-test engineering head exactly. The next local branch is `codex/ultron-connector-recovery-20261021` for ENG-014 connector/settlement failure and restart acceptance. Post-merge bookkeeping remains local until the next meaningful code backup.

## Connector recovery acceptance

| Requirement / handoff | Implementation and acceptance evidence | Remaining boundary |
| --- | --- | --- |
| Lease expiry / errors must not authorize another provider attempt | Durable `UNCERTAIN`; original-token late positive receipt allowed; expiry and malformed-time regressions | A real provider outcome must be inspected externally before a no-action attestation |
| Completion must remain terminal | Late failure cannot downgrade `COMPLETED`; conflicting receipt fields reject | Receipt acceptance records caller-supplied facts; it is not independent provider verification |
| Receipt must precede bridge mutation and survive crashes | Immutable `RECEIPT_RECORDED`, `reconcile_receipt`; before/after-write failure and simulated-crash cases across actual DB reconstruction | Reconciliation only reapplies local state, never invokes a provider |
| Stale receipts must not attach to refreshed content | Expected handoff hash checked inside bridge write transaction; prepare/record cross-instance race regressions | Conflicting stale positive receipts remain journaled for review |
| Claims and retry resolution must be atomic | `BEGIN IMMEDIATE` on queue mutations; concurrent queue instance and late-failure tests | Legacy attempted queued retries are uncertain until explicitly reconciled |
| Retry must be tied to the specific uncertain request | Exact outer queue hash, strict true no-action attestation and evidence reference; superseded work cancels instead of replaying | A reference/flag is caller evidence, not host-side inspection of the external account |

The HTTP runtime exposes `/api/connector-work/reconcile` for stored receipts. The
existing bridge and approval suites remain green; no email/draft was created or sent
through a provider during these tests. The external lease consumer, account binding
and settlement/payment acceptance still require their own evidence.

## Connector recovery saved milestone

[PR #45](https://github.com/rileyman211/AI-Agent-Farm/pull/45) merged as `a687fe5930de50c737f0631166c4f9b346320d47`. Its tree matches the 750-test engineering head exactly. The next local branch is `codex/ultron-settlement-recovery-20261021` for payment-link/router split-write and settlement journal acceptance under ENG-014. Post-merge bookkeeping remains local until the next meaningful code backup.


## Payment-link and settlement recovery acceptance

| Requirement / handoff | Implementation and acceptance evidence | Remaining boundary |
| --- | --- | --- |
| Bridge link commit → payment router → cash request must survive split writes | Identical `record_link_created` replay traverses the chain; router request replay repairs its cash projection; changed evidence or request amount/currency rejects | Caller must verify the original provider outcome before recording a receipt; replay only applies local state |
| Router payment → cash payment must precede fulfillment | Matching payment projection is repaired and reread before enqueue; conflicts stop reconciliation | Direct manual cash edits remain separately authorized reports |
| Queue persistence → router job → cash fulfillment must recover | Stable queue key preserves one job; replay repairs the final cash status after the router job commit | A queued job is not successful fulfillment, delivery or buyer acceptance |
| Legacy APPLIED receipt must not hide missing cash evidence | Reconciliation revalidates and repairs the complete chain instead of returning early | Held/closed records with missing evidence require review; later fulfilled states remain intact |
| A payment observation must match one case | Exact finite amount/currency, immutable reference, same-provider cross-case guard under `BEGIN IMMEDIATE`; concurrent-instance regression | Payment Link/request references may be reused; they never prove payment |
| Test mode and payout must remain distinct from settlement | Strict boolean mode, test-link rejection and independent payout observations tested | No synthetic observation proves live settlement, payout availability or bank arrival |

The broad suite passed **782 tests in 36.460 seconds**. The isolated HTTP smoke passed
in **3.396 seconds**, with all five simulated roles, QA revision, approval, local ZIP,
process reaping and temporary-state removal. Logs remain local. No provider or real
payment action was executed. All 33 new payment cases pass in the final 54-test focused run. Five baseline
projection failures reproduce against previous source. One real-store reconstruction
case was added after the broad suite; production code did not change. Details and
local report paths are recorded in the checkpoint. Legacy duplicate observations
through the direct reconciliation helper remain a later audit item; connector
reconciliation uses the guarded payment observation path.


## Payment recovery saved milestone

[PR #46](https://github.com/rileyman211/AI-Agent-Farm/pull/46) merged as `d44b1d833953de73451a013c3e022d30d1d6e90c`. Its tree matches reviewed head `506b00f6822dbef101d2dffc495d97d80d857086` exactly. The broad suite passed 782 tests; the final focused run also verifies the additional real-store reconstruction case. The next local branch is `codex/ultron-canary-failure-audit-20261021`, beginning with distinct failure observations arriving during a successful canary. Post-merge branch/checkpoint bookkeeping stays local until the next meaningful code backup.


## Canary failure-evidence acceptance

The prior supervisor refreshed `failure_count` before accepting a COMPLETE canary,
then copied that total into `resolved_failure_count`. A distinct new failure during
the attempt could therefore be treated as repaired, releasing its schedule hold.

The supervisor now freezes the eligible failed-job identities and loaded fingerprint
before enqueue. Later IDs invalidate that baseline durably, including equal-count
replacement and jobs reclassified into the signature. Reclassifying a newer failure
away cannot erase the invalidation. The attempt stays tracked while its job is open;
terminal rejection preserves the hold and consumes its attempted version until a
newer repair is loaded. Legacy or malformed baselines cannot authorize release.

A queue commit before the supervisor launch-state write is recovered by its exact
versioned idempotency key. The supervisor adopts that job before dispatching another
version, and reads a known canary directly if it leaves the bounded snapshot window.
The tests use isolated real queue/supervisor SQLite stores, inert engines and no
workers, models or external actions. A due scheduler is probed inside the release
window to verify that invalidated attempts never briefly resume the lane.


## Execution-source inventory beyond documentation

The checkpoint now also fingerprints 190 tracked execution/configuration and handoff sources in `execution_spec_inventory`. Inventory is not semantic acceptance or authorization to run a historical strategy.

| Source category | Count / purpose | Next acceptance |
| --- | --- | --- |
| Manual GitHub workflow definitions | 9 | Inventoried; requirement and invocation mapping pending |
| Root Windows/Python/PowerShell launch, update, mode and compatibility entrypoints | 85 | Inventoried; requirement and invocation mapping pending |
| Research inbox, historical targets and launch checklist | 3 | Inventoried; requirement and invocation mapping pending |
| Configuration, model/permission policies, pack briefs and operational ledgers | 45 | Inventoried; requirement and invocation mapping pending |
| Executable agent-stage workflows | 23 | Inventoried; requirement and invocation mapping pending |
| Runner role prompts and commander instructions | 2 | Inventoried; requirement and invocation mapping pending |
| Cloud acceptance, guarded migrations and engineering tools | 23 | Inventoried; requirement and invocation mapping pending |

Canonical source chain inspected: `ULTRON_ONE_CLICK_WINDOWS.bat` → `ULTRON_LIVE_WINDOWS.bat` → `launch_local_ollama_farm_windows.ps1`; updater `ULTRON_GET_LATEST_WINDOWS.bat` → `ULTRON_GET_LATEST_PYTHON.py`. `ULTRON_UPGRADE_WINDOWS.bat` identifies itself as a compatibility alias. ENG-020 records the verified 1.7b/8b drift in other repair scripts. Invocation reachability and installed changes require separate evidence. Historical opportunity documents and paused revenue/job/marketing lanes remain inactive.


## Canary recovery saved milestone

[PR #47](https://github.com/rileyman211/AI-Agent-Farm/pull/47) merged as `402a8b0b0228eddd9e0c8bfa7712e09296209004`. Its tree matches reviewed/tested head `0d1e0532625a52f52c964003ca763869035a72f2` exactly. All 798 broad tests, 64 focused checks and the bounded simulation smoke pass. The next local branch is `codex/ultron-launch-policy-audit-20261021` for ENG-020 legacy repair-launcher reachability/guards and production model-policy drift. Post-merge branch/checkpoint bookkeeping stays local until the next meaningful code backup.


## Legacy launcher retirement acceptance

ENG-020 traced all ten root BATs selecting/requiring `qwen3:1.7b`, including the
three initial repair scripts and their force/route/resume/fast-brain variants.
The canonical one-click/live/direct-Ollama chain does not call them. Several old
paths killed listeners, pulled/warmed models, replaced application/config files,
or invoked the StarNet migration helper without checking active jobs.

All ten now permit only literal notice commands and fixed exit code 2, with no
automatic replacement handoff. The helper CLI refuses before workspace discovery,
backup or writes. Its historical pure transformation APIs remain for compatibility.
The [launcher safety guide](LOCAL_LAUNCHER_SAFETY.md) maps current entrypoints;
README and START_HERE now describe actual source behavior instead of claiming an
absent automatic migration/rollback installer.

Acceptance combines complete static command grammar checks with real Python CLI
runs against synthetic user workspaces/home. This establishes source refusal and
fixture preservation, not native CMD/PowerShell behavior or changed installed copies.
At the ENG-020 milestone, the updater still had independent ENG-021 mutation/idle/
preservation gaps. The later offline-maintenance acceptance below repairs those
source paths; legacy installation migration remains separate. No retired command
invokes the updater. No installed update, Windows script, model pull, or provider
action ran during the ENG-020 milestone.


## Legacy launcher saved milestone

[PR #48](https://github.com/rileyman211/AI-Agent-Farm/pull/48) merged as `8575841e2aa8e822863d366c0bb9f4d5e0c0dba3`. Its tree exactly matches reviewed/tested head `46c0e63813ee54cab58b6e905eb3277b833165d6`. All 26 focused checks and the bounded simulation smoke pass; the prior 798-test broad baseline remains separately identified. The next local branch is `codex/ultron-updater-maintenance-20261021` for ENG-021 active-job and local-config/checkpoint preservation. Post-merge bookkeeping stays local until the next meaningful code backup.


## Offline updater acceptance

The baseline probe against `8575841e2aa8e822863d366c0bb9f4d5e0c0dba3` demonstrates
that the former updater overwrote local config/checkpoints, left introduced modules
after rollback, and stopped/requeued active durable work even with `--no-start`.
The local report is `/workspace/ultron-test-results/updater-maintenance-baseline-probe.json`.
Its process/network/runtime actions are mocked in disposable fixtures; it did not
run an installed updater.

| Requirement and acceptance | Implementation bridge | Verified evidence and remaining boundary |
| --- | --- | --- |
| No maintenance may disrupt active work | `maintenance` shares `RuntimeSingletonLock`; idle checks read mission JSON, queue SQLite and listeners before archive access | Actual OS-lock contention and STARTING/RUNNING queue fixtures refuse without source mutation; unreadable state fails closed; no stop/requeue/start path remains |
| Startup must never import partially updated execution code | `runtime.py` acquires the singleton before source identity and execution imports; durable transaction marker survives OS-owner crash | A real runtime child refuses the marker before source/provider/state imports; a hard-exit update child releases its lock but leaves startup fenced |
| Preserve current local policy, checkpoint and artifacts | `excluded_relative` excludes complete config/state/artifact trees and local environment/install metadata | Success, rollback and refusal fixtures compare preserved bytes and ensure incoming-only config is not installed; new defaults require deliberate reconciliation |
| Preserve source edits and reject uncertain/downgraded input | Exact commit identity; clean Git or recorded source manifest; ancestor proof; snapshot, backup and per-target drift checks | Real Git fixtures cover clean ancestor, dirty work, manifest-newer downgrade and clean-check race; deletion, collision, symlink and overlay interleaving cases preserve user edits |
| Restore exactly the managed source set after validation failure/crash | Staged files, verified old backups, write-ahead journal, upstream deletion tombstones, previous manifest restoration | Introduced files removed; removed-upstream files restored; storage-failure recovery resumes; corrupt backups or unexpected edits/deletions retain the startup blocker |
| Restored source must execute restored code | Targeted managed-module bytecode invalidation before overlay and before recovery marker clearance | Equal-length/equal-mtime old/new module test compiles incoming code, rejects validation, then imports the old value in a fresh Python child |
| Alternate entrypoints must not bypass maintenance | Canonical BAT requires protocol 1 and never downloads a missing updater; old PS1 updater and repair BAT refuse | Source command contracts verify no stop/download/alternate handoff. Native CMD/PowerShell and installed copies remain unverified |
| Recovery must remain executable if an overlay crashes | Ordinary updates preserve Python updater, canonical updater BAT, runtime-lock module and package import control | Control-file preservation fixtures pass; installed/incoming early-fence protocols are checked before ordinary updates. Updating the maintenance protocol itself needs separate verified migration |

All **38 new acceptance tests**, **56 focused checks** and **841 broad tests** pass.
The simulation-only HTTP/queue/supervisor/role smoke passes and reaps its child.
Review found and repaired both snapshot races and the stale-bytecode rollback gap.
Logs remain local. No GitHub workflow, live model, business lane or installed
runtime was started by these checks.

ENG-021 is repaired for the compatible offline application-update path. Legacy
protocol/source-baseline bootstrap, missing local revision history, config-default
reconciliation and installed Windows acceptance remain explicit gates. Unknown
state is refused, not adopted automatically. Arbitrary concurrent-editor and
power-loss durability are outside the verified cooperative-process/crash scope.
The next source work audits effective role/stage/pack/swarm contracts across the
configured lanes; historical revenue/job/marketing plans remain inactive.


## Offline updater saved milestone

[PR #49](https://github.com/rileyman211/AI-Agent-Farm/pull/49) merged as `e65dca0323bf1fdff4ed698b8414a73e11f0442a`. Its tree exactly matches reviewed/tested head `c80bc752631cf596e54a2850732373232f30c4de`. All 841 broad tests, 56 focused checks (38 new maintenance acceptance cases) and the bounded simulation smoke pass. No Actions workflow was dispatched. Legacy installation/protocol bootstrap, config-default reconciliation and installed Windows acceptance remain open. The next local branch is `codex/ultron-agent-contract-audit-20261021` for effective role/stage/pack/swarm contract auditing. Post-merge bookkeeping stays local until the next meaningful code backup.


## Agent execution contracts and physical boundary acceptance

The static role/stage/pool trace covers all **121 stage-role pairs** across **23
workflows**: ORACLE 25, VECTOR 24, FORGE 23, WATCHDOG 28, SHIPPING 21. All reach the 23
configured pools with no default fallback, selecting `qwen3:8b`. The local trace
is `/workspace/ultron-test-results/agent-role-routing-audit.json`. 152 logical slots
and queue concurrency 2 describe routing/capacity policy, not running real models.

| Contract layer | Implementation bridge | Evidence and acceptance boundary |
| --- | --- | --- |
| Role and stage intent | `AGENT_PROMPTS`, mission/pack brief, stage instructions and swarm specialty feed `_build_prompt`; role-filtered snapshot and prior step summaries provide context | Source traced across all five roles; full per-stage semantic review remains pending. Prior summaries are cross-role records, not proof of current physical inspection. ENG-023 demonstrates bounded snapshot starvation |
| Model identity | `SwarmRegistry.select` supplies intended worker model; Ollama honors context.model; OpenAI uses its configured model; StarNet resolves configured role targets | Actual provider metadata is stored separately from intended worker_model. Static routing passes; real model capability, availability and quality remain untested |
| Role and host file authority | CapabilityRegistry checks lexical role prefixes; WorkspaceManager uses shared physical-path validation before reads/writes/host metadata, root creation and listing | 18 actual-filesystem acceptance cases preserve host targets and all five normal roles. Symlinks/reparse points, hardlinks and special files are refused. Trusted configured bases are pinned once; native Windows/junction execution remains separate |
| QA/approval to physical packaging | ArtifactStore stages a fixed source inventory and hashes; verifies staged output/quality/lineage against the Commander snapshot; publishes a temporary ZIP only after checks | 18 artifact cases include actual postapproval alias refusal, source-copy drift, normal ZIP/integrity hashes, destination refusal and failed publication preservation. Nested files named integrity_manifest.json remain covered by the host integrity manifest |
| Failure observability | Host failure state remains durable when a manifest path is unsafe/unwritable | A real engine provider-error fixture injects a manifest symlink/hardlink: external bytes unchanged, mission/step FAILED, agent/latches cleared and artifact_manifest_error saved |
| Cancellation, timeout and token truth | Runner/StarNet provider loops and result accounting | ENG-024/025 stage cancellation, deadlines and observed usage are verified; ENG-027 covers approved batches and ENG-026 covers known-run read-only recovery. Their evidence uses isolated fixtures; no live outcome is asserted |

The workspace baseline report is
`/workspace/ultron-test-results/agent-permission-baseline.json`: old source permits
ORACLE symlink/hardlink writes to host-only metadata, alias reads, root creation
through a linked mission, and silent omission of symlinks from the file inventory.
Five selected regressions fail on prior workspace source with no errors. The
artifact baseline `/workspace/ultron-test-results/artifact-symlink-baseline.json`
uses a real local engine through QA/approval and demonstrates unapproved linked
bytes entering the old verified ZIP.

ENG-022 now rejects these paths before use or publication. Staging copies only
the validated inventory, refuses copied links, compares all staged source hashes
and separately binds outputs/quality/lineage to approval. Publication keeps the
previous ZIP until replacement succeeds and retains the previous bundle outside
automatic staging cleanup until success/recovery. Ordinary-exception rollback is
tested; a crash-atomic transaction across bundle directory and ZIP is not claimed.
These guards are not an OS sandbox against arbitrary concurrent filesystem edits.

The next highest-impact handoff defect is **ENG-023**: an actual engine probe
adds 24 lexical input files, confirms the unique output sentinel is absent from
the entire WATCHDOG prompt, then observes declared inspection coverage still
produce semantic/host PASS and AWAITING_APPROVAL. Script and evidence:
`/workspace/ultron-test-results/watchdog-context-baseline.py` and `.json`.
Subsequent verified gaps are ENG-024 (cancellation and active-stream deadline) and
ENG-025 (observed token usage lost on failed generation). Local evidence paths are
`agent-cancellation-baseline.json` and `starnet-deadline-baseline.py`/`.json` under
`/workspace/ultron-test-results`. Historical business lanes remain inactive.


## Physical boundary saved milestone

[PR #50](https://github.com/rileyman211/AI-Agent-Farm/pull/50) merged as `b7a8cf3174a22b361b9614460fb07d22a05c5b2e`. Its tree exactly matches reviewed/tested head `bfec5cc0ef11c31987f551efe957c33f369a909b`. All 877 broad tests,81 focused checks (36 new filesystem/artifact acceptance cases) and the bounded simulation smoke pass. No Actions workflow was dispatched. The next local branch is `codex/ultron-watchdog-context-20261022` for ENG-023 physical-output visibility and verified QA coverage. ENG-024 cancellation/deadlines and ENG-025 failed usage accounting remain separately reproduced next steps. Postmerge bookkeeping stays local until the next meaningful code backup.


## WATCHDOG request-context and continuation acceptance

ENG-023 independently distinguishes three facts: a file exists, the host supplied
its complete current text, and WATCHDOG claims a semantic review. Only the latter
is a model attestation. The host now verifies the request-delivery and freshness
facts before accepting that claim. It does not certify model comprehension,
provider-internal context retention, or live-model quality.

| Requirement and acceptance | Implementation bridge | Verified evidence |
| --- | --- | --- |
| Stage inputs must not be displaced by lexical input files | `ReviewContext` requires read_workspace, prioritizes explicit stage text paths and output/intelligence/plans for final/research/scope QA | Actual-engine 24+input starvation case now supplies the unique output sentinel; denied read capability produces no model call |
| Incomplete/unseen/changed text cannot support PASS | Same-byte workspace metadata records kind, SHA, size and full text length; host receipt records supplied extent; last guard checks all current text outputs, explicit stage sources and claimed paths | Missing/nonexistent claims, every-output coverage, truncation, same-size edits, invalid UTF-8/NUL Markdown, and model-supplied fake receipts are exercised |
| Binary metadata must stay separate from semantic text | Binary metadata paths are acknowledged separately; malformed text is unreadable_text and remains required | Valid image+reviewed text can pass the deterministic gate; binary-only claims and corrupted text cannot substitute for text review |
| Permitted tool reads must actually reach the model | fs.read compaction includes bounded content; WATCHDOG followups retain the latest eight results and credit only content present in that semantic request | Real fixture-only ELEVATED broker reads resolve an omitted 25th output; three-generation/two-read test retains both sentinels in the final prompt; denied/truncated reads add no full-review credit |
| Phase/empty-result and repair paths cannot bypass context proof | Guard runs after existing QA/phase overrides; WATCHDOG required-report and role-scope corrections retain full latest semantic context | Early research/scope stages review existing dependencies without demanding future output; passive wrong-phase override cannot conceal truncated research; >16k required-report correction preserves the actual output sentinel and exact request hash |
| Saved evidence must identify the attempt and persist the final decision | Step review_context and meta/review_context_STAGE_ATTEMPT.json retain path/hash/extent, semantic request hash and verified text/binary sets; final quality report and lineage rewritten after guard | Raw inspected_paths remain distinct; final disk/state decision and lineage point to host evidence; syntax-only JSON repair remains recover-only, not a new semantic attestation |
| Approval, shipping and external execution need current review proof | Saved host artifact must equal the QA step receipt; required/claimed hashes are rechecked before continuation; missing/legacy proof pauses at QA and invalidates approval/action approval | Old AWAITING_APPROVAL and alreadyAPPROVED fixtures cannot bypass rerun; changed reviewed plan/input/output blocks before provider/network execution; valid proof survives real StateStore reconstruction through approved ZIP creation |

The context snapshot is bounded to 24 files, 12000 characters each and 120000
text characters in total. A followup may include eight bounded host results.
Omitted, truncated or unreadable required text fails closed; oversized work must
be split/shortened or read through an already permitted path. No grant is added
and no paid inference or live Windows/model action ran in these tests. Request
inclusion is not a guarantee that a provider with a smaller context window retains
all input; provider-specific capacity remains agent/model acceptance work.

The baseline is `/workspace/ultron-test-results/watchdog-context-baseline.json`;
its recorded source SHA values were verified against `b7a8cf3`. The focused and
broad logs are `watchdog-context-focused.log` and `watchdog-context-suite.log` in
that same local report directory. An initial full run exposed one restored early
approval-guard ordering regression and one expectation for the intentionally
stronger fresh-QA tamper policy; both are resolved in the final passing run.
The existing engine/connector tamper cases now require QA before reapproval.

All **26 new acceptance cases**, **106 focused checks** and **903 broad tests**
pass. The simulation HTTP/queue/supervisor/five-role handoff also passes, with
process reaping and temporary-state removal. ENG-024 cancellation/active-stream
deadlines and ENG-025 failed-result usage accounting remain the next concrete
repairs. Historical completed outcomes and paused business lanes are preserved.


## Latest saved milestone

[PR #51](https://github.com/rileyman211/AI-Agent-Farm/pull/51) merged as `af0460c27e2872d48a68b50d95bdca40568c911e`. Its tree exactly matches reviewed/tested head `110d334e9e609328feede1e29f58709868f64154`. All 903 broad tests, 106 focused checks (26 new QA-context acceptance cases) and the bounded simulation smoke pass. No Actions workflow was dispatched. The next local branch is `codex/ultron-cancellation-deadlines-20261022` for ENG-024 cancellation/deadline enforcement; ENG-025 failed-result usage remains next. CLI fetch credentials stopped working after merge; authenticated GitHub Git-data access verified current main and restored the exact signed commit by matching its object SHA and tested tree. Local continuation is synchronized; future backups can use connected tools without asking the user for routine GitHub setup. Postmerge bookkeeping stays local until the next meaningful code backup.


## Cancellation, deadline, usage and retry acceptance

The previous-source report is
`/workspace/ultron-test-results/cancellation-deadlines-baseline.json`, pinned to
`af0460c27e2872d48a68b50d95bdca40568c911e`. Actual-engine fixtures reproduce
20 failing acceptance methods across the initial 22 cases. The original mocked
SSE probe again returns success at 50 seconds under a 30-second limit with no
stop request. Three of four real-SQLite queue cases fail against the previous
queue source, and an actual manual-stage reconstruction retains a RUNNING step
and its latch. The initial queue reproduction copy lacked its tools package;
restoring that fixture dependency yielded the three product failures, with no
import errors. These are isolated fixtures, not production/model outcomes.

| Requirement and acceptance | Implementation bridge | Verified evidence |
| --- | --- | --- |
| An accepted stop must prevent pending stage actions and late success | Provider result checks precede parsing/repairs; individual host-tool admissions check cancellation; local file/QA/approval/outbox commit holds the state lock against cancel | Actual cancellation during normal generation, syntax/scope/required-file repair, before commit, QA and SHIPPING; a real blocked provider thread returns after cancellation without writes |
| Preserve completed effects and truthful local terminal state | In-flight host tools may return; receipts persist before a stop check. Cancellation marks the running step CANCELLED, clears agent/latches/next stage and increments metrics once | One of two fixture tools completes and is audited; no second tool/followup runs. Prior completed write remains. Idle/repeated cancellation, manifest refusal and real state reconstruction stay terminal without failed/completed inflation |
| A deadline must apply to active streams and returned results | Monotonic deadline includes run creation; every SSE line/terminal/status boundary checks it; reconnect/status timeouts use remaining time; sync late/nonterminal results are rejected | Heartbeats, repeated events, malformed/non-object/DONE/empty lines, deadline-equal completion, slow creation/status and cancellation/terminal races are exercised; matching request run IDs are required |
| A stop request must not masquerade as remote terminal proof | One stop intent precedes the stop POST; response/uncertainty is separate from native terminal events | Lost stop response produces one attempt and an unresolved run. Stop response alone never permits queue replay. Failed durable request admission makes no remote request |
| Unknown remote work must not be retried after timeout or restart | Request intent precedes POST; request/run identity and terminal facts survive in mission.provider_runs; shared pending checks gate queue, STEP, RESUME and auto startup | Actual SQLite tick and queue reconstruction preserve failed-job/mission binding with zero new dispatches for unknown creation, unconfirmed stop and legacy known runs. A verified terminal preserves existing bounded transient recovery |
| Every observed result must count even when rejected | One host accounting path saves each result before parsing and effects; typed provider rejections carry observed usage; known native retry usage is accumulated | 120 observed tokens under limit100 are recorded as120 before failure. Malformed/scope/required-file/cancelled paths retain usage; exact limits prevent another call; rejected sync/native retry usage remains visible; unknown usage is not estimated |
| A crash after accounting must preserve usage and require recovery | Manual PAUSED in-flight stages join RUNNING/QUEUED restart recovery; pending request ledger remains a separate fence | Crash after usage save, followed by actual StateStore/engine reconstruction, marks the step INTERRUPTED, clears its latch and retains counters. A durable cancellation finalizes without replay |
| Late approved external receipts must not resurrect a cancelled mission | Receipt projection precedes cancellation-aware completion guard | A fixture-only approved broker call returns SUCCEEDED after cancellation; that receipt persists, with no outbox or COMPLETE claim. This does not yet stop remaining actions inside an already-approved multi-action connector batch (ENG-026) |

The local final logs are `cancellation-deadlines-focused.log` and
`cancellation-deadlines-suite-final.log`. Frozen execution-source SHA values are
in `cancellation-deadlines-tested-source.json`; preservation and smoke reports
use the same prefix. All **953 broad**, **157 focused** and **50 new acceptance**
checks pass. No live provider, installed Windows runtime, external business
operation or GitHub workflow was invoked.

Cancellation is cooperative: already admitted I/O may finish, and local artifact
commit is serialized against accepting a stop. Deadline checks reject late
responses after an I/O read returns; they do not prove the remote process stopped.
A stop POST is bounded separately. The request ledger fences uncertain outcomes;
it does not supply a remote status lookup or invent a terminal receipt. Adding
verified status reconciliation, unknown-request identity recovery and cancellation
between already-approved connector actions is ENG-026. Provider input capacity,
full semantic lane acceptance and installed/live-model verification remain open.


## Cancellation and usage saved milestone

[PR #53](https://github.com/rileyman211/AI-Agent-Farm/pull/53) merged as `71c5d15324248753129be2a1af95ee62ecd73d79`. Its tree exactly matches reviewed/tested head `a758a3b0b71d23baa4497136494a0499ba5ecbe9`. All 953 broad tests, 157 focused checks (50 new acceptance cases) and the bounded simulation smoke pass. No Actions workflow was dispatched. Authenticated Git-data tools backed up the exact staged tree without CLI credentials; the official head and signed merged commit objects were reconstructed only after their SHA values matched. The next local branch is `codex/ultron-provider-reconciliation-20261022` for ENG-026 verified remote-status/identity reconciliation and approved connector-batch cancellation. Postmerge bookkeeping stays local until the next meaningful code backup.


## Approved connector batch cancellation and recovery acceptance

The old batch executed every approved action before returning any receipts to
the engine. Cancellation during the first delivery still admitted the remaining
actions, and a later exception discarded the mission projection of earlier
successes. Concurrent approval/control and restart also lacked a durable batch
owner. The new acceptance suite reproduces nine failures against exact prior
source `71c5d15324248753129be2a1af95ee62ecd73d79`; the normal positive batch passes
on both revisions. The local report is
`/workspace/ultron-test-results/external-batch-baseline.json`.

| Requirement and acceptance | Implementation bridge | Verified evidence |
| --- | --- | --- |
| Accepted cancellation stops further actions while preserving admitted effects | Broker checks cancellation before each admission and saves its result through a required receipt sink before admitting another action | Real loopback first delivery succeeds; cancellation prevents second/third posts, saves the true SUCCEEDED receipt and completes local cancellation without a ZIP or COMPLETE metric. A stop before dispatch produces zero posts |
| Every observed receipt survives a later error and uncertainty stops the batch | Engine saves each approved action identity and metrics to StateStore before writing its receipt artifact; broker stops on failed/uncertain results or sink errors | Later broker exception, second-action UNCERTAIN and receipt-artifact failure retain prior receipts and admit no following delivery. Wrong action identity is rejected while the broker ledger preserves its actual success |
| One approved batch owns execution across concurrent controls | Durable attempt ID/RUNNING record is saved before dispatch; duplicate approval, pause, resume, rejection, STEP, auto startup and completion honor that owner | A real blocked/joined thread permits only one approval. Stop remains pending until the admitted action returns and its receipt is saved. No extra worker, outbox or duplicate action runs |
| Restart does not replay an interrupted external batch | Startup turns persisted RUNNING ownership into UNCERTAIN/ACTION_REVIEW with recovery required, preserving per-action receipts | Actual StateStore/WorkflowEngine reconstruction after simulated process loss retains the first success, refuses approval replay and produces no further post |
| Successful delivery and local packaging remain separate facts | Known receipts/metrics are counted once; local shipping still requires current QA and artifact/action approvals | Three real fixture posts produce three receipts and one completed local package. Packaging failure after all deliveries retains known successes in ACTION_REVIEW without inflating completion |

All **10 new acceptance cases**, **99 focused checks** and **963 broad tests**
pass. The logs and frozen-source/preservation/smoke JSON files use the local
`/workspace/ultron-test-results/external-batch-` prefix. Simulation smoke covers
all five roles, one QA revision, approval and physical local shipping; its
process was reaped and temporary state removed. No live provider, business
operation, Windows installation update or GitHub workflow was invoked.

Cancellation is cooperative and does not reverse an action already admitted.
Unknown batch effects require receipt/ledger review; no automatic reconciliation
or replay is invented. Legacy executions without the new ownership record are
not automatically adopted. ENG-026 read-only remote provider status/identity
reconciliation remains next, followed by provider input capacity, full semantic
lane acceptance, legacy updater migration and installed/live-provider acceptance.


## Approved connector batch saved milestone

[PR #54](https://github.com/rileyman211/AI-Agent-Farm/pull/54) merged as `aa11095a10b70e17be478d3333eeced9c85f5676`. Its tree exactly matches reviewed/tested head `d42e6bd0288e886a2487836f1928a06637e7ee1b`. All 963 broad tests, 99 focused checks (10 new acceptance cases) and the bounded simulation smoke pass. No Actions workflow was dispatched. The exact remote tree and official signed merged commit were verified and restored locally without CLI credentials. The next local branch is `codex/ultron-provider-status-recovery-20261022` for ENG-026 read-only remote provider-status/identity reconciliation. Routine postmerge branch/checkpoint bookkeeping stays local until the next meaningful code backup.


## Known native provider status reconciliation acceptance

The previous revision had a durable unresolved-request fence but no provider,
engine or runtime reconciliation bridge. The new suite fails all original
28 acceptance methods against exact preceding source
`aa11095a10b70e17be478d3333eeced9c85f5676` (45 assertion failures, zero errors).
The local report is `provider-reconciliation-baseline.json` in
`/workspace/ultron-test-results/`. A separate observed failure showed eight
unknown creations permanently hiding a later known run from a bounded batch;
the 29th test verifies saved fair rotation.

| Requirement, dependency and acceptance | Implementation bridge | Evidence and current limits |
| --- | --- | --- |
| A known remote run may be checked only under its original access scope | StarNet saves an opaque endpoint/credential SHA-256 binding, request/session, transport and target model before creation POST; read adapter uses existing authenticated GET by saved run ID | Actual fixture creation observes the binding on disk before POST. Changed/missing scope, sync IDs, unknown creation and legacy missing identity produce zero status requests. This does not verify a human account or key-rotation equivalence |
| Only a matching recognized lifecycle observation can resolve uncertainty | Exact run ID; recognized status; reject conflicting status and any echoed session/model mismatch; refuse redirects, failed/oversized reads and stale request/provider changes | Real loopback GET cases preserve all original pending/stop facts on refusal. A foreign terminal event cannot replace a known run even when it names the same request |
| Status recovery must not accept model output or replay work | Engine projects lifecycle proof only, saves a separate manual recovery hold and leaves mission status, tokens, approvals and output untouched; SQLite queue honors hold | Returned write/usage payload is ignored. Real queue tick and reconstruction retain the failed job/mission binding and create zero new missions. Cancellation during a bounded/joined check stays CANCELLED; manual STEP/RESUME remains a separate choice under existing gates |
| Recovery evidence must survive restart and persistence failure | StateStore receipt/proof saved atomically; memory projection restored when save fails; one active status check per mission; active work refused | Actual engine/state reconstruction retains proof and recovery hold. Failed save leaves both memory and disk pending; a subsequent read is safe because it performs no remote mutation |
| The bridge must be reachable and bounded | `POST /api/missions/{id}/provider-reconcile`; up to eight pending records with saved rotation; three-second I/O timeout, deadline checks between chunks, one-MiB limit | Actual runtime HTTP smoke reaches the route and still completes all five simulated roles, QA revision, approval and verified local ZIP. No automatic polling is added; no model/stop/requeue call occurs in the acceptance checks |

All **29 new cases**, **141 focused checks** and **992 broad tests** pass.
The final local logs/reports use the `provider-reconciliation-` prefix; the
earlier 991-test run and the pre-repair fairness failure are retained locally.
The first focused integration attempt exposed a test fixture constructed with
`__new__` that had never supplied a key because it mocked authentication; adding
a fixture-only no-network key restored its deadline tests. No production identity
requirement was weakened. Source hashes, dashboard and checkpoint bytes were
preserved during final tests; test processes were collected and reaped.

ENG-026 remains partial for unknown creation, legacy/changed access scope and
external account identity. Those cases require a provider-supported identity
lookup and verified migration/acceptance evidence. There is no caller-provided
run adoption, force-clear, invented terminal receipt or live-model claim. See
[the recovery contract](PROVIDER_RUN_RECOVERY.md) for exact behavior. ENG-028
provider input/context capacity is the next independent engineering acceptance.


## Provider reconciliation saved milestone

[PR #55](https://github.com/rileyman211/AI-Agent-Farm/pull/55) merged as `37e7d2671dc8115498d4dd065eda7c933d699063`. Its tree exactly matches reviewed/tested head `840e72c404f2cb99f45b33c2c06c20ad159dae6e`. All 992 broad tests, 141 focused checks (29 new acceptance methods) and the bounded five-role simulation smoke pass, including the actual read-only reconciliation HTTP route. No Actions workflow was dispatched. The official signed merged commit was restored locally only after its SHA and exact tested tree matched. The next local branch is `codex/ultron-provider-context-capacity-20261022` for ENG-028 provider input/context capacity. ENG-026 unknown creation/legacy/changed access-scope/account identity acceptance remains explicitly fenced. Routine postmerge bookkeeping stays local until the next meaningful code backup.


## Windows terminal acceptance preparation

The user is ready for computer acceptance and requested terminal execution
instead of Desktop Commander because of its usage budget. One device-status
read reported the known Windows device offline; no further Desktop Commander
polling is needed. The local terminal package is a source-verified disposable
copy, with read-only installed-source/state observations and local logs. It
does not update, restart or approve work on the installed runtime.

Exact prior cleanup source, exercised with a fixture Windows unsupported-SIGINT
process, raises ValueError before kill or wait. The repaired harness terminates
its own Windows child, falls back to kill when an interrupt is unavailable,
and waits after a timeout. Three new safety cases protect those paths; all six
smoke safety tests and all fourteen cleanup/revenue checks pass.

An actual packaged loopback-only run exposed a pre-existing test race: terminal
mission status appeared before the worker's last state save, while test teardown
removed its directory. The fixture now cancels and joins only its own workers
before deleting its temporary files. The final packaged run passes **995 tests
in 73.205 seconds**; its five-role HTTP/queue/supervisor/approval/local-ZIP smoke
passes in **3.400 seconds**, with process reaping and temporary runtime cleanup.
The fixture installation remains byte-preserved. Reports use the local
`/workspace/ultron-test-results/windows-terminal-` prefix.

ENG-007 installed-version/native Windows acceptance remains pending the local
terminal report. No Windows execution, paid model, model download, production
update, live restart or Actions dispatch is claimed. ENG-028 context capacity
remains the next source-engineering item after this user-prioritized acceptance.


## Windows test cleanup saved milestone

[PR #56](https://github.com/rileyman211/AI-Agent-Farm/pull/56) merged as `f1d3532b89fe57dafaba8555358655bcd5238640`; its tree exactly matches tested/reviewed head `50f2f8b9853303f6e193802db3f1a94deec53240`. The packaged cloud run passes995 tests and the five-role simulation with cleanup. Native Windows acceptance remains for the user-run terminal package. The next local branch is `codex/ultron-terminal-acceptance-followup-20261023`; user terminal preference and ENG-028 continuation remain checkpointed. No Actions workflow was dispatched. Postmerge metadata stays local until the next meaningful code milestone.

The terminal package `/workspace/ULTRON_PC_TEST_20261023.zip` is ready and verified against all560 source blobs of merged `f1d3532b89fe57dafaba8555358655bcd5238640`. Its SHA-256 and source archive identity are saved in the local checkpoint. Native results await the user's PowerShell summary. Independent ENG-028 cloud engineering can continue while that report is pending; do not consume Desktop Commander calls.


Windows terminal delivery correction: the user reported that the assumed
Downloads archive did not exist, so neither extraction nor native tests ran.
The original cloud-path link did not establish delivery to the PC. The unchanged
verified ZIP remains available locally; the next user steps must download it,
select its actual location and verify its SHA-256 before execution. The repository
is private, so an anonymous GitHub archive URL is not a usable replacement.
No Desktop Commander call, production change or new Windows result occurred.


## Evidence-backed agent review and prompt/handoff repair

The user requested a deeper performance review and free terminal alternatives.
The [role-by-role review](AGENT_REVIEW_2026_10_23.md) distinguishes observed source
failures from unmeasured live output quality. All five roles,23 pools and23
workflows were inspected; the two repaired demand workflows add FORGE handoffs
for123 current stage-role pairs. The152 slots remain logical, not continuously
running agents. Existing995-test evidence included deliberate refusals and fake
factory engines, so it never established live agent productivity.

Exact prior demand configurations fail both actual engine rank stages on
VECTOR's prohibited output write. The repaired paths preserve plans-only writes,
existing queue filenames and local-only QA completion. The host rejects changed,
missing, malformed, non-object and nonfinite ranking copies. ORACLE/VECTOR can
read required upstream mission files without gaining output writes or host-meta
access. Revenue production now requests its required v1 draft; dangling revision
references resolve to current source. SHIPPING network denials are host-enforced
and audited before broker execution. Role prompts require evidence, scoped
physical handoffs, precise revision findings, truthful receipts and missing-input
blockers. Memory wording no longer implies internal completion had human approval.

Ollama now rejects explicit incomplete/non-stop and empty completions before
effects or QA acceptance, while retaining observed usage. Real-engine fixtures
show previous length-limited QA acceptance and lost48 tokens for an empty
response. Legacy endpoints omitting completion fields remain compatible.

Final validation:21 new acceptance methods PASS in0.911s;1,016 broad tests PASS
in75.735s from an isolated564-file source copy. The bounded simulation-only
HTTP/queue/supervisor/five-role/revision/approval/local-ZIP smoke PASS in3.278s.
Owned processes were reaped, runtime temporary state removed, and fixture
installation bytes preserved. All11 changed source/test hashes match that copy.
An independent reviewer found no merge blocker and reran the21 new tests.
No Actions workflow, paid inference, Desktop Commander or installed update was
used. One earlier focused command named an absent test module; final focused
and discovered broad checks pass. Routine evidence remains under the local
`/workspace/ultron-test-results/agent-review-` prefix.

ENG-028 input capacity and ENG-032 project-policy delivery remain verified gaps;
Windows/native version and real output-quality acceptance remain open. The
existing Windows ZIP is still pinned to the prior f1d3532/995-test source. The
free-tool comparison cites official documentation: PowerShell now, OpenSSH for
a configured terminal bridge, or local MCP with a compatible local client.
Free software alone does not connect this chat to the PC.


## Agent review saved milestone

[PR #57](https://github.com/rileyman211/AI-Agent-Farm/pull/57) merged as
`1baffcbf2090a9326a3d514c8a1f7ffee77f4bce`. Its tree exactly matches reviewed
head `35044cadde1293a09ef303e9a8fc56a8b142ba63` and all11 frozen changed
source/test hashes from the passing1,016-test copy. Normal merge gates were
inspected at the exact head/base; no Actions checks were dispatched. The official
signed main commit was restored only after byte-exact SHA verification. The next
local branch is `codex/ultron-policy-context-20261023` for ENG-032 policy input
delivery, followed by ENG-028 provider context admission. Native/live quality
acceptance remains open, and the old Windows ZIP does not contain this patch.
Routine postmerge bookkeeping stays local until a meaningful code milestone.


## Policy delivery, admission and terminal milestone

ENG-032 now delivers14 bounded allowlisted project policies/docs as immutable
mission inputs for21 explicitly bound stages. The full workflow contract, source
and staged hashes are pinned; complete policy blocks accompany model/repair
requests and final QA. Changed source/staged/manifest/workflow blocks admission,
returned effects, approval and shipping while retaining observed usage. Model
inspection claims remain separate. Independent review reproduced an early import
that could certify stale loaded policy code; lazy import plus a fresh-process
regression fixes that before startup workers. The absent old-runner policy
delivery and mid-generation drift cases are retained as local evidence.

ENG-028 direct Ollama admission counts exact UTF8bytes as a conservative budget,
keeps8192context/4096requestedoutput defaults, and reserves at least1024output plus
256template units. Effective output is explicitly capped downward onlywhenneeded.
No input is dropped and no context is enlarged. Ordinary core-role prompts admit;
all 21 policy-heavy stages still require10787–49751bytes vs6912defaultallowance.
They refuse with actionable diagnostics until native calibrated capacity or
tested decomposition is available. Receipts/refusal facts survive StateStore
restart without inventing usage for blocked requests. This is not exact
tokenization, provider retention, model quality or universal provider acceptance.

ENG-033 replaces the missing-Downloads-ZIP route with a source-only exact-commit
Git checkout, archive/blob verification and isolated guarded test environment.
Installed observations are read-only and every source-owned config is hashed.
Taskkill failure cannot skip direct-child reaping; failed preservation or owned
children prevents PASS. The report exports aggregate role/provider cohorts, QA
revisions, recorded usage/timing and blocker categories without prompts, IDs,
outputs, contacts or error bodies. The guide is
[Policy context and terminal acceptance](POLICY_CONTEXT_AND_TERMINAL_ACCEPTANCE.md).

Final focused validation:71 tests PASS2.192s, including62 new methods. Actual
pinned575-file candidate `ab5b685e4764a96279b21003f97df3f34ba81dc4` passes1078 broad
tests75.804s and the bounded five-role HTTP/queue/supervisor smoke3.260s. Owned
processes were reaped, temporary runtime state removed and fixture installation
preserved. No Actions dispatch, paid inference, live restart or Windows deployment
was used. Routine logs remain local under `/workspace/ultron-test-results/`.

A due daily context scan persisted its attempt before reads and completed
2026-10-24T01:29:50Z; all five bounded ULTRON sources succeeded with zero relevant
results. The latest user asks to stop other hourly prompts to conserve usage.
Private automation inventory found13 tasks: all8 hourly tasks already paused,
including engineering; only2 daily PriceMarketing tasks enabled. No automation
needed changing or was resumed. Windows Task Scheduler was not inspected.
OpenSSH last visible install attempt failed for lack of elevation; installation,
authentication and a reachable PC connection remain unverified. Local acceptance
does not require SSH connectivity.


## Policy/context and terminal saved milestone

[PR #58](https://github.com/rileyman211/AI-Agent-Farm/pull/58) merged as
`2f1c0726a92540c0a8386d3297645feea06b6ada`; its tree exactly matches reviewed
head `26ce443aaf50b43a9c8cc556b266422392f2b20c`. All17 frozen source/test/guide
files match the pinned1078-test candidate; only checkpoint/audit metadata differs.
The official signed main object was restored after exact SHA verification. No
Actions workflow was dispatched. The next local branch is
`codex/ultron-native-context-calibration-20261024`. Native capacity/decomposition,
installed Windows acceptance and real usefulness remain open. All8 visible hourly
ChatGPT tasks stay paused; no scheduler was resumed. Routine postmerge metadata
stays local until another meaningful code milestone.


## Completion cadence and readiness eligibility milestone

The user selected **1 hour** for the current task. The existing task
`6ad862f40d048191bf3280897ddb1250` is now **ULTRON Completion Operator**, enabled
with its existing thread and an hourly recurrence. Eight other visible hourly
tasks are paused; Build AI Solutions Business was the one newly paused task.
Daily tasks were preserved. The exact active prompt is
[ULTRON_COMPLETION_OPERATOR_PROMPT.md](ULTRON_COMPLETION_OPERATOR_PROMPT.md), SHA256
`ae804d5428468a41d8bb3faab35e3850ee46241cb3e60652d8a7789c744211c1`.

[AGENTS.md](../AGENTS.md) now limits engineering to one critical-path item per run,
scoped checkpoint/ledger reads, at most two active chat agents including the lead,
and no nested delegation. A 20–30-minute work target is an instruction, not a
platform-enforced duration or billing cap. Repeated unchanged blockers are recorded
after two unsuccessful approaches; separate role/hourly loops are not created.
All five mission prompts now emphasize usable physical customer outputs, concrete
QA corrections, and separate package/publication/payment/delivery evidence.

ENG-034 reproduces false readiness on prior main `2f1c072`: a healthy fake provider
and fresh host-web receipt let the old doctor arm a fixture scout schedule even
though its required role/stage/policy context floor exceeded the unchanged local
allowance. The new doctor reads loaded execution metadata and full required policy
text, checks a necessary lower bound before arming and fails closed on invalid
limits or missing/unsafe metadata. Reports contain IDs and byte counts, not private
policy bodies. No mission is written, model called, context enlarged or schedule
created by the preflight. Passing this floor does not certify future dynamic input
fit, provider retention or useful real-model output.

Final source candidate `23ea54de4833b869ab3855b91ba7a2eaab69ad0f` has seven frozen
source/test/instruction files. **57 focused tests pass in 2.205 seconds**. Its actual
578-file pinned-source runner passes **1,084 broad tests in 78.001 seconds**, then
the bounded five-role HTTP/queue/supervisor smoke in **3.758 seconds**. The smoke
exercised QA revision, approval and local shipping with isolated state; owned
processes were reaped, temporary state removed and installed fixture source/config
preserved. Logs remain local under `/workspace/ultron-test-results/`.

The next acceptance gate is native capacity calibration or tested policy
decomposition, then one representative real-model mission and useful buyer files
for one existing offer. No background context source was re-read before its daily
budget, Actions dispatched, paid inference used, live runtime restarted, Windows
installation updated, publication made or sale observed. Earlier all-hourly-paused
records above describe their historical snapshot and are superseded by this user's
latest explicit one-hour choice. OpenSSH was seen installing after elevation, but
no completed service or connection result establishes native access.


## Completion-focus saved milestone

[PR #59](https://github.com/rileyman211/AI-Agent-Farm/pull/59) merged as
`c8cca153cc69c3d2d3cb40306ab6b1d6b3fb8538`; its tree equals the reviewed exact head
`0bfc0d7adb3a48d1c252ac41283c1f6f15126207`. All seven frozen source/test/instruction files
match the 1,084-test pinned candidate; only checkpoint/audit metadata differs.
Normal merge rules and current exact PR revisions were checked; no hosted check
was dispatched. The official signed main object was restored only after exact
SHA/tree/parent verification. Next continuation branch:
`codex/ultron-native-product-acceptance-20261024`, based on this verified main.
One hourly current task is enabled and eight other hourly tasks are paused. Native
capacity/decomposition, real-model usefulness and the approved path to a first
observed sale remain open. Postmerge bookkeeping stays local until the next
meaningful tested source milestone.


## Runtime recipe-context admission milestone

ENG-035 reproduces a gap hidden by ordinary test fixtures: `runtime.py` supplies
`ActionRecipeRegistry`, while `EngineTests` normally leaves it unset. The old
common prompt injected every recipe, including four disabled entries, into all
five roles even though only SHIPPING can compile proposals. Against exact prior
main `c8cca153cc69c3d2d3cb40306ab6b1d6b3fb8538`, the five new methods produce three
failures and four errors. The minimal direct-Ollama core prompts were
7,336/6,736/7,047/7,420/7,145 UTF-8 bytes for ORACLE/VECTOR/FORGE/WATCHDOG/SHIPPING;
four exceeded the unchanged 6,912-byte conservative allowance.

The repair supplies full enabled schemas only to SHIPPING. The same fixture now
uses 4,767/4,167/4,478/4,851/4,641 bytes, saving 2,504–2,569 bytes per call. An
actual engine step with the real catalog and real local admission policy now
reaches a physical nonempty intelligence file through a deterministic simulation
provider; no inference HTTP request is made. These are fixture measurements, not
proof that accumulated upstream/workspace text or real model outputs fit.
Required policy bytes/receipts, provider limits and role/approval/execution gates
are unchanged. Disabled/unknown mission recipe selections still fail before
mission creation; a non-SHIPPING proposal records a block and cannot compile, plan
or execute. SHIPPING retains complete enabled field constraints and selected ID.

One independent reviewer inspected the exact source and independently passed the
five new methods in 0.082 seconds. Final related checks: **67 tests pass in
14.467 seconds**. Frozen three-file source candidate
`91a9cb6aba2d88a6e6def1ffca64d0c854f088d6` passes **1,089 broad tests in 76.919
seconds** through the actual pinned-source runner. The bounded five-role HTTP
smoke passed with QA revision, approval and local shipping; owned children were
reaped, temporary state removed and installed fixture source/config preserved.
Logs and the sanitized size measurements stay local under
`/workspace/ultron-test-results/role-recipe-context-*`.

ENG-028 remains open for the 21 mandatory-policy-heavy stages and dynamic mission
context. Next is native read-only capacity evidence or tested decomposition for
one existing vertical, then independently useful real-model buyer files. No
background source was re-read, automation changed, paid inference used, Actions
dispatched, installed/live runtime changed, publication made or sale observed.


## Runtime recipe-context saved milestone

[PR #60](https://github.com/rileyman211/AI-Agent-Farm/pull/60) merged as
`a94a8da9e95b8cf2963ffdc56046630e95923f06`; its tree exactly matches reviewed head
`18740991c1a5692fe896474daac4a4056b5e9355`. All three frozen source/test/guide files
match the 1,089-test candidate; only checkpoint/audit metadata differs. Exact
head/base, current clean mergeability and checks were inspected. The normal
merge API enforced repository rules; no Actions workflow was dispatched. The
official signed main object was restored after exact SHA/tree/parent verification.
Next continuation branch: `codex/ultron-policy-capacity-vertical-20261024`, based
on this verified main. ENG-028 native calibration or tested policy decomposition
for one vertical remains next; this run made no automation or installed changes.
Postmerge bookkeeping stays local until the next meaningful source milestone.


## Explicit workflow reconciliation milestone

ENG-036 closes one concrete ENG-021 source-to-installation bridge. Exact preceding
main `a94a8da9e95b8cf2963ffdc56046630e95923f06` updates fixture application code but
leaves a changed reviewed workflow on its old bytes. Ordinary updates still
preserve all configuration; the new `--reconcile-workflows` option explicitly
permits only `config/workflows/*.json` under the existing stopped/idle maintenance
lock. Baseline and incoming defaults come from exact local Git blobs and verified
ancestry, not caller-supplied hashes. The incoming inventory and complete bytes
are bound to the target revision. Changed defaults require unchanged installed
old bytes; new definitions require an absent destination. Upstream-unchanged user
overrides are preserved without becoming source defaults. Stored workflow
baselines survive application-only updates. Unknown history, source drift, local
edits/deletions/collisions and upstream workflow removals refuse before writes.

Accepted workflows share the application transaction, backups and rollback. A
version-2 journal grants only the exact workflow paths; arbitrary config paths
remain forbidden. An initial independent review found an ancestor Windows
junction escape and the preserved older updater's incompatible recovery format.
The lead fixed ancestor reparse fencing and added a durable hash-checked recovery
bundle, then verified the final frozen source. A bounded subprocess recovers the
old application/workflow bytes using that bundle after incoming source deletion.
Corrupt recovery code or newer destination edits retain the startup marker.
`--recover-only` never downloads/applies another revision. The installed updater
protocol itself remains preserved; use the reviewed pinned checkout or retained
compatible recovery interpreter. No automatic bootstrap or live restart occurs.

Final focused checks: **74 tests pass in 3.122 seconds**, including22 new methods.
Pinned three-file candidate `b728772226e3a2d1bf4fbd9bd05d8c01c1fc7512` passes
**1,111 broad tests in 79.098 seconds** through the actual source-only runner;
the bounded five-role HTTP/queue/supervisor smoke also passes with process reaping,
temporary-state cleanup and installed fixture preservation. Initial independent
related checks passed54 tests; supporting final re-review was unavailable, so no
final independent approval is claimed. Logs remain local under
`/workspace/ultron-test-results/workflow-reconciliation-*`.

Native Windows/installed history/protocol/config compatibility, permissions and
other policy/activation config reconciliation remain open. ENG-028 also remains
open: final QA still requires complete pinned policies in one request, so merely
splitting a research stage cannot resolve its context floor. Native calibration
or tested multipart policy/QA coverage is needed for one existing vertical. No
background sources, automation schedules, live runtime, models, external business
actions, publication or payment were exercised by this milestone.


## Workflow reconciliation saved milestone

[PR #62](https://github.com/rileyman211/AI-Agent-Farm/pull/62) merged as
`d635958aa6ef78bbaab761edbca5b9b309693ca8`; its tree equals reviewed exact head
`0df8c30f7b61cc90e3f77c89f9e806d4b4426e62`. All three frozen source/test/guide files
match the 1,111-test candidate; only checkpoint/audit metadata differs. Current
head/base, clean mergeability and checks were inspected; normal merge rules were
enforced without Actions dispatch. The official signed main object was restored
after exact SHA/tree/parent verification. Next continuation branch:
`codex/ultron-vertical-context-acceptance-20261024`, based on this verified main.
No pending remote mutation or live installation change remains. Postmerge
bookkeeping stays local until the next meaningful tested source milestone.


## Advertised selected-model eligibility milestone

ENG-037 reproduces a missing ENG-028 guard on prior main
`d635958aa6ef78bbaab761edbca5b9b309693ca8`: declared context alone could admit a
65,536 allocation even when the selected model advertises8,192. Status also
accepted any installed size tag for an untagged name, although Ollama resolves
an omitted tag to `:latest`. Official upstream `/api/show` metadata documents
the architecture-specific context length and completion capability.

Unchanged byte admission still runs first and sends zero HTTP for invalid or
oversized input. Then a fresh exact-selected-model metadata request is bounded
by bytes, socket timeout and monotonic read deadline. Invalid/unknown/legacy
metadata, missing completion capability or declared context above the advertised
bound refuses before `/api/generate`. Per-role overrides use that exact model.
No positive tag cache can become stale across calls. Exact status tag resolution
also handles namespaced models and registry ports correctly. Templates, system
prompts, Modelfiles and license text are not exported; only numeric advertised
bounds and capability/check booleans are retained across actual stage refusal
and StateStore restart. No generation usage, writes or approval is invented.
A real readiness-doctor fixture proves an otherwise-fitting workflow floor
cannot mask model ineligibility and arm recurring work.

The supporting implementer supplied10initial loopback/engine methods; against
exact previous provider source they yield15failed assertions and1error. Lead
added2 deadline/readiness cases; **52 focused tests pass in0.730seconds**. Final
production review found no blocking issue and43related tests passed independently
in0.884seconds. Frozen eight-file candidate
`98f0989505f318a9bc0daf5846abfca10960e517` passes **1,123 broad tests in79.565
seconds** through the actual pinned-source runner. Its bounded five-role HTTP
smoke passes with owned processes reaped, temporary state removed and installed
fixture source/config preserved. Logs remain local under
`/workspace/ultron-test-results/model-capacity-*` and
`/workspace/ultron-test-results/ollama-model-capacity-*`.

This establishes server-advertised eligibility only. Native hardware capacity,
exact tokenizer/template overhead, actual retention and real output usefulness
remain unverified. All21 policy-heavy stage prompts still require reviewed native
capacity or tested multipart policy/QA coverage; nothing was truncated or grown.
No installed runtime, model, activation/schedule, background source, publication
or payment was changed or executed. All HTTP model calls were local fixtures.


## Advertised model eligibility saved milestone

[PR #63](https://github.com/rileyman211/AI-Agent-Farm/pull/63) merged as
`96bd27275194b84e66ac02208efc0071cbdf1236`; its tree equals reviewed exact head
`38d71b285864ca678aec8791650e1a2bc304e954`. All eight frozen source/test/guide files
match the 1,123-test candidate; only checkpoint/audit metadata differs. Current
head/base, clean mergeability and checks were inspected; normal merge rules were
enforced without Actions dispatch. The official signed main object was restored
after exact SHA/tree/parent verification. Next continuation branch:
`codex/ultron-native-model-acceptance-20261024`, based on verified current main.
No pending remote mutation, installed change, model download or live inference
remains. Postmerge bookkeeping stays local until another meaningful source
milestone. Native capacity and policy-heavy workflow acceptance remain open.

## Existing-offer catalog authority milestone

ENG-038 reproduces a concrete handoff defect on main `96bd27275194b84e66ac02208efc0071cbdf1236`: physical demand-ranking JSON could replace catalog identity, $100/$299 prices and configured channels with a fabricated service, $1/$2 and an unapproved channel. The queue still supplied the original hard limits, creating a contradictory offer brief.

Host catalog name, finite nonnegative numeric prices and bounded channels now supply the queued facts exclusively. Missing/malformed required facts skip that service; they never fall back to model guesses. A valid next catalog service can proceed. Zero prices and absent optional premium remain distinct. Public signals and optimization ideas retain their source URLs and explicit unverified/proposed labels; catalog facts are explicitly not live-listing or channel-approval verification. Existing scope and approval boundaries remain.

Seven new methods use actual ranking files, SQLite, compiled pack bytes and restart persistence. Exact old queue source fails 46 assertions/subtests with 0 errors. Final 51 focused tests pass in 1.218s; frozen candidate `3eab32cb4c84167eb06b6724186e38c600f392db` passes 1,130 broad tests in 81.206s. The pinned-source runner also passes bounded five-role HTTP simulation with child reaped, temporary state removed and installed fixture preserved. Logs remain local at `/workspace/ultron-test-results/service-offer-authority/`.

ENG-028 remains separate: all 21 policy-heavy stages exceed unchanged default input limits. Exploratory full-global/single-service policy sizing does not prove prompt admission or complete final-QA coverage; no policy was truncated, context grown or model downloaded. No real model, installed runtime, business lane, publication or payment was run. Native acceptance, useful real-model buyer output and approved offer distribution remain open.

## Catalog authority saved milestone

[PR #64](https://github.com/rileyman211/AI-Agent-Farm/pull/64) merged as `c5dc7316bc2eae3f5f9128ebd1dae01917f6e8bd`; exact tree `6003315dcd7fdf0393f57ae38e619718e2cb740e` equals reviewed head `a30f95289100b91226a3ba4297bfd2873559924b`. Both production/test files match the frozen 1,130-test candidate; only checkpoint/audit metadata differs. Exact current head/base and zero hosted checks were inspected; normal merge rules were enforced without dispatching Actions. New continuation `codex/ultron-existing-offer-acceptance-20261024` starts from verified current main. Pending remote calls are empty; postmerge bookkeeping remains local until the next source milestone.

## Mission creation context preflight milestone

ENG-039 reproduces a missing ENG-028 boundary on main `c5dc7316bc2eae3f5f9128ebd1dae01917f6e8bd`: readiness already knew the default policy-bearing workflow floor could not fit, but direct creation still allocated a PAUSED service-demand mission and physical workspace. A queued launch used the same unchecked creation path.

Direct Ollama creation now checks every required role/stage/policy floor before state, staging or worker creation. Final QA retains all pinned policies. Readiness uses the same pure floor builder, avoiding divergent coverage rules. Refusals expose numeric sizes and trusted workflow/stage bindings, never policy content. Invalid allocation and missing policies fail closed. The queue records FAILED with no mission ID; restart/idempotent enqueue cannot relaunch it. Existing simulation and other provider contracts are preserved.

Seven new methods use the actual engine and SQLite. Exact preceding create_mission fails 9 assertions/subtests with 0 errors; final 94 focused tests pass in 2.593s. Existing per-call tests still prove dynamic oversized/reconfigured requests reject with durable zero-usage facts; their creation fixtures now use an explicitly fitting floor. Frozen seven-file candidate `45d8ad87e15703bfd1d1b2dfc152a5b9f48cc3bd` passes 1137 broad tests in 83.874s through the actual source-only runner. Bounded five-role HTTP simulation passes with owned children reaped, temporary state removed and installed fixture preserved. Logs stay local under `/workspace/ultron-test-results/mission-context-preflight/`.

This closes early known-impossibility rejection, not model/context readiness. The floor excludes dynamic workspace/tool/brief overhead; passing it cannot certify a complete request or exact selected-model capacity. All 21 policy-heavy stage limits and native calibration or tested multipart policy/final-QA coverage remain open. No limits grew, policy bytes were removed, models were downloaded or live inference/business actions were executed.

## Mission preflight saved milestone

[PR #65](https://github.com/rileyman211/AI-Agent-Farm/pull/65) merged as `d7902e97256d1d18a07e21facb14022aa08d2b45`; exact tree `3cfc6247e474d0c4504a967cf1eebf711a405f0f` equals reviewed head `045ac5fd1cedc46fc070b59b32fbf1d80d8e3861`. All seven frozen source/test/guide files match the 1,137-test candidate; only checkpoint/audit metadata differs. Exact current head/base and zero hosted statuses/check runs were inspected; normal merge rules were enforced without Actions dispatch. Continuation `codex/ultron-policy-coverage-20261024` starts from verified current main. Pending remote calls are empty; postmerge bookkeeping stays local until the next meaningful source milestone.

## Required service-offer files milestone

ENG-040 reproduces an actual package-completeness hole on main `d7902e97256d1d18a07e21facb14022aa08d2b45`: a single physical `output/offer_sheet.md` and a synthetic reviewer PASS reached `AWAITING_APPROVAL`/`PENDING`, although the trusted FORGE instructions require seven files. Existing review coverage checked physical outputs that happened to exist; missing members had no enforceable host contract. This is a prerequisite to safely decomposing policy/QA coverage across requests.

The service workflow now declares all seven required text paths plus provenance in trusted WATCHDOG stage metadata. Registry validation rejects unsafe/noncanonical/duplicate/oversized declarations, wrong roles and nonboolean provenance before work. The contract reaches WATCHDOG in its actual prompt, prioritizes required files over unrelated inputs, and persists in host receipts. All declared members require current complete readable text and explicit inspection; provenance must start the first line with source details and be followed by a nonempty body. Model assertions cannot create missing files or receipts. Saved proof binds the current contract and bytes; deletion or postapproval change blocks approval/shipping through existing review fences. Ordinary workflows retain their existing contracts.

Eight new methods cover every missing member, partial claims, bad provenance/header-only bodies, empty/binary/unreadable/truncated text, crowded input previews, real persisted host proof and stale approval/shipping. Exact previous review/registry modules plus exact previous service workflow produce 15 failing assertions/subtests with zero errors. Final 95 focused tests pass in 13.984s. Frozen five-file candidate `2b58462c91af00914234a6483bd57879d4df6daf` passes 1145 broad tests in 84.853s, and bounded five-role HTTP simulation passes with runtime reaped, temporary state removed and installed fixture preserved. Evidence stays local under `/workspace/ultron-test-results/required-offer-files/`.

The seven files used in tests are synthetic acceptance fixtures, not buyer-ready deliverables or proof of semantic QA performance. Source truth, usefulness, native installation, live-model execution, publication/payment and sale remain unverified. All 21 policy-heavy context budgets remain open; complete-policy delivery and admission were not weakened, no model capacity grew and no business lane was enabled. Next use the declared seven-file set in a tested bounded policy/final-QA coverage protocol, or obtain native calibration through the pinned terminal runner.

## Required offer files saved milestone

[PR #66](https://github.com/rileyman211/AI-Agent-Farm/pull/66) merged as `b38816561f7d0cb2e719c8922034658d7483468d`; exact tree `18e91faf1b97567be24f6bcd1bafdeae89044535` equals reviewed head `8164d0107769e858890d84feafe06d3b8daab7f2`. All five frozen source/test/config/guide files match the 1,145-test candidate; only checkpoint/audit metadata differs. Exact current head/base and zero hosted statuses/check runs were inspected; normal merge rules were enforced without Actions dispatch. Continuation `codex/ultron-bounded-offer-review-20261024` starts from verified current main. Pending remote calls are empty; postmerge bookkeeping stays local until the next meaningful source milestone.

## Existing promo-copy review artifact milestone

ENG-041 advances an independent existing-offer deliverable while the saved context approaches remain insufficient. Main `b38816561f7d0cb2e719c8922034658d7483468d` had the catalog service and enforced seven-file workflow, but no versioned complete promo-copy review packet or its reproducible builder. The new packet uses the existing $49/$129 configured offer. Package counts, one-business/location/offer limits and one revision round are explicitly unapproved proposed terms, not already-agreed catalog facts. No turnaround, current demand or performance promise is invented.

All seven physical drafts are finished: offer sheet, public listing draft, FAQ/intake, complete fictional standard sample (three captions, one Google Business draft and three CTAs), fulfillment checklist, pricing/scope note and channel launch handoff. The one-week premium sequence is scoped separately. Authorship is explicitly chat agents in this cloud engineering session. An independent agent read the actual copy and found the sample useful, scope coherent and no blocking content issue; this is not installed FORGE/WATCHDOG performance or owner approval.

The offline CLI builds a new review directory outside source and seals exact current source bytes. It refuses changed catalog/contract/copy, inconsistent draft prices, unfinished/provenance/demo failures, existing or redirected destinations and ambiguous duplicate catalog IDs. Reviewer-reproduced duplicate-service and dangling-leaf-link bugs were fixed with real regressions. Validation reopens actual files and ZIP, checks inventory/hashes/current source, and cannot claim commercial approval. Final 36 focused tests pass in 2.549s, including nine new artifact/CLI methods and existing host-contract checks. Broad runtime tests/simulation were not rerun: runtime/config are unchanged and the previous 1,145-test baseline retains its original verified main. No hosted runner or artifact upload was used.

Frozen source `3c1d6bc609cd5be9a352f2c671074e5d96f35641` builds `/workspace/ultron-test-results/promo-copy-review/packet-verified/REVIEW_PACKET.zip` (11205 bytes), SHA-256 `f6c06459d28cdec800764e12302dd611ded2de373eaac4567e5ceeab5a874130`; independent read-only verification returns the same report and bytes. The ZIP has the seven draft files, review README and generated manifest. It is a local review packet, not a buyer delivery or runtime approval receipt. Logs/reports remain under `/workspace/ultron-test-results/promo-copy-review/`.

Offer readiness: local draft artifact **verified**; proposed scope/public-copy owner approval **pending**; actual approved distribution **unverified**; checkout **unverified**; paid conversion **not observed**; fulfillment **not observed**. The builder invokes no model and does not start/update an installed runtime. Native acceptance, useful real-model execution and all21 policy-heavy context limits remain open. Next reuse these exact assets for owner review and the bounded policy/QA/native acceptance work; do not create another product or silently activate selling.

## Promo-copy review packet saved milestone

[PR #67](https://github.com/rileyman211/AI-Agent-Farm/pull/67) merged as `d545868ca4aacdda77fbfa18b1d6a45723412907`; exact tree `bcf0d171de18d146d56691b77eb0ef6160e4ae30` equals reviewed head `4ef93506f9a1418fb1b3dcb3b6ef851cb0b6446c`. All eleven frozen draft/metadata/tool/test files match the 36-test focused candidate; only checkpoint/audit metadata differs. The existing broad 1,145-test baseline remains attached to its own prior main revision and was not reclassified as a new run. Exact current head/base and zero hosted statuses/check runs were inspected; one transient check read was retried once. Normal merge rules were enforced without Actions dispatch or artifact upload. Continuation `codex/ultron-policy-review-integration-20261024` starts from verified current main. Pending remote calls are empty; postmerge bookkeeping remains local until another meaningful source milestone.

## Lossless bounded offer-QA request milestone

ENG-042 closes a mechanical prerequisite on main `d545868ca4aacdda77fbfa18b1d6a45723412907`: its whole-policy QA floor still exceeds default admission, and it has no executable lossless bounded request exporter. The new offline tool pairs each of the seven complete existing promo-copy files with every contiguous UTF8 fragment of the entire 7987-byte pinned policy. All56 composed requests include current WATCHDOG/stage instructions and fit unchanged conservative admission; largest6702bytes versus6912. No context growth, truncation, service projection or production policy changes occurred.

Packet binding covers the complete policy/workflow manifest, role prompt and every reviewed source output. Verification recomputes current expected bytes after restart and rejects altered/missing/extra request files, forged eligibility/coverage manifests and policy/workflow/role/draft drift. UTF8 boundaries are lossless; oversized output/request-count/member/total limits fail before output creation. Exclusive new directories preserve existing user/source/link destinations. Seven new acceptance methods plus related policy/admission/output cases pass60 tests in5.129s. Independent review ran7 cases and inspected actual packet; no blocking finding within offline scope.

Frozen source `8f67dfba4e70aacd1776a816515588a79c29787b` builds `/workspace/ultron-test-results/multipart-offer-requests/verified-packet/QA_REQUEST_MANIFEST.json`; separate read-only verification matches. Packet inventory/content hash `89b7d7b30ed5132451b6c91d1de05f8ddfb62c2052226dec3a980c97ce632d82` is SHA256 of the canonical sorted path-to-content-SHA256 mapping, including manifest (not a ZIP hash). Requests total352264bytes, manifest70814bytes. Source/CLI/log evidence stays local under `/workspace/ultron-test-results/multipart-offer-requests/`. Runtime engine/provider/policy/workflow were unchanged, so broad runtime tests and simulation were not rerun; the earlier1145-test baseline remains attached to its own main revision.

This is an executable local request artifact, not a runtime protocol, plan-only completion, model execution, provider retention or semantic QA proof. Fragments can split dependent rules; dynamic evidence/brief delivery, safe findings aggregation, cross-file consistency and mission/attempt/revision/cancellation/restart integration remain required. Ordinary full-policy requests and one-request physical review proofs are unchanged. All21 policy-heavy stages remain blocked under defaults. No owner approval, native installation, distribution, checkout, payment or delivery was established.

## Bounded offer-QA requests saved milestone

[PR #68](https://github.com/rileyman211/AI-Agent-Farm/pull/68) merged as `41fc706534c4720886f90597967e78447527836a`; exact tree `df1351b33a5b15d7386fb56ae11f8a818f358ea6` equals reviewed head `92fd3feeed8aec5fd56c16a70395f4e8fe8f3d44`. All three frozen tool/test/guide files match the60-test candidate; only checkpoint/audit metadata differs. Independent review checked exact official head bytes. Exact head/base, zero hosted statuses/checks and normal merge rules were verified; no Actions dispatch or binary upload. Continuation `codex/ultron-multipart-runtime-20261024` starts from verified current main. Pending remote calls are empty. Postmerge bookkeeping remains local until the next meaningful source milestone; runtime semantic/native/model gates remain open.

## Installed acceptance observation truth milestone

ENG-043 reproduces a false native-acceptance PASS on main `41fc706534c4720886f90597967e78447527836a`: matching Python source plus an unreadable or dangling config alias yields source-versiontrue and preservationtrue because both reads silently omit the config. A normal leaf beneath a linked config directory is also followed. Initial8-case regression produces8 failing assertions/subtests with0errors on preceding source.

The runner now records readable hashes, known absence and unreadable/unsafe observations separately. Unknown protected bytes fail before child tests; post-run permission/alias uncertainty invalidates PASS rather than claiming preservation or deletion. Root permission failure is checked before existence comparison after independent review reproduced that ordering bug. Explicit configured roots resolve once; descendant aliases/special files/hardlinks are refused before reads, and reads are bounded even if a file grows after stat. Source and configuration matching are separate, with nonempty inventory requirements and a combined match flag. Stable local overrides/missing defaults remain untouched and can support source-only tests without claiming current defaults. No installed content or private exception body is exported by these checks.

Final32 focused tests pass in0.288s, including13new acceptance methods. Frozen candidate `0774b246227a085e52141991523c0dc971930b77` passes1174 full tests in84.793s through the actual source-only runner and bounded five-role HTTP simulation in3.363s. Owned runtime is reaped, temporary state removed, and installed fixture source/config preserved. Independent review checked exact frozen source; no blocking finding remains. Evidence is local under `/workspace/ultron-test-results/installed-acceptance-truth/`. Native Windows, installed model behavior and real semantic QA are not established by these cloud fixtures.

Native access remains blocked separately: user reports full C: and failed OpenSSH installation, not an authenticated connection. User selected F: with555.7GB reported free for the6.13GB Ollama model folder; identified physical drives are SSDs and F: mapping remains unverified. The user subsequently reported the inline copy-only script completed11files/6.132GiB with0failed/mismatches and SHA verification for every copied file. This is user-supplied copy evidence; original C: models remain retained. Uploaded process evidence identifies Ollama PID22160, zero loaded models and Python processes using the live uv cache. Global job idleness, fresh current-byte/receipt validation and safe cutover/reclamation remain unverified; no disk-space or installation success is established. No Desktop Commander calls, model downloads, publication or payments occurred.

## Installed observation truth saved milestone

[PR #69](https://github.com/rileyman211/AI-Agent-Farm/pull/69) merged as `0a827bf2f827cdd5497e85edba3330eacb98df95`; exact tree `2e37c776daf98e4dfcb605760217cd1c5d26bbc0` equals reviewed head `aae505ac69648d2c258ad717b436e8a9fa0476ef`. All three frozen tool/test/guide files match the1174-test candidate; only checkpoint/audit metadata differs. Independent review checked exact frozen source and the root-permission ordering correction. Exact head/base, zero hosted statuses/checks/reviews and normal merge rules were verified; no Actions dispatch or binary upload. Continuation `codex/ultron-native-storage-next-20261024` starts from verified current main. Pending remote calls are empty; postmerge bookkeeping remains local until the next source milestone. Prepared F: copy-only script is delivered as an actual local artifact, not a claimed PC execution or C: space recovery.

## Global queue activity truth milestone

ENG-044 reproduces a reporting gap on main `0a827bf2f827cdd5497e85edba3330eacb98df95`: one older RUNNING job, queued/held work and105 newer COMPLETE rows yield only COMPLETE100 in default snapshot counts. The dashboard and chat-control export consume those totals. Limited detail history must not hide work in totals.

`snapshot` now uses SQL GROUP BY over all jobs and one explicit SQLite read transaction for details, counts, schedules and events. It adds counts_scope=all_jobs, job_total and jobs_truncated while preserving bounded job bodies and existing reconciliation behavior. Reconciliation can update jobs/create existing approved followups; this endpoint is not a read-only native probe or maintenance lock. An isolated concurrent WAL writer verifies old details cannot be mixed with new counts; removing BEGIN produces the expected single assertion failure. Unknown state labels remain visible in totals.

Final frozen candidate `1d8ba953a19885adb6083c598c11c53c0a3053fb` / tree `8e45b4c004cbc2054635a7668bae7afacdc34933` passes29 focused tests in0.229s and1178 broad tests in86.52s through the actual pinned source-only runner. HTTP simulation in3.466s seeds105 terminal rows only in disposable state, verifies the omitted held job remains globally counted, completes five-role handoff/QA/revision/approved local packaging, reaps its runtime and removes temporary state. Installed fixture source/config remain preserved. Independent review found two fixture SQLite handles left open at cleanup; both are now explicitly closed and instrumented before final verification. Exact final review has no blocking issue.

Evidence: `/workspace/ultron-test-results/queue-activity-truth/`, including final-pinned-validation/ULTRON_TEST_SUMMARY.json, focused-final.log, transaction-gap.log and frozen-source.json. A separate stdlib-only PC observer/block at `/workspace/ULTRON_CHECK_STORAGE_IDLE.ps1` reads global live-WAL queue totals and mission activity, exports only aggregates/sanitized process IDs, and refuses unreadable state. Cloud fixtures preserve state bytes and private content; native PowerShell execution is unverified. No installed updates, process stops, model/API calls, publication, payment, reclaimed disk space or SSH access are claimed. F: copy remains user-reported verified and C: retained.

## Global queue activity saved milestone

[PR #70](https://github.com/rileyman211/AI-Agent-Farm/pull/70) merged as `4fbc2ebf5518349567bf8f7b575b511d7845a6aa`; exact tree `311c270bbc6b11cfd1cd373e688831b3fae255e6` equals reviewed head `219f72f9f472547865e05b3dcf12d5715cc84cc0`. All four reviewed queue/test/smoke/guide files match frozen candidate `1d8ba953a19885adb6083c598c11c53c0a3053fb`, which passed1178 full tests and bounded HTTP smoke. Only checkpoint/audit metadata differs. One independent reviewer verified the exact official head; hosted statuses/checks/reviews were empty and the normal merge API enforced repository rules. No Actions dispatch or artifact upload occurred. Continuation `codex/ultron-native-cutover-next-20261025` starts from verified current main; pending remote calls are empty. Postmerge bookkeeping stays local until the next meaningful source milestone. The F: copy remains user-reported verified; native activity, cutover/reclaimed space and SSH access remain unverified.

## Native maintenance activity observation milestone

ENG-045 reproduces a native safety gap on main `4fbc2ebf5518349567bf8f7b575b511d7845a6aa`: dangling state/queue aliases are treated as missing, readable aliases and duplicate mission keys can conceal activity, and malformed/unknown state may be accepted as idle. Initial14 actual file/SQLite/CLI methods produce18failures with0errors. No PC access is used to demonstrate this source behavior.

The updater now distinguishes known absence from unreadable/unsafe activity before download or application mutation. State, queue and WAL/SHM paths use checked ancestors and bounded unique regular-file observations. State reads are capped at16MiB, reject duplicate keys, malformed mission/step shapes, unknown statuses and nonfinite numbers. Independent review exposed exponent overflow through ordinary JSON floats; +/-1e9999 reproduced two failures and a finite parse_float check closes that gap. Queue schema/unknown/active checks share one read transaction, see current committed WAL work beyond recent history, and have bounded SQL execution. Orphaned sidecars require review. Known empty installations and canonical inactive/paused/held/terminal states remain permitted and preserved; refusal triggers no process stop, state reset or repair.

Final candidate `3c8d9368f2285f8fd54175b0903871a2f2300ec2` / tree `a698962f92f05ee73340276486eebdd7bcc1d5d4` passes78 focused checks in4.224s and1195 full tests in82.393s through the actual pinned source-only runner. Bounded five-role HTTP simulation passes in3.326s; runtime reaped, temporary state removed, installed fixture source/config preserved and owned processes empty. One independent reviewer checked exact final source/status coverage and17 new methods; no blockers remain. Link fixtures skip when native privilege/filesystem support is absent; cloud tests are not native Windows proof.

Evidence is local under `/workspace/ultron-test-results/maintenance-activity-truth/`: before.log, overflow-before.log, focused-final.log, frozen-source.json and final-pinned-validation/ULTRON_TEST_SUMMARY.json. Checks are cooperative filesystem observations. SQLite read-only access can create empty WAL/SHM files, so byte-exact sidecar preservation is not claimed. Ordinary application updates preserve the updater/lock protocol; this source repair requires separate installed-protocol verification/migration. No installed update, live restart, model/provider call, Desktop Commander poll, paid resource, external publication or sale occurred. All21 context-heavy stages remain blocked; PC report/F: cutover/reclaimed space/SSH remain unverified.

## Native activity observation saved milestone

[PR #71](https://github.com/rileyman211/AI-Agent-Farm/pull/71) merged as `d718993dcdb0da8fb0aee3c95893e9b83fe8e500`; exact tree `1b7680b9bfdcc90cce7038d208f1eb911b6168f1` equals reviewed head `73f29ec6f5d4be6053c8ae29f9f91cabd0699e6d`. All three reviewed updater/test/guide files match frozen candidate `3c8d9368f2285f8fd54175b0903871a2f2300ec2`, which passed1195 full tests and bounded HTTP smoke. Only checkpoint/audit metadata differs. One independent reviewer checked the exact official head; hosted statuses/checks/reviews were empty and normal merge rules were enforced by the API. No Actions dispatch or artifact upload. Continuation `codex/ultron-eng045-next-20261025` starts from verified current main; pending remote calls are empty. Postmerge metadata stays local until the next source milestone. The installed protocol and all native/model/offer/payment gates remain separate; no PC process or model storage was changed.

## Explicit agent-contract reconciliation milestone

ENG-046 closes one concrete source-to-installation bridge left after ENG-030/036. On preceding main `d718993dcdb0da8fb0aee3c95893e9b83fe8e500`, a workflow reconciliation updates application/workflow bytes but leaves the older config/agents.json read contract unchanged. Explicit agent reconciliation is absent (unexpected reconcile_agents argument); this is an intentional preservation default, not evidence of a deployed role upgrade.

The new off-by-default --reconcile-agents option targets only config/agents.json. Baseline and incoming bytes come from exact local Git objects/ancestry; incoming staged bytes and current pristine prior defaults are checked before writes. Separate agent_revision/agent_files metadata survives ordinary updates by the new interpreter. Changed defaults refuse local edits/deletions; upstream-unchanged overrides remain untouched and are not promoted to Git defaults. Incoming five-role schema, owned write directories, host approval denials and SHIPPING network denial are enforced. Model/provider allocations, activation packs, other policy/configuration, credentials and checkpoint are untouched.

Role/source/workflow bytes share one backup/journal/rollback transaction. Agent changes use version3 with exact agent_paths; workflow version2 recovery remains compatible. A retained compatible interpreter recovers after incoming source removal, real worker exit leaves startup fenced until exact rollback, and newer user bytes or forged broader recovery scopes retain the marker. Ordinary application updates still preserve the installed updater/lock protocol; native protocol verification/migration remains necessary and unexecuted.

Frozen candidate `faeb1f8ed64b76452726a1a7c56c2fa41606cd36` / tree `168803c348b71dc689406642ad3eed86ad61b342` passes92 focused checks in5.858s, including15 new actual-Git/file/CLI/crash methods. The actual pinned runner passes1210 broad tests in88.497s and bounded five-role HTTP simulation in3.346s. Owned runtime is reaped, temporary state removed and installed fixture source/config preserved. An independent reviewer checked exact frozen source and ran15new/60existing tests with no blockers. A separate real CapabilityRegistry consumer fixture verifies ORACLE output read false->true while output write staysfalse, intelligence write staystrue and SHIPPING network staysfalse. These are host configuration observations, not model quality or installed-agent performance.

Evidence: `/workspace/ultron-test-results/agent-contract-reconciliation/` (before.log, focused-final.log, frozen-source.json, registry-consumer.json and pinned-validation/ULTRON_TEST_SUMMARY.json). No native PC/SSH/Desktop Commander call, installed source/configuration change, live restart, model download/inference, new schedule, paid resource, publication or sale occurred. All21 policy-heavy stage limits and real-model/customer/sales acceptance remain separate open gates. Existing F: copy evidence is unchanged; no cutover or reclaimed space is claimed.

## Agent-contract reconciliation saved milestone

[PR #72](https://github.com/rileyman211/AI-Agent-Farm/pull/72) merged as `2f18cab3c01007c038f4d762a0d02c5d6c8c70ce`; exact tree `820aa131c477a7221b8cbba38e613cf91d30b10b` equals reviewed head `cf1db2d2ae83dc3d478a4b01067e6988eb2bb463`. All three reviewed updater/test/guide files match1210-test candidate `faeb1f8ed64b76452726a1a7c56c2fa41606cd36`; only checkpoint/audit metadata differs. One independent reviewer checked the exact official head and latest evidence. Hosted statuses/checks/reviews were empty, and normal merge rules were enforced by the API. No Actions dispatch or artifact upload. Continuation `codex/ultron-eng046-next-20261025` starts from verified current main; pending remote calls are empty. Postmerge metadata remains local until the next source milestone. --reconcile-agents is off by default; installed protocol/configuration, model/context and sales acceptance remain separate. No native source/model storage or process was changed.

## Source-grounded service-offer QA milestone

ENG-047 reproduces a missing evidence handoff on main `2f18cab3c01007c038f4d762a0d02c5d6c8c70ce`: all seven physical offer outputs plus an output-only synthetic WATCHDOG PASS reached AWAITING_APPROVAL, while supplied buyer evidence and VECTOR's scope plan remained uninspected. The recorded before.json is a local engine fixture, not a real model result or approved customer offer.

The service-offer QA stage now opts into require_source_review and explicitly requires plans/service_offer_plan.md. Complete current input/intelligence/plan source text, declared staged inputs and extraction sidecars must be supplied and explicitly inspected as well as all seven buyer files. Missing/deleted, unreadable/empty, omitted/truncated or binary-only source context cannot satisfy the contract. The generated input manifest is metadata; pinned policies retain their separate complete delivery guard. Seven required buyer outputs retain snapshot priority. Other workflows preserve their existing source-review contracts.

A host-owned hash binds title/brief, mission/workflow identity, revision and input/ingestion inventory without exporting those private contents in review receipts. Changes during QA reject returned PASS; new/changed/deleted source files or scope drift before approval/shipping invalidate proof and route to fresh QA. Legacy receipts missing source proof cannot certify the new contract. The real-draft builder test now states that a local packet alone lacks its runtime source handoff rather than treating mechanical files as a complete mission review.

Eight new acceptance methods plus related checks pass105 focused tests in15.311s. Frozen source `9547fdd8fe334fcfc9d1e79a82fdf74a319c5dbd` / tree `c8845dccc06452e65e08de16ac6d1e261365bd69` passes1218 broad tests in89.521s through the actual pinned source-only runner; bounded five-role HTTP simulation passes in3.412s. Owned runtime is reaped, temporary state removed and installed fixture source/config preserved. One independent reviewer inspected the frozen candidate and separately ran42 relevant tests. Evidence remains local at /workspace/ultron-test-results/offer-source-review/.

This closes a prerequisite for source-grounded QA, not source truth, model understanding, retention or useful customer quality. All21 policy-heavy default context floors, runtime multipart semantics and native/model/customer/sales gates remain open. No context/model/concurrency growth, download/inference, installed update/restart, native call, F: cutover/deletion, new schedule, paid resource, publication or sale occurred. The PC activity report remains awaited without polling or recopying.

## Source-review guard saved milestone

[PR #73](https://github.com/rileyman211/AI-Agent-Farm/pull/73) merged as `56f3baf04d9338a00fe83f6b00d7f1bdbb9cc76d`; exact tree `e3c5a2de1d4332795c5d275b1c8c01f996c724fd` equals independently reviewed official head `671e6c183ec02ad2b2e53725007320fd469a5bc8`. All eight core source/test/workflow/guide files match the1218-test frozen candidate `9547fdd8fe334fcfc9d1e79a82fdf74a319c5dbd`; only checkpoint/audit metadata differs. Exact current head/base, zero hosted statuses/checks/reviews and normal merge rules were verified. No Actions dispatch or binary upload. Continuation `codex/ultron-eng047-next-20261025` starts from verified current main; pending remote calls are empty. Postmerge bookkeeping remains local until the next meaningful source milestone.

The changed workflow correctly invalidates the older ENG-042 offline request binding. A separate actual CLI build/read-only verify from frozen source creates56 current candidates at /workspace/ultron-test-results/offer-source-review/offline-candidates-current/QA_REQUEST_MANIFEST.json, max6805bytes versus unchanged6912 allowance, packet inventory hash `9fc90095375fafad6a96e2daafa66ffb31473b4d19cbf02dad7c0f5ca6473000`. This only reconciles mechanical candidates; they still do not supply the new full source handoff, runtime QA proof, fragment semantics or model execution. All21 context floors and native/model/customer/sales gates remain open. No installed source/configuration or C:/F: storage/process state was changed.

## Context eligibility recovery gate milestone

ENG-048 reproduces a recovery truth gap on main `56f3baf04d9338a00fe83f6b00d7f1bdbb9cc76d`. Two actual policy-workflow preflight refusals create no mission, model or HTTP call, yet queue/supervisor classify them OTHER/REVIEW and create an engineering quarantine prepared to canary after a source change. Context eligibility must be established independently of source fingerprints.

The durable host refusal marker now yields CONTEXT/CONTEXT_GATE and a nonretryable CONTEXT_BLOCKED job recovery state, including misleading transient words or numeric sizes resembling auth codes. Repeated matching lanes acquire CONTEXT_BLOCKED schedule holds at the existing threshold. They remain separate from active engineering quarantines; source/config changes cannot dispatch their canary or release their hold. Other lanes and user pauses retain their state. Legacy active/running records preserve original hold IDs and in-flight canary job identity without stopping that job or certifying its output.

Valid historical resolution is archived in local context_resolutions only from fingerprint-bound, uninvalidated persisted canary baselines. It covers exact old job identities and normalized context signature, never counts under another classification. Durable old observations are reclassified even outside the queue snapshot. Missing/invalid identity proof requires review; fresh IDs remain blocked. Context counts use full durable predicates and one SQLite read transaction, with bounded bodies queried separately; 51 newer quarantine and81observation records cannot turn an unresolved gate into READY.

Independent review of initial candidate `d16ce1a53b9545dc6d0d762c9c8669518c36d242` found cross-classification count suppression and detail-window hiding. Both were reproduced and fixed, adding3identity/window/proof methods. That earlier1226-test pass belongs only to that initial revision. Final frozen source `27bc66176351173d17401d4d7e73785174bf0937` / tree `82f979d47a72c08f174da45be942680d00aba22b` passes102 focused tests in9.921s (11new methods),1229 broad tests in88.762s through the actual pinned source-only runner, and bounded five-role HTTP simulation in3.338s. Owned runtime is reaped, temporary state removed and installed fixture source/config preserved. Final independent review has no blockers. Evidence remains local under /workspace/ultron-test-results/context-recovery-gates/.

This repairs refusal/recovery/observability, not the21 context-heavy stage capacities, bounded semantic QA, model performance or customer usefulness. No model/context/concurrency growth, download/inference, native call/deployment/restart, C:/F: storage change, new schedule, paid resource, external publication, payment or sale occurred. Existing PC activity/cutover evidence is unchanged; no PC poll or recopy was performed.

## Context recovery gate saved milestone

[PR #74](https://github.com/rileyman211/AI-Agent-Farm/pull/74) merged as `4015ef39de9612d6899db2b1e2fff5bfa9b44638`; exact tree `25d024a5dbe1b224e71545b3c9afef64f4b2544e` equals independently reviewed official head `ae2dde814a824bf03e05ad48d4ff185c44decbad`. All five core source/test/guide files match the final1229-test candidate `27bc66176351173d17401d4d7e73785174bf0937`; only checkpoint/audit metadata differs. The final independent reviewer verified both earlier failure reproductions, ran40focused tests and checked exact official head evidence with no blockers. Exact current head/base and zero hosted statuses/check runs/reviews were inspected; normal API merge rules were enforced. No Actions dispatch or artifact upload.

Continuation `codex/ultron-eng048-next-20261025` starts from verified current main. Pending remote calls are empty; both owned candidate worktrees were verified clean and removed, all test sessions were collected and pinned runtime children were reaped. Postmerge bookkeeping remains local until the next meaningful source milestone. Context holds still require separate eligibility evidence/retest; source support does not resolve all21policy-heavy defaults, install Windows changes, run a real model, prove a useful customer job or establish publication/payment/delivery. Native PC activity/storage/SSH evidence is unchanged.

## Pinned local model inspection milestone

ENG-049 adds the missing native-evidence collection bridge on main `4015ef39de9612d6899db2b1e2fff5bfa9b44638`: existing source-only PC tests do not inspect installed model/template/hardware metadata. tools/inspect_local_model_context.py is an explicit pinned stdlib terminal diagnostic, not a live-model benchmark. It uses only loopback /api/version, /api/tags and /api/show, exact selected tags (max5), bounded262144-byte responses/deadlines and refused redirects. A shared pure parser preserves ordinary provider admission behavior. It exports advertised bounds, selected digest observations and template SHA256 without template/system/license bodies or server error content. Before/after digest samples never certify atomic identity.

An optional Windows-only fixed CIM command observes bounded RAM/adapter fields with an8second child timeout. AdapterRAM may wrap/truncate; usable VRAM/context fit remains unverified. No elevated install, model call/download, context growth or runtime restart is performed. JSON goes to stdout or an exclusive new outside-source file. Pin checks bracket reads; helper code is compiled from verified Git bytes, avoiding unchecked checkout packages/bytecode. Source/output parents are rechecked; the tool is a cooperative diagnostic, not an atomic filesystem sandbox. Every report retains live readiness/quality/tokenizer/retention/installed-source/atomic-identity verification false.

Independent review of initial candidate951ddb05d0742741e3f59c290c2223590e8c2578 reproduced unchecked untracked initializer execution before pin and output-parent drift into source. Both were fixed with2actual Git/subprocess/symlink regression methods. Final candidate `cad75408d2e1c0cde99a5372a600a54acc263d51` / tree `7e138c27792621fe4fc56d79cf636aed91d95fb7` passes67 focused checks in1.916s (11new),1240 broad tests in91.171s and bounded five-role HTTP simulation in3.609s through the actual pinned runner. Runtime reaped, temporary state removed, installed fixture preserved. Independent final review ran35 tests and verified5frozen hashes with no blockers. /workspace/ultron-test-results/model-context-inspection/terminal-fixture.json records an actual isolated CLI/HTTP fixture with readiness false; its model/hardware values are not native evidence.

Native Windows/Ollama observations, calibration, all21policy-heavy stage limits, runtime bounded semantic QA and useful customer/model/sales acceptance remain open. No native PC/SSH/Desktop Commander call, storage cutover/deletion, installed update/restart, paid resource, new schedule, external publication or sale occurred. The existing C:/F: copy/activity evidence remains unchanged.

## Local model inspector saved milestone

[PR #75](https://github.com/rileyman211/AI-Agent-Farm/pull/75) merged as `2dffb934b6391699b46106f7aa5161d580ab4cb6`; exact tree `d645fe21dcc6a0f38e1dc56ae480bba6376c81de` equals independently reviewed official head `02cf5eea0ab6bbf9c9b889193988bdfd6459e113`. All five core source/test/guide files match1240-test candidate `cad75408d2e1c0cde99a5372a600a54acc263d51`; only checkpoint/audit metadata differs. Independent review verified the official hashes and current evidence after replaying both initial boundary fixes. Exact head/base, zero hosted statuses/checks/reviews and normal merge rules were verified. No Actions dispatch or artifact upload.

Continuation `codex/ultron-eng049-next-20261025` starts from verified current main; pending remote calls are empty and both owned clean candidate worktrees are removed. Owned test sessions are collected, HTTP fixture threads joined and pinned runtime children reaped. Postmerge bookkeeping stays local until the next meaningful source milestone. The checkpoint stores a terminal command for this exact reviewed inspector revision; it must run from its clean pinned checkout. No new PC report, source/config deployment, model execution, storage cutover, calibrated capacity, useful customer result or sale is claimed. All21 policy-heavy context gates remain open.

## Acceptance temporary-storage milestone

ENG-050 reproduces the full-C: acceptance blocker on main `2dffb934b6391699b46106f7aa5161d580ab4cb6`: even with a separate work directory, child Python selected inherited TEMP/TMP and could put ordinary tests, venv dependency scratch space and smoke copies on C:. Actual subprocess evidence is saved at /workspace/ultron-test-results/acceptance-temp-locality/gap-evidence.json. The PowerShell wrapper now accepts an explicit existing drive-rooted -WorkRoot (use F:\); each invocation creates a unique owned work directory. The runner sets TEMP/TMP/TMPDIR and pip cache beneath it and, before dependency installation or tests, an isolated verified-source child checks the actual tempfile selection and creates/removes a probe. Unexpected selection refuses the workload. Parent environment, live models/uv caches and installed source/config remain untouched; this does not redirect all OS/application writes or provide an atomic storage sandbox.

Three new actual acceptance methods cover child/grandchild placement/write/cleanup and inherited/parent preservation, unexpected-temp workload refusal, and saved temp-creation failure before copy/spawn. Final46 focused tests pass in2.104s. Exact final candidate `09142ccf5f78d0102a5b0c77690e60297606bb78` / tree `7de539a98b81561ffe6ebdfecdfbcf791941047a` passes1243 full tests in127.702s and bounded five-role HTTP simulation in3.872s through the actual pinned runner. Its temp path is under the selected work directory, owned runtimes are reaped, smoke state removed and installed fixture source/config preserved. Independent review ran46 focused tests, verified4frozen hashes and found drive-relative Windows WorkRoot acceptance; the final drive-rooted check fixes it. No blocking finding remains. Initial validation before that argument-only correction also passed; exact final evidence is authoritative.

No native Windows/PowerShell execution, PC/SSH/Desktop Commander poll, storage cutover/deletion, installed update/restart, live-model call/download, context growth, paid resource, schedule change, external publication or sale occurred. F: copy/activity evidence is unchanged. Actual Windows acceptance, all21policy-heavy stages, bounded semantic QA and useful model/customer/channel/checkout/payment/delivery gates remain open. The existing owner-review offer packet is reused; no new product was created.

## Acceptance temporary-storage saved milestone

[PR #76](https://github.com/rileyman211/AI-Agent-Farm/pull/76) merged as `5a8cf05470eefb3a5eadc39b000ee7b0f4fdbed5`; exact tree `c63d99a01cb324c39b446621b385bbc70d799468` equals independently reviewed official head `9d1d4d0fb83750120eb3e620114768299dfb871f`. All four core files match1243-test candidate `09142ccf5f78d0102a5b0c77690e60297606bb78`. Exact head/base, zero hosted statuses/checks/reviews and normal merge rules were inspected; no Actions dispatch or artifact upload occurred. The single independent reviewer confirmed final source hashes and checkpoint/audit evidence, including native/model/sales limitations.

Continuation `codex/ultron-eng050-next-20261025` starts from verified main. Pending remote calls are empty; both owned clean candidate worktrees were removed, test sessions collected and runtime children reaped. Postmerge metadata stays local until another meaningful code backup. The checkpoint supplies the exact pinned terminal command with -WorkRoot F:\; neither Windows execution nor PC storage cutover is established. Model calibration, all21context-heavy stages, bounded semantic QA, a useful real-model job and approved distribution/checkout/payment/delivery remain separate gates. Existing PC activity evidence is unchanged; no repeated poll/question was sent.

## SHIPPING archive readback milestone

ENG-051 reproduces a real package-boundary failure on main `5a8cf05470eefb3a5eadc39b000ee7b0f4fdbed5`: a ZIP writer substitutes same-length unapproved output bytes, yet SHIPPING reports success and replaces previous artifacts. The archived bytes disagree with approved staging and the integrity manifest. Actual synthetic ZIP and gap-evidence.json are local under /workspace/ultron-test-results/shipping-archive-readback/. Six new behavior methods replay against exact prior Git source with15assertion failures and0errors.

ArtifactStore now seals the exact checked source plus three host-generated bundle files, verifies assembly preserved approved bytes and integrity rows, then streams the actual closed ZIP before replacing accepted artifacts. Member inventory/count, size, SHA256, CRC, supported compression and regular-file/DOS metadata must match. Each read is at most1MiB and bounded by its host-observed member size; the staged inventory is rechecked against the seal. Corruption, added/missing/duplicate/traversal/link/DOS directory/volume entries, resealed unapproved staging and later staging drift refuse with previous bundle/ZIP retained and owned temporary files removed. An actual engine regression verifies durable FAILED, clear stage/worker latch, unchanged completed count and no outbox.

Final76 focused checks pass in12.207s (7new methods). Exact final candidate `a899be01247f859d07c127034388872dba89bbcb` / tree `2876bca6fc76a9fbdf34443d94605ee31089717e` passes1250 full tests in127.0s and bounded five-role HTTP simulation in3.728s. Runtime reaped, temporary simulation state removed, installed fixture source/config preserved. Independent review found and replayed a DOS-directory metadata gap; the fix also rejects DOS volume entries. Final41 independent focused checks and3source hashes pass with no blockers. Initial1249-test candidate precedes that metadata fix; final evidence is authoritative. These are synthetic/cloud observations, not a customer-approved package, model-quality proof or sale. Readback is not a hostile filesystem sandbox or crash-atomic two-path publication.

The user's latest explicit request is authenticated PC access and Ollama/ULTRON startup/monitoring. A single requested Desktop Commander device read reports Rileys Offline (201h last seen). Current workspace policy has no configured private VPN/TCP grants, no SSH host pin and no verified login. Native runtime state is unknown; no installed patch/start/restart or C:/F: cutover occurred. The exact next bridge is a one-time existing-device reconnection or a supported authenticated private terminal route, followed by batched native observations before disrupting any active job. No recurring device poll, model download/context growth, paid resource, new schedule, external publication, payment or sale occurred. All21 policy-heavy stage gates remain open.

## SHIPPING archive readback saved milestone

[PR #77](https://github.com/rileyman211/AI-Agent-Farm/pull/77) merged as `1c9f68c9be6f995ea050c6ca2640ed75d247b45b`; exact tree `4ad313519ef9ebd89ec94fec7c662c3173f9bfb7` equals independently reviewed head `7758a3bf47bc37eb77af770b56a60a1bde24fb54`. All3core files match1250-test candidate `a899be01247f859d07c127034388872dba89bbcb`. Exact head/base, zero hosted statuses/checks/reviews and normal merge rules were inspected; no Actions dispatch or artifact upload occurred. The single independent reviewer confirmed final source hashes and checkpoint/audit evidence, including native/model/customer/sales limitations.

Continuation `codex/ultron-eng051-next-20261025` starts from verified current main. Pending remote calls are empty; both owned clean candidate worktrees were removed, completed test sessions collected before/after the environment restart and no owned test Python/runtime process remains. Postmerge metadata stays local. The user requested actual PC connection and ULTRON/Ollama operation, then reported the Start-menu Commander lookup found no matching entry. The verified device portal command was delivered; no executable/installer path was invented. Browser recovery tools are absent from the current catalog. Await a user connection update before another device check; do not repeat this lookup or recurring PC polls. Native runtime state remains unknown and no Windows patch/start/restart, storage cutover, live-model job, approved offer publication/payment/delivery or sale is claimed.

## Native connection quota update

The user reports all10000 Desktop Commander calls used. Further device/usage calls, reconnect requests and paid upgrades are not the current path. No Commander call was made for this update. Workspace policy still reports VPN unconfigured and empty TCP grants, with no SSH host pin or authenticated login; native runtime state remains unknown. Local PowerShell can collect prerequisite evidence while a supported private terminal route is established. The existing GitHub fallback was inspected but not activated: unauthenticated raw access cannot authenticate the private repository, status can auto-start a runtime, and its installer adds five-minute polling. No new scheduler, install, runtime start/restart, storage deletion or source deployment occurred. This is an access/cost checkpoint, not a new engineering completion claim.

## Terminal observation and startup separation milestone

ENG-052 reproduces the free-terminal control gap on main `1c9f68c9be6f995ea050c6ca2640ed75d247b45b`: a status read attempts the live launcher before it observes state. gap-evidence.json records1mocked launcher attempt, not actual native execution. After the repair, the same unhealthy-status fixture records0launcher/token/dashboard calls and unchanged local files. Evidence is local under /workspace/ultron-test-results/terminal-observation/.

The CLI now treats health as a distinct /api/health-only observation with16KiB response limit,3second socket inactivity timeout, refused redirects and literal-True validation. It exports no raw body/token, obtains no bootstrap token and launches no process; normal local command history still appends. Existing status/approvals/logs/application/followthrough reads require an already healthy host and never implicitly start it. Vacation status observes its marker without startup/authentication and explicitly separates stale marker from current health. Unsupported actions refuse before startup. Explicit start and existing mutation paths remain operationally separate. Detailed legacy GET dashboards can reconcile; neither status nor a health response is an idle lease, authenticated host identity, provider eligibility or live-agent proof. Socket timeout is not a whole-operation deadline.

Eight new acceptance methods cover actual loopback HTTP, isolated CLI exit0/1/history privacy, no startup/bootstrap/dashboard on health or unhealthy observations, invalid/truthy/oversized/redirected responses, stale marker and explicit-start boundaries. Final26 focused checks pass in0.487s. Frozen candidate `7a5f43b5553b37de8d5bab344d998aca1b9a0d9d` / tree `0df78e2b726bb121c77a789989d446058d632bac` passes1258 full tests in119.26s and bounded five-role simulation in3.811s through the actual pinned source-only runner. Owned runtime reaped, temporary state removed, installed fixture source/config preserved. One independent reviewer ran26 tests in0.446s and matched3source hashes with no blockers.

No Desktop Commander call, new polling task, native patch/start/restart, SSH installation, model/download/context growth, paid resource, external publication, payment or sale occurred. The user's latest C:/F: free-space and missing-sshd observations are retained; the already delivered elevated F:-scratch installation attempt awaits its result. No repeated native check or install was requested. Installed older CLI behavior remains unverified until pinned source adoption; all21policy-heavy stage and useful model/customer/sales gates remain open.

## Terminal observation saved milestone

[PR #78](https://github.com/rileyman211/AI-Agent-Farm/pull/78) merged as `ea43306c79bf56f34cb2f1508c35420f27fdadaf`; tree `f1f43741d63168c16a3e8130af462ffd46b0377b` exactly equals independently reviewed head `e0c1ac42b5b18141b8bacc097ed64fa02308fe98`. All3core files equal1258-test candidate `7a5f43b5553b37de8d5bab344d998aca1b9a0d9d`. Exact head/base, zero hosted statuses/checks/reviews and normal merge rules were inspected; no Actions dispatch or artifact upload occurred. The single independent reviewer confirmed source/CP/audit evidence with no blockers.

Continuation `codex/ultron-eng052-next-20261025` starts from verified main. Pending remote calls are empty; the owned clean candidate worktree was removed, test sessions collected, runtime reaped and simulation temporary state removed. Postmerge bookkeeping stays local. The terminal health command requires this clean reviewed checkout: the installed older alias may still start a host. Detailed GET dashboards retain reconciliation and local CLI history still appends. Native source adoption/SSH connection/startup, all21context-heavy stage gates and useful model/customer/channel/checkout/payment/delivery remain unverified. No Desktop Commander call, repeated PC check/install request or new polling schedule occurred; the delivered F:-scratch SSH attempt awaits its actual result.

## Native runtime autostart clarification

The user explicitly wants ULTRON to start with Windows and remain running independently of this chat, with recovery after genuine process exit. ENG-052 only removes implicit startup from observations; it did not disable OS startup. Existing source startup helpers found are Vacation mode (which also schedules work, cancels jobs and autoapproves) and Desktop Commander/GitHub bridges; none is accepted as a runtime-only autostart configuration under current paused-lane/quota policy. No native task, power setting, runtime or business schedule was changed. Inspect current native ULTRON task names/paths/state/triggers/execution limits before configuring one runtime-only startup path, preserving active jobs. Boot-before-login identity/model access and actual continuous availability remain unverified. No new engineering completion or 24/7 claim is made by this local preference checkpoint.

## Runtime-only sign-in startup/recovery source milestone

ENG-053 fills a source gap on main `ea43306c79bf56f34cb2f1508c35420f27fdadaf`: persistent Vacation watchdog recovery also invokes local autoapproval and job cancellation/scheduling. tools/runtime_autostart.py supplies a separate local-Ollama guard and Windows user-logon task plan/installer, with no business/approval/bridge/GitHub action. An explicit model is required; context/output/concurrency/model-storage settings are preserved and no model/Ollama service is installed or downloaded. The guard holds its own OS singleton, requires the reviewed executable runtime maintenance fence, preserves owned live children and busy/unknown listeners, holds pending updates, and reaps/retries actual exits. Its code never kills a live runtime. These are cooperative source/path checks, not a hostile filesystem sandbox.

The task contract is current-user InteractiveToken/LeastPrivilege, IgnoreNew, unlimited execution time, immediate sign-in eligibility and bounded failure retries. Registration is noninteractive, never /Create /F, reuses matching owned semantics and refuses conflicting tasks. It does not start now or configure a pre-login/SYSTEM/password service. Optional keep-awake is a Windows thread request while the guard lives, not a global power change or protection against shutdown. Existing enabled runtime features still follow installed configuration; native review is required. Child logs remain local and rotate above2MiB only at a new launch, not as a live hard cap.

Independent review reproduced three false ALREADY_CONFIGURED cases: idle-only, network-only and seven-day-delay tasks. These fields are now explicit and compared, with unknown/conflicting tasks preserved. Actual CLI plan encoding initially declared UTF16 while stdout used another encoding; final ASCII XML parses and matches native UTF16/BOM task semantics. Eight new methods cover actual fixture processes/OS locks/listeners/recovery/cleanup, executable fencing and mocked native task registration/idempotence/conflicts. Final21 focused checks pass in0.852s. Final candidate `e41622fa5d095b55b864f246934f36475f9634ca` / tree `34a190dab91b100f4e00a1e4032c4065dfee6cd3` passes1266 full tests in134.478s and bounded five-role HTTP simulation in3.686s; runtime reaped, simulation state removed and installed fixture source/config preserved. Independent final21focused0.968s/3hash/encoding review has no blockers. Initial1266-test evidence predates the availability/encoding fixes and is superseded.

The actual user task list and F:-scratch SSH installation result are awaited without new PC polls/questions. No Desktop Commander call, native task registration/start/restart, installed update, power change, paid resource, model call/download, new chat schedule, business-lane reactivation, publication or sale occurred. This source support does not prove a usable installed vertical, pre-login startup, Ollama service availability,24/7 uptime or successful real agents. All21 context-heavy stages and model/customer/channel/checkout/payment/delivery acceptance remain separate gates.

## Runtime-only startup saved milestone

[PR #79](https://github.com/rileyman211/AI-Agent-Farm/pull/79) merged as `548532c516a75e566fc0956a0fc0f18f14089ec8`; tree `676bc10b73d7e9f21b7ef1ff98b6ae0157c1b9cf` exactly equals independently reviewed head `ee275f55ab71f760f8e2f4f1cc1741e2dfc67f99`. All3core files match1266-test final candidate `e41622fa5d095b55b864f246934f36475f9634ca`. Exact head/base, zero hosted statuses/checks/reviews and normal merge rules were inspected; no Actions dispatch or artifact upload. The single reviewer verified actual source/CP/audit evidence and all native/model/customer/sales limitations with no blockers.

Continuation `codex/ultron-eng053-next-20261025` starts from verified main. Pending remote calls are empty; both owned clean candidate worktrees were removed, test sessions collected, fixture children terminated/reaped by their owners and simulation runtime/state cleanup verified. Postmerge metadata stays local. Windows task registration, pre-login service setup, current-profile/model/Ollama availability, keep-awake and observed24/7 operation remain unverified. Existing requested native task-list and F:-scratch SSH reports are awaited without repeat questions/polls. The helper must be adopted into the reviewed actual installation before native task registration; this milestone created no PC/chat/business task, started no installed host, changed no global power setting and used0Desktop Commander calls.

## WATCHDOG syntax-repair evidence milestone

ENG-054 reproduces an actual-engine source gap on main `548532c516a75e566fc0956a0fc0f18f14089ec8`: a synthetic malformed WATCHDOG response is recovered as PASS/AWAITING_APPROVAL although the compact repair omits the full original review request and mission brief. Its host inspection receipt still hashes the earlier request, not the accepted response's actual request. Exact final tests against the preceding source produce5 failures across4 methods,0 errors; the fixture calls no real model. Local before/after facts are stored under /workspace/ultron-test-results/watchdog-repair-context/.

WATCHDOG syntax recovery now retains the complete guarded original semantic prompt on each retry, including physical/source/brief evidence, policies and current delivered tool results. It reuses the same original on both attempts rather than recursively nesting previous wrappers. record_prompt binds the final actual request; ordinary policy, admission, usage/cancellation and role/approval guards remain in place. Other roles keep compact recovery. Oversized review repairs refuse instead of dropping evidence or growing context. Existing incomplete-file/source-drift guards still reject approval; complete request inclusion does not prove model comprehension or provider retention.

Four new actual-engine methods pass in1.931s, including repeated syntax recovery, successful host read retention, exact receipt/reload binding, conservative default refusal before second simulated generation, and source drift specifically during repair. Final candidate `6132320374ace15822071dbf139d14a4d4b54e19` / tree `1c74a25df1578621ab6e9453f4b3cf14827bd515` passes1270 full tests in128.755s and bounded five-role HTTP simulation in4.011s. Owned runtime reaped, isolated state removed, installed fixture source/configuration preserved and no owned test processes remain. Independent initial4-method/3hash review passed; its stale-docstring correction is included in the final candidate. Earlier initial-candidate integration is superseded by the final pinned result.

No Desktop Commander call, private-network probe, installed update/restart, task/schedule change, real model/download, paid resource or external send/publication occurred. Native access/source/configuration/model acceptance and useful job, QA quality, owner-approved package, distribution, checkout, observed payment and delivery remain separate. All21 policy-heavy stage floors and the integrated bounded policy/final-QA protocol remain open; no useful installed agent, continuous uptime or sale is claimed.

## WATCHDOG syntax-repair saved milestone

[PR #80](https://github.com/rileyman211/AI-Agent-Farm/pull/80) merged as `134f03b5615da14b74f11c982fafdff076604485`; tree `adea4d205340cbd6b4007e256c39efee445aa413` exactly equals independently reviewed head `fd113e404446c684f1fdb10040a6c09cbb8178e3`. All3core files match final1270-test candidate `6132320374ace15822071dbf139d14a4d4b54e19`. Exact head/base and zero hosted statuses/checks/reviews were inspected; normal merge rules were enforced without Actions dispatch or artifact upload. The one reviewer checked final source/CP/audit and actual evidence, with native/model/context/customer limits intact and no blockers.

Continuation `codex/ultron-eng054-next-20261025` starts from verified main. Pending remote calls are empty, owned clean candidate worktrees removed and test sessions collected; owned children/reaping/state cleanup and installed fixture preservation are verified in the pinned report. Routine postmerge metadata remains local. No PC/native/SSH/Commander probe, installed source/task/model/power change, other hourly lane, publication or payment was activated. Existing requested native reports are awaited without repeat questions or polls. The remaining bounded semantic policy/final-QA protocol, all21 default context-heavy floors, actual installed useful agent and offer approval/distribution/checkout/payment/delivery gates stay open.

## Legacy repaired QA proof upgrade acceptance

ENG-055 closes a persisted-proof gap left by ENG-054: on main `134f03b5615da14b74f11c982fafdff076604485`, an earlier compact JSON-repaired PASS still passes current_proof after source upgrade, so it can reach owner approval or shipping without fresh semantic QA. Final7-method fixture against the exact preceding source reproduces13 assertions/0errors. This is synthetic engine/state/file evidence, not a real-model verdict.

Full-context WATCHDOG syntax recovery now writes host-owned json_repair_context_version integer1 into its physical review receipt. Saved steps recording JSON repair require that exact marker before approval/shipping. Missing/bool/string/zero markers and malformed repair-history metadata fail closed; ordinary unrepaired QA proof keeps its existing contract. Existing current-content, source/policy and host-file checks remain intact. Independent review found falsey metadata was being normalized to an empty dict; final code defaults only absent metadata and tests None/list/bool/number/string refusal. Actual restart/reload proof and prior-approved shipping refusal were independently checked.

Final41focused PASS12.567s; exact frozen candidate `ec7e74a9b056e866ae0908b38c94b782d50b7970` / tree `dd408d21e7567250f3c13722b0f571ffd3f41145` passes1273 full tests in122.626s and bounded five-role HTTP simulation in4.026s, with runtime reaped, isolated state removed, installed fixture preserved and no owned children remaining. Four core files match independently approved hashes. Initial1272 integration predates the falsey-history fix and is superseded. Logs stay local under /workspace/ultron-test-results/legacy-qa-repair-proof/.

Source changes remain reviewed/verified locally on the existing continuation branch for the next batched meaningful backup; HEAD/main still `134f03b5615da14b74f11c982fafdff076604485`. No GitHub mutation/Actions/artifact upload, Commander/PC probe, native install/restart, new automation, model/download/context growth, publication or sale occurred. Current private VPN is unconfigured and TCP grants empty; The user now reports sshd Running; host pin/login, private transport and PC runtime remain unverified. Do not reinstall SSH. The user requested connection requirements; a joined PowerShell check first failed, then corrected output confirmed sshd Running but printed no FreeGB values. A one-line Windows identity/public host key/listener check was delivered; the private-network setup question remains pending. All21 context-heavy floors and useful-model/native/customer/commercial gates remain open.

## Deferred legacy-QA source integration

ENG-055's four previously reviewed implementation files exactly match frozen `ec7e74a9b056e866ae0908b38c94b782d50b7970`. The deferred canonical backup integrates this substantive repair, not another metadata-only hourly checkpoint. Actual cached pinned evidence is1273PASS/122.626s plus bounded HTTP4.026s with owned runtime/state cleanup and installed fixture preservation. A new independent source review ran7targeted methods PASS1.710s and verified all4hashes; no blocker. No source change justifies another full regression/simulation run, so those are not repeated.

Current native direction is the documented local Codex handoff in the Windows desktop app, with actual installed path/source/config/activity/model acceptance still pending. The user supplied sshdRunning, identity and a public host key/listener; no cloud authentication or local session is verified. Superseded requests to hunt for cloud VPN controls must not be repeated. All21 default context-heavy stage floors and physical useful-model/customer/approval/distribution/checkout/payment/delivery gates remain open. No Commander call, PC probe, native update/restart or automation/publication/spend occurred.

## Legacy-QA canonical integration saved milestone

[PR #81](https://github.com/rileyman211/AI-Agent-Farm/pull/81) merged as `86c04523bd3d5125869a66bfc4381f259f7f4611`; exact tree `f52fad75277694d97ca693918e3b0ad924880e89` matches independently reviewed head `d3f3d9897b3151cbd4ceaff01ffafd201747346b` and all4core hashes match frozen1273-test candidate `ec7e74a9b056e866ae0908b38c94b782d50b7970`. Existing41focused/1273full/HTTP cleanup evidence was reused; new independent7targeted1.710s plus exact official head/CP/audit review passed. Normal merge rules and exact head/base/status/checks/reviews were inspected; no Actions dispatch/artifact upload. This closes the deferred substantive source integration, not a new native or commercial gate.

Continuation `codex/ultron-eng055-next-20261026` starts from verified main. Pending remote calls are empty, no active session or new test process remains, and postmerge metadata stays local. The local Codex handoff is the current native route and still requires actual native source/config/activity/model proof; cloud SSH remains unauthenticated. All21 default context-heavy stage floors and useful mission/customer/channel/checkout/payment/delivery/uptime acceptance remain open. No new automation, PC/Commander call or installed restart occurred.

## Ollama response identity acceptance

ENG-056 reproduces a concrete model-eligibility gap on main `86c04523bd3d5125869a66bfc4381f259f7f4611`: a request checked against qwen3:8b accepts a complete response declaring different-model:latest and records qwen3:8b as its model. The local no-network before.json fixture proves acceptance/mislabeling with37input+11output observed tokens. Final four-method tests against exact preceding source produce13failures plus5missing-new-receipt-field errors; these are not native/model experiments.

Ollama generation now compares a supplied response model with the selected/check-eligible tag, case-sensitively with only implicit:latest normalization. Present invalid/mismatched identities raise ProviderResultRejected before action parsing or writes/QA, preserving observed usage and admission. Rejected mismatches record the observed tag; invalid supplied labels become unknown. Durable usage receipts contain bounded requested/observed model/status facts. Old endpoints omitting model retain compatibility with explicit RESPONSE_MODEL_MISSING/unverified status and the legacy requested routing label. A matching tag is not an atomic digest, tokenizer/retention or usefulness proof.

Four new methods cover exact/alias/mismatch/case/invalid/missing branches and actual intake/QA engine rejection, no writes/approval,48observed tokens and admission/identity after reload. The engine fixture deliberately uses a small prompt to isolate identity, without claiming that oversized dynamic QA fits. Final55focused PASS1.498s. Frozen candidate `7c4578cf050c9624b5a429862da5fec8655ec0b3` / tree `3070a1f6a03c5a0ca3ed015836fccb8fedbebdc4` passes1277regression tests in116.396s plus bounded five-role HTTP simulation in3.575s; runtime reaped, isolated state removed, installed fixture preserved and owned process count0. Independent actual-source/four-hash review and4targeted methods0.243s passed with no blockers.

Four core changes remain reviewed and verified locally for a batched backup; canonical HEAD/main remains `86c04523bd3d5125869a66bfc4381f259f7f4611`. Checkpoint/audit stay local and no remote mutation, Actions dispatch, Commander/PC probe, installed restart, new automation, model download/context/concurrency growth, external send/publication or sale occurred. All21 default policy-heavy context floors and native installation/real useful model mission/owner-approved package/distribution/checkout/payment/delivery gates remain open. Native progress still follows the documented local Codex handoff, without repeating SSH/VPN-menu questions.

## Deferred Ollama response-identity source integration

ENG-056's four implementation files exactly match frozen `7c4578cf050c9624b5a429862da5fec8655ec0b3`. The deferred canonical backup integrates this substantive guard, not a metadata-only hourly checkpoint. Actual cached pinned evidence is55focused/1277full PASS116.396s plus bounded HTTP3.575s with owned runtime/state cleanup and installed fixture preservation. No implementation byte changed, so full regression/simulation are not repeated. A distinct reviewer checks actual source/hashes/evidence and exact official head before merge.

Supplied wrong/invalid response tags must reject before action parsing, writes or QA while retaining observed usage/admission and durable identity facts. Missing tags remain explicit unverified legacy compatibility; matching tags do not prove atomic digest identity, input retention or workflow eligibility. The engine identity test's small prompt does not certify oversized QA. All21 default policy-heavy floors, native adoption/real useful model/QA/package and approved channel/checkout/payment/delivery remain open. No Commander call, PC probe, installed restart, new automation, external send/publication or spend occurs. Native acceptance still uses the documented local Codex handoff; no repeated SSH/VPN-menu requests.

## Ollama response-identity canonical integration saved milestone

[PR #82](https://github.com/rileyman211/AI-Agent-Farm/pull/82) merged as `5795737da4a7561f30d287dcb49ae29160aa5185`; exact tree `3b0e4031f0ba00a5277a26803b61dbda0e91e997` matches independently reviewed head `c409a5a2fedebd8c45a13a982558bcb467ad86e5` and all4core hashes match frozen1277-test candidate `7c4578cf050c9624b5a429862da5fec8655ec0b3`. Existing55focused/1277full116.396s/HTTP3.575 cleanup evidence was reused; new independent4targeted0.226s plus exact official head/CP/audit review passed. Normal merge rules and exact head/base/status/checks/reviews were inspected; no Actions dispatch/artifact upload. This closes deferred source integration, not a new native, real-model or commercial gate.

Continuation `codex/ultron-eng056-next-20261026` starts from verified main. Pending remote calls are empty, no active engineering session or newly owned test process remains, and postmerge metadata stays local. The local Codex handoff still requires actual native source/config/activity/model acceptance; cloud SSH remains unauthenticated. Missing response identity is unverified compatibility, not proof of model identity. All21 default context-heavy floors and useful mission/customer/channel/checkout/payment/delivery/uptime gates remain open. No PC/Commander call, installed restart or automation change occurred.


## Unambiguous Ollama eligibility metadata

ENG-057 reproduces a runtime/terminal-inspector inconsistency on main `5795737da4a7561f30d287dcb49ae29160aa5185`: duplicate4096/8192 capacity metadata is healthy, accepts generation and records8192, while the terminal inspector refuses duplicate fields. Final4-method tests against exact preceding source reproduce11assertion failures/0errors. Concrete before/after synthetic loopback facts are saved under /workspace/ultron-test-results/unambiguous-model-metadata/. No real model was called.

The provider now strictly decodes both tag inventory and selected-model metadata. Duplicate fields at any nesting level (including escaped-equivalent keys), nonfinite constants and non-object roots refuse before eligibility/generation; no last-value-wins facts reach admission. The actual engine records a sanitized durable context refusal with0usage/provider calls/writes and no intake output. Valid metadata and configured limits remain unchanged. Final49focused checks PASS2.143s; independent actual-source/3hash review and16capacity methods PASS0.338s have no blockers. Frozen candidate `2b7b1c6acd62ce43a477a8240322a60f52914f11` / tree `c2619e5ac5fd7de5dd76c03f91b0c10ab5af2e81` passes1281full tests in119.803s and bounded five-role HTTP simulation. Owned runtime reaped, simulation state removed, installed fixture source/config preserved and no owned children remain.

The3core files are reviewed/verified locally on the existing continuation for the next substantive canonical backup; HEAD/main remains PR82. Pending remote calls are empty and no engineering session remains active. No GitHub mutation/Actions/upload, Commander/PC probe, installed restart, new automation, real-model/download/context/concurrency growth, send/publication or sale occurred. All21 default context-heavy floors, native acceptance, useful real-model mission/QA/package and owner-approved offer/distribution/checkout/payment/delivery gates remain open. The local Codex handoff remains the native route without repeated SSH/VPN questions.

## Deferred unambiguous metadata source integration

ENG-057 canonical backup integrates the3 core files matching frozen `2b7b1c6acd62ce43a477a8240322a60f52914f11`. Cached49focused/1281full119.803s/HTTP3.6s evidence includes owned runtime cleanup and installed fixture preservation. Source bytes are unchanged; no repeated broad suite or simulation. A distinct reviewer checks actual source/evidence, four targeted methods and exact official head/CP/audit before merge.

Contradictory metadata must refuse before eligibility or generation; tag/capacity metadata remains server-advertised, not atomic identity, hardware, tokenizer retention or useful output. All21 default context-heavy floors, native source/config/model acceptance, representative real-model mission/physical QA/package and owner-approved channel/checkout/payment/delivery remain open. No PC/Commander/native restart, model/context/concurrency growth, new automation, external send/publication or spend. Native acceptance still uses the local Codex handoff without repeated SSH/VPN-menu requests.

## Unambiguous metadata canonical integration saved milestone

[PR #83](https://github.com/rileyman211/AI-Agent-Farm/pull/83) merged as `8f75579bd3ddf04602506400b81f084a34269231`; tree `85c97a36656b732569bfe10650a448911299eece` exactly matches independently reviewed head `6ba483e61950854209abef06120d834456f17c0c`. All3 core hashes match frozen1281-test candidate `2b7b1c6acd62ce43a477a8240322a60f52914f11`. Existing49focused/1281full119.803s/HTTP3.6s cleanup evidence was reused; new independent4targeted0.090s plus exact official head/CP/audit review passed. Exact head/base and zero hosted statuses/checks/reviews were inspected; normal expected-head merge rules were enforced without Actions dispatch or artifact upload. This closes deferred substantive source integration, not native operation or a useful model/customer gate.

Continuation `codex/ultron-eng057-next-20261026` starts from verified main. Pending remote calls are empty, no active engineering session remains and postmerge metadata stays local. No implementation changed or broad suite was repeated. All21 default context-heavy floors, actual native source/config/model acceptance, representative useful mission/physical QA/package and owner-approved distribution/checkout/payment/delivery remain open. No Commander/PC probe, installed restart, other hourly automation or commercial action occurred. Existing local Codex native handoff remains pending without repeated SSH/VPN requests.


## Existing offer ZIP extraction-metadata acceptance

ENG-058 reproduces a concrete package gate on main `8f75579bd3ddf04602506400b81f084a34269231`: existing promo-copy review validation and CLI report success after a required sample file is marked as a Unix symlink. The bytes remain unchanged but do not describe an ordinary extractable buyer file. Final4-method tests on exact preceding source produce13assertion failures/0errors. Actual before/after ZIP/CLI receipts are local under /workspace/ultron-test-results/offer-review-zip-metadata/. This is package engineering evidence, not a model/customer verdict.

The offline validator now requires regular supported member metadata and agreement between central and local headers: exact names,flags,codec,CRC and sizes; no local/central extras,encrypted/data-descriptor profiles,links/special types or DOSdirectory/volume flags. Member content is read within expected source size and compared byte for byte. An independent review found that the initial central-only patch still accepted a local-only Unicode Path override; final actual-byte tests close that correction. Some Python versions already reject central Unicode-path aliases through the inventory gate, and that preexisting behavior is not counted as a newly reproduced hole. Initial candidate evidence is superseded.

Frozen final candidate `04eb4efeb3b88d2bfbb375bcf01088db4f53d03c` / tree `19f9ca5fbb66bcafbadba84c1ef99f9e543fe62f` passes36focused checks in5.795s. Independent final3hash/source review and13builder methods PASS0.439s reproduced the local-header correction with no blockers. Original REVIEW_PACKET.zip remains11205bytes with SHA256 `f6c06459d28cdec800764e12302dd611ded2de373eaac4567e5ceeab5a874130`, verifies read-only and keeps every commercial gate false. Rejected fixtures also remain unchanged. Runtime/config/workflow/provider bytes are unchanged, so broad suite/simulation were not repeated; prior1281-test evidence remains attached to preceding canonical source.

The3core files remain reviewed/verified locally on the existing continuation for a substantive canonical backup. Checkpoint and ledger are read back; pending remote calls are empty and no active session remains. No GitHub mutation/Actions/upload,PC/Commander probe,installed update/restart,model call/download/context growth,new automation,publication/payment or sale occurred. Native/source/model,all21 context-heavy floors,representative useful mission/QA and owner-approved package/channel/checkout/payment/delivery gates remain separate. Existing requested native handoff remains quiet.

## Deferred offer-ZIP metadata source integration

ENG-058 canonical backup integrates3core files exactly matching frozen `04eb4efeb3b88d2bfbb375bcf01088db4f53d03c`. Cached36focused5.795s, actual ZIP/CLI refusal and original11205byte packet preservation evidence is reused; source bytes are unchanged. No broad runtime suite or simulation rerun is warranted for this offline-only validator. A distinct reviewer checks actual source/hashes/evidence, four targeted methods and exact official head/CP/audit before merge.

Both local and central ZIP metadata must describe supported ordinary files with matching names,flags,codec,CRC and sizes. The original owner-review ZIP remains valid with every commercial gate false. Native/source/model acceptance,all21 default context-heavy floors,representative useful mission/physical QA and approved distribution/checkout/payment/delivery remain separate. No PC/Commander/native restart,model/context/concurrency growth,new automation,external publication/send or spend occurs. Native acceptance still uses the saved local Codex handoff without repeated SSH/VPN questions.

## Offer-ZIP metadata canonical integration saved milestone

[PR #84](https://github.com/rileyman211/AI-Agent-Farm/pull/84) merged as `e02fb38ab70c7b9ca262b305031ad66a9f9fae88`; tree `25855eac7aec0e2eaf40474f76eed4a0f18049c5` exactly equals independently reviewed head `355a6a4f3cfd33c28b359d0b207582074612e476`. All3core hashes match frozen `04eb4efeb3b88d2bfbb375bcf01088db4f53d03c`. Existing36focused5.795s and actual ZIP/CLI/originalpacket receipts were reused; new independent4targeted0.123s plus exact official head/CP/audit review passed with no blockers. Exact head/base and zero hosted statuses/checks/reviews were inspected; normal expected-head merge rules were enforced without Actions dispatch or artifact upload. This integrates the substantive offline validator repair without a new runtime/native/customer claim.

Original owner-review ZIP remains11205bytes/SHA256f6c06459d28cdec800764e12302dd611ded2de373eaac4567e5ceeab5a874130 with every commercial gate false. Continuation `codex/ultron-eng058-next-20261026` starts from verified main. Pending remote calls are empty, no active engineering session remains and postmerge metadata stays local. Prior1281full-test evidence remains on preceding PR83 source; no broad suite/simulation was repeated or relabeled. All21 context-heavy floors,native source/config/model acceptance,useful real-model mission/QA/package and owner-approved distribution/checkout/payment/delivery remain separate. No PC/Commander probe,installed restart,other hourly automation or commercial action occurred; existing local Codex handoff remains pending without repeated SSH/VPN questions.


## Bounded offline partial-QA findings collection

ENG-059 closes one mechanical prerequisite of the remaining bounded-QA bridge. Canonical `e02fb38ab70c7b9ca262b305031ad66a9f9fae88` exports exact partial-context request candidates but has no executable findings collector; before.json records that missing capability, not a fabricated regression count. The new offline collector verifies the exact current packet and each proposal request/prompt/binding,checks sources again after reads,and emits only revision proposals,incomplete proposals or required-final-semantic-review status. It cannot create an engine QA receipt,semantic PASS,provider-execution proof or owner approval.

Strict exact JSON fields,duplicate/nonfinite rejection,outcome consistency,flat ordinary response paths,16KiB/member and1MiB total limits bound imports. Unknown/nested/aliased files and stale/replayed bindings refuse. CLI reads only and returns sanitized error kinds without response bodies. Coverage and response hashes are recomputed after process restart. This is a read snapshot,not an OS fence against a concurrent filesystem editor. No provider was called.

Frozen final candidate `0a108cf7f44b882e98bf6d987ef5aaaae7eb1c36` / tree `8f74e7c9d9aa432543fca12a6a1ebc79f1822801` passes27focused checks in3.062s; independent7collector methods PASS1.739s and actual3hash/source review have no blockers. The existing56-request packet is reused unchanged (inventory SHA256 `9fc90095375fafad6a96e2daafa66ffb31473b4d19cbf02dad7c0f5ca6473000`,max6805UTF8bytes versus6912allowance). Actual empty-input CLI report remains INCOMPLETE_PROPOSALS with0responses/56missing. A separately labeled script-created56NO_FINDINGS acceptance fixture yields only REQUIRES_FINAL_SEMANTIC_REVIEW; all runtime/semantic/provider-execution/owner flags remain false. These synthetic responses are not real model work or QA.

The3core files remain reviewed/verified locally for a substantive canonical backup. Runtime/provider/policy/workflow/config/offer/exporter bytes are unchanged; broad suite and HTTP simulation were not repeated or relabeled. Checkpoint is read back,pending remote calls empty,no active session or owned test process remains. Mechanical collection does not supply missing mission/source evidence,resolve fragmented-rule dependencies or cross-file consistency,or integrate attempt/revision/cancellation/usage/final QA proof. All21 default context-heavy floors,native acceptance,useful real-model mission and owner-approved package/channel/checkout/payment/delivery remain open. No GitHub/Actions/PC/Commander/native restart,model/download/context growth,new automation,external publication/send or spend occurred. Existing native handoff stays quiet.

## Deferred offline findings collector source integration

ENG-059 canonical backup integrates3core files exactly matching frozen `0a108cf7f44b882e98bf6d987ef5aaaae7eb1c36`. Cached27focused3.062s and actual/synthetic CLI reports are reused without source changes; no broad suite or HTTP simulation rerun. A distinct reviewer checks actual source/hashes/evidence,seven targeted methods and exact official head/CP/audit before merge. The before receipt records absent collector capability,not a failed prior regression count.

The collector imports untrusted offline findings proposals and cannot create runtime review proof,semantic PASS,provider-execution proof or owner approval. Actual collection remains0responses/56missing; script-constructed complete56NO_FINDINGS coverage still requires final semantic review. The saved56packet remains unchanged,max6805versus6912conservative input allowance. Full mission/source handoff,rule dependencies,cross-file consistency,attempt/revision/drift/cancellation/usage and final QA integration remain required. All21 context-heavy floors,native/model usefulness and owner-approved package/channel/checkout/payment/delivery stay open. No PC/Commander/native restart,model/context growth,new automation,external send/publication or spend occurs; existing native handoff remains quiet.

## Offline findings collector canonical integration saved milestone

[PR #85](https://github.com/rileyman211/AI-Agent-Farm/pull/85) merged as `c1be8d6221d981b66026bcef4c1450debb8507bc`; tree `af2b2e23c3e6be587979b6438649e560467fe464` exactly equals independently reviewed head `56701b9913bddad4d2903c879ed0c7e048108bc1`. All3core hashes match frozen `0a108cf7f44b882e98bf6d987ef5aaaae7eb1c36`. Existing27focused3.062s and actual/synthetic CLI reports were reused; new independent7targeted1.877s plus exact official head/CP/audit review passed with no blockers. Exact head/base and zero hosted statuses/checks/reviews were inspected; normal expected-head merge rules were enforced without Actions dispatch or artifact upload.

This is canonical offline mechanical proposal collection,not runtime semantic aggregation or observed provider execution. Actual0responses/56missing remains incomplete; explicitly script-created56NO_FINDINGS coverage still requires final semantic review. All runtime/semantic/provider-execution/owner flags stay false. Saved56request packet remains unchanged,max6805versus6912default allowance. Full mission/source handoff,rule dependencies,cross-file consistency and runtime attempt/revision/drift/cancellation/usage/final-proof integration remain required.

Continuation `codex/ultron-eng059-next-20261026` starts from verified main. Pending remote calls are empty,no active engineering session remains,and postmerge metadata stays local. No broad suite/simulation was repeated or relabeled. All21 context-heavy floors,native acceptance,useful real-model mission/physical QA/package and owner-approved channel/checkout/payment/delivery remain open. No PC/Commander probe,installed restart,other hourly automation or commercial action occurred; existing local Codex native handoff stays quiet.


## Durable host provider-call timing

ENG-060 reproduces an evidence gap on main `c1be8d6221d981b66026bcef4c1450debb8507bc`: actual-engine synthetic returned input/output usage is durable but has no per-provider host elapsed duration. Final6methods on exact preceding source produce5assertion failures/0errors; the no-result refusal contract already passes. before.json and actual-clock after.json are local under /workspace/ultron-test-results/provider-call-timing/. No real model was called.

The runner now samples monotonic_ns immediately around provider.generate and persists elapsed_ns with each observed returned usage record,independently for every repair/follow-up. Provider-supplied timing fields cannot set that per-call host receipt. Rejected observed results,postcall policy refusal,cancellation and budget checks retain returned facts before effects; errors without observed results invent no generation or zero-token call. Old/missing timing remains unknown. The interval includes metadata checks,transport and provider-native tool lifecycle,while excluding post-call policy verification,host persistence and actions; it is not model-only inference,TTFT,throughput or native capacity/quality proof.

Frozen candidate `b6c2d459b620d05f28d8baf9030069ca6b1e3a73` / tree `5991e70170a6d623787c9041ba02fc066837937d` passes62focused checks in4.532s. Independent final4hash/source and timing/pipeline review has no blockers; receipt records exact final targeted results. Exact pinned source passes1298full tests in126.001s and bounded five-role HTTP simulation in3.978s; owned runtime reaped,isolated state removed,installed fixture source/config preserved and no owned children remain. Initial pinned1298 integration exposed a preexisting asynchronous test-wait race. A barrier fixture reproduces it on preceding source; the waiter now reads committed state under the existing lock. Production approval behavior is unchanged. Initial failed integration is superseded by this final pinned result. This full run is justified by shared result/usage/cancellation persistence and resolving that failed check,not native/model usefulness.

The4core files remain reviewed/verified locally on the existing continuation for a substantive canonical backup. Checkpoint/ledger read back,pending remote calls empty,no active session. No GitHub/Actions/upload,PC/Commander probe,installed update/restart,real-model/download/context/concurrency growth,new automation,external publication/send,payment or sale occurred. All21 default context-heavy floors,native acceptance,representative useful real-model mission/physical QA and owner-approved package/channel/checkout/payment/delivery stay open. Existing native handoff remains quiet.

## Agent final-file contract revision and current readiness

ENG-061 responds to the user request to revise the agents. On prior reviewed ENG060candidate `b6c2d459b620d05f28d8baf9030069ca6b1e3a73`, existing service-offer VECTOR received none of the7final required output paths. Final actual-prompt receipt receives7/7 via trusted QA metadata; FORGE receives the same exact file/provenance/source-review contract. The final contract is stage guidance,not permission to perform later stages or owner approval. A synthetic real-engine fixture creates a physical plan and2declared outputs,passes physical QA and stopsAWAITING_APPROVAL; no real model ran. Four methods on the preceding reviewed source reproduce4assertion failures/0errors.

The same compact contract contributes to shared readiness/mission floors before acquisition and actual prompt delivery. Initial redundant globalpromptwording would add1unrelated refusal and was removed; conditional-only guidance preserves the exact26blocked stage set before/after. This is a necessary-floor assessment,not a semantic audit of all workflows,and supersedes the older21count for current readiness. Role write grants,tool authority,QA,owner approval and SHIPPING fences are unchanged; no model/context/concurrency increase. Existing56offline WATCHDOG requests remain byte-exact/unexecuted.

Final frozen `913b230396822c77631c661a641920c233a593ee` / tree `95c73e8fe90efb3f20b47f8b591fd1377793d12e` includes the pending ENG060timing repair and7reviewed core files.34focused PASS0.831s; independent28related checks PASS0.611s and7hash review no blockers. Exact final source passes1302full tests in119.059s and bounded HTTP simulation in3.54s,with owned children reaped,isolated state removed and installed fixture preserved. Initialcandidate1302integration is superseded by this final conditional-only source.

Fresh PC evidence is separate: the user said SSH/local Codex setup; one expressly requested read-only Commander device list reportsRileysOffline. This chat still executes in cloud/Linux; VPNfalse/TCPgrantsempty and no authenticated PC command has run. A fresh SSHendpoint question remains pending. Verified official guidance for a local Codex folder/terminal was delivered; opening a cloud chat on the PC does not migrate its executor. No live PC source/config/runtime,active job,model or schedule was changed.

The existing continuation is reused for one combined substantive canonical backup; exact official head/CP/audit review still precedes merge. Full model/context eligibility,native acceptance,representative useful output and owner-approved publication/checkout/payment/delivery remain open. No email/Slack/publication/spend or other hourly automation was activated.

## Agent file-contract and provider timing canonical integration saved milestone

[PR #86](https://github.com/rileyman211/AI-Agent-Farm/pull/86) merged as `a9fe799d640fed78e4587850ebe290bd7ddb749a`; tree `e1be28c3bf562104e83b4946413e9f4077fae02d` exactly equals independently reviewed head `729d1d48f14fc3dc68b1d9988e5762fe639dba71`. All7core hashes match frozen `913b230396822c77631c661a641920c233a593ee`. Final34focused0.831s, independent28related0.611s plus exact official head/CP/audit review passed. Final pinned cloud regression1302PASS119.059s and bounded5role HTTP simulation3.54s passed; owned children/temp were reaped/removed and installed fixture source/config preserved. Exact head/base and zero hosted statuses/check runs/reviews were inspected; normal expected-head squash rules enforced,without Actions dispatch or artifact upload.

VECTOR/FORGE now receive final QA output names/provenance/source-review requirements only where explicitly declared,within current stage scope. Identical rendered bytes count in shared necessary context floors. Synthetic physical plan plus2outputs and QA reaches owner-approval pending; it is not useful real-model output or approved fulfillment. ENG060 host timing remains provider.generate wall duration,not model-only latency,TTFT or throughput. Current necessary-floor comparison is26 blocked stages before and after with zero newly blocked; historical21 count is superseded,not a semantic workflow audit. Model context/concurrency/defaults did not grow.

Continuation `codex/ultron-eng061-next-20261026` starts at verified main. Pending remote calls empty and active engineering session cleared; postmerge bookkeeping remains local. One fresh read-only Commander device check was requested by the user and reported Offline. No PC commands or authenticated SSH/localCodex execution are verified. Actual native source/config/model adoption,useful real-model mission/physical QA/package,and owner-approved distribution/checkout/payment/delivery remain open. No installed restart,startup-task change,other hourly automation or commercial action occurred.

## Delivered runtime startup package prerequisite

ENG-062 reproduces an immediate native-source blocker on canonical `a9fe799d640fed78e4587850ebe290bd7ddb749a`: the unchanged runtime-only guard requires ordinary empty engine/__init__.py,but that file is absent from the Git tree. Existing controller fixtures fabricated it and hid the clean-source failure. Actual require_fence on the canonical checkout raises FileNotFoundError before any runtime request. Three final methods on the exact base produce3assertion failures/0errors for that missing prerequisite.

The repair supplies the tracked ordinary empty initializer and makes the existing controller fixture copy it from delivered source. New checks verify the source fence,one actual owned synthetic child and live-child/config preservation,plus continued rejection of missing/nonempty initializer files. Runtime,autostart-helper and singleton-lock code is unchanged; no safety check is weakened. The new file participates in existing source fingerprints,so older imported source is not certified as current.

Frozen `428587901985882439d33e440b685c4ba58acbf9` / tree `aa7a0fcae286f17901377d5e6ff180f0ab6ae6c4` contains4core files. 72focused checks pass1.761s; independent4hash/source review and11targeted0.301s pass,including actual Git-archive fence inspection. Exact pinned cloud source passes1305regression checks in113.427s and bounded5role HTTP simulation in3.464s,with owned cleanup and installed fixture source/config preserved. An initial focused invocation named2nonexistent test modules and is superseded by the corrected72checks and pinned integration. The registration-readback draft remains outside Git and is not claimed repaired.

The user supplied ZeroTier10.106.230.66:22 and LAN192.168.1.122:22. Current cloud policy has no VPN or TCP grants; no authenticated PC call occurred. No Desktop Commander/browser/window/keyboard/focus operation was made. Native task registration,sign-in/recovery,Ollama/model availability,useful real-model output and all commercial gates remain unverified. Current26necessary blocked floors are prior scoped evidence,not reassessed or semantically closed here. No context/concurrency/model growth, installed update/restart,other hourly automation,external send/publication or spend occurred.

## Startup source prerequisite canonical integration saved milestone

[PR #87](https://github.com/rileyman211/AI-Agent-Farm/pull/87) merged as `f537d543bd29bc7414a560276782179c5be1fc0c`; tree `1f4e3ca6262453a9c56fbb144e0aaee1e48caa08` equals independently reviewed head `5be403a724a6eeadf51d8a9e093108b3ffb9b617`. All4core hashes match frozen `428587901985882439d33e440b685c4ba58acbf9`. 72focused1.761s,independent11targeted0.301s plus actual archive/fence and exact official head/CP/audit review pass. Exact pinned1305regression113.427s and bounded5role HTTP3.464s pass,with owned cleanup and installed fixture preservation. Zero hosted statuses/check runs/reviews and exact head/base were inspected; expected-head normal squash rules enforced,without Actions dispatch or artifact upload.

The clean source now supplies the actual empty package initializer required by its unchanged startup fence; fixtures no longer manufacture it. This closes one source/package startup blocker, not Windows registration,sign-in/recovery,Ollama availability,model usefulness or24/7 operation. Registration-readback source acceptance remains deferred. Current26necessary blocked stage floors are prior scoped evidence,not reassessed or semantically closed.

Continuation `codex/ultron-eng062-next-20261026` starts from verified main; pending remote calls empty,no active engineering session remains,and postmerge metadata stays local. User-supplied private SSH endpoints are recorded but this cloud environment has no configured VPN/TCP route; no PC authentication or native command is verified. No desktop/window/keyboard/focus operation occurred. Installed jobs/config/source, startup/power settings,model/context/concurrency and other hourly/business lanes were untouched. Useful real-model mission/QA/package and approved channel/checkout/payment/delivery gates remain open.

## Native operation only: local terminal bridge

Latest user directive pauses further cloud engineering in favor of actual installed ULTRON operation. Fresh21:45UTC device metadata reports RileysOffline; environment spec301 still has VPNfalse and no TCPgrants. Previously supplied SSH endpoints are sufficient identity/address observations but no authenticated route is established. One device metadata read occurred in this followup,no PC/desktop/window/keyboard/focus command. Existing Windows chat-control start shortcut launches cmd.exe /c start and is excluded from the background-only handoff. Use the existing local Codex terminal in the installedF:source; its availability is not yet verified. MissingCLI must be reported specifically,not another SSH-install/IP-discovery loop. Native source/config/activity/model acceptance and actual runtime health/usefulness remain required; PR87/source tests are not installation proof.

## Background-only terminal startup acceptance

ENG-063 addresses one source blocker to background native operation on canonical `f537d543bd29bc7414a560276782179c5be1fc0c`: explicit terminal start used cmd.exe /c start and legacyBAT launchers that could open a browser or start unrelated sidecars. Eight final methods on exact prior source reproduce14assertion failures/0errors. The fixture captures old launch intent; no actual PC focus action or model call is made.

Cold start now loads the existing runtime-only guard by trusted source path,requires explicit existing OLLAMA_MODEL,and uses its detached direct-runtime child. Healthy existing hosts need no new model. Busy/unknown listeners,maintenance and live children are preserved; timeout never kills/retries a live runtime. Context/concurrency/config/paused lanes remain unchanged. No legacyBAT,cmd/start,browser, sidecar,dependency installer or force-restart path is invoked. Runtime/guard/lock code is byte-unchanged.

Independent review found that initial source honored ULTRON_PORT for startup but health stayed8765, and the test parent deadline could kill its wrapper before owner cleanup. Final code validates ASCII port1..65535 and pins HTTP127.0.0.1 consistently. The isolatedCLI uses that real endpoint selection; its internal2.5s bound is below12s parent,and healthy/forced-timeout cases verify live-child preservation followed by owner cleanup/reap. An earlier fixture endpoint bug caused1timeout/owned orphan117535, which was explicitly terminated; no native process was affected.

Final frozen `d822c329d444ec9a8b44b4aadd662b5f02b714cf` / tree `04b7c6a5a2abac2e19b16a181447d2766a5d4b20` contains3core files. 37focused PASS3.700s and independent16targeted PASS3.603s/3hash/source review have no blockers. Exact pinned final source passes1313regression checks in131.787s plus bounded5role HTTP in3.864s,with owned cleanup and installed fixture preservation. Initial1312candidate is superseded,not final evidence. Current26necessary blocked floors are prior scoped evidence,not reassessed or semantically closed.

This is a directly relevant source exception to the saved general cloud-work pause. It neither stops nor identifies the user's currently reported PC input loop. Actual Windows focus/task/startup/runtime, model usefulness and commercial acceptance remain unverified. No Desktop Commander/device poll, PC/browser/keyboard/window/focus command,installed update/restart,other hourly automation,model/context growth,external publication/send or spend occurred. Native handoff remains pending after source integration.
