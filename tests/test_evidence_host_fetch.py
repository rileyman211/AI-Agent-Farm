import unittest

from engine.evidence import EvidenceLedger


class FakeWorkspace:
    def __init__(self):
        self.writes = []
    def runtime_write_json(self, mission_id, path, payload):
        self.writes.append((mission_id, path, payload))
        return path


class EvidenceHostFetchTests(unittest.TestCase):
    def test_successful_host_fetch_is_indexed_without_model_research_sources(self):
        workspace = FakeWorkspace()
        ledger = EvidenceLedger(workspace)
        mission = {'id': 'm1', 'input_files': [], 'ingestion': []}
        mission['evidence_ledger'] = ledger.initialize(mission)
        step = {
            'provider': 'ollama',
            'provider_metadata': {'run_id': 'run1'},
            'provider_events': [],
            'host_tool_results': [{
                'tool': 'web.fetch', 'ok': True,
                'url': 'https://example.com/source',
                'title': 'Opened Source',
                'content': 'Direct public source text supporting later research.',
            }],
        }
        result = ledger.capture_research(mission, {}, step)
        web = [x for x in result['sources'] if x.get('type') == 'web_research']
        self.assertEqual(len(web), 1)
        self.assertEqual(web[0]['url'], 'https://example.com/source')
        self.assertEqual(web[0]['verification'], 'ultron_host_web_tool_backed_observation')
        self.assertEqual(web[0]['host_web_tools'], ['web.fetch'])
        self.assertIn('Direct public source text', web[0]['excerpt'])

    def test_declared_source_and_host_fetch_same_url_do_not_duplicate_url(self):
        workspace = FakeWorkspace()
        ledger = EvidenceLedger(workspace)
        mission = {'id': 'm2', 'input_files': [], 'ingestion': []}
        mission['evidence_ledger'] = ledger.initialize(mission)
        payload = {'research_sources': [{
            'url': 'https://example.com/source',
            'title': 'Declared',
            'claim': 'Supported claim',
            'evidence': 'Short excerpt',
            'tool': 'web.fetch',
        }]}
        step = {
            'provider': 'ollama',
            'provider_metadata': {},
            'provider_events': [],
            'host_tool_results': [{
                'tool': 'web.fetch', 'ok': True,
                'url': 'https://example.com/source',
                'content': 'Opened source body',
            }],
        }
        result = ledger.capture_research(mission, payload, step)
        matching = [x for x in result['sources'] if x.get('url') == 'https://example.com/source']
        self.assertEqual(len(matching), 1)
        self.assertEqual(matching[0]['verification'], 'ultron_host_web_tool_backed_attestation')


if __name__ == '__main__':
    unittest.main()
