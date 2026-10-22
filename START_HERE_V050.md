# START HERE — ULTRON Windows source entrypoints

The current priority is ULTRON engineering with isolated cloud tests. See the
[completion audit](docs/ULTRON_COMPLETION_AUDIT.md) and
[local launcher and maintenance safety](docs/LOCAL_LAUNCHER_SAFETY.md) for verified
behavior, retired commands and remaining installation acceptance.

For PC acceptance, use the [22 October readiness audit and test sequence](docs/PC_TEST_READINESS_2026_10_22.md).
`py -3 tools\pc_readiness.py` checks prerequisites without starting a runtime or model.

## Explicit live start from a prepared folder

`ULTRON_ONE_CLICK_WINDOWS.bat` checks that `runtime.py` and
`ULTRON_LIVE_WINDOWS.bat` exist, creates a local `data` folder when needed, then
calls the live starter. It operates in the extracted source folder. It does not
discover or migrate another installation.

The live starter launches the existing read-only Gmail observer helper and invokes
`launch_local_ollama_farm_windows.ps1`. That script requires Python 3.10+ and a
reachable local Ollama with `qwen3:8b`, runs local doctor/backup checks, and starts
the runtime. Its normal listener guard preserves an existing runtime.
`ULTRON_FORCE_RESTART=1` explicitly bypasses that preservation guard; engineering
must verify active jobs and recovery before any restart.

`ULTRON_UPGRADE_WINDOWS.bat` is a compatibility alias to the same starter.
`ULTRON_START_WINDOWS.bat` is the simulation entrypoint.

## Existing installation maintenance

The separate `ULTRON_GET_LATEST_WINDOWS.bat` / `ULTRON_GET_LATEST_PYTHON.py` update
path now acquires the runtime lock and requires stopped, idle durable state. It
preserves local configuration/checkpoints, validates application changes, and
leaves the runtime stopped. An interrupted update blocks startup until recovery
finishes. It never stops processes, requeues work or starts a runtime.

Updates require a compatible maintenance protocol, verified source baseline and
local Git revision history. Older installations without these prerequisites are
blocked pending a verified offline migration. Config defaults and maintenance
control files need separate reconciliation; they are preserved during ordinary
application updates. See the [maintenance guide](docs/LOCAL_LAUNCHER_SAFETY.md).
These changes have cloud fixture acceptance, not installed Windows verification.

Obsolete model/repair scripts, the parallel PowerShell updater and the StarNet roster-migration CLI now refuse
without changes. Their notices link the [current path map](docs/LOCAL_LAUNCHER_SAFETY.md).

## Acceptance boundary

Cloud tests verify source contracts, isolated CLI refusal and simulated runtime
orchestration. Native CMD/PowerShell execution, installed shortcuts, real-model
quality, external account access, payment, delivery and continuous hosting require
separate evidence. Starting a runtime does not authorize external sends,
publication, spending or other gated actions.
