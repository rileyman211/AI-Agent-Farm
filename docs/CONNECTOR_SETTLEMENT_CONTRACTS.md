# Connector and settlement contracts

This guide replaces README links to six absent release/handoff documents. It maps the
current implementation; it does not authorize running business lanes or prove a live
connector, a sent message, a payment, or delivery. The active project priority is
[ULTRON engineering](ULTRON_COMPLETION_AUDIT.md).

## Source and evidence map

| Bridge | Source contract | Verification and remaining acceptance |
| --- | --- | --- |
| Local draft handoff → Gmail worker | [OutreachConnectorBridge](../engine/outreach_bridge.py) produces a content-hashed request; [ConnectorWorkQueue](../engine/connector_work.py) supports `create_draft` only | [23 SQLite regressions](../tests/test_connector_work.py) cover leases, receipt journaling, restart, uncertainty, stale content and concurrent instances. No first-party lease-consuming worker was found; an authorized external worker and its account/tool access remain unverified. |
| Recorded draft → authorized send observation | [OutreachConnectorBridge](../engine/outreach_bridge.py) binds send approval to the exact current request hash and draft ID | [Approval regressions](../tests/test_outreach_send_approval_gate.py) cover missing/wrong approval, changed drafts, revocation and exact batches. A draft receipt does not establish a send. No sending is performed by the connector work queue. |
| Payment request → observed settlement → fulfillment | [PaymentCloseRouter](../engine/payment_router.py) and [PaymentConnectorBridge](../engine/payment_connector.py) maintain local request/receipt state | [Payment acceptance regressions](../tests/test_payment_connector.py) cover split writes, restart, duplicate/conflicting receipts, exact amount/currency, test mode and payout separation. Synthetic receipts establish local recovery behavior; provider/account verification remains external acceptance. |
| Observed direct sale → fulfillment queue | [DirectSaleIntakeRouter](../engine/direct_sales.py) validates a supplied sale receipt and queues eligible fulfillment | [Direct-sale regressions](../tests/test_direct_sales.py) cover this separate intake path. They do not validate a real provider receipt or bank arrival. |

## Runtime handoffs

The authenticated localhost API in [runtime.py](../runtime.py) exposes these contracts:

| Purpose | Endpoints |
| --- | --- |
| Inspect connector work | `GET /api/connector-work` |
| Create and lease draft work | `POST /api/connector-work/enqueue`, `/api/connector-work/lease` |
| Record the outcome of leased work | `POST /api/connector-work/complete`, `/api/connector-work/fail`, `/api/connector-work/retry` |
| Reapply an already journaled receipt locally | `POST /api/connector-work/reconcile` |
| Inspect payment handoffs | `GET /api/payment-connector` |
| Prepare and record a payment link | `POST /api/payment-connector/prepare`, `/api/payment-connector/link-created` |
| Journal and reconcile settlement | `POST /api/payment-connector/settlement-observed`, `/api/payment-connector/settlement-reconcile` |
| Record a separate payout observation | `POST /api/payment-connector/payout-observed` |

A queued request is local state. The queue does not invoke ChatGPT plugins. Its
states now distinguish dispatch from local receipt reconciliation:

| State | Allowed recovery |
| --- | --- |
| `QUEUED` | One transactional lease; stale unattempted payloads are cancelled before dispatch |
| `LEASED` | One original attempt; expiry or a reported error becomes `UNCERTAIN` |
| `UNCERTAIN` | No automatic redispatch; the original token can still record that attempt's late positive receipt |
| `RECEIPT_RECORDED` | Immutable receipt is durable before bridge application; reconcile the stored receipt without another provider call |
| `COMPLETED` | Immutable outcome; late failures cannot downgrade it and conflicting receipts are rejected |

Completion requires draft, message and thread IDs. The bridge checks the original
handoff hash inside its write transaction, including concurrent refreshes; it cannot
attach an old receipt to new content. A failed or interrupted bridge write leaves
the journal available across restart. `reconcile` requires
`confirm="RECONCILE CONNECTOR RECEIPT"` and the work `id`.

If an external action may have succeeded but its receipt is missing, inspect the
actual provider outcome first. Requeueing `FAILED` or `UNCERTAIN` work requires
`confirm="REQUEUE CONNECTOR JOB"`, `verified_no_side_effect=true`, a nonempty
`evidence_reference`, and the exact **outer queue** `request_sha256`. The nested
payload hash identifies the handoff and is not interchangeable. This is an explicit
caller attestation backed by a reference; the queue does not independently inspect
the provider or prove the assertion. If content was superseded, this resolution
cancels the old request instead of replaying it.

Legacy attempted `QUEUED` retries lack this new reconciliation record and are fenced
as `UNCERTAIN`. Refreshing content also cannot replace an unresolved attempted job.
A stale positive receipt remains journaled for review rather than being attached to
a refreshed handoff. The remaining external-worker/account acceptance must verify
real provider receipts and reconcile uncertainty without blind retries.

## Settlement truth and restart recovery

`record_settlement_observed` requires explicit observed-receipt confirmation, a previously
recorded live payment link, matching amount/currency, and a nonempty payment reference.
It journals the receipt before advancing the payment router. A provider payment reference
cannot be bound to two handoffs or two router cases for the same provider. A reusable
payment-link/request reference alone never establishes payment. Monetary inputs must
be finite; live-mode flags must be native booleans rather than truthy strings.

After an interrupted link write, replay the identical `link-created` receipt to repair
the router and Active Cash request projection. Changed provider evidence rejects;
the recorded link amount/currency must still match the router's current request.
Replaying a link after payment preserves the later paid/fulfillment state.

`reconcile_settlement` reuses the journal after a partial failure, including a legacy
`APPLIED` receipt whose downstream cash projection is missing. It stops on conflicting
payment evidence. The router repairs matching cash payment evidence before fulfillment
can be queued, reuses its stable queue idempotency key, and repairs the final cash
status after a saved job. Later fulfilled/held/closed records are not reopened by a
replay. A held/closed record with missing evidence requires review.

The isolated regression suite injects failures and process-like interruption before
and after queue persistence, reconstructs the SQLite components, and verifies recovery
without a second provider action. These are local validation rules; the caller remains
responsible for supplying verified provider evidence. Any live acceptance requires
separately authorized provider access and actual receipts.
Local settlement state does not prove payout availability, bank arrival, buyer acceptance
or successful delivery.
