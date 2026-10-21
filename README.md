# ULTRON Replica v0.50

**Current priority:** complete ULTRON engineering: verify its plans, agents, handoffs and recovery with isolated cloud tests. See [the completion audit](docs/ULTRON_COMPLETION_AUDIT.md) for evidence and remaining acceptance criteria. Existing business lanes remain subject to their separate authorization and paused-state controls.

**Current canonical release:** v0.50. Start with `START_HERE_V050.md`.

v0.46 adds a durable Stripe settlement journal and idempotent payment-to-fulfillment reconciliation. A verified Stripe receipt is journaled before local payment state advances, duplicate provider references are rejected across payment cases, and partial failures can be reconciled without double-queuing paid fulfillment.

See [connector and settlement contracts](docs/CONNECTOR_SETTLEMENT_CONTRACTS.md) for the current source paths, runtime endpoints, evidence boundaries and unverified bridges.

## Upgrading an existing Windows install

If you are already running an older ULTRON folder, do not overwrite it manually. Extract this release separately and run `ULTRON_UPGRADE_WINDOWS.bat`; it creates a full rollback ZIP, preserves mutable state/config, removes the legacy Python `operator.py` collision, validates the upgraded install, and rolls back automatically on failure.


## Windows one-click setup

Double-click `ULTRON_ONE_CLICK_WINDOWS.bat`. v0.50 auto-detects/upgrades the existing install or creates a fresh canonical install without asking for folder paths or confirmation phrases.
