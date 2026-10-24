# Connected enquiry workflow — local intake and model review

This implementation saves an enquiry into a local SQLite database, places it in
a persistent owner-review queue, and records a human decision with audit history.
Intake and processing commands run once and exit. The optional browser review
server stays open until you stop it; it starts no ULTRON jobs or scheduled work.

**Implemented:** durable intake, event deduplication, missing-detail/permission
flags, named owner, review dispositions, stale-review protection and audit history.
Explicit model processing now saves attributed, source-checked extraction proposals
into the same owner-review record. Model processing is never triggered by intake
or by reading the queue.

**Still open:** real-model quality/access acceptance, source/destination
adapters, live account/provider acceptance,
deployment and real client acceptance. Both CLI and local browser review are available.
No customer message can be sent by this module, including after a review decision.

## Try the complete local path

Run these from the complete AI-Agent-Farm checkout using existing Python 3.10+.
Use a separate database for this synthetic example. These commands do not install
anything or call an account/provider:

```text
python tools/price_marketing_enquiries.py --db data/price_marketing_enquiries_demo.sqlite3 ingest --input business_setup/client_operations/connected-enquiry-sample.json
python tools/price_marketing_enquiries.py --db data/price_marketing_enquiries_demo.sqlite3 queue
python tools/price_marketing_enquiries.py --db data/price_marketing_enquiries_demo.sqlite3 show 1
python tools/price_marketing_enquiries.py --db data/price_marketing_enquiries_demo.sqlite3 review 1 --version 1 --disposition READY_FOR_DISCOVERY --owner Riley --note "Synthetic acceptance: ready for a discovery conversation; no message sent."
python tools/price_marketing_enquiries.py --db data/price_marketing_enquiries_demo.sqlite3 show 1
```

The `1` is the ID returned from intake in a new database. Use the returned ID and
latest `version` if you already have records. Repeating the same intake returns
`duplicate: true` and the existing record, without adding a review task or audit
event. It does not reset a completed review. Repeating a review with an old version
fails visibly, so a stale screen cannot overwrite a newer decision.

The database is local operator data. Keep it out of the public website, ZIPs and
GitHub. Its default location is ignored by Git; protect access and retention under
the actual client's agreement before using customer data. This is a single-owner
local workspace, not a deployed, authenticated or multi-client CRM.

## Input and review contracts

- Required routing identity: stable `source` and `event_id`, scoped to that source.
  A future authenticated adapter must assign them; incoming text cannot prove its
  own source identity.
- `contact_permission` and `sensitive_data` must be explicit JSON booleans. Missing
  flags, unsupported fields, control characters and oversized values reject intake.
- Missing business/contact/email/message details and malformed email addresses
  persist as review issues, rather than being silently treated as complete leads.
- `data_kind` is `SYNTHETIC` or `LOCAL_UNVERIFIED`; this local record never proves
  a live connector receipt. The supplied example is fictional and synthetic.
- Exact source/event replays deduplicate transactionally, including simultaneous
  delivery through independent store instances. Different enquiry IDs from the
  same contact remain separate requests.
- Different content under an existing source/event ID raises a conflict. It never
  overwrites the original or silently changes consent. Resolve the conflict with
  the source and operator before any later processing; this slice has no send path.
- Review dispositions: `AWAITING_REVIEW`, `NEEDS_INFORMATION`,
  `READY_FOR_DISCOVERY`, `CLOSED`. These are local operator decisions, not evidence
  of contact, buyer qualification, an agreement, payment, or client acceptance.
- Closed records remain available through `show` or `queue --include-closed`.
- Record and audit writes share one transaction. If either fails, neither advances.
  SQLite contention waits at most five seconds per connection; there is no retry
  loop or automatic external action.

## Open the browser owner-review workspace

From the complete source checkout, use the same database you used for intake:

```text
python tools/price_marketing_review.py --db data/price_marketing_enquiries_demo.sqlite3
```

The launcher opens a private local session at `127.0.0.1:8877`. Keep the terminal
open while using it; press Ctrl+C to stop it. If a browser does not open, use
`--no-browser` and open the private session link printed in that terminal. Keep
that link private. A new server session gets a new token. Another computer's
loopback URL will not open this workspace on your PC.

Without `--db`, the launcher uses `data/price_marketing_enquiries.sqlite3`, matching
the intake CLI's default. A new database starts empty; the UI does not invent
customers or automatically insert demo records. Add the fictional sample using
the earlier intake command if you want a synthetic local demonstration.

The screen provides:

- A searchable queue, with an option to include closed enquiries.
- Original request, contact details, intake issues and contact-permission flags.
- Saved source excerpts, model status, run attribution and explicit simulation labels.
- Owner, next step and decision note, saved with version checks and audit history.
- A reload path after a conflicting or unconfirmed save. Unsaved notes are preserved;
  an uncertain save is never retried automatically.
- Persisted processing pause controls, individual attempt history, and owner-recorded
  manual fallback or permission for a bounded retry.

Choose a record, review its context, enter a next-action note, and select **Save
decision**. This updates the local database. It does not send, process a model,
change a payment, or establish customer acceptance. A browser save has the same
meaning and protections as the CLI `review` action.

The server binds only to loopback, uses a per-session API token, requires a matching
origin for writes, and serves only its three UI assets. Browser data is rendered as
text. This is a local operator tool, not a publicly deployed or multiuser client
portal. The older desktop-preview ZIP does not contain this new server.

## Explicit model processing

The `process` action uses the existing local Ollama adapter at
`http://127.0.0.1:11434/api/generate`, with a 30-second socket timeout and an
explicit model name. It does not download a model, start Ollama, or use a remote
endpoint from the environment. Only run this after choosing an already available,
authorized local model. No real model call was performed in this implementation's
acceptance tests.

