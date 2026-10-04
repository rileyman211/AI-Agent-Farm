"""Local observed-inquiry ledger; attribution is reported, never verified."""
import csv
import io
import json
import re
from contextlib import closing
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlsplit


class InquiryLedger:
    def __init__(self, links):
        self.links = links
        with closing(links.db()) as c, c:
            c.execute('CREATE TABLE IF NOT EXISTS content_inquiries(ref TEXT PRIMARY KEY, data TEXT NOT NULL)')
            c.execute('CREATE TABLE IF NOT EXISTS inquiry_audit(id INTEGER PRIMARY KEY, ref TEXT, data TEXT NOT NULL)')

    def snapshot(self):
        with self.links.lock, closing(self.links.db()) as c:
            return {'inquiries': [json.loads(r[0]) for r in c.execute('SELECT data FROM content_inquiries ORDER BY ref')],
                    'inquiry_audit': [json.loads(r[0]) for r in c.execute('SELECT data FROM inquiry_audit ORDER BY id DESC LIMIT 100')]}

    def record(self, data):
        ref = data.get('ref')
        if not isinstance(ref, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,80}', ref):
            raise ValueError('Use a nonpersonal inquiry reference (letters, numbers, hyphens, underscores)')
        if data.get('confirmed_observed') is not True:
            raise ValueError('Confirm an actual observed inquiry')
        evidence = data.get('evidence')
        if not isinstance(evidence, str) or not evidence.strip() or len(evidence) > 2000:
            raise ValueError('Describe the measurement source without customer details')
        try:
            at = datetime.fromisoformat(str(data.get('observed_at', '')).replace('Z', '+00:00'))
            if at.tzinfo is None or at.utcoffset() is None:
                raise ValueError()
            at = at.astimezone(timezone.utc)
            if at > datetime.now(timezone.utc):
                raise ValueError()
        except (ValueError, TypeError):
            raise ValueError('Use an observed date with timezone, not a future date')
        captured = data.get('captured_labels', '')
        if not isinstance(captured, str) or len(captured) > 4000:
            raise ValueError('Paste captured UTM query labels')
        try:
            query = urlsplit(captured).query if '://' in captured else captured.lstrip('?')
            pairs = parse_qsl(query, keep_blank_values=True, max_num_fields=100)
        except ValueError:
            raise ValueError('Invalid captured labels')
        fields = ('utm_source', 'utm_medium', 'utm_campaign', 'utm_content')
        labels = {}
        for key, value in pairs:
            if key in fields:
                if key in labels:
                    raise ValueError('Duplicate UTM label')
                if not re.fullmatch(r'[a-zA-Z0-9_-]{1,160}', value):
                    raise ValueError('Invalid captured UTM label')
                labels[key] = value
        # Do not retain the pasted URL or unrelated query parameters.
        with self.links.lock, closing(self.links.db()) as c, c:
            c.execute('BEGIN IMMEDIATE')
            matches = [json.loads(r[0]) for r in c.execute('SELECT data FROM campaign_links')]
            matches = [r for r in matches if len(labels) == 4 and all(r[k] == labels[k] for k in fields)]
            if len(matches) > 1:
                raise ValueError('Ambiguous labels; attribution cannot be assigned')
            match = matches[0] if matches else None
            result = dict(ref=ref, observed_at=at.isoformat(), evidence=evidence.strip(), labels=labels,
                          link_id=match['id'] if match else None,
                          attribution='REPORTED_LABEL_MATCH' if match else 'UNATTRIBUTED',
                          link_state=match['state'] if match else None, verified=False, revision=1)
            old = c.execute('SELECT data FROM content_inquiries WHERE ref=?', (ref,)).fetchone()
            reason = data.get('correction_reason')
            if old:
                previous = json.loads(old[0])
                if type(data.get('expected_revision')) is not int or data['expected_revision'] != previous['revision']:
                    raise ValueError('Duplicate reference or stale revision; use correction with current revision')
                if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
                    raise ValueError('Supply a correction reason')
                result['revision'] = previous['revision'] + 1
            elif data.get('expected_revision') is not None or reason:
                raise ValueError('Cannot correct an unknown inquiry')
            audit = dict(ref=ref, timestamp=datetime.now(timezone.utc).isoformat(),
                         action='CORRECT' if old else 'CREATE', reason=reason or 'Observed inquiry',
                         before=json.loads(old[0]) if old else None, after=result)
            c.execute('INSERT OR REPLACE INTO content_inquiries VALUES(?,?)', (ref, json.dumps(result)))
            c.execute('INSERT INTO inquiry_audit(ref,data) VALUES(?,?)', (ref, json.dumps(audit)))
        return result

    def export_csv(self):
        fields = ['ref', 'observed_at', 'attribution', 'link_id', 'link_state', 'evidence', 'revision', 'verified']
        out = io.StringIO(newline=''); w = csv.DictWriter(out, fieldnames=fields); w.writeheader()
        for row in self.snapshot()['inquiries']:
            values = {k: row.get(k) for k in fields}
            for k, v in values.items():
                if isinstance(v, str) and v.lstrip().startswith(('=', '+', '-', '@')):
                    values[k] = "'" + v
            w.writerow(values)
        return out.getvalue()