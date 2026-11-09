# ULTRON 2.0 — Artifact reliability integration (review branch)

Status: SOURCE-ONLY / UNDEPLOYED. This is reviewable source work, not native Windows acceptance or successful real-model customer deliverables.

## Changes included

- engine/artifact_contracts.py: host-owned, phase-specific file maps for the largest historical QA/revision failure workflows; producer stages are explicit.
- engine/runner.py: before WATCHDOG provider inference, check required file presence, nonempty contents, JSON syntax and minimal keys. Return specific defects to the responsible earlier producing stage under existing revision limits. Repeated identical failures fail closed. Never fabricate WATCHDOG inspection or PASS.
- engine/provider_context.py: count the artifact stage hint in conservative local-model context floors. Never silently enlarge context.
- engine/providers.py and engine/ollama_structured.py: opt-in schema-constrained local Ollama action envelopes. Default remains native format=json; activate only after independent Qwen canaries with ULTRON_OLLAMA_OUTPUT_FORMAT=schema.
- engine/runner.py: optional abbreviated prior-stage text for non-WATCHDOG roles only with ULTRON_COMPACT_UPSTREAM=1. Default behavior unchanged; pinned policies, provenance, semantic review and physical files are preserved.
- tools/ultron_diagnose.py: bounded, read-only failed-mission evidence report without external calls or model usage.
- tests/test_artifact_preflight.py and tests/test_artifact_preflight_integration.py: pure and engine-level regression tests for the new barriers.

## Not included

- No Windows deployment, runtime restart, local-scout schedule changes, live database mutation, publication, outreach or payments.
- No changes to C02 HOLD, uncertain external-action reconciliation, trusted evidence recording, or human approval.
- No claim that schema-valid JSON means commercially correct output.
- No proof that Qwen 3 8B can write the existing passive-income factory's ten long customer files in one model response. A separate chunked-production milestone is still required.

## Required acceptance before promotion

1. On a clean authorized checkout, run: python -m unittest tests.test_artifact_preflight tests.test_artifact_preflight_integration -v
2. Run focused workflow/provider/C02 tests and the repository's documented full test suite; review all failures without loosening safety checks.
3. Confirm the branch matches the target installed source; preserve local modifications, credentials, input data and held jobs.
4. On Windows verify exact source hashes, listeners, current jobs, and backup. Never restart a live runtime with an active or uncertain mission.
5. Test a staged copy with external actions and schedules off, local manual mission, physical outputs and independent host QA.
6. Promote only verified bytes with rollback. Restart one runtime, verify health, then enable approved local roles. Keep intentionally paused buyer scout and cloud schedules unchanged unless separately selected.
7. Compare identical fixture tasks before activating optional schema and compact-context flags.

Read-only diagnostic after safe source staging:
python tools/ultron_diagnose.py --root F:\Documents\Ultron\ULTRON_CURRENT\src

## Windows access blocker (October 31, 2026)

Remote device Rileys was Offline. Remote Desktop Commander also reported remote_calls_left_pct 0, so connecting the device may not enable further remote tool calls until the provider makes them available. Official setup: https://github.com/desktop-commander/remote-desktop-commander/blob/main/docs/SETUP.md. An existing Windows user can restart the authenticated local remote process with the documented command npx @wonderwhy-er/desktop-commander@latest remote; keep its terminal process alive and do not create duplicate sessions.

## Unverified acceptance

- Exact installed Windows source and running-process state.
- Regression tests of this branch, real local Qwen schema behavior and context/quality benchmarks.
- Live C02 crash-recovery acceptance and no-duplicate side effects.
- Fully useful business artifacts, release approvals, publication or payments.
