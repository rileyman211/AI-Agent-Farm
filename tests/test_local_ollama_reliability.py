import json
import os
import unittest
from unittest.mock import patch

from engine.providers import OllamaProvider
from engine.hosttools import _public_http_url, HostToolError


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
        with patch.dict(os.environ, {'OLLAMA_MODEL':'qwen3:1.7b','OLLAMA_TEMPERATURE':'0.1','OLLAMA_NUM_CTX':'8192'}, clear=False), \
             patch('engine.providers.urlopen', fake_urlopen):
            p = OllamaProvider()
            out = p.generate('return json')
        self.assertEqual(seen['body']['model'], 'qwen3:1.7b')
        self.assertEqual(seen['body']['format'], 'json')
        self.assertFalse(seen['body']['stream'])
        self.assertEqual(out.text, '{"summary":"ok","writes":[]}')

    def test_public_web_guard_rejects_localhost(self):
        with self.assertRaises(HostToolError):
            _public_http_url('http://localhost:8765/')
        with self.assertRaises(HostToolError):
            _public_http_url('file:///etc/passwd')


if __name__ == '__main__':
    unittest.main()
