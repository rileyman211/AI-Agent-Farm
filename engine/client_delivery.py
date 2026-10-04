"""Build a client-safe local delivery packet from approved, reviewed output files.

This module deliberately does not send email, upload files, or mark delivery complete.
It creates a checksum-bound ZIP after the existing mission approval and human review.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from .client_projects import ProjectError


class ClientDeliveryError(ValueError):
    pass


def _now():
    return datetime.now(timezone.utc).isoformat()


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def _client_facing(path: str) -> bool:
    low = path.lower()
    name = PurePosixPath(path).name.lower()
    internal_markers = ('asset_c.', 'personalized_pitch', '_internal', 'internal_', 'qa_report', 'review_notes')
    return path.startswith('output/') and not any(marker in low or marker in name for marker in internal_markers)


class ClientDeliveryPackets:
    def __init__(self, projects, delivery_dir):
        self.projects = projects
        self.delivery_dir = Path(delivery_dir)
        self.delivery_dir.mkdir(parents=True, exist_ok=True)
        with projects.queue._connect() as con:
            con.execute('''CREATE TABLE IF NOT EXISTS client_delivery_packets(
                order_id TEXT PRIMARY KEY,
                mission_id TEXT NOT NULL,
                output_hash TEXT NOT NULL,
                filename TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                created_at TEXT NOT NULL,
                note TEXT NOT NULL
            )''')

    def _review_for(self, order_id, mission_id, output_hash):
        events = self.projects.events(order_id)
        return next((e for e in reversed(events) if e['kind'] == 'HUMAN_REVIEW' and
                     e['data'].get('mission_id') == mission_id and e['data'].get('output_hash') == output_hash), None)

    def build(self, order_id, *, confirm='', note=''):
        if not isinstance(order_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', order_id):
            raise ClientDeliveryError('Invalid order ID')
        if confirm != 'BUILD CLIENT DELIVERY':
            raise ClientDeliveryError('Build requires confirm="BUILD CLIENT DELIVERY"')
        if not isinstance(note, str) or len(note) > 2000:
            raise ClientDeliveryError('Delivery note maximum 2000 characters')
        order = self.projects.order(order_id)
        job = self.projects.current_job(order_id)
        mission = self.projects.mission(job)
        if not mission or mission.get('status') != 'COMPLETE' or not mission.get('outbox_file'):
            raise ClientDeliveryError('Complete Commander-approved packaging before building client delivery')
        output_hash = self.projects.snapshot_hash(mission)
        if not self._review_for(order_id, mission['id'], output_hash):
            raise ClientDeliveryError('Current outputs need a completed human review checklist')
        if any(e['kind'] == 'DELIVERY_RECORDED' for e in self.projects.events(order_id)):
            raise ClientDeliveryError('Delivery is already recorded for this order')
        with self.projects.queue._connect() as con:
            existing = con.execute('SELECT * FROM client_delivery_packets WHERE order_id=?', (order_id,)).fetchone()
            if existing:
                existing = dict(existing)
                path = self.delivery_dir / existing['filename']
                if existing['mission_id'] != mission['id'] or existing['output_hash'] != output_hash:
                    raise ClientDeliveryError('Outputs changed since the existing delivery packet; rebuild is blocked until the old packet is cleared manually')
                if not path.is_file() or _sha(path) != existing['sha256']:
                    raise ClientDeliveryError('Existing delivery packet changed on disk')
                return existing
        root = self.projects.workspace.root(mission['id'])
        listed = self.projects.workspace.list_files(mission['id'])
        files = []
        for item in listed:
            rel = str(item.get('path') or '')
            if not _client_facing(rel):
                continue
            path = (root / rel).resolve()
            if not path.is_relative_to(root.resolve()) or not path.is_file():
                raise ClientDeliveryError('Unsafe or missing client output')
            if path.stat().st_size > 20 * 1024 * 1024:
                raise ClientDeliveryError('A client output exceeds the 20 MB delivery limit')
            files.append((rel, path))
        if not files:
            raise ClientDeliveryError('No client-facing output files are available')
        total = sum(p.stat().st_size for _, p in files)
        if total > 100 * 1024 * 1024:
            raise ClientDeliveryError('Client delivery exceeds the 100 MB package limit')
        manifest = {
            'order_id': order_id,
            'business': order['intake']['business'],
            'mission_id': mission['id'],
            'output_hash': output_hash,
            'created_at': _now(),
            'files': [{'path': rel[len('output/'):], 'sha256': _sha(path), 'size': path.stat().st_size} for rel, path in sorted(files)],
            'note': note.strip(),
            'delivery_recorded': False,
        }
        safe_order = re.sub(r'[^A-Za-z0-9_-]+', '_', order_id)
        filename = f'{safe_order}_{mission["id"][:12]}_CLIENT_DELIVERY.zip'
        target = self.delivery_dir / filename
        tmp = target.with_suffix('.tmp')
        with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as z:
            for rel, path in sorted(files):
                arc = rel[len('output/'):]
                z.write(path, arc)
            z.writestr('delivery_manifest.json', json.dumps(manifest, indent=2, sort_keys=True))
            z.writestr('README.txt', 'PRICE MARKETING CLIENT DELIVERY\n\nReview these files before sending. Building this ZIP does not email, upload, publish, or record delivery. Internal review/QA files are intentionally excluded.\n')
        tmp.replace(target)
        digest = _sha(target)
        record = dict(order_id=order_id, mission_id=mission['id'], output_hash=output_hash,
                      filename=filename, sha256=digest, created_at=manifest['created_at'], note=note.strip())
        with self.projects.queue._connect() as con:
            con.execute('INSERT INTO client_delivery_packets(order_id,mission_id,output_hash,filename,sha256,created_at,note) VALUES(:order_id,:mission_id,:output_hash,:filename,:sha256,:created_at,:note)', record)
        self.projects.record(order_id, 'CLIENT_DELIVERY_PACKET_BUILT', {'mission_id': mission['id'], 'output_hash': output_hash, 'filename': filename, 'sha256': digest})
        return record

    def snapshot(self):
        with self.projects.queue._connect() as con:
            rows = [dict(r) for r in con.execute('SELECT * FROM client_delivery_packets ORDER BY created_at DESC')]
        for row in rows:
            path = self.delivery_dir / row['filename']
            row['integrity_ok'] = path.is_file() and _sha(path) == row['sha256']
        return {'packets': rows, 'note': 'Local client-delivery ZIPs only; no external delivery is performed.'}