# ULTRON Replica v0.50

**Current priority:** non-Price Active Cash from evidence-backed buyer discovery through connector-executed outreach, truth-gated payment requests, verified settlement, and paid fulfillment. Price Marketing acquisition remains a fallback.

**Current canonical release:** v0.50. Start with `START_HERE_V050.md`.

v0.46 adds a durable Stripe settlement journal and idempotent payment-to-fulfillment reconciliation. A verified Stripe receipt is journaled before local payment state advances, duplicate provider references are rejected across payment cases, and partial failures can be reconciled without double-queuing paid fulfillment.

See `V0.46_RELEASE_NOTES.md`, `docs/SETTLEMENT_RECONCILIATION.md`, `docs/CONNECTOR_WORK_QUEUE.md`, `docs/GMAIL_CONNECTOR_HANDOFF.md`, `docs/PAYMENT_CLOSE_HANDOFF.md`, and `docs/STRIPE_PAYMENT_CONNECTOR_HANDOFF.md`.

## Upgrading an existing Windows install

If you are already running an older ULTRON folder, do not overwrite it manually. Extract this release separately and run `ULTRON_UPGRADE_WINDOWS.bat`; it creates a full rollback ZIP, preserves mutable state/config, removes the legacy Python `operator.py` collision, validates the upgraded install, and rolls back automatically on failure.


## Windows one-click setup

Double-click `ULTRON_ONE_CLICK_WINDOWS.bat`. v0.50 auto-detects/upgrades the existing install or creates a fresh canonical install without asking for folder paths or confirmation phrases.