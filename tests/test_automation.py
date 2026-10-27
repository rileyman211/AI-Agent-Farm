import json
import sqlite3
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from engine.packs import WorkflowPackRegistry, PackError
from engine.queueing import AutomationQueue
from engine.state import StateStore, utcnow
from engine.swarm import SwarmRegistry

ROOT = Path(__file__).resolve().parents[1]


def default_state():
    return {'version':'test','missions':[],'events':[],'agents':[],'metrics':{},'event_seq':0,'runtime':{}}


class FakeWorkspace:
    def __init__(self, base):
        self.base = Path(base)
    def root(self, mission_id):
        p = self.base / 'runs' / mission_id / 'workspace'
        p.mkdir(parents=True, exist_ok=True)
        return p


class FakeEngine:
    def __init__(self, store):
        self.store = store
        self.approvals = 0
        self.created = 0
        self.resumed = []
        self.workspace = FakeWorkspace(store.path.parent)
    def create_mission(self, title, brief, workflow_id='core_handoff', run_mode='auto', inputs=None, trigger=None, token_budget=None, stage_token_limit=None, delivery_recipe_id=None, workflow_pack=None, queue_job_id=None):
        self.created += 1
        m = {'id': f'm{self.created}', 'title':title, 'brief':brief, 'workflow_id':workflow_id, 'run_mode':run_mode,
             'status':'RUNNING' if run_mode=='auto' else 'PAUSED', 'trigger':trigger or {}, 'error':None, 'workflow_pack':workflow_pack or {}, 'queue_job_id':queue_job_id}
        with self.store.lock:
            self.store.state['missions'].insert(0,m); self.store.save()
        return m
    def start_auto(self, mission_id):
        self.resumed.append(mission_id)
    def cancel(self, mission_id):
        for m in self.store.state['missions']:
            if m['id']==mission_id: m['status']='CANCELLED'; self.store.save(); return m
        raise KeyError(mission_id)
    def approve(self, mission_id, **kwargs):
        self.approvals += 1
        raise AssertionError('automation queue must never approve missions')


class AutomationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); base=Path(self.tmp.name)
        self.store=StateStore(base/'state.json', default_state)
        self.packs=WorkflowPackRegistry(ROOT/'config'/'workflow_packs.json')
        self.engine=FakeEngine(self.store)
        self.q=AutomationQueue(base/'automation.sqlite3', self.packs, self.engine, self.store, max_concurrency=1, tick_seconds=.05)
        self.base=base
    def tearDown(self):
        self.q.stop(); self.tmp.cleanup()

    def require_pack_enabled(self, pack_id):
        if not self.packs.get(pack_id).get('enabled', False):
            self.skipTest(f'{pack_id} intentionally disabled by current operating profile')

    def test_pack_compiles_and_hash_is_stable(self):
        a=self.packs.compile('verified_production', {'subject':'Alpha','instructions':'Build it.'})
        b=self.packs.compile('verified_production', {'subject':'Alpha','instructions':'Build it.'})
        self.assertEqual(a['pack_hash'], b['pack_hash'])
        self.assertEqual(a['workflow_id'], 'verified_production')
        self.assertIn('Alpha', a['title'])
        with self.assertRaises(PackError): self.packs.compile('verified_production', {'subject':'x'})
        with self.assertRaises(PackError): self.packs.compile('verified_production', {'subject':'x','instructions':'y','evil':'z'})
        with self.assertRaises(PackError): self.packs.compile('automation_handoff_pack', {'subject':'x','instructions':'y'})

    def test_swarm_lane_priority_prefers_first_cash_over_higher_raw_passive_priority(self):
        self.engine.swarm = SwarmRegistry(ROOT/'config'/'swarm.json')
        passive = self.q.enqueue('passive_income_factory', {}, priority=80)
        cash = self.q.enqueue('active_cash_buyer_scout', {}, priority=10)
        claimed = self.q._claim_next()
        self.assertEqual(claimed['id'], cash['id'])
        self.assertEqual(claimed['swarm_lane'], 'life_science_first_cash')
        self.assertGreater(claimed['effective_priority'], self.q.get_job(passive['id'])['effective_priority'])

    def test_queue_launches_one_and_human_gate_frees_concurrency_without_approval(self):
        j1=self.q.enqueue('verified_production', {'subject':'One','instructions':'Do one.'})
        j2=self.q.enqueue('verified_production', {'subject':'Two','instructions':'Do two.'})
        self.q.tick()
        a=self.q.get_job(j1['id']); b=self.q.get_job(j2['id'])
        self.assertEqual(a['state'],'RUNNING'); self.assertEqual(b['state'],'QUEUED')
        mid=a['mission_id']; m=next(x for x in self.store.state['missions'] if x['id']==mid); m['status']='AWAITING_APPROVAL'; self.store.save()
        self.q.tick()
        self.assertEqual(self.q.get_job(j1['id'])['state'],'WAITING_HUMAN')
        self.assertEqual(self.q.get_job(j2['id'])['state'],'RUNNING')
        self.assertEqual(self.engine.approvals,0)

    def test_scheduled_fire_has_idempotency_and_no_duplicate_after_restart(self):
        sched=self.q.add_schedule('once','verified_production', {'subject':'Scheduled','instructions':'Run once.'}, kind='once', run_at=(datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat())
        self.q.tick()
        snap=self.q.snapshot(); jobs=[j for j in snap['jobs'] if j['schedule_id']==sched['id']]
        self.assertEqual(len(jobs),1)
        idem=jobs[0]['idempotency_key']
        # Recreate queue on same DB and force the same schedule fire time; UNIQUE idempotency must preserve one job.
        self.q.stop(); q2=AutomationQueue(self.base/'automation.sqlite3', self.packs, self.engine, self.store, max_concurrency=1, tick_seconds=.05)
        with q2._connect() as con:
            con.execute("UPDATE schedules SET enabled=1,next_run_at=?,run_at=?,runs_count=0 WHERE id=?", (jobs[0]['scheduled_for'], jobs[0]['scheduled_for'], sched['id']))
        q2._fire_due_schedules()
        jobs2=[j for j in q2.snapshot()['jobs'] if j['schedule_id']==sched['id']]
        self.assertEqual(len(jobs2),1)
        self.assertEqual(jobs2[0]['idempotency_key'], idem)
        q2.stop()

    def test_repeated_failed_scheduled_missions_trip_circuit_breaker(self):
        sched = self.q.add_schedule(
            'failing interval', 'verified_production',
            {'subject': 'Repeated', 'instructions': 'Test failure circuit.'},
            kind='interval', interval_minutes=1,
        )
        for i in range(3):
            job = self.q.enqueue('verified_production',
                                 {'subject': 'Repeated', 'instructions': 'Test failure circuit.'},
                                 schedule_id=sched['id'])
            with self.q._connect() as con:
                con.execute("UPDATE jobs SET state='FAILED',error='same repeated failure' WHERE id=?", (job['id'],))
        with self.q._connect() as con:
            con.execute('UPDATE schedules SET next_run_at=? WHERE id=?',
                        ((datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(), sched['id']))
        self.q._fire_due_schedules()
        self.assertFalse(self.q.get_schedule(sched['id'])['enabled'])
        with self.q._connect() as con:
            count = con.execute('SELECT COUNT(*) FROM jobs WHERE schedule_id=?', (sched['id'],)).fetchone()[0]
            events = con.execute("SELECT COUNT(*) FROM scheduler_events WHERE schedule_id=? AND kind='CIRCUIT_OPEN'", (sched['id'],)).fetchone()[0]
        self.assertEqual(count, 3)
        self.assertEqual(events, 1)

    def test_scheduled_fire_preserves_priority(self):
        sched=self.q.add_schedule(
            'priority interval','verified_production',
            {'subject':'Priority','instructions':'Keep scheduled priority.'},
            kind='interval', interval_minutes=1, priority=87, overlap_policy='QUEUE_ANYWAY'
        )
        self.assertEqual(sched['priority'],87)
        with self.q._connect() as con:
            con.execute('UPDATE schedules SET next_run_at=? WHERE id=?', ((datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat(), sched['id']))
        self.q._fire_due_schedules()
        jobs=[j for j in self.q.snapshot()['jobs'] if j['schedule_id']==sched['id']]
        self.assertEqual(len(jobs),1)
        self.assertEqual(jobs[0]['priority'],87)

    def test_overlap_policy_skips_new_fire_while_prior_job_open(self):
        sched=self.q.add_schedule('interval','verified_production', {'subject':'Recurring','instructions':'Recurring task.'}, kind='interval', interval_minutes=1)
        first=self.q.enqueue('verified_production', {'subject':'Recurring','instructions':'Recurring task.'}, schedule_id=sched['id'], scheduled_for=utcnow(), idempotency_key='manual-overlap')
        with self.q._connect() as con:
            con.execute('UPDATE schedules SET next_run_at=? WHERE id=?', ((datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat(), sched['id']))
        self.q._fire_due_schedules()
        jobs=[j for j in self.q.snapshot()['jobs'] if j['schedule_id']==sched['id']]
        self.assertEqual(len(jobs),1)
        events=self.q.snapshot()['events']
        self.assertTrue(any(e['kind']=='SKIPPED' for e in events))

    def test_starting_without_mission_recovers_to_queue(self):
        j=self.q.enqueue('verified_production', {'subject':'Recover','instructions':'Recover safely.'})
        with self.q._connect() as con:
            con.execute("UPDATE jobs SET state='STARTING', mission_id=NULL WHERE id=?", (j['id'],))
        q2=AutomationQueue(self.base/'automation.sqlite3', self.packs, self.engine, self.store)
        self.assertEqual(q2.get_job(j['id'])['state'],'QUEUED')
        q2.stop()

    def test_restart_resumes_safe_stage_boundary_auto_mission(self):
        j=self.q.enqueue('verified_production', {'subject':'Boundary','instructions':'Resume safely.'})
        self.q.tick()
        job=self.q.get_job(j['id']); mid=job['mission_id']
        m=next(x for x in self.store.state['missions'] if x['id']==mid)
        m.update(status='RUNNING', run_mode='auto', step_in_progress=False, active_agent=None, recovery_required=False)
        self.store.save()
        self.q.stop(); self.engine.resumed.clear()
        q2=AutomationQueue(self.base/'automation.sqlite3', self.packs, self.engine, self.store, max_concurrency=1, tick_seconds=.05)
        self.assertIn(mid, self.engine.resumed)
        q2.stop()

    def test_restart_does_not_resume_uncertain_active_stage(self):
        j=self.q.enqueue('verified_production', {'subject':'Active','instructions':'Do not duplicate active work.'})
        self.q.tick()
        job=self.q.get_job(j['id']); mid=job['mission_id']
        m=next(x for x in self.store.state['missions'] if x['id']==mid)
        m.update(status='RUNNING', run_mode='auto', step_in_progress=True, active_agent='oracle', recovery_required=False)
        self.store.save()
        self.q.stop(); self.engine.resumed.clear()
        q2=AutomationQueue(self.base/'automation.sqlite3', self.packs, self.engine, self.store, max_concurrency=1, tick_seconds=.05)
        self.assertNotIn(mid, self.engine.resumed)
        q2.stop()

    def test_transient_failed_mission_requeues_same_job_once(self):
        j=self.q.enqueue('verified_production', {'subject':'Retry','instructions':'Retry transient failure.'})
        self.q.tick()
        first=self.q.get_job(j['id'])
        first_mid=first['mission_id']
        m=next(x for x in self.store.state['missions'] if x['id']==first_mid)
        m['status']='FAILED'
        m['error']='oracle returned invalid action JSON: Unterminated string'
        self.store.save()

        self.q.tick()
        retried=self.q.get_job(j['id'])
        self.assertEqual(retried['state'],'RUNNING')
        self.assertEqual(retried['retry_count'],1)
        self.assertNotEqual(retried['mission_id'],first_mid)
        self.assertEqual(self.engine.created,2)

        m2=next(x for x in self.store.state['missions'] if x['id']==retried['mission_id'])
        m2['status']='FAILED'
        m2['error']='StarNet run ended interrupted: local harness reset'
        self.store.save()
        self.q.tick()
        final=self.q.get_job(j['id'])
        self.assertEqual(final['state'],'FAILED')
        self.assertEqual(final['retry_count'],1)
        self.assertEqual(self.engine.created,2)

    def test_non_transient_or_payment_related_failure_is_never_auto_retried(self):
        j=self.q.enqueue('verified_production', {'subject':'No Retry','instructions':'Do not replay unsafe failure.'})
        self.q.tick()
        job=self.q.get_job(j['id'])
        m=next(x for x in self.store.state['missions'] if x['id']==job['mission_id'])
        m['status']='FAILED'
        m['error']='external action payment status uncertain'
        self.store.save()
        self.q.tick()
        final=self.q.get_job(j['id'])
        self.assertEqual(final['state'],'FAILED')
        self.assertEqual(final['retry_count'],0)
        self.assertEqual(self.engine.created,1)

    def test_restart_recovers_recent_failed_transient_job_without_duplicate_job(self):
        j=self.q.enqueue('verified_production', {'subject':'Startup Retry','instructions':'Recover old red card.'})
        self.q.tick()
        job=self.q.get_job(j['id'])
        m=next(x for x in self.store.state['missions'] if x['id']==job['mission_id'])
        m['status']='FAILED'
        m['error']='StarNet run ended interrupted: Agent run ended without a successful terminal event'
        self.store.save()
        with self.q._connect() as con:
            con.execute("UPDATE jobs SET state='FAILED', error=?, finished_at=?, updated_at=? WHERE id=?",
                        (m['error'], utcnow(), utcnow(), j['id']))
        self.q.stop()
        q2=AutomationQueue(self.base/'automation.sqlite3', self.packs, self.engine, self.store, max_concurrency=1, tick_seconds=.05)
        recovered=q2.get_job(j['id'])
        self.assertEqual(recovered['state'],'QUEUED')
        self.assertEqual(recovered['retry_count'],1)
        self.assertIsNone(recovered['mission_id'])
        self.assertEqual(len([x for x in q2.snapshot()['jobs'] if x['id']==j['id']]),1)
        q2.stop()

    def test_failure_diagnostics_classify_common_worker_errors(self):
        self.assertTrue(self.q._retryable_transient_error("oracle may not write workspace path 'output/buyer_shortlist.json'"))
        self.assertEqual(self.q._failure_kind('oracle returned invalid action JSON: Unterminated string'), 'JSON_OUTPUT')
        self.assertEqual(self.q._failure_kind('StarNet run ended interrupted: reset'), 'PROVIDER_INTERRUPTED')
        self.assertEqual(self.q._failure_kind('oracle may not write workspace path output/foo.md'), 'ROLE_SCOPE')
        self.assertEqual(self.q._failure_kind('Ollama unavailable at http://127.0.0.1'), 'PROVIDER_CONNECTIVITY')
        self.assertTrue(self.q._retryable_transient_error('[WinError 10054] An existing connection was forcibly closed by the remote host'))
        self.assertEqual(self.q._failure_kind('[WinError 10054] An existing connection was forcibly closed by the remote host'), 'PROVIDER_CONNECTIVITY')
        self.assertEqual(self.q._failure_kind('live scout ORACLE did not produce host web evidence'), 'WEB_RESEARCH')
        self.assertEqual(self.q._failure_kind('HTTP 401 unauthorized'), 'AUTH')
        self.assertEqual(self.q._failure_kind('mission token budget exceeded'), 'BUDGET')
        self.assertEqual(self.q._failure_kind('payment status uncertain'), 'EXTERNAL_GATE')

    def test_job_snapshot_exposes_retry_recovery_state(self):
        j=self.q.enqueue('verified_production', {'subject':'Diagnostics','instructions':'Expose recovery state.'})
        with self.q._connect() as con:
            con.execute(
                "UPDATE jobs SET state='QUEUED',retry_count=1,error=? WHERE id=?",
                ('Transient retry 1/1 queued after: invalid action JSON',j['id']),
            )
        row=self.q.get_job(j['id'])
        self.assertEqual(row['retry_count'],1)
        self.assertEqual(row['failure_kind'],'JSON_OUTPUT')
        self.assertEqual(row['recovery_state'],'RETRY_QUEUED')

    def test_approved_passive_factory_queues_same_audience_content_followup_once(self):
        self.require_pack_enabled('passive_income_factory')
        self.require_pack_enabled('content_affiliate_pilot')
        self.require_pack_enabled('passive_distribution_prep')
        j=self.q.enqueue('passive_income_factory', {
            'goal':'build catalog',
            'audience_hint':'choose evidence-backed niche',
            'product_constraints':'digital reusable',
            'distribution_constraints':'no Etsy',
        })
        self.q.tick()
        job=self.q.get_job(j['id'])
        m=next(x for x in self.store.state['missions'] if x['id']==job['mission_id'])
        root=self.engine.workspace.root(m['id'])
        (root/'plans').mkdir(parents=True,exist_ok=True)
        (root/'output').mkdir(parents=True,exist_ok=True)
        (root/'plans'/'passive_catalog_strategy.md').write_text('Audience: solo consultants',encoding='utf-8')
        (root/'output'/'content_cluster.md').write_text('Brief 1: pricing calculator guide',encoding='utf-8')
        (root/'output'/'storefront_bundle.md').write_text('Product bundle copy',encoding='utf-8')
        (root/'output'/'fulfillment_plan.md').write_text('Local delivery and support plan',encoding='utf-8')
        (root/'output'/'product_1_sales_page.md').write_text('Product one',encoding='utf-8')
        (root/'output'/'product_2_sales_page.md').write_text('Product two',encoding='utf-8')
        m['status']='COMPLETE'
        m['approval']={'status':'APPROVED'}
        m['steps']=[{'agent_id':'shipper','status':'COMPLETE'}]
        self.store.save()

        self.q._reconcile_jobs()
        snap=self.q.snapshot()
        follow=[x for x in snap['jobs'] if x['idempotency_key']==f'passive-content-followup:{m["id"]}']
        self.assertEqual(len(follow),1)
        self.assertEqual(follow[0]['pack_id'],'content_affiliate_pilot')
        inputs=json.loads(follow[0]['inputs_json'])
        self.assertTrue(any(x['name']=='content_cluster.md' for x in inputs))

        distribution=[x for x in snap['jobs'] if x['idempotency_key']==f'passive-distribution-followup:{m["id"]}']
        self.assertEqual(len(distribution),1)
        self.assertEqual(distribution[0]['pack_id'],'passive_distribution_prep')
        self.assertGreater(distribution[0]['priority'],follow[0]['priority'])
        dist_inputs=json.loads(distribution[0]['inputs_json'])
        self.assertTrue(any(x['name']=='fulfillment_plan.md' for x in dist_inputs))

        self.q._queue_passive_distribution_followup(m['id'])
        self.q._queue_passive_content_followup(m['id'])
        snap2=self.q.snapshot()
        follow2=[x for x in snap2['jobs'] if x['idempotency_key']==f'passive-content-followup:{m["id"]}']
        self.assertEqual(len(follow2),1)

    def test_passive_distribution_completion_builds_and_recovers_publish_packet(self):
        self.require_pack_enabled('passive_income_factory')
        self.require_pack_enabled('passive_distribution_prep')
        factory_job=self.q.enqueue('passive_income_factory', {
            'goal':'build catalog',
            'audience_hint':'choose evidence-backed niche',
            'product_constraints':'digital reusable',
            'distribution_constraints':'Non-Price-Marketing, no Etsy',
        })
        self.q.tick()
        fjob=self.q.get_job(factory_job['id'])
        factory=next(x for x in self.store.state['missions'] if x['id']==fjob['mission_id'])
        froot=self.engine.workspace.root(factory['id'])
        (froot/'output').mkdir(parents=True,exist_ok=True)
        for name in ('PRODUCT_1_DOWNLOAD.zip','PRODUCT_2_DOWNLOAD.zip','LEAD_MAGNET_DOWNLOAD.zip'):
            (froot/'output'/name).write_bytes((name+' buyer payload').encode())
        factory['status']='COMPLETE'
        factory['approval']={'status':'APPROVED'}
        factory['host_quality']={'decision':'PASS'}
        factory['steps']=[{'agent_id':'shipper','status':'COMPLETE'}]
        self.store.save()

        dist=self.q.enqueue(
            'passive_distribution_prep',
            {
                'catalog_context':'approved catalog',
                'channel_constraints':'Non-Price-Marketing, no Etsy',
            },
            [],
            priority=90,
            idempotency_key=f'passive-distribution-followup:{factory["id"]}',
        )
        self.q.tick()
        djob=self.q.get_job(dist['id'])
        distribution=next(x for x in self.store.state['missions'] if x['id']==djob['mission_id'])
        droot=self.engine.workspace.root(distribution['id'])
        (droot/'plans').mkdir(parents=True,exist_ok=True)
        (droot/'output').mkdir(parents=True,exist_ok=True)
        (droot/'plans'/'distribution_strategy.md').write_text(
            'PRIMARY_PROVIDER: payhip\nPROVENANCE: test\n',
            encoding='utf-8',
        )
        outputs = [
            'distribution_channel_matrix.md','primary_storefront_launch.md',
            'product_1_listing.md','product_2_listing.md','bundle_listing.md',
            'lead_magnet_capture.md','payment_fulfillment_map.md','publish_checklist.md',
        ]
        for name in outputs:
            body='PROVENANCE: test\nstorefront material\n'
            if name=='primary_storefront_launch.md':
                body+='PRIMARY_PROVIDER: payhip\n'
            (droot/'output'/name).write_text(body,encoding='utf-8')
        distribution['status']='COMPLETE'
        distribution['approval']={'status':'APPROVED'}
        distribution['host_quality']={'decision':'PASS'}
        distribution['steps']=[{'agent_id':'shipper','status':'COMPLETE'}]
        self.store.save()

        self.q._reconcile_jobs()
        packet_path=droot/'meta'/'passive_publish_packet.json'
        self.assertTrue(packet_path.is_file())
        packet=json.loads(packet_path.read_text(encoding='utf-8'))
        self.assertEqual(packet['status'],'READY_FOR_OPERATOR_SETUP')
        self.assertEqual(packet['provider']['id'],'payhip')
        self.assertEqual(distribution['passive_publish_packet']['packet_hash'],packet['packet_hash'])
        self.assertEqual(self.q.get_job(dist['id'])['state'],'COMPLETE')

        packet_path.unlink()
        distribution.pop('passive_publish_packet',None)
        self.store.save()
        self.q.stop()
        q2=AutomationQueue(self.base/'automation.sqlite3', self.packs, self.engine, self.store, max_concurrency=1, tick_seconds=.05)
        self.assertTrue(packet_path.is_file())
        recovered=json.loads(packet_path.read_text(encoding='utf-8'))
        self.assertEqual(recovered['packet_hash'],packet['packet_hash'])
        q2.stop()

    def test_passive_followup_requires_approval_and_shipping(self):
        self.require_pack_enabled('passive_income_factory')
        j=self.q.enqueue('passive_income_factory', {
            'goal':'build catalog','audience_hint':'niche',
            'product_constraints':'digital','distribution_constraints':'no Etsy',
        })
        self.q.tick()
        job=self.q.get_job(j['id'])
        m=next(x for x in self.store.state['missions'] if x['id']==job['mission_id'])
        m['status']='COMPLETE'
        m['approval']={'status':'NOT_REQUESTED'}
        m['steps']=[]
        self.store.save()
        self.q._reconcile_jobs()
        snap=self.q.snapshot()
        self.assertFalse(any(x['idempotency_key']==f'passive-content-followup:{m["id"]}' for x in snap['jobs']))
        self.assertFalse(any(x['idempotency_key']==f'passive-distribution-followup:{m["id"]}' for x in snap['jobs']))

    def test_terminal_mission_reconciles_job(self):
        j=self.q.enqueue('verified_production', {'subject':'Terminal','instructions':'Finish.'})
        self.q.tick(); job=self.q.get_job(j['id']); m=next(x for x in self.store.state['missions'] if x['id']==job['mission_id'])
        m['status']='COMPLETE'; self.store.save(); self.q.tick()
        self.assertEqual(self.q.get_job(j['id'])['state'],'COMPLETE')


if __name__=='__main__': unittest.main()
