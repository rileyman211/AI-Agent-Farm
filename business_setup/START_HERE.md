# Price Marketing — open the current connected test

The private owner workspace now also prepares [saved customer replies/discovery invitations and internal reviews](client_operations/connected-messages.md) from current discovery and qualification. Drafts remain unsent; no mail service is connected by this feature.

Price Marketing is being prepared for business websites and AI workflow services. This workspace contains a working local enquiry-to-owner-review/sales/onboarding implementation and separate commercial/marketing preparation. Public launch, real AI behavior, buyer demand, payment and client acceptance remain separate unverified gates. The restaurant/catering niche and internal AI price estimates remain hypotheses.

## Start the complete desktop test

From the source checkout with an existing Python 3.10+ installation:

```text
python tools/build_price_marketing_desktop.py --destination review_artifacts/PriceMarketing-Connected-Desktop
```

Choose a new destination folder for each build; an existing folder is preserved. Extract the resulting ZIP into a normal writable folder on your computer and open `START_DESKTOP_TEST.cmd`. Follow the package README for its data directory and printed local links. Keep the console open during testing; Ctrl+C stops the owned local servers.

This isolated package contains both service pages, durable website intake, the private owner workspace and the planning flow. It does not install/update/start the Windows farm, install a model, send messages, charge customers, publish a site or create hourly tasks. Native Windows acceptance remains unverified until this exact package is tested there.

The old browser-only and static desktop ZIPs are historical previews. They do not include the newer connected sales/onboarding experience. A saved planning checkbox is not an enquiry receipt, payment or completed client stage.

## Run directly from source

Start both connected test servers in one terminal:

```text
python tools/price_marketing_preview.py
```

This opens the website and private owner workspace together on the same computer. Keep the terminal open; Ctrl+C stops both servers without deleting saved records. Both listeners must bind successfully before either starts serving. An occupied port leaves the existing service alone. Optional `--website-port 8898 --review-port 8897` selects other ports; `--db` selects a separate persistent test database. Use `--no-browser` on a headless/cloud workspace. Cloud localhost links do not open a server on Rileys.

To check the current source without opening tabs or adding enquiries:

```text
python tools/price_marketing_preview.py --smoke --website-port 0 --review-port 0 --db data/price_marketing_smoke.sqlite3
```

The smoke check starts both local listeners, checks their pages/private reads and stops. It creates the selected database schema, prints no private session token and does not prove a sale or live integration. Source mode needs the business timezone already available; the existing connected desktop ZIP includes its own timezone resource for Windows.

The individual tools remain available when separate terminals are useful. Use the same explicit test database:

```text
python tools/price_marketing_website.py --db data/price_marketing_desktop_test.sqlite3
python tools/price_marketing_review.py --db data/price_marketing_desktop_test.sqlite3
```

Open the printed same-computer URLs. Keep the private owner session link private. Use fictional enquiries; check the saved receipt, original details/consent and owner disposition. Review sales preparation through opportunities, discovery, internal proposal, readiness and draft delivery projects. Restart with the same database to verify persistence.

Model processing is explicit and separately configured. Intake and browser review run no model. The website scenario demonstration is prewritten and fictional. Scoped support reports and review/renewal preparation are now connected locally; live coverage, resolution, measured outcomes and client acceptance remain unverified.

## Understand the packages

- **Connected desktop ZIP:** executable local test workspace, with a shared durable test database kept outside served assets. See [desktop instructions](desktop/README.md).
- **Website ZIP:** only the six public website assets, including both service pages. Static assets alone cannot capture enquiries; the page shows capture unavailable without its backend. This ZIP is not a production deployment.
- **Verified public release candidate:** [build/verify commands and private handoff](website/release-handoff.md) keep the same six files separate from checksums and private release instructions. No production destination/backend or publication is authorized by the build.
- **Launch kit:** internal preparation, operating guides and a static business-flow snapshot. Commercial assumptions, prospect research and templates are internal; keep this kit off public hosting.
- **Standalone HTML previews:** linked static copies of the homepage, service pages and privacy page. They are presentation previews with no working backend or owner access.

Build the static website/launch kit once, without rewriting historical preparation evidence:

```text
python tools/build_price_marketing_launch.py run_once --verify
```

New build checks and fictional demo output go under `review_artifacts`. The builder does not rerun historical public-link/scheduler observations or turn their recorded results into current acceptance.

## Follow the actual operating handoffs

- [Website and publication handoff](website/README.md): current local capture contract and exact remaining production requirements.
- [Enquiry intake/model/review](client_operations/connected-enquiries.md): durable records, attribution, pause, recovery and manual fallback.
- [Local destination handoff](client_operations/connected-destination.md): explicit synthetic intent, fake receipt, bounded attempts and uncertain-write reconciliation. No actual CRM connector or external authority.
- [Sales preparation](client_operations/connected-sales.md): owned next actions, discovery, internal proposals and unverified commercial/intake evidence.
- [Website/AI qualification](client_operations/connected-qualification.md): owner-recorded fit/gaps, baseline attribution and an unsent discussion brief limited to available local demonstration proof.
- [Onboarding/delivery preparation](client_operations/connected-onboarding.md): exact scope, responsibility, QA and training/support requirements; projects remain draft/blocked.
- [Generated website artifact QA](client_operations/connected-onboarding.md#generated-website-artifact-qa--explicit-local-checks): explicit installed-browser tests bind an exact fictional site to a saved draft project; original reports persist and become stale on change. Client acceptance remains separate.
- [Scoped AI delivery rehearsal/handover](client_operations/connected-ai-delivery.md): an exact draft AI deliverable and closed configuration reach nine scripted local component exercises and persistent evidence; no real model, CRM, training completion or client acceptance.
- [Connected support and reviews](client_operations/connected-support.md): owned incidents, uncertainty/fallback records, source counts and proposed renewal/offboarding; no live control or commercial action.
- [Local backup and restored-copy handover](client_operations/connected-recovery.md): consistent private snapshots, checksums and a tested new-file restore with processing held; no automatic startup or external action.
- [Client operating templates](client_operations/README.md): original blank templates and explicitly synthetic demonstration.
- [Positioning/offer hypothesis](commercial/positioning-and-offer.md), [service menu](commercial/service-menu.md), [cost assumptions](commercial/pricing-and-capacity.csv), and [unpublished marketing drafts](marketing/README.md).

## What still needs actual evidence

Select the intended website/domain and verify account access, production capture/storage/private review, privacy/retention, real destination receipts and applicable publication authorization. Verify the chosen model with permitted data before describing a demonstration as real AI. Validate the buyer/problem and approve actual service scope, price, capacity and terms. Agreement/payment/intake, customer-specific delivery, real QA, training and client acceptance are not established by local records or tests.

The current checkpoint is `business_setup/ai_workflow_progress.json`. Riley has re-enabled the existing hourly business task; the latest user instruction and checkpoint govern scheduling authorization. This package creates no schedule or continuous agent loop. Native PC testing remains unverified after the last Desktop Commander usage-limit response; a paired device alone does not establish Windows acceptance.

The [reusable client-website starter](client_website/README.md) builds a separate fictional, scoped site with editable content and connected local enquiry capture. Its draft scope and handover requirements do not authorize real-client production or publication.
