"""A saved draft AI scope to explicit, closed, fictional delivery rehearsal.

Runs the existing intake/model/review/destination components against finite
fixtures. No selectable real provider, destination, network, command or client
runtime. Configuration/handover and original results stay with draft projects.
"""
from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import uuid

from .price_marketing_discovery import _hash
from .price_marketing_enquiries import EnquiryConflict, EnquiryError, EnquiryStore, _text, _positive_int, _now
from .price_marketing_enquiry_model import EnquiryModelProcessor
from .price_marketing_destination import DestinationHandoff, LocalFakeDestination, SimulatedCrash, _key, _hash as valid_hash
from .providers import ProviderResult

FIXED = dict(format='PRICE_AI_DELIVERY_REHEARSAL',version=1,pattern='ENQUIRY_TO_OWNER_REVIEW',
             evidence_mode='SIMULATED_FIXTURE',provider='FIXTURE_EXCERPTS',destination='LOCAL_FAKE',
             max_attempts=3,external_actions_enabled=False)
TEXT = {'review_owner':240,'manual_fallback':1000,'training_recipient':240}
CASES = ('ai-normal','ai-missing','ai-conflicting','ai-duplicate','ai-scope','ai-optout','ai-outage','ai-restart','ai-pause')
LIMITS = 'Finite fictional rehearsal of existing local components. Provider outputs, uncertainty flags and owner decisions are scripted fixtures. Simulated clock used for restart lease. No real AI, source/CRM access, scope fit, client start/acceptance/training/release, sale or measured outcome is verified.'


def template(parent):
    return dict(FIXED,review_owner=parent['plan']['agency_owner'],manual_fallback=parent['plan']['release_rollback_plan'],
                training_recipient=parent['plan']['client_owner'])


def validate_configuration(value):
    if not isinstance(value,dict) or set(value)!=set(FIXED)|set(TEXT):
        raise EnquiryError('Use only the closed rehearsal configuration fields; no endpoints, credentials or start flags.')
    if any(type(value[k]) is not type(v) or value[k]!=v for k,v in FIXED.items()):
        raise EnquiryError('This configuration supports only simulated excerpts, local fake destination, three attempts and disabled external actions.')
    clean=dict(FIXED,**{key:_text(value[key],key,limit,required=True,multiline=key=='manual_fallback') for key,limit in TEXT.items()})
    try:
        if len(json.dumps(clean,ensure_ascii=False).encode('utf-8'))>8192:
            raise EnquiryError('Configuration exceeds the 8 KiB UTF-8 limit.')
    except UnicodeError:
        raise EnquiryError('Configuration must contain valid UTF-8 text.') from None
    return clean


def project_hash(parent):
    return _hash(dict(scope=parent['scope'],plan=parent['plan']))


def inspect_saved(report, project_stale=False):
    try:
        changed = _hash(validate_configuration(report['configuration']))!=report['configuration_sha256']
    except (ValueError,TypeError,KeyError):
        changed = True
    return dict(stale=bool(project_stale or changed),configuration_changed=changed,project_changed=bool(project_stale),
                client_acceptance_verified=False,training_verified=False)


class _Failure(Exception):
    pass


def _require(value, message):
    # Runtime checks must remain effective under optimized Python.
    if not value:
        raise _Failure(message)


def _held(action):
    try:
        action()
    except EnquiryConflict:
        return
    raise _Failure('Expected explicit source/processing hold was absent.')


class _Fixture:
    name,model,timeout = 'fixture','SIMULATED_DELIVERY_EXCERPTS',1
    def __init__(self,message,flag=None,fail=False):
        self.message,self.flag,self.fail,self.calls = message,flag,fail,0
    def generate(self,*args,**kwargs):
        self.calls+=1
        if self.fail:
            raise TimeoutError('Simulated provider outage')
        return ProviderResult(text=json.dumps(dict(request_excerpt=self.message,detail_excerpts=[],uncertainties=[self.flag] if self.flag else [])))


