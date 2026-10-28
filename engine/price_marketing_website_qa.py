"""Explicit finite local tests of a selected fictional site; no client acceptance."""
from __future__ import annotations
import copy
import hashlib
import json
from pathlib import Path
import re
import shutil
import tempfile
import threading
from urllib.parse import unquote, urlsplit

from .price_marketing_client_site import load_site, create_client_server, _plain_file
from .price_marketing_discovery import _hash
from .price_marketing_enquiries import EnquiryError, EnquiryConflict, _now, _positive_int, _text

CASES = ('website-desktop','website-mobile','website-accessibility','website-enquiry')
RESULTS = (
    'Local page titles/descriptions and named internal links loaded. Business facts, scope fit and visual approval remain unverified.',
    'All named HTML pages fit a 390 px viewport without horizontal overflow. This is a local layout check, not client visual approval.',
    'Named form controls have labels; Tab reaches the next control and required-input validation holds an empty form. This is not a complete accessibility audit.',
    'Fictional intake reached the local owner with opt-out; replay/conflict/invalid input, bounded 503 retry/manual copy and database retention after website restart checked. No external CRM or real client acceptance.',
)
LIMITS = 'Fictional local technical checks only. Scope fit, approved facts/materials, live systems, production security, client acceptance/training/release and outcomes are unverified. Prose scope acceptance and AI cases are not automatically passed.'


def project_hash(record):
    return _hash(dict(scope=record['scope'], plan=record['plan']))


def artifact(site):
    path=Path(site).absolute()
    if path.resolve()!=path or len(str(path))>1000: raise EnquiryError('Select an ordinary bounded site directory.')
    loaded=load_site(path)
    return dict(path=str(path),manifest_sha256=hashlib.sha256(_plain_file(path/'site-manifest.json')).hexdigest(),
                config_sha256=loaded['manifest']['config_sha256'],scope_sha256=loaded['manifest']['scope_sha256'],
                pages=sorted(name for name in loaded['manifest']['files'] if name.endswith('.html')),
                asset_sha256=_hash(loaded['manifest']['files'])), loaded


def inspect_saved(report, project_stale=False):
    """Read/check selected artifact bytes only. Never reruns tests or starts servers."""
    try:
        current,_=artifact(report['artifact']['path']); available=True
        changed=current!=report['artifact']
    except (OSError,ValueError,KeyError,RuntimeError):
        available=False; changed=True
    return dict(stale=bool(project_stale or changed), artifact_available=available, artifact_changed=changed,
                project_changed=bool(project_stale), client_acceptance_verified=False)


