"""Deterministic A/B/C renderer. Staged approvals are authoritative; no publishing."""
import json
import hashlib
import shutil
import subprocess
import tempfile
from decimal import Decimal
from pathlib import Path
from xml.sax.saxutils import escape
from PIL import Image, ImageOps
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.colors import HexColor
from reportlab.lib.utils import ImageReader
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Paragraph
from .media_qa import safe_file, sha, inspect_media, ROLES

FONT_DIR=Path(__file__).resolve().parent.parent/'media_templates/fonts'
_MEDIA_REGULAR='MediaSans'
_MEDIA_BOLD='MediaSansBold'
try:
    regular_font=FONT_DIR/'DejaVuSans.ttf'
    bold_font=FONT_DIR/'DejaVuSans-Bold.ttf'
    if not regular_font.is_file() or not bold_font.is_file():
        raise FileNotFoundError('optional bundled DejaVu fonts are not present')
    pdfmetrics.registerFont(TTFont(_MEDIA_REGULAR,str(regular_font)))
    pdfmetrics.registerFont(TTFont(_MEDIA_BOLD,str(bold_font)))
except Exception:
    # Media rendering must not make the whole ULTRON runtime unimportable when optional
    # font assets are absent. ReportLab's built-in Helvetica family is always available.
    _MEDIA_REGULAR='Helvetica'
    _MEDIA_BOLD='Helvetica-Bold'

NAVY='#0F172A'; TEAL='#0284C7'; GRAY='#475569'

def copy_text(c,text,x,top,width,height,size=12,color=NAVY,bold=False):
    if not isinstance(text,str) or not text.strip():raise ValueError('Required copy is missing')
    p=Paragraph(escape(text),ParagraphStyle('copy',fontName=_MEDIA_BOLD if bold else _MEDIA_REGULAR,fontSize=size,leading=size*1.28,textColor=HexColor(color)))
    _,h=p.wrap(width,height)
    if h>height:raise ValueError('Copy exceeds its layout area: '+text[:55])
    p.drawOn(c,x,top-h)

def rect(c,x,y,w,h,color):
    c.setFillColor(HexColor(color));c.rect(x,y,w,h,fill=1,stroke=0)

def photo(c,path,x,y,w,h):
    with Image.open(path) as original:
        im=ImageOps.exif_transpose(original).convert('RGB')
        cropped=ImageOps.fit(im,(round(w*3),round(h*3)),method=Image.Resampling.LANCZOS)
        c.drawImage(ImageReader(cropped),x,y,width=w,height=h)

def amount(value):return '${:,.2f}'.format(value)

def validate(root,brief):
    if not isinstance(brief,dict):raise ValueError('Brief must be an object')
    for key in ('business','offer','owner_opportunity','scope','pitch_opening','pitch_questions','pitch_next_step','customer_contact','customer_cta'):
        if not isinstance(brief.get(key),str) or not brief[key].strip():raise ValueError('Missing '+key)
    if 'pricemarketing727@gmail.com' in (brief['customer_contact']+' '+brief['customer_cta']).lower():raise ValueError('B requires the business contact, not agency contact')
    registry=json.loads(safe_file(root,'input/media_approvals.json').read_text())
    records={p['id']:p for p in registry['photos']}
    photos=[]
    for ident in ('hero','support'):
        record=records.get(ident,{})
        if record.get('approved') is not True or record.get('rights_basis') not in ('owned','owner_supplied','licensed') or not record.get('source_reference'):raise ValueError('Staged approval required for '+ident)
        p=safe_file(root,record.get('path'))
        if not p.is_relative_to((root/'input').resolve()):raise ValueError('Photo must be staged under input')
        with Image.open(p) as im:
            if max(im.size)<1600 or min(im.size)<1000:raise ValueError('Photo resolution too low: '+ident)
            im.verify()
        photos.append(record)
    scenario=brief.get('scenario')
    if scenario:
        vals={k:Decimal(str(scenario[k])) for k in ('orders','average_order','contribution_margin','project_fee')}
        if not all(v.is_finite() and v>=0 for v in vals.values()) or vals['contribution_margin']>1 or vals['orders']!=vals['orders'].to_integral_value():raise ValueError('Invalid scenario inputs')
        if not isinstance(scenario.get('assumptions'),str) or not scenario['assumptions'].strip():raise ValueError('Scenario assumptions required')
    # QR generation is a separate contract until final placement decoding is implemented.
    if brief.get('qr'):raise ValueError('QR placement is not supported by this renderer yet; do not supply QR')
    return photos

