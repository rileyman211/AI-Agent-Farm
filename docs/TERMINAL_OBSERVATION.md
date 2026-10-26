# Terminal observation and explicit startup

From a reviewed source checkout, use `python ULTRON_CHAT_CONTROL_WINDOWS.py health --json`
for a small check of the existing loopback runtime. This command reads only
`/api/health`, with a three-second socket timeout, a16KiB response limit and refused
redirects. Only a JSON object with literal `ok: true` is healthy. The command
exports no raw server body, obtains no bootstrap token and launches no process.
The CLI still appends its ordinary local command-history record.

An unavailable, malformed or unhealthy endpoint means `unreachable_or_unhealthy`;
it does not prove that all runtime processes stopped or the computer is idle.
Healthy HTTP is an instantaneous observation, not a liveness lease, verified
agent output, model eligibility, authenticated remote connection or uptime proof.
Socket timeout is an inactivity timeout, not a whole-operation deadline.

Detailed `status`, `approvals`, `logs`, `applications` and `followthrough` require
an existing healthy runtime and never implicitly start it. When health cannot be
verified they return failure before bootstrap or dashboard requests. Their legacy
GET dashboards may reconcile ledgers/queue state; these commands are not idle
checks. `vacation status` can read its local marker without startup/authentication;
the result explicitly distinguishes a possibly stale marker from live health.

`start` remains an explicit operational command. Existing mission/vacation mutation
paths retain their separate behavior and approval boundaries; this repair does not
certify safe native startup, migrate installed files, activate paused lanes, install
SSH or create a GitHub polling task. Native source/active-job and provider/context
acceptance must be established independently before operating the installed host.

Explicit terminal startup now uses the source-owned runtime-only guard rather
than `cmd /c start` or either legacy BAT launcher. Select an already installed,
native-verified local model explicitly through `OLLAMA_MODEL` before a cold start.
An already healthy host needs no new model selection and is preserved.
Both health and startup use the same validated `ULTRON_PORT` (default8765), with
the HTTP host pinned to127.0.0.1. Invalid port configuration refuses before any
request or launch; it cannot turn the local controller into a remote endpoint.

After safe native source/configuration and activity acceptance, an example in the
existing PowerShell terminal is:

```powershell
$env:OLLAMA_MODEL = 'qwen3:8b'
python .\ULTRON_CHAT_CONTROL_WINDOWS.py start --json
```

The guard starts only `runtime.py`, detached with redirected local logs. It keeps
the singleton/maintenance fence and preserves busy/unknown listeners. Context,
physical concurrency, local configuration and paused lanes are unchanged. Legacy
browser/restart flags cannot make this path open a browser, start a sidecar,
install dependencies or kill a listener. Runtime features still follow installed
configuration; review it before native use. A health timeout preserves a live
child and reports uncertainty without retrying or killing it. This one-shot
command does not register startup/recovery or prove useful model operation.

No keyboard or window-focus API is used. Source verification cannot identify or
stop an already running input loop on another PC; deployed behavior still needs
actual Windows acceptance.
