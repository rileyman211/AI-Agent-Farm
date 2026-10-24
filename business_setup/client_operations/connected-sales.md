# Connected local sales handoff

This is working local record keeping in the existing owner workspace. It connects an explicitly reviewed enquiry to one persistent opportunity, an accountable owner and a dated next action. It does not contact a buyer, arrange an appointment, generate an approved price, record a discovery conversation, accept a proposal or verify payment/sale.

## Open and use it

From the repository root with Python 3.10+, use two terminals and the same database:

```sh
python tools/price_marketing_website.py --db data/price_marketing_sales_test.sqlite3
python tools/price_marketing_review.py --db data/price_marketing_sales_test.sqlite3
```

Open the printed website and private review-session links on the same computer. Keep the review link private. Both services are local and stop with Ctrl+C; neither starts ULTRON, an agent loop or a schedule. The old desktop ZIP does not contain this workflow. Native Windows acceptance is still unverified.

1. On the website, submit fictional details for a website/AI enquiry. Choose follow-up permission only when intended. A receipt means local storage, not external CRM delivery.
2. In owner review, inspect the original request and its permission/issues. Save **Ready for discovery** with a named owner and review note when appropriate. This decision does not create an opportunity automatically.
3. In **Enquiry → opportunity**, enter an opportunity owner, a specific internal next action, a due date and a reason. Press **Create opportunity**. Missing permission/details, sensitive data, an unreviewed source or a stale review prevents the handoff.
4. Use **Sales next actions** to reopen the linked record. Update its owner/action/date, put it on hold or close it as not proceeding. Changes require a reason and retain the earlier history. Include closed records to inspect or explicitly reopen them if the current source is eligible.
5. Keep discovery findings, quote/scope approval, agreement, payment and client acceptance separate. Those are the next sales implementation milestones; this screen cannot mark an opportunity as won or paid.

Due dates are calendar days in **America/New_York**, not appointment times. Past dates are permitted for an overdue backlog. Overdue is calculated when records are read; it does not send reminders. The board shows up to 500 records, ordered by due date; refreshing retrieves current source state and dates.

If a source changes back to needs information or closed, its opportunity remains in history and shows **source needs review**. An active-discovery update is refused until the source is eligible again; hold/closure remains available. A review label alone cannot override absent contact permission or sensitive/missing details.

## Uncertain saves and manual recovery

The UI does not retry writes automatically. A stale, failed, missing or unreadable receipt disables the sales save and preserves the fields. Use **Reload opportunity and source** to inspect what actually persisted and compare the current summary/history with your pending fields before any further save. A lost successful creation reloads its existing linked opportunity. A lost successful update appears in history; do not repeat it just because the original response was lost.

At storage level, the source enquiry has at most one opportunity. An exact replay of its original creation returns the current existing record without reopening or resetting it; changed creation content conflicts. Next-action updates require the current opportunity version and current source-enquiry version. If the local database is unavailable, use the original enquiry and manual owner review; restore the same database and reconcile its history before re-entering changes. Do not create an independent replacement record or infer a sale from a copy/export.

## Existing local API

All routes below use the **private** review server's session header and same-origin write checks. They are absent from the public-preview intake server. Do not put this token in a public site or expose this loopback server as a production CRM.

| Route | Purpose |
| --- | --- |
| GET `/api/opportunities?include_closed=false` | At most 500 due-ordered records, with original data attribution and current source/hold state. |
| GET `/api/opportunities/ID` | Opportunity and immutable action history. |
| GET `/api/enquiries/ID` | Existing enquiry/model/review evidence plus its linked opportunity/history. |
| POST `/api/enquiries/ID/opportunity` | Explicit handoff with `expected_enquiry_version`, `owner`, `next_action`, `next_action_due_date`, `note`. |
| POST `/api/opportunities/ID/update` | The same fields plus `expected_version` and `stage`: DISCOVERY_TO_ARRANGE, ON_HOLD or CLOSED_NO_FIT. |

SQLite tables `price_opportunities` and `price_opportunity_events` share the enquiry database. Creation, its action event and the source-link event commit together. Updates and their history commit together. Original source details and attribution remain unchanged. No external account, billing provider or outbound system is connected by these routes.

## Verification and evidence boundary

```sh
python -m unittest discover -s tests -p test_price_marketing_opportunities.py -v
python -m unittest discover -s tests -p test_price_marketing_review.py -v
python tests/price_marketing_opportunities_browser.py
```

Tests use fictional records. SYNTHETIC sources stay labeled synthetic; website preview inputs remain LOCAL_UNVERIFIED. Source code tests, an opportunity row and a Ready for discovery decision do not establish buyer demand or a customer conversation. The AI pilot has no approved final price; the restaurant/catering niche is still a hypothesis. No message, charge, publication, real AI behavior or client acceptance follows from this local handoff.
