# Milestone 4 — Direct Employer Application Conversion Pipeline

This is a **local-only operator-confirmed conversion ledger**. ULTRON can research
public job openings and prepare truth-checked application packs. This milestone
tracks the separate real-world process of the operator reviewing and actually
submitting those applications.

It does not apply to jobs, send emails, bypass CAPTCHA, make claims about work
authorization, submit legal attestations, or claim job offers/payments.

## Data flow

1. Buyer Scout imports only **Qualified** `direct_employer_application`
   candidates using public ATS evidence and adversarial verification.
2. The dedicated `direct_employer_application_pack` prepares local evidence,
   fit plan, human-input checklist, resume-tailoring notes, cover-letter draft,
   proof project, and application checklist.
3. Application Conversion synchronizes the qualified candidates from Buyer
   Scout automatically using ULTRON's existing 15-second reconcile loop.
4. Each direct ATS role has one canonical URL key. Multiple scouts seeing the
   same URL update the same row, preserving operator review/submission history.
5. The local desk reports ranked actions. A pack becomes reviewable only if
   the automation job is COMPLETE, host QA is PASS, all five output files are
   physically present, and source evidence has a host fetch receipt.
6. A recent role fetch must be at most 48 hours old. Closed or unverified roles
   are marked **VERIFY_ROLE_IS_STILL_OPEN**, never falsely application-ready.
7. Operator actions are explicit. Nothing is sent automatically.

## Runtime

Storage: `data/application_conversion.sqlite3`, local only. **Never commit
this file or its contents to GitHub.**

Read-only: `GET /api/application-conversion`

Operator-only updates: `POST /api/application-conversion/action`

All API calls inherit ULTRON's existing loopback/token protections.

The regular chat-control command also works:

```powershell
python ULTRON_CHAT_CONTROL_WINDOWS.py applications
python ULTRON_CHAT_CONTROL_WINDOWS.py --json status
```

## On-PC operator actions

Use the exact ATS application URL from the application queue and wrap it in
quotes when it contains `?` or `&`.

```powershell
python ULTRON_APPLICATIONS_WINDOWS.py list
python ULTRON_APPLICATIONS_WINDOWS.py reviewed "https://job-boards.greenhouse.io/example/jobs/123" --confirm I_REVIEWED_THIS_APPLICATION
```

Only after **you** actually submit the application through the employer
website, record the real confirmation ID or exact submitted-application URL:

```powershell
python ULTRON_APPLICATIONS_WINDOWS.py submitted "https://job-boards.greenhouse.io/example/jobs/123" --reference "real-ATS-confirmation" --confirm I_SUBMITTED_THIS_APPLICATION
```

Schedule a follow-up reminder item **in the local queue** (this does not send it):

```powershell
python ULTRON_APPLICATIONS_WINDOWS.py schedule_follow_up "https://job-boards.greenhouse.io/example/jobs/123" --due "2026-10-16T15:00:00-04:00" --confirm I_SCHEDULED_THIS_FOLLOW_UP
```

If you personally followed up, record it:

```powershell
python ULTRON_APPLICATIONS_WINDOWS.py follow_up "https://job-boards.greenhouse.io/example/jobs/123" --confirm I_RECORDED_THIS_FOLLOW_UP --note "Sent follow-up through employer portal"
```

For a real reported interview or offer:

```powershell
python ULTRON_APPLICATIONS_WINDOWS.py outcome "https://job-boards.greenhouse.io/example/jobs/123" --outcome INTERVIEW_REPORTED --confirm I_CONFIRM_THIS_OUTCOME
```

## Truth boundaries and metrics

The dashboard uses labels such as `SUBMITTED_REPORTED`,
`INTERVIEW_REPORTED`, and `OFFER_REPORTED` so it is clear these come from
operator reports, not external proof. It does not guess a salary, number of
applications, interviews, revenue, or job acceptance from agent output.
The `externally_verified_submissions` field is intentionally unknown until
a supported external confirmation integration exists.

A completed package is **not** an application submission, and an offer is
**not** money received.

## Tests

```powershell
python -m unittest tests.test_application_conversion -q
```

This suite is included in `.github/workflows/direct-employer-yield.yml`
and in the full local farm test discovery.
