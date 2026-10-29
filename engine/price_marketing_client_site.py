"""Scoped fictional website starter. No deployment, model, send or client acceptance."""
from __future__ import annotations

import hashlib
import html
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

from .price_marketing_enquiries import EnquiryError, _text
from .price_marketing_website import capture_payload, create_server

TEMPLATES=Path(__file__).resolve().parents[1]/'business_setup/client_website'
HANDOVER_FIELDS={'client_owner','agency_owner','acceptance','training','maintenance','change_control','rollback','retention'}
BUSINESS_FIELDS={'name','tagline','summary','about','area','email'}
PUBLIC_BASE={'index.html':'text/html','privacy.html':'text/html','styles.css':'text/css','app.js':'text/javascript'}
MAX_BYTES=16384


def _hash(content):return hashlib.sha256(content).hexdigest()

def _json(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,indent=2)+'\n'

def _plain_file(path,limit=MAX_BYTES):
    path=Path(path).absolute()
    if any(p.is_symlink() for p in (path,*path.parents)) or not path.is_file() or path.stat().st_nlink!=1 or path.stat().st_size>limit:
        raise EnquiryError('Source must be a bounded ordinary non-alias file: '+path.name)
    return path.read_bytes()

def _read_json(path):
    def unique(items):
        value={}
        for key,item in items:
            if key in value:raise EnquiryError('Duplicate configuration field.')
            value[key]=item
        return value
    try:return json.loads(_plain_file(path).decode('utf-8'),object_pairs_hook=unique)
    except (UnicodeError,ValueError,RecursionError) as exc:raise EnquiryError('Configuration/manifest JSON is invalid.') from exc

def validate_config(value):
    if not isinstance(value,dict) or set(value)!={'version','mode','project','business','pages','services','handover'}:
        raise EnquiryError('Configuration fields are missing or unsupported.')
    if type(value['version']) is not int or value['version']!=1 or value['mode']!='FICTIONAL_TEMPLATE':
        raise EnquiryError('Only version 1 FICTIONAL_TEMPLATE preparation is available; actual client scope/start gates remain separate.')
    project=value['project'];business=value['business'];handover=value['handover'];pages=value['pages'];services=value['services']
    if not isinstance(project,dict) or set(project)!={'slug','scope_reference','scope_status'} or project['scope_status']!='DRAFT_NOT_APPROVED':
        raise EnquiryError('Project requires a draft scope reference; typed approval flags cannot authorize client work.')
    slug=project['slug']
    if not isinstance(slug,str) or not re.fullmatch(r'[a-z][a-z0-9-]{2,39}',slug):raise EnquiryError('Use a short lowercase project slug.')
    if not isinstance(business,dict) or set(business)!=BUSINESS_FIELDS:raise EnquiryError('Business fields are missing or unsupported.')
    clean_business={key:_text(business[key],key,{'name':100,'tagline':160,'summary':600,'about':1200,'area':160,'email':180}[key],required=True,multiline=key in {'summary','about'}) for key in BUSINESS_FIELDS}
    if not re.fullmatch(r'[^\s@]+@(?:[A-Za-z0-9-]+\.)*(?:example\.com|example\.org|example\.net|invalid|test)',clean_business['email'],re.I):
        raise EnquiryError('The fictional template requires a reserved example/test email, not a real contact destination.')
    if not isinstance(pages,list) or len(pages)>2 or any(not isinstance(x,str) or x not in {'services','about'} for x in pages) or len(set(pages))!=len(pages):
        raise EnquiryError('Optional pages may contain services and about once each; paths/HTML are not accepted.')
    if not isinstance(services,list) or not 1<=len(services)<=4:raise EnquiryError('Choose one to four scoped services.')
    clean_services=[]
    for row in services:
        if not isinstance(row,dict) or set(row)!={'name','description'}:raise EnquiryError('Each service needs a name and description only.')
        clean_services.append(dict(name=_text(row['name'],'service name',80,required=True),description=_text(row['description'],'service description',500,required=True,multiline=True)))
    if len({row['name'].casefold() for row in clean_services})!=len(clean_services):raise EnquiryError('Service names must be distinct.')
    if not isinstance(handover,dict) or set(handover)!=HANDOVER_FIELDS:raise EnquiryError('Complete the scoped handover requirements.')
    result=dict(version=1,mode='FICTIONAL_TEMPLATE',project=dict(slug=slug,scope_reference=_text(project['scope_reference'],'scope reference',600,required=True),scope_status='DRAFT_NOT_APPROVED'),business=clean_business,pages=sorted(pages),services=clean_services,handover={key:_text(handover[key],key,1000,required=True,multiline=True) for key in HANDOVER_FIELDS})
    if len(_json(result).encode())>MAX_BYTES:raise EnquiryError('Configuration exceeds 16 KiB; use concise requirements/references.')
    return result

