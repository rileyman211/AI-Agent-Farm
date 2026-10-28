# Private website release handoff

Status: **LOCAL CANDIDATE — PUBLICATION BLOCKED**. This file, the release manifest and the outer release folder stay private. A checksum confirms bytes, not approval, authenticity, safety of an arbitrary host or a successful release.

## Build and review the same candidate

From the checkout with existing Python 3.10+:

```text
python tools/build_price_marketing_website_release.py build --destination review_artifacts/PriceMarketing-Public-NEW
python tools/build_price_marketing_website_release.py verify --release review_artifacts/PriceMarketing-Public-NEW
```

Use a new destination in an existing private directory. Build refuses existing output or source/data/public directories. No installer, network, server, model or deployment is started. Verification compares the public folder, ZIP, private handoff and canonical inventory; changed files need a new build and review. Keep the matching source commit and release ID in the eventual release record. Do not modify the candidate after review.

The upload payload is **only** the contents of `public/` or `PriceMarketing-public-site.zip`. Both contain exactly:

```text
index.html
websites.html
ai-workflows.html
privacy.html
styles.css
app.js
```

The ZIP has those names at its root, without the outer release folder. Never upload the whole checkout, desktop/launch kit, owner UI, `PRIVATE-HANDOFF.md`, `release-manifest.json`, config/source, reports, databases or backups. The public pages intentionally include business contact details and existing marketing checkout links; their current availability, eligibility, terms and fulfilment are unverified. Do not click/charge as part of a source test.

## Capture behavior to preserve

This candidate is still the **local preview**, not a production-ready release. A static host has no intake backend: the page disables Save, says no enquiry was saved, and provides Copy my request plus email/phone. Copying prepares text; nothing is sent. JavaScript unavailable: the noscript contact route remains. The demo is prewritten, fictional and rules-based, with no model or business-account connection.

The existing JavaScript accepts availability only from same-origin GET `/api/capture-status` with schema `1`, mode `LOCAL_PREVIEW`, destination `LOCAL_OWNER_REVIEW` and browser UUID support. It rejects a guessed production contract. Production needs an explicitly implemented and tested browser/server contract; changing a label is insufficient. Do not expose/forward the loopback preview as that backend.

Current POST `/api/enquiries` is JSON only, at most 16 KiB, with exactly `event_id` (lowercase UUIDv4), `name` (1–100), `business` (1–140), `email` (1–180, reply address), `interest` (one listed service choice, at most 80), `website` (optional http/https URL without credentials, at most 300), `challenge` (10–1800) and `followup` (explicit boolean, unchecked by default). Character rules and exact validation live in `engine/price_marketing_website.py`; a production adapter must retain or deliberately version them. Source attribution, owner and verification flags are server-controlled, never visitor inputs.

Acknowledgement requires HTTP 200/201, `saved: true`, mode `LOCAL_PREVIEW`, the same `event_id`, receipt matching `PM-` plus at least six digits, exact `contact_permission` and a boolean `duplicate`. A receipt means local storage only. Exact replays return the original record; conflicting ID reuse fails. No external CRM, email, meeting, sale or model run follows.

The browser times out at 10 seconds and requires an explicit retry of the unchanged body/ID, at most three attempts. An uncertain acknowledgement locks the fields and offers a reference for owner reconciliation. There is no automatic write retry. Pending data lives in tab memory, so keep the page open or copy its reference before leaving. No contact data is written by this code to browser storage. The local owner must be able to find the reference and resolve uncertainty without duplicating it.

## Exact production gates — all still open

| Gate | Required evidence before publication |
| --- | --- |
| Destination and authority | Riley names the intended site/account, domain, route/base path and release owner; verify access. Record specific authorization for that reviewed release. No Wix site or hosting account is selected by this package. |
| Backend and storage | Implement environment-specific same-origin HTTPS intake and availability/receipt contract, durable idempotent storage and bounded failure/reconciliation handling. Verify restart and destination outage with permitted test data. |
| Public access controls | Verify TLS, public abuse/rate and body controls, error/privacy-safe logging and secure private owner identity/access. Local Host/Origin checks and ephemeral tokens are not production controls. No private endpoint belongs in the six-file payload. |
| Destination/CRM handoff | Name the actual account, allowed fields/actions and accountable owner. Test real durable acknowledgement, duplicate/conflict/opt-out behavior, uncertainty and outage recovery. Local queue persistence is not a CRM receipt. |
| Data lifecycle | Approve processors, collection permissions, retention/deletion, backups and a destination-specific restoration drill. Confirm permitted data and access responsibilities. |
| Content and commercial review | Approve contact/privacy details, proposed scope, actual AI/website prices/capacity/terms and whether existing marketing checkout links may remain. $1,750/$700 are internal AI estimates, not a final price. No restaurant niche or demand is established. |
| Acceptance, release and rollback | Test actual domain → enquiry → durable record → named owner, including missing/conflicting fields, duplicates, opt-out, outage and restart. Review mobile/routes and manual contact fallback. Keep prior approved public payload, backend/schema compatibility and safe rollback instructions; never overwrite/delete enquiry data during a site rollback. Record release ID/commit, approver, deployment receipt and verification time. |

Order: select/verify destination → implement its backend/access/data controls → acceptance and content review → concrete release/rollback review → applicable publication authorization → publish and verify. This build does not perform any of those external actions. A future deployment must verify all four pages and both assets, service selection, capture acknowledgement and private-file denial on the actual host; static hosts may rewrite missing paths to the homepage, so a local 404 test does not establish production denial.

Real AI behavior, client delivery/acceptance, payment, buyer demand and measured outcomes remain separate unverified evidence. See the [publication map](README.md) and saved business checkpoint in the source checkout. The copied handoff is plain text; its source-relative documentation link is for that checkout, not a public route.
