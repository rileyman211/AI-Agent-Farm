# Local destination handoff — synthetic acceptance

This closes the local bridge from a saved owner disposition to a durable intent,
explicit destination write, receipt and reconciliation history. The only adapter
is a separate local SQLite **fake destination**. No CRM account, network endpoint,
customer message, payment, publication or client acceptance is enabled.

The original enquiry must be complete, `SYNTHETIC`, non-sensitive, have follow-up
permission, use a reserved test email and have a current `READY_FOR_DISCOVERY`
owner decision. That disposition permits preparation of this synthetic exercise;
it is **not authority for a real external action**. Actual website enquiries stay
`LOCAL_UNVERIFIED` and cannot be relabelled through this interface.

## Run one explicit exercise

Use a private test workspace initialized by the current isolated preview. Keep
its database, fake destination and any printed JSON outside website assets,
public hosting, source packages and shared folders. They may contain enquiry
content. The fake file has an 8 MiB bound and starts with owner-only POSIX file
permissions. Native Windows permissions/execution remain unverified. Creation
requires non-replacing hardlink publication on the local filesystem; unsupported
filesystems fail without overwriting a target.

The commands below contain placeholders. Select your existing fictional workspace
and reviewed enquiry; use the exact returned IDs, versions, UUID and hashes.
`inspect` runs no inference, destination call, recovery or retry.

```text
python tools/price_marketing_destination.py inspect --db PRIVATE_WORKSPACE.sqlite3 --enquiry ENQUIRY_ID
python tools/price_marketing_destination.py fake-create --fake-db NEW_PRIVATE_FAKE.sqlite3
python tools/price_marketing_destination.py prepare --db PRIVATE_WORKSPACE.sqlite3 --enquiry ENQUIRY_ID --version SOURCE_VERSION --fake-db NEW_PRIVATE_FAKE.sqlite3 --run-key LOWERCASE_UUIDV4 --owner "Exercise owner" --note "Reviewed exact fictional source and local fake intent"
```

Inspect the returned immutable `action`, destination identity, source snapshot,
`action_sha256`, `intent_id` and `revision`. Preparation does not write a fake
record. The action copies only original contact/business/message fields, owner
and enquiry reference. It does not copy model proposals, internal review notes,
prices or sales claims. A changed source/version, opt-out, source hold or shared
processing pause prevents new preparation, dispatch and retry authorization.

```text
python tools/price_marketing_destination.py dispatch --db PRIVATE_WORKSPACE.sqlite3 --intent INTENT_ID --revision CURRENT_INTENT_REVISION --action-sha256 EXACT_ACTION_SHA256 --fake-db NEW_PRIVATE_FAKE.sqlite3 --owner "Exercise owner" --note "Explicit one-shot fake write"
```

There is no background worker, destination browser button, HTTP mutation endpoint
or automatic retry. Opening the private owner view shows saved intents/attempts,
exact hashes, receipts and source staleness. It does not execute the handoff.
Use the existing review launcher and private session link, with the same database.

## Failure, restart and manual fallback

| Saved state | Meaning and permitted next step |
| --- | --- |
| `PREPARED` | Exact local intent recorded; no attempt yet. Explicit dispatch or manual hold. |
| `RUNNING` | Durable claim committed before the fake boundary. Do not overlap it. After its 60-second lease, explicitly reconcile. Expiry alone never authorizes retry. |
| `FAILED_NOT_WRITTEN` | This fake's bounded pre-write outage, with no unresolved earlier logical write. Review evidence and explicitly authorize one retry, or continue manually. |
| `UNCERTAIN` | A write may exist. Inspect/read-only reconcile. No blind dispatch or new key. |
| `RETRY_AUTHORIZED` | Named operator authorized one further explicit attempt; nothing has run yet. Source/pause/hash/revision gates still apply. |
| `APPLIED` | Exact fake receipt matched. Completed replay reads that result; it does not write again. No real business stage is verified. |
| `APPLIED_HELD` | Fake write exists, but source/pause changed before acknowledgement/reconciliation. Keep the receipt and review manually; do not pretend the write was reversed. |
| `MANUAL_REQUIRED` | Owner chose manual handling. Original uncertainty is retained. Manual handling is neither a successful handoff nor authority to duplicate it. |

