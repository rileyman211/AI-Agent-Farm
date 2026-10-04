"""Local-only UTM link registry; no redirects, requests, or click counting."""
import csv
import hashlib
import io
import ipaddress
import json
import re
import sqlite3
from .sqlite_utils import connect
import threading
from contextlib import closing
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


class CampaignLinks:
    def __init__(self, path, desk):
        self.path = path
        self.desk = desk
        self.lock = threading.RLock()
        with closing(self.db()) as c, c:
            c.execute('CREATE TABLE IF NOT EXISTS campaign_links(id TEXT PRIMARY KEY, data TEXT NOT NULL)')
            c.execute('CREATE TABLE IF NOT EXISTS campaign_link_audit(id INTEGER PRIMARY KEY, link_id TEXT, action TEXT, timestamp TEXT, reason TEXT)')

    def db(self):
        return connect(self.path)

    def snapshot(self):
        with self.lock, closing(self.db()) as c:
            return {'campaign_links': [json.loads(r[0]) for r in c.execute('SELECT data FROM campaign_links ORDER BY id')],
                    'campaign_link_audit': [dict(link_id=r[0], action=r[1], timestamp=r[2], reason=r[3]) for r in c.execute('SELECT link_id,action,timestamp,reason FROM campaign_link_audit ORDER BY id DESC LIMIT 100')]}

    def create(self, data):
        mid = str(data.get('mission_id') or '')
        bundle = next((b for b in self.desk.snapshot()['bundles'] if b['mission_id'] == mid), None)
        if not bundle or not bundle['publishable']:
            raise ValueError('Prepare a nonsimulation approved bundle first')
        self.desk.download(mid)
        piece = data.get('piece')
        if piece not in ('article', 'social_post_1', 'social_post_2'):
            raise ValueError('Select article or a social post')
        labels = {}
        for field in ('source', 'medium', 'campaign'):
            value = data.get(field)
            if not isinstance(value, str) or not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,79}', value):
                raise ValueError('Use 1–80 lowercase letters, numbers, hyphens or underscores for ' + field)
            labels['utm_' + field] = value
        # Stable per-piece label keeps the two posts distinct without personal data.
        labels['utm_content'] = mid + '-' + piece
        destination = data.get('destination')
        if not isinstance(destination, str) or len(destination) > 2000 or any(ch.isspace() or ord(ch) < 32 for ch in destination):
            raise ValueError('Use an HTTPS destination without whitespace')
        try:
            u = urlsplit(destination)
            host = u.hostname or ''
            port = u.port
        except ValueError:
            raise ValueError('Invalid destination URL')
        if u.scheme != 'https' or not host or u.username or u.password or port not in (None, 443):
            raise ValueError('Use an HTTPS destination without credentials or a custom port')
        if host.lower().rstrip('.').endswith(('.localhost', '.local', '.internal')) or host.lower().rstrip('.') == 'localhost':
            raise ValueError('Use a public destination, not a local host')
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            parts = host.rstrip('.').split('.')
            if len(parts) < 2 or all(p.isdigit() for p in parts) or any(not re.fullmatch(r'[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?', p) for p in parts):
                raise ValueError('Use a public DNS name or global IP address')
        else:
            if not address.is_global:
                raise ValueError('Private or local IP destinations are not allowed')
        query = parse_qsl(u.query, keep_blank_values=True, max_num_fields=100)
        if any(k.lower().startswith('utm_') for k, v in query):
            raise ValueError('Destination already has UTM labels; use its clean URL')
        if data.get('confirmed_destination') is not True:
            raise ValueError('Confirm you reviewed this destination and its query for private data')
        url = urlunsplit((u.scheme, u.netloc, u.path, urlencode(query + list(labels.items())), u.fragment))
        identity = json.dumps([mid, piece, destination, labels], sort_keys=True)
        lid = hashlib.sha256(identity.encode()).hexdigest()[:24]
        result = dict(id=lid, mission_id=mid, piece=piece, destination=destination, url=url,
                      **labels, state='ACTIVE', revision=1, created_at=datetime.now(timezone.utc).isoformat(), verified=False)
        with self.lock, closing(self.db()) as c, c:
            c.execute('BEGIN IMMEDIATE')
            existing = c.execute('SELECT data FROM campaign_links WHERE id=?', (lid,)).fetchone()
            if existing:
                return json.loads(existing[0])
            c.execute('INSERT INTO campaign_links VALUES(?,?)', (lid, json.dumps(result)))
            c.execute('INSERT INTO campaign_link_audit(link_id,action,timestamp,reason) VALUES(?,?,?,?)', (lid, 'CREATE', result['created_at'], 'Reviewed destination; local link creation'))
        return result

    def retire(self, data):
        reason = data.get('reason')
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
            raise ValueError('Supply a retirement reason')
        with self.lock, closing(self.db()) as c, c:
            c.execute('BEGIN IMMEDIATE')
            row = c.execute('SELECT data FROM campaign_links WHERE id=?', (str(data.get('id') or ''),)).fetchone()
            if not row:
                raise ValueError('Unknown campaign link')
            result = json.loads(row[0]); expected = data.get('expected_revision')
            if type(expected) is not int or expected != result['revision']:
                raise ValueError('Stale revision; reload links')
            if result['state'] != 'ACTIVE':
                raise ValueError('Link is already retired')
            result.update(state='RETIRED', revision=result['revision'] + 1)
            c.execute('UPDATE campaign_links SET data=? WHERE id=?', (json.dumps(result), result['id']))
            c.execute('INSERT INTO campaign_link_audit(link_id,action,timestamp,reason) VALUES(?,?,?,?)', (result['id'], 'RETIRE', datetime.now(timezone.utc).isoformat(), reason.strip()))
        return result

    def export_csv(self):
        fields = ['id', 'mission_id', 'piece', 'destination', 'url', 'utm_source', 'utm_medium', 'utm_campaign', 'utm_content', 'state', 'revision', 'verified']
        out = io.StringIO(newline=''); writer = csv.DictWriter(out, fieldnames=fields); writer.writeheader()
        for row in self.snapshot()['campaign_links']:
            safe = {}
            for field in fields:
                value = row[field]
                if isinstance(value, str) and (value.lstrip().startswith(('=', '+', '-', '@')) or value.startswith(('\t', '\r', '\n'))):
                    value = "'" + value
                safe[field] = value
            writer.writerow(safe)
        return out.getvalue()