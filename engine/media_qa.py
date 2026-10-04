"""Structural media QA. Passing this module never proves human design quality or rights."""
import hashlib
import json
from decimal import Decimal,InvalidOperation
from pathlib import Path
from urllib.parse import urlparse
from PIL import Image
from pypdf import PdfReader

ROLES={'A':'owner_growth_plan','B':'customer_advertisement','C':'internal_pitch_sheet'}

def safe_file(root,relative):
    if not isinstance(relative,str) or not relative:raise ValueError('relative file path required')
    path=(root/relative).resolve()
    if not path.is_relative_to(root.resolve()):raise ValueError('file path escapes mission workspace')
    if not path.is_file():raise ValueError('file does not exist: '+relative)
    return path

def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def inspect_media(root,manifest):
    root=Path(root);checks=[];pdfs=[];fingerprints={};unknown=[]
    def check(name,ok,detail):checks.append({'name':name,'ok':bool(ok),'detail':detail})
    if not isinstance(manifest,dict):return {'status':'BLOCKED','checks':[{'name':'manifest','ok':False,'detail':'Manifest must be an object'}],'human_design_review':'pending'}
    if (root/'output/media_pack/render_receipt.json').exists():
        try:
            from .photo_renderer import verify_render
            verify_render(root,manifest)
            check('renderer_lineage',True,'Brief, approvals, photos, manifest and exported PDFs match the renderer receipt.')
        except Exception as exc:check('renderer_lineage',False,str(exc))
    check('business_named',isinstance(manifest.get('business'),str) and bool(manifest['business'].strip()),'Manifest needs the business name; factual accuracy remains a source review.')
    assets=manifest.get('assets',[])
    if not isinstance(assets,list):assets=[]
    check('three_distinct_assets',len(assets)==3 and {a.get('id') for a in assets if isinstance(a,dict) and isinstance(a.get('id'),str)}==set(ROLES),'Exactly A, B and C are required.')
    registry={}
    try:
        approval_file=safe_file(root,'input/media_approvals.json')
        fingerprints['input/media_approvals.json']=sha(approval_file)
        approvals=json.loads(approval_file.read_text(encoding='utf-8'))
        registry={p['id']:p for p in approvals.get('photos',[]) if isinstance(p,dict) and isinstance(p.get('id'),str)}
    except Exception as exc:
        check('staged_photo_approvals',False,'Approved-photo registry must be staged in input/media_approvals.json: '+str(exc))
    photo_ids=set();photos=manifest.get('photos',[])
    if not isinstance(photos,list):photos=[]
    for photo in photos:
        if not isinstance(photo,dict):check('photo_record',False,'Photo must be an object');continue
        ident=photo.get('id');valid_id=isinstance(ident,str) and bool(ident) and ident not in photo_ids
        check('photo_unique_id',valid_id,'Each photo needs a unique ID.')
        if valid_id:photo_ids.add(ident)
        approval=registry.get(ident,{}) if isinstance(ident,str) else {}
        check('photo_approval_'+str(ident),approval.get('approved') is True and approval.get('path')==photo.get('path') and bool(approval.get('source_reference')) and approval.get('rights_basis') in {'owner_supplied','licensed','owned'},'Approval must come from the staged input registry. Rights fields are user attestations, not independently verified.')
        try:
            path=safe_file(root,photo.get('path'));check('photo_in_input_'+str(ident),path.is_relative_to((root/'input').resolve()),'Photo must be an immutable staged input file.')
            fingerprints[str(path.relative_to(root))]=sha(path)
            with Image.open(path) as im:
                check('photo_resolution_'+str(ident),max(im.size)>=1600 and min(im.size)>=1000,'Requires at least 1600 × 1000 pixels in either orientation.')
                im.verify()
        except Exception as exc:check('photo_file_'+str(ident),False,str(exc))
    pdf_paths=[]
    for asset in assets:
        if not isinstance(asset,dict):check('asset_record',False,'Asset must be an object');continue
        ident=asset.get('id')
        if not isinstance(ident,str):
            check('asset_id',False,'Asset ID must be A, B or C');continue
        check('role_'+str(ident),asset.get('role')==ROLES.get(ident) and ident in ROLES,'A owner growth plan; B customer advertisement; C internal pitch sheet.')
        photo_refs=asset.get('photo_ids',[])
        check('photo_refs_'+str(ident),isinstance(photo_refs,list) and all(isinstance(p,str) and p in photo_ids for p in photo_refs),'All referenced photos must exist in the approved input registry.')
        if ident in {'A','B'}:check('photography_'+ident,isinstance(photo_refs,list) and all(isinstance(p,str) for p in photo_refs) and len(set(photo_refs))>=2,'A and B require a hero plus supporting photography. B remains a customer advertisement.')
        if ident=='B':
            ratio=asset.get('visual_fraction')
            check('B_visual_target',type(ratio) in {float,int} and .65<=ratio<=.85,'65–85% visual target is designer-supplied, not measured by this check.')
        try:
            path=safe_file(root,asset.get('pdf'));pdf_paths.append(path);fingerprints[str(path.relative_to(root))]=sha(path)
            check('pdf_in_output_'+str(ident),path.is_relative_to((root/'output').resolve()) and path.suffix.lower()=='.pdf','Final PDF must be under output/.')
            reader=PdfReader(path);one=len(reader.pages)==1
            check('one_page_'+str(ident),one,'One page per PDF.')
            if one:
                page=reader.pages[0];w,h=float(page.mediabox.width),float(page.mediabox.height)
                check('letter_portrait_'+str(ident),abs(w-612)<1 and abs(h-792)<1,'US Letter, portrait.')
                if ident in {'A','B'}:
                    check('embedded_photography_'+ident,len(page.images)>=2,'Final A/B PDF must embed at least two images; authenticity and image-to-source matching still need review.')
                text=page.extract_text() or '';check('readable_text_'+str(ident),len(text.strip())>=30,'Important copy must be authored as readable text, not generated image lettering.')
                if ident=='B':check('B_customer_purpose','pricemarketing727@gmail.com' not in text.lower(),'Do not put agency sales contact copy in a customer advertisement.')
            pdfs.append({'id':ident,'path':asset.get('pdf'),'pages':len(reader.pages),'sha256':sha(path)})
        except Exception as exc:check('pdf_'+str(ident),False,str(exc))
        qr=asset.get('qr')
        if qr:
            try:
                destination=qr.get('destination');parsed=urlparse(destination)
                check('qr_destination_'+str(ident),parsed.scheme=='https' and bool(parsed.netloc) and not parsed.username,'Use an explicit HTTPS destination.')
                check('qr_label_'+str(ident),qr.get('label') in {'SCAN TO VIEW LOCATION','SCAN TO ORDER','SCAN TO REQUEST SERVICE','SCAN FOR DIRECTIONS'},'QR label must describe the actual destination.')
                if qr.get('label')=='SCAN TO ORDER':check('qr_ordering_'+str(ident),qr.get('destination_kind')=='first_party_ordering','Order label requires a supplied first-party ordering destination.')
                path=safe_file(root,qr.get('image'));fingerprints[str(path.relative_to(root))]=sha(path)
                try:
                    import zxingcpp
                    with Image.open(path) as im:decoded=zxingcpp.read_barcodes(im)
                    check('qr_decode_'+str(ident),any(d.text==destination for d in decoded),'Decoded QR image must equal destination. Final PDF placement still needs scan testing.')
                except ImportError:check('qr_decode_'+str(ident),False,'Install optional zxing-cpp to decode QR images; QR is unverified until tested.')
            except Exception as exc:check('qr_'+str(ident),False,str(exc))
    check('separate_pdfs',len(pdf_paths)==3 and len(set(pdf_paths))==3,'A, B and C must be three different physical files.')
    scenario=manifest.get('illustrative_scenario')
    if scenario:
        try:
            values={k:Decimal(str(scenario[k])) for k in ('orders','average_order','monthly_revenue')}
            valid=all(v.is_finite() and v>=0 for v in values.values())
            check('scenario_math',valid and values['orders']*values['average_order']==values['monthly_revenue'],'Revenue arithmetic must match the stated inputs.')
            check('scenario_disclosure',scenario.get('illustrative') is True and bool(scenario.get('assumptions')),'Scenario is illustrative, not actual revenue or a promise.')
        except (KeyError,InvalidOperation,ValueError,TypeError):check('scenario_math',False,'Scenario needs finite numeric orders, average_order and monthly_revenue.')
    unknown.extend(['Photographic authenticity and image rights independently verified','Business facts checked against sources','PDF layout/crops/contrast and second design pass','Final PDF QR placement decoded/scanned','A/B/C contact sheet reviewed'])
    fingerprint=hashlib.sha256(json.dumps({'manifest':manifest,'files':fingerprints},sort_keys=True).encode()).hexdigest()
    return {'status':'STRUCTURAL_CHECKS_PASS' if all(c['ok'] for c in checks) else 'BLOCKED','checks':checks,'pdfs':pdfs,'fingerprint':fingerprint,'human_design_review':'pending','remaining_review':unknown,'publication_authorized':False}