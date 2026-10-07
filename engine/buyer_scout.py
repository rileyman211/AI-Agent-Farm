"""ULTRON non-Price Active Cash buyer scout.

The scout is intentionally split into two trust domains:
- model missions may research public sources and propose candidates;
- host code validates the final JSON, deduplicates candidates, creates Active Cash
  opportunities, and optionally queues local buyer-specific sales packs.

Nothing here sends outreach, accepts marketplace work, invoices, charges, or records revenue.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import uuid
from contextlib import closing
from pathlib import Path
from typing import Any, Dict, List
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

from .sqlite_utils import connect
from .state import utcnow


class BuyerScoutError(ValueError):
    pass


def _text(value: Any, limit: int) -> str:
    return str(value or '').strip()[:limit]


def _url(value: Any) -> str:
    value = _text(value, 1200)
    if not value:
        return ''
    parsed = urlparse(value)
    if parsed.scheme not in {'http', 'https'} or not parsed.netloc:
        return ''
    return value


def _list(value: Any) -> list:
    return value if isinstance(value, list) else []


def _probe_application_url(value: Any, timeout: float = 8.0) -> Dict[str, Any]:
    url = _url(value)
    if not url:
        return {'ok': False, 'reason': 'invalid_url', 'status': 0, 'final_url': ''}
    req = Request(
        url,
        headers={
            'User-Agent': 'Mozilla/5.0 ULTRON-LinkVerifier/1.0',
            'Accept': 'text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8',
        },
        method='GET',
    )
    try:
        with urlopen(req, timeout=timeout) as resp:
            status = int(getattr(resp, 'status', 200) or 200)
            final_url = str(resp.geturl() or url)
            body = resp.read(180000).decode('utf-8', 'ignore').lower()
    except HTTPError as exc:
        return {'ok': False, 'reason': f'http_{int(exc.code)}', 'status': int(exc.code), 'final_url': str(getattr(exc, 'url', '') or url)}
    except (URLError, TimeoutError, OSError) as exc:
        return {'ok': False, 'reason': f'open_failed:{type(exc).__name__}', 'status': 0, 'final_url': url}
    except Exception as exc:
        return {'ok': False, 'reason': f'open_failed:{type(exc).__name__}', 'status': 0, 'final_url': url}

    if status < 200 or status >= 400:
        return {'ok': False, 'reason': f'http_{status}', 'status': status, 'final_url': final_url}

    dead_phrases = (
        'job is no longer available',
        'this job is no longer available',
        'position has been filled',
        'position is no longer available',
        'no longer accepting applications',
        'this position has been closed',
        'job posting has expired',
        'job has expired',
        'the page you are looking for does not exist',
    )
    if any(phrase in body for phrase in dead_phrases):
        return {'ok': False, 'reason': 'closed_or_expired_page', 'status': status, 'final_url': final_url}

    try:
        original = urlparse(url)
        final = urlparse(final_url)
        original_path = (original.path or '/').rstrip('/')
        final_path = (final.path or '/').rstrip('/')
        if original_path not in {'', '/'} and final_path in {'', '/', '/jobs', '/careers'}:
            return {'ok': False, 'reason': 'redirected_to_generic_jobs_page', 'status': status, 'final_url': final_url}
    except Exception:
        pass

    return {'ok': True, 'reason': 'opened', 'status': status, 'final_url': final_url}


class BuyerScoutPolicy:
    """Deterministic validator for final buyer-scout output.

    Unknown values earn zero points. A model classification is advisory only; the host
    recomputes the score/classification and requires evidence + verification before import.
    """

    def __init__(self, path: Path):
        self.path = Path(path)
        self.config = json.loads(self.path.read_text(encoding='utf-8'))
        self.max_quantity = max(1, min(100, int(self.config.get('max_quantity', 50))))
        scoring = self.config.get('scoring') or {}
        self.caps = {
            'need_evidence': int(scoring.get('need_evidence', 3)),
            'ability_to_pay': int(scoring.get('ability_to_pay', 2)),
            'public_contact_path': int(scoring.get('public_contact_path', 2)),
            'offer_fit': int(scoring.get('offer_fit', 2)),
            'near_term_signal': int(scoring.get('near_term_signal', 1)),
        }
        self.qualified_min = float(scoring.get('qualified_min', 7))
        self.watchlist_min = float(scoring.get('watchlist_min', 5))
        self.allowed_offers = set(self.config.get('allowed_offer_ids') or [])
        self.blocked_source_hosts = {str(x).strip().lower() for x in (self.config.get('blocked_source_hosts') or []) if str(x).strip()}
        self.preferred_source_hosts = {str(x).strip().lower() for x in (self.config.get('preferred_source_hosts') or []) if str(x).strip()}
        self.upwork_locked = bool(self.config.get('upwork_locked'))

    def policy_hash(self) -> str:
        raw = json.dumps(self.config, sort_keys=True, separators=(',', ':')).encode('utf-8')
        return hashlib.sha256(raw).hexdigest()

    @staticmethod
    def fingerprint(candidate: Dict[str, Any]) -> str:
        name = _text(candidate.get('buyer_name'), 240).lower()
        contact = candidate.get('public_contact') if isinstance(candidate.get('public_contact'), dict) else {}
        role_title = _text(candidate.get('role_title'), 300).lower()
        application_url = _url(candidate.get('application_url')) or _url(candidate.get('role_url'))
        ref = _text(contact.get('reference') or contact.get('url') or application_url or role_title, 1000).lower()
        offer = _text(candidate.get('offer_id'), 80).lower()
        source = ''
        for raw in _list(candidate.get('sources')):
            source = _url(raw.get('url') if isinstance(raw, dict) else raw)
            if source:
                break
        if not source:
            verification = candidate.get('verification') if isinstance(candidate.get('verification'), dict) else {}
            for raw in _list(verification.get('sources')):
                source = _url(raw.get('url') if isinstance(raw, dict) else raw)
                if source:
                    break
        source = source or application_url
        return hashlib.sha256(f'{name}|{role_title}|{ref}|{offer}|{source}'.encode('utf-8')).hexdigest()[:32]

    def score(self, candidate: Dict[str, Any]):
        raw = candidate.get('component_scores') if isinstance(candidate.get('component_scores'), dict) else {}
        out = {}
        for key, cap in self.caps.items():
            try:
                value = float(raw.get(key, 0) or 0)
            except Exception:
                value = 0.0
            out[key] = max(0.0, min(float(cap), value))
        return round(sum(out.values()), 2), out

    @staticmethod
    def _sources(candidate: Dict[str, Any]) -> List[Dict[str, str]]:
        rows = []
        seen = set()
        for raw in _list(candidate.get('sources')):
            if isinstance(raw, dict):
                url = _url(raw.get('url'))
                label = _text(raw.get('label') or raw.get('claim') or raw.get('title'), 500)
            else:
                url = _url(raw)
                label = ''
            if not url or url in seen:
                continue
            seen.add(url)
            rows.append({'url': url, 'label': label})
        return rows[:30]

    def normalize(self, candidate: Dict[str, Any], bucket: str = '') -> Dict[str, Any]:
        if not isinstance(candidate, dict):
            raise BuyerScoutError('candidate must be an object')
        name = _text(candidate.get('buyer_name'), 240)
        if not name:
            raise BuyerScoutError('buyer_name is required')
        buyer_type = _text(candidate.get('buyer_type'), 120) or 'unknown'
        offer_id = _text(candidate.get('offer_id'), 80)
        role_title = _text(candidate.get('role_title'), 300)
        application_url = _url(candidate.get('application_url')) or _url(candidate.get('role_url'))
        verification = candidate.get('verification') if isinstance(candidate.get('verification'), dict) else {}
        verdict = _text(verification.get('final_verdict'), 80).lower()
        verified_verdict = verdict in {'qualified', 'pass', 'keep', 'confirmed', 'verified', 'current', 'open'}
        direct_role = buyer_type.lower() == 'direct_employer_role' or offer_id == 'direct_employer_application'
        if application_url and (direct_role or verified_verdict):
            direct_role = True
            offer_id = 'direct_employer_application'
        need = _text(candidate.get('public_need_statement'), 3000)
        if direct_role and not need:
            need = role_title or f'Current direct-employer opening at {name}'
        need_evidence = [_text(x, 1200) for x in _list(candidate.get('need_evidence')) if _text(x, 1200)][:20]
        if direct_role and verified_verdict and not need_evidence:
            need_evidence = ['Verified current employer/ATS role and direct application path']
        deliverable = _text(candidate.get('proposed_deliverable'), 2000)
        if direct_role and not deliverable:
            deliverable = 'Role-specific application and proof package'
        why_now = _text(candidate.get('why_now'), 1200)
        if direct_role and verified_verdict and not why_now:
            why_now = 'Verified current direct-employer opening'
        sources = self._sources(candidate)
        if not sources:
            seen_source_urls = set()
            for raw in _list(verification.get('sources')):
                url = _url(raw.get('url') if isinstance(raw, dict) else raw)
                if url and url not in seen_source_urls:
                    seen_source_urls.add(url)
                    sources.append({'url': url, 'label': _text(raw.get('label') if isinstance(raw, dict) else '', 500)})
            for url, label in ((application_url, 'Direct application'), (_url(candidate.get('role_url')), 'Role page')):
                if url and url not in seen_source_urls:
                    seen_source_urls.add(url)
                    sources.append({'url': url, 'label': label})
        contact = candidate.get('public_contact') if isinstance(candidate.get('public_contact'), dict) else {}
        contact_channel = _text(contact.get('channel'), 80).lower()
        contact_ref = _text(contact.get('reference'), 1000)
        contact_url = _url(contact.get('url'))
        if (
            direct_role
            and not application_url
            and contact_channel in {'application', 'ats', 'career_page'}
            and contact_url
        ):
            application_url = contact_url
        if direct_role and application_url:
            contact_channel = contact_channel or 'ats'
            contact_ref = contact_ref or role_title or 'direct application'
            contact_url = contact_url or application_url
        score, component_scores = self.score(candidate)
        try:
            expected = max(0.0, min(100000.0, float(candidate.get('expected_value') or 0)))
        except Exception:
            expected = 0.0
        verification_sources = []
        for raw in _list(verification.get('sources')):
            u = _url(raw.get('url') if isinstance(raw, dict) else raw)
            if u:
                verification_sources.append(u)
        checks_attempted = [
            _text(x, 300).lower()
            for x in _list(verification.get('checks_attempted'))
            if _text(x, 300)
        ]
        verified = bool(verification) and verdict in {
            'qualified', 'pass', 'keep', 'confirmed', 'verified', 'current', 'open'
        } and bool(verification_sources or checks_attempted)
        try:
            application_host = (urlparse(application_url).hostname or '').lower() if application_url else ''
        except Exception:
            application_host = ''
        trusted_ats = bool(
            application_host
            and any(
                application_host == host or application_host.endswith('.' + host)
                for host in self.preferred_source_hosts
            )
        )
        # Direct-employer roles must be explicitly re-opened and confirmed current.
        # A trusted ATS hostname alone is NOT freshness evidence. Accept either the
        # canonical current_open=true flag OR an equivalent verifier record that says
        # final_verdict=verified/current/open and explicitly records a current/open-source
        # check. This preserves strict freshness while tolerating verifier schema variants.
        explicit_current_check = any(
            phrase in check
            for check in checks_attempted
            for phrase in (
                'current opening verification',
                'current/open status',
                'confirmed current',
                'confirmed open',
                'opened source',
                'opened ats source',
                'role still open',
                'current role',
            )
        )
        current_open = bool(
            verification.get('current_open') is True
            or (
                trusted_ats
                and verified_verdict
                and explicit_current_check
                and bool(application_url)
            )
        )
        if direct_role and not current_open:
            verified = False

        host_notes = []
        direct_application = (
            contact_channel in {'application', 'ats', 'career_page'} and bool(contact_url)
        ) or (direct_role and bool(application_url))
        if direct_application:
            offer_id = 'direct_employer_application'
        if not direct_application and offer_id not in self.allowed_offers:
            host_notes.append('offer is not allowed in the non-Price buyer scout')
        if not need:
            host_notes.append('no specific public need statement')
        if not need_evidence:
            host_notes.append('no explicit public need evidence items')
        if not sources:
            host_notes.append('no valid public source URLs')
        blocked_urls = [x.get('url') for x in sources if isinstance(x, dict)]
        if contact_url:
            blocked_urls.append(contact_url)
        blocked_hits = []
        for raw_url in blocked_urls:
            try:
                host = (urlparse(str(raw_url)).hostname or '').lower()
            except Exception:
                host = ''
            if host and (host in self.blocked_source_hosts or any(host.endswith('.' + blocked) for blocked in self.blocked_source_hosts)):
                blocked_hits.append(host)
        if blocked_hits:
            host_notes.append('blocked source host: ' + ', '.join(sorted(set(blocked_hits))))
        if self.upwork_locked and any('upwork.com' in h for h in blocked_hits):
            host_notes.append('Upwork/Connects are locked until the operator explicitly re-enables paid marketplace bidding')

        allowed_contact_channels = {'email', 'contact_form', 'dm', 'linkedin', 'social', 'marketplace', 'direct', 'referral', 'application', 'ats', 'career_page'}
        if not contact_channel or not (contact_ref or contact_url):
            host_notes.append('no public professional contact path')
        elif contact_channel not in allowed_contact_channels:
            host_notes.append('unsupported or non-professional contact channel')
        if not deliverable:
            host_notes.append('no concrete fulfillable deliverable')
        if candidate.get('price_marketing_target') is True:
            host_notes.append('explicit Price Marketing target excluded from non-Price scout')
        if candidate.get('do_not_contact') is True:
            host_notes.append('candidate is marked do-not-contact')
        if verdict in {'reject', 'rejected', 'skip', 'failed', 'expired', 'not_current', 'not-current', 'unverified'}:
            host_notes.append('adversarial verification rejected or expired the opportunity')
        if direct_role and not current_open:
            host_notes.append('direct role lacks explicit current_open=true verification from the latest opened role-page check')

        if host_notes:
            classification = 'Skip'
        elif score >= self.qualified_min and verified:
            classification = 'Qualified'
        elif score >= self.watchlist_min:
            classification = 'Watchlist'
            if score >= self.qualified_min and not verified:
                host_notes.append('downgraded: adversarial verification is missing or did not confirm the opportunity')
        else:
            classification = 'Skip'
            host_notes.append('cash-fit score below watchlist threshold')

        return {
            **candidate,
            'buyer_name': name,
            'buyer_type': buyer_type,
            'offer_id': offer_id,
            'public_need_statement': need,
            'need_evidence': need_evidence,
            'proposed_deliverable': deliverable,
            'why_now': why_now,
            'sources': sources,
            'public_contact': {'channel': contact_channel, 'reference': contact_ref, 'url': contact_url},
            'component_scores': component_scores,
            'cash_fit_score': score,
            'expected_value': round(expected, 2),
            'price_range': _text(candidate.get('price_range'), 160),
            'risks': [_text(x, 500) for x in _list(candidate.get('risks')) if _text(x, 500)][:20],
            'verification': verification,
            'classification': classification,
            'host_classification': classification,
            'agent_bucket': _text(bucket or candidate.get('classification'), 80),
            'host_notes': host_notes,
            'fingerprint': self.fingerprint(candidate),
            'policy_hash': self.policy_hash(),
        }

    def validate_shortlist(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            raise BuyerScoutError('buyer shortlist must be an object')
        out = {'qualified': [], 'watchlist': [], 'skips': []}
        seen = set()
        for bucket in ('qualified', 'watchlist', 'skips'):
            for raw in _list(payload.get(bucket)):
                try:
                    item = self.normalize(raw, bucket)
                except BuyerScoutError:
                    continue
                if item['fingerprint'] in seen:
                    continue
                seen.add(item['fingerprint'])
                dest = 'qualified' if item['classification'] == 'Qualified' else ('watchlist' if item['classification'] == 'Watchlist' else 'skips')
                out[dest].append(item)
        out['qualified'].sort(key=lambda x: (-float(x.get('cash_fit_score') or 0), -float(x.get('expected_value') or 0), x.get('buyer_name', '')))
        out['watchlist'].sort(key=lambda x: (-float(x.get('cash_fit_score') or 0), x.get('buyer_name', '')))
        out['skips'].sort(key=lambda x: x.get('buyer_name', ''))
        out['counts'] = {k: len(out[k]) for k in ('qualified', 'watchlist', 'skips')}
        out['policy_hash'] = self.policy_hash()
        return out


class BuyerScoutOS:
    def __init__(self, db_path: Path, config_path: Path, automation, active_cash, runs_dir: Path, *, live_research: bool):
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.policy = BuyerScoutPolicy(config_path)
        self.automation = automation
        self.active_cash = active_cash
        self.runs_dir = Path(runs_dir)
        self.live_research = bool(live_research)
        self.lock = threading.RLock()
        with closing(self.db()) as c, c:
            c.executescript('''
            CREATE TABLE IF NOT EXISTS buyer_scout_runs(
              id TEXT PRIMARY KEY, job_id TEXT UNIQUE NOT NULL, mission_id TEXT,
              query TEXT NOT NULL, buyer_types TEXT NOT NULL, requested_count INTEGER NOT NULL,
              auto_prepare_count INTEGER NOT NULL, state TEXT NOT NULL, counts_json TEXT NOT NULL DEFAULT '{}',
              error TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL, imported_at TEXT
            );
            CREATE TABLE IF NOT EXISTS buyer_scout_candidates(
              fingerprint TEXT PRIMARY KEY, scout_id TEXT NOT NULL, buyer_name TEXT NOT NULL, buyer_type TEXT NOT NULL,
              offer_id TEXT NOT NULL, classification TEXT NOT NULL, cash_fit_score REAL NOT NULL,
              expected_value REAL NOT NULL DEFAULT 0, need_statement TEXT NOT NULL, deliverable TEXT NOT NULL,
              public_contact_json TEXT NOT NULL, sources_json TEXT NOT NULL, verification_json TEXT NOT NULL,
              opportunity_id INTEGER, pack_job_id TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS buyer_scout_candidates_scout ON buyer_scout_candidates(scout_id, classification, cash_fit_score DESC);
            ''')

    def db(self):
        c = connect(self.path)
        c.row_factory = sqlite3.Row
        return c

    @staticmethod
    def _parse_json(value: Any, default):
        try:
            return json.loads(value) if isinstance(value, str) else (value if value is not None else default)
        except Exception:
            return default

    def start(self, query: str = '', buyer_types: str = '', quantity: int = 20, auto_prepare_count: int = 3, *, priority: int = 98):
        if not self.live_research:
            raise BuyerScoutError('live buyer scouting requires an evidence-capable live research path; simulation/non-web modes must not manufacture buyers')
        query = _text(query, 1200) or _text(self.policy.config.get('default_query'), 1200)
        buyer_types = _text(buyer_types, 800) or _text(self.policy.config.get('default_buyer_types'), 800)
        quantity = max(1, min(self.policy.max_quantity, int(quantity or self.policy.config.get('default_quantity', 20))))
        auto_prepare_count = max(0, min(quantity, int(auto_prepare_count or 0)))
        params = {'query': query, 'buyer_types': buyer_types, 'quantity': str(quantity), 'auto_prepare_count': str(auto_prepare_count)}
        job = self.automation.enqueue('active_cash_buyer_scout', params, [], priority=max(1, min(100, int(priority))))
        return self._ensure_run(job, params)

    def schedule(self, query: str = '', buyer_types: str = '', quantity: int = 20, auto_prepare_count: int = 3, *, interval_hours: int = 6, max_runs: int | None = None):
        if not self.live_research:
            raise BuyerScoutError('live buyer scouting requires an evidence-capable live research path; simulation/non-web modes must not manufacture buyers')
        query = _text(query, 1200) or _text(self.policy.config.get('default_query'), 1200)
        buyer_types = _text(buyer_types, 800) or _text(self.policy.config.get('default_buyer_types'), 800)
        quantity = max(1, min(self.policy.max_quantity, int(quantity or self.policy.config.get('default_quantity', 20))))
        auto_prepare_count = max(0, min(quantity, int(auto_prepare_count or 0)))
        interval_hours = max(1, min(168, int(interval_hours or 6)))
        params = {'query': query, 'buyer_types': buyer_types, 'quantity': str(quantity), 'auto_prepare_count': str(auto_prepare_count)}
        return self.automation.add_schedule(
            'Active Cash Buyer Scout', 'active_cash_buyer_scout', params,
            kind='interval', interval_minutes=interval_hours * 60, enabled=True,
            max_runs=int(max_runs) if max_runs else None, overlap_policy='SKIP_IF_OPEN',
        )

    def _ensure_run(self, job: Dict[str, Any], params: Dict[str, Any] | None = None):
        params = dict(params or job.get('params') or self._parse_json(job.get('params_json'), {}))
        with self.lock, closing(self.db()) as c, c:
            row = c.execute('SELECT * FROM buyer_scout_runs WHERE job_id=?', (job['id'],)).fetchone()
            if not row:
                now = utcnow()
                sid = str(uuid.uuid4())
                c.execute('''INSERT INTO buyer_scout_runs(id,job_id,mission_id,query,buyer_types,requested_count,auto_prepare_count,state,created_at,updated_at)
                             VALUES(?,?,?,?,?,?,?,?,?,?)''',
                          (sid, job['id'], job.get('mission_id'), _text(params.get('query'), 1200), _text(params.get('buyer_types'), 800),
                           max(1, min(self.policy.max_quantity, int(params.get('quantity') or 20))), max(0, int(params.get('auto_prepare_count') or 0)),
                           job.get('state') or 'QUEUED', now, now))
                row = c.execute('SELECT * FROM buyer_scout_runs WHERE id=?', (sid,)).fetchone()
        return self._run_public(dict(row))

    def _ensure_runs_from_jobs(self, jobs: List[Dict[str, Any]]):
        for job in jobs:
            if job.get('pack_id') == 'active_cash_buyer_scout':
                self._ensure_run(job)

    def _read_shortlist(self, mission_id: str) -> Dict[str, Any]:
        path = self.runs_dir / str(mission_id) / 'workspace' / 'output' / 'buyer_shortlist.json'
        if not path.is_file():
            raise BuyerScoutError('buyer scout output/buyer_shortlist.json is missing')
        if path.stat().st_size > 2_000_000:
            raise BuyerScoutError('buyer scout shortlist is unexpectedly large')
        try:
            payload = json.loads(path.read_text(encoding='utf-8'))
        except Exception as exc:
            raise BuyerScoutError(f'buyer scout shortlist is invalid JSON: {exc}') from exc
        return self.policy.validate_shortlist(payload)

    @staticmethod
    def _channel(candidate: Dict[str, Any]) -> str:
        raw = str((candidate.get('public_contact') or {}).get('channel') or '').lower()
        if raw in {'email'}:
            return 'email'
        if raw in {'dm', 'linkedin', 'social'}:
            return 'dm'
        if raw in {'marketplace'}:
            return 'marketplace'
        if raw in {'referral'}:
            return 'referral'
        return 'direct'

    def _first_source(self, candidate: Dict[str, Any]) -> str:
        for source in candidate.get('sources') or []:
            url = _url(source.get('url') if isinstance(source, dict) else source)
            if url:
                return url
        return ''

    def _upsert_candidate(self, scout_id: str, candidate: Dict[str, Any]):
        now = utcnow()
        fp = candidate['fingerprint']
        with self.lock, closing(self.db()) as c, c:
            old = c.execute('SELECT * FROM buyer_scout_candidates WHERE fingerprint=?', (fp,)).fetchone()
            opportunity_id = old['opportunity_id'] if old else None
            pack_job_id = old['pack_job_id'] if old else None
            values = (
                scout_id, candidate['buyer_name'], candidate['buyer_type'], candidate['offer_id'], candidate['classification'],
                float(candidate['cash_fit_score']), float(candidate.get('expected_value') or 0), candidate['public_need_statement'],
                candidate['proposed_deliverable'], json.dumps(candidate.get('public_contact') or {}, sort_keys=True),
                json.dumps(candidate.get('sources') or [], sort_keys=True), json.dumps(candidate.get('verification') or {}, sort_keys=True),
                opportunity_id, pack_job_id, now,
            )
            if old:
                c.execute('''UPDATE buyer_scout_candidates SET scout_id=?,buyer_name=?,buyer_type=?,offer_id=?,classification=?,cash_fit_score=?,expected_value=?,need_statement=?,deliverable=?,public_contact_json=?,sources_json=?,verification_json=?,opportunity_id=?,pack_job_id=?,updated_at=? WHERE fingerprint=?''', values + (fp,))
            else:
                c.execute('''INSERT INTO buyer_scout_candidates(scout_id,buyer_name,buyer_type,offer_id,classification,cash_fit_score,expected_value,need_statement,deliverable,public_contact_json,sources_json,verification_json,opportunity_id,pack_job_id,created_at,updated_at,fingerprint)
                             VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''', values[:-1] + (now, now, fp))
        return fp

    def _ensure_cash_opportunity(self, fingerprint: str):
        with closing(self.db()) as c:
            row = c.execute('SELECT * FROM buyer_scout_candidates WHERE fingerprint=?', (fingerprint,)).fetchone()
        if not row or row['classification'] != 'Qualified':
            return None, False
        d = dict(row)
        if d.get('opportunity_id'):
            return int(d['opportunity_id']), False
        contact = self._parse_json(d.get('public_contact_json'), {})
        sources = self._parse_json(d.get('sources_json'), [])
        source_url = ''
        for source in sources:
            source_url = _url(source.get('url') if isinstance(source, dict) else source)
            if source_url:
                break
        opportunity = self.active_cash.create({
            'name': d['buyer_name'], 'offer_id': d['offer_id'], 'channel': self._channel({'public_contact': contact}),
            'source_url': source_url, 'contact_reference': _text(contact.get('reference') or contact.get('url'), 1000),
            'warmth': 'cold', 'expected_value': float(d.get('expected_value') or 0),
            'note': f"SCOUT-VERIFIED PUBLIC NEED: {d['need_statement']}\nPROPOSED DELIVERABLE: {d['deliverable']}",
        })
        with self.lock, closing(self.db()) as c, c:
            c.execute('UPDATE buyer_scout_candidates SET opportunity_id=?,updated_at=? WHERE fingerprint=?', (opportunity['id'], utcnow(), fingerprint))
        return int(opportunity['id']), True

    def _prepare_candidate(self, fingerprint: str):
        with closing(self.db()) as c:
            row = c.execute('SELECT * FROM buyer_scout_candidates WHERE fingerprint=?', (fingerprint,)).fetchone()
        if not row or row['classification'] != 'Qualified':
            return None
        d = dict(row)
        contact = self._parse_json(d.get('public_contact_json'), {})
        sources_for_probe = self._parse_json(d.get('sources_json'), [])
        source_for_probe = ''
        for source in sources_for_probe:
            source_for_probe = _url(source.get('url') if isinstance(source, dict) else source)
            if source_for_probe:
                break
        if str(contact.get('channel') or '').lower() in {'application', 'ats', 'career_page'}:
            application_for_probe = _url(contact.get('url')) or source_for_probe
            probe = _probe_application_url(application_for_probe)
            if not probe.get('ok'):
                verification = self._parse_json(d.get('verification_json'), {})
                verification['host_url_probe'] = probe
                verification['current_open'] = False
                with self.lock, closing(self.db()) as c, c:
                    c.execute(
                        'UPDATE buyer_scout_candidates SET classification=?,verification_json=?,updated_at=? WHERE fingerprint=?',
                        ('Skip', json.dumps(verification, sort_keys=True), utcnow(), fingerprint),
                    )
                return None
        opportunity_id, _ = self._ensure_cash_opportunity(fingerprint)
        jobs = []
        try:
            jobs = self.automation.snapshot(job_limit=300).get('jobs') or []
        except Exception:
            jobs = []
        existing_job_id = d.get('pack_job_id')
        existing_job = next((x for x in jobs if x.get('id') == existing_job_id), None) if existing_job_id else None
        if existing_job and str(existing_job.get('state') or '') in {'QUEUED','STARTING','RUNNING','WAITING_HUMAN','COMPLETE'}:
            return existing_job_id
        if existing_job_id and existing_job is None:
            # Snapshot may be bounded; avoid creating a duplicate when the host cannot
            # currently prove the old job is terminal.
            return existing_job_id
        sources = self._parse_json(d.get('sources_json'), [])
        verification = self._parse_json(d.get('verification_json'), {})
        source_url = ''
        for source in sources:
            source_url = _url(source.get('url') if isinstance(source, dict) else source)
            if source_url:
                break

        # Verified ATS/career-page roles get a dedicated application pack. They are not
        # consulting-service pitches, but they still need local preparation before a human
        # can apply. Keep submission/login/legal answers behind the human gate.
        if str(contact.get('channel') or '').lower() in {'application', 'ats', 'career_page'}:
            application_url = _url(contact.get('url')) or source_url
            if not application_url:
                return None
            evidence = {
                'need_statement': d.get('need_statement') or '',
                'deliverable': d.get('deliverable') or '',
                'sources': sources,
                'verification': verification,
                'cash_fit_score': float(d.get('cash_fit_score') or 0),
            }
            base_idem = f'buyer-scout-application:{fingerprint}'
            retry_jobs = [
                x for x in jobs
                if str(x.get('idempotency_key') or '').startswith(base_idem + ':retry-')
            ]
            retry_no = len(retry_jobs)
            if existing_job and str(existing_job.get('state') or '') in {'FAILED','CANCELLED','SKIPPED'}:
                if retry_no >= 2:
                    return existing_job_id
                retry_no += 1
                idempotency_key = f'{base_idem}:retry-{retry_no}'
            else:
                idempotency_key = base_idem
            job = self.automation.enqueue('direct_employer_application_pack', {
                'employer': d['buyer_name'],
                'role_title': _text(verification.get('role_title') or verification.get('title'), 300) or d.get('need_statement') or _text(contact.get('reference'), 300) or 'Verified direct-employer role',
                'source_url': source_url or application_url,
                'application_url': application_url,
                'evidence': json.dumps(evidence, ensure_ascii=False, indent=2)[:6000],
                'proof_context': (
                    'ULTRON / AI Agent Farm is a local Python multi-agent orchestration project using Ollama, '
                    'durable automation queues, host-owned QA gates, failure recovery, direct public research tools, '
                    'and GitHub-backed source control. Use only role-relevant technical/project evidence and do not '
                    'claim external users, revenue, production scale, or business outcomes.'
                ),
            }, [], priority=110, idempotency_key=idempotency_key)
            with self.lock, closing(self.db()) as c, c:
                c.execute('UPDATE buyer_scout_candidates SET pack_job_id=?,updated_at=? WHERE fingerprint=?', (job['id'], utcnow(), fingerprint))
            if opportunity_id:
                try:
                    current = self.active_cash.get(int(opportunity_id))
                    if current.get('status') == 'IDENTIFIED':
                        self.active_cash.update_status({
                            'id': int(opportunity_id),
                            'status': 'PREPARING_LOCAL',
                            'note': 'Verified direct-employer role; local application/proof package queued. No application has been submitted.'
                        })
                except Exception:
                    pass
            return job['id']
        offers = {x['id']: x for x in self.active_cash.snapshot().get('offers', [])}
        offer = offers.get(d['offer_id']) or {}
        pack_id = offer.get('workflow_pack_id')
        if not pack_id:
            return None
        price = f"${float(d.get('expected_value') or 0):.0f}" if float(d.get('expected_value') or 0) > 0 else str(offer.get('typical_price') or 'Use offer registry range')
        job = self.automation.enqueue(pack_id, {
            'buyer': d['buyer_name'], 'need': d['need_statement'], 'price': price,
            'source': source_url or _text(contact.get('reference'), 1000) or 'Verified public buyer-scout evidence',
        }, [], priority=95, idempotency_key=f'buyer-scout-pack:{fingerprint}')
        with self.lock, closing(self.db()) as c, c:
            c.execute('UPDATE buyer_scout_candidates SET pack_job_id=?,updated_at=? WHERE fingerprint=?', (job['id'], utcnow(), fingerprint))
        if opportunity_id:
            try:
                current = self.active_cash.get(int(opportunity_id))
                if current.get('status') == 'IDENTIFIED':
                    self.active_cash.update_status({'id': int(opportunity_id), 'status': 'PREPARING_LOCAL', 'note': 'Buyer-scout verified opportunity; buyer-specific local package queued. No outreach has been sent.'})
            except Exception:
                pass
        return job['id']

    def import_run(self, scout_id: str, mission_id: str):
        shortlist = self._read_shortlist(mission_id)
        with self.lock, closing(self.db()) as c:
            run = c.execute('SELECT * FROM buyer_scout_runs WHERE id=?', (scout_id,)).fetchone()
        if not run:
            raise BuyerScoutError('buyer scout run not found')
        imported_to_active_cash = 0
        for bucket in ('qualified', 'watchlist', 'skips'):
            for candidate in shortlist[bucket]:
                fp = self._upsert_candidate(scout_id, candidate)
                if bucket == 'qualified':
                    _, created = self._ensure_cash_opportunity(fp)
                    imported_to_active_cash += int(created)
        prepared_job_ids = []
        for candidate in shortlist['qualified'][:max(0, int(run['auto_prepare_count'] or 0))]:
            job_id = self._prepare_candidate(candidate['fingerprint'])
            if job_id:
                prepared_job_ids.append(job_id)
        now = utcnow()
        counts = dict(shortlist['counts'])
        counts['imported_to_active_cash'] = imported_to_active_cash
        counts['auto_prepared'] = len(prepared_job_ids)
        with self.lock, closing(self.db()) as c, c:
            c.execute('UPDATE buyer_scout_runs SET mission_id=?,state=?,counts_json=?,error=?,imported_at=?,updated_at=? WHERE id=?',
                      (mission_id, 'IMPORTED', json.dumps(counts, sort_keys=True), '', now, now, scout_id))
        return {'scout_id': scout_id, 'mission_id': mission_id, 'counts': counts, 'prepared_job_ids': prepared_job_ids, 'policy_hash': shortlist['policy_hash']}

    def _reconcile(self):
        snap = self.automation.snapshot(job_limit=300)
        jobs = snap.get('jobs') or []
        self._ensure_runs_from_jobs(jobs)
        by_job = {x.get('id'): x for x in jobs}
        with self.lock, closing(self.db()) as c:
            runs = [dict(x) for x in c.execute('SELECT * FROM buyer_scout_runs ORDER BY created_at DESC')]
        for run in runs:
            job = by_job.get(run['job_id'])
            if not job:
                continue
            mission_id = job.get('mission_id') or run.get('mission_id')
            state = job.get('state') or run.get('state')
            if run.get('imported_at'):
                continue
            with self.lock, closing(self.db()) as c, c:
                c.execute('UPDATE buyer_scout_runs SET mission_id=?,state=?,updated_at=? WHERE id=?', (mission_id, state, utcnow(), run['id']))
            if mission_id and state in {'WAITING_HUMAN', 'COMPLETE'}:
                try:
                    self.import_run(run['id'], mission_id)
                except Exception as exc:
                    with self.lock, closing(self.db()) as c, c:
                        c.execute('UPDATE buyer_scout_runs SET state=?,error=?,updated_at=? WHERE id=?', ('NEEDS_ATTENTION', _text(exc, 2000), utcnow(), run['id']))
        latest_jobs = self.automation.snapshot(job_limit=300).get('jobs') or []
        job_map = {x.get('id'): x for x in latest_jobs}
        with closing(self.db()) as c:
            pack_rows = [dict(x) for x in c.execute(
                'SELECT fingerprint,opportunity_id,pack_job_id FROM buyer_scout_candidates WHERE opportunity_id IS NOT NULL AND pack_job_id IS NOT NULL'
            )]
        for candidate in pack_rows:
            job = job_map.get(candidate.get('pack_job_id'))
            try:
                opp = self.active_cash.get(int(candidate['opportunity_id']))
            except Exception:
                continue

            # Manual/host recovery may create a new application-pack job after an older
            # child failed. Adopt the newest successful/review-ready job for the exact
            # source URL so the opportunity does not remain stuck on a stale failed id.
            if not job or job.get('state') not in {'WAITING_HUMAN', 'COMPLETE'}:
                source_url = str(opp.get('source_url') or '').strip()
                matches = []
                if source_url:
                    for candidate_job in latest_jobs:
                        if str(candidate_job.get('pack_id') or '') != 'direct_employer_application_pack':
                            continue
                        if str(candidate_job.get('state') or '') not in {'WAITING_HUMAN', 'COMPLETE'}:
                            continue
                        try:
                            params = json.loads(candidate_job.get('params_json') or '{}')
                        except Exception:
                            params = {}
                        if source_url in {
                            str(params.get('source_url') or '').strip(),
                            str(params.get('application_url') or '').strip(),
                        }:
                            matches.append(candidate_job)
                if matches:
                    matches.sort(key=lambda x: str(x.get('updated_at') or ''), reverse=True)
                    job = matches[0]
                    with self.lock, closing(self.db()) as c, c:
                        c.execute(
                            'UPDATE buyer_scout_candidates SET pack_job_id=?,updated_at=? WHERE fingerprint=?',
                            (job.get('id'), utcnow(), candidate['fingerprint'])
                        )

            if job and job.get('state') in {'WAITING_HUMAN', 'COMPLETE'}:
                try:
                    if opp.get('status') == 'PREPARING_LOCAL':
                        self.active_cash.update_status({
                            'id': int(candidate['opportunity_id']),
                            'status': 'DRAFT_READY',
                            'note': 'Buyer-specific local package reached the human review gate. No outreach has been sent.'
                        })
                except Exception:
                    pass
                continue

            # Bounded automatic recovery: failed/cancelled local package jobs get up to
            # two fresh retries. _prepare_candidate uses unique retry idempotency keys.
            if job and str(job.get('state') or '') in {'FAILED','CANCELLED','SKIPPED'}:
                try:
                    self._prepare_candidate(candidate['fingerprint'])
                except Exception:
                    pass
    def _run_public(self, row: Dict[str, Any]):
        row = dict(row)
        row['counts'] = self._parse_json(row.pop('counts_json', '{}'), {})
        return row

    def snapshot(self):
        self._reconcile()
        with closing(self.db()) as c:
            runs = [self._run_public(dict(x)) for x in c.execute('SELECT * FROM buyer_scout_runs ORDER BY created_at DESC LIMIT 100')]
            rows = [dict(x) for x in c.execute('SELECT * FROM buyer_scout_candidates ORDER BY cash_fit_score DESC,updated_at DESC LIMIT 250')]
        candidates = []
        for row in rows:
            row['public_contact'] = self._parse_json(row.pop('public_contact_json'), {})
            row['sources'] = self._parse_json(row.pop('sources_json'), [])
            row['verification'] = self._parse_json(row.pop('verification_json'), {})
            candidates.append(row)
        automation = self.automation.snapshot(job_limit=300)
        schedules = [x for x in automation.get('schedules') or [] if x.get('pack_id') == 'active_cash_buyer_scout']
        qualified = [x for x in candidates if x.get('classification') == 'Qualified']
        active_runs = sum(str(x.get('state') or '') in {'QUEUED','STARTING','RUNNING','WAITING_HUMAN'} for x in runs)
        imported_buyers = sum(bool(x.get('opportunity_id')) for x in qualified)
        return {
            'version': '0.50',
            'live_research': self.live_research,
            'live_available': self.live_research,
            'runs': runs,
            'candidates': candidates,
            'qualified': qualified,
            'schedules': schedules,
            'summary': {
                'runs': len(runs),
                'qualified': len(qualified),
                'watchlist': sum(x.get('classification') == 'Watchlist' for x in candidates),
                'auto_prepared': sum(bool(x.get('pack_job_id')) for x in qualified),
                'active_schedules': sum(bool(x.get('enabled')) for x in schedules),
                'scheduled': sum(bool(x.get('enabled')) for x in schedules),
                'active_runs': active_runs,
                'imported_buyers': imported_buyers,
            },
            'truth_boundary': 'The buyer scout may research public sources and prepare local packs. It never sends outreach, accepts jobs, invoices, charges, or proves payment. Host import requires source-backed need, public professional contact, allowed offer fit, and adversarial verification.',
        }