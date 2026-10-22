"""Narrow, rollback-backed install; does not touch credentials or send anything."""
import argparse
import ast
import hashlib
import shutil
import uuid
from pathlib import Path

FILES=('engine/price_outreach.py','engine/price_pipeline.py','frontend/price-outreach.html','frontend/price-outreach.js')
PREVIOUS={'engine/price_outreach.py':'16ad29f7f42d030ba866a0c8201607c755ef58768bf74ee8a2835e00207abdd7','frontend/price-outreach.html':'afc5546b9dcc19349732c5d8e30206dbab0161756bf1c83d7f6a20eb01358b0b','frontend/price-outreach.js':'f30c89b864a6e0ec71f516d3ecdfc1f7e1f40254ad7c82974a4df5983f55bfe1'}
PIPE_GET="""        # PRICE_PIPELINE_GET
        if parsed.path == '/api/price-outreach/pipeline':
            return self.json_response(price_pipeline.snapshot())
"""
PIPE_POST="""        # PRICE_PIPELINE_POST
        if parsed.path in ('/api/price-outreach/start','/api/price-outreach/tick','/api/price-outreach/plan-send','/api/price-outreach/send'):
            try:
                if parsed.path.endswith('/start'):result=price_pipeline.start(data)
                elif parsed.path.endswith('/tick'):result=price_pipeline.tick()
                elif parsed.path.endswith('/plan-send'):result=price_pipeline.plan_send(data)
                else:result=price_pipeline.send(data)
                return self.json_response(result)
            except Exception as exc:return self.json_response({'error':str(exc)},400)
"""
GET="""        # PRICE_ASSET_OUTREACH_GET
        if parsed.path == '/api/price-outreach':
            revenue.snapshot(store.state['missions'])
            return self.json_response(price_outreach.snapshot())
        if parsed.path == '/api/price-outreach/export':
            try:
                content=price_outreach.export(int((parse_qs(parsed.query).get('id') or ['0'])[0]))
                self.send_response(200);self.send_header('Content-Type','message/rfc822')
                self.send_header('Content-Disposition','attachment; filename="price-outreach.eml"')
                self.send_header('Content-Length',str(len(content)));self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(content);return
            except (ValueError,KeyError,OSError) as exc:return self.json_response({'error':str(exc)},400)
"""
POST="""        # PRICE_ASSET_OUTREACH_POST
        if parsed.path in ('/api/price-outreach/prepare','/api/price-outreach/approve'):
            try:
                action=price_outreach.prepare if parsed.path.endswith('/prepare') else price_outreach.approve
                return self.json_response(action(data))
            except (ValueError,KeyError,OSError) as exc:return self.json_response({'error':str(exc)},400)
"""
def patched(text):
    marker='# PRICE_ASSET_OUTREACH_GET'
    if marker in text:
        for part in ('# PRICE_ASSET_OUTREACH_POST','price_outreach = PriceOutreach','from engine.price_outreach import PriceOutreach'):
            if part not in text:raise ValueError('Partial installation detected; restore its backup before retrying')
        return pipeline_patched(text)
    replacements=[('from engine.revenue import PriceMarketingRevenueOS, RevenueError','from engine.price_outreach import PriceOutreach\nfrom engine.revenue import PriceMarketingRevenueOS, RevenueError'),
        ('launch_doctor = RevenueLaunchDoctor','price_outreach = PriceOutreach(ROOT, DATA / \'price_outreach.sqlite3\', revenue, engine)\nlaunch_doctor = RevenueLaunchDoctor'),
        ("        if parsed.path == '/api/revenue':",GET+"        if parsed.path == '/api/revenue':"),
        ("        if parsed.path == '/api/revisions/candidates/stage':",POST+"        if parsed.path == '/api/revisions/candidates/stage':")]
    for old,new in replacements:
        if text.count(old)!=1:raise ValueError('Runtime layout differs; no files changed')
        text=text.replace(old,new,1)
    ast.parse(text);return pipeline_patched(text)