def render_media(root,brief_path='input/media_brief.json',previews=False):
    root=Path(root).resolve();source=safe_file(root,brief_path)
    if not source.is_relative_to((root/'input').resolve()):raise ValueError('Brief must be staged under input')
    brief=json.loads(source.read_text(encoding='utf-8'));photos=validate(root,brief)
    paths={p['id']:safe_file(root,p['path']) for p in photos}
    target=root/'output/media_pack'
    if target.exists():raise ValueError('media_pack already exists; use a new revision workspace to preserve review history')
    (root/'output').mkdir(exist_ok=True)
    stage=Path(tempfile.mkdtemp(prefix='.media-',dir=root/'output'))
    try:
        for ident in ROLES:
            c=canvas.Canvas(str(stage/f'asset_{ident.lower()}.pdf'),pagesize=(612,792))
            c.setTitle(brief['business']+' / Asset '+ident)
            rect(c,0,0,612,792,'#F8FAFC')
            if ident=='B':
                # Non-overlapping image boxes occupy 72.4% of the Letter page.
                photo(c,paths['hero'],0,295,612,497)
                photo(c,paths['support'],0,42,300,155)
                rect(c,0,197,612,98,NAVY)
                copy_text(c,brief['business'],30,283,550,30,20,'#FFFFFF',True)
                copy_text(c,brief['offer'],30,251,550,45,16,'#FFFFFF')
                copy_text(c,brief['customer_cta'],322,178,262,62,17,TEAL,True)
                copy_text(c,brief['customer_contact'],322,106,262,60,11)
            elif ident=='A':
                rect(c,0,662,612,130,NAVY)
                copy_text(c,'PRICE MARKETING / OWNER GROWTH PLAN',36,761,540,18,10,'#7DD3FC',True)
                copy_text(c,brief['business'],36,729,540,52,26,'#FFFFFF',True)
                photo(c,paths['hero'],36,472,350,174);photo(c,paths['support'],396,472,180,174)
                copy_text(c,brief['owner_opportunity'],36,449,540,82,14,NAVY,True)
                copy_text(c,'Proposed scope: '+brief['scope'],36,352,540,76,11)
                s=brief.get('scenario')
                if s:
                    revenue=Decimal(str(s['orders']))*Decimal(str(s['average_order']))
                    contribution=revenue*Decimal(str(s['contribution_margin']))
                    net=contribution*3-Decimal(str(s['project_fee']))
                    rect(c,36,126,540,137,'#E0F2FE')
                    copy_text(c,'Illustrative scenario - not a forecast',50,249,512,24,13,TEAL,True)
                    line=f"{s['orders']} extra orders/month x {amount(Decimal(str(s['average_order'])))} = {amount(revenue)} revenue/month. Assumed contribution: {amount(contribution)}/month at {Decimal(str(s['contribution_margin']))*100:g}%. 90-day contribution after {amount(Decimal(str(s['project_fee'])))} project fee: {amount(net)} before fixed costs."
                    copy_text(c,line,50,217,512,78,11)
                    copy_text(c,'Assumptions: '+s['assumptions'],36,110,540,42,9,GRAY)
                else:copy_text(c,'Confirm baseline orders, average sale and variable costs before estimating any return.',36,246,540,94,13)
                copy_text(c,'Free marketing audit | 727-337-8964 | pricemarketing727@gmail.com',36,55,540,18,10,TEAL)
            else:
                rect(c,0,642,612,150,NAVY)
                copy_text(c,'PRICE MARKETING / INTERNAL PITCH SHEET',36,761,540,18,10,'#7DD3FC',True)
                copy_text(c,brief['business'],36,725,540,66,26,'#FFFFFF',True)
                for top,label,key,height in [(612,'Opening','pitch_opening',112),(443,'Questions to ask','pitch_questions',112),(274,'Next step','pitch_next_step',112)]:
                    copy_text(c,label,36,top,540,25,17,TEAL,True)
                    copy_text(c,brief[key],36,top-37,540,height,12)
                copy_text(c,'Riley Price | 727-337-8964 | pricemarketing727@gmail.com',36,67,540,25,11)
            footer='SYNTHETIC LAYOUT TEST - NOT CLIENT PHOTOGRAPHY' if brief.get('fixture') is True else 'DRAFT - BUSINESS FACTS AND VISUAL REVIEW PENDING'
            copy_text(c,footer,20,24,572,16,8,GRAY)
            c.save()
        manifest={'business':brief['business'],'photos':photos,'assets':[{'id':i,'role':role,'pdf':f'output/media_pack/asset_{i.lower()}.pdf','photo_ids':['hero','support'] if i!='C' else [],**({'visual_fraction':(612*497+300*155)/(612*792)} if i=='B' else {})} for i,role in ROLES.items()]}
        if brief.get('scenario'):
            s=brief['scenario'];manifest['illustrative_scenario']={'orders':s['orders'],'average_order':s['average_order'],'monthly_revenue':str(Decimal(str(s['orders']))*Decimal(str(s['average_order']))),'illustrative':True,'assumptions':s['assumptions']}
        # Include input hashes so a brief edit invalidates the export receipt.
        receipt={'manifest_sha256':hashlib.sha256(json.dumps(manifest,sort_keys=True).encode()).hexdigest(),'brief':brief_path,'brief_sha256':sha(source),'inputs':{p['path']:sha(paths[p['id']]) for p in photos},'approval_sha256':sha(root/'input/media_approvals.json'),'pdfs':{f'asset_{i.lower()}.pdf':sha(stage/f'asset_{i.lower()}.pdf') for i in ROLES},'visual_review':'pending','publication_authorized':False}
        if previews:
            binary=shutil.which('pdftoppm')
            if not binary:raise ValueError('PDF preview requested but pdftoppm is unavailable')
            page_images=[]
            for i in ROLES:
                subprocess.run([binary,'-scale-to','1200','-singlefile','-png',str(stage/f'asset_{i.lower()}.pdf'),str(stage/f'preview_{i.lower()}')],check=True,capture_output=True,timeout=60)
                with Image.open(stage/f'preview_{i.lower()}.png') as im:page_images.append(im.copy())
            sheet=Image.new('RGB',(sum(im.width for im in page_images),max(im.height for im in page_images)), 'white');x=0
            for im in page_images:sheet.paste(im,(x,0));x+=im.width
            sheet.save(stage/'contact_sheet.png');receipt['previews']='rendered; visual review still pending'
        (stage/'render_receipt.json').write_text(json.dumps(receipt,indent=2))
        stage.rename(target)
        report=inspect_media(root,manifest)
        if report['status']!='STRUCTURAL_CHECKS_PASS':raise ValueError('Structural QA failed: '+json.dumps(report['checks']))
        (root/'output/media_manifest.json').write_text(json.dumps(manifest,indent=2))
        (target/'qa_report.json').write_text(json.dumps(report,indent=2))
        return {'pack':str(target),'qa':report['status'],'visual_review':'pending','publication_authorized':False}
    except Exception:
        if stage.exists():shutil.rmtree(stage)
        if target.exists():shutil.rmtree(target)
        raise

def verify_render(root,manifest=None):
    root=Path(root);pack=root/'output/media_pack';r=json.loads((pack/'render_receipt.json').read_text())
    manifest=manifest if manifest is not None else json.loads((root/'output/media_manifest.json').read_text())
    checks=[hashlib.sha256(json.dumps(manifest,sort_keys=True).encode()).hexdigest()==r['manifest_sha256'],sha(safe_file(root,r['brief']))==r['brief_sha256'],sha(root/'input/media_approvals.json')==r['approval_sha256']]
    checks.extend(sha(safe_file(root,p))==value for p,value in r['inputs'].items())
    checks.extend(sha(safe_file(root,'output/media_pack/'+p))==value for p,value in r['pdfs'].items())
    if not all(checks):raise ValueError('Media export is stale; regenerate in a revision workspace')
    return True