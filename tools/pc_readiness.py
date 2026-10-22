"""Read-only checks before a Windows ULTRON test. Starts no runtime or model.

Run ``py -3 tools\\pc_readiness.py`` for local Ollama prerequisites, or add
``--mode simulation`` when checking only the Python/simulation prerequisites.
The only HTTP requests are bounded GETs to two fixed loopback addresses.
"""
from __future__ import annotations

import argparse
import importlib
from importlib import metadata
import json
from pathlib import Path
import platform
import socket
import sys
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener


ROOT = Path(__file__).resolve().parents[1]
DEPENDENCIES = (
    ('pypdf', 'pypdf'), ('python-docx', 'docx'), ('openpyxl', 'openpyxl'),
    ('python-pptx', 'pptx'), ('Pillow', 'PIL'), ('reportlab', 'reportlab'),
    ('PyMuPDF', 'fitz'),
)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def _local_json(port: int, path: str):
    opener = build_opener(ProxyHandler({}), _NoRedirect())
    with opener.open(f'http://127.0.0.1:{port}{path}', timeout=3) as response:
        raw = response.read(1_000_001)
    if len(raw) > 1_000_000:
        raise ValueError('local_response_too_large')
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError('local_response_not_object')
    return value


def inspect(root: Path = ROOT, *, mode: str = 'ollama') -> dict:
    root = Path(root).resolve()
    checks = []
    notes = []

    def record(name, ok, detail, fix=''):
        checks.append({'name': name, 'ok': bool(ok), 'detail': detail, 'fix': fix if not ok else ''})

    record('python', sys.version_info >= (3, 10), platform.python_version(),
           'Use Python 3.10+; the cloud regression baseline uses Python 3.12.')
    for distribution, module in DEPENDENCIES:
        try:
            importlib.import_module(module)
            version = metadata.version(distribution)
        except Exception as exc:
            record(f'dependency:{distribution}', False, type(exc).__name__,
                   'Install requirements.txt using the same Python that runs the tests: '
                   'py -3 -m pip install -r requirements.txt')
        else:
            record(f'dependency:{distribution}', True, version)

    required = ('runtime.py', 'engine/runner.py', 'config/agents.json',
                'config/workflows/core_handoff.json', 'frontend/app.js')
    missing = [name for name in required if not (root / name).is_file()]
    record('source_files', not missing, {'missing': missing},
           'Use a complete current source copy in a separate test folder.')

    invalid_json = []
    for path in sorted((root / 'config').rglob('*.json')):
        try:
            json.loads(path.read_text(encoding='utf-8-sig'))
        except Exception as exc:
            invalid_json.append({'path': path.relative_to(root).as_posix(), 'error': type(exc).__name__})
    record('config_json', not invalid_json, {'invalid_files': invalid_json},
           'Repair the named config file before starting the runtime; preserve its previous copy.')

    legacy = [name for name in ('operator.py', 'src/operator.py') if (root / name).exists()]
    record('legacy_operator_shadow', not legacy, {'paths': legacy},
           'A legacy operator.py can shadow Python standard-library imports. '
           'Use a separate current source folder for testing.')
    marker = root / 'data/update_transaction.json'
    record('maintenance_transaction', not marker.exists(), {'marker_present': marker.exists()},
           'An interrupted update blocks startup. Use verified updater recovery; do not delete the marker.')

    if mode == 'ollama':
        try:
            tags = _local_json(11434, '/api/tags')
            models = [str(row.get('name', '')) for row in tags.get('models', []) if isinstance(row, dict)]
            record('ollama_qwen3_8b', 'qwen3:8b' in models, {'models': models},
                   'Run Ollama locally and install qwen3:8b before the live test. '
                   'The ULTRON live launcher does not install it.')
        except (OSError, HTTPError, URLError, ValueError) as exc:
            record('ollama_qwen3_8b', False, type(exc).__name__,
                   'Start Ollama and check http://127.0.0.1:11434/api/tags. '
                   'Install qwen3:8b if it is missing.')

    existing = {'listening': False}
    try:
        with socket.create_connection(('127.0.0.1', 8765), timeout=1):
            existing['listening'] = True
    except OSError:
        pass
    if existing['listening']:
        try:
            health = _local_json(8765, '/api/health')
            existing.update({key: health.get(key) for key in ('ok', 'mode', 'model')})
        except (OSError, HTTPError, URLError, ValueError) as exc:
            existing['health_error'] = type(exc).__name__
        notes.append('Port 8765 is occupied. Preserve its process and active work. '
                     'The disposable simulation smoke chooses a separate port.')

    for name in ('etsy_demand_monitor.json', 'service_demand_monitor.json'):
        try:
            monitor = json.loads((root / 'config' / name).read_text(encoding='utf-8-sig')).get('monitor', {})
            if monitor.get('enabled'):
                notes.append(f'{name} enables automatic demand work in a fresh runtime. '
                             'Use the disposable simulation smoke for the first test.')
        except (OSError, ValueError, AttributeError):
            pass
    notes.extend([
        'The runtime does not load .env automatically; use the documented launcher or explicit process environment variables.',
        'The live launcher fixes Ollama context to 8192 tokens. Keep the first real-model mission small.',
        'Passing these checks proves prerequisites only. Inference quality, native Windows launch and existing installation migration still need tests.',
    ])
    return {
        'ready': all(row['ok'] for row in checks), 'mode': mode,
        'root': str(root), 'python_executable': sys.executable, 'platform': platform.platform(),
        'checks': checks, 'existing_port_8765': existing, 'notes': notes,
        'runtime_started': False, 'inference_requested': False,
        'application_state_modified': False, 'live_model_quality_verified': False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode', choices=('simulation', 'ollama'), default='ollama')
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--json', action='store_true', help='Print the full structured report')
    args = parser.parse_args()
    result = inspect(args.root, mode=args.mode)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"ULTRON {args.mode} prerequisites: {'PASS' if result['ready'] else 'BLOCKED'}")
        print(f"Source: {result['root']}\nPython: {result['python_executable']}")
        for check in result['checks']:
            print(f"[{'OK' if check['ok'] else 'BLOCKED'}] {check['name']}: {check['detail']}")
            if check['fix']:
                print('  ' + check['fix'])
        for note in result['notes']:
            print('NOTE: ' + note)
    return 0 if result['ready'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
