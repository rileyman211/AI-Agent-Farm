import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from engine.hosttools import HostToolBroker


class _Power:
    def effective(self, agent_id, mission_id):
        return {'tier': 'NORMAL', 'id': 'test-grant'}


class _Response:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def read(self, limit=-1):
        return self.body


class HostToolWebSearchTests(unittest.TestCase):
    def test_web_search_falls_back_when_duckduckgo_parses_no_results(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            broker = HostToolBroker.__new__(HostToolBroker)
            broker.project_root = root
            broker.runs_root = root / 'runs'
            broker.power = _Power()
            broker.max_read = 20000
            broker.max_output = 20000
            broker.max_web_bytes = 750000
            broker.timeout = 20
            broker.web_timeout = 12
            broker.web_enabled = True

            ddg = b'<html><body>No parseable results</body></html>'
            bing = (
                b'<html><body><li class="b_algo"><h2>'
                b'<a href="https://example.com/job">B2B Prospect Research Job</a>'
                b'</h2></li></body></html>'
            )
            with patch('engine.hosttools.urlopen', side_effect=[_Response(ddg), _Response(bing)]), \
                 patch('engine.hosttools._public_http_url', side_effect=lambda raw: str(raw)):
                result = broker.execute(
                    'oracle', 'mission-1',
                    {'tool': 'web.search', 'query': 'freelance prospect research', 'limit': 5},
                )

            self.assertTrue(result['ok'])
            self.assertEqual(result['source'], 'bing-html')
            self.assertEqual(result['results'][0]['url'], 'https://example.com/job')
            self.assertIn('Prospect Research', result['results'][0]['title'])


if __name__ == '__main__':
    unittest.main()
