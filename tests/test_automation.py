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

ROOT = Path(__file__).resolve().parents[1]


def default_state():
    return {'version':'test','missions':[],'events':[],'agents':[],'metrics':{},'event_seq':0,'runtime':{}}


class FakeEngine:
    def __init__(self, store):
        self.store = store
        self.approvals = 0
        self.created = 0
    def create_mission(self, title, brief, workflow_id='core_handoff', run_mode='auto', inputs=None, trigger=None, token_budget=None, stage_token_limit=None, delivery_recipe_id=None, workflow_pack=None, queue_job_id=None):
        self.created += 1
        m = {'id': f'm{self.created}', 'title':title, 'brief':brief, 'workflow_id':workflow_id, 'run_mode':run_mode,
             'status':'RUNNING' if run_mode=='auto' else 'PAUSED', 'trigger':trigger or {}, 'error':None, 'workflow_pack':workflow_pack or {}, 'queue_job_id':queue_job_id}
        with self.store.lock:
            self.store.state['missions'].insert(0,m); self.store.save()
        return m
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

    def test_pack_compiles_and_hash_is_stable(self):
        a=self.packs.compile('verified_production', {'subject':'Alpha','instructions':'Build it.'})
        b=self.packs.compile('verified_production', {'subject':'Alpha','instructions':'Build it.'})
        self.assertEqual(a['pack_hash'], b['pack_hash'])
        self.assertEqual(a['workflow_id'], 'core_handoff')
        self.assertIn('Alpha', a['title'])
        with self.assertRaises(PackError): self.packs.compile('verified_production', {'subject':'x'})
        with self.assertRaises(PackError): self.packs.compile('verified_production', {'subject':'x','instructions':'y','evil':'z'})
        with self.assertRaises(PackError): self.packs.compile('automation_handoff_pack', {'subject':'x','instructions':'y'})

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

    def test_terminal_mission_reconciles_job(self):
        j=self.q.enqueue('verified_production', {'subject':'Terminal','instructions':'Finish.'})
        self.q.tick(); job=self.q.get_job(j['id']); m=next(x for x in self.store.state['missions'] if x['id']==job['mission_id'])
        m['status']='COMPLETE'; self.store.save(); self.q.tick()
        self.assertEqual(self.q.get_job(j['id'])['state'],'COMPLETE')


if __name__=='__main__': unittest.main()