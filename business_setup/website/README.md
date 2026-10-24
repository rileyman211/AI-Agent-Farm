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
```

Browser checks use the already installed Playwright and Chromium; no installer or external model calls. Synthetic entries use the production intake path and therefore retain LOCAL_UNVERIFIED, not verified-live, attribution.

## Remaining launch gates

Keep public launch blocked until the correct hosting/domain/site destination and authority are selected; durable hosted storage/backups, retention/deletion, TLS, public abuse controls and owner authentication are implemented for that environment; the actual destination/CRM handoff and acknowledgement are tested; contact/privacy details and canonical offer eligibility/checkout/fulfilment are rechecked. This loopback server must not be exposed publicly as a production service.

Separate service-detail pages and an environment-specific publication checklist are the next local slice. Real-model/provider quality and client-system acceptance remain blocked in the preserved enquiry workflow. The browser workflow demonstration remains prewritten, fictional and explicitly labeled; it is not inference or customer proof. Existing Stripe links are copied from canonical marketing configuration; this work makes no payment or availability verification.
