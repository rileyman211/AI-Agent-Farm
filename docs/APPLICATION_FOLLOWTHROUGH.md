# Milestone 5 — Application Follow-Through

The follow-through planner prioritizes **real, operator-confirmed** direct-employer
applications and their local reminders. It does not submit applications, contact
employers, or infer that interviews/offers/payments occurred.

## What is automated

- Rank the next operator task across active applications:
  1. due, operator-confirmed follow-ups (human reviews the draft);
  2. reviewed packs awaiting actual human submission;
  3. stale or closed-role verification;
  4. verified completed packs awaiting human review;
  5. incomplete packs needing an engineering fix;
  6. submitted applications awaiting a reply or a scheduled follow-up.
- Build **draft-only** follow-up wording, preserving a HUMAN INPUT REQUIRED
  signature placeholder.
- Deduplicate roles by canonical application URL.
- Never offer a follow-up draft if there is no operator-confirmed submission
  timestamp.
- Hide rejected/withdrawn roles from the active queue.
- Include operator-reported interviews/offers when a follow-up was scheduled.
- Surface queue counts, next action and ordered tasks through read-only API.
- Clear a pending reminder when the operator explicitly records the follow-up,
  or when the application is rejected/withdrawn.

## Access

Run the normal ULTRON runtime and query:

- `GET /api/application-followthrough`
- `python ULTRON_CHAT_CONTROL_WINDOWS.py followthrough`
- `python ULTRON_CHAT_CONTROL_WINDOWS.py --json status`
- `python ULTRON_APPLICATIONS_WINDOWS.py followthrough`

All of these are **read-only**. They use the existing local loopback API token.

## Recording a real-world action

Use `ULTRON_APPLICATIONS_WINDOWS.py` with its exact confirmation strings to
record an actual human-reviewed application, actual submission confirmation,
follow-up or outcome. See `docs/APPLICATION_CONVERSION.md`.

No software-generated completion counts as a submission. Job offers, interviews
and submitted applications remain **operator-reported** until a trusted external
source explicitly confirms them.

## Test contract

```powershell
python -m unittest tests.test_application_followthrough tests.test_application_conversion tests.test_chat_control -q
```

The full farm and focused Direct Employer Yield CI run these tests in GitHub.
Local runtime activation still requires pulling the latest main on the
authorized Windows PC; GitHub checks do not prove the local bridge is running.
