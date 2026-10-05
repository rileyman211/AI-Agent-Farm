# AI Agent Farm — Cross-Chat Sync Protocol

GitHub `rileyman211/AI-Agent-Farm` is the canonical code/configuration source.

## What is automatically shared

- Commits pushed to `main`.
- GitHub Actions/CI results.
- Canonical documentation and user-action queue committed to the repository.
- Any research finding another chat explicitly commits into this repository.

## What is NOT automatically shared

- Another ChatGPT conversation's live scratchpad/reasoning.
- Unsaved research still only present in another chat.
- The local Windows PowerShell screen.
- Local ULTRON runtime/database state until it is exported or pasted.
- A local file merely existing on Riley's PC.

## Local runtime synchronization

Run:

`ULTRON_PROJECT_STATUS_WINDOWS.bat`

It writes:

`data/PROJECT_SYNC_STATUS.json`

This snapshot pulls the live local runtime health, automation queue, Passive Launch state, operator queue, Farm Control state, and passive-publication ledger.

The snapshot is intentionally local and truth-bounded. It does not automatically upload secrets or runtime databases anywhere.

To synchronize another project chat to the exact local run, paste the status output or attach `PROJECT_SYNC_STATUS.json` there.

## Research-chat handoff

Research chats should commit durable findings to:

`research/SHARED_RESEARCH_INBOX.md`

Each entry should include:

- UTC timestamp
- research question
- finding
- source URLs / checked dates
- implications for ULTRON
- whether the finding is current fact, inference, or unresolved
- files/workflows affected

Do not treat uncommitted chat text as canonical engineering state.

## Conflict rule

When chats disagree:

1. Current GitHub `main` + green CI controls code truth.
2. Live `PROJECT_SYNC_STATUS.json` controls local runtime truth.
3. Provider receipts/public observations control external truth.
4. Chat summaries/memory are supporting context only and may be stale.
