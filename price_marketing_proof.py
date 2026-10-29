"""Finite historical local proof recognition shared by public and private views.

Only named records and safe metadata leave this module. No network, database,
model, report execution or customer action. Fingerprints detect change only.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import stat

MAX_BYTES=256*1024
SOURCES={
    'website-capture': 'business_setup/verification/connected-preview-session-local.json',
    'website-checks': 'business_setup/verification/website-delivery-qa-local.json',
    'ai-rehearsal': 'business_setup/verification/scoped-ai-delivery-local.json',
}
PRIMARY={
    'website-capture': ('LOCAL_CONNECTED_BROWSER_FICTIONAL_INPUT',frozenset({
        'service_cta_submits_fictional_enquiry_with_explicit_consent',
        'original_enquiry_reaches_private_review_and_owner_decision_persists',
        'owner_review_creates_owned_opportunity_with_next_action',
        'discovery_scope_produces_unpriced_unapproved_internal_proposal',
        'proposal_bound_readiness_keeps_missing_agreement_payment_intake_blocked',
        'saved_scope_reaches_draft_onboarding_without_starting_delivery',
        'browser_reload_retains_connected_opportunity_readiness_and_project',
        'customer_and_owner_screens_fit_mobile_viewport',
        'no_javascript_errors_remote_requests_or_outgoing_actions',
        'same_ports_server_restart_retains_full_funnel_and_rotates_private_session'})),
    'website-checks': ('LOCAL_GENERATED_ARTIFACT_DRAFT_PROJECT_QA_FICTIONAL_INPUTS',frozenset({
        'four_actual_local_checks_saved_on_exact_draft_artifact_without_acceptance_or_workspace_test_leads',
        'same_explicit_run_key_reads_saved_result_without_retesting_or_duplicate_revision',
        'private_project_ui_displays_original_report_exact_hashes_fixture_limits_and_client_holds',
        'private_http_cannot_smuggle_artifact_results_through_operator_project_fields',
        'artifact_change_is_stale_on_reload_and_preserves_original_hashes_without_automatic_run',
        'actual_mobile_failure_is_persisted_in_new_revision_without_overwriting_previous_pass_or_client_holds',
        'later_planning_revision_requires_fresh_qa_and_retains_stale_previous_result',
        'restart_and_mobile_private_ui_retain_history_with_new_session_and_no_client_start',
        'clean_extracted_cli_inspects_runs_and_replays_exact_evidence_in_existing_private_project'})),
    'ai-rehearsal': ('LOCAL_SCOPED_AI_REHEARSAL_SOURCE_EXTRACTED_PRIVATE_UI',frozenset({
        'reads_inspect_and_private_panel_run_no_models_fixtures_or_project_writes',
        'actual_nine_fixture_exercises_bind_exact_project_configuration_without_business_test_leads_or_scope_website_passes',
        'private_panel_retains_original_hashes_limits_handover_and_unverified_training_client_gates',
        'completed_exact_replay_never_reruns_and_changed_unsafe_configuration_cannot_rewrite_saved_evidence',
        'private_auth_and_ordinary_project_api_cannot_inject_machine_report_or_start_delivery',
        'new_planning_revision_keeps_original_results_but_requires_nine_fresh_ai_checks',
        'clean_extracted_cli_contains_named_dependencies_guide_and_saves_exact_replay_without_real_ai',
        'restart_mobile_and_source_withdrawal_preserve_history_stale_flags_and_client_holds',
        'no_javascript_errors_unexpected_requests_real_models_sends_payments_or_deployments'})),
}


def _ordinary(path):
    path=Path(path).absolute()
    if path.resolve()!=path:raise ValueError('Use ordinary source paths without aliases or traversal.')
    return path


def _read(path):
    path=_ordinary(path)
    descriptor=os.open(path,os.O_RDONLY|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_NONBLOCK',0))
    with os.fdopen(descriptor,'rb') as handle:
        info=os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_size>MAX_BYTES:raise ValueError('Source is not a bounded ordinary file.')
        raw=handle.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:raise ValueError('Source exceeds its size limit.')
    return raw


def _pairs(pairs):
    result={}
    for key,value in pairs:
        if key in result:raise ValueError('Repeated evidence fields are unsupported.')
        result[key]=value
    return result


def _reject_constant(_):
    raise ValueError('Non-finite evidence is unsupported.')


def _positive(value):return type(value) is int and 0<value<=10000
def _zero(value):return type(value) is int and value==0
def _flags(value):return isinstance(value,dict) and bool(value) and all(v is True for v in value.values())
def _unverified(value):return isinstance(value,str) and value.startswith('UNVERIFIED')


def _browser(value):
    return (isinstance(value,dict) and value.get('javascript_errors')==[] and value.get('unexpected_requests',[])==[]
            and (_flags(value['checks']) if 'checks' in value else _positive(value.get('passed'))))


def _primary(proof_id,value):
    expected=PRIMARY[proof_id]
    return isinstance(value,dict) and value.get('scope')==expected[0] and _flags(value.get('checks')) and set(value['checks'])==expected[1]


def _recorded(proof_id,value):
    if not isinstance(value,dict) or type(value.get('version')) is not int or value['version']!=1:return False
    if proof_id=='website-capture':
        python=value.get('python',{});browser=value.get('isolated_browser',{});gates=value.get('live_gates',{})
        return (value.get('scope')=='LOCAL_SOURCE_CONNECTED_TEST_SERVERS_FICTIONAL_INPUTS' and value.get('workflow')=='connected_preview_testing'
            and isinstance(python,dict) and _positive(python.get('passed')) and _zero(python.get('failures'))
            and _browser(browser) and _primary(proof_id,browser)
            and _zero(browser.get('real_model_calls')) and _zero(browser.get('customer_messages_sent'))
            and isinstance(gates,dict) and all(gates.get(k) is False for k in
                ('real_model_behaviour','external_crm','public_deployment','verified_payment_or_sale','client_acceptance','measured_outcome')))
    expected={
        'website-checks':('scoped_website_delivery_qa','LOCAL_CONNECTED_ARTIFACT_QA_VERIFIED_LIVE_CLIENT_ACCEPTANCE_BLOCKED','artifact_and_private_project'),
        'ai-rehearsal':('scoped_ai_workflow_delivery','LOCAL_SCOPED_AI_REHEARSAL_VERIFIED_LIVE_CLIENT_ACCEPTANCE_BLOCKED','scoped_ai_delivery'),
    }.get(proof_id)
    if not expected:return False
    v=value.get('verification',{});live=value.get('live_and_commercial_evidence',{})
    if not isinstance(v,dict) or not isinstance(live,dict):return False
    suites=v.get('python_suites');browsers=v.get('browser_suites');primary=browsers.get(expected[2],{}) if isinstance(browsers,dict) else {}
    return (value.get('workflow')==expected[0] and value.get('status')==expected[1]
        and isinstance(suites,list) and bool(suites) and all(isinstance(s,dict) and _positive(s.get('passed')) for s in suites)
        and _positive(v.get('python_tests')) and v['python_tests']==sum(s['passed'] for s in suites)
        and isinstance(browsers,dict) and bool(browsers) and all(_browser(s) for s in browsers.values())
        and _positive(v.get('browser_acceptance_checks')) and v['browser_acceptance_checks']==sum(len(s['checks']) if _flags(s.get('checks')) else s['passed'] for s in browsers.values())
        and _primary(proof_id,primary) and _zero(primary.get('real_model_calls')) and _zero(primary.get('customer_messages_sent'))
        and live.get('public_deployment') is False and _zero(live.get('customer_messages_sent'))
        and _unverified(live.get('real_model_behavior'))
        and _unverified(live.get('external_crm_or_client_system') if proof_id=='website-checks' else live.get('external_crm'))
        and (live.get('actual_client_delivery_training_signoff')=='UNVERIFIED' if proof_id=='website-checks' else live.get('client_scope_fit_acceptance_training')=='UNVERIFIED')
        and live.get('buyer_demand')=='UNVERIFIED' and live.get('measured_outcomes')=='NOT_MEASURED')


def snapshot(root):
    """Only finite IDs, state, a checked UTC date and a digest may leave this function."""
    root=_ordinary(root);rows=[]
    for proof_id,relative in SOURCES.items():
        row=dict(id=proof_id,state='UNAVAILABLE',recorded_date='',record_sha256='')
        try:
            raw=_read(root/relative);value=json.loads(raw,object_pairs_hook=_pairs,parse_constant=_reject_constant)
            if not _recorded(proof_id,value):raise ValueError('Unsupported or non-passing local record.')
            stamp=value.get('verified_at_utc') if proof_id=='website-capture' else value.get('executed_at_utc')
            if not isinstance(stamp,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)',stamp):
                raise ValueError('A recorded UTC timestamp is required.')
            recorded=datetime.fromisoformat(stamp.replace('Z','+00:00'))
            if recorded>datetime.now(timezone.utc):raise ValueError('Future evidence is not a past test record.')
            row.update(state='RECORDED_LOCAL_TESTS',recorded_date=recorded.date().isoformat(),record_sha256=hashlib.sha256(raw).hexdigest())
        except (OSError,ValueError,TypeError,KeyError,RecursionError):
            pass  # Fail closed. No exception/private text is rendered into the website.
        rows.append(row)
    return rows

