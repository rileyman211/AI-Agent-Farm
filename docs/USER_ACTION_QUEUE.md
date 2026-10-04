# ULTRON User Action Queue

Purpose: keep genuine operator-only blockers in one place while ULTRON/ChatGPT continues all work that does not require Riley.

Last reset: 2026-10-04

## DO NEXT — operator actions that unlock the passive-income farm

- [ ] **Pull the completed Passive Income Factory build with `ULTRON_GET_LATEST_WINDOWS.bat`.**
  - Active install: `F:\Documents\Ultron\ULTRON_CURRENT\src`.
  - Do not create another ULTRON version folder.
  - The updater handles safe local recovery automatically; do **not** run the separate requeue BAT afterward unless a future diagnostic explicitly asks for it.

- [ ] **After ULTRON restarts: COMMANDER → LIVE MONEY → PASSIVE INCOME COMMANDER → PLAN + RUN THE FARM.**
  - Expected first job: **Passive Income — Two-Product Flywheel** (`passive_income_factory`) only.
  - ULTRON must use host-observed web evidence for niche/demand selection when running through local Ollama research.
  - The factory stays on one audience and builds Product 1 + Product 2 + lead magnet + content cluster + storefront/bundle copy + fulfillment plan.
  - Host packaging creates and validates:
    - `PRODUCT_1_DOWNLOAD.zip`
    - `PRODUCT_2_DOWNLOAD.zip`
    - `LEAD_MAGNET_DOWNLOAD.zip`
    - `PASSIVE_SELLER_LAUNCH.zip`

- [ ] **Review the completed passive factory package when ULTRON reaches AWAITING_APPROVAL.**
  - Approve only after the product files, pricing/storefront copy, audience choice, and QA look acceptable.
  - Approval authorizes local SHIPPING/package completion only; it is not publication, a sale, or a payment.
  - After approved SHIPPING completes, ULTRON automatically queues one same-audience content job using the approved catalog strategy and content cluster. This follow-up remains local/publish-ready until an external publish gate is approved.

- [x] **Canonical updater synced and validated in the existing Windows ULTRON install.**
  - Confirmed active root: `F:\Documents\Ultron\ULTRON_CURRENT\src`.
  - Canonical runtime remains **ULTRON v0.50** with the Windows updater/hotfix line applied.
  - Backup folders such as `_update_backups` and `$RECYCLE.BIN` are never active installs.

- [x] **Safe latest Commander requeue completed.**
  - The repaired updater now performs safe recovery automatically.
  - Approval, SHIPPING, external-action, payment, and uncertain side-effect cases are never blindly replayed.

## WHEN ULTRON NEEDS A REAL EXTERNAL ACTION

- [ ] **Approve or reject a specific publish/listing/account action only after ULTRON has prepared and QA-checked it.**
  - Publishing, marketplace enrollment, affiliate enrollment, account creation, external sends, and spending remain operator-owned gates.
  - A prepared listing or article is not published until there is an external receipt.

- [ ] **Complete login / identity / 2FA / tax / payment-account setup only when the selected distribution channel actually requires it.**
  - Do not create accounts preemptively.
  - Let the first evidence-backed product determine which storefront or publication destination is worth configuring.

- [ ] **Approve a Stripe checkout/payment-link configuration only after a real product/storefront path is selected.**
  - Checkout-link availability is not a sale.
  - Sale/payment success is not settlement, payout, or bank arrival.

## OPTIONAL ACTIVE-CASH SIDE LANE

Passive/semi-passive income is the current primary lane. These remain available but should not displace the passive factory unless Riley explicitly switches to an immediate-cash prompt.

- [ ] Review/submit the prepared Upwork Content Editor & QA application if still open.
- [ ] Review/submit the prepared $250 ForgeForm B2B Prospect Researcher proposal if still open.
- [ ] Use `docs/ACTIVE_CASH_NOW_PROMPT.md` only when intentionally switching Commander back to an immediate-cash sprint.

## AFTER A VERIFIED SALE / PAYMENT

- [ ] Confirm buyer inputs ULTRON cannot infer, if any.
- [ ] Approve final external delivery after the paid deliverable passes QA.

## SECONDARY / NOT URGENT

- [ ] Etsy seller onboarding — intentionally deprioritized.
- [ ] Additional marketplaces — only when the selected product has enough evidence to justify account friction.
- [ ] Price Marketing prospecting/services — keep available, but do not prioritize unless Riley explicitly switches that lane back on.

## RULES FOR MAINTAINING THIS QUEUE

1. Only add tasks that genuinely require the operator: credentials, identity verification, legal/tax choices, 2FA, account authorization, spending approval, external send/publish approval, job acceptance, buyer-supplied facts, or final delivery approval.
2. Do **not** add coding, research, drafting, QA, file generation, testing, GitHub work, or other tasks ULTRON/ChatGPT can perform.
3. Remove or mark tasks complete as soon as evidence confirms completion.
4. Keep the top section short and ordered by current revenue-unlocking value.
5. Never mark payment, settlement, payout, bank arrival, publication, outreach, delivery, or acceptance complete from model text alone.
