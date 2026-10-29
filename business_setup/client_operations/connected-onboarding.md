# Connected onboarding and delivery preparation

This is a usable local owner-workspace feature. It prepares repeatable website and AI delivery projects from saved sales scope. **It does not start client production, prove payment, obtain acceptance or authorize publication.** All real business gates remain open.

Open the existing private workspace with the same database used for local intake:

```sh
python tools/price_marketing_review.py --db data/price_marketing_sales_test.sqlite3
```

Open the private session link printed by the launcher. Keep that link private; the server listens on loopback. Stop it with Ctrl+C. It starts no farm or model and sends no customer messages.

## Connected operator path

1. Review the enquiry, create its opportunity, save discovery, prepare the internal proposal and save proposal-bound readiness using the [sales workspace](connected-sales.md). These are preparation records, with separate live commercial gates.
2. Open **Onboarding · Delivery preparation** beneath readiness. Reading a template creates no project. The template copies the exact saved deliverables, acceptance, exclusions and client inputs. It copies proposed owners, support/handover and manual fallback from saved preparation, without declaring them agreed.
3. Record agency/client owners, the intended acceptance reviewer, each deliverable's responsibility, proposed date and client dependency. Dates use the America/New_York calendar and remain proposals. Record training topics/recipient, support limits/route/hours, maintenance, retention, offboarding, change control and release/rollback arrangements. Leave unknown items empty or explicitly unresolved; no standard AI price or SLA is inserted.
4. Save a **draft project revision**. One project belongs to each opportunity. Each immutable revision binds the exact proposal ID/body hash, readiness ID/payload hash and opportunity/source versions. Incomplete preparation can be saved; missing planning details remain visible. Status always stays `DRAFT_BLOCKED`.
5. Use the scoped QA rows to record expectations and actual results. Each saved acceptance criterion has a check, with additional website or AI operating checks suited to the service. These checks add no new deliverables or commercial commitments. Website cases cover desktop/mobile, keyboard/form behavior and capture-to-owner. AI cases cover grounded normal output, missing/conflicting facts, duplicates, scope, opt-out, outage, restart and pause/manual fallback.
6. Tests begin `UNTESTED / NOT_RUN`. A reported pass/failure/block requires a test owner, actual result and evidence reference. Choose `SIMULATED_FIXTURE` for fictional tests. A non-fictional source may carry `OPERATOR_RECORDED_UNVERIFIED` reports; those are claims, not independently verified production acceptance. No tests run automatically when saving. All reported passes still leave client acceptance, training, support agreement and release unverified.
7. Record references to actual client acceptance, training, support agreement and release authorization only when available. These typed references remain unverified. There is no start, charge, send, fulfillment or release action. Actual work and external observation adapters require a separately authorized implementation against selected systems.

The existing blank intake, kickoff, acceptance and support artifacts informed these fields. Their checked boxes or copied statuses are not imported as evidence. Never enter passwords, tokens or payment-card data. Existing marketing-product fulfillment and Windows farm controls are separate and untouched.

## Change and recovery

- Change scope in discovery/proposal first, then save readiness for the new exact snapshot. The delivery form cannot add/remove deliverables or acceptance cases. An older project becomes stale when its source, opportunity, scope or readiness changes; it is retained for review.
- **Reload saved project** refreshes saved state while preserving editing fields. It does not silently bind old fields to a new scope. Saving stays held when the editing basis differs from the loaded current basis. **Use current scope template** explicitly replaces the editing draft with a fresh untested template; previous saved revisions remain intact. Re-enter/review responsibilities against the new scope before saving.
- **Use saved project fields** explicitly restores the latest saved revision into the form. A stale revision is readable but cannot produce a fresh save until its sales basis is current.
- After an unreadable/lost save acknowledgement or database outage, saves are held. Reload and inspect the saved revision/history before another explicit save. No automatic write retry occurs. The exact original request can be replayed through the core/API to return the original revision; different content for that revision conflicts.
- **Immutable project history** opens any saved snapshot as read-only JSON without replacing editing fields. The selector shows the latest 100 metadata entries; older rows remain stored and are retrievable by revision ID through the private API.
- Audit events and project/revision writes commit together. Audit failure rolls back the whole save. Concurrent identical requests create one project/revision/event. Restart uses the existing database; no in-memory queue or browser PII storage is needed.

## Private local API

The existing private session header, exact local Host, matching Origin, no-store/CSP controls and 16 KiB request limit apply.

- `GET /api/opportunities/{id}` and `GET /api/enquiries/{id}` include `delivery_project`: current basis, template, exact scope, latest record and bounded history. No readiness means no available project basis.
- `POST /api/opportunities/{id}/project` requires exactly `expected_revision`, `expected_opportunity_version`, `expected_enquiry_version`, `readiness_id`, `readiness_sha256`, `proposal_id`, `proposal_sha256`, `owner`, `plan`. Plan fields are strict; verification/start flags are rejected. Save returns `delivery_started: false`.
- `GET /api/project-revisions/{revision_id}` returns the immutable scope/plan plus freshly computed stale/blocked attribution. It never promotes a record or fetches an external reference.

