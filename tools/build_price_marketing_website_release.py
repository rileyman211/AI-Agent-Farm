"""Build or verify a public-only website candidate. No server or publication."""
from __future__ import annotations

import argparse
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import shutil
import sys
from urllib.parse import unquote, urlsplit
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.price_marketing_public_assets import PUBLIC_ASSETS, source_file
from tools.price_marketing_website_proof import verify as verify_proof

ARCHIVE = 'PriceMarketing-public-site.zip'
MANIFEST = 'release-manifest.json'
HANDOFF = 'PRIVATE-HANDOFF.md'
MAX_ASSET = 256 * 1024
EMAIL = 'mailto:pricemarketing727@gmail.com'
PHONE = 'tel:+17273378964'
FIELDS = {'name','business','email','interest','website','challenge','followup'}
TRUTH = {
    'candidate': 'STATIC_LOCAL_PREVIEW_NOT_PRODUCTION_READY',
    'static_capture': 'UNAVAILABLE_MANUAL_CONTACT_ONLY',
    'connected_capture': 'LOCAL_PREVIEW_LOCAL_OWNER_REVIEW_ONLY',
    'demo': 'PREWRITTEN_FICTIONAL_NO_INFERENCE',
    'publication_authorized': False,
    'external_crm_verified': False,
    'payments_verified': False,
    'proof': 'HISTORICAL_LOCAL_TEST_PROJECTION_NOT_LIVE_OR_CLIENT_RESULTS',
}


def digest(content):
    return hashlib.sha256(content).hexdigest()


def encode(value):
    return (json.dumps(value, sort_keys=True, indent=2) + '\n').encode()


class Page(HTMLParser):
    def __init__(self, content):
        super().__init__(); self.ids=set(); self.references=[]; self.fields={}; self.form=None
        self.description=False; self.title=False; self.feed(content)

    def handle_starttag(self, tag, attrs):
        attrs=dict(attrs)
        if 'id' in attrs:
            if attrs['id'] in self.ids: raise ValueError('Duplicate HTML identifier.')
            self.ids.add(attrs['id'])
        if tag=='title': self.title=True
        if tag=='meta' and attrs.get('name')=='description' and attrs.get('content'): self.description=True
        for name in ('href','src'):
            if name in attrs: self.references.append((tag,attrs[name]))
        if tag=='form':
            if self.form is not None: raise ValueError('Unexpected additional form.')
            self.form=attrs
        if tag in {'input','textarea','select'} and 'name' in attrs:
            if attrs['name'] in self.fields: raise ValueError('Duplicate enquiry field.')
            self.fields[attrs['name']]=attrs
        if tag in {'iframe','object','embed','base'}: raise ValueError('Unreviewed embedded resource.')
        if any(name.startswith('on') for name in attrs): raise ValueError('Unreviewed inline event handler.')


def check_contract(assets):
    """Structural checks only; the browser acceptance verifies runtime behavior."""
    if set(assets)!=set(PUBLIC_ASSETS): raise ValueError('Exactly the six named public assets are required.')
    text={name:content.decode('utf-8') for name,content in assets.items()}
    pages={name:Page(content) for name,content in text.items() if name.endswith('.html')}
    external=set(); routes=[]
    for name,page in pages.items():
        if not page.title or not page.description: raise ValueError('Page metadata is incomplete: '+name)
        for tag,reference in page.references:
            url=urlsplit(reference)
            if url.scheme or url.netloc:
                if tag=='link' and reference.startswith('data:image/svg+xml,'): continue
                if tag!='a' or not (reference in {EMAIL,PHONE} or
                        (url.scheme=='https' and url.netloc=='buy.stripe.com' and not url.query and not url.fragment)):
                    raise ValueError('Unreviewed external resource/link: '+reference)
                external.add(reference); continue
            target=unquote(url.path) or name
            if target not in assets or (url.fragment and (target not in pages or unquote(url.fragment) not in pages[target].ids)):
                raise ValueError('Broken or non-public route: '+reference)
            if url.query and (target!='index.html' or url.query not in {'service=website','service=ai','service=combined'}):
                raise ValueError('Unreviewed query route: '+reference)
            routes.append({'from':name,'to':reference})
    home=pages['index.html']
    if home.form!=dict(id='inquiry-form', **{'class':'inquiry-form'}) or set(home.fields)!=FIELDS:
        raise ValueError('Enquiry form contract changed; review before packaging.')
    if 'checked' in home.fields['followup'] or home.fields['followup'].get('type')!='checkbox':
        raise ValueError('Follow-up must remain an unchecked checkbox.')
    if not {'submit-enquiry','capture-mode','copy-request','request-text'} <= home.ids:
        raise ValueError('Capture fallback controls are missing.')
    if 'not a live AI integration' not in text['index.html'] or 'Fictional person and business' not in text['index.html']:
        raise ValueError('Fictional demonstration disclosure is missing.')
    if re.search(r'@import|url\s*\(', text['styles.css'], re.I):
        raise ValueError('New stylesheet dependencies require review.')
    return {'local_references':routes,'external_links_not_contacted_or_verified':sorted(external),
            'capture_fields':sorted(FIELDS|{'event_id'}),
            'availability_endpoint':'GET /api/capture-status', 'intake_endpoint':'POST /api/enquiries'}


def _ordinary(path):
    raw=Path(path).absolute()
    if raw.resolve()!=raw: raise ValueError('Use an ordinary path without aliases or traversal.')
    return raw


