"""Explicit local fake-destination contract. No network, CRM or customer send.

The existing enquiry audit log is the durable ledger. The separate fake database
models a destination's idempotent write and receipt lookup, not exactly-once
delivery to an arbitrary future connector. Reads never dispatch or recover work.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
import re
import sqlite3
import tempfile
import uuid

from .price_marketing_enquiries import EnquiryConflict, EnquiryError, _positive_int, _text
from .price_marketing_workspace_recovery import _path, _ordinary, _sidecars
from .sqlite_utils import connect

MAX_ATTEMPTS = 3
LEASE_SECONDS = 60
PREPARED = 'LOCAL_HANDOFF:'
UPDATED = 'LOCAL_HANDOFF_UPDATE'
TRUTH = 'SIMULATED_FIXTURE only. A fake receipt proves a local fake write, not a real CRM connection, message, sale, payment, deployment, client acceptance or measured outcome.'
FAKE_SCHEMA = "CREATE TABLE fake_destination (id INTEGER PRIMARY KEY CHECK(id=1), identity TEXT NOT NULL); CREATE TABLE fake_records (run_key TEXT PRIMARY KEY, action_sha256 TEXT NOT NULL, payload_json TEXT NOT NULL, receipt_json TEXT NOT NULL)"


def _now():
    return datetime.now(timezone.utc)


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False)


def _sha(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()


def _key(value):
    if not isinstance(value, str):
        raise EnquiryError('An exact lowercase UUIDv4 run key is required.')
    try:
        parsed = uuid.UUID(value)
    except ValueError:
        raise EnquiryError('An exact lowercase UUIDv4 run key is required.') from None
    if parsed.version != 4 or str(parsed) != value:
        raise EnquiryError('An exact lowercase UUIDv4 run key is required.')
    return value


def _hash(value):
    if not isinstance(value, str) or not re.fullmatch('[0-9a-f]{64}', value):
        raise EnquiryError('An exact SHA256 is required.')
    return value


def _operator(owner, note):
    return (_text(owner, 'owner', 240, required=True), _text(note, 'note', 2000, required=True, multiline=True))


class DefinitelyNotWritten(Exception):
    """Only the local fake's explicit pre-write outage makes this guarantee."""


class SimulatedCrash(BaseException):
    """Test interruption after destination commit, before workspace acknowledgement."""


