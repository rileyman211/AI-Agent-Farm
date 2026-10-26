# Offline service-offer QA request candidates

The existing promo-copy draft packet can now be exported into lossless, bounded
request files. This is a mechanical prerequisite for a future multipart review
protocol. **It does not enable a runtime mission or establish semantic QA.**

From the source checkout, choose a new absolute directory outside the checkout:

```powershell
python -m tools.build_service_offer_qa_requests --output-dir C:\Users\Riley\Ultron-QA-Requests
python -m tools.build_service_offer_qa_requests --output-dir C:\Users\Riley\Ultron-QA-Requests --verify-only
```

The commands use local Python only. They neither contact a provider nor modify
an installed runtime. Existing directories and redirected destinations are
refused. The same commands work with an absolute cloud path on Linux. Do not
assume this directory already exists on the PC or that the PC has this revision.

Each request contains the current WATCHDOG role prompt and trusted QA stage
instructions, one **complete** required offer file, and one explicitly **partial**
policy fragment. Every policy byte is paired with every required output; UTF-8
codepoints are never bisected. The manifest records offsets, source and prompt
hashes, and the exact conservative admission receipt for each composed request.
All prompts must fit the unchanged default allocation before anything is written.
No tokenizer, hardware capacity, provider retention or actual usage is measured.

Verification recomputes the entire expected packet from current source. Missing,
changed or additional request files, altered manifests, workflow/role changes,
policy drift, or reviewed draft changes invalidate the old packet. Verification
can be run after process restart; no remembered in-process coverage is trusted.
These files are request candidates, not durable runtime inspection receipts.

Policy fragments can split a rule and its exception or dependency. Mechanical
byte coverage does not prove that independent fragment findings can be safely
combined. The packet omits dynamic mission evidence, briefs, tool results and
other runtime overhead. It cannot establish factual support, cross-file
consistency, owner approval or buyer usefulness. Its prompts explicitly prohibit
PASS and delivery approval. Do not feed this manifest into approval or shipping.

The runner still requires complete policies on each ordinary provider request,
and its existing one-request physical review proof remains unchanged. The known
21 policy-heavy stage refusals remain open. A later integrated protocol must
supply source evidence, handle rule dependencies and cross-file consistency,
aggregate actual findings fail-closed, bind mission/attempt/revision and all
current bytes, recover safely from cancellation/restart, and retain approval and
shipping fences before any runtime eligibility claim is justified.

## Bounded findings collection

`tools.collect_service_offer_qa_findings` collects **untrusted proposals** for
these exact offline requests. It does not call a provider or create an engine
review receipt. Use one JSON file per response in a flat, existing ordinary
directory: `0001.json` corresponds to `requests/0001.txt` in the packet manifest.

```json
{
  "version": 1,
  "request_path": "requests/0001.txt",
  "binding_sha256": "copy the current manifest binding_sha256",
  "prompt_sha256": "copy this request's prompt_sha256",
  "outcome": "UNKNOWN",
  "findings": [],
  "unknowns": ["This fragment omits the referenced rule exception."]
}
```

The exact keys are required. `FINDINGS` requires at least one finding; it may
also contain unknowns. `UNKNOWN` requires unknowns with no findings.
`NO_FINDINGS` requires both arrays empty. `PASS`, approval fields, contradictory
outcomes, duplicate JSON keys and mismatched bindings are refused. Imported text
does not prove that a model executed, read a request or judged its content.

```powershell
python -m tools.collect_service_offer_qa_findings --packet-dir F:\Ultron-QA-Requests --responses-dir F:\Ultron-QA-Proposals
```

The collector prints a JSON report and writes no source, response or packet
files. Exit 0 means collection succeeded, **never QA PASS**. Missing responses
and unknowns remain `INCOMPLETE_PROPOSALS`; findings produce `REVISION_PROPOSED`.
Even all requests returning `NO_FINDINGS` produces only
`REQUIRES_FINAL_SEMANTIC_REVIEW`. Every report keeps runtime eligibility,
semantic QA, provider-execution verification and owner approval false. A refusal
returns exit 1 with a bounded error kind, without echoing response bodies.

Both before and after reading responses, it revalidates the complete packet
against current policy, workflow, role and offer bytes. Each response binds its
exact request path, prompt hash and packet binding. The report hashes the exact
response bytes read, so a new process can reproduce the collection without
trusting remembered progress. This is a read snapshot, not an OS fence against
a concurrent editor. Unknown files, nested directories and file aliases refuse.
Responses are limited to 16 KiB each and 1 MiB total; findings/unknowns each have
at most eight nonempty strings of at most 2,000 characters.

This closes only mechanical findings collection. The exported prompts still
omit live mission/source evidence, policy fragments can split dependencies, and
cross-file consistency and final semantic judgment remain unresolved. No report
from this collector can satisfy ordinary runtime approval or shipping checks.
