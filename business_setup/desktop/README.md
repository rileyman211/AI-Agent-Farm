# Price Marketing — connected desktop preview

This package contains the current local customer website and private owner workspace: enquiry capture/review, opportunities, discovery/proposals, commercial/intake readiness and draft onboarding projects. It is separate from an installed Windows farm. The unfinished support module is excluded.

## Open on Windows

1. Extract the **whole ZIP** into a new ordinary folder. Do not run files from inside the ZIP or replace an installed ULTRON folder.
2. Double-click `START_DESKTOP_TEST.cmd`. It uses an existing Python 3.10+ installation; it installs nothing and needs no administrator access.
3. The launcher opens the website and private owner workspace in separate tabs. If tabs do not open, use the two printed console links. **Keep the owner session link private.** A new launcher session creates a new link.
4. Keep the console open. Ctrl+C stops only these two preview servers. Saved records remain in the data directory printed by the launcher.

The default website is `http://127.0.0.1:8878/`; owner review uses a private session link at port 8877. Both bind to loopback and use one SQLite database. Other computers cannot open these loopback links. Do not publicly forward these servers.

Data defaults to `%LOCALAPPDATA%\PriceMarketing\LocalPreview` on Windows, or `~/.local/share/PriceMarketing/LocalPreview` elsewhere. It is outside the extracted package, so changing package versions does not erase it or accidentally put it in the ZIP. Use fictional details until actual client data handling is approved.

To choose another persistent data location or occupied ports, open a terminal in the extracted folder:

```text
py -3 connected_preview.py --data-dir "C:\Users\YourName\PriceMarketing-Preview-Data" --website-port 8898 --review-port 8897
```

Use your real chosen directory; no data directory inside the extracted package is accepted. `python` can replace `py -3`. A port conflict stops startup, closes any newly bound preview socket and leaves existing processes alone. Do not disable Windows security or run as administrator to bypass a restriction. A failed package/hash check needs a complete fresh extraction.

## Test the connected journey

Visit both service pages. Follow a service enquiry CTA, submit fictional details with an example.com address, and wait for the saved receipt. Open the original enquiry in private review, record an owner decision and inspect its history. Restart with the same data directory and confirm that record and decision remain. The form prepares no automatic send, booking or payment.

For eligible reviewed enquiries, explicitly create an opportunity and use the versioned sales/onboarding preparation forms. Drafts, entered references and simulated results never establish agreement, payment, a sale, client acceptance or permission to start delivery. The browser demonstration is prewritten; no model runs when the package opens or a lead is saved.

`index.html` and `guide.html` explain the package and acceptance steps. `flow.html` is a freshly generated snapshot of prepared stages and recorded gates. It does not scan this Windows installation or launch legacy dashboard modules. Optional `desktop_preview.py` serves only a read-only package/map view at port 8876; it is not the connected intake launcher.

## Checks and boundaries

```text
py -3 connected_preview.py --check
py -3 connected_preview.py --smoke --no-browser --data-dir "C:\Users\YourName\PriceMarketing-Smoke-Data" --website-port 0 --review-port 0
```

`--check` verifies the explicit inventory and packaged timezone, creates no database and exits. `--smoke` starts the two local servers, checks public pages/private reads, then stops; it creates the local database schema but no enquiries. It prints no private session token. Both modes open no browser.

The bundle contains an explicit dependency allowlist, all six public website files, required private UI assets, one synthetic input file and operating instructions. It contains no database, account configuration, `.env`, payment/fulfillment runtime, installed-farm startup file or pending support code. The single IANA `America/New_York` resource supplies business dates on Windows without pip or changing the computer's timezone.

Native Windows execution remains **NOT VERIFIED** until this package is tested on the actual device. Extracted-ZIP Linux/HTTP/browser tests do not prove Windows acceptance. Real-model behavior, external CRM, public deployment, actual commercial evidence, client delivery/acceptance and measured outcomes remain separate live gates. This launcher adds no hourly task or agent loop, sends nothing and charges nothing.
