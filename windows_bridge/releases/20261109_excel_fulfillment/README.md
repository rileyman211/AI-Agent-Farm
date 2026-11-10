# Fixed Excel fulfillment bridge release

Installed on Riley's Windows host on November 9, 2026. This directory preserves the exact bridge code and deterministic Excel scripts for recovery and review. The installer is a one-time guarded upgrade from the documented v2.2.1 hashes; **do not rerun it on the already upgraded bridge**.

The bridge accepts only `ULTRON_JOB_V1` with `{"kind":"excel_fulfillment"}` for this route. It binds the numeric issue ID to `intake/issue-<ID>.csv`, calls a fixed Python producer and independent verifier, then writes a local receipt. Issue bodies cannot supply a shell command, path or model prompt. The no-replay state file is created before execution.

The first complete GitHub-to-Windows run was [issue #146](https://github.com/rileyman211/AI-Agent-Farm/issues/146): synthetic input, fixed Python job, physical ZIP, local receipt, bridge report, and separate verifier exit 0. A previous backup is at `F:\Documents\Ultron\_tools\GitHubBridge\backup-bridge-fulfillment-20261109_234643`.

`Upgrade-Bridge-Fulfillment.ps1` checks the exact v2.2.1 baseline, candidate hashes, absence of active jobs, isolated tests, backup, stop/restart and rollback. The tested local run produced 15/15 candidate and 15/15 installed tests passing. It does not authorize customer intake, publication, payments or merging PR #133.
