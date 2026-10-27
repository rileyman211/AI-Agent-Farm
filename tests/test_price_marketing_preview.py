"""Connected source-launch acceptance: real local HTTP, fictional input only."""
import contextlib
import http.client
import io
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid
from zoneinfo import ZoneInfoNotFoundError

from tools.price_marketing_preview import ConnectedPreview, ROOT, main
from engine.price_marketing_enquiries import EnquiryStore


def request(server, path, body=None, token=None):
    headers = {}
    if token:
        headers['X-Review-Token'] = token
    if body is not None:
        headers.update({'Content-Type': 'application/json', 'Origin': f'http://127.0.0.1:{server.server_port}'})
    client = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=4)
    try:
        client.request('POST' if body is not None else 'GET', path,
                       body=json.dumps(body) if body is not None else None, headers=headers)
        response = client.getresponse()
        return response.status, json.loads(response.read())
    finally:
        client.close()


class ConnectedSourcePreviewTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='price connected source ')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.db = self.root / 'test.sqlite3'
        self.value = dict(event_id=str(uuid.uuid4()), name='Alex Fictional',
            business='Fictional Connected Test', email='alex@example.com',
            interest='Website + AI workflow', website='https://example.com',
            challenge='Fictional acceptance: connect our website enquiry to an owner.', followup=True)

    def launch(self, *ports):
        app = ConnectedPreview(self.db, *(ports or (0, 0))).start()
        self.addCleanup(app.close)
        return app

    def test_two_loopback_listeners_share_durable_intake_and_private_review(self):
        app = self.launch()
        self.assertEqual(app.website.server_address[0], '127.0.0.1')
        self.assertEqual(app.review.server_address[0], '127.0.0.1')
        status, receipt = request(app.website, '/api/enquiries', self.value)
        self.assertEqual(status, 201)
        self.assertEqual(receipt['receipt'], 'PM-000001')
        status, duplicate = request(app.website, '/api/enquiries', self.value)
        self.assertEqual(status, 200)
        self.assertTrue(duplicate['duplicate'])
        self.assertEqual(request(app.review, '/api/enquiries')[0], 401)
        status, detail = request(app.review, '/api/enquiries/1', token=app.review.session_token)
        self.assertEqual(status, 200)
        self.assertEqual(detail['record']['enquiry']['business_name'], self.value['business'])
        self.assertEqual(detail['record']['model_status'], 'NOT_RUN')
        self.assertFalse(detail['record']['can_send'])

    def test_same_ports_restart_retains_owner_decision_and_rotates_session(self):
        app = self.launch()
        request(app.website, '/api/enquiries', self.value)
        status, _ = request(app.review, '/api/enquiries/1/review',
            dict(expected_version=1, disposition='READY_FOR_DISCOVERY', owner='Riley',
                 note='Fictional source-launch acceptance.'), app.review.session_token)
        self.assertEqual(status, 200)
        old_token = app.review.session_token
        ports = app.website.server_port, app.review.server_port
        app.close()
        restarted = self.launch(*ports)
        self.assertNotEqual(restarted.review.session_token, old_token)
        self.assertEqual(request(restarted.review, '/api/enquiries/1', token=old_token)[0], 401)
        status, detail = request(restarted.review, '/api/enquiries/1', token=restarted.review.session_token)
        self.assertEqual(status, 200)
        self.assertEqual(detail['record']['status'], 'READY_FOR_DISCOVERY')
        self.assertEqual(detail['record']['owner'], 'Riley')

    def test_review_port_collision_releases_website_and_preserves_existing_service(self):
        with socket.socket() as existing, socket.socket() as free:
            existing.bind(('127.0.0.1', 0))
            existing.listen(1)
            free.bind(('127.0.0.1', 0))
            website_port = free.getsockname()[1]
            free.close()
            app = ConnectedPreview(self.db, website_port, existing.getsockname()[1])
            with self.assertRaises(OSError):
                app.start()
            self.assertEqual(app.servers, [])
            with socket.socket() as reusable:
                reusable.bind(('127.0.0.1', website_port))
            self.assertGreater(existing.fileno(), 0)

    def test_bad_ports_are_rejected_before_creating_database(self):
        for ports in ((8877, 8877), (True, 0), (-1, 0), (0, 65536)):
            with self.assertRaises(ValueError):
                ConnectedPreview(self.db, *ports)
        self.assertFalse(self.db.exists())

    def test_public_asset_paths_and_database_aliases_are_rejected(self):
        for folder in (ROOT / 'business_setup/website', ROOT / 'frontend/price-marketing-review'):
            with self.assertRaises(ValueError):
                ConnectedPreview(folder / 'must-not-create.sqlite3', 0, 0)
            self.assertFalse((folder / 'must-not-create.sqlite3').exists())
        target = self.root / 'original.sqlite3'
        target.write_bytes(b'preserve')
        linked = self.root / 'linked.sqlite3'
        linked.symlink_to(target)
        with self.assertRaises(ValueError):
            ConnectedPreview(linked, 0, 0)
        os.link(target, self.db)
        with self.assertRaises(ValueError):
            ConnectedPreview(self.db, 0, 0)
        self.assertEqual(target.read_bytes(), b'preserve')

    def test_cli_smoke_checks_assets_and_auth_without_records_or_private_link(self):
        result = subprocess.run([sys.executable, str(ROOT / 'tools/price_marketing_preview.py'),
            '--db', str(self.db), '--website-port', '0', '--review-port', '0', '--smoke'],
            capture_output=True, text=True, timeout=15, cwd=ROOT)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report['ok'])
        self.assertEqual(len(report['checks']), 15)
        self.assertNotIn('session=', result.stdout)
        self.assertNotIn('token', result.stdout)
        self.assertEqual(EnquiryStore(self.db).queue(), [])

    def test_missing_timezone_fails_before_database_or_half_ready_server(self):
        output = io.StringIO()
        with patch('tools.price_marketing_preview.ZoneInfo', side_effect=ZoneInfoNotFoundError('zone')), contextlib.redirect_stderr(output):
            self.assertEqual(main(['--db', str(self.db), '--website-port', '0', '--review-port', '0', '--smoke']), 2)
        self.assertIn('connected desktop ZIP', output.getvalue())
        self.assertFalse(self.db.exists())

    def test_unrelated_installed_engine_is_never_initialized(self):
        external = self.root / 'unrelated-site'
        (external / 'engine').mkdir(parents=True)
        marker = self.root / 'unrelated-was-imported'
        (external / 'engine/__init__.py').write_text(
            'from pathlib import Path\nPath(' + repr(str(marker)) + ').write_text("bad import")\n'
            'raise RuntimeError("Unrelated installed engine must not execute")\n')
        command = ('import runpy,sys; sys.path.insert(0,sys.argv[1]); '
                   'sys.argv=[sys.argv[2],"--db",sys.argv[3],"--website-port","0",'
                   '"--review-port","0","--smoke"]; runpy.run_path(sys.argv[0],run_name="__main__")')
        result = subprocess.run([sys.executable, '-I', '-c', command, str(external),
            str(ROOT / 'tools/price_marketing_preview.py'), str(self.db)],
            capture_output=True, text=True, timeout=15, cwd=self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)['ok'])
        self.assertFalse(marker.exists())

    @unittest.skipIf(os.name == 'nt', 'POSIX SIGTERM lifecycle; native Windows acceptance remains separate.')
    def test_termination_closes_both_listeners_and_preserves_database(self):
        process = subprocess.Popen([sys.executable, str(ROOT / 'tools/price_marketing_preview.py'),
            '--db', str(self.db), '--website-port', '0', '--review-port', '0', '--no-browser'],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT)
        def cleanup():
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)
            process.stdout.close()
            process.stderr.close()
        self.addCleanup(cleanup)
        self.assertIn('connected source test servers', process.stdout.readline())
        website_line = process.stdout.readline()
        owner_line = process.stdout.readline()
        from urllib.parse import urlsplit
        ports = [urlsplit(line.split(': ', 1)[1].strip()).port for line in (website_line, owner_line)]
        # SIGTERM is handled only after both listeners have started.
        process.send_signal(signal.SIGTERM)
        _stdout, stderr = process.communicate(timeout=8)
        self.assertEqual(process.returncode, 0, stderr)
        for port in ports:
            with socket.socket() as free:
                free.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                free.bind(('127.0.0.1', port))
        self.assertTrue(self.db.is_file())


if __name__ == '__main__':
    unittest.main()