def _esc(value):return html.escape(value,quote=True)

def _page(config,title,body,active='home'):
    b=config['business'];nav=[('index.html','Home','home')]+[(name+'.html',name.title(),name) for name in config['pages']]
    links=''.join('<a href="'+href+'"'+(' aria-current="page"' if key==active else '')+'>'+label+'</a>' for href,label,key in nav)
    return '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'+_esc(title+' — '+b['name'])+'</title><meta name="description" content="'+_esc(b['summary'])+'"><link rel="stylesheet" href="styles.css">'+('<script src="app.js" defer></script>' if active=='home' else '')+'</head><body><div class="sample-banner">Fictional website starter · local testing only · no live client or published service</div><header class="site-header wrap"><a class="brand" href="index.html">'+_esc(b['name'])+'<span>Independent business · sample configuration</span></a><nav aria-label="Main navigation">'+links+'<a class="nav-cta" href="index.html#contact">Start a conversation &rarr;</a></nav></header><main>'+body+'</main><footer class="wrap"><strong>'+_esc(b['name'])+'</strong><p>'+_esc(b['area'])+' · Fictional contact: '+_esc(b['email'])+'</p><a href="privacy.html">Privacy & local testing</a><p>All business content on this starter is illustrative. No availability, price or outcome is promised.</p></footer></body></html>'

def _services(config):
    return '<div class="service-grid">'+''.join('<article class="service-card"><span class="number">'+str(i).zfill(2)+'</span><h3>'+_esc(row['name'])+'</h3><p>'+_esc(row['description'])+'</p><a href="index.html#contact">Discuss this service →</a></article>' for i,row in enumerate(config['services'],1))+'</div>'

def _form(config):
    options=''.join('<option>'+_esc(row['name'])+'</option>' for row in config['services'])
    return '''<section class="contact-section wrap" id="contact"><div><p class="eyebrow">START WITH THE DETAILS</p><h2>A useful next step<br>starts here.</h2><p>Tell the team what you want to improve. In this fictional preview, requests save to a local owner queue. No message is sent, appointment booked or AI run.</p><p id="capture-mode" class="capture-mode" role="status">Checking local capture…</p><p>Use invented details and an example.com email. Do not enter passwords, payment details or sensitive information.</p></div><form id="inquiry-form"><fieldset id="enquiry-fields"><legend class="visually-hidden">Your fictional enquiry</legend><div class="form-row"><label>Your name<input name="name" maxlength="100" autocomplete="off" required></label><label>Business / organisation<input name="business" maxlength="140" autocomplete="off" required></label></div><label>Email<input type="email" name="email" maxlength="180" autocomplete="off" required></label><label>Service<select name="interest">'''+options+'''</select></label><label>Website / public page (optional)<input type="url" name="website" maxlength="300" placeholder="https://example.com"></label><label>What would you like to improve?<textarea name="challenge" minlength="10" maxlength="1800" rows="4" required></textarea></label><label class="checkbox"><input type="checkbox" name="followup"> Permission to follow up about this enquiry. In this preview nothing is sent.</label></fieldset><div class="form-actions"><button id="submit-enquiry" disabled>Save local enquiry</button><button id="copy-request" type="button" class="secondary">Prepare manual copy</button></div><p id="form-status" role="status" aria-live="polite"></p><p id="retry-note" hidden></p><button id="new-enquiry" type="button" class="secondary" hidden>Start another enquiry</button><div id="request-preview" hidden><label for="request-text">Manual copy / reconciliation reference</label><textarea id="request-text" rows="9" readonly></textarea></div></form></section>'''

