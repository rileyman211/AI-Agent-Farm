# Price Marketing AI Solutions website — local connected preview

The existing ivory/green site now leads with **business websites and AI workflow pilots**. Existing $29/$35/$49 marketing products remain a secondary, separate offer. AI and website prices are agreed after scope review; no approved fixed AI price, client result or industry commitment is implied.

## Open and test

From the repository root with Python 3.10+:

```sh
python tools/price_marketing_website.py --db data/price_marketing_website_test.sqlite3
```

Open the printed local URL (normally http://127.0.0.1:8878/) on the same computer. Keep the terminal open; Ctrl+C stops it. Use fictional details. This command starts only this loopback website server; it does not start ULTRON, a model, a scheduler or customer communication.

In a second terminal, open the **same database** in private owner review:

```sh
python tools/price_marketing_review.py --db data/price_marketing_website_test.sqlite3
```

Keep the review session link private. Submit a website or AI enquiry, inspect the original service interest/problem/consent in the queue, and save an owner disposition. Both services can use the same SQLite file. Restart them with that file to verify retention. The old desktop ZIP does not include this connected preview. Windows-native execution has not been verified.

## Capture contract

- Static assets alone do not capture leads. If opened as files or served without this backend, the form says capture is unavailable and offers a manual copy/contact path.
- GET `/api/capture-status` announces the local-preview contract. POST `/api/enquiries` accepts only the exact validated form fields and a UUIDv4 event ID. Source and LOCAL_UNVERIFIED evidence are set by the server; the visitor cannot set owner, review, model or live-verification fields.
- One event ID plus unchanged canonical content creates one durable record. Replays return its original receipt. Conflicting reuse fails; a new intentional enquiry uses a new ID.
- A response includes a receipt and consent choice, never contact data, queue access, owner session tokens or review actions. A receipt establishes local persistence only.
- The browser waits up to 10 seconds; an unreadable, missing or failed acknowledgement holds the unchanged pending body in memory. Explicit retries reuse it and stop after three attempts. Fields stay locked until confirmed; uncertain requests are copied with their reference for owner reconciliation. No automatic write retry occurs. Reloading may lose the in-memory payload: keep the page open or copy it before leaving. No contact data is stored by this site's code in browser storage.
- Missing or malformed required fields are rejected before storage. Unchecked follow-up is retained as false and routed for owner review. No message, model processing, booking, checkout or external CRM action follows a submission.
- Local Host/Origin checks, JSON-only bounded bodies, fixed assets and loopback binding protect this preview. They are **not** a public anti-spam, identity or rate-limiting system.

## Verification

```sh
python -m unittest discover -s tests -p test_price_marketing_website.py -v
python tests/price_marketing_website_browser.py
python tests/price_marketing_service_pages_browser.py
```

Browser checks use the already installed Playwright and Chromium; no installer or external model calls. Synthetic entries use the production intake path and therefore retain LOCAL_UNVERIFIED, not verified-live, attribution.

## Remaining launch gates

The [public-only release handoff](release-handoff.md) now connects these assets to a new-output-only builder and verifier. Run `python tools/build_price_marketing_website_release.py build --destination review_artifacts/PriceMarketing-Public-NEW`, then `verify --release` with that folder. Only its six-file `public/` folder or public ZIP is an upload candidate; manifest and handoff stay outside. Static capture remains unavailable and publication remains blocked. This is separate from the general launch kit and executable desktop package.

Keep public launch blocked until the correct hosting/domain/site destination and authority are selected; durable hosted storage/backups, retention/deletion, TLS, public abuse controls and owner authentication are implemented for that environment; the actual destination/CRM handoff and acknowledgement are tested; contact/privacy details and canonical offer eligibility/checkout/fulfilment are rechecked. This loopback server must not be exposed publicly as a production service.

Service-detail pages and the publication route map below are prepared locally. Environment-specific implementation remains blocked on the selected destination and access. Real-model/provider quality and client-system acceptance remain blocked in the preserved enquiry workflow. The browser workflow demonstration remains prewritten, fictional and explicitly labeled; it is not inference or customer proof. Existing Stripe links are copied from canonical marketing configuration; this work makes no payment or availability verification.

## Service pages and enquiry path

`websites.html` explains website scope, acceptance, account/content responsibilities and separately agreed care. `ai-workflows.html` explains the bounded two-system pilot, human review, failure handling and real-system/client approval. Both are proposed service descriptions for scope discussion, not fixed-price checkout or evidence of accepted client work.

The homepage links to both services. Their enquiry buttons open `index.html?service=website#contact` or `index.html?service=ai#contact`; combined-service links use `service=combined`. Only these non-personal selections are accepted by the local server, and the visitor can change their choice before submitting. A click does not create a lead; the form must receive a confirmed receipt. This selection persists inside the saved original request for review.

## Recorded local proof to service enquiry

The homepage now has a `#tested-workflows` view, linked from its navigation and
both service pages. It describes three recorded local prototypes: website
capture/owner review, generated-site checks and scripted AI rehearsal. Fixed
buttons open the existing website/AI service selection and contact form. A click
still creates no enquiry; only a confirmed local save reaches the owner queue.
Unchecked follow-up permission stays unchecked. Static assets retain their
capture-unavailable/manual-copy behavior.

The interactive sample remains prewritten. Proof cards are historical local
records with fictional inputs, not real AI, client results, connected accounts,
commercial evidence, training completion or current production acceptance.
Restaurant/catering is still a buyer hypothesis. No final AI price is approved.

```text
python tools/price_marketing_website_proof.py verify
python tools/price_marketing_website_proof.py build
```

`verify` is read-only. `build` replaces only one marked homepage proof block and
preserves the rest of the file. Review the changes before release. Three named
internal reports are read at build time: `connected-preview-session-local.json`,
`website-delivery-qa-local.json` and `scoped-ai-delivery-local.json`. Exact known
primary scopes/check identifiers, passing flags/counts, unverified live gates
and valid past UTC timestamps are required. Missing, failed, malformed, aliased
or unsupported evidence becomes “Local record unavailable”; it cannot support
the checked-capability paragraph.

Only fixed IDs/state, a checked UTC date and an opaque SHA256 are projected.
Public sentences and service links are finite reviewed copy. No report text,
record/person name, email, session, secret, private path, database, configuration,
test screenshot or internal report is exported. Fingerprints detect changed
source bytes, not authenticity or independent assurance. Dates identify the
recorded checks; generation does not rerun them or verify a live system.

Release, desktop and launch-kit builders require an exact current generated
proof block before copying assets. If report bytes change, inspect the source
and explicitly regenerate even when the public prose would stay the same.
Unrelated homepage edits are retained, while a replaced/aliased/changed source
file is held before writing. Native Windows filesystem behavior remains
unverified; no remote-control restriction was retried.

The public allowlist is still exactly the same six HTML/CSS/JS files. There is no
public evidence API, raw report or new tracking field. Extracted release
verification checks that saved release itself; it does not reconnect to private
reports or establish present-day live acceptance. Previously delivered ZIPs are
unchanged. Local evidence: [website-proof-local.json](../verification/website-proof-local.json).

## Publication handoff — prepare, then verify the selected environment

This is the concrete route map to adapt once Riley selects the intended domain/site. It does not authorize publication or claim a production integration.

| Part | Current implementation | Required production mapping and evidence |
| --- | --- | --- |
| Public assets | `index.html`, `websites.html`, `ai-workflows.html`, `privacy.html`, `styles.css`, `app.js` | Publish these assets only to the selected site. Confirm the domain, all routes, metadata, mobile navigation and owner-approved content. Keep database files, private review assets, source, evidence and this README outside the public asset bundle. |
| Availability | GET `/api/capture-status` explicitly reports LOCAL_PREVIEW | Use an environment-specific availability/receipt contract. Do not change this label to imply production readiness; update and test both server and browser when the real destination exists. |
| Intake | POST `/api/enquiries`, exact validated schema from `engine/price_marketing_website.py` | Connect a same-origin HTTPS backend with durable idempotent storage, explicit data permissions, public abuse/rate controls and a reviewed acknowledgement contract. A static file upload alone cannot provide this API. |
| Storage | Selected SQLite file, retained across local restarts | Select persistent hosted storage and record its access controls, backups, restoration test, retention and deletion process. A temporary hosting disk does not meet this requirement. |
| Owner review | Separate loopback server with a private session link | Keep this private. Use production identity/access controls for the selected environment. Verify a named owner can find and review the saved enquiry; do not ship the local review token with the public site. |
| CRM handoff | Local owner queue only | Name the actual destination/account, allowed fields/actions and accountable owner. Verify the real receipt and reconciliation route, including outages and duplicates. Local persistence is not external CRM delivery. |
| Privacy and cost | Preview notice, no tracking; custom prices not fixed | Confirm real hosting/processors, permitted data, retention/deletion, contact details, service scope/capacity, pricing/terms and any software costs before collecting public enquiries. Recheck existing marketing checkout and fulfilment if those links remain. |
| Release and recovery | Local tests and manual server stop | Record the deployed version, previous version/rollback procedure, named release owner and specific publication authorization. Verify the real domain-to-record-to-owner route with permitted test data, opt-out, outage and restart cases before accepting public traffic. |

Order of work: select and verify destination/access → implement that environment's API/storage/private access → run the agreed acceptance cases and confirm privacy/offer readiness → prepare a reviewable release and rollback → obtain the applicable publication authorization → publish and verify actual receipts. A successful technical check does not establish buyer demand, a sale, client sign-off or measured results.

The loopback preview stays local and must not be forwarded publicly as a shortcut. No domain, external account, paid service or production configuration has been selected or changed by this handoff.
