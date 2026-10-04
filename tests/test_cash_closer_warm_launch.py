import tempfile
import unittest
from pathlib import Path

from engine.cash_closer import CashCloserDesk


class FakeActiveCash:
    def __init__(self):
        self.row={
            'id':7,
            'name':'Warm Lead',
            'status':'PREPARING_LOCAL',
            'offer_id':'same_day_promo_pack',
            'offer_label':'Same-Day Promo Pack',
        }
        self.updates=[]

    def get(self, opportunity_id):
        if int(opportunity_id) != 7:
            raise KeyError(opportunity_id)
        return dict(self.row)

    def update_status(self, data):
        self.updates.append(dict(data))
        self.row['status']=data['status']
        return dict(self.row)


class FakeScout:
    def snapshot(self):
        return {'qualified':[]}


class FakeAutomation:
    def snapshot(self, job_limit=300):
        return {
            'jobs':[
                {
                    'id':'job-1',
                    'state':'COMPLETE',
                    'mission_id':'mission-1',
                    'idempotency_key':'warm-launch:7',
                }
            ]
        }


class CashCloserWarmLaunchTests(unittest.TestCase):
    def test_warm_launch_job_enters_human_review_gate(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            runs=root/'runs'
            out=runs/'mission-1'/'workspace'/'output'
            qa=runs/'mission-1'/'workspace'/'qa'
            out.mkdir(parents=True)
            qa.mkdir(parents=True)
            (out/'outreach_draft.md').write_text(
                'Subject: Quick idea for Warm Lead\n\nBody: Here is a buyer-specific draft.',
                encoding='utf-8',
            )
            (qa/'active_cash_report.md').write_text('PASS',encoding='utf-8')
            active=FakeActiveCash()
            desk=CashCloserDesk(root/'closer.sqlite3',active,FakeScout(),FakeAutomation(),runs)
            snap=desk.snapshot()
            self.assertEqual(snap['summary']['ready_for_review'],1)
            self.assertEqual(snap['cases'][0]['opportunity_id'],7)
            self.assertEqual(snap['cases'][0]['source_job_id'],'job-1')
            self.assertEqual(active.row['status'],'DRAFT_READY')
            self.assertEqual(active.updates[-1]['status'],'DRAFT_READY')
            self.assertIn('No message has been sent',active.updates[-1]['note'])

            again=desk.snapshot()
            self.assertEqual(again['summary']['cases'],1)


if __name__=='__main__':
    unittest.main()
