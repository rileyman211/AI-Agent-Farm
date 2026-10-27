"""Validate and package Price Marketing setup once, with no scheduler or network."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.build_price_marketing_plan import build_snapshot
from engine.price_marketing_plan import build_price_marketing_plan


PUBLIC_ASSETS = ("index.html", "websites.html", "ai-workflows.html", "privacy.html", "styles.css", "app.js")
PREVIEW_PAGES = {
    "index.html": "price-marketing-website-preview.html",
    "websites.html": "price-marketing-websites-preview.html",
    "ai-workflows.html": "price-marketing-ai-workflows-preview.html",
    "privacy.html": "price-marketing-privacy-preview.html",
}
# Reviewed preparation only. A later manifest entry cannot cause arbitrary
# account exports, private records, databases or credentials to enter a ZIP.
PREPARATION_PATHS = {
    'business_setup/client_operations/acceptance-checklist.md',
    'business_setup/client_operations/client-intake.json',
    'business_setup/client_operations/crm-template.csv',
    'business_setup/client_operations/demo-output.json',
    'business_setup/client_operations/demo.py',
    'business_setup/client_operations/expected-output.json',
    'business_setup/client_operations/kickoff-template.md',
    'business_setup/client_operations/monthly-review-template.md',
    'business_setup/client_operations/renewal-offboarding.md',
    'business_setup/client_operations/sample-input.json',
    'business_setup/client_operations/support-runbook.md',
    'business_setup/commercial/discovery-script.md',
    'business_setup/commercial/positioning-and-offer.md',
    'business_setup/commercial/pricing-and-capacity.csv',
    'business_setup/commercial/proposal-template.md',
    'business_setup/commercial/scope/terms-review.md',
    'business_setup/commercial/service-menu.md',
    'business_setup/marketing/content-calendar.csv',
    'business_setup/marketing/first-sale-playbook.md',
    'business_setup/marketing/launch-announcement.md',
    'business_setup/marketing/lead-research-template.csv',
    'business_setup/marketing/measurement-scorecard.csv',
    'business_setup/marketing/outreach-templates.md',
    'business_setup/marketing/prospect-research.json',
    'business_setup/marketing/prospect-research.md',
    'business_setup/verification/automation-mode.json',
    'business_setup/verification/flow-browser-checks.json',
    'business_setup/verification/public-link-checks.json',
    'business_setup/verification/setup-validation.json',
    'business_setup/verification/website-browser-checks.json',
    *('business_setup/website/' + name for name in PUBLIC_ASSETS),
}
GUIDE_PATHS = {
    'business_setup/START_HERE.md', 'business_setup/execution.json',
    'business_setup/client_operations/README.md', 'business_setup/marketing/README.md',
    'business_setup/marketing/demo-script.md', 'business_setup/commercial/website-copy.md',
    'business_setup/website/README.md', 'business_setup/client_operations/connected-enquiries.md',
    'business_setup/client_operations/connected-sales.md', 'business_setup/client_operations/connected-onboarding.md',
}


def _source(root: Path, relative: str) -> Path:
    path = root / relative
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1 or path.resolve() != path:
        raise RuntimeError('A required package source is missing or is an alias: ' + relative)
    return path


def _output(root: Path, output: Path) -> Path:
    raw = Path(output).absolute()
    if any(path.is_symlink() for path in (raw, *raw.parents)):
        raise RuntimeError('Build output cannot use an alias directory.')
    output = raw.resolve()
    if output == root or any(output == root / name or root / name in output.parents for name in ('business_setup','engine','frontend','config','tests','tools','docs')):
        raise RuntimeError('Build output must be separate from source/preparation directories.')
    targets = {'price-marketing-business-flow.html', *PREVIEW_PAGES.values(),
               'PriceMarketing-website.zip','PriceMarketing-launch-kit.zip',
               'price-marketing-synthetic-demo-output.json','price-marketing-build-checks.json'}
    for name in targets:
        target = output / name
        if target.is_symlink() or (target.exists() and (not target.is_file() or target.stat().st_nlink != 1)):
            raise RuntimeError('Generated output must be a regular non-alias file: ' + name)
    return output


def package_outputs(root: Path, output: Path) -> dict:
    root = Path(root).resolve(); output = _output(root, output)
    plan = build_price_marketing_plan(root)
    requested = {item['path'] for row in plan['execution']['stage_work'] for item in row['artifacts']}
    requested.update(check['evidence']['path'] for check in plan['execution']['recorded_checks'])
    if requested - (PREPARATION_PATHS | GUIDE_PATHS):
        raise RuntimeError('Unreviewed preparation paths are not allowed in the launch kit.')
    paths = requested | GUIDE_PATHS | {'business_setup/website/' + name for name in PUBLIC_ASSETS}
    sources = {name: _source(root, name) for name in paths}
    output.mkdir(parents=True, exist_ok=True)
    snapshot = build_snapshot(root, output / 'price-marketing-business-flow.html')
    website = root / 'business_setup' / 'website'
    css = _source(root, 'business_setup/website/styles.css').read_text(encoding='utf-8')
    script = _source(root, 'business_setup/website/app.js').read_text(encoding='utf-8')
    previews = []
    for source_name, target_name in PREVIEW_PAGES.items():
        preview = _source(root, 'business_setup/website/' + source_name).read_text(encoding='utf-8')
        preview = preview.replace('<link rel="stylesheet" href="styles.css">', '<style>' + css + '</style>')
        if '<script src="app.js" defer></script>' in preview:
            preview = preview.replace('<script src="app.js" defer></script>', '')
            preview = preview.replace('</body>', '<script>' + script + '</script></body>')
        for page, filename in PREVIEW_PAGES.items():
            preview = preview.replace('href="' + page, 'href="' + filename)
        path = output / target_name; path.write_text(preview, encoding='utf-8'); previews.append(path)
    destinations = [
        (output / 'PriceMarketing-website.zip', [(website / name, name) for name in PUBLIC_ASSETS]),
        (output / 'PriceMarketing-launch-kit.zip', [(path, relative) for relative,path in sorted(sources.items())] + [(snapshot, 'business-flow.html')]),
    ]
    archives = []
    for destination, entries in destinations:
        # Ordinary Windows archive attributes avoid inherited Linux owner-only
        # extraction permissions. ZIP integrity establishes bytes, not launch.
        with zipfile.ZipFile(destination, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            for path, name in entries:
                info = zipfile.ZipInfo(name, time.localtime(path.stat().st_mtime)[:6])
                info.create_system = 0; info.external_attr = 0x20; info.compress_type = zipfile.ZIP_DEFLATED
                archive.writestr(info, path.read_bytes())
        with zipfile.ZipFile(destination) as archive:
            if archive.testzip() is not None: raise RuntimeError('Archive integrity check failed.')
        archives.append({'path': str(destination), 'files': len(entries), 'sha256': hashlib.sha256(destination.read_bytes()).hexdigest()})
    return {'mode':'ONE_TIME','scheduled':False,'archives':archives,'flow':str(snapshot),
            'static_previews':[str(path) for path in previews], 'static_capture':'UNAVAILABLE_USE_CONNECTED_DESKTOP_PACKAGE',
            'native_windows_acceptance':'NOT_VERIFIED','public_deployment':False}


def run_once(*, verify: bool = False, output_dir: Path | None = None) -> dict:
    output = _output(ROOT.resolve(), output_dir or ROOT / 'review_artifacts')
    output.mkdir(parents=True, exist_ok=True)
    # Keep historical preparation reports/sample output unchanged. A new bounded
    # validation result belongs beside this build, not over an older evidence file.
    commands = [[sys.executable, 'business_setup/client_operations/demo.py', 'one_shot',
                 '--output', str(output / 'price-marketing-synthetic-demo-output.json')]]
    if verify:
        commands += [[sys.executable, '-m', 'unittest', 'discover', '-s', 'tests', '-p', pattern] for pattern in
                     ('test_price_marketing_plan.py','test_price_marketing_execution.py','test_price_marketing_demo.py','test_price_marketing_launch.py')]
        commands += [['node','--test','tests/price_marketing_plan_ui.test.js'], ['node','--check','business_setup/website/app.js']]
    checks = []
    for command in commands:
        started = time.monotonic()
        result = subprocess.run(command, cwd=ROOT, text=True, capture_output=True, timeout=60)
        checks.append({'command':command,'passed':result.returncode==0,'duration_seconds':round(time.monotonic()-started,3),
                       'output_tail':(result.stdout+result.stderr)[-2400:]})
        if result.returncode: raise RuntimeError('Setup check failed: ' + ' '.join(command) + '\n' + checks[-1]['output_tail'])
    result = package_outputs(ROOT, output)
    report = {'mode':'ONE_TIME','scheduled':False,'checks_requested':verify,'checks_passed':True,'checks':checks,
              'scope':'Local source checks and fictional demonstration only. No live AI, native Windows acceptance, deployment, messages, client results or payments.'}
    report_path = output / 'price-marketing-build-checks.json'; report_path.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    return {**result,'checks_passed':True,'verification_report':str(report_path)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['run_once'])
    parser.add_argument('--verify', action='store_true', help='Run focused local tests before packaging.')
    parser.add_argument('--output-dir', type=Path, help='Build output directory; source evidence remains unchanged.')
    args = parser.parse_args()
    print(json.dumps(run_once(verify=args.verify, output_dir=args.output_dir), indent=2))


if __name__ == '__main__':
    main()
