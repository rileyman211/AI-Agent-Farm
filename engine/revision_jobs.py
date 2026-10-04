"""Queue version-bound revision drafts without modifying catalog resources."""
import base64
import hashlib
from .workspace import MAX_INPUT_BYTES


class RevisionJobs:
    def __init__(self, resources, queue):
        self.resources = resources
        self.queue = queue
        with resources.connect() as con:
            con.execute('CREATE TABLE IF NOT EXISTS resource_revision_jobs (review_id INTEGER PRIMARY KEY, job_id TEXT NOT NULL)')

    def enqueue(self, data):
        if not isinstance(data, dict) or set(data) != {'resource_id', 'review_id', 'expected_sha256'}:
            raise ValueError('Invalid revision job fields')
        rid = data['resource_id']
        if not isinstance(rid, str) or rid not in self.resources.entries:
            raise ValueError('Unknown resource')
        if type(data['review_id']) is not int or data['review_id'] < 1:
            raise ValueError('Invalid revision request')
        raw = self.resources.resolve(rid).read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if len(raw) > MAX_INPUT_BYTES:
            raise ValueError('Resource exceeds the workflow input limit')
        if digest != data['expected_sha256']:
            raise ValueError('File changed; reload the worklist')
        with self.resources.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            review = con.execute('SELECT * FROM resource_reviews WHERE resource_id=? ORDER BY id DESC LIMIT 1', (rid,)).fetchone()
            if not review or review['id'] != data['review_id'] or review['status'] != 'NEEDS_REVISION':
                raise ValueError('Revision request changed; reload the worklist')
            if review['sha256'] != digest:
                raise ValueError('Changed file requires a new review before queueing')
            entry = self.resources.entries[rid]
            job = self.queue.enqueue('resource_revision', {'title': entry[2], 'changes': review['notes'], 'source_sha256': digest, 'context': entry[4]},
                [{'name': 'original' + self.resources.resolve(rid).suffix, 'encoding': 'base64', 'content': base64.b64encode(raw).decode('ascii')}],
                priority=65, idempotency_key=f'resource-revision:{rid}:{review["id"]}:{digest}')
            con.execute('INSERT INTO resource_revision_jobs(review_id,job_id) VALUES(?,?) ON CONFLICT(review_id) DO UPDATE SET job_id=excluded.job_id', (review['id'], job['id']))
        return {'ok': True, 'job': job, 'note': 'Draft queued. Original file and review decision are unchanged.'}

    def snapshot(self):
        result = self.resources.revisions()
        with self.resources.connect() as con:
            links = {r['review_id']: r['job_id'] for r in con.execute('SELECT * FROM resource_revision_jobs')}
        for item in result['items']:
            item['job'] = None
            if item['review_id'] in links:
                try:
                    job = self.queue.get_job(links[item['review_id']])
                    item['job'] = {k: job.get(k) for k in ('id', 'state', 'mission_id', 'error')}
                except (KeyError, ValueError):
                    item['job'] = {'id': links[item['review_id']], 'state': 'UNAVAILABLE', 'mission_id': None, 'error': 'Queue record unavailable'}
                item['job']['source_is_current'] = item['current_sha256'] == item['reviewed_sha256']
        return result