def _read(path, maximum=MAX_ASSET):
    path=source_file(path.parent,path.name)
    if path.stat().st_size>maximum: raise ValueError('Release file exceeds its size limit.')
    return path.read_bytes()


def build_release(root, destination):
    root=_ordinary(root); destination=_ordinary(destination)
    if not destination.parent.is_dir() or destination.exists():
        raise ValueError('Choose a new release folder within an existing directory.')
    for folder in ('business_setup','engine','frontend','config','tests','tools','docs','data'):
        if destination==root/folder or root/folder in destination.parents:
            raise ValueError('Keep release output separate from source, private data and served assets.')
    if any(part.lower() in {'public','static','wwwroot','htdocs'} for part in destination.parts):
        raise ValueError('Private release handoff must remain outside a served directory.')
    verify_proof(root)
    assets={name:_read(source_file(root,'business_setup/website/'+name)) for name in PUBLIC_ASSETS}
    contract=check_contract(assets)
    handoff=_read(source_file(root,'business_setup/website/release-handoff.md'))
    inventory=[{'path':name,'size':len(assets[name]),'sha256':digest(assets[name])} for name in sorted(assets)]
    identifier='price-marketing-public-'+digest(encode(inventory))[:20]
    destination.mkdir(mode=0o700); identity=destination.stat().st_ino
    try:
        public=destination/'public'; public.mkdir()
        for name,content in assets.items(): (public/name).write_bytes(content)
        with zipfile.ZipFile(destination/ARCHIVE,'x',compression=zipfile.ZIP_DEFLATED) as archive:
            for name in sorted(assets):
                info=zipfile.ZipInfo(name,(1980,1,1,0,0,0)); info.create_system=0
                info.external_attr=0x20; info.compress_type=zipfile.ZIP_DEFLATED
                archive.writestr(info,assets[name])
        (destination/HANDOFF).write_bytes(handoff)
        manifest={'schema':1,'release_id':identifier,'truth':TRUTH,'files':inventory,'contract':contract,
                  'archive':{'path':ARCHIVE,'sha256':digest((destination/ARCHIVE).read_bytes())},
                  'private_handoff_sha256':digest(handoff)}
        (destination/MANIFEST).write_bytes(encode(manifest))
        return verify_release(destination)
    except BaseException:
        if destination.is_dir() and not destination.is_symlink() and destination.stat().st_ino==identity:
            shutil.rmtree(destination)
        raise


def verify_release(destination):
    destination=_ordinary(destination)
    if not destination.is_dir() or {p.name for p in destination.iterdir()}!={'public',ARCHIVE,MANIFEST,HANDOFF}:
        raise ValueError('Unexpected or missing release contents.')
    public=destination/'public'
    if public.resolve()!=public or not public.is_dir() or {p.name for p in public.iterdir()}!=set(PUBLIC_ASSETS):
        raise ValueError('Public payload must contain exactly six ordinary named files.')
    assets={name:_read(public/name) for name in PUBLIC_ASSETS}
    contract=check_contract(assets)
    inventory=[{'path':name,'size':len(assets[name]),'sha256':digest(assets[name])} for name in sorted(assets)]
    archive_bytes=_read(destination/ARCHIVE,6*MAX_ASSET+65536)
    with zipfile.ZipFile(destination/ARCHIVE) as archive:
        if sorted(archive.namelist())!=sorted(PUBLIC_ASSETS): raise ValueError('Archive payload is not public-only.')
        for entry in archive.infolist():
            if (entry.file_size!=len(assets[entry.filename]) or entry.flag_bits&1 or
                    entry.create_system!=0 or entry.external_attr!=0x20 or
                    entry.compress_type!=zipfile.ZIP_DEFLATED or entry.date_time!=(1980,1,1,0,0,0) or
                    entry.extra or entry.comment):
                raise ValueError('Archive member metadata changed.')
            if archive.read(entry)!=assets[entry.filename]: raise ValueError('Archive and folder differ.')
    expected={'schema':1,'release_id':'price-marketing-public-'+digest(encode(inventory))[:20],
              'truth':TRUTH,'files':inventory,'contract':contract,
              'archive':{'path':ARCHIVE,'sha256':digest(archive_bytes)},
              'private_handoff_sha256':digest(_read(destination/HANDOFF))}
    # Canonical bytes also reject duplicate JSON keys, extra fields and bool/int substitutions.
    if _read(destination/MANIFEST)!=encode(expected): raise ValueError('Release inventory or handoff checksum differs.')
    return {'verified':True,'release_id':expected['release_id'],'folder':str(destination),'archive':str(destination/ARCHIVE),
            'archive_sha256':digest(archive_bytes),'public_files':6,'public_bytes':sum(len(v) for v in assets.values()),
            'private_metadata_outside_public':True,'checksums_are_authentication':False,**TRUTH}


def main():
    parser=argparse.ArgumentParser(description=__doc__); commands=parser.add_subparsers(dest='command',required=True)
    commands.add_parser('build').add_argument('--destination',type=Path,required=True)
    commands.add_parser('verify').add_argument('--release',type=Path,required=True)
    args=parser.parse_args()
    try: result=build_release(ROOT,args.destination) if args.command=='build' else verify_release(args.release)
    except (ValueError,RuntimeError,OSError,zipfile.BadZipFile) as error:
        print(json.dumps({'verified':False,'error':str(error)}),file=sys.stderr); return 2
    print(json.dumps(result,indent=2)); return 0


if __name__=='__main__': raise SystemExit(main())
