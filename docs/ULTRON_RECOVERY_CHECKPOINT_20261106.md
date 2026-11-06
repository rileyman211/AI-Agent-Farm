# ULTRON recovery checkpoint — 2026-11-06

## Why this exists
The owner abruptly shut down the Windows PC during the live ULTRON repair session and explicitly asked that current work be preserved for an exact resume. This checkpoint is durable documentation; it is not an assertion that Windows is currently running.

## Verified before shutdown
- Private GitHub repo: `rileyman211/AI-Agent-Farm`.
- Draft pull request #133 (`ultron/revenue-execution-20261106`) contains source-only route-card validation, task routing, gate evaluation, package preflight, reporting and tests. Do **not** call this merged or installed.
- Windows GitHub Bridge **v2.2.1** was installed at `F:\Documents\Ultron\_tools\GitHubBridge` and its 12 Python unit tests passed on Windows. After final installation, SHA-256 `bridge.py` = `a3be4b9030d40f942853f2ede7eb2ab7fdb5fcda54532e398f84fee0fe5d01db`; `trusted_jobs.py` = `61a352c0c488507e2363a8dd1304172a7b0f014926f414f567a23eb595ce664e`. A backup exists at `F:\Documents\Ultron\_tools\GitHubBridge\backup-bridge-v21-20261106_031349`. Do not reinstall/rebuild without checking actual post-reboot state.
- GitHub Issues #132 and #134 each ran a **fixed allowlisted native PowerShell command** through the Windows bridge, reporting one tool execution, zero failures, and real proof-file metadata. Local files were independently opened and validated. Both contained `ULTRON_POWERSHELL_PROBE_OK` with 27 bytes and SHA-256 `2d35e7cb932d4835ba2e32bb3185b1db5d2a1fff966ea62be10dc3aa842c0835`. Their states remain `RETURNED_REQUIRES_REVIEW` (do not replay).
- Last observed bridge poller state before shutdown was `Running`. **It is now unknown until the PC is back on.** Do not assume active status or continuous uptime.
- Previously failed Issue #126 returned text only from Qwen; never replay or count as successful Excel output.
- Existing local dev checkout: `F:\Documents\Ultron\ULTRON_REPAIR_DEV_20261102\source` contains **uncommitted/untracked files**, including `engine/data_cleaning.py` and `tests/test_data_cleaning.py`. Do not reset/clean/overwrite it. The older local data-cleaning implementation drops rows by ID even when different; its local test file contains an invalid f-string.

## What's preserved in this checkpoint
- `tools/native_excel_pilot.py`: new synthetic-only, no-network, fixed-purpose Excel/CSV service demo builder. It creates 168 synthetic input rows; removes 10 exact duplicates; places 16 conflicting rows into review; produces 142 clean rows; builds XLSX with literal zero-padded string IDs, change log, README, SHA-256 manifest, verified buyer ZIP, and no-replay output folder. Does NOT touch production or customer data.
- `tests/test_native_excel_pilot.py`: 3 focused tests, including reconciliation, conflict preservation, artifact creation and no-replay. **All 3 passed in the current isolated environment** on 2026-11-06. The builder is now verified to exist unchanged on the GitHub development branch, and the branch test file is functionally equivalent; neither file has been deployed or executed on the Windows PC.
- Offline Excel/CSV, PDF/DOCX, and existing restaurant Etsy-kit demonstration ZIP packages; these do not establish Windows product production or paid orders.
- Reviewed fixed bridge v2.2.1 ZIP, combined release ZIP, machine-readable older five-gate snapshot. The old five-gate JSON predates two native Windows proof runs and must be reconciled before reporting current acceptance.
- SHA-256 file manifest is in `FILE_HASH_MANIFEST.json`.

## Exactly where the work paused
We have finished the Excel builder and 3 focused tests, backed up the source and tests to the persistent Library, and verified that the identical builder (plus a functionally equivalent test module) is already committed on development branch `ultron/revenue-execution-20261106`. The next step is to safely stage an approved, fixed allowlisted Windows **product** execution. **No native Windows Excel product execution has been demonstrated**; the bridge currently allows a fixed probe, not arbitrary task code.

## Resume procedure — in strict order
1. **First check** after PC reboot: verify power/temperature stability, Windows login, Bridge scheduled task and service health, and the current `bridge.py`/`trusted_jobs.py` SHA-256 values. If the bridge is running, leave it running. Do not run old overnight guardian tasks or multiple concurrent Qwen models.
2. Compare actual Issue #132/#134 state and proof files before ever authorizing any new issue; do not replay old job identities. GitHub reports are durable but need independent local evidence for new tests.
3. Pull/review persisted `tools/native_excel_pilot.py` and `tests/test_native_excel_pilot.py` from PR #133's dev branch or the Library backup, **without overwriting** uncommitted developer files.
4. Run focused tests on a unique scratch workspace with the Python 3.12 runtime and available workbook library. Verify 3/3 pass, inspect buyer ZIP and XLSX, preserve exact source hashes and row reconciliation. The source is preserved in the GitHub development branch but not yet a bridge allowlisted task.
5. Add the **smallest fixed allowlist route** in `trusted_jobs.py` for the reviewed Excel builder, bind numeric issue ID to a unique path, enforce permission/bytes/exit-code/QA/no-replay, and run offline negative/positive tests on Windows. Keep GitHub issue payloads as static task kind identifiers—never raw Python/PowerShell.
6. Only after code review and guarded installation, dispatch one new unique labeled issue for native Excel production. Independently verify real Windows artifacts, 168=10+16+142 reconciliation, leading-zero IDs, buyer ZIP contents, QA, and exact hashes. Do not confuse the older isolated demo with the Windows run.
7. Next do PDF native production using a similarly constrained renderer and then a human-reviewed Etsy kit. Do not modify live Etsy/Fiverr listings or spend money without explicit authorization. Customer sales are not established.
8. Review and merge draft PR #133 only after proper integration and review; if production changes are needed, stage them separately and test. Keep Qwen use bounded to interpretation/content and deterministic scripts for file creation.

## Safety and current readiness
- Native fixed-command bridge proof **2/2 passed** before shutdown (Gate 1 for bridge command execution; not general unrestricted or full ULTRON workflow reliability).
- Excel offline sample **passed**; Windows native Excel product **not yet tested**.
- PDF offline sample **passed**; native PDF **not yet tested**.
- Etsy existing restaurant kit enhanced offline; original Plumbing/Pool/HVAC/General kits not reviewed; creative approval missing.
- No verified paid orders/revenue.
- No Commander monitoring while PC is off. After reboot use minimal one-time diagnosis, otherwise GitHub bridge. No public SSH exposure, no secret leaks.

## Links
- PR #133: https://github.com/rileyman211/AI-Agent-Farm/pull/133
- Fixed bridge verification: https://github.com/rileyman211/AI-Agent-Farm/issues/132
- Second independent proof: https://github.com/rileyman211/AI-Agent-Farm/issues/134
- Bridge repair issue: https://github.com/rileyman211/AI-Agent-Farm/issues/131
- Original failed Excel: https://github.com/rileyman211/AI-Agent-Farm/issues/126
- PDF issue: https://github.com/rileyman211/AI-Agent-Farm/issues/127
- Etsy issue: https://github.com/rileyman211/AI-Agent-Farm/issues/130
