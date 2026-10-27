# Runtime-only Windows autostart

`tools/runtime_autostart.py` provides a source-owned local Ollama runtime guard,
separate from Vacation mode, Desktop Commander and GitHub polling. It makes no
business-schedule, approval, outreach or model-download request. Existing enabled
runtime features still follow installed configuration, which must be reviewed
before native operation. It does not certify a useful real-model job or a sale.

From reviewed, adopted source, use an explicitly selected existing local model:

```powershell
python -I -B .\tools\runtime_autostart.py install --model qwen3:8b --keep-awake
```

This registers one `ULTRON Runtime` task for the current interactive user at
**sign-in**, with unlimited execution duration, single-instance policy and
bounded Task Scheduler failure retries. It does not start a host immediately,
run as SYSTEM, store a Windows password or configure a pre-login Windows service.
An identical owned task is reused; a changed/user-owned task refuses replacement.
Registration is noninteractive and never uses forced overwrite. Task Scheduler
execution/permissions still require native Windows acceptance.

Installation reports success only after querying the stored task and comparing
the owned task-contract fields, including the selected model, user, paths,
sign-in trigger and availability settings. Matching existing tasks carry the
same `task_contract_readback_verified: true` field. Schema defaults already
handled by the contract parser may be omitted by Windows.

If registration is acknowledged but readback fails, times out, is malformed or
differs, the CLI exits1 with `UNVERIFIED_AFTER_REGISTRATION`. The task may exist;
the installer does not retry registration, overwrite, delete or run it. Inspect
the actual task before retrying. Raw returned task XML and scheduler errors are
not exported. Readback verifies stored contract fields at that observation;
it does not prove future execution, native recovery, model usefulness or uptime.

The delivered source must include the ordinary, empty `engine/__init__.py`.
The guard checks that file before importing runtime code, along with the pinned
singleton helper and executable maintenance fence. Do not invent the file only
in a test fixture, omit it from a source package, or weaken the check to accept
initializer code. Clean-source acceptance covers this package prerequisite;
it does not verify Windows task registration, sign-in execution or availability.

Run explicitly now, after native source/configuration and active-job checks:

```powershell
python -I -B .\tools\runtime_autostart.py run --model qwen3:8b --keep-awake
```

The guard holds its own OS singleton, requires the reviewed runtime maintenance
fence, and preserves any live listener or owned live child even if HTTP is slow.
Unknown listener probes hold startup. After its owned runtime exits it is reaped
and retried on the next60second guard cycle; maintenance markers hold new starts.
Controller exit contains no runtime terminate/kill command. Native Task Scheduler
process-tree behavior and restart recovery remain separate Windows acceptance.
The child uses local Ollama and the explicitly supplied model. Context/output
limits, physical concurrency, model storage and configuration files are preserved.
Ollama's own service/model availability and the current26context-heavy stage floors still
need acceptance; the guard does not install/start Ollama or expand model capacity.

`--keep-awake` requests Windows idle-sleep prevention only while the guard runs,
then releases that request; it does not change global power settings or prevent
manual sleep/shutdown. The PC must be powered on, signed in and available for
this sign-in configuration. Chat closure is independent of the local process.
No24/7 availability is established by registration, a PID or a logical role count.

Runtime stdout/stderr remains local in data/runtime_autostart.child.log. A prior
log over2MiB rotates at a new launch; this is not a hard cap during a live process.
The source/path checks are cooperative, not an atomic hostile-filesystem sandbox.
The pending native task list, source adoption, SSH/private route and observed
autostart/recovery remain required before installed/continuous operation is claimed.
