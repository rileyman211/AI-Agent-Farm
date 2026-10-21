# Connector and settlement contracts

This guide replaces README links to six absent release/handoff documents. It maps the
current implementation; it does not authorize running business lanes or prove a live
connector, a sent message, a payment, or delivery. The active project priority is
[ULTRON engineering](ULTRON_COMPLETION_AUDIT.md).

## Source and evidence map

| Bridge | Source contract | Verification and remaining acceptance |
| --- | --- | --- |
| Local draft handoff → Gmail worker | [OutreachConnectorBridge](../engine/outreach_bridge.py) produces a content-hashed request; [ConnectorWorkQueue](../engine/connector_work.py) supports `create_draft` only | The runtime exposes leasing and receipt endpoints. No first-party lease-consuming worker was found in the repository; an authorized external worker and its account/tool access remain unverified. |
| Recorded draft → authorized send observation | [OutreachConnectorBridge](../engine/outreach_bridge.py) binds send approval to the exact current request hash and draft ID | [Approval regressions](../tests/test_outreach_send_approval_gate.py) cover missing/wrong approval, changed drafts, revocation and exact batches. A draft receipt does not establish a send. No sending is performed by the connector work queue. |
| Payment request → observed settlement → fulfillment | [PaymentCloseRouter](../engine/payment_router.py) and [PaymentConnectorBridge](../engine/payment_connector.py) maintain local request/receipt state | Source inspection confirms the journal/reconciliation flow below. Dedicated connector-work and settlement-journal regression suites are still missing; generic connector or direct-sale tests do not establish this path. |
| Observed direct sale → fulfillment queue | [DirectSaleIntakeRouter](../engine/direct_sales.py) validates a supplied sale receipt and queues eligible fulfillment | [Direct-sale regressions](../tests/test_direct_sales.py) cover this separate intake path. They do not validate a real provider receipt or bank arrival. |

## Runtime handoffs

The authenticated localhost API in [runtime.py](../runtime.py) exposes these contracts:

| Purpose | Endpoints |
| --- | --- |
| Inspect connector work | `GET /api/connector-work` |
| Create and lease draft work | `POST /api/connector-work/enqueue`, `/api/connector-work/lease` |
| Record the outcome of leased work | `POST /api/connector-work/complete`, `/api/connector-work/fail`, `/api/connector-work/retry` |
| Inspect payment handoffs | `GET /api/payment-connector` |
| Prepare and record a payment link | `POST /api/payment-connector/prepare`, `/api/payment-connector/link-created` |
| Journal and reconcile settlement | `POST /api/payment-connector/settlement-observed`, `/api/payment-connector/settlement-reconcile` |
| Record a separate payout observation | `POST /api/payment-connector/payout-observed` |

A queued request is local state. A leased request includes an expiring lease token;
completion requires an accepted receipt with draft, message and thread IDs. The queue
does not invoke ChatGPT plugins. If an external call may have succeeded but its receipt
is missing, reconcile that outcome before retrying; lease expiration alone does not
prove the provider performed no action. Expired-lease recovery needs dedicated failure
injection coverage before this bridge is accepted for unattended external work.

## Settlement truth and restart recovery

`record_settlement_observed` requires explicit observed-receipt confirmation, a previously
recorded live payment link, matching amount/currency, and a nonempty payment reference.
It journals the receipt before advancing the payment router. A provider payment reference
cannot be bound to two handoffs. `reconcile_settlement` reuses the journal after a partial
failure, stops on conflicting payment evidence and delegates fulfillment recovery to
the payment router. These are local validation rules; the caller remains responsible
for supplying verified provider evidence.

Acceptance still requires isolated tests of receipt persistence before failure,
restart/reconciliation, duplicate and conflicting references, exact-once fulfillment,
test-mode rejection and payout separation. None requires paid services or real money.
Any live acceptance requires separately authorized provider access and actual receipts.
Local settlement state does not prove payout availability, bank arrival, buyer acceptance
or successful delivery.
