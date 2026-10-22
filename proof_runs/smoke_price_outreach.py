"""Read-only HTTP checks in an isolated copy; simulation only, no sending."""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import Request, urlopen
from urllib.error import HTTPError

def main():
    source = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix='price_outreach_smoke_') as temporary:
        root = Path(temporary) / 'src'
        shutil.copytree(source, root, ignore=shutil.ignore_patterns('data', 'runs', 'outbox', 'backups', '.env', '.git', '.venv', '__pycache__'))
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        env = dict(os.environ, ULTRON_MODE='simulation', ULTRON_PORT=str(port), ULTRON_API_TOKEN='outreach-local-test-token-only')
        with (Path(temporary) / 'server.log').open('w+') as log:
            process = subprocess.Popen([sys.executable, '-u', 'runtime.py'], cwd=root, env=env, stdout=log, stderr=log)
            def call(path, expected, data=None, authenticated=True):
                headers = {'X-ULTRON-Token': env['ULTRON_API_TOKEN']} if authenticated else {}
                if data is not None: headers['Content-Type'] = 'application/json'
                req = Request(f'http://127.0.0.1:{port}{path}', headers=headers, data=json.dumps(data).encode() if data is not None else None)
                try:
                    with urlopen(req, timeout=3) as response: status, body = response.status, response.read()
                except HTTPError as error: status, body = error.code, error.read()
                assert status == expected, (path, status, body)
                return body
            try:
                for _ in range(100):
                    if process.poll() is not None:
                        log.seek(0); raise RuntimeError(log.read())
                    try: call('/api/health', 200); break
                    except OSError: time.sleep(0.1)
                else: raise RuntimeError('Server did not start')
                assert b'price-outreach.js' in call('/price-outreach.html', 200)
                assert b'function' in call('/price-outreach.js', 200)
                call('/api/price-outreach', 403, authenticated=False)
                result = json.loads(call('/api/price-outreach', 200))
                assert result['items'] == [] and 'do not send' in result['truth']
                call('/api/price-outreach/prepare', 403, {}, authenticated=False)
                call('/api/price-outreach/prepare', 400, {})
                call('/api/price-outreach/approve', 400, {})
                call('/api/price-outreach/export?id=1', 400)
                print('PASS: 8 served HTTP checks; simulation; no email or external draft created.')
            finally:
                process.terminate()
                try: process.wait(timeout=5)
                except subprocess.TimeoutExpired: process.kill(); process.wait()

if __name__ == '__main__': main()
