import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from engine.hosttools import HostToolBroker


class _Power:
    def effective(self, agent_id, mission_id):
        return {'tier': 'NORMAL', 'id': 'test-grant'}


class _Response:
    def __init__(self, body, *, url='https://example.com/', content_type='text/html'):
        self.body = body
        self.url = url
        self.headers = {'Content-Type': content_type}

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def read(self, limit=-1):
        return self.body[:limit] if limit and limit > 0 else self.body

    def geturl(self):
        return self.url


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


    def test_web_media_extracts_public_image_candidates(self):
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

            page = b'<html><body><img src="/media/hero.jpg" alt="Official hero"><img data-src="https://cdn.example.com/item.png" alt="Item"></body></html>'
            with patch('engine.hosttools.urlopen', return_value=_Response(page, url='https://example.com/menu')), \
                 patch('engine.hosttools._public_http_url', side_effect=lambda raw: str(raw)):
                result = broker.execute(
                    'oracle', 'mission-1',
                    {'tool': 'web.media', 'url': 'https://example.com/menu', 'limit': 5},
                )
            self.assertTrue(result['ok'])
            self.assertEqual(result['image_count'], 2)
            self.assertEqual(result['images'][0]['url'], 'https://example.com/media/hero.jpg')
            self.assertEqual(result['images'][0]['alt'], 'Official hero')

    def test_web_fetch_image_verifies_and_saves_to_mission_media(self):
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

            buf = BytesIO()
            Image.new('RGB', (240, 180), 'white').save(buf, format='PNG')
            with patch(
                'engine.hosttools.urlopen',
                return_value=_Response(buf.getvalue(), url='https://example.com/media/hero.png', content_type='image/png'),
            ), patch('engine.hosttools._public_http_url', side_effect=lambda raw: str(raw)):
                result = broker.execute(
                    'oracle', 'mission-1',
                    {'tool': 'web.fetch_image', 'url': 'https://example.com/media/hero.png', 'name': 'official_hero'},
                )
            self.assertTrue(result['ok'])
            self.assertEqual(result['format'], 'PNG')
            self.assertEqual(result['width'], 240)
            self.assertTrue((root / 'runs' / 'mission-1' / 'workspace' / 'media' / 'official_hero.png').is_file())


if __name__ == '__main__':
    unittest.main()
