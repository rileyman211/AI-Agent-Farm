# Price Marketing client operations pack

This is a one-time setup pack for taking a genuine enquiry through scope, verified payment, delivery, support and exit. The files are ready to copy for the first real client. Blank fields are intentionally unfilled; they do not represent customers, agreements, payments or accepted support commitments.

## Current connected workspace

The local website now saves enquiries into durable owner review. From there, explicit owner actions prepare opportunities, discovery, internal proposals, agreement/payment/intake readiness and scope-linked delivery drafts. See [START_HERE](../START_HERE.md), [connected enquiries](connected-enquiries.md), [sales](connected-sales.md) and [onboarding](connected-onboarding.md). The connected desktop ZIP packages this implementation separately from the installed Windows farm.

These records do not verify real AI behavior, buyer conversations, agreement, payment, rights/access or client acceptance. Production/client work remains held until the corresponding actual requirements pass. Intake and browser review invoke no model or outgoing communication. The support-record draft is incomplete and disconnected.

## Original blank operating templates

Use these templates only for information/evidence actually supplied:

1. Use the connected intake/owner workspace for its durable local records. `crm-template.csv` is a blank import/reference format; it is not a connected external CRM or a second source of verified customers.
2. Copy the `template` in `client-intake.json` into the client's project folder. Its `schema` describes the required information. Request account invitations and the minimum roles needed; never collect passwords, API keys, recovery codes or card details in this pack.
3. Agree the exact scope, commercial terms and acceptance criteria. Use `kickoff-template.md` after the existing agreement, payment and onboarding gates pass.
4. Complete `acceptance-checklist.md` with physical evidence and actual client review before launch or final delivery.
5. Agree any ongoing support in writing before treating `support-runbook.md` as a client commitment. Use `monthly-review-template.md` for actual observed outcomes.
6. Use `renewal-offboarding.md` when the agreement ends, renews or changes.

The configured $29 Starter, $35 Quick Marketing Audit and $49 Same-Day Promo Pack have different scopes and fulfillment paths. A DIY download does not become a recurring service automatically. The $49 Growth Kit and $149 Custom Launch remain disabled in canonical configuration. These templates do not enable them. An AI workflow pilot is a proposed expansion until its scope, access, delivery capability and commercial terms are agreed.

## Runnable demonstration

`demo.py` is an actual offline implementation using synthetic records and reserved example addresses. It validates enquiries, detects duplicate records, creates a human review queue and prepares one follow-up draft where the sample permissions allow it. It never sends, connects to an account, approves a lead, changes payments or starts a recurring process.

Run once and exit:

```sh
python business_setup/client_operations/demo.py one_shot --input business_setup/client_operations/sample-input.json --output business_setup/client_operations/demo-output.json
```

`expected-output.json` is the deterministic expected result. `demo-output.json` is the saved result from the completed demonstration run. Both are explicitly synthetic. Re-running the command replaces the demo output with the same result; it does not ingest into the live CRM.

Test from the repository root:

```sh
python -m unittest discover -s tests -p test_price_marketing_demo.py -v
```

Real operation still needs a selected form/inbox integration, real contact permissions, an accountable reviewer, agreed scopes, actual account invitations and the existing verified-payment/fulfillment path. No hourly job or scheduler is installed by this pack.
