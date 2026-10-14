# Etsy winner scout — initial read-only market evidence
Date: 2026-10-14
Status: evidence packet for review; not a successful run of Windows ULTRON. No uploads, copying, purchases, fees, publishing, or Etsy API changes.

## Owned listing IDs (supplied by owner; not yet verified in Shop Manager)
- Plumbing `4591641972`: https://pricemarketing.etsy.com/listing/4591641972/plumbing-social-media-templates-12-posts
- Pool service `4591649998`: https://pricemarketing.etsy.com/listing/4591649998/pool-service-social-media-templates
- HVAC `4591653928`: https://pricemarketing.etsy.com/listing/4591653928/hvac-social-media-kit-12-editable-svg
- General marketing `4594601609`: https://pricemarketing.etsy.com/listing/4594601609/marketing-templates-social-media

Keep the four existing $25 prices unchanged; **that price is an owner instruction, not an authenticated current-price observation**. Their page fetches were blocked; never treat source ZIP hashes as proof of the file currently attached to Etsy. The fourth product's actual title, formats and buyer ZIP must be inspected in the account before proposing exact seller claims.

## Strong observed shops and relevant competitor products
These are **shop-wide publicly displayed cumulative Etsy sales**, NOT sales of an individual example listing. Prices are ephemeral observations; recheck before drawing conclusions.

1. **ProsperousPrintables** (https://www.etsy.com/shop/ProsperousPrintables):
   - A related 50-editable-post HVAC listing: https://www.etsy.com/listing/1419153999/hvac-social-media-templates-50-editable
   - Public shop signal: approximately 54.6k shop-wide sales, shop rating 4.8 with approximately 3.8k reviews, seven years on Etsy, observed October 14, 2026.
   - HVAC item signal: **17 item reviews**; displayed listing sale price $5.00 (nominal original $19.99), 50 editable Canva posts; don't misstate its 3.8k shop reviews as item reviews.
   - Plumbing example https://www.etsy.com/listing/1869253366/plumber-instagram-templates-100-social has approximately 2 item reviews, but belongs to the same high-sales shop; its displayed market price may vary.
   - Operational pattern to research: trade-specific evergreen kit variations, cross-selling to related services, screenshots showing before/after editability, specific file-delivery directions.

2. **TheAveryShopp** (https://www.etsy.com/shop/TheAveryShopp):
   - Pool templates example https://www.etsy.com/listing/4499045391/pool-service-instagram-post-templates
   - Public shop signal: approximately 2.1k shop-wide sales, shop rating 4.9 with 131 shop reviews, about 2.5 years on Etsy.
   - This specific pool item had one review at observation, NOT 131; category marketplace showed its 130+ templates at about $4.40 sale price, subject to location/promotions.
   - Operational pattern: volume-based trade template bundles, clearly stated editor compatibility and source-vs-download details, FAQ, broad related-category catalog.

3. **NayyabCreation** (https://www.etsy.com/shop/NayyabCreation):
   - Plumbing example https://www.etsy.com/listing/4465595844/plumber-instagram-templates-canva
   - Public shop signal: 430 shop-wide sales, approximately 21 shop reviews, about nine months on Etsy. Item had one review at observation.
   - Public page described 40 Instagram feed templates, 40 stories, 12 carousels and 20 highlight covers; market search displayed about $25 but the listing price is dynamic.
   - Operational pattern: a small integrated mini-branding package with multiple visual formats, not just isolated squares.

## Product-market implications for the current $25 PriceMarketing kits
- Price comparison: category results include many $4–$15 sale offers with 40–130+ template claims; PriceMarketing's locally verified 24 SVG/24 PNG + PDF packages should compete via genuine specificity, superior usability, image quality and truthful differentiated features, not by inventing file count, claiming Canva, or claiming business results.
- Gallery: readable close-up of true square and vertical examples, exact delivered file counts, explicit SVG-editing instructions, phone-size preview and practical end-use cases. No vendor watermarks or competitor layout imitation.
- Positioning: replace generic `social media templates` description with niche-specific problems solved (seasonal maintenance, pre-visit FAQs, booking availability prompts) **only if those assets actually exist**.
- Email or social growth: caption suggestions and owned-site educational guides only; posting or messages require separate owner approval.

## Next ORIGINAL product briefs to validate
1. **Pool Service Seasonal Customer Education Kit**: original 24 seasonal/FAQ social graphics plus 12 caption blocks, optional one-page printable maintenance checklist clearly marked nontechnical. Independent art, no copied catalog, no legal or water chemistry claims without expertise review.
2. **HVAC 52-Week Questions/Answers Calendar**: spreadsheet/CSV content calendar, industry-factual approval column, seasonal variants, editable SVG/PNG visual set; review climate differences and safety language.
3. **Plumbing Estimate-Request Intake + GBP Content Kit**: editable customer inquiry checklist plus local Google Business Profile post images and caption examples; no legal service agreement or promised leads.

These are research-led **hypotheses**, not confirmed profitable products. Require originality screening, customer usefulness, file-generation tests, QA and human approval.

## Windows ULTRON integration once machine is reachable
- Import `config/etsy_owner_listing_registry_review_20261014.json` as owner-provided **identity reference**, but do not force-pass the four-listing host QA because Etsy account title, tags, current live prices and digital attachments remain unverified.
- Attach sourced public research records (shop URL, listing URL, observed_at, shop-wide sales, **individual listing review count**, list price/sale price, editor format, customer friction) to a daily read-only scout lane. Never scrape private accounts or treat review counts as direct revenue.
- Score opportunities by observed demand strength, saturation, production feasibility with actual native SVG/PDF/PNG/CSV, differentiation, legal/IP risk and $25 value proposition.
- Deduplicate by normalized listing ID; retain prior observations and detect changes. Three failed public-fetch attempts should pause the affected source, not loop forever. Unsupported webpages must be recorded as unavailable instead of guessed.
- Produce `research/etsy_winners/YYYY-MM-DD.json`, a three-opportunity shortlist and an owner-reviewed brief; NEVER publish, merge, outreach, pay, or overwrite existing listing assets.
- Only reopen existing sales mission `1f995944-5cc8-4300-b15e-cf13335b70d1` after validating its external-account requirements. Keep `active_cash_buyer_scout` schedule disabled.

## Sources
- https://www.etsy.com/listing/1419153999/hvac-social-media-templates-50-editable
- https://www.etsy.com/listing/1869253366/plumber-instagram-templates-100-social
- https://www.etsy.com/listing/4499045391/pool-service-instagram-post-templates
- https://www.etsy.com/listing/4465595844/plumber-instagram-templates-canva
- https://www.etsy.com/market/plumbing_social_media
- https://www.etsy.com/market/hvac_social_media_templates
- https://www.etsy.com/market/pool_service_social_media_templates

Public listing/shop content fetched via linked marketplace search results on October 14, 2026. Price/review counts may vary by day, location and Etsy promotion.
