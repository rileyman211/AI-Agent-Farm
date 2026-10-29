# Reusable client-website starter — fictional local preparation

This is a working, configuration-driven website build/preview service starter. It turns a bounded business/service/page configuration into public pages and an internal scope/handover record, then connects local enquiries to the existing persistent owner-review workspace. It is not a published client website, an approved scope or evidence of a paid engagement.

Only `FICTIONAL_TEMPLATE` mode with `DRAFT_NOT_APPROVED` scope is implemented. The sample business and reserved contact address are illustrative. Real customer builds need an actual agreed scope, client materials/rights, commercial/start requirements, account permissions and applicable authorization. Typing an approval flag into this configuration cannot satisfy those gates.

## Build and open

From the repository with existing Python 3.10+:

This starter currently runs from the source checkout. The previously delivered connected desktop v3 ZIP predates this builder; it remains a separate verified preview and is not silently updated by these source changes.

```text
python tools/price_marketing_client_site.py build --config business_setup/client_website/fictional-config.json --output review_artifacts/Fieldwork-Starter
python tools/price_marketing_client_site.py preview --site review_artifacts/Fieldwork-Starter --db data/fieldwork-starter-test.sqlite3 --no-browser
```

Builds require a new output folder; existing work is preserved. Open the printed loopback URL (normally `http://127.0.0.1:8880/`). In a second terminal, open the existing private review workspace on the same database:

```text
python tools/price_marketing_review.py --db data/fieldwork-starter-test.sqlite3
```

Keep the owner session link private. Use fictional visitor details and an example.com email. A confirmed receipt proves a local record was saved, not customer contact, model processing, a booking or payment. Restart with the same database to retain the original and review history. Ctrl+C stops each owned local server. These commands install nothing, start no farm, call no model, send no messages and create no scheduled work. Another computer's loopback URL does not open the site on your PC.

## Configuration and agreed-scope bridge

Copy the sample configuration and edit its permitted plain-text fields. Required top-level fields are `version`, `mode`, `project`, `business`, `pages`, `services`, `handover`; unknown fields are rejected. Business contact uses a reserved example/test address because this starter is fictional only. No arbitrary HTML/JS/CSS, image URLs, page paths, prices, approval flags or payment links can be injected through configuration.

The home page always contains the contact/enquiry section; privacy, CSS and JavaScript are always generated. `pages` may optionally include `services` and/or `about`, once each. One to four named services become both displayed service content and the exact form choices. A minimal home-page scope does not secretly create optional pages. New page/service scope requires a reviewed configuration and a new output folder.

This first pattern is a small B2B service site: the form asks for the visitor's business/organisation. Consumer-specific fields, uploads, booking, ecommerce, customer authentication and a CMS are outside this starter. They need a separately scoped implementation; this fictional example does not decide Price Marketing's permanent industry niche.

`handover` requires named client/agency responsibility proposals, acceptance, training, maintenance, change-control, rollback and retention arrangements. These are draft requirements, not agreed support coverage or completed training. `project.scope_reference` records only an unverified preparation reference. The actual production bridge to independently verified sales/onboarding start evidence remains blocked; this generator cannot release a project from the existing `DRAFT_BLOCKED` state.

## Output and acceptance

- `public/` contains only the generated HTML/CSS/JS allowlist. It has no configuration, internal handover, database, account export or research records.
- `site-config.json` contains the validated configuration. `scope-handover.json` preserves exact proposed page scope and handover requirements with publication/client-acceptance flags false.
- `site-manifest.json` binds configuration, scope, template and each public asset to SHA256 hashes and exact sizes. These identify source bytes, not client approval or authenticity from an external account.
- Preview validates the manifest, config/scope consistency, public inventory and file integrity before serving. A changed/extra/aliased file is rejected. Create a new build after editing configuration; do not hand-edit generated files or bypass the checks.
- Every stored enquiry uses this project's source identifier and prepends the exact config/scope hashes and unverified reference. Visitor records stay `LOCAL_UNVERIFIED`, even with fictional template content: the template cannot prove what data a visitor entered.

Check desktop/mobile navigation, keyboard form labels, required-field validation, consent, bounded retry/manual reconciliation and the original owner-review record. Optional pages must link back to the same contact form. Save a review decision and restart to check persistence. Record actual build/test evidence separately from client acceptance, training, publication or business results.

## Failure and maintenance handover

Capture is unavailable when opened as static files without the backend; the form states that no record was saved and offers a manual copy. A failed or unreadable receipt preserves the unchanged submission in tab memory and allows at most three explicit attempts with the same event ID/body. It never retries automatically. Copy the reference/details for owner reconciliation before closing the tab; the code stores no enquiry data in browser storage. Do not create a second record or send a follow-up merely because a request timed out.

Choose an external data directory/database; it must not be inside the generated site. Real deployment requires a selected hosting/site destination, persistent production storage/backups and restoration, privacy/retention, public abuse protections, private owner identity/access, a verified source-to-destination path, rollback and publication authorization. This loopback server is a local test service and must not be publicly forwarded.

Native Windows, actual real-model behavior, public deployment, a paid customer engagement, client acceptance/training and measured results remain unverified. Tests of this starter use fictional content only.

The [connected artifact QA path](../client_operations/connected-onboarding.md#generated-website-artifact-qa--explicit-local-checks) now binds a selected generated site and explicit page inventory to an existing draft project. It runs four finite local browser checks in a separate temporary test database and retains exact hashes, results and stale/history evidence in private project revisions. It does not establish scope fit, run AI cases, approve client work or publish the site.