For a synthetic record that is still awaiting review, the separate, opt-in action is:

```text
python tools/price_marketing_enquiries.py --db data/price_marketing_enquiries_demo.sqlite3 process 1 --model YOUR_EXISTING_LOCAL_MODEL --allow-local-model
python tools/price_marketing_enquiries.py --db data/price_marketing_enquiries_demo.sqlite3 model-runs 1
python tools/price_marketing_enquiries.py --db data/price_marketing_enquiries_demo.sqlite3 show 1
```

Run processing before the earlier `review` example, or use a fresh synthetic record.
Missing details, absent contact permission and sensitive-data flags hold processing
without calling the provider. This CLI does not enable model processing for
`LOCAL_UNVERIFIED` records; real data requires separate verified authorization and
integration work.

The model selects exact excerpts from the request. Host validation rejects invented
quotes, extra fields, malformed JSON and unsupported uncertainty codes. Excerpts
are customer statements, not independently verified facts. Uncertain or out-of-scope
results remain held for human review. All proposals require a person to review them;
no model result approves a lead or sends a response.

Each enquiry has one logical model run with durable individual attempt history.
Repeating processing returns the existing outcome unless an owner has explicitly
permitted one retry. There are at most three attempts in total. A different
model/request still conflicts; retry permission applies to the exact same request.
Publishing a proposal advances the record version, so review must use
the latest `version`. A human decision made during processing is preserved and the
later model proposal is discarded as stale.

To inspect after an interrupted process, read `model-runs`. To mark expired claims
for manual review, run one bounded recovery action:

```text
python tools/price_marketing_enquiries.py --db data/price_marketing_enquiries_demo.sqlite3 recover-model-runs
```

Recovery records `UNCERTAIN` without retrying inference. This is not a continuously
monitored service; inspection and recovery are explicit actions.

## Pause processing and resolve an interrupted attempt

Use **Model processing** in the browser to pause or allow new processing claims.
Record an owner and reason. The control and its history survive restart. Intake
and owner review remain available while paused. A pause does not cancel a claim
that was already accepted; if its valid result arrives while paused, that result
is held for review. Allowing processing never automatically starts or releases work.

The same control is available through the CLI:

```text
python tools/price_marketing_enquiries.py --db data/price_marketing_enquiries_demo.sqlite3 processing-control
python tools/price_marketing_enquiries.py --db data/price_marketing_enquiries_demo.sqlite3 set-processing --paused true --version 1 --owner Riley --note "Pause processing for an outcome check."
```

Use the current control `version` from the first command; stale changes are rejected.
To allow processing, use `--paused false` with the latest version and a new reason.
Neither command calls a provider.

For a failed or uncertain run, the browser's **Processing recovery** card offers:

- **Continue manually:** record your next action and evidence reference. This
  preserves previous attempt history and prevents this logical run being restarted.
  The enquiry still needs its normal owner-review decision.
- **Permit one retry:** first inspect the actual previous outcome, confirm the prior
  attempt ended and no usable result remains, and record where you checked it.
  This is an operator attestation, not independent provider verification. A timeout
  alone is insufficient evidence. Permission is bound to the exact request, attempt,
  and enquiry version. A subsequent human decision invalidates the permission.

Permission does not invoke inference. The existing explicit `process` command must
be used separately, with the same model and data authorization. A persisted claim
allows only one caller to consume that permission; concurrent callers share the
attempt. Earlier attempts and their authorization remain inspectable. After three
attempts, use the manual fallback. An old late result cannot overwrite a newer claim.

For CLI recovery, read the current run ID, attempt count, request hash and enquiry
version using `model-runs` and `show`. Supply those exact values:

```text
python tools/price_marketing_enquiries.py --db data/price_marketing_enquiries_demo.sqlite3 resolve-model 1 --run-id RUN_ID --attempt ATTEMPT --version RECORD_VERSION --request-sha256 REQUEST_HASH --disposition CONTINUE_MANUALLY --owner Riley --note "Handle the enquiry manually." --evidence "Reference to the checked outcome."
```

For `AUTHORIZE_RETRY`, the additional `--prior-attempt-resolved` flag records the
explicit outcome check. Do not substitute illustrative values or a missing response
for an actual outcome check. These controls do not enable customer sends, accept
payments, authorize new spend, or establish real-model/client acceptance.

## Acceptance evidence and next slice

```text
python -m unittest discover -s tests -p "test_price_marketing_enquir*.py" -v
python -m unittest discover -s tests -p test_price_marketing_review.py -v
node --check frontend/price-marketing-review/review.js
```

The tests use temporary SQLite files and fictional records. They cover restart,
concurrent delivery, event conflicts, missing details, strict permission flags,
interrupted writes, stale review decisions and a separate-process CLI journey.
Provider-contract tests use explicitly named fixture providers and record
`SIMULATED_FIXTURE`; they cover unsupported output, in-flight replay, provider
failure, interrupted completion, stale results and recovery without redispatch.
Passing them establishes local integration behavior, not real-model quality,
live account access or deployment.

Optional browser acceptance, when Playwright and Chromium are already installed:

```text
python tests/price_marketing_review_browser.py
```

It uses fictional records and an explicitly simulated provider, opens a temporary
loopback server, checks desktop/mobile interactions and stale/unconfirmed saves,
captures screenshots under `review_artifacts/price-marketing-owner-review/`, and
stops its server. It performs no real inference or customer communication.

The local intake/model/review/recovery path now has implementation and synthetic
acceptance evidence. Real-model evaluation, selected live source/destination access,
deployment and client sign-off remain open. Continue the independent website-capture
work while those live gates are blocked; do not mark this workflow live or complete.
