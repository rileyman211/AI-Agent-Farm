# Local launcher and maintenance safety

The current ULTRON task is cloud engineering. Local testing does not require Windows,
Ollama, a model download, or starting a business workflow. The hourly engineering
task and mission-driven agent roles do not establish continuously running hosting.

## Current source entrypoints

| Purpose | Source path | Acceptance boundary |
| --- | --- | --- |
| Explicit Windows live start | [ULTRON_ONE_CLICK_WINDOWS.bat](../ULTRON_ONE_CLICK_WINDOWS.bat) → [ULTRON_LIVE_WINDOWS.bat](../ULTRON_LIVE_WINDOWS.bat) → [launch_local_ollama_farm_windows.ps1](../launch_local_ollama_farm_windows.ps1) | The direct launcher selects local `qwen3:8b`, consistent with [swarm policy](../config/swarm.json). It normally preserves an existing listener. No Windows execution or installed shortcuts have been verified by cloud tests. |
| Simulation start | [ULTRON_START_WINDOWS.bat](../ULTRON_START_WINDOWS.bat) | Simulation does not prove live-provider quality or hosting. |
| Installation update | [ULTRON_GET_LATEST_WINDOWS.bat](../ULTRON_GET_LATEST_WINDOWS.bat) → [ULTRON_GET_LATEST_PYTHON.py](../ULTRON_GET_LATEST_PYTHON.py) | Offline only, shared runtime lock, verified source baseline and revision ancestry required. Local policy/checkpoints remain unchanged. Legacy protocol migration and installed Windows acceptance remain open. |
| Cloud runtime acceptance | [cloud_runtime_smoke.py](../tools/cloud_runtime_smoke.py) | Bounded simulation, isolated state and local HTTP only; child processes and temporary state are removed. |

These are source references, not automatic handoffs. No retired entrypoint runs a
replacement command. Engineering must preserve active jobs, local work and paused
business lanes; neither an old shortcut nor a successful smoke test authorizes a
restart, model download, or business execution.

## Retired model and repair paths

The following historical repair/resume scripts now print a retirement notice and
exit with code **2**. They contain no process, file, configuration, network, model
or launch commands. Environment overrides cannot reactivate their former behavior.

- [ULTRON_COMPLETE_ENGINE_SYNC_AND_RUN.bat](../ULTRON_COMPLETE_ENGINE_SYNC_AND_RUN.bat)
- [ULTRON_SYNC_CONFIG_AND_RESUME.bat](../ULTRON_SYNC_CONFIG_AND_RESUME.bat)
- [ULTRON_FIX_LOCAL_CASH_QUEUE.bat](../ULTRON_FIX_LOCAL_CASH_QUEUE.bat)
- [ULTRON_FORCE_LOCAL_OLLAMA_FARM.bat](../ULTRON_FORCE_LOCAL_OLLAMA_FARM.bat)
- [ULTRON_FIX_COMMANDER_OLLAMA_ROUTE.bat](../ULTRON_FIX_COMMANDER_OLLAMA_ROUTE.bat)
- [ULTRON_FAST_LOCAL_BRAIN_WINDOWS.bat](../ULTRON_FAST_LOCAL_BRAIN_WINDOWS.bat)
- [ULTRON_FAST_LOCAL_BRAIN_WINDOWS_V2.bat](../ULTRON_FAST_LOCAL_BRAIN_WINDOWS_V2.bat)
- [ULTRON_DIRECT_LOCAL_OLLAMA_REPAIR_AND_RUN.bat](../ULTRON_DIRECT_LOCAL_OLLAMA_REPAIR_AND_RUN.bat)
- [ULTRON_RESUME_DIRECT_LOCAL_OLLAMA.bat](../ULTRON_RESUME_DIRECT_LOCAL_OLLAMA.bat)
- [ULTRON_RESUME_AFTER_FONT_FIX.bat](../ULTRON_RESUME_AFTER_FONT_FIX.bat)
- [ULTRON_REPAIR_AND_RUN_WINDOWS.bat](../ULTRON_REPAIR_AND_RUN_WINDOWS.bat)