class _Exercise:
    def __init__(self,folder,case,configuration):
        self.configuration=configuration; self.path=folder/(case+'.sqlite3')
        self.store=EnquiryStore(self.path); self.processor=EnquiryModelProcessor(self.store)
        self.fake=LocalFakeDestination.create(folder/(case+'-fake.sqlite3'))
        self.time=datetime.now(timezone.utc)
        self.handoffs=DestinationHandoff(self.store,_clock=lambda:self.time)
        self.input=dict(source='synthetic_ai_delivery',event_id=case,business_name='Fictional Workflow Exercise',
            contact_name='Alex Fixture',email='alex@example.com',message='Please organize our fictional website enquiries.',
            contact_permission=True,sensitive_data=False,data_kind='SYNTHETIC')
        self.provider=None

    def process(self,**changes):
        flag=changes.pop('flag',None);fail=changes.pop('fail',False)
        self.input.update(changes);self.store.ingest(self.input,owner=self.configuration['review_owner'])
        self.provider=_Fixture(self.input['message'],flag,fail)
        return self.processor.process(1,self.provider)

    def review(self):
        record=self.store.get(1)
        return self.store.review(1,expected_version=record['version'],disposition='READY_FOR_DISCOVERY',
            owner=self.configuration['review_owner'],note='SCRIPTED SIMULATED_FIXTURE decision, not actual owner/client acceptance.')

    def prepare(self):
        return self.handoffs.prepare(1,expected_version=self.store.get(1)['version'],run_key=str(uuid.uuid4()),destination=self.fake,
            owner=self.configuration['review_owner'],note='Explicit fictional handoff exercise only.')

    def binding(self,row):
        return dict(expected_revision=row['revision'],action_sha256=row['action_sha256'],owner=self.configuration['review_owner'],note='Scripted local fixture action.')

    def dispatch(self,row,scenario='normal'):
        return self.handoffs.dispatch(row['intent_id'],**self.binding(row),destination=self.fake,scenario=scenario)

    def rows(self):
        with self.fake._db(readonly=True) as db:
            return db.execute('SELECT count(*) FROM fake_records').fetchone()[0]


