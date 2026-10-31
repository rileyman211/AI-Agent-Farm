# Walmart Creator shopping-affiliate pilot (draft-only)

This ULTRON vertical is a **content curation and research workflow**, not a Walmart shopping bot, dropshipping bot, or automatic purchase system. It does not imply Creator approval, commissions, payments, buyers, or publication.

## External requirements and evidence

Official source of truth:
- Creator program: https://creator.walmart.com/
- Creator terms (September 2026): https://creator.walmart.com/terms
- Creator 101: https://creator.walmart.com/education/walmart-creator-101
- Walmart site terms: https://www.walmart.com/help/article/walmart-com-terms-of-use/3b75080af40340d6bbd596f116fae5a0/

Before linking or publishing, human must confirm the actual account is accepted, approve every qualifying link in the format provided by Walmart or its Platform, verify terms and product claims, verify the selected Pinterest/social account is eligible, and approve and execute publication. Only officially supplied links are valid; never synthesize or shorten them. Application, program-account connection, checkout, purchases, posting, and payment changes remain separate human actions.

**Walmart's terms prohibit automated scraping/spidering and price tracking/alerting in affiliate content.** No site crawling, bypassing access restrictions, browser robots, affiliate link hijacking, artificial clicks, fake review content or undocumented product images. Do not purchase, dropship Walmart orders or perform marketplace automation in this workflow. Treat the Walmart Creator terms and product facts as dynamic, recheck before publication. Affiliate program approval is not guaranteed.

## Data input contract

The operator may optionally supply authorized product facts and official Creator-generated URLs. Record exactly:
- Source/provenance, access date, approved permission to use data and media, product identifier, title, brand and factual useful features.
- Claim verification status, inventory/price only when timely and necessary, rights to each visual, official URL and affiliate account approval evidence.
- Unverified values MUST be `UNKNOWN`; missing products must not be fabricated.

Do not copy product images from Walmart pages or use generated images that falsely depict actual merchandise. Product promotion must be truthful and accurate. If a realistic synthetic performer is used, review Walmart's special disclosure rules. The simplest safe draft uses original text and operator-created rights-cleared graphics.

## Execution gates

1. ORACLE writes `intelligence/walmart_creator_sources.md` with as-of evidence, unknowns, and program status.
2. VECTOR writes `plans/walmart_creator_strategy.md` with one niche, audience rationale and one primary CTA or an explicit unresolved CTA.
3. FORGE writes these **five physical files**:
   - `output/walmart_product_brief.md`
   - `output/walmart_pin_1.md`
   - `output/walmart_pin_2.md`
   - `output/walmart_tracking_plan.md`
   - `output/walmart_publish_checklist.md`
4. WATCHDOG inspects every output and the supporting source/strategy files, records issues in `qa/walmart_creator_report.md`, and blocks unsupported claims and unsafe actions.
5. SHIP packages local drafts only after the workflow's human approval. This is **not** permission to publish.

Do not add this workflow to scheduled agents or activate it in production without separate approval and a successful isolated model mission. It does not modify the live worker, credentials, account status, product links, existing Etsy listings, Pinterest posts, or any other revenue pipeline.

## Verification to promote

- Unit contract tests pass on the relevant commit.
- An isolated workflow mission produces all five nonempty output files with real authorized evidence.
- QA reviews the actual bytes, provenance, disclosure and blocked actions. Report unresolved items, not fabricated completeness.
- Human approves terms, account status, specific content, visuals and actual link destinations.
- Any actual publishing, transaction and tracked earnings are independently evidenced; a packaged draft is not a sale.
