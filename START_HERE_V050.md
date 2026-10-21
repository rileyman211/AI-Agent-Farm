# START HERE — ULTRON Windows source entrypoints

The current priority is ULTRON engineering with isolated cloud tests. See the
[completion audit](docs/ULTRON_COMPLETION_AUDIT.md) and
[local launcher and maintenance safety](docs/LOCAL_LAUNCHER_SAFETY.md) for verified
behavior, retired commands and remaining installation acceptance.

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
path still has active-job and local-configuration preservation gaps tracked as
ENG-021. Routine cloud engineering does not invoke it. Older claims of automatic
installation discovery, full rollback ZIP migration and verified config
preservation do not describe the current one-click script.

Ten obsolete model/repair scripts and the StarNet roster-migration CLI now refuse
without changes. Their notices link the [current path map](docs/LOCAL_LAUNCHER_SAFETY.md).

## Acceptance boundary

Cloud tests verify source contracts, isolated CLI refusal and simulated runtime
orchestration. Native CMD/PowerShell execution, installed shortcuts, real-model
quality, external account access, payment, delivery and continuous hosting require
separate evidence. Starting a runtime does not authorize external sends,
publication, spending or other gated actions.
