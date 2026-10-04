# START HERE — ULTRON v0.50 One-Click Windows Setup

This release removes the manual Windows path/confirmation loop.

## What you do

1. Extract the v0.50 ZIP anywhere outside the currently running ULTRON folder.
2. Double-click **`ULTRON_ONE_CLICK_WINDOWS.bat`**.
3. Nothing else is required unless Windows itself blocks Python installation or port 8765 is occupied by a non-ULTRON program.

## What v0.50 does automatically

- resolves or installs a real Python 3.10+ runtime;
- identifies a running ULTRON localhost runtime and stops only that verified listener;
- searches nearby `Documents\\Ultron` trees and common Windows drive locations for real ULTRON installs;
- scores candidates using live state, `.env`, run/outbox history, legacy `operator.py`, version, `src` layout, and the durable install marker;
- excludes the extracted release folder from upgrade candidates;
- chooses the live/stateful install without asking for a path;
- makes a full rollback ZIP before mutation;
- preserves data, runs, outbox, inbox, `.env`, content ledgers, and user config values;
- quarantines legacy `operator.py` before Python-import validation;
- installs the current release and writes `.ultron_install.json` so future releases can find the install directly;
- runs stdlib collision, compile, doctor, and full regression checks;
- automatically rolls back on failed validation;
- starts the validated ULTRON installation automatically.

If no existing install is found, v0.50 creates a deterministic fresh install at `ULTRON_CURRENT\\src` under the nearest `Ultron` documents folder.

## Safety boundary

The one-click installer can migrate local files and start the localhost runtime. It cannot prove external account readiness, sends/replies, payment, Stripe payout/bank arrival, buyer acceptance, publication, commissions, GitHub state, or withdrawable cash.