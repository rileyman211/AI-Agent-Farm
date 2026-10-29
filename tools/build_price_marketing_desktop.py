"""Build the current isolated connected desktop preview from named sources only.

Never copies a database, config, account export, installed farm or arbitrary
engine directory. The two local servers start only when the user runs the pack.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
import time
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.price_marketing_public_assets import PUBLIC_ASSETS, source_file
from tools.price_marketing_website_proof import verify as verify_proof
OWNER_ASSETS = ("index.html", "review.js", "readiness.js", "onboarding.js", "economics.js", "qualification.js", "messages.js", "support.js", "acquisition.html", "acquisition.js", "review.css")
ENGINE_MODULES = ("price_marketing_enquiries.py", "price_marketing_website.py", "price_marketing_review.py",
                  "price_marketing_enquiry_model.py", "price_marketing_enquiry_recovery.py", "price_marketing_opportunities.py",
                  "price_marketing_discovery.py", "price_marketing_readiness.py", "price_marketing_onboarding.py", "price_marketing_economics.py", "price_marketing_qualification.py", "price_marketing_messages.py", "price_marketing_support.py", "price_marketing_acquisition.py",
                  "price_marketing_workspace_recovery.py", "price_marketing_website_qa.py", "price_marketing_client_site.py", "price_marketing_destination.py", "price_marketing_ai_delivery.py", "sqlite_utils.py", "httpauth.py", "providers.py")


def source_files():
    files = {name:"business_setup/desktop/"+name for name in
             ("connected_preview.py", "desktop_preview.py", "START_DESKTOP_TEST.cmd", "README.md")}
    files["price_marketing_proof.py"] = "price_marketing_proof.py"
    files.update({"timezone/"+name:"business_setup/desktop/timezone/"+name for name in ("America/New_York", "README.txt")})
    files.update({"business_setup/website/"+name:"business_setup/website/"+name for name in PUBLIC_ASSETS})
    files.update({"frontend/price-marketing-review/"+name:"frontend/price-marketing-review/"+name for name in OWNER_ASSETS})
    files.update({"engine/"+name:"engine/"+name for name in ENGINE_MODULES})
    files.update({"tools/"+name:"tools/"+name for name in
                  ("price_marketing_enquiries.py", "price_marketing_website.py", "price_marketing_review.py", "price_marketing_workspace.py", "price_marketing_website_qa.py", "price_marketing_destination.py", "price_marketing_ai_delivery.py")})
    files.update({"business_setup/client_operations/"+name:"business_setup/client_operations/"+name for name in
                  ("connected-enquiry-sample.json", "connected-enquiries.md", "connected-sales.md", "connected-onboarding.md", "connected-destination.md", "connected-ai-delivery.md", "connected-qualification.md", "connected-messages.md", "connected-acquisition.md")})
    files["business_setup/marketing/prospect-research.json"] = "business_setup/marketing/prospect-research.json"
    files["business_setup/commercial/ai-website-offers.json"] = "business_setup/commercial/ai-website-offers.json"
    files["business_setup/client_operations/workspace-schema.json"] = "business_setup/client_operations/workspace-schema.json"
    for name in ("enquiry-recovery-local.json", "connected-preview-session-local.json", "client-website-starter-local.json", "offer-economics-local.json", "website-delivery-qa-local.json", "scoped-ai-delivery-local.json"):
        files["business_setup/verification/" + name] = "business_setup/verification/" + name
    return files


HUB = '''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Price Marketing — connected desktop preview</title><style>body{max-width:850px;margin:50px auto;padding:0 24px;font:17px/1.7 Arial,sans-serif;color:#173f31;background:#f6f3eb}a{color:inherit}code{font-size:14px}</style>
<h1>Price Marketing — connected local preview</h1>
<p>Extract this whole folder, then run <strong>START_DESKTOP_TEST.cmd</strong> on Windows with an existing Python 3.10+ installation. It opens the website and a private owner workspace using one persistent local database.</p>
<p>At the default ports, the customer website is <a href="http://127.0.0.1:8878/">http://127.0.0.1:8878/</a>. Use the private owner link printed by the launcher; keep it private. A file opened directly cannot capture an enquiry.</p>
<p><a href="flow.html">Prepared business-stage map</a> · <a href="guide.html">Connected acceptance guide</a></p>
<p>The stage map is a source-preparation snapshot. Actual AI behavior, external CRM, payment, publication and client acceptance remain separate requirements.</p>
<p>No installed farm, model, schedule, message, payment or public deployment is started. Ctrl+C stops this preview. Saved records remain in the selected data directory outside this package.</p></html>'''

GUIDE = '''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Price Marketing — connected acceptance guide</title><style>body{max-width:850px;margin:50px auto;padding:0 24px;font:17px/1.7 Arial,sans-serif;color:#173f31;background:#f6f3eb}code{font-size:14px}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:13px}a{color:inherit}</style>
<p><a href="index.html">Package home</a></p><h1>Check the connected desktop preview</h1>
<p>Use fictional business details and an example.com email address. This verifies local records, not a real customer, model response, sale or launch.</p>
<ol><li>Run START_DESKTOP_TEST.cmd. Confirm the console prints separate website and private owner links plus the persistent data directory. It should open two browser tabs.</li>
<li>Open both service pages, then follow their enquiry buttons. Confirm the service is selected and editable.</li>
<li>Submit a fictional enquiry. A confirmed receipt means the local database saved it. The form cannot send a customer message or run AI.</li>
<li>In private owner review, find the same original enquiry, consent and service. Save an explicit owner disposition. Reopen it and confirm the decision/history remain.</li>
<li>On a current complete Ready for discovery record with follow-up permission, explicitly create an opportunity. Review discovery, proposal, readiness and draft-project preparation. These records never prove agreement, payment, a sale or permission to start client production.</li>
<li>Stop the launcher with Ctrl+C, then restart with the same data directory. Confirm the enquiry and review survive. A changed private session link is expected; use the new link.</li>
<li>If a port is occupied, keep the existing service or choose different ports. Never stop an unrelated process or run as administrator to bypass a restriction.</li></ol>
<p>For a private terminal-only launch: <code>python connected_preview.py --no-browser --data-dir "PATH OUTSIDE THIS PACKAGE"</code>. Optional ports: <code>--website-port 8898 --review-port 8897</code>.</p>
<p>Native Windows acceptance must be recorded on the actual computer. Linux extracted-ZIP tests do not establish it. The IANA New York business timezone is packaged so no timezone dependency installation is required.</p>
<h2>Private workspace backup and restoration</h2>
<p>New packages include an explicit local recovery tool. Choose paths outside this package and keep backups private. Create the new restored data folder first. The existing source/backup is never replaced; a restore adds a processing pause and starts no server or action.</p>
<pre>python tools/price_marketing_workspace.py backup --db "PRIVATE_DATA_DIR/price_marketing_preview.sqlite3" --destination "PRIVATE_DATA_DIR/new-backup"
python tools/price_marketing_workspace.py verify --backup "PRIVATE_DATA_DIR/new-backup"
python tools/price_marketing_workspace.py restore --backup "PRIVATE_DATA_DIR/new-backup" --destination "NEW_PRIVATE_DATA_DIR/price_marketing_preview.sqlite3"
python connected_preview.py --data-dir "NEW_PRIVATE_DATA_DIR" --no-browser</pre>
<p>Use the newly printed private owner link and confirm Processing paused. Reconcile previous attempts before any separately authorized unpause/provider use. Checksums detect change, not authenticity; the local 64 MiB tool is not verified hosted/client recovery. No backup schedule or automatic retry is created.</p>
<h2>Scoped AI delivery rehearsal</h2><p><a href="business_setup/client_operations/connected-ai-delivery.md">The AI delivery guide</a> connects an existing saved AI/combined draft deliverable to a closed reusable configuration, nine explicitly scripted local exercises and original project-bound handover evidence. Use <code>tools/price_marketing_ai_delivery.py</code> to inspect and explicitly run; reads do nothing. Provider responses and owner decisions are fixtures. No real AI/CRM, client training/acceptance or production start is verified.</p>
<h2>Local fake destination</h2><p><a href="business_setup/client_operations/connected-destination.md">The local destination guide</a> describes the bundled explicit CLI: reviewed synthetic enquiry, durable intent, separate fake SQLite write/receipt, bounded explicit attempts and read-only reconciliation. Opening private owner history never dispatches. Keep fake files outside this package. A restored workspace is paused; preserve the separate fake destination and original keys before reconciliation. No real CRM adapter or external authority is enabled.</p>
<h2>Fictional website artifact QA</h2><p>The private draft-project panel can show saved local website QA and stale artifact/project evidence. New packages include <code>tools/price_marketing_website_qa.py</code> for explicit inspect/run commands against an existing generated fictional site outside this package. Inspect prints the exact project and manifest hashes/pages to review before running. Run needs an existing Playwright/Chromium installation; this package installs neither. Missing tools fail without recording a pass. Only the four website technical checks are reported; prose scope fit, AI tests, client acceptance and release stay separate. New planning revisions require fresh QA; the original evidence stays in history.</p></html>'''


def build_desktop(root: Path, destination: Path) -> dict:
    root, destination = Path(root).resolve(), Path(destination).resolve()
    archive_path = Path(str(destination)+".zip")
    if destination.exists() or archive_path.exists():
        raise FileExistsError("Use a new desktop package folder and ZIP path; existing work is preserved.")
    verify_proof(root)
    files = source_files()
    for relative in files.values():
        try:
            source_file(root, relative)
        except RuntimeError as error:
            raise ValueError(str(error)) from error
    destination.mkdir(parents=True)
    for relative, source_name in files.items():
        target = destination/relative; target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root/source_name, target)
        if relative.endswith(".cmd"):
            target.write_bytes(target.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    (destination/"index.html").write_text(HUB, encoding="utf-8")
    (destination/"guide.html").write_text(GUIDE, encoding="utf-8")
    # Avoid namespace resolution selecting an unrelated installed engine package.
    (destination/"engine/__init__.py").write_text('"""Isolated Price Marketing preview modules; no startup actions."""\n', encoding="utf-8")
    # Rebuild from today's source/recorded gates instead of recycling a stale
    # artifact. The static snapshot keeps runtime module navigation disabled.
    from tools.build_price_marketing_plan import build_snapshot
    build_snapshot(root, destination/"flow.html")
    inventory = []
    for path in sorted(destination.rglob("*")):
        if path.is_file():
            content = path.read_bytes()
            inventory.append(dict(path=path.relative_to(destination).as_posix(), sha256=hashlib.sha256(content).hexdigest(), size=len(content)))
    identifier = hashlib.sha256(json.dumps(inventory, sort_keys=True).encode()).hexdigest()[:16]
    manifest = dict(package_id="price-marketing-connected-"+identifier, mode="CONNECTED_LOCAL_DESKTOP_PREVIEW", scheduled=False, files=inventory)
    (destination/"package-manifest.json").write_text(json.dumps(manifest,indent=2)+"\n",encoding="utf-8")
    with zipfile.ZipFile(archive_path,"x",compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(destination.rglob("*")):
            if path.is_file():
                info = zipfile.ZipInfo((Path(destination.name)/path.relative_to(destination)).as_posix(),time.localtime(path.stat().st_mtime)[:6])
                info.create_system=0; info.external_attr=0x20; info.compress_type=zipfile.ZIP_DEFLATED
                archive.writestr(info,path.read_bytes())
    with zipfile.ZipFile(archive_path) as archive:
        if archive.testzip() is not None:
            raise ValueError("Desktop archive integrity check failed.")
    return dict(folder=str(destination),archive=str(archive_path),package_id=manifest["package_id"],files=len(inventory),
                archive_sha256=hashlib.sha256(archive_path.read_bytes()).hexdigest(),scheduled=False,
                mode="CONNECTED_LOCAL_DESKTOP_PREVIEW",native_windows_acceptance="NOT_VERIFIED")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination",type=Path,required=True)
    args=parser.parse_args()
    print(json.dumps(build_desktop(ROOT,args.destination),indent=2))


if __name__=="__main__":main()
