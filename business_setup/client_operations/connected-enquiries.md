# Connected enquiry workflow — first implementation

This implementation saves an enquiry into a local SQLite database, places it in
a persistent owner-review queue, and records a human decision with audit history.
It runs once per command and exits. It does not start ULTRON or add a timer.

**Implemented:** durable intake, event deduplication, missing-detail/permission
flags, named owner, review dispositions, stale-review protection and audit history.

**Still open:** model-assisted processing, browser review UI, source/destination
adapters, live account/provider acceptance, operational pause/recovery controls,
deployment and real client acceptance. The CLI is the first review interface.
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

## Acceptance evidence and next slice

```text
python -m unittest discover -s tests -p test_price_marketing_enquiries.py -v
```

The tests use temporary SQLite files and fictional records. They cover restart,
concurrent delivery, event conflicts, missing details, strict permission flags,
interrupted writes, stale review decisions and a separate-process CLI journey.
Passing them establishes local intake/review behavior, not live AI or deployment.

Next: connect a bounded model/provider interface to this persisted record and save
an explicitly attributed extraction/draft for human review. Preserve the original
request, hold unsupported output, and keep provider-fixture evidence separate from
an actual permitted model run.