def render(config):
    b=config['business']
    hero='<section class="hero wrap"><div><p class="eyebrow">'+_esc(b['area'])+'</p><h1>'+_esc(b['tagline'])+'</h1><p class="hero-summary">'+_esc(b['summary'])+'</p><a class="button" href="#contact">Tell us what you need <span>&rarr;</span></a><p class="quiet">A conversation first. Scope, timing and price are agreed separately.</p></div><aside class="hero-note"><span class="number">A CLEARER START</span><h2>Good work begins<br>with a shared brief.</h2><p>This reusable starter brings a service explanation, a bounded enquiry and a named human handoff into one place.</p><div class="note-line"><span>01</span> Understand the request</div><div class="note-line"><span>02</span> Agree the next step</div><div class="note-line"><span>03</span> Deliver the scoped work</div></aside></section>'
    services='<section class="wrap section"><div class="section-heading"><p class="eyebrow">WAYS WE CAN HELP</p><h2>Focused services.<br>Clear expectations.</h2></div>'+_services(config)+'</section>'
    about='<section class="about-band"><div class="wrap about-grid"><p class="eyebrow">THE BUSINESS BEHIND THE WORK</p><div><h2>Practical work,<br>with a human handoff.</h2><p>'+_esc(b['about'])+'</p></div></div></section>'
    files={'index.html':_page(config,'Home',hero+services+about+_form(config))}
    if 'services' in config['pages']:files['services.html']=_page(config,'Services','<section class="wrap section"><p class="eyebrow">SERVICE SCOPE</p><h1>Choose the right<br>starting point.</h1><p class="hero-summary">These illustrative services are configured for this starter. A request does not purchase or promise a project.</p>'+_services(config)+'</section>','services')
    if 'about' in config['pages']:files['about.html']=_page(config,'About','<section class="wrap section"><p class="eyebrow">ABOUT THE BUSINESS</p><h1>'+_esc(b['name'])+'</h1><p class="hero-summary">'+_esc(b['about'])+'</p><a class="button" href="index.html#contact">Start a conversation &rarr;</a></section>','about')
    privacy='<section class="wrap section prose"><p class="eyebrow">LOCAL PREVIEW</p><h1>Privacy & testing</h1><p>This is a fictional local website starter, not a published client service. Use invented details only. The form stores a local enquiry and consent choice in the selected private database. It sends no email, calls no model and connects to no external CRM.</p><p>Records persist until the local owner removes the test database under their chosen retention process. The page code stores no enquiry details in browser storage. The separate owner-review link must stay private.</p><p>Before real use, confirm the actual controller/contact, processors, data permissions, retention/deletion, access security, production capture destination and publication authorization. The internal handover requirement is not a live privacy arrangement.</p><a href="index.html#contact">Return to the fictional enquiry →</a></section>'
    files['privacy.html']=_page(config,'Privacy & testing',privacy,'privacy')
    return {**{name:body.encode('utf-8') for name,body in files.items()},'styles.css':_plain_file(TEMPLATES/'styles.css',262144),'app.js':_plain_file(TEMPLATES/'app.js',262144)}

def _scope(config):
    return dict(mode='DRAFT_NOT_APPROVED',reference=config['project']['scope_reference'],project_slug=config['project']['slug'],pages=['index.html','privacy.html']+[name+'.html' for name in config['pages']],handover=config['handover'],client_acceptance_verified=False,can_publish=False)

def build_site(config_path,output):
    config=validate_config(_read_json(config_path));raw=Path(output).absolute()
    if any(p.is_symlink() for p in (raw,*raw.parents)):raise EnquiryError('Output directory cannot use aliases.')
    output=raw.resolve()
    if output.exists():raise FileExistsError('Use a new output directory; existing work is preserved.')
    files=render(config);template_hashes={name:_hash(_plain_file(TEMPLATES/name,262144)) for name in ('styles.css','app.js')}
    scope=_scope(config)
    config_bytes=_json(config).encode();scope_bytes=_json(scope).encode()
    manifest=dict(version=1,mode='FICTIONAL_TEMPLATE',config_sha256=_hash(config_bytes),scope_sha256=_hash(scope_bytes),template_sha256=template_hashes,files={name:dict(sha256=_hash(content),bytes=len(content)) for name,content in sorted(files.items())},can_publish=False,client_acceptance_verified=False)
    output.parent.mkdir(parents=True,exist_ok=True);temporary=Path(tempfile.mkdtemp(prefix='.client-site-build-',dir=output.parent))
    try:
        public=temporary/'public';public.mkdir()
        for name,content in files.items():(public/name).write_bytes(content)
        (temporary/'site-config.json').write_bytes(config_bytes);(temporary/'scope-handover.json').write_bytes(scope_bytes)
        (temporary/'site-manifest.json').write_text(_json(manifest),encoding='utf-8')
        if output.exists():raise FileExistsError('Output appeared during build; preserve it.')
        temporary.rename(output)
    except BaseException:
        shutil.rmtree(temporary,ignore_errors=True);raise
    return dict(site=str(output),public=str(output/'public'),files=list(sorted(files)),config_sha256=manifest['config_sha256'],scope_sha256=manifest['scope_sha256'],mode='FICTIONAL_TEMPLATE',can_publish=False,client_acceptance_verified=False)