def run_checks(site):
    """Four bounded browser checks. Temporary fictional records, owned loopback ports."""
    if not __debug__:
        raise EnquiryError('QA assertions require normal Python mode. Optimized -O/-OO execution cannot record a local pass.')
    try:
        from playwright.sync_api import sync_playwright, expect
    except ImportError:
        raise EnquiryError('Local QA requires an existing Playwright and Chromium installation. No dependency is installed and no QA revision was saved.') from None
    from .price_marketing_review import create_server as review_server
    loaded=load_site(site); checks=[]; unexpected=[]; errors=[]; servers=[]; workers=[]
    def start(server):
        servers.append(server); worker=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.05},daemon=True)
        try:
            worker.start()
        except BaseException:
            servers.pop();server.server_close();raise
        workers.append(worker); return server
    with tempfile.TemporaryDirectory(prefix='price artifact qa ') as temporary:
        db=Path(temporary)/'fictional.sqlite3'
        try:
            web=start(create_client_server(site,db,0)); owner=start(review_server(db,0))
            ports={web.server_port,owner.server_port}
            with sync_playwright() as p:
                try:
                    browser=p.chromium.launch(headless=True,executable_path=shutil.which('chromium'))
                except Exception:
                    raise EnquiryError('The existing browser could not start. Inspect local browser availability before another explicit run; no QA revision was saved.') from None
                try:
                    context=browser.new_context(viewport={'width':1365,'height':1000},reduced_motion='reduce')
                    context.set_default_timeout(4000);context.set_default_navigation_timeout(5000)
                    def guard(route):
                        url=urlsplit(route.request.url)
                        if url.scheme in {'http','https'} and url.hostname=='127.0.0.1' and url.port in ports: route.continue_()
                        else: unexpected.append('Blocked request outside owned local ports.');route.abort()
                    context.route('**/*',guard)
                    context.on('page',lambda page:page.on('pageerror',lambda error:errors.append('Browser script error.')))
                    page=context.new_page(); page.on('dialog',lambda dialog:dialog.accept())
                    def check(case,action):
                        before=(len(unexpected),len(errors))
                        try:
                            action(); assert before==(len(unexpected),len(errors))
                            checks.append(dict(case_id=case,result='PASS_REPORTED',actual_result=RESULTS[CASES.index(case)]))
                        except Exception as error:
                            checks.append(dict(case_id=case,result='FAIL_REPORTED',actual_result='Local check failed ('+type(error).__name__+'). Inspect this artifact; no client acceptance is established.'))
                    def desktop():
                        for name in sorted(loaded['manifest']['files']):
                            if not name.endswith('.html'):continue
                            page.goto(web.local_url+name); assert page.locator('h1').count()==1
                            assert page.title() and page.locator('meta[name=description]').get_attribute('content')
                            for href in page.locator('a').evaluate_all('(links)=>links.map(a=>a.getAttribute("href"))'):
                                url=urlsplit(href); assert not url.scheme and not url.netloc and not url.query
                                target=url.path or name; assert target in loaded['manifest']['files']
                                assert page.request.get(web.local_url+target).status==200
                                if url.fragment:
                                    assert page.evaluate('async ({target,anchor}) => { const response=await fetch(target); const html=await response.text(); return new DOMParser().parseFromString(html,"text/html").getElementById(anchor)!==null; }',{'target':target,'anchor':unquote(url.fragment)})
                    def mobile():
                        page.set_viewport_size({'width':390,'height':844})
                        for name in loaded['manifest']['files']:
                            if name.endswith('.html'):
                                page.goto(web.local_url+name); assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                    def accessible():
                        page.goto(web.local_url); expect(page.locator('#submit-enquiry')).to_be_enabled()
                        for name in ('name','business','email','interest','website','challenge','followup'):
                            field=page.locator('[name='+name+']'); assert field.evaluate('(el)=>el.labels.length>0')
                        page.locator('[name=name]').focus();page.keyboard.press('Tab')
                        expect(page.locator('[name=business]')).to_be_focused()
                        page.locator('#submit-enquiry').click();assert page.locator('input:invalid').count()>0
                    def enquiry():
                        page.goto(web.local_url);expect(page.locator('#submit-enquiry')).to_be_enabled()
                        page.locator('[name=name]').fill('Fictional Artifact QA')
                        page.locator('[name=business]').fill('Fictional Artifact QA Business')
                        page.locator('[name=email]').fill('fixture@example.com')
                        page.locator('[name=challenge]').fill('Fictional local QA: preserve the correct artefact enquiry and opt-out for owner review.')
                        payloads=[]
                        page.on('request',lambda r:payloads.append(r.post_data_json) if r.method=='POST' and urlsplit(r.url).path=='/api/enquiries' else None)
                        page.locator('#submit-enquiry').click();expect(page.locator('#form-status')).to_contain_text('Saved to the local owner-review queue')
                        assert len(payloads)==1
                        headers={'Origin':web.local_url.rstrip('/')}
                        response=page.request.post(web.local_url+'api/enquiries',headers=headers,data=payloads[0]);assert response.status==200 and response.json()['duplicate']
                        response=page.request.post(web.local_url+'api/enquiries',headers=headers,data={**payloads[0],'business':'Conflicting fixture'});assert response.status==409
                        response=page.request.post(web.local_url+'api/enquiries',headers=headers,data={'name':'Missing fixture'});assert response.status==400
                        private=context.new_page(); private.goto(owner.session_url)
                        expect(private.locator('#business-name')).to_have_text('Fictional Artifact QA Business')
                        expect(private.locator('#original-message')).to_contain_text('Site manifest SHA256:')
                        assert page.request.get(f'http://127.0.0.1:{owner.server_port}/api/enquiries').status==401
                        from .price_marketing_enquiries import EnquiryStore
                        store=EnquiryStore(db); assert len(store.queue())==1 and not store.get(1)['enquiry']['contact_permission']
                        assert store.get(1)['model_status']=='NOT_RUN'
                        page.locator('#new-enquiry').click()
                        for name,value in [('name','Fictional Outage'),('business','Fictional Outage Business'),('email','fixture@example.com'),('challenge','Fictional destination outage and manual reconciliation only.')]:
                            page.locator('[name='+name+']').fill(value)
                        outages=[]
                        def outage(route):
                            outages.append(route.request.post_data_json)
                            route.fulfill(status=503,json={'error':'SIMULATED_DESTINATION_OUTAGE'})
                        page.route('**/api/enquiries',outage)
                        for i in range(3):
                            page.locator('#submit-enquiry').click()
                            expect(page.locator('#retry-note')).to_contain_text('Explicit attempts: '+str(i+1)+' of 3')
                        expect(page.locator('#submit-enquiry')).to_be_disabled()
                        assert len(outages)==3 and outages[0]==outages[1]==outages[2] and len(store.queue())==1
                        page.locator('#copy-request').click();assert outages[0]['event_id'] in page.locator('#request-text').input_value()
                        web.shutdown();web.server_close();workers[0].join(timeout=3)
                        restarted=start(create_client_server(site,db,0));ports.add(restarted.server_port)
                        page.goto(restarted.local_url);expect(page.locator('#submit-enquiry')).to_be_enabled()
                        again=page.request.post(restarted.local_url+'api/enquiries',headers={'Origin':restarted.local_url.rstrip('/')},data=payloads[0])
                        assert again.status==200 and again.json()['duplicate'] and len(store.queue())==1
                        private.reload();expect(private.locator('#business-name')).to_have_text('Fictional Artifact QA Business')
                        private.close()
                    for case,action in zip(CASES,(desktop,mobile,accessible,enquiry)):check(case,action)
                finally:browser.close()
        finally:
            for server,worker in reversed(list(zip(servers,workers))):
                if worker.is_alive():server.shutdown()
                server.server_close()
            for worker in workers:worker.join(timeout=3)
    if any(worker.is_alive() for worker in workers):raise EnquiryError('An owned test worker did not stop; inspect before another run.')
    return checks


