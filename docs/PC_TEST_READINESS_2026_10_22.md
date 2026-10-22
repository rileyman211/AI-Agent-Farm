# ULTRON PC test readiness — 22 October 2026

The current engine can complete the isolated simulation path. The next step is a
Windows test from a separate current source folder, followed by a small real
Ollama request. Installed Windows acceptance and unattended live operation remain
open. This audit inspected base revision `af0460c` and the local fixes listed below.
Use the branch containing this document for the PC checks; these fixes have not
been deployed to the PC.

The owner reports 32 GB DDR5 RAM and an AMD card with more than 20 GB VRAM. That
is ample nominal capacity for the intended 8B model; the exact card, driver,
Ollama GPU backend and inference speed still need observation. Desktop Commander
reported the PC offline, so its installed files, shortcuts and model inventory
could not be inspected. The latest build has not yet been tried on that PC.

## What actually needs setup

| Item | Finding and next action |
| --- | --- |
| Current source | Test a complete current checkout/extraction in a separate folder. The previously recorded installation is `F:\Documents\Ultron\ULTRON_CURRENT\src`; its revision is unknown. Do not overlay a new ZIP onto its state/config. |
| Python | Python 3.10+ is required; this cloud baseline uses 3.12. Install dependencies into the same interpreter used to run ULTRON. |
| Document libraries | All seven distributions in `requirements.txt` are needed for full acceptance. The existing `doctor` checks only reportlab, PyMuPDF and Pillow; the new `tools/pc_readiness.py` imports all seven. The canonical live launcher checks dependencies but does not install them. |
| Ollama | Local service on `127.0.0.1:11434`, with **`qwen3:8b`** installed. The live launcher neither installs Ollama nor downloads the model. Its model-inventory check does not prove a successful generation. |
| AMD acceleration | After a local generation, inspect `ollama ps` while the model is loaded. Its processor report should show GPU use. CPU fallback, an unsupported card/backend or a driver issue could make the 150-second provider timeout relevant despite sufficient nominal memory. |
| Ports/state | Preserve an existing listener on 8765. The disposable smoke uses another port and fresh state. An interrupted `data/update_transaction.json` intentionally blocks startup until verified recovery. |
| Windows regression prerequisites | Use a writable local filesystem with symlink support; Windows Developer Mode/symlink privilege is needed by several artifact/updater fixtures. Git enables the ancestry acceptance tests; those tests skip when Git is absent. Neither is an extra model requirement. |
| Environment | `runtime.py` does **not** automatically load `.env`. The supported live PowerShell launcher sets provider variables explicitly. The example file's `llama3.2` entry is not the intended swarm model. |

## Startup and test blockers repaired in this change

1. **Python-only fallback was broken.** PowerShell unwraps a function's
   one-element return into a string. The launcher indexed that string and tried
   to execute `p` instead of `python`. `@(Resolve-Python)` preserves command
   tokens as an array. The regression executes the source function with real
   single-command and command-plus-argument interpreters under PowerShell 7 on
   Linux. Native Windows PowerShell/CMD acceptance is still required.
2. **A full-suite cleanup race was reproduced.** The original 903-test run
   returned one error in `RevenueEngineTests.tearDown`: its temporary directory
   was removed while an auto worker was still saving files. Teardown now pauses
   future stages and joins the worker before cleanup. No production workflow
   behavior or assertion was weakened.
3. **The smoke child could not be stopped on Windows.** Windows
   `Popen.send_signal(SIGINT)` is unsupported. The harness now terminates and
   reaps its own disposable child on Windows. A real subprocess exercises that
   cleanup branch in the cloud; an actual Windows smoke remains the next test.

## Runtime defects still open

These were reproduced with synthetic local fixtures, without model/provider calls.
They do not prevent the bounded simulation acceptance test from running.

| Defect | Observed result | Implication |
| --- | --- | --- |
| ENG-024: cancellation during generation | Cancel was requested while a provider was blocked. After release, the stage wrote `intelligence/late_cancel.md`, became COMPLETE and advanced to `route`; mission status was PAUSED with cancellation still set. | A cancel request does not yet fence the returned result and every subsequent host effect. Repair before unattended work. |
| ENG-024: active StarNet stream deadline | A mocked stream returned a terminal event at 50 seconds under a 30-second deadline. It was accepted with zero stop requests. | The outer-loop deadline does not cover an active stream. This affects StarNet; the canonical direct-Ollama launcher bypasses StarNet. |
| ENG-025: failed-generation usage | A provider returned 120 observed tokens against a 100-token stage limit. The mission failed before writing, but step, mission and global token counters all remained zero. | Failure paths lose observed usage; budget/retry accounting needs repair. |
| Context capacity | A valid 16-file synthetic QA workspace produced a 126,047-character prompt containing 21,707 whitespace-separated words. The launcher fixes Ollama context to 8,192 tokens. | Large jobs can exceed model capacity. Host request-delivery proof does not establish provider retention. Exact Qwen tokenization/retention has not been tested. Keep the first live mission small; then add model-aware context admission/splitting. |

