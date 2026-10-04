# ULTRON User Action Queue

Purpose: keep genuine operator-only blockers in one place while ULTRON/ChatGPT continues all work that does not require Riley.

Last reset: 2026-10-04

## DO NEXT — operator actions that unlock the most value

- [ ] **Pull the new Passive Income Commander stack with `ULTRON_GET_LATEST_WINDOWS.bat`.**
  - This installs the passive-income-first routing plus the three dashboard prompt presets: **Passive Income Commander**, **Digital Product Factory**, and **Traffic + Affiliate Flywheel**.
  - After ULTRON restarts, leave MODE on **LIVE MONEY** and start with **PASSIVE INCOME COMMANDER**.
  - Expected routing: Money Opportunity Scout → Digital Product Pilot → Content/Affiliate Pilot; current-buyer scouting is demoted to demand validation and should not hijack the passive-income run.

- [ ] **Run `ULTRON_GET_LATEST_WINDOWS.bat` once more to pull the repaired Active Cash workflows.**
  - The updater now runs safe Commander recovery automatically after validation and before restart.
  - Do **not** run the separate requeue BAT afterward unless a future diagnostic explicitly asks for it.
  - This update will retry only allowlisted pre-approval/local failures; approval, SHIPPING, and external-action cases remain blocked.

- [x] **Canonical updater synced and validated in the existing Windows ULTRON install.**
  - Confirmed active root: `F:\Documents\Ultron\ULTRON_CURRENT\src`.
  - Do not create another ULTRON version folder. Keep upgrading the same stateful install in place.
  - Canonical runtime: **ULTRON v0.50**
  - Required Windows installer hotfix: **v0.50.1** `ultron_replica_v0501_windows_hotfix.zip`
  - Active stateful install path: `F:\Documents\Ultron\ULTRON_CURRENT\src`
  - Never select anything under `$RECYCLE.BIN`.

- [x] **Safe latest Commander requeue completed.**
  - Latest batch contained 5 jobs; 2 safe local failures were requeued and 3 were correctly left untouched.
  - Additional QA-loop repair is being handled in code before any further retry.

- [ ] **Launch ULTRON and run Commander in LIVE MONEY mode with the Active Cash NOW prompt.**
  - Prompt is saved at `docs/ACTIVE_CASH_NOW_PROMPT.md`.
  - Goal: current buyer intent first, not Etsy-first inventory building.

- [ ] **Review and submit the prepared Upwork Content Editor & QA application if the posting is still open.**
  - Public role: Content Editor & QA Specialist for IT Marketing Content — observed $20–$30/hour.
  - Prepared pack: `active_cash/proposals/it_marketing_content_editor_qa.md`.
  - Recommended opening bid: $25/hour.
  - User-only step: sign in, verify the live posting, answer any screening questions truthfully, and approve/submit.

- [ ] **Review and submit the prepared $250 ForgeForm B2B Prospect Researcher proposal if the listing is still open.**
  - Prepared pack: `active_cash/proposals/forgeform_b2b_prospect_researcher.md`.
  - Ranked #1 on `active_cash/CURRENT_TARGETS.md` because it is fixed-scope and requires no outreach.
  - User-only step: sign in to Upwork, verify the live listing, review any Connects cost/screening questions, and approve/submit.

## WHEN ULTRON FINDS A REAL OPPORTUNITY

- [ ] **Approve or reject the specific proposal/application/outreach action.**
  - ULTRON should prepare the buyer research, proof sample, scope, price, and draft first.
  - For marketplace/job-board opportunities, apply through the platform unless its rules allow another route.
  - Do not treat a prepared draft as sent.

- [ ] **Complete any platform signup/login/identity step only when required for a specific high-fit opportunity.**
  - Examples may include a freelance marketplace account, job application account, 2FA, identity checks, or profile completion.
  - Do not create accounts preemptively unless a real opportunity justifies the friction.

- [ ] **Approve a Stripe checkout link only for an appropriate direct sale.**
  - Existing direct offers include the $35 Quick Marketing Audit and $49 Same-Day Promo Pack.
  - Checkout-link availability is not a sale.

## AFTER A VERIFIED PAYMENT

- [ ] **Confirm any buyer inputs that ULTRON cannot infer** (business name, URLs, promotion details, source files, or exact agreed scope).
- [ ] **Approve final external delivery after ULTRON finishes and QA checks the paid deliverable.**

## SECONDARY / NOT URGENT

- [ ] Etsy seller onboarding/identity/bank/billing setup — intentionally deprioritized while Active Cash is the focus.
- [ ] Content/affiliate account approvals or publication destinations — only when a prepared campaign has a concrete channel and monetization path.
- [ ] Additional marketplace accounts — only when current buyer research shows enough qualified opportunities to justify setup.

## RULES FOR MAINTAINING THIS QUEUE

1. Only add tasks that genuinely require the operator: credentials, identity verification, legal/tax choices, 2FA, account authorization, spending approval, external send/publish approval, job acceptance, buyer-supplied facts, or final delivery approval.
2. Do **not** add coding, research, drafting, QA, file generation, testing, GitHub work, or other tasks ULTRON/ChatGPT can perform.
3. Remove or mark tasks complete as soon as evidence confirms completion.
4. Keep the top section short and ordered by revenue-unlocking value.
5. Never mark payment, settlement, payout, bank arrival, publication, outreach, delivery, or acceptance complete from model text alone.