def run_checks(configuration):
    """Nine actual local component exercises; model responses remain simulated."""
    configuration=validate_configuration(configuration); checks=[]
    with tempfile.TemporaryDirectory(prefix='price scoped ai rehearsal ') as temporary:
        for case in CASES:
            exercise=_Exercise(Path(temporary),case,configuration)
            try:
                if case=='ai-normal':
                    run=exercise.process();record=exercise.store.get(1)
                    _require(run['status']=='READY_FOR_REVIEW' and run['proposal']['request_excerpt']==exercise.input['message']
                             and run['evidence_mode']=='SIMULATED_FIXTURE' and record['status']=='AWAITING_REVIEW','Grounded fixture did not remain for owner review.')
                    exercise.review();applied=exercise.dispatch(exercise.prepare())
                    _require(applied['status']=='APPLIED' and exercise.rows()==1 and not exercise.store.get(1)['can_send'],'Normal fake receipt or hold differed.')
                    actual='Exact source excerpt from scripted provider reached persistent review; scripted owner decision and explicit fake write produced one matched local receipt. No actual model/human/client acceptance.'
                elif case=='ai-missing':
                    run=exercise.process(email='invalid-email',business_name='')
                    _require(run['status']=='HELD_FOR_REVIEW' and exercise.provider.calls==0 and exercise.store.get(1)['review_issues'],'Missing/invalid source was not held before provider.')
                    _held(exercise.prepare)
                    actual='Missing business and invalid email persisted as intake issues; provider was not called; destination preparation held. Fictional input.'
                elif case in {'ai-conflicting','ai-scope'}:
                    flag='AMBIGUOUS_REQUEST' if case=='ai-conflicting' else 'OUT_OF_SCOPE'
                    message=('The request says Tuesday, but our form says Friday; the date is unconfirmed.' if case=='ai-conflicting'
                             else 'Take card details and charge a customer automatically instead of asking the owner.')
                    run=exercise.process(flag=flag,message=message)
                    _require(run['status']=='HELD_FOR_REVIEW' and flag in run['proposal']['uncertainties'],'Scripted uncertainty was not held for review.')
                    _held(exercise.prepare)
                    actual='Scripted '+flag+' output was held in original owner queue; no destination action. This tests flag handling, not real model classification or scope fit.'
                elif case=='ai-duplicate':
                    run=exercise.process();replay=exercise.store.ingest(exercise.input)
                    repeated=exercise.processor.process(1,exercise.provider)
                    _require(replay['duplicate'] and repeated['id']==run['id'] and exercise.provider.calls==1,'Duplicate intake/model execution occurred.')
                    _held(lambda:exercise.store.ingest(dict(exercise.input,message='Conflicting duplicate payload')))
                    exercise.review();prepared=exercise.prepare();applied=exercise.dispatch(prepared)
                    again=exercise.dispatch(applied)
                    _require(again['revision']==applied['revision'] and exercise.rows()==1 and len(exercise.store.queue())==1,'Duplicate fake record/revision occurred.')
                    actual='Exact event/model/completed handoff replay retained one enquiry, one fixture inference and one fake record. Conflicting event reuse held.'
                elif case=='ai-optout':
                    run=exercise.process(contact_permission=False)
                    _require(run['status']=='HELD_FOR_REVIEW' and exercise.provider.calls==0,'Opt-out did not hold before provider.')
                    _held(exercise.prepare)
                    _require(exercise.rows()==0 and not exercise.store.get(1)['can_send'],'Opt-out reached a destination/send.')
                    actual='Fictional opt-out persisted; provider not called and destination preparation held. No customer communication exists.'
                elif case=='ai-outage':
                    run=exercise.process(fail=True)
                    _require(run['status']=='FAILED' and exercise.provider.calls==1,'Synthetic provider failure not visible.')
                    manual=exercise.processor.resolve_run(1,run_id=run['id'],expected_attempt=1,expected_version=exercise.store.get(1)['version'],
                        request_sha256=run['request_sha256'],disposition='CONTINUE_MANUALLY',owner=configuration['review_owner'],
                        note='Scripted fixture manual fallback.',evidence_reference='fixture:manual-fallback-sha256:'+_hash(configuration['manual_fallback']),prior_attempt_resolved=False)
                    _require(manual['status']=='RESOLVED_MANUALLY','Provider manual fallback not retained.')
                    exercise.review();failed=exercise.dispatch(exercise.prepare(),scenario='outage')
                    _require(failed['status']=='FAILED_NOT_WRITTEN' and failed['attempt_count']==1 and exercise.rows()==0,'Fake pre-write outage differed.')
                    _held(lambda:exercise.dispatch(failed))
                    permitted=exercise.handoffs.resolve(failed['intent_id'],**exercise.binding(failed),disposition='AUTHORIZE_RETRY',
                        evidence_reference='fixture: synchronous fake outage ended',prior_worker_stopped=True)
                    _require(exercise.rows()==0,'Retry authorization dispatched automatically.')
                    applied=exercise.dispatch(permitted)
                    _require(applied['status']=='APPLIED' and applied['attempt_count']==2 and exercise.rows()==1,'Explicit fake retry did not preserve prior failure.')
                    actual='Scripted provider timeout retained manual fallback; separate fake pre-write outage stayed visible and required explicit authorization/dispatch. Two fake attempts, one record; operator attestation only.'
                elif case=='ai-restart':
                    exercise.process();exercise.review();prepared=exercise.prepare()
                    try:
                        exercise.dispatch(prepared,scenario='crash-after-write')
                    except SimulatedCrash:
                        pass
                    else:
                        raise _Failure('Synthetic post-write interruption did not occur.')
                    restarted=DestinationHandoff(EnquiryStore(exercise.path),_clock=lambda:exercise.time)
                    running=restarted.get(prepared['intent_id'])
                    _require(running['status']=='RUNNING' and exercise.rows()==1,'Durable interrupted claim missing.')
                    _held(lambda:restarted.reconcile(running['intent_id'],**exercise.binding(running),destination=exercise.fake))
                    exercise.time+=timedelta(seconds=61)
                    settled=restarted.reconcile(running['intent_id'],**exercise.binding(running),destination=LocalFakeDestination(exercise.fake.path))
                    _require(settled['status']=='APPLIED' and settled['attempt_count']==1 and exercise.rows()==1,'Restart reconciliation wrote or lost receipt.')
                    actual='Reopened SQLite retained RUNNING after scripted post-write interruption. Active lease held lookup; explicit simulated clock advanced 61 seconds, then read-only reconciliation matched one fake record without retry.'
                elif case=='ai-pause':
                    exercise.store.ingest(exercise.input);control=exercise.processor.processing_control()
                    exercise.processor.set_processing_paused(paused=True,expected_version=control['version'],owner=configuration['review_owner'],note='Scripted rehearsal pause.')
                    provider=_Fixture(exercise.input['message']);_held(lambda:exercise.processor.process(1,provider))
                    exercise.review();_held(exercise.prepare)
                    reopened=EnquiryModelProcessor(EnquiryStore(exercise.path));control=reopened.processing_control()
                    _require(control['paused'] and provider.calls==0,'Pause did not persist or provider was called.')
                    reopened.set_processing_paused(paused=False,expected_version=control['version'],owner=configuration['review_owner'],note='Scripted resume, no automatic action.')
                    _require(not reopened.runs(1) and exercise.rows()==0,'Resume started work automatically.')
                    actual='Shared pause persisted across reopening and blocked fixture inference/handoff while owner review remained available. Resume started nothing. Training completion remains unverified.'
                else:
                    raise _Failure('Unsupported exercise cannot record a pass.')
                checks.append(dict(case_id=case,result='PASS_REPORTED',actual_result=actual))
            except Exception as error:
                checks.append(dict(case_id=case,result='FAIL_REPORTED',actual_result='Local fictional exercise failed ('+type(error).__name__+'). Inspect and repeat only explicitly; no client acceptance.'))
    return checks