The first ten paths selected or required `qwen3:1.7b`; several also killed listeners,
pulled/warmed models, rewrote a StarNet roster, or overlaid downloaded code/config.
That behavior conflicts with the current model policy and maintenance requirements.
Changing only the model string would retain the unsafe repair behavior.

The command-line migration in [configure_starnet_ollama_farm.py](../tools/configure_starnet_ollama_farm.py)
is also retired. It refuses before workspace discovery, backup, or writes. Its
historical transformation helpers remain available for compatibility and isolated
fixture tests; they are not part of the current direct-Ollama startup chain.

The parallel [PowerShell updater](../ULTRON_GET_LATEST_WINDOWS.ps1) also refuses
with exit code 2. It cannot bypass the Python maintenance checks. The canonical
BAT does not download a missing updater; its explicit protocol argument makes an
older Python updater refuse before performing work.

## Offline application maintenance

Both normal invocation and `--no-start` leave the runtime stopped. The updater
shares `data/runtime.singleton.lock` with startup, checks listeners and durable
mission/queue activity, and refuses unreadable state. It never stops processes,
requeues jobs or launches a runtime. Startup acquires the same lock before source
capture and execution imports. A durable `data/update_transaction.json` marker
keeps startup blocked after a worker crash releases its OS lock.

An activity file is either known absent or a readable regular file beneath the
configured root. State/queue aliases, hard links, reparse points and unsafe SQLite
WAL/SHM sidecars refuse maintenance. State JSON reads are capped at16MiB and reject
duplicate keys, nonfinite values, missing mission lists, malformed steps and
unknown mission/step states. Unknown/null queue states and orphaned sidecars also
require review. SQLite observations read committed WAL activity in one bounded
read transaction; they do not use an immutable database snapshot. Known absent
activity permits a fresh installation, and paused/held/terminal records remain
unchanged. These cooperative path checks do not fence arbitrary concurrent file
replacement. No process stop or automatic state repair follows a refusal.

The complete `config` directory, engineering checkpoint, `.env`, installation
marker, and mutable artifact/state directories are excluded from the application
overlay. Python updater, canonical updater BAT and runtime-lock/import-control
files are also preserved so a partially applied update cannot replace its own
recovery protocol. Upgrading that protocol requires a separately verified offline
migration. Preserving config does not install or reconcile incoming config defaults.

Application changes require exact commit identity and local Git proof that the
incoming revision descends from the recorded baseline. The first baseline can be
a clean Git checkout; subsequent updates verify `data/application_source_manifest.json`.
Local edits, deleted managed files, unknown collisions, symlinks and uncertain
ancestry block the update. Legacy ZIP installs or runtimes without early lock and
marker support refuse until a verified offline migration establishes those facts.
No such migration has been executed on the user's installation.

The write-ahead transaction stages source and verified backups before replacing
application files. Validation failure restores the prior owned file set and
manifest, removes introduced files, and invalidates affected Python bytecode.
Verified upstream removals are part of the same transaction. Rerunning the updater
after an interrupted update performs recovery first and exits without downloading
or applying another revision. Corrupt backups, conflicting edits or storage
failures retain the marker and block startup for explicit reconciliation; deleting
the marker alone does not constitute recovery. These checks cover cooperative
process maintenance and tested worker crashes, not arbitrary concurrent editors
or power-loss durability.

An explicit `--reconcile-workflows` option can additionally reconcile only
`config/workflows/*.json`. It is off by default. Run the reviewed updater from
a pinned checkout; the preserved older installed updater does not acquire this
option automatically. This is source support, not a verified Windows deployment.

The option reads baseline and incoming defaults from exact local Git objects,
checks revision ancestry and verifies the incoming file inventory and bytes.
Changed definitions are adopted only when the installed file still matches its
verified old default; absent new definitions can be introduced. Local collisions,
edits or deletions that conflict with upstream changes refuse the entire update
before application/configuration writes. Upstream-unchanged local overrides are
preserved and never promoted into source defaults. Recorded workflow baselines
remain separate from application baselines and survive ordinary updates.
Unknown history and upstream removals require separate reconciliation.