def pipeline_patched(text):
    if '# PRICE_PIPELINE_GET' in text:
        if '# PRICE_PIPELINE_POST' not in text or 'price_pipeline = PricePipeline' not in text:raise ValueError('Partial pipeline installation')
        return text
    text=text.replace('from engine.price_outreach import PriceOutreach','from engine.price_pipeline import PricePipeline\nfrom engine.price_outreach import PriceOutreach',1)
    anchor="price_outreach = PriceOutreach(ROOT, DATA / 'price_outreach.sqlite3', revenue, engine)"
    if text.count(anchor)!=1:raise ValueError('Unknown outreach runtime layout')
    text=text.replace(anchor,anchor+'\nprice_pipeline = PricePipeline(price_outreach, external_actions)\nprice_pipeline.ensure_worker()',1)
    text=text.replace('        # PRICE_ASSET_OUTREACH_GET',PIPE_GET+'        # PRICE_ASSET_OUTREACH_GET',1)
    text=text.replace('        # PRICE_ASSET_OUTREACH_POST',PIPE_POST+'        # PRICE_ASSET_OUTREACH_POST',1)
    ast.parse(text);return text
def install(target,source=None):
    target=Path(target).resolve();source=Path(source or Path(__file__).parent).resolve()
    if any(p.lower() in {'$recycle.bin','windows'} for p in target.parts):raise ValueError('Unsafe installation location')
    runtime=target/'runtime.py';index=target/'frontend/index.html'
    if not runtime.is_file() or not index.is_file() or not (target/'engine/revenue.py').is_file():raise ValueError('Not a compatible ULTRON source folder')
    text=patched(runtime.read_text(encoding='utf-8'));html=index.read_text(encoding='utf-8')
    if '/price-outreach.html' not in html:
        marker='<nav id="nav"'
        if html.count(marker)!=1:raise ValueError('Frontend layout differs; no files changed')
        html=html.replace(marker,'<p><a href="/price-outreach.html">Price Marketing outreach</a></p>\n    '+marker,1)
    planned={runtime:text.encode(),index:html.encode()}
    for rel in FILES:
        raw=(source/rel).read_bytes();dest=target/rel
        if dest.is_file() and dest.read_bytes()!=raw and hashlib.sha256(dest.read_bytes()).hexdigest()!=PREVIOUS.get(rel):raise ValueError('Existing add-on differs; preserve customization before upgrading')
        planned[dest]=raw
    for path,raw in planned.items():
        if path.is_symlink() or not path.parent.resolve().is_relative_to(target):raise ValueError('Symlink destination is not allowed')
        if path.suffix=='.py':ast.parse(raw.decode())
    backup=target/'backups'/('price_outreach_'+uuid.uuid4().hex);backup.mkdir(parents=True)
    originals={p:p.read_bytes() if p.exists() else None for p in planned}
    for p,raw in originals.items():
        if raw is not None:d=backup/p.relative_to(target);d.parent.mkdir(parents=True,exist_ok=True);d.write_bytes(raw)
    try:
        for p,raw in planned.items():p.write_bytes(raw)
    except Exception:
        for p,raw in originals.items():
            if raw is None:p.unlink(missing_ok=True)
            else:p.write_bytes(raw)
        raise
    return {'installed':True,'backup':str(backup),'restart_required':True,'emails_sent':0}
def main():
    ap=argparse.ArgumentParser();ap.add_argument('--target');args=ap.parse_args()
    if args.target:target=Path(args.target)
    else:
        candidates=[Path('F:/Documents/Ultron/ULTRON_CURRENT/src'),Path.home()/'Documents/Ultron/ULTRON_CURRENT/src',Path(__file__).parent]
        candidates=list(dict.fromkeys(p.resolve() for p in candidates if (p/'runtime.py').is_file()))
        if len(candidates)!=1:raise SystemExit('Could not select one install safely. Run with --target pointing to your ULTRON src folder.')
        target=candidates[0]
    print(install(target))
if __name__=='__main__':main()