The configured 152 workers are logical identities; physical mission concurrency
defaults to two. Begin real-model acceptance with one request/mission at a time.
The roles and queue run only while the runtime process remains alive; an hourly
engineering schedule is not permanent hosting.

External Gmail draft/payment handoffs also require separately verified workers,
accounts and real receipts. They are not prerequisites for engine tests. See
[connector contracts](CONNECTOR_SETTLEMENT_CONTRACTS.md). Full semantic acceptance
of all specialized lanes remains separate from the generic five-role smoke.

## Tomorrow's sequence — 23 October

Run these from the **separate current source folder** in PowerShell. If `py` is
unavailable, use `python` in its place consistently.

```powershell
py -3 --version
py -3 -m pip install -r requirements.txt
py -3 tools\pc_readiness.py --mode simulation
py -3 tools\cloud_runtime_smoke.py
```

The smoke should return `ok: true`, all five roles, `runtime_reaped: true` and
`temporary_state_removed: true`. It disables automatic business lanes in its
temporary copy, strips application credentials, blocks non-loopback Python
networking, exercises approval and builds a local verified ZIP. It does not need
Ollama or a GPU.

Then run the full local regression launcher:

```powershell
.\run_tests_windows.bat
```

This prepares and validates the generated buyer ZIP before discovering tests.
Keep its exit result/log; passing tests may include expected fail-closed cases,
not successful real-model business outputs.

For the model/hardware check, start the installed Ollama application, then:

```powershell
ollama list
# Only if qwen3:8b is absent; this is an explicit model download:
ollama pull qwen3:8b
py -3 tools\pc_readiness.py --mode ollama
```

Make one synthetic structured request through ULTRON's actual provider class:

```powershell
$env:OLLAMA_MODEL = 'qwen3:8b'
$env:OLLAMA_URL = 'http://127.0.0.1:11434/api/generate'
@'
import json
from engine.providers import OllamaProvider
provider = OllamaProvider()
result = provider.generate(
    'Return exactly one JSON object with summary equal to ULTRON_LOCAL_MODEL_OK '
    'and writes equal to an empty array. No other text.',
    context={'model': 'qwen3:8b'},
)
payload = json.loads(result.text)
assert payload.get('summary') == 'ULTRON_LOCAL_MODEL_OK', payload
assert payload.get('writes') == [], payload
print({'ok': True, 'input_tokens': result.input_tokens,
       'output_tokens': result.output_tokens, 'provider': result.metadata})
'@ | py -3 -
ollama ps
```

This calls the local model without starting the runtime, scheduling business
work or writing mission files. Record generation time, GPU/CPU allocation, valid
JSON and observed token counts. It proves a small provider round trip; a real
five-role job remains the next acceptance step.

Only after those checks, prepare the copied test configuration for a small live
mission: disable demand-monitor bootstraps, autonomous prospect refill and warm
launch seeds there. A plain fresh `ULTRON_START_WINDOWS.bat` / live runtime can
initialize business queues from shipped defaults; it is not an empty sandbox.
The current one-click/live chain also starts a hidden read-only Gmail observer.
Use [the source entrypoint map](LOCAL_LAUNCHER_SAFETY.md) when deliberately starting
a runtime. Retired repair/resume BATs intentionally exit 2. Old ZIP installations
still need verified offline source/protocol migration before the updater will run.

## Evidence

- Initial integration run: 903 tests, one temporary-directory cleanup error;
  the failing case passed on focused rerun before the fix.
- Initial disposable smoke: all five roles, QA revision, approval and verified
  local packaging passed in 3.74 seconds; child and temporary state removed.
- All root PowerShell files parsed successfully with PowerShell 7.6.7 on Linux.
- The exact source Python-dispatch function reproduced the scalar-command bug;
  the new regression passes with the fix.
- Readiness functional checks cover correct/missing local model inventory,
  all dependency imports, no execution of inspected runtime source, unchanged
  fixture bytes and preservation/refusal of an update transaction marker.
- Cancellation, usage, active-stream and context probes are saved locally in
  `/workspace/ultron-test-results/pc-readiness-probes.json` with their script.
- Final integration: **905 tests passed in 61.836 seconds**, including the
  PowerShell dispatch regression; no tests were skipped in this cloud run.
- Final disposable smoke: all eight checks and all five roles passed in 6.867
  seconds, with its child reaped and temporary state removed. Python compilation,
  frontend JavaScript syntax, relative documentation links and whitespace checks
  passed.

No native Windows execution, installed update, live model call, external send,
publication, payment or new business job was performed during this audit.
