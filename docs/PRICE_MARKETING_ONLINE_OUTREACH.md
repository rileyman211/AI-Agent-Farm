# Price Marketing Online Outreach Mode

## Goal

Shift Price Marketing from mostly walk-in prospecting to a repeatable online-first sales pipeline while preserving Riley's proven local-business screening and asset standards.

The production path is now deliberately split into two levels:

1. one large **prospect scout** researches up to 30 businesses using the current Master Local Prospect Finder;
2. only the best verified, email-capable leads are promoted into separate **prospect production jobs**, where each business gets its own research, source manifest, Asset A, Asset B, Asset C, QA renders and email draft.

This prevents one oversized mission from producing shallow/generic collateral for eight businesses.

## Source-of-truth prompts

ULTRON must follow:

- `docs/source_prompts/CURRENT_MASTER_LOCAL_PROSPECT_FINDER.md`
- `docs/source_prompts/CURRENT_MASTER_3_ASSET_PRODUCTION.md`
- `docs/PRICE_MARKETING_PREFERRED_EMAIL_TEMPLATE.md`

The first two are repo-level operational transcriptions of Riley's latest master PDFs.

## Daily pipeline

1. Research up to **30** established local businesses.
2. Apply the current Master Local Prospect Finder.
3. Reject polished / chain / inactive / false-positive businesses.
4. Run the mandatory adversarial second research pass on every preliminary Strong Lead.
5. Verify a **public professional** email/contact source for online-ready leads.
6. Rank qualified Strong Leads.
7. Auto-queue up to **8** email-capable Strong Leads into individual `price_marketing_prospect` jobs.
8. For each prospect:
   - verify business facts again,
   - locate usable business media,
   - save visual-source provenance,
   - create exactly Asset A + Asset B + Asset C,
   - host-render business-named PDFs,
   - render 300-DPI QA images,
   - create the internal A|B|C side-by-side contact sheet,
   - run the current-master factual/design QA,
   - prepare Riley's preferred email.
9. Only after host QA PASS does the background outreach bridge create a Gmail-ready queue row.
10. Default first email uses **Asset A + Asset B**. Asset C remains internal.
11. Gmail sending remains operator batch-approved.
12. Follow-ups are day 3 and day 7 only after an observed send.

## Asset-source discovery

When local public-web research is enabled, ORACLE may use bounded host tools:

- `web.search`
- `web.fetch`
- `web.media`
- `web.fetch_image`

Downloaded public business imagery is confined to the mission workspace. Every used/researched visual belongs in:

`intelligence/asset_source_manifest.json`

Prefer official business website / official business media. Never invent logos, storefronts, workers, products, menu items, prices, reviews or signage.

## Required final asset files

For each selected prospect:

- `Business_Name_Asset_A_Sales_Growth_Plan.pdf`
- `Business_Name_Asset_B_Customer_Media.pdf`
- `Business_Name_Asset_C_Personalized_Pitch.pdf`

Internal QA also includes the three 300-DPI renders plus:

`Business_Name_ABC_Contact_Sheet_QA.png`

Asset A and Asset B are the default email attachments. Asset C is Riley's internal sales-prep sheet.

## Contact rules

Allowed:

- official business email on the business website,
- official website contact form,
- business contact destination from the Google Business Profile,
- public business social contact path,
- a named owner/manager **business** email only when role and identity are independently verified.

Never guess email patterns or use private/personal contact data.

For email-ready prospects, ULTRON also stores the source URL proving where the public business email/contact came from.

## Riley's preferred first email

The host draft bridge uses the approved short template:

> Hey, this is Riley with Price Marketing. I put together a couple marketing pieces for [Business] and wanted to share them with you.
>
> I've attached them here so you can take a look. If you like the direction, reply here and we can talk about putting something together for your business.
>
> Website: https://rileyfinnprice.wixsite.com/price-marketing
>
> Save my contact: https://hihello.com/p/f3ef5729-fc83-4418-b4cf-d8431e12e6b0
>
> Riley Price  
> Price Marketing  
> 727-337-8964

The optional business-specific observation is intentionally omitted by the deterministic host bridge unless a reviewed drafting layer supplies one. That keeps the default email natural and prevents invented personalization.

## Gmail handoff

ULTRON's local runtime cannot directly invoke ChatGPT's Gmail connector. The background host bridge therefore writes deterministic Gmail-ready queue state to:

`data/price_marketing_online_outreach_queue.json`

The row contains:

- verified recipient,
- source URL,
- subject,
- Riley email body,
- proofed Asset A path,
- proofed Asset B path,
- internal Asset C path,
- prospect/mission IDs,
- draft/send truth state.

Creating a queue row is not a send. Creating a Gmail draft is not a send. An observed send is not a reply or sale.

## One-click launcher

Run:

`ULTRON_PRICE_MARKETING_ONLINE_WINDOWS.bat`

The launcher:

- starts/checks ULTRON,
- preflights Commander routing,
- ensures today's 30-business scout,
- ensures a 24-hour recurring schedule,
- replaces stale older online schedules,
- skips overlapping runs,
- keeps external sending gated.

## Recommended operator workflow

Most days Riley should only need to review the small finished batch:

**8 prospect packs → approve the strongest emails → send → respond to warm replies / call the hottest leads.**

The scouting, first-pass research, source finding, asset production and draft preparation should happen before that human step.