Accepted workflow files share the application backup, write-ahead journal and
rollback transaction. Version-2 recovery has an exact workflow-only scope;
checkpoints, activation/pack settings, policies, credentials and other
configuration remain excluded. Permissions also remain excluded unless the
separate role option below is selected. Symlinks, hardlinks and ancestor Windows reparse
points are refused. The transaction retains a compatible recovery interpreter
and lock module under its backup's `workflow_recovery/` directory, with hashes
recorded in the marker. Recovery works after the temporary incoming source is
removed. A changed recovery bundle or newer edited destination keeps startup
fenced instead of overwriting it. Retain the backup and marker until recovery
has completed; an older updater cannot recover a version-2 workflow transaction.

To recover only, use that retained interpreter (or the same reviewed checkout)
with `--root <verified-install-root> --recover-only`. This mode never downloads
or applies another update, including when there is no interrupted marker. It
still requires the maintenance lock and idle runtime/job state. No feature here
starts the runtime, enables a business lane or proves configuration/model/output
compatibility on the user's computer.

`--reconcile-agents` additionally opts in only `config/agents.json`. It uses exact
local Git defaults and a separate `agent_revision`/`agent_files` baseline, which
ordinary application updates preserve. A changed incoming default requires the
installed old default to match exactly; conflicting user edits/deletions refuse
the entire update. Upstream-unchanged overrides remain untouched and never become
source defaults. Incoming bytes must match the pinned Git blob and the current
five-role schema, write directories, host approval denials and SHIPPING network
denial. This file changes role permissions, not model/provider allocation.

The option is off by default and can be combined with `--reconcile-workflows` in
one transaction. Agent changes use a version-3 marker with an exact agent-file
scope, shared backups and the retained compatible recovery interpreter. Older
installed updaters cannot recover version3. Run the reviewed pinned checkout and
retain its recovery bundle; do not replace the installed protocol or start a live
runtime merely to use this option. Activation packs, policies, credentials and
engineering checkpoints remain excluded. Cloud fixtures verify source support;
native installation and configuration acceptance remain separate gates.

Review preserved configuration against the new source requirements before an
explicit start. Existing launch approval and business-action gates still apply.
The source/fixture acceptance and remaining boundaries are recorded under
**ENG-021** in the [completion audit](ULTRON_COMPLETION_AUDIT.md).

Cloud regression coverage checks the complete literal command grammar of the
retired BAT files and executes the retired Python CLI against synthetic workspaces.
It verifies source refusal and fixture preservation. Native CMD/PowerShell behavior,
installed copies, live provider access and deployment remain separate acceptance.
Updater acceptance additionally uses actual SQLite files, OS locks, local Git
history, hard-exit child processes and fresh Python imports after rollback. No
Windows update, network archive download, model/provider call or live restart is
part of those fixtures.


## Terminal-only Windows acceptance

The user requested local PowerShell execution to conserve Desktop Commander
usage. A prepared terminal package verifies its source archive and runs the
complete regression suite plus bounded five-role HTTP simulation in a new
temporary copy. It creates a separate Python environment for free pinned test
dependencies. It reads installed source hashes, mission/job counts and local
health without updating or restarting the installation.

On Windows it also executes only the ten verified retired CMD notice scripts
in that test copy and parses PowerShell source without invoking live launchers.
The disposable smoke runtime uses Windows termination and a bounded kill/wait
fallback; unsupported Unix signals cannot skip cleanup. The package saves
`ULTRON_TEST_SUMMARY.json` and logs below its temporary work directory.

Cloud validation passes 995 tests and the five-role smoke. Native Windows,
installed-copy equality, free dependency bootstrap and live-model behavior are
not inferred from that result; collect the local terminal report before claiming
those acceptance gates. The package never downloads models or starts paid
inference, business workflows, an installed updater or a live runtime.
