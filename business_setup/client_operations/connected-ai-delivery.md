# Draft AI workflow delivery — explicit fictional rehearsal

An existing saved AI/combined project can now reference a reusable closed
configuration, execute nine local component exercises and retain their original
configuration, results and handover steps with a new immutable draft revision.
The implementation reuses intake, model-result validation, owner review,
processing controls and the local fake-destination ledger. It does not create a
second workflow engine or a real client runtime.

**Every provider response, uncertainty flag and owner decision is scripted.**
This tests component behavior, not actual AI classification/grounding quality or
human acceptance. No real provider, CRM, paid usage, customer message, production
deployment or client system is invoked. The business website demo remains
prewritten. Client start, acceptance, training and release remain blocked.

## Configure an existing draft scope

Use a current isolated preview workspace containing a saved project whose scope
is `AI_WORKFLOW` or `WEBSITE_AND_AI`. Select an existing AI deliverable by its
one-based scope index. The selection is explicitly **operator-selected and
unverified**: a generic enquiry rehearsal does not prove that any arbitrary AI
deliverable fits the fixed pattern or has been delivered. Change discovery/
proposal/readiness first if scope needs revision. No actual customer-specific
build or system change is authorized by a local run.

```text
python tools/price_marketing_ai_delivery.py inspect --db PRIVATE_WORKSPACE.sqlite3 --opportunity OPPORTUNITY_ID --deliverable-index AI_DELIVERABLE_INDEX
```

The result contains the exact project revision/hash, deliverable and configuration
template. Save only its `configuration` object to a JSON file you control. Fill
the review owner, manual fallback and training recipient; these are handover
preparation, not evidence of training. Input JSON is limited to 8 KiB; the saved
internal report is limited to 20,000 UTF-8 bytes. Values are plain bounded text, not
instructions to execute. Keep secrets and sensitive/client data out.

```json
{
  "format": "PRICE_AI_DELIVERY_REHEARSAL",
  "version": 1,
  "pattern": "ENQUIRY_TO_OWNER_REVIEW",
  "evidence_mode": "SIMULATED_FIXTURE",
  "provider": "FIXTURE_EXCERPTS",
  "destination": "LOCAL_FAKE",
  "max_attempts": 3,
  "external_actions_enabled": false,
  "review_owner": "Fictional exercise owner",
  "manual_fallback": "Pause new processing, inspect original source and uncertain attempts, then continue manually with the owner.",
  "training_recipient": "Fictional training recipient"
}
```

This fixed pattern cannot accept endpoints, credentials, arbitrary commands,
real provider selection, external action flags or an expanded workflow. The
review-owner value is applied to fixture intake/review and controls; manual
fallback is retained in recovery/handover preparation. Three-attempt controls
remain enforced by the existing components. No JSON field permits sending.

Inspect again with `--configuration YOUR_CONFIGURATION.json`, review the exact
normalized configuration/hash and current project binding, then invoke one run:

```text
python tools/price_marketing_ai_delivery.py run --db PRIVATE_WORKSPACE.sqlite3 --opportunity OPPORTUNITY_ID --deliverable-index AI_DELIVERABLE_INDEX --configuration YOUR_CONFIGURATION.json --project-revision-id EXACT_PROJECT_REVISION_ID --project-sha256 EXACT_PROJECT_SHA256 --configuration-sha256 EXACT_CONFIGURATION_SHA256 --owner "Exercise operator" --run-key LOWERCASE_UUIDV4
```

The command uses new temporary fictional records, so it adds no test leads to
the business workspace. Only nine AI technical rows receive attributed results;
prose scope and website acceptance rows are untouched. Actual failures can be
saved as `FAIL_REPORTED`. Infrastructure/interruption before completion saves no
partial passing report. No automatic retry is performed. Runtime checks remain
active under optimized Python; no provider choice is opened by that mode.

| Case | Local behavior exercised |
| --- | --- |
| Normal | Exact scripted excerpt persists for review; scripted owner decision and explicit fake write yield one receipt. |
| Missing | Missing business/invalid email hold before provider and destination. |
| Conflicting / scope | Scripted `AMBIGUOUS_REQUEST` / `OUT_OF_SCOPE` flags hold for review; no claim of actual model detection. |
| Duplicate | Event/model/completed handoff replay yields one enquiry, fixture call and fake record; conflicting event reuse holds. |
| Opt-out | No fixture inference or destination write; original permission preserved. |
| Outage | Scripted provider failure/manual recovery and fake pre-write outage with explicit retry are visible. |
| Restart | Reopened SQLite retains an interrupted post-write claim; active lease holds; a private exercise clock advances 61 seconds before explicit receipt lookup. This is not native process/time acceptance. |
| Pause | Shared pause survives reopening, owner review remains possible and resume starts nothing. |

The private project panel displays original report/configuration and handover
steps. Opening it performs no inference, fixture run, destination call or
training action. Its JSON is read-only; ordinary project forms/API cannot inject
the internal report or verified flags. Exact completed run-key replay reads the
original result without rerunning. Conflicting reuse, stale project/source,
wrong hashes and concurrent project changes hold the save. Inspect saved history
after a lost acknowledgement before another explicit run.

The saved configuration is a snapshot. Editing its input file does not rewrite
the report. Hashes identify canonical validated JSON (including trimmed text),
not the original file's whitespace/bytes or authenticity. A new planning/source/readiness revision makes prior AI evidence
stale and its reported passes pending current evidence, while original results
stay in history. Re-run explicitly against the newly inspected project/config.
Scope mapping, client acceptance and actual provider/system quality remain open.
There is no durable in-flight rehearsal claim: concurrent CLI runs may repeat
isolated fixture work before the project revision lock chooses one save. Do not
overlap runs. Interrupted rehearsal work is not resumed automatically; inspect
history before another explicit run. Completed exact-key replay runs no tests.

## Handover and remaining acceptance

Review original source/consent and attributed results, practise pause/manual
fallback and uncertain-write reconciliation, and demonstrate private
[backup/new paused restore](connected-recovery.md) with original destination keys.
The recorded checklist does **not** verify that a client attended or completed
training. Source tests and operator notes are not a client signature or results.

For a real delivery, approve exact client scope/price and start authority,
agreement/payment/intake, facts/rights, permitted data/actions, actual source,
provider and destination accounts/access. Verify the selected real provider and
adapter with authorized data and agreed acceptance cases; obtain actual client
training/sign-off and applicable release authority. Keep these gates blocked
until evidence exists. The local fake contract is described in
[connected-destination.md](connected-destination.md).

Current new desktop builds carry this CLI, module and guide with the private
workspace. Previously delivered ZIPs are unchanged. Native Windows testing is
unverified; the recorded remote-control usage limit was not retried. Keep data
outside packages/public assets. No new schedule or continuous agent is created.

Local evidence: [scoped-ai-delivery-local.json](../verification/scoped-ai-delivery-local.json).
Real AI, CRM, publication, payment, buyer demand, client acceptance and measured
outcomes remain unverified. Restaurant/catering is a hypothesis; $1,750/$700 are
illustrative internal estimates, not an approved final AI price.
