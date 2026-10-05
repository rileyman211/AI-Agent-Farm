# ULTRON Passive Income Runbook

This is the canonical operator path for the non-Price-Marketing, non-Etsy passive-income lane.

## First-time / after a GitHub update

1. Run `ULTRON_GET_LATEST_WINDOWS.bat` from the canonical install:
   `F:\Documents\Ultron\ULTRON_CURRENT\src`
2. Do not create a new ULTRON version folder.
3. Do not run the legacy separate requeue BAT unless a future diagnostic explicitly requests it.

## Start the passive farm

Double-click:

`ULTRON_PASSIVE_INCOME_WINDOWS.bat`

The launcher fails closed unless Commander preflight returns exactly:

- `passive_income_factory`
- priority `100`
- non-Price-Marketing distribution constraint
- no-Etsy distribution constraint

If preflight passes, it queues exactly one passive factory job and opens the **PASSIVE LAUNCH** dashboard.

Do not paste the passive Commander prompt again after the launcher succeeds.

## Automatic chain

### Stage 1 — Product factory

ULTRON runs current demand research, selects one audience/problem ladder, builds:

- Product 1
- Product 1 quick start + sales copy
- Product 2
- Product 2 quick start + sales copy
- lead magnet
- buyer-intent content cluster
- fulfillment plan
- storefront/bundle package

The host then renders/validates PDFs and creates:

- `PRODUCT_1_DOWNLOAD.zip`
- `PRODUCT_2_DOWNLOAD.zip`
- `LEAD_MAGNET_DOWNLOAD.zip`
- `PASSIVE_SELLER_LAUNCH.zip`

The farm stops at **AWAITING_APPROVAL**.

### Human Gate 1 — Product package

In **PASSIVE LAUNCH**, review the four packages and source files.

Approve only if the local products, audience, positioning, pricing direction and QA are acceptable.

This approval authorizes local SHIPPING only.

It does **not** publish a product, create an account, charge a customer, prove a sale, prove settlement, prove payout, or prove bank arrival.

### Stage 2 — Automatic post-product handoffs

After approved local SHIPPING, ULTRON automatically queues:

1. `passive_distribution_prep` — priority 90
2. `content_affiliate_pilot` — priority 88

Storefront prep intentionally outranks content so traffic does not outrun the sales destination.

### Stage 3 — Storefront/distribution prep

ULTRON re-checks current official provider information and prepares:

- distribution channel matrix
- primary storefront launch plan
- Product 1 listing
- Product 2 listing
- bundle listing
- lead-magnet capture plan
- checkout/payment/fulfillment truth map
- publish checklist

Research prioritizes official sources for Gumroad, Payhip, Lemon Squeezy and Ko-fi and must re-fetch current facts instead of treating stored fee information as permanent.

The distribution mission stops at **AWAITING_APPROVAL**.

### Human Gate 2 — Storefront prep

The **PASSIVE LAUNCH** dashboard shows the exact distribution mission and all eight files.

Approve only if the selected route and listing package look right.

This approval still does not create an external storefront or publish anything.

## Genuine operator-only blockers

ULTRON should stop only when an external provider requires something that cannot be truthfully done locally, such as:

- account creation / login
- accepting provider terms
- identity verification / 2FA
- tax or legal choices
- connecting a payment account
- approving spend
- final external publish/list action
- any external action whose result cannot be verified without a provider receipt

Everything else—research, drafting, product creation, PDF/ZIP packaging, QA, storefront comparison, listing preparation, fulfillment mapping, content preparation and retry-safe local handoffs—belongs to ULTRON.

## Truth boundaries

- product package ≠ publication
- listing draft ≠ listing
- publication ≠ sale
- checkout link ≠ sale
- successful payment ≠ settlement
- settlement ≠ payout
- payout ≠ bank arrival
- bank arrival ≠ unrestricted/final cash
- content draft ≠ published content
- affiliate research ≠ affiliate approval


## Stage 4 — Host publish packet

After the approved distribution-prep mission completes local SHIPPING, ULTRON automatically creates:

`meta/passive_publish_packet.json`

The host packet:

- records the normalized selected provider;
- binds Product 1, Product 2, the bundle and lead magnet to their reviewed listing copy;
- binds each delivery package by SHA-256;
- lists only genuine operator-only blockers;
- defines the external receipt fields required before publication could ever be called verified.

A publish packet is not publication.

## Human Gate 3 — External storefront setup / publish

Use the selected provider account to complete only the provider-required external steps, such as login/account setup, terms, identity/tax/payout setup, product creation and the final publish action.

ULTRON currently keeps product creation/publication manual-gated because the researched storefront APIs do not provide a trustworthy universal product-creation path that can preserve the exact approved artifact/receipt chain.

When a product page is actually live, return to **PASSIVE LAUNCH** and use **REPORT MANUAL STOREFRONT LISTING**.

Supply:

- which product was published;
- the public HTTPS product/listing URL;
- a non-secret provider listing/product reference;
- a short factual description of what you observed.

ULTRON records this as:

`OPERATOR_REPORTED_UNVERIFIED`

The report is automatically bound to the provider, publish-packet hash, listing-copy hash and delivery ZIP hash.

It still does not count as independently verified publication.

## Publication verification states

A provider/public observation that only proves the product page is LIVE/PUBLISHED is recorded as:

`PROVIDER_LIVE_OBSERVED_ARTIFACT_UNVERIFIED`

This intentionally does **not** prove that the exact approved buyer ZIP bytes are what the storefront will deliver. Most storefront APIs do not expose downloadable-file hashes.

Only evidence that satisfies the host receipt contract and proves the bound artifact may advance the system to a verified-bound-artifact publication state.

Until then:

- a reported URL is not verified publication;
- a live provider status is not proof of delivered file identity;
- either state is not a sale;
- a sale is not successful payment;
- payment is not settlement;
- settlement is not payout;
- payout is not bank arrival;
- bank arrival is not unrestricted/final cash.
