import json
import tempfile
import unittest
from pathlib import Path

from engine.artifacts import ArtifactStore
from engine.evidence import EvidenceLedger
from engine.memory import MemoryStore
from engine.permissions import CapabilityRegistry
from engine.providers import BaseProvider, ProviderResult
from engine.runner import WorkflowEngine
from engine.state import StateStore, utcnow
from engine.workflows import WorkflowRegistry
from engine.workspace import WorkspaceManager

ROOT = Path(__file__).resolve().parents[1]

def default_state():
    return {
        'version':'test','booted_at':utcnow(),'event_seq':0,'missions':[],'events':[],'agents':[],'runtime':{},
        'metrics':{
            'runs':0,'completed':0,'failed':0,'cancelled':0,'revisions':0,'spend':0.0,
            'input_tokens':0,'output_tokens':0,'tool_writes':0,'triggered':0,'ingested_files':0,'extracted_chars':0,
            'provider_events':0,'provider_tool_events':0,'quality_downgrades':0,'budget_failures':0,'recovered_missions':0,
            'approval_requests':0,'approvals':0,'approval_rejections':0,'approval_stale':0,'memories_committed':0,
            'memory_candidates':0,'evidence_sources':0,'tool_backed_sources':0,'power_grants':0,'power_revokes':0,
            'host_tool_requests':0,'host_tool_execs':0,'host_tool_denials':0,'external_action_plans':0,'raw_external_action_blocks':0,
        },
    }

class IntermediateQaReviseProvider(BaseProvider):
    name='starnet'
    model='TEST'
    def generate(self,prompt: str,*,context=None)->ProviderResult:
        stage=(context or {}).get('stage_id')
        if stage=='research':
            payload={'summary':'weak research draft','writes':[{'path':'intelligence/passive_niche_research.md','content':'# Weak research\nOne unsupported niche only.'}]}
        elif stage=='research_qa':
            payload={
                'decision':'REVISE',
                'reasons':['multiple niches and direct commercial evidence are missing'],
                'instructions':'redo research with direct sources and comparative niche analysis',
                'inspected_paths':['intelligence/passive_niche_research.md'],
                'writes':[{'path':'qa/passive_research_report.md','content':'REVISE: commercial evidence is insufficient.'}],
            }
        else:
            raise AssertionError(f'unexpected stage {stage}')
        return ProviderResult(text=json.dumps(payload),input_tokens=5,output_tokens=5,metadata={'provider':self.name,'model':self.model})

class WrongPhaseQaProvider(BaseProvider):
    name='starnet'
    model='TEST'
    def generate(self,prompt: str,*,context=None)->ProviderResult:
        stage=(context or {}).get('stage_id')
        if stage=='research':
            chunks=[]
            for i in range(1,5):
                chunks.append(
                    f"## Niche {i}\n"
                    f"Buyer/problem: narrow B2B pain {i}\n"
                    f"Direct source URL: https://example.com/source-{i}\n"
                    "Checked: 2026-10-06\n"
                    "Commercial signal: paid alternative is visible.\n"
                    "Recurring pain: repeated operational need.\n"
                    "Distribution access: public buyer community.\n"
                    "Maintenance burden: low.\n"
                    "UNKNOWN: conversion rate.\n"
                )
            chunks.append("## Chosen Niche\nNiche 2 has the clearest commercial signal.\n")
            payload={'summary':'valid phase research','writes':[{'path':'intelligence/passive_niche_research.md','content':'\n'.join(chunks)}]}
        elif stage=='research_qa':
            payload={
                'decision':'REVISE',
                'reasons':['Missing functional Excel files and Stripe landing page implementation'],
                'instructions':'build Excel and Stripe now',
                'inspected_paths':['intelligence/passive_niche_research.md'],
                'writes':[{'path':'qa/passive_research_report.md','content':'wrong-phase revise'}],
            }
        else:
            raise AssertionError(f'unexpected stage {stage}')
        return ProviderResult(text=json.dumps(payload),input_tokens=5,output_tokens=5,metadata={'provider':self.name,'model':self.model})


class IntermediateQaRoutingTests(unittest.TestCase):
    def test_research_qa_revise_routes_back_to_research(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            store=StateStore(base/'data'/'state.json',default_state)
            permissions=CapabilityRegistry(ROOT/'config'/'agents.json')
            workflows=WorkflowRegistry(ROOT/'config'/'workflows')
            artifacts=ArtifactStore(base/'runs',base/'outbox')
            workspace=WorkspaceManager(base/'runs',permissions)
            memory=MemoryStore(base/'data'/'memory.sqlite3')
            evidence=EvidenceLedger(workspace)
            engine=WorkflowEngine(store,workflows,permissions,artifacts,workspace,IntermediateQaReviseProvider(),'starnet',memory=memory,evidence=evidence)
            mission=engine.create_mission('qa routing test','Build a source-backed passive catalog.','passive_income_factory','manual',workflow_pack={'pack_id':'passive_income_factory','params':{'goal':'build catalog','audience_hint':'narrow B2B buyer','product_constraints':'digital reusable','distribution_constraints':'owned direct Stripe'}})
            engine.step(mission['id'])
            current=next(m for m in store.state['missions'] if m['id']==mission['id'])
            self.assertEqual(current['next_stage_id'],'research_qa')
            engine.step(mission['id'])
            current=next(m for m in store.state['missions'] if m['id']==mission['id'])
            self.assertEqual(current['revision_count'],1)
            self.assertEqual(current['stage_revision_counts'].get('research_qa'),1)
            self.assertEqual(current['next_stage_id'],'research')
            self.assertEqual(current['steps'][-1]['qa']['decision'],'REVISE')
            self.assertFalse(any(s['stage_id']=='strategy' for s in current['steps']))

    def test_host_phase_gate_overrides_wrong_phase_watchdog_revise(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            store=StateStore(base/'data'/'state.json',default_state)
            permissions=CapabilityRegistry(ROOT/'config'/'agents.json')
            workflows=WorkflowRegistry(ROOT/'config'/'workflows')
            artifacts=ArtifactStore(base/'runs',base/'outbox')
            workspace=WorkspaceManager(base/'runs',permissions)
            memory=MemoryStore(base/'data'/'memory.sqlite3')
            evidence=EvidenceLedger(workspace)
            engine=WorkflowEngine(store,workflows,permissions,artifacts,workspace,WrongPhaseQaProvider(),'starnet',memory=memory,evidence=evidence)
            mission=engine.create_mission(
                'phase gate test','Build a source-backed passive catalog.','passive_income_factory','manual',
                workflow_pack={'pack_id':'passive_income_factory'}
            )
            engine.step(mission['id'])
            engine.step(mission['id'])
            current=next(m for m in store.state['missions'] if m['id']==mission['id'])
            qa=current['steps'][-1]['qa']
            self.assertEqual(qa['semantic_decision'],'REVISE')
            self.assertEqual(qa['decision'],'PASS')
            self.assertTrue(qa['host_gate']['phase_host_gate'])
            self.assertEqual(current['next_stage_id'],'strategy')
            self.assertEqual(current['revision_count'],0)

if __name__=='__main__':
    unittest.main()