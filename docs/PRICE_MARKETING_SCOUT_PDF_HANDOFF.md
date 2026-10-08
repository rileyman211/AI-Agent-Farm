# Price Marketing Scout → A/B/C → Gmail review handoff

## Current milestone
*Source-qualified data*, not prospect count or vanity output, controls the pipeline. Use the October 8 visual master and the current live-offer catalog. Never call a queued asset request an actual PDF, and never call a local JSON row an actual Gmail draft/send.

### Workflow (implemented)
1. ULTRON scout research: `price_marketing_scout` must complete with nonempty, sourced candidates and the required adversarial second pass. The current two failed scout runs returned **zero qualified businesses** and must not be promoted to success.
2. CRM import: after `import_scout_mission`, `tools.price_asset_handoff.stage_shortlist` screens the normalized shortlist against the existing CRM. Exclude CONTACTED, INTERESTED, FOLLOW_UP, CLIENT, NOT_A_FIT, polished or unverified businesses. Only Strong Leads with an explicit favorable second-pass verdict can be staged.
3. Stage source-preserving build requests in `data/price_asset_handoff/requests/<fingerprint>.json`. A staged request is **NEEDS_SOURCE_BACKED_FORGE_SPEC_AND_LICENSED_PHOTO** and is not email ready. Missing or unconfirmed public professional email becomes **NEEDS_VERIFIED_PUBLIC_EMAIL**; claimed public email must list its original source URL, and is still **RESEARCH_SOURCED_EMAIL_RECHECK_REQUIRED** pending independent check.
4. FORGE must produce `data/price_asset_handoff/specs/<fingerprint>.json` using the full `tests/fixtures/price_le_sample.json` field structure, tailored to sourced evidence for THAT business. Fields include business name/type/verified address/phone, 3 A growth moves, 4-week plan, customer-facing B copy, internal C sales details, dated `evidence[]`, and `photo.file_path`. Use a genuinely licensed/authorized local image, accurately label whether it depicts the real business, and never invent a storefront, actual menu photo, revenue claims or people. The fixture is structural only; copy may not be reused as fact for a different business.
5. Run `python ULTRON_PRICE_MARKETING_ASSET_WORKER_WINDOWS.py`. The worker processes up to 8 requests with completed specs + valid photos, produces **three independent A/B/C PDFs**, preview PNGs, media manifest, QA receipt and **A+B-only private owner-review ZIP**.
6. Creates `data/price_asset_handoff/finished/online_outreach_review_queue.json` for internal review. The separate Asset C remains INTERNAL. This file is NOT Gmail and the worker has no Gmail send or draft-writing credentials.
7. An authorized Gmail integration can later use the approved A+B materials to create Gmail drafts **only after** independent public-contact verification, full visual/factual/rights QA, and postal-address compliance. Exact-draft human approval is required before every external cold-email send. Do not auto-send or claim any send, reply, sale, or bank arrival.

### Known blocker and falsifiability
- Current scout output has no Strong Leads. The last two scout jobs FAILED at the revision ceiling with irrelevant search results or empty candidate lists. New asset requests will stay at zero until valid discovery evidence exists.
- Existing Price Marketing prospect sales-pack workflows generate Markdown briefs, not automatically source-authorized photos/finished PDFs. The Forge JSON + approved photograph step needs to be supplied by a local asset-preparation agent or operator before this worker can produce a proper media piece.
- This release connects the safe data queue and **conditionally automated** A/B/C production. It is not evidence of a newly completed prospect batch or independent photographic/rights verification.

### Standalone CLI
```powershell
python tools/price_asset_handoff.py stage --shortlist "path\to\prospect_shortlist.json" --crm-db "data\price_marketing.db" --out "data\price_asset_handoff"
python tools/price_asset_handoff.py run-ready --requests-dir "data\price_asset_handoff\requests" --specs-dir "data\price_asset_handoff\specs" --out "data\price_asset_handoff\finished"
```
The canonical entrypoint worker uses ULTRON's own `data/price_asset_handoff` directory without manual path entry.

### Safety and QA
- Source URL in prospect research does not establish that a recipient mailbox was independently checked. HOLD outgoing mail for user review and any missing legally required sender details.
- Decline/not-a-fit/client/already-contacted CRM records must not be re-staged automatically.
- Never create more leads than verifiable research produces.
- Limit eight, no overlapping duplicate preview packet, no external messages.
- Rendered-PDF and box geometry checks are machine verified; human visual and licensed-image usage review still required.
