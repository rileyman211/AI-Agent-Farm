# ULTRON Replica v0.16 architecture

## Core verified line

`evidence -> ORACLE -> VECTOR -> FORGE -> WATCHDOG -> deterministic HOST QA -> Commander approval -> SHIPPING -> OUTBOX`

All authority layers from V0.11 remain intact. The Price Marketing Revenue OS is an application layer around the verified execution spine, not a bypass around it.


## Live Prospect Scout

`engine/scouting.py` is the host-side enforcement layer for the Commander-supplied Master Local Prospect Finder. The `price_marketing_scout` workflow runs: live discovery -> exact 10-point screen -> mandatory adversarial second pass -> structured shortlist -> WATCHDOG -> Commander approval.

`engine/revenue.py` imports only host-revalidated Strong Leads and Possibilities into the CRM, deduplicates candidate fingerprints, stores source/second-pass metadata, and may enqueue the top N verified Strong Leads for the existing `price_marketing_prospect` pack. Simulation/OpenAI/Ollama providers are rejected for this workflow so demo output cannot be mistaken for current local-business research.

Recurring scouts reuse the durable V0.11 scheduler with `SKIP_IF_OPEN` and an idempotency key tied to each scheduled fire. The scheduler can research/build/QA but cannot approve the shortlist, the sales asset, or an external action.

## Price Marketing Revenue OS

`engine/revenue.py` owns a host-side SQLite CRM (`data/price_marketing.sqlite3`). It stores prospect facts, qualification results, recommended package id, queue/mission linkage, CRM stage and event history.

The Revenue OS never grants model authority over CRM qualification. The host performs a deterministic heuristic from fields explicitly supplied through the CRM. Unknown fields are persisted as unknown/null rather than inferred.

CRM stages:

`NEW -> QUALIFIED -> RESEARCHING -> REVIEW -> READY_TO_VISIT -> CONTACTED -> INTERESTED -> FOLLOW_UP -> CLIENT`

Side states include `NOT_A_FIT` and `NEEDS_ATTENTION`.

Queue/mission state reconciles into CRM automatically until the prospect enters a manual sales stage. Once a human moves a lead into CONTACTED/INTERESTED/FOLLOW_UP/CLIENT, automation does not overwrite that stage.

## Qualification model

`config/price_marketing.json` is the host source of truth for prospect rules and package prices.

The heuristic gives evidence-backed weight to deficiencies such as no/weak website, weak branding, weak Google presence, modest review volume or stale photos. A single material deficiency may qualify a prospect for investigation.

A polished-presence rule marks a prospect `NOT_A_FIT` when the supplied facts show strong website/logo/Google/current-photo signals plus substantial review volume and rating. The resulting score is explicitly heuristic-only.

## Revenue workflow pack

`price_marketing_prospect` in `config/workflow_packs.json` compiles into `price_marketing_revenue`.

The pack locks:

- workflow id,
- AUTO run mode,
- mission/stage token budgets,
- allowed prospect parameters,
- Price Marketing brief template.

Each mission records the pack id/hash/parameters before the first agent thread starts.

## Revenue workflow roles

- ORACLE: `SCOUT + RESEARCHER / PROSPECT INTELLIGENCE`
- VECTOR: `AUDITOR + SALES INTELLIGENCE / OFFER FIT`
- FORGE: `ASSET BUILDER / A+B+C + PITCH KIT`
- WATCHDOG: `QUALITY CONTROL / SALES PACK VERIFICATION`
- SHIPPING: `COMMANDER-APPROVED SALES PACKAGE / LOCAL DELIVERY`

The workflow requires five source deliverables plus explicit `PROVENANCE:` markers. WATCHDOG must inspect every required output and can loop back to FORGE.

## Host-owned sales PDF renderer

`engine/sales_assets.py` renders A/B/C Markdown to three separate PDFs and 300-DPI PNGs using ReportLab + PyMuPDF. This happens after FORGE writes the sales pack and before WATCHDOG/host QA completes.

The renderer:

- reads Price Marketing brand/contact data from host config,
- does not fetch remote assets,
- creates only workspace-confined `output/*.pdf` files,
- records SHA-256 for source, PDF and PNG,
- keeps Asset B prospect-branded/customer-facing rather than Price Marketing-branded,
- writes render metadata under `meta/sales_asset_render.json`.

`engine/quality.py` treats all three PDFs and all three PNGs as required physical artifacts for the revenue workflow.

## Revenue review inbox

`GET /api/revenue` reconciles queue jobs and missions, then exposes CRM counts and a review inbox for prospects whose linked mission is waiting for Commander artifact approval.

Human approval remains the authority boundary. OUTBOX is empty while a revenue mission is in `AWAITING_APPROVAL`.

After approved local SHIPPING finishes, the queue becomes COMPLETE and the CRM advances to `READY_TO_VISIT` unless a human has already placed it in a manual sales stage.

## Existing authority stack

1. Agent filesystem permissions / workspace jails.
2. Deterministic host QA and evidence lineage.
3. Hash-bound Commander artifact approval.
4. Commander Power Console for temporary host-tool authority.
5. Host-owned Action Recipe Bay and connector allowlists.
6. Separate external-action approval for outside mutations.
7. Durable workflow packs/queue/scheduler that never auto-approve.

The Revenue OS does not weaken any of these layers.

## Production Launch Doctor

`engine/readiness.py` is a host-owned preflight around the revenue line. It does not trust a provider-health badge alone. Before recurring Live Scout can be armed, it verifies StarNet mode/link health, five-role floor mapping, native async run support, Price Marketing policies/packs, the PDF/PNG renderer, durable automation and local state.

The final readiness condition is active evidence: an operator-triggered ORACLE probe must produce a successful native StarNet web-read tool lifecycle event. That probe receipt expires after 24 hours. Passive status refresh never spends provider tokens.

`ARM REVENUE MODE` creates or reuses a matching recurring scout schedule; it does not create duplicate schedules when the same area/interval is armed twice.