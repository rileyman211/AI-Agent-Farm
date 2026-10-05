# Price Marketing prospect, asset and email integration

Updated October 5, 2026. Narrow add-on for the existing ULTRON installation; it does not replace the farm.

## Install and run

1. Extract this ZIP. Stop ULTRON normally, then run `INSTALL_PRICE_OUTREACH_WINDOWS.bat`. It selects the compatible existing `ULTRON_CURRENT/src` folder only when there is exactly one candidate. If selection fails, run your installed Python with `install_price_outreach.py --target "F:\Documents\Ultron\ULTRON_CURRENT\src"`, substituting the actual source folder. Python 3.10+ is required.
2. Restart ULTRON using its normal launcher. Open **Price Marketing outreach** on the home page.
3. Click **Find 30 businesses and build 5 asset sets**. Alternatively, run `START_PRICE_ASSET_PIPELINE_WINDOWS.bat` from the extracted add-on folder while ULTRON is already running. The local operator connects to port 8765; use `python price_pipeline_operator.py --port YOUR_PORT start` for a different port.

This starts one scout batch. It does not silently create a recurring schedule. It runs on the user's Windows ULTRON PC while ULTRON is running and the PC is awake. This package has not been installed on that PC. It is not hosted by ChatGPT.

The installer preserves credentials, databases, existing workflows and non-Price income lanes. It backs up the existing runtime/home page and any changed add-on files under `backups/price_outreach_<id>`. It updates the previous exact released email add-on, but stops for unknown customization. Only runtime/home-page wiring and four add-on module/page files are written to the installation. No old full farm build is shipped.

## What runs automatically

The existing live scout checks independent local businesses for genuine marketing weaknesses and imports source-backed prospects. The existing asset workflow creates up to five A/B/C sets, with separate PDFs. A is an owner-facing proposal, B a customer-facing concept, and C an internal pitch brief. Only A and B enter outreach emails.

A new preparation worker checks completed asset missions every 30 seconds, including after runtime restart. It assembles pending emails only for scout runs started through this pipeline, matches the CRM recipient and the business's asset mission, requires existing QA PASS and source-backed gaps, and binds the exact PDF bytes. Missing contacts are blocked; no emails are guessed. Crystal Nails, Slizzy McGee's and Super Buffet are excluded from this new campaign. Automatic notes clearly say human recipient/visual review remains outstanding.

The scout still needs a configured live web research provider. Simulation assets are blocked. Model-generated source claims are not independent proof of contact ownership. A PDF header check does not prove a good layout; inspect both PDFs in the existing mission workspace before approval.

Riley's edited email wording remains unchanged. It includes:
- Website: https://rileyfinnprice.wixsite.com/price-marketing
- HiHello: https://hihello.com/p/f3ef5729-fc83-4418-b4cf-d8431e12e6b0
- Sender selected by Riley: Pricemarketing727@gmail.com
- Phone: 727-337-8964

`PRICE_ASSET_PRODUCTION_PROMPT.txt` contains the complete research/asset brief. It is a reusable prompt/reference, not an executed command by itself. Use the new page or operator to start the wired workflow. For a specific existing CRM record, `python price_pipeline_operator.py queue-assets --prospect-id ID` queues its existing asset pack; review and prepare that record through the normal preparation form after completion. The pipeline only auto-assembles emails for its own tracked scout batches.

## Send integration and remaining credential blocker

Review the exact recipient, message and two PDFs. Approve them, choose **Plan send from Price Marketing**, select the configured SMTP connector ID and recipient alias, then **Send this email now**. Downloads of approved `.eml` messages remain available.

The SMTP connector must be configured locally in the existing `config/connectors.json`, with sender `Pricemarketing727@gmail.com`, encrypted transport, a credential environment variable and explicit recipient aliases. Merge the supplied `price_marketing_sender.example.json` row into the existing connectors list; do not replace the rest of the list. The example is disabled with no recipients and no secret. Set `enabled` only when the actual account and intended recipients have been configured. Restart ULTRON after changing connector configuration.

For this local SMTP adapter, a Gmail app password may be used only if the account supports it and has 2-Step Verification. Google prefers Sign in with Google for supported clients; this existing ULTRON SMTP adapter does not implement that OAuth flow. Keep credentials on your PC, not in chat or GitHub. Official references:
- https://support.google.com/accounts/answer/185833
- https://support.google.com/a/answer/176600

The credential variables in the example are `PRICE_MARKETING_SMTP_USERNAME` and `PRICE_MARKETING_SMTP_PASSWORD`; the ULTRON process must inherit them from its launcher environment. Merely creating a variable in a different terminal does not change an already running runtime. No credential was obtained or saved while preparing this add-on.

Gmail is installed in ChatGPT, but the available connections inspected during this work did not include Pricemarketing727@gmail.com. Connecting that account here enables future ChatGPT-assisted mail actions; it does not transfer credentials into the separate local ULTRON process. Local unattended execution still needs its own configured sender credential. This version requires an explicit send action for each reviewed email; it does not send newly discovered cold outreach blindly or schedule follow-ups.

Send attempts are limited to five in any rolling 24 hours. Exact sender, transport, recipient and attachment hashes are rechecked immediately before dispatch. Accepted/uncertain sends block duplicate sends to the prospect or address. A dispatch journal is committed before network I/O. Interrupted sends become UNCERTAIN on restart and are never automatically replayed. Failed attempts are also not automatically retried. SMTP_ACCEPTED means the SMTP server accepted the message; it is not proof of inbox delivery, reply or revenue.

## Validation and limits

21 tests passed: 11 original add-on tests, eight pipeline/dispatch tests and two served HTTP Handler tests. The HTTP checks exercised the actual patched Handler with a synthetic business and mocked SMTP; they did not boot the full farm. JavaScript syntax and Python compilation passed. No external messages were sent.

Broader regression results are not fully green: the integration checkout ran 329 tests with five failures and 14 errors; unchanged main ran 308 with the same five failures and 13 errors, primarily from a missing saved buyer archive and dependent evidence checks. The additional error was a temporary-directory cleanup race in an unchanged engine test. All 33 engine tests passed when rerun in both checkouts. The 21 new integration checks passed independently. These results do not establish that the existing income lanes are ready for live production.

The earlier saved source copy lacked `engine.digital_product_builder`. The current GitHub main source at ab4ffd408370a076ea79d33b56b1795facc273df contains that dependency. After applying this integration to a fresh checkout, the complete runtime started in an isolated simulation copy and passed eight served HTTP checks. This resolves the earlier source-copy startup blocker. No live asset quality, provider authentication, SMTP credential or native Windows installation success is claimed. No old farm source is shipped in the add-on.

Run dedicated tests from this folder with `python -m unittest discover -s tests -p "test_price_*.py" -v`. The standalone add-on runs 11 tests and skips ten integration tests because the existing runtime, auth and connector broker are intentionally not included. To rerun all 21, copy the tests and installer into the complete installed source folder. `proof_runs/smoke_price_outreach.py` also requires a complete farm; it uses an isolated simulation copy and makes no external mail calls.

## Rollback

Stop ULTRON and restore runtime.py and frontend/index.html from the backup printed by the installer. Restore any previous add-on files present in that backup. Preserve data/price_outreach.sqlite3 if retaining queue/send history. Restart normally.
