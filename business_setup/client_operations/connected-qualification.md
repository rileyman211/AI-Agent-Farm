# Qualify website and AI work in the owner workspace

The private workspace now connects an opportunity's saved discovery scope to an owner-recorded fit/gap assessment and an internal discussion brief. It helps Riley decide what to ask next, which service to explore and which demonstration evidence can support the conversation. It does not verify a buyer, contact anyone, set a price or start client work.

## Open the connected route

From the current source checkout with existing Python 3.10+:

```text
python tools/price_marketing_preview.py
```

Use the private owner link printed by the launcher. Select an eligible opportunity and save a current discovery revision. In **Website & AI fit · owner review**, choose a provisional route: more discovery, website only, an AI candidate, a combined candidate, not a fit or paused. Record only what the source or conversation supports. All yes/no signals are explicitly operator reports, not independently verified permissions or demand.

The assessment inherits the existing opportunity's owner, next action and due date as a read-only reference. Update those in the opportunity form; the assessment creates no competing task. Saving it leaves discovery/proposals, commercial prices, payments and delivery permission unchanged.

## Review the actual gaps

A website candidate needs a reported website need, page count, source/destination and data permissions, decision contact, named review owner, manual fallback and fit with the saved problem/scope. It does not need an AI provider or a recurring AI task.

An AI candidate additionally needs the reported recurring task, named proposed provider, permitted provider use and system count. The starting pattern allows up to two client-owned systems. Website or combined work is checked against the four-page starter boundary. More pages/systems require separate scope review; they are not automatically added to a package. A decision that conflicts with the saved discovery service is held for review.

Unknown critical details remain discovery gaps. Reported denied permissions, declined interest, restricted actions or work outside the starting boundaries produce a hold. Restricted starting-offer actions include autonomous quotes/bookings, payment handling, bulk outreach, sensitive decisions and unbounded work. A candidate label always remains **unverified**. The restaurant/catering niche is still a buyer-validation hypothesis.

Baseline defaults are blank/unknown. A reported baseline needs its source reference, ordered period, explicit enquiry count and coherent response/unowned metrics. Zero enquiries cannot have a median response time; unowned requests cannot exceed the count. Synthetic enquiries require a `SIMULATED_FIXTURE` baseline. An entered reference or metric does not become an independently verified result. No invented volume threshold, ROI or time-saving promise is generated.

## Use only the available proof

Six named local report sources are selectable: enquiry/recovery, connected website capture, reusable website starter, internal costing, generated-website QA and scripted AI-workflow rehearsal. The application checks each source's expected report identity and recorded passing-test shape, then preserves its SHA256 and metadata. It does not rerun those historical tests or certify a live system. Empty, failed, unrelated, missing or aliased files show as unavailable; an unavailable source cannot be selected as proof. There is no arbitrary file-path input.

Website capture, website QA and AI rehearsal use the same bounded recognizer as the website proof cards. It requires the exact known primary checks, passing counts, explicit unverified live gates and a valid past UTC timestamp; arbitrary positive checks cannot substitute. The new website QA record is limited technical coverage, not a complete accessibility audit. The AI rehearsal used nine scripted exercises: model responses and owner decisions are fixtures, not verified model quality or actual human acceptance.

The saved internal brief includes only the selected proof references and their limits. Those reports establish local technical preparation with fictional inputs. They do not establish real model behavior, connected client accounts, customer demand, a sale, public deployment, client acceptance or measured outcomes. A brief with no proof selected says so explicitly. It remains internal and unsent; the UI contains no send or live-action control.

## Reconcile changes and restarts

Each saved revision preserves its original assessment, discovery scope, selected proof metadata, result, brief and owner. Source/opportunity changes, a newer discovery revision or changed proof files mark the earlier assessment stale. Historical snapshots stay readable without replacing unsaved editing fields. **Start from current scope** explicitly loads a blank assessment against the new source/evidence; recheck the facts before saving.

If a save receipt is lost or unreadable, the form holds another write and preserves the editing fields. Reload the saved assessment/history before deciding what to do next. There is no automatic retry. Restarting on the same database preserves revisions and creates a new private browser session.

The six-entry catalog changes the proof digest, so qualifications and message drafts saved against the older four-entry catalog become stale. Their exact original text, proof snapshots and reviews remain readable. Explicitly review current discovery and use **Start from current scope** to save a current qualification before preparing or reviewing a new unsent draft; no automatic rewrite or approval occurs.

New desktop builds include this module, its shared recognizer, private UI, both qualification/message guides and the six named local evidence records. The previously delivered v3 ZIP remains its earlier snapshot. Local browser/package tests are separate from native Windows acceptance, real buyer discovery, actual provider/account permissions and applicable approval to use customer-facing material.
