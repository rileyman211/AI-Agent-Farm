# ULTRON Replica v0.50

**Current priority:** complete ULTRON engineering: verify its plans, agents, handoffs and recovery with isolated cloud tests. See [the completion audit](docs/ULTRON_COMPLETION_AUDIT.md) for evidence and remaining acceptance criteria. Existing business lanes remain subject to their separate authorization and paused-state controls.

**Current canonical release:** v0.50. Start with `START_HERE_V050.md`.

v0.46 adds a durable Stripe settlement journal and idempotent payment-to-fulfillment reconciliation. A verified Stripe receipt is journaled before local payment state advances, duplicate provider references are rejected across payment cases, and partial failures can be reconciled without double-queuing paid fulfillment.

See [connector and settlement contracts](docs/CONNECTOR_SETTLEMENT_CONTRACTS.md) for the current source paths, runtime endpoints, evidence boundaries and unverified bridges.

## Upgrading an existing Windows install

Read [local launcher and maintenance safety](docs/LOCAL_LAUNCHER_SAFETY.md) before changing an existing installation. `ULTRON_UPGRADE_WINDOWS.bat` is a startup compatibility alias. The separate updater now requires offline maintenance, preserves local configuration/checkpoints and leaves the runtime stopped. Legacy installations require a verified maintenance-protocol/source-baseline migration before this updater can operate; installed Windows acceptance remains unverified.


## Windows one-click setup

For an explicitly intended live start from a prepared source folder, `ULTRON_ONE_CLICK_WINDOWS.bat` checks required files, creates `data` when needed, and hands off to the direct local Ollama starter. See [current source behavior and prerequisites](START_HERE_V050.md). Windows execution and installed copies remain separate acceptance from cloud tests.
