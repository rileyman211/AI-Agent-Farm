# Review website and AI delivery costs in the owner workspace

The executable [internal offer catalog](ai-website-offers.json) now connects to saved discovery scope, persistent cost estimates and history. It creates no quote, customer price, payment link or support subscription. The restaurant/catering niche is still a buyer-validation hypothesis.

Start the current source checkout with an existing Python 3.10+ installation:

```text
python tools/price_marketing_preview.py
```

Use the private owner link printed by the terminal. Select an eligible opportunity and save a current discovery revision with proposed deliverables, acceptance checks, client inputs and handover limits. The **Internal offer & delivery review** card offers compatible website or AI options. A combined discovery can cost either option separately; it does not receive an invented combined-package price.

Review each task's estimated hours, internal labor cost, tool/provider allowance, direct contractors, processing fees, margin and optional price scenario. If the client pays tools directly, explicitly select that treatment. Use the hypothetical-month section to compare new projects and care work against assumed delivery availability and a contingency reserve. Sales/admin time must be allowed separately. Click **Calculate & save internal estimate** to create an immutable revision bound to that discovery scope and catalog.

The defaults are review assumptions, not market-validated prices:

| Internal option | Bounded starting scope | Assumed effort | Assumed direct cost | Modeled price at 60% contribution margin, before processing fees |
|---|---|---:|---:|---:|
| Website starter | At most four pages including home/contact and privacy, optional services/about; up to four services; one form/destination; two proposed revision rounds | 14 hours | $760 | $1,900 once |
| Enquiry-to-owner AI pilot | One workflow; at most two named client-owned systems; grounded assistance, persistent review, failure handling, acceptance and handover; proposed stabilization up to two hours within 14 calendar days | 12 hours | $700 | $1,750 once |
| Optional website care | Existing accepted scope; bounded maintenance, retest and owner review | 2 hours/month | $120 | $300/month |
| Optional AI workflow care | One accepted workflow; bounded triage, configuration/retest and owner review | 4 hours/month | $280 | $700/month |

All rows assume $50/hour internal labor cost. Tool allowances are $60, $100, $20 and $80 respectively. Actual rates/usage, available hours, scope fit, contractor costs and fee treatment must be checked. General overhead and taxes are excluded. The website and care figures are new internal options; they do not replace configured marketing-product prices. No final AI rate is approved.

The earlier [pricing CSV](pricing-and-capacity.csv) remains the preparation source for the existing marketing catalog and the 12-hour/$100 AI-pilot and four-hour/$80 support assumptions. Its spreadsheet formulas are not executed by this application. The executable catalog makes those assumptions and the new website scope explicit; tests verify the earlier $1,750/$700 arithmetic without approving either rate.

## What the saved calculation establishes

Labor cost is estimated minutes × hourly cents / 60, rounded upward to a cent. Direct cost adds agency-paid tools and direct contractors. Modeled fees combine a rounded-up percentage of the scenario price and the entered fixed fee. The target calculation finds a price that covers those assumptions at the desired contribution margin. An entered price scenario exposes its own fees, contribution and margin; a low or loss-making scenario stays visible.

Capacity uses one selected month: available delivery minutes less the reserve, compared with the hypothetical mix. The selected option uses its edited effort; other options use catalog defaults. One AI pilot plus ten AI-care allocations uses 52 of the illustrative 64 usable hours, leaving 12. Those counts are arithmetic, not actual clients, bookings or verified founder availability.

Every record preserves its original scope, catalog, assumptions, result and owner. Changed source decisions, opportunity versions, discovery or catalog mark earlier estimates stale. Use a current saved discovery and explicitly load current option defaults before a new estimate. History can be inspected without replacing unsaved fields. A lost save receipt holds another write until the saved history is reloaded; the interface never retries automatically.

No estimate changes a proposal's `NOT_QUOTED` state or fills commercial/payment fields. Owner price/scope approval, actual client agreement/payment/intake, permitted system access, real provider/destination acceptance, publication authority and client sign-off remain separate requirements. Local tests and modeled margins do not prove demand, profit or measured outcomes.

New desktop builds include the reviewed catalog and private calculator dependencies. The previously delivered desktop v3 ZIP stays its earlier snapshot; this source change does not replace that download or establish native Windows acceptance.