Plan records have named planning fields, one responsibility row per saved deliverable and all expected QA case IDs. Unknown fields, invalid dates, misbound hashes, stale versions, fictional tests mislabeled as live reports, incomplete test evidence and oversized revisions are rejected. There is no production-start endpoint.

## Generated website artifact QA — explicit local checks

The project now connects to a verified [fictional client-site artifact](../client_website/README.md). An explicit terminal run tests that artifact in an installed browser against a separate temporary database, then appends a draft project revision containing the original report and exact project/configuration/scope/manifest/asset hashes. It adds no test enquiries to the business workspace. Ordinary project/API fields cannot inject the internal artifact report.

Use an existing saved website or combined-service project, a generated fictional site and its exact page inventory. First inspect the proposed binding (replace example paths/IDs with the selected existing files):

```text
python tools/price_marketing_website_qa.py inspect --db PRIVATE_WORKSPACE.sqlite3 --opportunity 1 --site FICTIONAL_SITE_FOLDER --deliverable-index 1
```

Review the returned saved deliverable, project revision/hash, manifest hash and page list. Selecting an artifact does not prove its contents fit the agreed scope. The association remains `OPERATOR_SELECTED_UNVERIFIED`. To run, provide those exact values, a named operator and a new UUIDv4 run key:

```text
python tools/price_marketing_website_qa.py run --db PRIVATE_WORKSPACE.sqlite3 --opportunity 1 --site FICTIONAL_SITE_FOLDER --deliverable-index 1 --project-revision-id SAVED_ID --project-sha256 SAVED_HASH --manifest-sha256 MANIFEST_HASH --page index.html --page privacy.html --owner "Local test operator" --run-key UUIDV4
```

Include one `--page` per actual inspected page, including any `about.html` or `services.html`; a mismatched list is held before execution. `inspect` runs no browser or QA and writes no project revision. Both commands require a recognized existing complete isolated-preview database, and refuse unrelated databases before initializing preview stores. Data and generated artifacts stay outside the extracted package/public assets. This is not an arbitrary command runner or a build/release command.

The four technical checks are deliberately limited:

- `website-desktop`: named pages, titles/descriptions and local links/anchors load; business facts, scope fit and client visual approval remain unverified.
- `website-mobile`: named pages fit a 390 px viewport without horizontal overflow.
- `website-accessibility`: form controls have labels, Tab navigation reaches the next control, and required input validation holds an empty form. This is not a complete accessibility audit.
- `website-enquiry`: fictional local intake/opt-out, owner readback, duplicate/conflicting replay, invalid input, simulated 503 bounded retries/manual copy and retained records after website restart. No external CRM, message or model is used.

These are actual local checks with fictional inputs, recorded as `SIMULATED_FIXTURE` / `PASS_REPORTED`, `FAIL_REPORTED` or `BLOCKED`. Prose `scope-*` acceptance and all AI cases are preserved; the runner does not automatically pass them. A deliberately broken but manifest-consistent layout can save a failed mobile result. Every client-start/acceptance/training/support/release gate remains false.

Open **Generated website · local QA evidence** in the private project to review the original report and fresh artifact/project stale flags. Reload checks the selected artifact's integrity only; it never reruns QA. Changing/removing the artifact, source/readiness, or saved project marks old evidence stale. Stale artifact-derived checks count as pending current evidence, while their original reported results stay unchanged. A later planning revision does not silently inherit QA: the latest earlier report remains visible as stale, with immutable snapshots retained. The panel shows the latest artifact report within the latest 100 project revisions; older immutable records remain retrievable by revision ID.

Reusing the exact completed run key and inputs returns its original revision without retesting. Conflicting reuse, concurrent project changes, wrong hashes or an artifact changed during testing hold the save. No automatic retry occurs. If the terminal response is lost, inspect the private project/history and replay the exact original request key before choosing a new run. A process/browser failure before commit records no pass or partial project revision; inspect its error and history before another explicit run. Listener/thread/browser startup failures close the test resources already owned by the runner.

`run` requires normal Python mode and already installed Playwright/Chromium. Optimized `-O`/`-OO` execution is rejected because it disables QA assertions. Missing tooling fails clearly and installs nothing. New desktop packages include the named QA CLI/core dependencies and New York timezone; the browser tooling is not bundled. Linux/extracted-package checks do not establish native Windows acceptance. Existing local backup/restore retains the report and check rows in project history without changing the database schema. A database restore does not copy the selected website folder; an unavailable or changed artifact stays stale until explicitly reviewed and tested again. Previously delivered desktop ZIPs are unchanged.

## Remaining live requirements

The actual buyer, final approved scope/price and required agreement/payment/intake evidence must be established through selected systems and verified permitted access. Verify material rights, business facts, data/action boundaries and minimum account invitations; obtain applicable client-work authorization. Then perform only the agreed customer-specific build, real provider/destination QA and client review. Actual training/handover, maintenance terms, publication permission and measured outcomes must be evidenced separately. This local feature is not client acceptance, delivery completion or a sale.

The next independent preparation workflow is support: durable owned incidents, scoped manual fallback and measured review/renewal preparation linked to an exact project revision. Starting that preparation cannot grant live support coverage, billing or account-control authority.