`dispatch --scenario outage`, `lost-ack` or `crash-after-write` deliberately exercises
fictional failure. `outage` fails before inserting a new fake record; an already
matching fake receipt is returned instead. `lost-ack` commits then returns an
uncertain result. `crash-after-write` exits with code 3 after the fake commit,
leaving the claim `RUNNING`. These are simulated faults, not real CRM observations.

```text
python tools/price_marketing_destination.py reconcile --db PRIVATE_WORKSPACE.sqlite3 --intent INTENT_ID --revision CURRENT_INTENT_REVISION --action-sha256 EXACT_ACTION_SHA256 --fake-db NEW_PRIVATE_FAKE.sqlite3 --owner "Exercise owner" --note "Read-only lookup of exact fake key, content and receipt"
```

Receipt lookup never writes or dispatches. A matched receipt settles the fake
write. `NOT_FOUND_IS_NOT_PROOF_OF_NO_WRITE` retains uncertainty. Only a fresh
observation tied to the same attempt/claim, plus explicit worker-stop attestation,
can authorize an uncertain retry. The attestation is not independently verified.
Retried attempts reuse the original key/action; the fake's transactional key
constraint prevents duplicate local records. At most **three attempts** are
allowed. Old acknowledgements cannot replace a newer/reconciled attempt. An
outage on a later attempt cannot erase an earlier unresolved write.

```text
python tools/price_marketing_destination.py resolve --db PRIVATE_WORKSPACE.sqlite3 --intent INTENT_ID --revision CURRENT_INTENT_REVISION --action-sha256 EXACT_ACTION_SHA256 --disposition AUTHORIZE_RETRY --prior-worker-stopped --evidence "Actual exercise controller evidence reference" --owner "Exercise owner" --note "Reviewed this exact attempt; operator attestation only"
python tools/price_marketing_destination.py resolve --db PRIVATE_WORKSPACE.sqlite3 --intent INTENT_ID --revision CURRENT_INTENT_REVISION --action-sha256 EXACT_ACTION_SHA256 --disposition CONTINUE_MANUALLY --evidence "Manual review reference" --owner "Exercise owner" --note "Keep customer/external action held"
```

Every command requires the latest saved intent revision. A lost CLI acknowledgement
requires inspection of the exact saved key/history before another action. Exact
`prepare` replay returns the existing intent; changed content with that UUID is
rejected. A second key cannot bypass a current, applied or unresolved handoff.
Reads display source staleness without rewriting original intent evidence.

The ledger uses the existing enquiry event table; schema/backup contract is
unchanged. [Workspace backup/new-file restore](connected-recovery.md) preserves
the ledger and restores processing paused. It does **not** back up the separate
fake destination. Preserve that file privately and reconcile its original
identity/key before resuming a restored workspace. A pre-intent backup cannot
recover a later intent/key; do not invent another key to replace missing history.
No exactly-once guarantee for arbitrary external systems or restored divergent
copies is claimed.

## Remaining live acceptance

Select the real source and CRM/destination, verify account access, explicitly
approve permitted data, fields and actions, and provide applicable authority for
that exact external action. A real adapter must prove authentication, stable
idempotency/lookup semantics (or manual uncertainty), field mapping, bounded
timeouts/retries, opt-out, error handling and recovery against the chosen system.
Permitted-data/provider validation and client sign-off remain separate. A fake
receipt, source test, owner note or `REVIEWED_UNSENT` message proves none of those.

The local test evidence is [destination-handoff-local.json](../verification/destination-handoff-local.json).
Real AI, CRM connection, public deployment, payment, buyer demand, client acceptance
and measured business outcomes remain unverified. The restaurant niche and
$1,750 setup/$700 support estimates remain internal hypotheses, not final prices.
