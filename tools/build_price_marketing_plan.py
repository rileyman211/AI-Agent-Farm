"""Build a portable, browser-local copy of the Price Marketing planning flow.

This reads configuration and UI sources only. It does not start ULTRON, change
business state, publish a website, or contact any provider.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.price_marketing_plan import build_price_marketing_plan


def _source_text(root: Path, relative: str) -> str:
    path = root / relative
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1 or path.resolve() != path:
        raise ValueError('Snapshot source is missing or is an alias: ' + relative)
    return path.read_text(encoding='utf-8')


def build_snapshot(root: Path, output: Path) -> Path:
    root, output = Path(root).resolve(), Path(output).absolute()
    if any(path.is_symlink() for path in (output, *output.parents)) or (output.exists() and (not output.is_file() or output.stat().st_nlink != 1)):
        raise ValueError('Snapshot output must be a regular non-alias file.')
    plan = build_price_marketing_plan(root)
    # A portable planning snapshot must not offer shortcuts into the installed
    # farm. Preserve its documented business stages, without runtime actions.
    for stage in plan.get('stages', []):
        stage['links'] = []
    # JSON is embedded as inert data; escape markup delimiters even in a local
    # snapshot so configured text cannot terminate the script element.
    payload = json.dumps(plan, ensure_ascii=True).replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')
    styles = _source_text(root, 'frontend/styles.css')
    styles += '\n' + _source_text(root, 'frontend/price-marketing-plan.css')
    script = _source_text(root, 'frontend/price-marketing-plan.js')
    html = '''<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Price Marketing — Business Flow</title>
<meta name="description" content="Business planning flow from offer and website to first sale, delivery and client care.">
<style>''' + styles + '''
body{padding:clamp(12px,3vw,36px)}.pm-snapshot{max-width:1600px;margin:auto}
.pm-snapshot-header{display:flex;justify-content:space-between;align-items:center;gap:16px;margin-bottom:18px}
.pm-snapshot-header p{max-width:600px;color:var(--muted);font-size:12px;line-height:1.6}
.pm-snapshot #app{padding:clamp(12px,2vw,28px)}
.pm-snapshot-foot{color:var(--muted);font-size:11px;line-height:1.7;margin-top:18px}
@media(max-width:700px){.pm-snapshot-header{display:block}}
@media print{body{background:white;color:black}.pm-snapshot button{box-shadow:none}}
</style></head><body><main class="pm-snapshot">
<header class="pm-snapshot-header"><div><div class="eyebrow">PRICE MARKETING CO.</div>
<h1>Business flow</h1></div><p>Plan the path from a clear offer to your first sale and ongoing client care. Select a dot to work through its checklist.</p></header>
<section id="app" class="panel" aria-label="Price Marketing business plan"></section>
<p class="pm-snapshot-foot">Local planning snapshot. Checklists stay in this browser; they do not record payments, approve messages, or run agents. Runtime shortcuts are unavailable in this isolated package. Use the connected desktop launcher for enquiry capture and private owner review. Regenerate this snapshot after preparation changes.</p>
</main><script id="pm-plan-data" type="application/json">''' + payload + '''</script>
<script>''' + script + '''</script><script>
const plan=JSON.parse(document.getElementById('pm-plan-data').textContent);
const app=document.getElementById('app');
app.innerHTML=window.PriceMarketingPlan.render(plan);
window.PriceMarketingPlan.bind(app,plan,{});
</script></body></html>'''
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(html, encoding='utf-8')
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'review_artifacts' / 'price-marketing-business-flow.html')
    args = parser.parse_args()
    print(build_snapshot(ROOT, args.output))


if __name__ == '__main__':
    main()
