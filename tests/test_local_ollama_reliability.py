import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from engine.providers import OllamaProvider
from engine.hosttools import _public_http_url, _clean_bing_url, HostToolError

ROOT = Path(__file__).resolve().parents[1]


class _Resp:
    def __init__(self, payload):
        self.payload = payload
        self.headers = {'Content-Type': 'application/json'}
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
    def read(self):
        return json.dumps(self.payload).encode('utf-8')
    def geturl(self):
        return 'http://127.0.0.1:11434/api/generate'


class LocalOllamaReliabilityTests(unittest.TestCase):
    def test_ollama_provider_requests_native_json_mode(self):
        seen = {}
        def fake_urlopen(req, timeout=0):
            seen['body'] = json.loads(req.data.decode('utf-8'))
            return _Resp({'response':'{"summary":"ok","writes":[]}', 'prompt_eval_count':3, 'eval_count':4})
        with patch.dict(os.environ, {'OLLAMA_MODEL':'qwen3:1.7b','OLLAMA_TEMPERATURE':'0.1','OLLAMA_NUM_CTX':'8192','OLLAMA_NUM_PREDICT':'4096'}, clear=False), \
             patch('engine.providers.urlopen', fake_urlopen):
            p = OllamaProvider()
            out = p.generate('return json')
        self.assertEqual(seen['body']['model'], 'qwen3:1.7b')
        self.assertEqual(seen['body']['format'], 'json')
        self.assertFalse(seen['body']['stream'])
        self.assertEqual(seen['body']['options']['num_predict'], 4096)
        self.assertEqual(out.text, '{"summary":"ok","writes":[]}')

    def test_ollama_provider_allows_swarm_per_call_model_routing(self):
        seen = {}
        def fake_urlopen(req, timeout=0):
            seen['body'] = json.loads(req.data.decode('utf-8'))
            return _Resp({'response':'{"summary":"ok","writes":[]}', 'prompt_eval_count':1, 'eval_count':1})
        with patch.dict(os.environ, {'OLLAMA_MODEL':'qwen3:8b'}, clear=False), patch('engine.providers.urlopen', fake_urlopen):
            p = OllamaProvider()
            out = p.generate('return json', context={'model':'qwen3:1.7b'})
        self.assertEqual(seen['body']['model'], 'qwen3:1.7b')
        self.assertEqual(out.metadata['model'], 'qwen3:1.7b')

    def test_runtime_exposes_bounded_ollama_research_to_both_scout_control_planes(self):
        runtime = (ROOT / 'runtime.py').read_text(encoding='utf-8')
        self.assertIn("LIVE_RESEARCH = (provider.name == 'starnet') or (provider.name == 'ollama' and LOCAL_WEB_RESEARCH)", runtime)
        self.assertIn("PriceMarketingRevenueOS", runtime)
        self.assertIn("live_research=LIVE_RESEARCH", runtime)
        self.assertIn(
            "BuyerScoutOS(DATA / 'buyer_scout.sqlite3', CONFIG / 'buyer_scout.json', automation, active_cash, RUNS, live_research=LIVE_RESEARCH)",
            runtime,
        )
        self.assertNotIn(
            "BuyerScoutOS(DATA / 'buyer_scout.sqlite3', CONFIG / 'buyer_scout.json', automation, active_cash, RUNS, live_research=(provider.name == 'starnet'))",
            runtime,
        )

    def test_bing_redirect_is_unwrapped_before_host_fetch(self):
        wrapped = 'https://www.bing.com/ck/a?!&&u=a1aHR0cHM6Ly9leGFtcGxlLmNvbS9idXllci1yZXNlYXJjaA&ntb=1'
        self.assertEqual(_clean_bing_url(wrapped), 'https://example.com/buyer-research')
        direct = 'https://example.com/direct'
        self.assertEqual(_clean_bing_url(direct), direct)

    def test_public_web_guard_rejects_localhost(self):
        with self.assertRaises(HostToolError):
            _public_http_url('http://localhost:8765/')
        with self.assertRaises(HostToolError):
            _public_http_url('file:///etc/passwd')


if __name__ == '__main__':
    unittest.main()