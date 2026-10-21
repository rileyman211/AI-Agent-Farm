# Local launcher and maintenance safety

The current ULTRON task is cloud engineering. Local testing does not require Windows,
Ollama, a model download, or starting a business workflow. The hourly engineering
task and mission-driven agent roles do not establish continuously running hosting.

## Current source entrypoints

| Purpose | Source path | Acceptance boundary |
| --- | --- | --- |
| Explicit Windows live start | [ULTRON_ONE_CLICK_WINDOWS.bat](../ULTRON_ONE_CLICK_WINDOWS.bat) → [ULTRON_LIVE_WINDOWS.bat](../ULTRON_LIVE_WINDOWS.bat) → [launch_local_ollama_farm_windows.ps1](../launch_local_ollama_farm_windows.ps1) | The direct launcher selects local `qwen3:8b`, consistent with [swarm policy](../config/swarm.json). It normally preserves an existing listener. No Windows execution or installed shortcuts have been verified by cloud tests. |
| Simulation start | [ULTRON_START_WINDOWS.bat](../ULTRON_START_WINDOWS.bat) | Simulation does not prove live-provider quality or hosting. |
| Installation update | [ULTRON_GET_LATEST_WINDOWS.bat](../ULTRON_GET_LATEST_WINDOWS.bat) → [ULTRON_GET_LATEST_PYTHON.py](../ULTRON_GET_LATEST_PYTHON.py) | Requires further maintenance-safety repair before use against a live or locally customized installation; see below. |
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

Their old paths selected or required `qwen3:1.7b`; several also killed listeners,
pulled/warmed models, rewrote a StarNet roster, or overlaid downloaded code/config.
That behavior conflicts with the current model policy and maintenance requirements.
Changing only the model string would retain the unsafe repair behavior.

The command-line migration in [configure_starnet_ollama_farm.py](../tools/configure_starnet_ollama_farm.py)
is also retired. It refuses before workspace discovery, backup, or writes. Its
historical transformation helpers remain available for compatibility and isolated
fixture tests; they are not part of the current direct-Ollama startup chain.

## Open maintenance bridge

The Python updater currently overlays application/config files before stopping the
runtime, preserves only `connectors.json` explicitly, force-stops the runtime
without an idle check, and invokes recovery even with `--no-start`. Its archive
backup does not make these operations safe for active jobs or newer local policy
and engineering checkpoints. A maintenance protocol, preservation/reconciliation
rules and restart acceptance remain **ENG-021** in the [completion audit](ULTRON_COMPLETION_AUDIT.md).
Do not infer safety from the updater's filename or older installation instructions.

Cloud regression coverage checks the complete literal command grammar of the
retired BAT files and executes the retired Python CLI against synthetic workspaces.
It verifies source refusal and fixture preservation. Native CMD/PowerShell behavior,
installed copies, live provider access and deployment remain separate acceptance.