class LocalFakeDestination:
    """Closed local adapter: write(key, action hash, payload) and read-only lookup.

    Identity persists across restarts. Existing unrelated files are never
    initialized. This test file is private state, excluded from site/packages.
    """

    def __init__(self, path):
        self.path = _path(path)
        _ordinary(self.path, maximum=8 * 1024 * 1024); _sidecars(self.path)
        with self._db(readonly=True) as db:
            self.identity = self._validate(db)

    @classmethod
    def create(cls, path):
        path = _path(path)
        if path.suffix.lower() not in {'.sqlite3', '.sqlite', '.db'} or not path.parent.is_dir():
            raise EnquiryError('Choose a new fake SQLite file under an existing private parent.')
        _sidecars(path, absent=True)
        # Build in an owned private directory, then publish without replacement.
        # Never open/chmod/initialize the caller's destination path for writing.
        # Hardlink publication is atomic; removing the staging name leaves one
        # ordinary file. Unsupported filesystems fail rather than copying over
        # a possibly replaced destination. Native Windows remains unverified.
        with tempfile.TemporaryDirectory(prefix='.price-fake-',dir=path.parent) as temporary:
            staged = _path(temporary) / 'fake.sqlite3'
            descriptor = os.open(staged,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            os.close(descriptor)
            with connect(staged,timeout=2) as db:
                db.executescript(FAKE_SCHEMA)
                db.execute('INSERT INTO fake_destination VALUES(1,?)',(str(uuid.uuid4()),))
            _sidecars(path,absent=True)
            os.link(staged,path)
            staged.unlink()
        return cls(path)

    def _db(self, *, readonly=False):
        _ordinary(self.path, maximum=8 * 1024 * 1024); _sidecars(self.path)
        db = connect(self.path.as_uri() + '?mode=' + ('ro' if readonly else 'rw'), uri=True, timeout=2)
        db.execute('PRAGMA trusted_schema=OFF')
        if readonly:
            db.execute('PRAGMA query_only=ON')
        return db

    @staticmethod
    def _validate(db):
        objects = db.execute("SELECT type,name,sql FROM sqlite_schema ORDER BY name").fetchall()
        expected = [('table','fake_destination',FAKE_SCHEMA.split('; ')[0]),
                    ('table','fake_records',FAKE_SCHEMA.split('; ')[1]),
                    ('index','sqlite_autoindex_fake_records_1',None)]
        if objects != expected or db.execute('PRAGMA quick_check(1)').fetchall() != [('ok',)]:
            raise EnquiryError('Not a recognized intact local fake destination.')
        rows = db.execute('SELECT id,identity FROM fake_destination').fetchall()
        if len(rows) != 1 or rows[0][0] != 1:
            raise EnquiryError('Fake destination identity is missing.')
        return _key(rows[0][1])

    def _identity(self, db):
        if self._validate(db) != self.identity:
            raise EnquiryConflict('Fake destination identity changed; preserve the original and reconcile manually.')

    def lookup(self, key, action_sha256, payload):
        key = _key(key); _hash(action_sha256)
        with self._db(readonly=True) as db:
            self._identity(db)
            row = db.execute('SELECT action_sha256,payload_json,receipt_json FROM fake_records WHERE run_key=?', (key,)).fetchone()
            if row is None:
                return None
            if row[0] != action_sha256 or row[1] != _json(payload):
                raise EnquiryConflict('Fake idempotency key has conflicting content; no overwrite is allowed.')
            receipt = json.loads(row[2])
            if receipt != self.receipt(key, action_sha256, payload):
                raise EnquiryConflict('Fake receipt is inconsistent; manual reconciliation is required.')
            return receipt

    def receipt(self, key, action_sha256, payload):
        return dict(destination_id=self.identity, run_key=key, action_sha256=action_sha256,
                    record_id='FAKE-' + key, payload_sha256=_sha(payload), evidence_mode='SIMULATED_FIXTURE')

    def write(self, key, action_sha256, payload, *, scenario='normal'):
        if scenario not in {'normal', 'outage', 'lost-ack', 'crash-after-write'}:
            raise EnquiryError('Unsupported local simulation scenario.')
        _key(key); _hash(action_sha256)
        with self._db() as db:
            db.execute('BEGIN IMMEDIATE'); self._identity(db)
            prior = db.execute('SELECT action_sha256,payload_json,receipt_json FROM fake_records WHERE run_key=?', (key,)).fetchone()
            receipt = self.receipt(key, action_sha256, payload)
            if prior and prior != (action_sha256, _json(payload), _json(receipt)):
                raise EnquiryConflict('Conflicting fake write; no overwrite allowed.')
            if scenario == 'outage' and not prior:
                raise DefinitelyNotWritten('Simulated pre-write outage')
            if not prior:
                db.execute('INSERT INTO fake_records VALUES(?,?,?,?)', (key, action_sha256, _json(payload), _json(receipt)))
        if scenario == 'lost-ack':
            raise TimeoutError('Simulated lost acknowledgement after commit')
        if scenario == 'crash-after-write':
            raise SimulatedCrash('Fake write committed; workspace acknowledgement interrupted')
        return receipt


class DestinationHandoff:
    def __init__(self, store, *, _clock=None):
        self.store = store
        # Private dependency injection for an explicitly simulated rehearsal.
        # Ordinary callers retain the real clock; no CLI accepts a clock override.
        self._clock = _clock if _clock is not None else lambda: _now()

    @staticmethod
    def _paused(db):
        row = db.execute('SELECT paused FROM price_enquiry_processing_control WHERE id=1').fetchone()
        if row is None:
            raise EnquiryConflict('Initialize the isolated preview processing control first.')
        return bool(row['paused'])

    def _source(self, db, enquiry_id):
        row = db.execute('SELECT * FROM price_enquiries WHERE id=?', (enquiry_id,)).fetchone()
        if row is None:
            raise EnquiryError('Enquiry not found.')
        item = self.store._public(row)
        snapshot = {k:item[k] for k in ('id','version','payload_sha256','status','owner','review_note','model_status','model_run_id')}
        return item, dict(enquiry_id=item['id'], version=item['version'], payload_sha256=item['payload_sha256'], snapshot_sha256=_sha(snapshot))

    @staticmethod
    def _eligible(item):
        source = item['enquiry']
        reserved = re.fullmatch(r'[^@\s]+@(?:[^@\s]+\.)?(?:example\.(?:com|net|org)|example|test|invalid)', source['email'])
        if (source['data_kind'] != 'SYNTHETIC' or not reserved or item['status'] != 'READY_FOR_DISCOVERY'
                or item['route'] != 'STANDARD_REVIEW' or item['review_issues']
                or not source['contact_permission'] or source['sensitive_data']):
            raise EnquiryConflict('Requires a reviewed, complete, non-sensitive SYNTHETIC enquiry with contact permission and a reserved test email. No real destination is available.')

    @staticmethod
    def _adapter(destination):
        if type(destination) is not LocalFakeDestination:
            raise EnquiryError('Only the closed local fake adapter is implemented; no real connector is enabled.')
        return dict(kind='LOCAL_FAKE', identity=destination.identity)

    def _state(self, db, intent_id):
        intent_id = _positive_int(intent_id, 'intent_id')
        row = db.execute('SELECT * FROM price_enquiry_events WHERE id=?', (intent_id,)).fetchone()
        if row is None or not row['event'].startswith(PREPARED):
            raise EnquiryError('Local handoff intent not found.')
        state = json.loads(row['detail_json'])
        for update in db.execute('SELECT detail_json FROM price_enquiry_events WHERE enquiry_id=? AND event=? ORDER BY id', (row['enquiry_id'],UPDATED)):
            candidate = json.loads(update['detail_json'])
            if candidate['intent_id'] == intent_id:
                state = candidate
        if (_sha(state['action']) != state['action_sha256'] or state['action']['source']!=state['source']
                or state['action']['destination']!=state['destination'] or state['source']['enquiry_id']!=row['enquiry_id']):
            raise EnquiryConflict('Saved intent content/hash is inconsistent; preserve it for manual recovery.')
        return dict(state, intent_id=intent_id)

    def _public(self, db, state):
        _, source = self._source(db, state['source']['enquiry_id'])
        return dict(state, source_stale=source != state['source'], processing_paused=self._paused(db),
                    requires_reconciliation=state['status'] in {'UNCERTAIN','MANUAL_REQUIRED'} or
                        (state['status']=='RUNNING' and state['expires_at']<=self._clock().isoformat()),
                    can_send=False, real_destination_connected=False, evidence_mode='SIMULATED_FIXTURE', truth_boundary=TRUTH)

    def get(self, intent_id):
        with self.store._db() as db:
            return self._public(db, self._state(db, intent_id))

    def list(self, enquiry_id):
        enquiry_id = _positive_int(enquiry_id, 'enquiry_id')
        with self.store._db() as db:
            self._source(db, enquiry_id)
            rows = db.execute('SELECT id FROM price_enquiry_events WHERE enquiry_id=? AND event LIKE ? ORDER BY id', (enquiry_id,PREPARED+'%')).fetchall()
            return [self._public(db,self._state(db,row['id'])) for row in rows]

    def prepare(self, enquiry_id, *, expected_version, run_key, destination, owner, note):
        enquiry_id = _positive_int(enquiry_id,'enquiry_id'); _positive_int(expected_version,'expected_version')
        key = _key(run_key); target = self._adapter(destination); owner, note = _operator(owner,note)
        request = dict(enquiry_id=enquiry_id, expected_version=expected_version, run_key=key, destination=target, owner=owner, note=note)
        with self.store._db() as db:
            db.execute('BEGIN IMMEDIATE')
            prior = db.execute('SELECT id,detail_json FROM price_enquiry_events WHERE event=?', (PREPARED+key,)).fetchone()
            if prior:
                if json.loads(prior['detail_json'])['request_sha256'] != _sha(request):
                    raise EnquiryConflict('Run key already has different intent; inspect its original history.')
                return self._public(db,self._state(db,prior['id']))
            item, source = self._source(db,enquiry_id); self._eligible(item)
            if source['version'] != expected_version or self._paused(db):
                raise EnquiryConflict('Source changed or processing is paused; reload before preparing.')
            previous = db.execute('SELECT id FROM price_enquiry_events WHERE enquiry_id=? AND event LIKE ?', (enquiry_id,PREPARED+'%')).fetchall()
            for row in previous:
                saved = self._state(db,row['id'])
                if saved['source']==source or saved['status'] in {'RUNNING','UNCERTAIN','APPLIED','APPLIED_HELD','RETRY_AUTHORIZED'} or saved.get('unresolved_write'):
                    raise EnquiryConflict('An existing handoff may already cover this enquiry; inspect/reconcile it instead of creating a second key.')
            payload = {k:item['enquiry'][k] for k in ('business_name','contact_name','email','message')}
            payload.update(owner=item['owner'], source_reference=f"PM-{enquiry_id:06d}")
            action = dict(contract='price-local-destination-v1', kind='CREATE_REVIEWED_ENQUIRY', destination=target, source=source, payload=payload)
            state = dict(request_sha256=_sha(request), run_key=key, destination=target, source=source, action=action,
                action_sha256=_sha(action), revision=1, status='PREPARED', attempt_count=0, attempts=[], receipt=None,
                owner=owner,note=note,created_at=self._clock().isoformat(),unresolved_write=False)
            self.store._event(db,enquiry_id,PREPARED+key,owner,state,self._clock().isoformat())
            intent_id = db.execute('SELECT last_insert_rowid()').fetchone()[0]
            return self._public(db,dict(state,intent_id=intent_id))

    def _check(self, db, intent_id, expected_revision, action_sha256, destination=None):
        _positive_int(expected_revision,'expected_revision'); _hash(action_sha256)
        state = self._state(db,intent_id)
        if state['revision'] != expected_revision or state['action_sha256'] != action_sha256:
            raise EnquiryConflict('Intent changed or hash differs; reload its exact saved revision.')
        if destination is not None and self._adapter(destination) != state['destination']:
            raise EnquiryConflict('Wrong fake destination identity; no action performed.')
        return state

    def _save(self, db, state, owner, note):
        state.update(revision=state['revision']+1,owner=owner,note=note,updated_at=self._clock().isoformat())
        self.store._event(db,state['source']['enquiry_id'],UPDATED,owner,state,state['updated_at'])
        return self._public(db,state)

    def _current(self, db, state):
        item, source = self._source(db,state['source']['enquiry_id']); self._eligible(item)
        if source != state['source'] or self._paused(db):
            raise EnquiryConflict('Source changed or processing paused; no fake dispatch/retry allowed.')

    def dispatch(self, intent_id, *, expected_revision, action_sha256, destination, owner, note, scenario='normal'):
        self._adapter(destination)
        owner,note = _operator(owner,note)
        if scenario not in {'normal','outage','lost-ack','crash-after-write'}:
            raise EnquiryError('Unsupported explicit fake scenario.')
        with self.store._db() as db:
            db.execute('BEGIN IMMEDIATE')
            state = self._check(db,intent_id,expected_revision,action_sha256,destination)
            if state['status'] in {'APPLIED','APPLIED_HELD'}:
                return self._public(db,state)
            if state['status'] not in {'PREPARED','RETRY_AUTHORIZED'} or state['attempt_count']>=MAX_ATTEMPTS:
                raise EnquiryConflict('No dispatch authorized; reconcile/resolve the saved attempt. Reads never retry.')
            self._current(db,state)
            claim = str(uuid.uuid4()); now = self._clock(); previous_unresolved = state['unresolved_write']
            state.update(status='RUNNING',attempt_count=state['attempt_count']+1,claim=claim,
                         expires_at=(now+timedelta(seconds=LEASE_SECONDS)).isoformat(),unresolved_write=True,
                         reconciliation=None)
            # The prior logical write may still exist even if this new attempt
            # fails before reaching the destination. Keep that uncertainty.
            state['attempts'].append(dict(attempt=state['attempt_count'],claim=claim,status='RUNNING',
                                          prior_unresolved_write=previous_unresolved,started_at=now.isoformat()))
            self._save(db,state,owner,note)
        # Intent/claim are committed BEFORE crossing the destination boundary.
        try:
            receipt = destination.write(state['run_key'],state['action_sha256'],state['action']['payload'],scenario=scenario)
            if receipt != destination.receipt(state['run_key'],state['action_sha256'],state['action']['payload']):
                raise EnquiryError('Invalid receipt')
            status,error = 'APPLIED',''
        except DefinitelyNotWritten:
            if previous_unresolved:
                receipt,status,error = None,'UNCERTAIN','PRIOR_DESTINATION_OUTCOME_UNCERTAIN'
            else:
                receipt,status,error = None,'FAILED_NOT_WRITTEN','SIMULATED_PREWRITE_OUTAGE'
        except Exception:
            receipt,status,error = None,'UNCERTAIN','DESTINATION_OUTCOME_UNCERTAIN'
        with self.store._db() as db:
            db.execute('BEGIN IMMEDIATE'); latest = self._state(db,intent_id)
            if latest['status']!='RUNNING' or latest['claim']!=claim:
                raise EnquiryConflict('Late acknowledgement cannot overwrite a reconciled/newer attempt; inspect saved history.')
            _,source = self._source(db,state['source']['enquiry_id'])
            if status=='APPLIED' and (source!=state['source'] or self._paused(db)):
                status='APPLIED_HELD'
            latest.update(status=status,receipt=receipt,unresolved_write=status=='UNCERTAIN')
            latest['attempts'][-1].update(status=status,error_code=error,completed_at=self._clock().isoformat())
            return self._save(db,latest,owner,note)

    def reconcile(self, intent_id, *, expected_revision, action_sha256, destination, owner, note):
        self._adapter(destination)
        owner,note = _operator(owner,note)
        with self.store._db() as db:
            state = self._check(db,intent_id,expected_revision,action_sha256,destination)
            if state['status'] not in {'UNCERTAIN','RUNNING','MANUAL_REQUIRED'} or not state['attempt_count']:
                raise EnquiryConflict('Only interrupted/uncertain attempts need receipt reconciliation.')
            if state['status']=='RUNNING' and state['expires_at']>self._clock().isoformat():
                raise EnquiryConflict('Attempt lease remains active; do not overlap a running worker.')
        # Read-only lookup. Failure leaves the saved uncertain/in-flight state.
        receipt = destination.lookup(state['run_key'],state['action_sha256'],state['action']['payload'])
        if receipt is not None and receipt != destination.receipt(state['run_key'],state['action_sha256'],state['action']['payload']):
            raise EnquiryConflict('Lookup did not return an exact matching fake receipt; preserve uncertainty.')
        with self.store._db() as db:
            db.execute('BEGIN IMMEDIATE'); state = self._check(db,intent_id,expected_revision,action_sha256,destination)
            _,source = self._source(db,state['source']['enquiry_id'])
            status = ('APPLIED_HELD' if source!=state['source'] or self._paused(db) else 'APPLIED') if receipt else 'UNCERTAIN'
            state.update(status=status,receipt=receipt,unresolved_write=receipt is None,
                         reconciliation=dict(observation='MATCHED_FAKE_RECEIPT' if receipt else 'NOT_FOUND_IS_NOT_PROOF_OF_NO_WRITE',
                                             observed_at=self._clock().isoformat(),owner=owner,
                                             after_attempt=state['attempt_count'],claim=state['claim']))
            state['attempts'][-1].update(status=status,reconciled_at=self._clock().isoformat())
            return self._save(db,state,owner,note)

    def resolve(self, intent_id, *, expected_revision, action_sha256, disposition, owner, note,
                evidence_reference, prior_worker_stopped=False):
        owner,note = _operator(owner,note)
        reference = _text(evidence_reference,'evidence_reference',1000,required=True)
        if disposition not in {'AUTHORIZE_RETRY','CONTINUE_MANUALLY'} or type(prior_worker_stopped) is not bool:
            raise EnquiryError('Choose an explicit retry/manual disposition and boolean worker attestation.')
        with self.store._db() as db:
            db.execute('BEGIN IMMEDIATE'); state = self._check(db,intent_id,expected_revision,action_sha256)
            if state['status'] not in {'PREPARED','FAILED_NOT_WRITTEN','UNCERTAIN','RETRY_AUTHORIZED','MANUAL_REQUIRED'}:
                raise EnquiryConflict('Resolve an uncertain/failed prepared handoff; reconcile an expired RUNNING attempt first.')
            if disposition=='AUTHORIZE_RETRY':
                self._current(db,state)
                if (state['status'] not in {'FAILED_NOT_WRITTEN','UNCERTAIN'} or not prior_worker_stopped
                        or state['attempt_count']>=MAX_ATTEMPTS or
                        (state['status']=='UNCERTAIN' and not (
                            state.get('reconciliation') and state['reconciliation']['observation']=='NOT_FOUND_IS_NOT_PROOF_OF_NO_WRITE'
                            and state['reconciliation']['after_attempt']==state['attempt_count']
                            and state['reconciliation']['claim']==state['claim']))):
                    raise EnquiryConflict('Retry needs bounded attempts, explicit worker-stop attestation and prior read-only reconciliation for uncertain writes.')
            state.update(status='RETRY_AUTHORIZED' if disposition=='AUTHORIZE_RETRY' else 'MANUAL_REQUIRED',
                         resolution=dict(disposition=disposition,evidence_reference=reference,prior_worker_stopped=prior_worker_stopped,
                                         evidence_boundary='Operator attestation; not independent proof of an external result.',after_attempt=state['attempt_count']))
            return self._save(db,state,owner,note)