def load_site(site):
    site=Path(site).absolute()
    if any(p.is_symlink() for p in (site,*site.parents)):raise EnquiryError('Site path cannot use aliases.')
    config_bytes=_plain_file(site/'site-config.json');config=validate_config(_read_json(site/'site-config.json'));manifest=_read_json(site/'site-manifest.json');scope_bytes=_plain_file(site/'scope-handover.json')
    expected=set(PUBLIC_BASE)|{page+'.html' for page in config['pages']}
    if not isinstance(manifest,dict) or set(manifest)!={'version','mode','config_sha256','scope_sha256','template_sha256','files','can_publish','client_acceptance_verified'} or type(manifest['version']) is not int or manifest['version']!=1 or manifest['mode']!='FICTIONAL_TEMPLATE' or manifest['can_publish'] is not False or manifest['client_acceptance_verified'] is not False:
        raise EnquiryError('The site manifest is unsupported or claims unverified release.')
    if manifest['config_sha256']!=_hash(config_bytes) or manifest['scope_sha256']!=_hash(scope_bytes) or not isinstance(manifest['files'],dict) or set(manifest['files'])!=expected:
        raise EnquiryError('The site configuration/scope/asset inventory does not match its manifest.')
    if _json(_read_json(site/'scope-handover.json'))!=_json(_scope(config)):raise EnquiryError('Scope/handover must match the exact saved configuration and remain unapproved.')
    if not isinstance(manifest['template_sha256'],dict) or set(manifest['template_sha256'])!={'styles.css','app.js'} or any(not isinstance(h,str) or not re.fullmatch('[0-9a-f]{64}',h) for h in manifest['template_sha256'].values()):raise EnquiryError('Template hashes are invalid.')
    actual={p.name for p in (site/'public').iterdir()}
    if actual!=expected:raise EnquiryError('Public directory contains missing or unreviewed files.')
    for name in expected:
        content=_plain_file(site/'public'/name,262144);record=manifest['files'][name]
        if not isinstance(record,dict) or set(record)!={'sha256','bytes'} or record['sha256']!=_hash(content) or type(record['bytes']) is not int or record['bytes']!=len(content):raise EnquiryError('Public asset integrity check failed.')
    return dict(config=config,manifest=manifest,public_dir=site/'public',asset_names=tuple((name,PUBLIC_BASE.get(name,'text/html')) for name in sorted(expected)))

def create_client_server(site,db_path,port=8880):
    loaded=load_site(site);config=loaded['config'];db=Path(db_path).absolute();site=Path(site).resolve()
    if any(p.is_symlink() for p in (db,*db.parents)):raise EnquiryError('Database must not use alias paths.')
    db=db.resolve()
    if db==site or site in db.parents:raise EnquiryError('Keep the private database outside the generated site.')
    if db.exists() and (not db.is_file() or db.stat().st_nlink!=1):raise EnquiryError('Database must be an ordinary non-alias file.')
    def adapter(value):
        payload=capture_payload(value,interests={row['name'] for row in config['services']},source='client_preview_'+config['project']['slug'])
        payload['message']='FICTIONAL TEMPLATE / DRAFT NOT APPROVED\nProject: '+config['project']['slug']+'\nConfiguration SHA256: '+loaded['manifest']['config_sha256']+'\nScope SHA256: '+loaded['manifest']['scope_sha256']+'\nSite manifest SHA256: '+_hash(_json(loaded['manifest']).encode())+'\nUnverified scope reference: '+config['project']['scope_reference']+'\n\n'+payload['message']
        return payload
    return create_server(db,port,asset_root=loaded['public_dir'],asset_names=loaded['asset_names'],payload_adapter=adapter,receipt_prefix='SITE')