def attach(projects, opportunity_id, *, project_revision_id, project_sha256, site, manifest_sha256,
           pages, deliverable_index, owner, run_key, _runner=None):
    """CLI-only explicit run. Persist via the existing revision/audit transaction."""
    opportunity_id=_positive_int(opportunity_id,'opportunity_id');_positive_int(project_revision_id,'project_revision_id')
    _positive_int(deliverable_index,'deliverable_index');owner=_text(owner,'owner',240,required=True)
    for value in (project_sha256,manifest_sha256):
        if not isinstance(value,str) or not re.fullmatch('[0-9a-f]{64}',value):raise EnquiryError('Exact lowercase SHA256 references are required.')
    if not isinstance(run_key,str) or not re.fullmatch('[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}',run_key):raise EnquiryError('A UUIDv4 run key is required.')
    if not isinstance(pages,list) or not pages or len(pages)>4 or any(not isinstance(v,str) for v in pages) or len(set(pages))!=len(pages):raise EnquiryError('Explicit distinct expected page names are required.')
    site=str(Path(site).absolute())
    request_sha=_hash(dict(opportunity_id=opportunity_id,project_revision_id=project_revision_id,project_sha256=project_sha256,
        site=site,manifest_sha256=manifest_sha256,pages=sorted(pages),deliverable_index=deliverable_index,owner=owner,run_key=run_key))
    with projects.store._db() as db:
        prior=db.execute('SELECT r.id,r.plan_json FROM price_delivery_revisions r JOIN price_delivery_projects p ON p.id=r.project_id WHERE p.opportunity_id=?',(opportunity_id,)).fetchall()
    for row in prior:
        report=json.loads(row['plan_json']).get('_local_website_qa')
        if report and report['run_key']==run_key:
            if report['request_sha256']!=request_sha:raise EnquiryConflict('Run key belongs to different inputs; inspect saved history.')
            return dict(duplicate=True,record=projects.revision(row['id']))
    bundle=projects.bundle(opportunity_id);parent=bundle['latest']
    if not parent or parent['id']!=project_revision_id or parent['stale'] or project_hash(parent)!=project_sha256:
        raise EnquiryConflict('Reload the current saved draft project and exact hash before testing.')
    if parent['scope']['service_kind'] not in {'WEBSITE','WEBSITE_AND_AI'} or deliverable_index>len(parent['scope']['deliverables']):
        raise EnquiryError('Select a saved website deliverable. This runner adds no scope.')
    identity,_loaded=artifact(site)
    if identity['manifest_sha256']!=manifest_sha256 or identity['pages']!=sorted(pages):raise EnquiryConflict('Selected artifact or explicit page inventory changed.')
    checks=(_runner or run_checks)(site)
    if (not isinstance(checks,list) or len(checks)!=len(CASES) or any(not isinstance(c,dict) or set(c)!={'case_id','result','actual_result'} or
            c['case_id']!=case or c['result'] not in {'PASS_REPORTED','FAIL_REPORTED','BLOCKED'} for case,c in zip(CASES,checks))):
        raise EnquiryError('Local check set is incomplete or unsupported; no QA revision saved.')
    after,_=artifact(site)
    if after!=identity:raise EnquiryConflict('Artifact changed during the run. Preserve it and inspect before testing a new version.')
    plan=copy.deepcopy(parent['plan'])
    for row in plan['checks']:
        if row['case_id'] in CASES:
            result=checks[CASES.index(row['case_id'])]
            row.update(owner=owner,evidence_mode='SIMULATED_FIXTURE',result=result['result'],actual_result=result['actual_result'],evidence_reference='local-website-qa:'+run_key)
    report=dict(schema=1,run_key=run_key,request_sha256=request_sha,evidence_mode='SIMULATED_FIXTURE',observed_at_utc=_now(),
        tested_project_revision_id=project_revision_id,tested_project_sha256=project_sha256,
        deliverable_index=deliverable_index,deliverable=parent['scope']['deliverables'][deliverable_index-1],
        scope_mapping='OPERATOR_SELECTED_UNVERIFIED',artifact=identity,checks=checks,limits=LIMITS,
        client_acceptance_verified=False,real_model_calls=0,customer_messages_sent=0,public_deployment=False)
    basis=bundle['basis']
    return projects.save(opportunity_id,expected_revision=parent['revision'],expected_opportunity_version=basis['opportunity_version'],
        expected_enquiry_version=basis['source_enquiry_version'],readiness_id=basis['readiness_id'],readiness_sha256=basis['readiness_sha256'],
        proposal_id=basis['proposal_id'],proposal_sha256=basis['proposal_sha256'],owner=owner,plan=plan,_website_qa=report)