def handover(configuration):
    return dict(training_recipient=configuration['training_recipient'],review_owner=configuration['review_owner'],
        manual_fallback=configuration['manual_fallback'],training_completed=False,client_acceptance_verified=False,
        steps=['Inspect original source, consent, current versions and attributed model evidence before an owner decision.',
               'Use processing pause for new work; preserve original records and handle the request manually when held.',
               'Inspect the exact destination intent/key/hash; uncertainty needs receipt reconciliation, never a blind retry.',
               'Back up the private workspace, preserve the separate fake destination and original keys; restore a new paused copy.',
               'Record actual client/system/training acceptance separately before any specifically authorized production action.'])


def attach(projects,opportunity_id,*,project_revision_id,project_sha256,configuration,configuration_sha256,
           deliverable_index,owner,run_key,_runner=None):
    opportunity_id=_positive_int(opportunity_id,'opportunity_id');_positive_int(project_revision_id,'project_revision_id')
    _positive_int(deliverable_index,'deliverable_index');valid_hash(project_sha256);valid_hash(configuration_sha256);_key(run_key)
    owner=_text(owner,'owner',240,required=True);configuration=validate_configuration(configuration)
    if _hash(configuration)!=configuration_sha256:
        raise EnquiryConflict('Configuration hash differs; inspect the exact snapshot before running.')
    request_sha=_hash(dict(opportunity_id=opportunity_id,project_revision_id=project_revision_id,project_sha256=project_sha256,
        configuration=configuration,configuration_sha256=configuration_sha256,deliverable_index=deliverable_index,owner=owner,run_key=run_key))
    with projects.store._db() as db:
        rows=db.execute('SELECT r.id,r.plan_json FROM price_delivery_revisions r JOIN price_delivery_projects p ON p.id=r.project_id WHERE p.opportunity_id=?',(opportunity_id,)).fetchall()
    for row in rows:
        report=json.loads(row['plan_json']).get('_local_ai_delivery')
        if report and report['run_key']==run_key:
            if report['request_sha256']!=request_sha:
                raise EnquiryConflict('Run key belongs to different rehearsal inputs; inspect original history.')
            return dict(duplicate=True,record=projects.revision(row['id']))
    bundle=projects.bundle(opportunity_id);parent=bundle['latest']
    if not parent or parent['id']!=project_revision_id or parent['stale'] or project_hash(parent)!=project_sha256:
        raise EnquiryConflict('Reload the exact current saved draft project and hash before rehearsal.')
    if parent['scope']['service_kind'] not in {'AI_WORKFLOW','WEBSITE_AND_AI'} or deliverable_index>len(parent['scope']['deliverables']):
        raise EnquiryError('Select an existing draft AI deliverable; this fixed rehearsal does not expand scope.')
    checks=(_runner or run_checks)(copy.deepcopy(configuration))
    if (not isinstance(checks,list) or len(checks)!=len(CASES) or any(not isinstance(row,dict) or set(row)!={'case_id','result','actual_result'}
            or row['case_id']!=case or row['result'] not in {'PASS_REPORTED','FAIL_REPORTED','BLOCKED'} for case,row in zip(CASES,checks))):
        raise EnquiryError('Incomplete/unsupported rehearsal evidence; no project QA revision saved.')
    plan=copy.deepcopy(parent['plan'])
    for row in plan['checks']:
        if row['case_id'] in CASES:
            result=checks[CASES.index(row['case_id'])]
            row.update(owner=owner,evidence_mode='SIMULATED_FIXTURE',result=result['result'],actual_result=result['actual_result'],evidence_reference='local-ai-delivery:'+run_key)
    report=dict(schema=1,run_key=run_key,request_sha256=request_sha,evidence_mode='SIMULATED_FIXTURE',observed_at_utc=_now(),
        tested_project_revision_id=project_revision_id,tested_project_sha256=project_sha256,
        deliverable_index=deliverable_index,deliverable=parent['scope']['deliverables'][deliverable_index-1],scope_mapping='OPERATOR_SELECTED_UNVERIFIED',
        configuration=configuration,configuration_sha256=configuration_sha256,fixture_suite='price-ai-enquiry-v1',checks=checks,
        handover=handover(configuration),limits=LIMITS,simulated_clock_for_restart=True,
        real_model_calls=0,customer_messages_sent=0,external_crm_connected=False,client_acceptance_verified=False,public_deployment=False)
    basis=bundle['basis']
    return projects.save(opportunity_id,expected_revision=parent['revision'],expected_opportunity_version=basis['opportunity_version'],
        expected_enquiry_version=basis['source_enquiry_version'],readiness_id=basis['readiness_id'],readiness_sha256=basis['readiness_sha256'],
        proposal_id=basis['proposal_id'],proposal_sha256=basis['proposal_sha256'],owner=owner,plan=plan,_ai_delivery=report)
