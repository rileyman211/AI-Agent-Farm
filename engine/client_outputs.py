"""Host-owned fulfillment output contract and source-to-PDF lineage."""
import json
from pathlib import Path
from pypdf import PdfReader
from .sales_assets import SalesAssetRenderer, _sha

BASE = ['output/deliverable.md','output/audit.md','output/client_update.md','output/reporting_plan.md']

def required_outputs(mission):
    params = (mission.get('workflow_pack') or {}).get('params') or {}
    intake = json.loads(params.get('instructions') or '{}')
    count = intake.get('asset_count', 0)
    if type(count) is not int or not 0 <= count <= 10:
        raise ValueError('invalid host intake asset_count')
    media = ['output/media_pack/asset_'+i+'.pdf' for i in 'abc'] if intake.get('photo_pack_required') is True else []
    return media + BASE + [f'output/asset_{i}.md' for i in range(1,count+1)] + (['output/website/index.html'] if intake.get('website_required') is True else [])

class ClientOutputRenderer(SalesAssetRenderer):
    def render_client(self, root, mission):
        rendered=[]
        if any('/media_pack/' in rel for rel in required_outputs(mission)):
            from .photo_renderer import render_media, verify_render
            if (root/'output/media_pack').exists():
                verify_render(root)
            else:
                render_media(root)
        self.footer_text='Client draft - review required before delivery.'
        for rel in required_outputs(mission):
            if not rel.endswith('.md') or rel.endswith('deliverable.md'):
                continue
            src=root/rel
            if not src.exists():continue
            dst=src.with_suffix('.pdf')
            self._render_one(src,dst,'CLIENT DRAFT',src.stem.replace('_',' ').title())
            reader=PdfReader(dst)
            if not reader.pages or not any((p.extract_text() or '').strip() for p in reader.pages):
                raise ValueError('empty/unreadable PDF: '+str(dst))
            rendered.append({'source':rel,'source_sha256':_sha(src),'pdf':str(dst.relative_to(root)).replace('\\','/'),'pdf_sha256':_sha(dst),'pages':len(reader.pages)})
        return rendered

def verify_client(root, mission, inspected):
    required=required_outputs(mission)
    errors=[]
    for rel in required:
        p=root/rel
        if not p.is_file() or not p.stat().st_size:
            errors.append('missing or empty '+rel);continue
        if rel not in inspected:errors.append('WATCHDOG did not inspect '+rel)
        if rel.endswith('.md') and 'PROVENANCE:' not in p.read_text(encoding='utf-8'):
            errors.append('missing provenance '+rel)
    if any('/media_pack/' in rel for rel in required):
        try:
            from .photo_renderer import verify_render
            from .media_qa import inspect_media
            verify_render(root)
            report=inspect_media(root,json.loads((root/'output/media_manifest.json').read_text()))
            if report['status']!='STRUCTURAL_CHECKS_PASS':raise ValueError('media structural QA failed')
        except Exception as exc:errors.append('media pack: '+str(exc))
    receipt=root/'meta/client_output_render.json'
    records=json.loads(receipt.read_text()).get('rendered',[]) if receipt.exists() else []
    by_source={r['source']:r for r in records}
    for rel in required:
        if not rel.endswith('.md') or rel.endswith('deliverable.md'):continue
        record=by_source.get(rel);src=root/rel;pdf=src.with_suffix('.pdf')
        try:
            if not record or record['source_sha256']!=_sha(src) or record['pdf_sha256']!=_sha(pdf):
                raise ValueError('missing or stale export')
            reader=PdfReader(pdf)
            if not reader.pages or not any((p.extract_text() or '').strip() for p in reader.pages):raise ValueError('unreadable PDF')
            if str(pdf.relative_to(root)).replace('\\','/') not in inspected:raise ValueError('PDF not inspected by WATCHDOG')
        except Exception as exc:errors.append(rel+': '+str(exc))
    return errors