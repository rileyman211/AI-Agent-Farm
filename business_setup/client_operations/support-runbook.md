# Support runbook

The [connected private support workspace](connected-support.md) now records owned, project-bound incident reports and review preparation. It performs no live support action and does not turn these proposed defaults into an SLA.

For the isolated local preview, [backup/restore commands](connected-recovery.md) now preserve the workspace history and produce a verified paused copy. This local evidence does not establish hosted/client recovery or an agreed recovery target.

Status: **PROPOSED OPERATING DEFAULTS — NOT AN AGREED CLIENT SLA**

These windows are a draft for capacity planning. They become commitments only when the specific client agreement records the hours, timezone, scope, contact route and named owner. Do not promise 24/7 coverage or a fixed resolution time from this template. One-time purchases do not include ongoing support unless expressly agreed.

Client / project: [fill]
Agreement and support-scope reference: [fill]
Support owner and backup: [fill]
Client incident contact: [fill]
Agreed support channel: [fill]
Agreed covered systems, hours allowance, usage limits and exclusions: [fill]

Proposed coverage for discussion: Monday–Friday, 9am–5pm America/New_York, excluding agreed holidays. Acknowledgement means a person has received and triaged the issue; it does not mean resolution. Outside agreed coverage, the next covered window starts the acknowledgement clock.

| Severity | Example impact | Proposed acknowledgement | First action |
|---|---|---|---|
| Critical | Agreed core workflow is unusable, or an active automation is producing harmful/incorrect external output | Within 4 covered business hours | Pause the affected action where authorized, route work to the client/manual process, identify scope and owner |
| High | A major agreed feature is degraded and a workaround exists | Within 1 covered business day | Confirm impact, apply the agreed workaround and prioritize a correction |
| Normal | Nonblocking defect, content correction or routine question | Within 2 covered business days | Reproduce, clarify the expected result and schedule within the agreed allowance |
| Change request | New feature, new integration, extra revisions or increased usage | Within 2 covered business days | Estimate scope, price and timing; agree the change before implementation |

Actual acknowledgement windows and coverage accepted by the client: [fill or NOT AGREED]
Resolution/update cadence accepted by the client: [fill or NOT AGREED]

## Handle an incident

1. Record incident ID, receipt time/timezone, reporter, affected system, actual impact and evidence. Do not copy credentials or unnecessary customer data.
2. Assess severity with the client owner. Separate an unavailable service from an unverified report.
3. Pause the affected automated action only through authorized controls. Switch to the documented human/manual fallback. Preserve evidence before correction.
4. For uncertain sends, payments or other external actions, check the provider/recorded evidence before retrying. Never infer success or failure merely from a timeout.
5. Assign one owner, next action, next update and due time. Communicate through the agreed channel after the necessary review.
6. Test the correction against normal, duplicate, bad-input and human-handoff cases. Obtain the agreed approval before restoring external operation.
7. Record the cause, correction, customer impact, test evidence and any prevention work. Confirm closure with the client.

## Maintenance when covered

- At agreed intervals, review run failures, pending human reviews, access changes and stale factual content.
- Check only the website/workflows included in the support scope. Record real results and unresolved issues.
- Review direct tool costs, support time and capacity before accepting added work.
- Perform backups/exports and access review according to the client agreement; verify restoration if it is within scope.
- Use the monthly review template to connect work performed with the client's agreed metric and baseline.

Manual fallback / pause instructions: [fill per actual system]
Recovery and access owner: [fill]
Change log location: [fill]
