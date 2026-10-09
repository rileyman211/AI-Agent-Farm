from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from .state import utcnow
from .scouting import ProspectFinderPolicy, ScoutError


class RevenueError(ValueError):
    pass


class ClosingConnection(sqlite3.Connection):
    def __exit__(self, exc_type, exc, tb):
        try:
            return super().__exit__(exc_type, exc, tb)
        finally:
            self.close()


class PriceMarketingRevenueOS:
    """Host-owned prospect CRM + qualification layer.

    It never fetches prospect facts itself. Unknown values stay unknown until supplied or
    researched by a mission. Qualification is a sales-screening heuristic, not a claim of fact.
    """

    AUTO_STAGES = {'NEW','QUALIFIED','RESEARCHING','REVIEW','READY_TO_VISIT','NEEDS_ATTENTION'}
    MANUAL_STAGES = {'CONTACTED','INTERESTED','FOLLOW_UP','CLIENT','NOT_A_FIT'}

    def __init__(self, db_path: Path, config_path: Path, automation, store, *, scout_config_path: Path | None = None, runs_dir: Path | None = None, live_research: bool = False):
        self.db_path = db_path
        self.config_path = config_path
        self.automation = automation
        self.store = store
        self.config = json.loads(config_path.read_text(encoding='utf-8'))
        self.runs_dir = Path(runs_dir) if runs_dir else None
        self.live_research = bool(live_research)
        self.scout_policy = ProspectFinderPolicy(scout_config_path) if scout_config_path else None
        self.conversion_learning_provider = None
        self._init_db()

    def _connect(self):
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(self.db_path, timeout=10, factory=ClosingConnection)
        con.row_factory = sqlite3.Row
        con.execute('PRAGMA journal_mode=WAL')
        con.execute('PRAGMA synchronous=FULL')
        return con

    def _init_db(self):
        with self._connect() as con:
            con.executescript('''
            CREATE TABLE IF NOT EXISTS prospects (
              id TEXT PRIMARY KEY,
              business_name TEXT NOT NULL,
              category TEXT,
              city TEXT,
              website_status TEXT NOT NULL DEFAULT 'unknown',
              logo_status TEXT NOT NULL DEFAULT 'unknown',
              google_presence TEXT NOT NULL DEFAULT 'unknown',
              review_count INTEGER,
              rating REAL,
              current_photos TEXT NOT NULL DEFAULT 'unknown',
              average_ticket REAL,
              notes TEXT,
              source_urls_json TEXT NOT NULL DEFAULT '[]',
              decision_maker TEXT,
              contact_email TEXT,
              contact_phone TEXT,
              qualification_json TEXT NOT NULL,
              recommended_package_id TEXT,
              crm_stage TEXT NOT NULL,
              automation_job_id TEXT,
              mission_id TEXT,
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL,
              last_contact_at TEXT,
              follow_up_at TEXT
            );
            CREATE INDEX IF NOT EXISTS prospects_stage ON prospects(crm_stage, updated_at DESC);
            CREATE TABLE IF NOT EXISTS crm_events (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              ts TEXT NOT NULL,
              prospect_id TEXT NOT NULL,
              kind TEXT NOT NULL,
              message TEXT NOT NULL,
              meta_json TEXT NOT NULL DEFAULT '{}'
            );
            CREATE TABLE IF NOT EXISTS scout_runs (
              id TEXT PRIMARY KEY, job_id TEXT UNIQUE NOT NULL, mission_id TEXT, area TEXT NOT NULL,
              requested_count INTEGER NOT NULL, auto_prepare_count INTEGER NOT NULL DEFAULT 0,
              state TEXT NOT NULL, imported_at TEXT, counts_json TEXT NOT NULL DEFAULT '{}',
              error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS scout_runs_state ON scout_runs(state, updated_at DESC);
            CREATE TABLE IF NOT EXISTS price_marketing_refill_state (
              id INTEGER PRIMARY KEY CHECK(id=1),
              last_tick_at TEXT,
              last_status TEXT NOT NULL DEFAULT 'NEVER_RUN',
              last_reason TEXT NOT NULL DEFAULT '',
              last_decision_key TEXT NOT NULL DEFAULT '',
              last_action_at TEXT,
              last_error_at TEXT,
              last_scout_id TEXT,
              detail_json TEXT NOT NULL DEFAULT '{}'
            );
            INSERT OR IGNORE INTO price_marketing_refill_state(id) VALUES(1);
            ''')
            self._ensure_columns(con)
            refill_cols = {r['name'] for r in con.execute('PRAGMA table_info(price_marketing_refill_state)').fetchall()}
            if 'last_error_at' not in refill_cols:
                con.execute('ALTER TABLE price_marketing_refill_state ADD COLUMN last_error_at TEXT')

    def _ensure_columns(self, con):
        existing = {r['name'] for r in con.execute('PRAGMA table_info(prospects)').fetchall()}
        cols = {
            'address': 'TEXT', 'website_url': 'TEXT', 'public_email': 'TEXT', 'business_status': 'TEXT',
            'lead_classification': 'TEXT', 'marketing_need_score': 'REAL', 'first_project': 'TEXT',
            'spec_asset': 'TEXT', 'pitch_angle': 'TEXT', 'route_group': 'TEXT',
            'verified_strengths_json': "TEXT NOT NULL DEFAULT '[]'", 'verified_gaps_json': "TEXT NOT NULL DEFAULT '[]'",
            'scout_sources_json': "TEXT NOT NULL DEFAULT '[]'", 'second_pass_json': "TEXT NOT NULL DEFAULT '{}'",
            'source_scout_mission_id': 'TEXT', 'scout_fingerprint': 'TEXT', 'scout_policy_hash': 'TEXT',
            'last_visit_at': 'TEXT', 'last_visit_outcome': 'TEXT', 'visit_count': 'INTEGER NOT NULL DEFAULT 0',
            'last_visit_note': 'TEXT',
            'conversion_segment': "TEXT NOT NULL DEFAULT ''",
            'conversion_offer_id': "TEXT NOT NULL DEFAULT ''",
            'conversion_fit_evidence': "TEXT NOT NULL DEFAULT ''",
            'conversion_learning_status': "TEXT NOT NULL DEFAULT ''",
            'adaptive_ranking_lane': "TEXT NOT NULL DEFAULT ''",
            'adaptive_scout_score': 'REAL'
        }
        for name, ddl in cols.items():
            if name not in existing:
                con.execute(f'ALTER TABLE prospects ADD COLUMN {name} {ddl}')
        con.execute('CREATE INDEX IF NOT EXISTS prospects_scout_fingerprint ON prospects(scout_fingerprint)')

    def set_conversion_learning_provider(self, provider):
        if provider is not None and not callable(provider):
            raise RevenueError('conversion learning provider must be callable')
        self.conversion_learning_provider = provider

    def _conversion_learning_snapshot(self):
        if self.conversion_learning_provider is None:
            return None
        try:
            snap = self.conversion_learning_provider()
            if not isinstance(snap, dict):
                raise ValueError('conversion learner returned a non-object snapshot')
            return snap
        except Exception as exc:
            self.store.event('SCOUT', f'conversion learning unavailable; Price Marketing auto-prep paused: {str(exc)[:300]}')
            return {
                'next_batch': {'status': 'LEARNING_UNAVAILABLE', 'max_new_drafts': 0},
                'priority_segments': [],
                'priority_offers': [],
                'suppressed_segments': [],
                'adaptive_ranking': {'mode': 'FAIL_CLOSED', 'exploration_share': 0.25},
            }

    def _refill_config(self) -> Dict[str, Any]:
        if not self.scout_policy:
            return {}
        raw = self.scout_policy.config.get('autonomous_refill') or {}
        return raw if isinstance(raw, dict) else {}

    def _read_refill_state(self) -> Dict[str, Any]:
        with self._connect() as con:
            row = con.execute('SELECT * FROM price_marketing_refill_state WHERE id=1').fetchone()
        if not row:
            return {'last_status': 'NEVER_RUN', 'detail': {}}
        out = dict(row)
        try:
            out['detail'] = json.loads(out.pop('detail_json') or '{}')
        except Exception:
            out['detail'] = {}
        out.pop('id', None)
        return out

    def _write_refill_state(
        self,
        status: str,
        reason: str,
        *,
        detail: Dict[str, Any] | None = None,
        decision_key: str | None = None,
        scout_id: str | None = None,
        touch_action: bool = False,
    ) -> Dict[str, Any]:
        now = utcnow()
        with self._connect() as con:
            current = con.execute('SELECT * FROM price_marketing_refill_state WHERE id=1').fetchone()
            current = dict(current) if current else {}
            last_decision_key = current.get('last_decision_key') or ''
            last_action_at = current.get('last_action_at')
            last_error_at = current.get('last_error_at')
            last_scout_id = current.get('last_scout_id')
            if decision_key is not None:
                last_decision_key = str(decision_key)
            if touch_action:
                last_action_at = now
            if str(status or '') == 'ERROR':
                last_error_at = now
            elif touch_action and decision_key is not None:
                last_error_at = None
            if scout_id is not None:
                last_scout_id = str(scout_id)
            con.execute(
                '''INSERT INTO price_marketing_refill_state(
                     id,last_tick_at,last_status,last_reason,last_decision_key,last_action_at,last_error_at,last_scout_id,detail_json
                   ) VALUES(1,?,?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET
                     last_tick_at=excluded.last_tick_at,last_status=excluded.last_status,last_reason=excluded.last_reason,
                     last_decision_key=excluded.last_decision_key,last_action_at=excluded.last_action_at,
                     last_error_at=excluded.last_error_at,last_scout_id=excluded.last_scout_id,detail_json=excluded.detail_json''',
                (
                    now,
                    str(status or '')[:100],
                    str(reason or '')[:1000],
                    last_decision_key,
                    last_action_at,
                    last_error_at,
                    last_scout_id,
                    json.dumps(detail or {}, sort_keys=True),
                ),
            )
        return self.refill_snapshot()

    @staticmethod
    def _refill_decision_key(learning: Dict[str, Any]) -> str:
        next_batch = learning.get('next_batch') or {}
        payload = {
            'status': str(next_batch.get('status') or ''),
            'unapproved_review_backlog': int(next_batch.get('unapproved_review_backlog') or 0),
            'backlog_cap': int(next_batch.get('backlog_cap') or 0),
            'max_new_drafts': int(next_batch.get('max_new_drafts') or 0),
            'priority_segments': sorted(str(x) for x in (learning.get('priority_segments') or [])),
            'priority_offers': sorted(str(x) for x in (learning.get('priority_offers') or [])),
            'suppressed_segments': sorted(str(x) for x in (learning.get('suppressed_segments') or [])),
        }
        return hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(',', ':')).encode('utf-8')
        ).hexdigest()[:24]

    def _open_refill_scouts(self) -> List[Dict[str, Any]]:
        terminal = {'FAILED', 'PAUSED', 'CANCELLED', 'IMPORTED', 'NEEDS_ATTENTION'}
        rows = self.scout_runs(limit=100)
        return [
            row for row in rows
            if not row.get('imported_at') and str(row.get('state') or '').upper() not in terminal
        ]

    def _eligible_refill_prospects(self) -> List[Dict[str, Any]]:
        with self._connect() as con:
            rows = con.execute(
                '''SELECT * FROM prospects
                   WHERE crm_stage='QUALIFIED'
                     AND COALESCE(lead_classification,'')='Strong Lead'
                     AND automation_job_id IS NULL
                   ORDER BY COALESCE(adaptive_scout_score,marketing_need_score,0) DESC,
                            COALESCE(marketing_need_score,0) DESC,
                            business_name ASC
                   LIMIT 100'''
            ).fetchall()
        return [self._row(row) for row in rows]

    def _stage_refill_assets(self, selected: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if not selected or not self.runs_dir:
            return []
        grouped: Dict[str, set[str]] = {}
        for p in selected:
            mission_id = str(p.get('source_scout_mission_id') or '').strip()
            fingerprint = str(p.get('scout_fingerprint') or '').strip()
            if mission_id and fingerprint:
                grouped.setdefault(mission_id, set()).add(fingerprint)
        if not grouped:
            return []
        from tools.price_asset_handoff import stage_shortlist
        results = []
        for mission_id, fingerprints in sorted(grouped.items()):
            path = self.runs_dir / mission_id / 'workspace' / 'output' / 'prospect_shortlist.json'
            if not path.is_file():
                results.append({
                    'mission_id': mission_id,
                    'status': 'SOURCE_SHORTLIST_MISSING',
                    'selected': len(fingerprints),
                })
                continue
            try:
                result = stage_shortlist(
                    path,
                    self.db_path,
                    self.db_path.parent / 'price_asset_handoff',
                    limit=min(20, len(fingerprints)),
                    allowed_fingerprints=fingerprints,
                )
                results.append({
                    'mission_id': mission_id,
                    'status': result.get('status'),
                    'selected': len(fingerprints),
                    'staged': len(result.get('staged') or []),
                    'skipped': len(result.get('skipped') or []),
                })
            except Exception as exc:
                results.append({
                    'mission_id': mission_id,
                    'status': 'STAGING_FAILED',
                    'selected': len(fingerprints),
                    'error': str(exc)[:300],
                })
        return results

    def _fresh_refill_categories(self, learning: Dict[str, Any], cfg: Dict[str, Any]) -> str:
        mapping = cfg.get('segment_categories') or {}
        categories = []
        for segment in learning.get('priority_segments') or []:
            value = str(mapping.get(str(segment)) or '').strip()
            if value and value not in categories:
                categories.append(value)
        if categories:
            return ', '.join(categories)[:600]
        return str(
            cfg.get('default_categories')
            or 'restaurants, catering, local services, auto repair, contractors, local retail'
        )[:600]

    def refill_snapshot(self) -> Dict[str, Any]:
        cfg = self._refill_config()
        state = self._read_refill_state()
        try:
            eligible_count = len(self._eligible_refill_prospects())
        except Exception:
            eligible_count = 0
        try:
            open_scouts = self._open_refill_scouts()
        except Exception:
            open_scouts = []
        return {
            'version': 1,
            'enabled': bool(cfg.get('enabled', False)),
            'live_research_available': self.live_research,
            'check_interval_seconds': max(15, int(cfg.get('check_interval_seconds') or 60)),
            'min_hours_between_fresh_scouts': max(1, int(cfg.get('min_hours_between_fresh_scouts') or 12)),
            'eligible_existing_strong_leads': eligible_count,
            'open_scouts': [
                {
                    'id': row.get('id'),
                    'job_id': row.get('job_id'),
                    'state': row.get('state'),
                    'area': row.get('area'),
                    'created_at': row.get('created_at'),
                }
                for row in open_scouts[:10]
            ],
            'state': state,
            'truth_boundary': (
                'Autonomous refill may reuse verified Strong Leads or start one bounded research scout. '
                'It never authorizes external email, publication, spending, purchases, applications, or contracts.'
            ),
        }

    def autonomous_refill_tick(self) -> Dict[str, Any]:
        cfg = self._refill_config()
        if not bool(cfg.get('enabled', False)):
            return self._write_refill_state('DISABLED', 'Autonomous refill is disabled by configuration.')

        learning = self._conversion_learning_snapshot()
        if not learning:
            return self._write_refill_state(
                'HOLD_NO_LEARNING_PROVIDER',
                'Conversion learning is not connected; fail closed.',
            )

        next_batch = learning.get('next_batch') or {}
        status = str(next_batch.get('status') or '')
        try:
            capacity = max(0, int(next_batch.get('max_new_drafts') or 0))
        except Exception:
            capacity = 0
        if status in {'PAUSED_REVIEW_BACKLOG', 'LEARNING_UNAVAILABLE'} or capacity <= 0:
            return self._write_refill_state(
                'PAUSED_REVIEW_BACKLOG' if status == 'PAUSED_REVIEW_BACKLOG' else 'HOLD_NO_CAPACITY',
                'No Price Marketing acquisition capacity is currently available.',
                detail={
                    'learning_status': status,
                    'max_new_drafts': capacity,
                    'unapproved_review_backlog': int(next_batch.get('unapproved_review_backlog') or 0),
                    'backlog_cap': int(next_batch.get('backlog_cap') or 0),
                },
            )

        decision_key = self._refill_decision_key(learning)
        prior = self._read_refill_state()
        if str(prior.get('last_decision_key') or '') == decision_key:
            return self._write_refill_state(
                'NO_CHANGE_ALREADY_ACTED',
                'This exact conversion-learning capacity state already produced one refill action.',
                detail={'decision_key': decision_key, 'max_new_drafts': capacity},
            )

        retry_minutes = max(5, int(cfg.get('error_retry_minutes') or 30))
        if prior.get('last_error_at'):
            prior_dt = self._parse_iso(prior.get('last_error_at'))
            if prior_dt and datetime.now(timezone.utc) < prior_dt + timedelta(minutes=retry_minutes):
                return self._write_refill_state(
                    'HOLD_ERROR_RETRY_COOLDOWN',
                    'The previous refill attempt failed; bounded retry cooldown is still active.',
                    detail={'retry_minutes': retry_minutes, 'decision_key': decision_key},
                )

        open_scouts = self._open_refill_scouts()
        if open_scouts:
            return self._write_refill_state(
                'HOLD_SCOUT_ALREADY_OPEN',
                'A Price Marketing scout is already unresolved; no duplicate scout or refill action was started.',
                detail={
                    'decision_key': decision_key,
                    'open_scout_ids': [x.get('id') for x in open_scouts[:10]],
                    'max_new_drafts': capacity,
                },
            )

        existing = self._eligible_refill_prospects()
        selected, plan = self._select_scout_preparation(existing, capacity, learning)
        if selected:
            prepared = []
            failures = []
            prepared_prospects = []
            for p in selected:
                try:
                    job = self.enqueue(p['id'], priority=80)['job']
                    prepared.append(str(job.get('id') or ''))
                    prepared_prospects.append(self.get(p['id']))
                except Exception as exc:
                    failures.append({
                        'prospect_id': p.get('id'),
                        'business_name': p.get('business_name'),
                        'error': str(exc)[:300],
                    })
            if prepared:
                asset_results = self._stage_refill_assets(prepared_prospects)
                detail = {
                    'decision_key': decision_key,
                    'selection_plan': plan,
                    'prepared_job_ids': prepared,
                    'failures': failures,
                    'asset_handoff': asset_results,
                }
                self.store.event(
                    'SCOUT_REFILL',
                    f'Autonomous refill reused {len(prepared)} existing verified Strong Lead(s)',
                    prepared=len(prepared),
                    decision_key=decision_key,
                )
                return self._write_refill_state(
                    'PREPARED_EXISTING',
                    'Reused verified Strong Leads before fresh discovery.',
                    detail=detail,
                    decision_key=decision_key,
                    touch_action=True,
                )
            return self._write_refill_state(
                'ERROR',
                'Existing Strong Leads were selected but every preparation attempt failed.',
                detail={'decision_key': decision_key, 'selection_plan': plan, 'failures': failures},
                touch_action=True,
            )

        if not self.live_research:
            return self._write_refill_state(
                'HOLD_NO_LIVE_RESEARCH',
                'No reusable Strong Lead exists and live research is unavailable.',
                detail={'decision_key': decision_key, 'max_new_drafts': capacity},
            )

        min_hours = max(1, int(cfg.get('min_hours_between_fresh_scouts') or 12))
        recent = self.scout_runs(limit=1)
        if recent:
            last_dt = self._parse_iso(recent[0].get('created_at'))
            if last_dt:
                next_allowed = last_dt + timedelta(hours=min_hours)
                if datetime.now(timezone.utc) < next_allowed:
                    return self._write_refill_state(
                        'HOLD_FRESH_SCOUT_COOLDOWN',
                        'No reusable Strong Lead exists, but the fresh-scout cooldown is still active.',
                        detail={
                            'decision_key': decision_key,
                            'last_scout_id': recent[0].get('id'),
                            'next_fresh_scout_after': next_allowed.isoformat().replace('+00:00', 'Z'),
                            'min_hours_between_fresh_scouts': min_hours,
                        },
                    )

        quantity = max(1, min(
            self.scout_policy.max_quantity if self.scout_policy else 50,
            int(cfg.get('fresh_scout_quantity') or 12),
        ))
        categories = self._fresh_refill_categories(learning, cfg)
        try:
            scout = self.start_scout(
                self.scout_policy.config.get('default_area') if self.scout_policy else 'Pinellas County, FL',
                quantity,
                categories,
                capacity,
                priority=90,
            )
        except Exception as exc:
            return self._write_refill_state(
                'ERROR',
                'Fresh refill scout could not be started.',
                detail={'decision_key': decision_key, 'error': str(exc)[:500]},
                touch_action=True,
            )

        self.store.event(
            'SCOUT_REFILL',
            'Autonomous refill started one bounded Price Marketing scout',
            scout_run_id=scout.get('id'),
            decision_key=decision_key,
            requested_count=quantity,
            auto_prepare_count=capacity,
        )
        return self._write_refill_state(
            'STARTED_FRESH_SCOUT',
            'No reusable Strong Lead was available, so one bounded fresh scout was started.',
            detail={
                'decision_key': decision_key,
                'scout_id': scout.get('id'),
                'job_id': scout.get('job_id'),
                'quantity': quantity,
                'categories': categories,
                'auto_prepare_count': capacity,
            },
            decision_key=decision_key,
            scout_id=scout.get('id'),
            touch_action=True,
        )

    @staticmethod
    def _conversion_rank_meta(prospect: Dict[str, Any], learning: Dict[str, Any] | None):
        base = float(prospect.get('marketing_need_score') or 0)
        if not learning:
            return {'lane': 'BASELINE', 'adjustment': 0, 'score': base, 'reason': 'NO_LEARNING_PROVIDER'}

        status = str(prospect.get('conversion_learning_status') or '')
        segment = str(prospect.get('conversion_segment') or '')
        offer_id = str(prospect.get('conversion_offer_id') or '')
        ranking = learning.get('adaptive_ranking') or {}
        if status != 'SUPPORTED' or not segment or not offer_id:
            return {'lane': 'EXPLORE', 'adjustment': 0, 'score': base, 'reason': 'UNCLASSIFIED_EXPLORATION'}

        priority_segments = set(learning.get('priority_segments') or [])
        priority_offers = set(learning.get('priority_offers') or [])
        suppressed_segments = set(learning.get('suppressed_segments') or [])
        segment_bonus = int(ranking.get('qualified_segment_bonus') or 4)
        offer_bonus = int(ranking.get('qualified_offer_bonus') or 2)
        suppress_penalty = abs(int(ranking.get('suppressed_segment_penalty') or 4))

        if segment in suppressed_segments:
            return {
                'lane': 'SUPPRESSED',
                'adjustment': -suppress_penalty,
                'score': base - suppress_penalty,
                'reason': 'SUPPRESSED_SEGMENT',
            }

        adjustment = 0
        reasons = []
        if segment in priority_segments:
            adjustment += segment_bonus
            reasons.append('QUALIFIED_SEGMENT')
        if offer_id in priority_offers:
            adjustment += offer_bonus
            reasons.append('QUALIFIED_OFFER')
        return {
            'lane': 'EXPLOIT' if reasons else 'EXPLORE',
            'adjustment': adjustment,
            'score': base + adjustment,
            'reason': '+'.join(reasons) if reasons else 'UNPROVEN_SUPPORTED_PAIR',
        }

    def _select_scout_preparation(self, prospects: List[Dict[str, Any]], limit: int, learning: Dict[str, Any] | None):
        limit = max(0, int(limit or 0))
        enriched = []
        for p in prospects:
            meta = self._conversion_rank_meta(p, learning)
            enriched.append((p, meta))
            try:
                with self._connect() as con:
                    con.execute(
                        'UPDATE prospects SET adaptive_ranking_lane=?,adaptive_scout_score=?,updated_at=? WHERE id=?',
                        (meta['lane'], float(meta['score']), utcnow(), p['id']),
                    )
            except Exception:
                pass

        enriched.sort(key=lambda x: (-float(x[1]['score']), -float(x[0].get('marketing_need_score') or 0), x[0].get('business_name') or ''))
        if limit <= 0:
            return [], {
                'mode': 'PAUSED',
                'requested_slots': 0,
                'exploit_slots': 0,
                'exploration_slots': 0,
                'selected': [],
            }

        if not learning:
            selected = [p for p, _ in enriched[:limit]]
            return selected, {
                'mode': 'BASELINE_NO_LEARNING_PROVIDER',
                'requested_slots': limit,
                'exploit_slots': 0,
                'exploration_slots': len(selected),
                'selected': [p.get('id') for p in selected],
            }

        exploit_pool = [(p, m) for p, m in enriched if m['lane'] == 'EXPLOIT']
        explore_pool = [(p, m) for p, m in enriched if m['lane'] == 'EXPLORE']
        suppressed_count = sum(1 for _, m in enriched if m['lane'] == 'SUPPRESSED')
        share = min(0.5, max(0.0, float((learning.get('adaptive_ranking') or {}).get('exploration_share') or 0.25)))

        if exploit_pool:
            exploration_target = 0 if limit == 1 else max(1, int(round(limit * share)))
            exploration_target = min(limit, exploration_target, len(explore_pool))
            exploit_target = min(limit - exploration_target, len(exploit_pool))
        else:
            exploit_target = 0
            exploration_target = min(limit, len(explore_pool))

        selected_pairs = exploit_pool[:exploit_target] + explore_pool[:exploration_target]
        if len(selected_pairs) < limit:
            chosen = {p.get('id') for p, _ in selected_pairs}
            backfill = [(p, m) for p, m in exploit_pool + explore_pool if p.get('id') not in chosen]
            selected_pairs += backfill[:limit - len(selected_pairs)]

        selected = [p for p, _ in selected_pairs]
        selected_meta = {p.get('id'): m for p, m in selected_pairs}
        return selected, {
            'mode': 'OUTCOME_INFORMED_WITH_EXPLORATION',
            'requested_slots': limit,
            'exploit_slots': sum(selected_meta.get(p.get('id'), {}).get('lane') == 'EXPLOIT' for p in selected),
            'exploration_slots': sum(selected_meta.get(p.get('id'), {}).get('lane') == 'EXPLORE' for p in selected),
            'suppressed_not_selected': suppressed_count,
            'selected': [
                {
                    'prospect_id': p.get('id'),
                    'business_name': p.get('business_name'),
                    'fingerprint': p.get('scout_fingerprint'),
                    **selected_meta.get(p.get('id'), {}),
                }
                for p in selected
            ],
        }

    @staticmethod
    def _norm_status(value: Any, allowed: set[str]) -> str:
        v = str(value or 'unknown').strip().lower().replace(' ', '_')
        return v if v in allowed else 'unknown'

    @staticmethod
    def _int_or_none(value):
        if value is None or value == '' or str(value).strip().lower() == 'unknown':
            return None
        try:
            n = int(float(value))
            return max(0, n)
        except Exception:
            return None

    @staticmethod
    def _float_or_none(value):
        if value is None or value == '' or str(value).strip().lower() == 'unknown':
            return None
        try:
            return float(value)
        except Exception:
            return None

    def qualify(self, data: Dict[str, Any]) -> Dict[str, Any]:
        website = self._norm_status(data.get('website_status'), {'none','poor','dated','good','unknown'})
        logo = self._norm_status(data.get('logo_status'), {'none','poor','good','unknown'})
        google = self._norm_status(data.get('google_presence'), {'none','weak','okay','strong','unknown'})
        photos = self._norm_status(data.get('current_photos'), {'yes','no','stale','unknown'})
        reviews = self._int_or_none(data.get('review_count'))
        rating = self._float_or_none(data.get('rating'))
        cfg = self.config.get('qualification', {})
        low_reviews = int(cfg.get('review_low_signal_below', 150))
        polished_floor = int(cfg.get('polished_review_floor', 300))
        polished_rating = float(cfg.get('polished_rating_floor', 4.2))

        score = 0.0
        reasons: List[str] = []
        unknowns: List[str] = []
        if website == 'none': score += 3; reasons.append('no known website')
        elif website == 'poor': score += 2; reasons.append('website appears materially weak')
        elif website == 'dated': score += 1.5; reasons.append('website appears dated')
        elif website == 'unknown': unknowns.append('website quality')

        if logo == 'none': score += 2; reasons.append('no known logo/brand mark')
        elif logo == 'poor': score += 1; reasons.append('logo/brand presentation appears weak')
        elif logo == 'unknown': unknowns.append('logo quality')

        if google == 'none': score += 3; reasons.append('no known Google presence')
        elif google == 'weak': score += 2; reasons.append('Google presence appears weak')
        elif google == 'okay': score += .75; reasons.append('Google presence may have room to improve')
        elif google == 'unknown': unknowns.append('Google presence')

        if reviews is None:
            unknowns.append('review count')
        elif reviews < 40:
            score += 2; reasons.append(f'low review count ({reviews})')
        elif reviews < low_reviews:
            score += 1; reasons.append(f'review count is still modest for the local market ({reviews})')

        if photos == 'no': score += 1; reasons.append('no current photos known')
        elif photos == 'stale': score += .75; reasons.append('photos appear stale')
        elif photos == 'unknown': unknowns.append('photo freshness')

        polished = (
            website == 'good' and logo == 'good' and google == 'strong' and photos == 'yes'
            and reviews is not None and reviews >= polished_floor
            and rating is not None and rating >= polished_rating
        )
        if polished:
            verdict = 'NOT_A_FIT'
            reasons = ['presence appears polished across website, logo, Google, photos, rating, and review volume']
        elif score > 0:
            verdict = 'QUALIFIED'
        else:
            verdict = 'RESEARCH_NEEDED' if unknowns else 'HOLD'

        # Package is a starting recommendation only; VECTOR can change it from evidence.
        if score >= 7:
            package_id = 'market_leader'
        elif score >= 4.5:
            package_id = 'growth_engine_suite'
        elif score >= 2:
            package_id = 'lead_generation_pro'
        else:
            package_id = 'brand_refresh'
        if verdict == 'NOT_A_FIT':
            package_id = None

        packages = {x['id']: x for x in self.config.get('packages', [])}
        return {
            'verdict': verdict,
            'score': round(score, 2),
            'reasons': reasons,
            'unknowns': sorted(set(unknowns)),
            'recommended_package_id': package_id,
            'recommended_package': packages.get(package_id) if package_id else None,
            'heuristic_only': True,
        }

    def add_prospect(self, data: Dict[str, Any]) -> Dict[str, Any]:
        name = str(data.get('business_name') or '').strip()
        if not name:
            raise RevenueError('business_name is required')
        if len(name) > 180:
            raise RevenueError('business_name is too long')
        website = self._norm_status(data.get('website_status'), {'none','poor','dated','good','unknown'})
        logo = self._norm_status(data.get('logo_status'), {'none','poor','good','unknown'})
        google = self._norm_status(data.get('google_presence'), {'none','weak','okay','strong','unknown'})
        photos = self._norm_status(data.get('current_photos'), {'yes','no','stale','unknown'})
        review_count = self._int_or_none(data.get('review_count'))
        rating = self._float_or_none(data.get('rating'))
        average_ticket = self._float_or_none(data.get('average_ticket'))
        normalized = dict(data, website_status=website, logo_status=logo, google_presence=google, current_photos=photos,
                          review_count=review_count, rating=rating, average_ticket=average_ticket)
        q = self.qualify(normalized)
        stage = 'NOT_A_FIT' if q['verdict'] == 'NOT_A_FIT' else ('QUALIFIED' if q['verdict'] == 'QUALIFIED' else 'NEW')
        pid = str(uuid.uuid4())
        now = utcnow()
        urls = data.get('source_urls') or []
        if not isinstance(urls, list): urls = []
        with self._connect() as con:
            con.execute('''INSERT INTO prospects(id,business_name,category,city,website_status,logo_status,google_presence,review_count,rating,current_photos,average_ticket,notes,source_urls_json,decision_maker,contact_email,contact_phone,qualification_json,recommended_package_id,crm_stage,created_at,updated_at)
                           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                        (pid, name, str(data.get('category') or 'unknown')[:120], str(data.get('city') or 'Pinellas County, FL')[:160], website, logo, google,
                         review_count, rating, photos, average_ticket, str(data.get('notes') or '')[:12000], json.dumps(urls[:20]),
                         str(data.get('decision_maker') or '')[:180] or None, str(data.get('contact_email') or '')[:240] or None, str(data.get('contact_phone') or '')[:80] or None,
                         json.dumps(q), q.get('recommended_package_id'), stage, now, now))
            self._event(con, pid, 'CREATED', f'Prospect created / {q["verdict"]}', {'qualification': q})
        self.store.event('REVENUE', f'{name} added to Price Marketing CRM / {stage}', prospect_id=pid)
        return self.get(pid)

    def _event(self, con, prospect_id, kind, message, meta=None):
        con.execute('INSERT INTO crm_events(ts,prospect_id,kind,message,meta_json) VALUES(?,?,?,?,?)',
                    (utcnow(), prospect_id, str(kind), str(message)[:2000], json.dumps(meta or {})))

    def get(self, prospect_id: str) -> Dict[str, Any]:
        with self._connect() as con:
            row = con.execute('SELECT * FROM prospects WHERE id=?', (prospect_id,)).fetchone()
            if not row: raise RevenueError('prospect not found')
            return self._row(row)

    def _row(self, row) -> Dict[str, Any]:
        d = dict(row)
        for key in ('source_urls_json','qualification_json','verified_strengths_json','verified_gaps_json','scout_sources_json','second_pass_json'):
            target = key[:-5] if key.endswith('_json') else key
            fallback = [] if key in {'source_urls_json','verified_strengths_json','verified_gaps_json','scout_sources_json'} else {}
            raw = d.get(key)
            try:
                d[target] = json.loads(raw) if raw else fallback
            except Exception:
                d[target] = fallback
            d.pop(key, None)
        return d

    def list(self, limit=250) -> List[Dict[str, Any]]:
        with self._connect() as con:
            return [self._row(r) for r in con.execute('SELECT * FROM prospects ORDER BY updated_at DESC LIMIT ?', (int(limit),)).fetchall()]

    def set_stage(self, prospect_id: str, stage: str, note: str = '') -> Dict[str, Any]:
        stage = str(stage or '').upper()
        allowed = set(self.config.get('crm_stages', []))
        if stage not in allowed:
            raise RevenueError('invalid CRM stage')
        with self._connect() as con:
            row = con.execute('SELECT * FROM prospects WHERE id=?', (prospect_id,)).fetchone()
            if not row: raise RevenueError('prospect not found')
            con.execute('UPDATE prospects SET crm_stage=?, updated_at=?, last_contact_at=CASE WHEN ? IN (\'CONTACTED\',\'INTERESTED\',\'FOLLOW_UP\',\'CLIENT\') THEN ? ELSE last_contact_at END WHERE id=?',
                        (stage, utcnow(), stage, utcnow(), prospect_id))
            self._event(con, prospect_id, 'STAGE', f'{row["crm_stage"]} -> {stage}', {'note': str(note or '')[:2000]})
        self.store.event('CRM', f'{row["business_name"]}: {row["crm_stage"]} -> {stage}', prospect_id=prospect_id)
        return self.get(prospect_id)

    @staticmethod
    def _parse_iso(value: str | None):
        if not value:
            return None
        try:
            dt = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except Exception:
            return None

    def set_follow_up(self, prospect_id: str, when_iso: str | None, note: str = '') -> Dict[str, Any]:
        p = self.get(prospect_id)
        if when_iso:
            dt = self._parse_iso(when_iso)
            if not dt:
                raise RevenueError('follow_up_at must be an ISO date/time')
            when = dt.isoformat().replace('+00:00','Z')
            stage = 'FOLLOW_UP'
        else:
            when = None
            stage = p.get('crm_stage') or 'CONTACTED'
        with self._connect() as con:
            con.execute('UPDATE prospects SET follow_up_at=?, crm_stage=?, updated_at=? WHERE id=?', (when, stage, utcnow(), prospect_id))
            self._event(con, prospect_id, 'FOLLOW_UP', f'Follow-up {"set for " + when if when else "cleared"}', {'note': str(note or '')[:2000]})
        self.store.event('CRM', f'{p["business_name"]}: follow-up {when or "cleared"}', prospect_id=prospect_id)
        return self.get(prospect_id)

    def log_visit(self, prospect_id: str, outcome: str, note: str = '', *, contact_name: str = '', contact_email: str = '', contact_phone: str = '', follow_up_at: str | None = None) -> Dict[str, Any]:
        p = self.get(prospect_id)
        outcome = str(outcome or '').strip().upper()
        mapping = {
            'OWNER_NOT_THERE': 'READY_TO_VISIT',
            'BUSY_RETURN_LATER': 'READY_TO_VISIT',
            'CONTACTED': 'CONTACTED',
            'INTERESTED': 'INTERESTED',
            'FOLLOW_UP': 'FOLLOW_UP',
            'CLIENT': 'CLIENT',
            'NOT_A_FIT': 'NOT_A_FIT',
        }
        if outcome not in mapping:
            raise RevenueError('invalid visit outcome')
        when = None
        if follow_up_at:
            dt = self._parse_iso(follow_up_at)
            if not dt:
                raise RevenueError('follow_up_at must be an ISO date/time')
            when = dt.isoformat().replace('+00:00','Z')
        stage = mapping[outcome]
        if stage == 'FOLLOW_UP' and not when:
            when = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat().replace('+00:00','Z')
        with self._connect() as con:
            con.execute("""UPDATE prospects SET crm_stage=?, last_visit_at=?, last_visit_outcome=?, visit_count=COALESCE(visit_count,0)+1, last_visit_note=?,
                           last_contact_at=?, follow_up_at=COALESCE(?,follow_up_at),
                           decision_maker=COALESCE(NULLIF(?,''),decision_maker), contact_email=COALESCE(NULLIF(?,''),contact_email), contact_phone=COALESCE(NULLIF(?,''),contact_phone), updated_at=? WHERE id=?""",
                        (stage, utcnow(), outcome, str(note or '')[:4000], utcnow(), when, str(contact_name or '')[:180], str(contact_email or '')[:240], str(contact_phone or '')[:80], utcnow(), prospect_id))
            self._event(con, prospect_id, 'VISIT', f'Visit outcome {outcome} -> {stage}', {'note': str(note or '')[:2000], 'follow_up_at': when})
        self.store.event('FIELD', f'{p["business_name"]}: {outcome} -> {stage}', prospect_id=prospect_id)
        return self.get(prospect_id)

    def revenue_inbox(self, missions: List[Dict[str, Any]] | None = None) -> Dict[str, Any]:
        prospects = self.list()
        now = datetime.now(timezone.utc)
        due_followups, upcoming_followups, ready, attention = [], [], [], []
        for p in prospects:
            if p.get('crm_stage') == 'READY_TO_VISIT':
                ready.append(p)
            if p.get('crm_stage') == 'NEEDS_ATTENTION':
                attention.append(p)
            fdt = self._parse_iso(p.get('follow_up_at'))
            if p.get('crm_stage') not in {'CLIENT','NOT_A_FIT'} and fdt:
                (due_followups if fdt <= now else upcoming_followups).append(p)
        ready.sort(key=lambda x: (-float(x.get('marketing_need_score') or (x.get('qualification') or {}).get('score') or 0), str(x.get('route_group') or x.get('city') or ''), x.get('business_name') or ''))
        due_followups.sort(key=lambda x: self._parse_iso(x.get('follow_up_at')) or now)
        upcoming_followups.sort(key=lambda x: self._parse_iso(x.get('follow_up_at')) or now)
        routes: Dict[str, List[Dict[str, Any]]] = {}
        for p in ready:
            route = str(p.get('route_group') or p.get('city') or 'UNASSIGNED').strip() or 'UNASSIGNED'
            routes.setdefault(route, []).append(p)
        route_groups = [
            {'route_group': k, 'prospects': v, 'count': len(v), 'top_need_score': max(float(x.get('marketing_need_score') or (x.get('qualification') or {}).get('score') or 0) for x in v)}
            for k,v in routes.items()
        ]
        route_groups.sort(key=lambda x: (-x['top_need_score'], x['route_group']))
        return {
            'generated_at': utcnow(),
            'review_count': sum(1 for p in prospects if p.get('crm_stage') == 'REVIEW'),
            'ready_to_visit': ready,
            'due_followups': due_followups,
            'upcoming_followups': upcoming_followups[:25],
            'needs_attention': attention,
            'route_groups': route_groups,
            'today_count': len(ready) + len(due_followups),
        }

    def batch_review(self, prospect_ids: List[str], decision: str, engine, note: str = '') -> Dict[str, Any]:
        if not isinstance(prospect_ids, list) or not prospect_ids:
            raise RevenueError('prospect_ids must contain at least one prospect')
        if len(prospect_ids) > 25:
            raise RevenueError('batch review is limited to 25 prospects')
        decision = str(decision or '').strip().upper()
        if decision not in {'APPROVE','REJECT'}:
            raise RevenueError('decision must be APPROVE or REJECT')
        results=[]
        for pid in prospect_ids:
            try:
                p=self.get(str(pid))
                mid=p.get('mission_id')
                if p.get('crm_stage') != 'REVIEW' or not mid:
                    raise RevenueError('prospect is not waiting in review')
                if decision == 'APPROVE':
                    m=engine.approve(mid, note=note or 'Commander approved Price Marketing sales pack from Revenue Inbox.')
                else:
                    m=engine.reject_approval(mid, note=note or 'Commander requested revisions from Revenue Inbox.')
                results.append({'prospect_id':pid,'business_name':p.get('business_name'),'mission_id':mid,'ok':True,'mission_status':m.get('status')})
            except Exception as exc:
                results.append({'prospect_id':pid,'ok':False,'error':str(exc)})
        return {'decision':decision,'results':results,'succeeded':sum(1 for x in results if x.get('ok')),'failed':sum(1 for x in results if not x.get('ok'))}

    def enqueue(self, prospect_id: str, inputs=None, priority=70) -> Dict[str, Any]:
        p = self.get(prospect_id)
        if p['crm_stage'] == 'NOT_A_FIT':
            raise RevenueError('prospect is marked NOT_A_FIT; change CRM stage before enqueueing')
        q = p.get('qualification') or {}
        package = q.get('recommended_package') or {}
        note_bits = [p.get('notes') or '', f"HOST QUALIFICATION: {q.get('verdict') or 'UNKNOWN'} (heuristic score {q.get('score') or 0})"]
        if package:
            note_bits.append(f"STARTING PACKAGE RECOMMENDATION: {package.get('name')} - ${package.get('price')}")
        if q.get('reasons'):
            note_bits.append('QUALIFICATION REASONS: ' + '; '.join(q.get('reasons') or []))
        params = {
            'business_name': p['business_name'], 'category': p.get('category') or 'unknown', 'city': p.get('city') or 'Pinellas County, FL',
            'website_status': p.get('website_status') or 'unknown', 'logo_status': p.get('logo_status') or 'unknown', 'google_presence': p.get('google_presence') or 'unknown',
            'review_count': 'unknown' if p.get('review_count') is None else str(p['review_count']),
            'rating': 'unknown' if p.get('rating') is None else str(p['rating']),
            'current_photos': p.get('current_photos') or 'unknown',
            'average_ticket': 'unknown' if p.get('average_ticket') is None else str(p['average_ticket']),
            'notes': '\n\n'.join(x for x in note_bits if x),
        }
        job = self.automation.enqueue('price_marketing_prospect', params, inputs or [], priority=int(priority))
        with self._connect() as con:
            con.execute('UPDATE prospects SET automation_job_id=?, crm_stage=\'RESEARCHING\', updated_at=? WHERE id=?', (job['id'], utcnow(), prospect_id))
            self._event(con, prospect_id, 'ENQUEUED', f'Revenue pack queued as {job["id"]}', {'job_id': job['id']})
        self.store.event('REVENUE', f'{p["business_name"]} queued for Price Marketing revenue pack', prospect_id=prospect_id, job_id=job['id'])
        return {'prospect': self.get(prospect_id), 'job': job}

    def start_scout(self, area: str, quantity: int = 30, categories: str = '', auto_prepare_count: int = 5, priority: int = 90) -> Dict[str, Any]:
        if not self.scout_policy:
            raise RevenueError('prospect finder policy is not configured')
        if not self.live_research:
            raise RevenueError('LIVE SCOUT requires an evidence-capable live research path: StarNet native web tools or direct Ollama with ULTRON bounded host web research; non-web modes are blocked to prevent fake prospects')
        learning = self._conversion_learning_snapshot()
        if learning is not None and str((learning.get('next_batch') or {}).get('status') or '') == 'PAUSED_REVIEW_BACKLOG':
            raise RevenueError('Price Marketing review backlog is full; review existing drafts/outcomes before starting another cold-acquisition scout')
        area = str(area or self.scout_policy.config.get('default_area') or 'Pinellas County, FL').strip()[:160]
        quantity = max(1, min(self.scout_policy.max_quantity, int(quantity or self.scout_policy.config.get('default_quantity', 30))))
        auto_prepare_count = max(0, min(20, int(auto_prepare_count or 0)))
        params = {
            'area': area,
            'quantity': str(quantity),
            'categories': str(categories or 'restaurants, automotive, contractors, local retail, local services')[:600],
            'auto_prepare_count': str(auto_prepare_count),
        }
        job = self.automation.enqueue('price_marketing_scout', params, [], priority=int(priority))
        sid = str(uuid.uuid4())
        now = utcnow()
        with self._connect() as con:
            con.execute('''INSERT INTO scout_runs(id,job_id,area,requested_count,auto_prepare_count,state,created_at,updated_at)
                           VALUES(?,?,?,?,?,'QUEUED',?,?)''', (sid, job['id'], area, quantity, auto_prepare_count, now, now))
        self.store.event('SCOUT', f'Price Marketing live scout queued for {area}', job_id=job['id'], scout_run_id=sid, requested_count=quantity)
        return self.get_scout_run(sid)

    def schedule_scout(self, area: str, quantity: int = 30, categories: str = '', auto_prepare_count: int = 5, interval_hours: int = 24, max_runs: int | None = None) -> Dict[str, Any]:
        if not self.scout_policy:
            raise RevenueError('prospect finder policy is not configured')
        if not self.live_research:
            raise RevenueError('scheduled LIVE SCOUT requires an evidence-capable live research path')
        learning = self._conversion_learning_snapshot()
        if learning is not None and str((learning.get('next_batch') or {}).get('status') or '') == 'PAUSED_REVIEW_BACKLOG':
            raise RevenueError('Price Marketing review backlog is full; do not arm another acquisition scout until review capacity reopens')
        area = str(area or self.scout_policy.config.get('default_area') or 'Pinellas County, FL').strip()[:160]
        quantity = max(1, min(self.scout_policy.max_quantity, int(quantity or 30)))
        auto_prepare_count = max(0, min(20, int(auto_prepare_count or 0)))
        interval_hours = max(1, min(24 * 30, int(interval_hours or 24)))
        params = {'area': area, 'quantity': str(quantity), 'categories': str(categories or 'restaurants, automotive, contractors, local retail, local services')[:600], 'auto_prepare_count': str(auto_prepare_count)}
        sched = self.automation.add_schedule(
            f'Price Marketing Live Scout — {area}', 'price_marketing_scout', params,
            kind='interval', interval_minutes=interval_hours * 60, enabled=True,
            max_runs=int(max_runs) if max_runs else None, overlap_policy='SKIP_IF_OPEN'
        )
        self.store.event('SCOUT_SCHEDULE', f'Live scout scheduled every {interval_hours}h for {area}', schedule_id=sched.get('id'), requested_count=quantity, auto_prepare_count=auto_prepare_count)
        return sched

    def get_scout_run(self, scout_id: str) -> Dict[str, Any]:
        with self._connect() as con:
            row = con.execute('SELECT * FROM scout_runs WHERE id=?', (scout_id,)).fetchone()
            if not row:
                raise RevenueError('scout run not found')
            return self._scout_row(row)

    def _scout_row(self, row) -> Dict[str, Any]:
        d = dict(row)
        try:
            d['counts'] = json.loads(d.pop('counts_json') or '{}')
        except Exception:
            d['counts'] = {}
        return d

    def scout_runs(self, limit=100) -> List[Dict[str, Any]]:
        with self._connect() as con:
            return [self._scout_row(r) for r in con.execute('SELECT * FROM scout_runs ORDER BY created_at DESC LIMIT ?', (int(limit),)).fetchall()]

    def _ensure_scout_rows_from_jobs(self, con, jobs: Dict[str, Dict[str, Any]]):
        for job in jobs.values():
            if job.get('pack_id') != 'price_marketing_scout':
                continue
            if con.execute('SELECT 1 FROM scout_runs WHERE job_id=?', (job.get('id'),)).fetchone():
                continue
            params = job.get('params') if isinstance(job.get('params'), dict) else None
            if params is None:
                try: params = json.loads(job.get('params_json') or '{}')
                except Exception: params = {}
            if not params:
                compiled = job.get('compiled') if isinstance(job.get('compiled'), dict) else None
                if compiled is None:
                    try: compiled = json.loads(job.get('compiled_json') or '{}')
                    except Exception: compiled = {}
                params = (compiled or {}).get('params') or {}
            area = str(params.get('area') or 'Pinellas County, FL')[:160]
            try:
                qty = max(1, min(self.scout_policy.max_quantity if self.scout_policy else 50, int(params.get('quantity') or 30)))
            except Exception:
                qty = 30
            try:
                auto = max(0, min(20, int(params.get('auto_prepare_count') or 0)))
            except Exception:
                auto = 0
            now = utcnow()
            con.execute('''INSERT INTO scout_runs(id,job_id,mission_id,area,requested_count,auto_prepare_count,state,created_at,updated_at)
                           VALUES(?,?,?,?,?,?,?,?,?)''',
                        (str(uuid.uuid4()), job.get('id'), job.get('mission_id'), area, qty, auto, str(job.get('state') or 'QUEUED'), now, now))

    def _load_shortlist(self, mission_id: str) -> Dict[str, Any]:
        if not self.runs_dir or not self.scout_policy:
            raise RevenueError('scout workspace reader is not configured')
        path = self.runs_dir / mission_id / 'workspace' / 'output' / 'prospect_shortlist.json'
        if not path.exists():
            raise RevenueError('scout output/prospect_shortlist.json is missing')
        if path.stat().st_size > 2_000_000:
            raise RevenueError('scout shortlist is unexpectedly large')
        try:
            payload = json.loads(path.read_text(encoding='utf-8'))
        except Exception as exc:
            raise RevenueError(f'scout shortlist is invalid JSON: {exc}') from exc
        return self.scout_policy.validate_shortlist(payload)

    @staticmethod
    def _scout_to_legacy_fields(candidate: Dict[str, Any]):
        website = candidate.get('website')
        website_blob = json.dumps(website).lower() if isinstance(website, dict) else str(website or '').lower()
        if 'no verified official website' in website_blob or 'no website' in website_blob:
            website_status = 'none'
        elif any(x in website_blob for x in ('dated','weak','poor','broken','difficult','confusing')):
            website_status = 'dated'
        elif any(x in website_blob for x in ('modern','strong','professional','good')):
            website_status = 'good'
        else:
            website_status = 'unknown'
        gaps = ' '.join(str(x).lower() for x in (candidate.get('verified_marketing_gaps') or []))
        logo_status = 'poor' if any(x in gaps for x in ('logo','branding','brand identity')) else 'unknown'
        google_status = 'weak' if any(x in gaps for x in ('google','maps','business profile','local discovery')) else 'unknown'
        photo_status = 'stale' if any(x in gaps for x in ('photo','photography','media')) else 'unknown'
        return website_status, logo_status, google_status, photo_status

    def _upsert_scout_candidate(self, candidate: Dict[str, Any], mission_id: str) -> tuple[str, bool]:
        if candidate.get('classification') not in {'Strong Lead', 'Possibility'}:
            return '', False
        website_status, logo_status, google_status, photo_status = self._scout_to_legacy_fields(candidate)
        contact = candidate.get('contact_information') if isinstance(candidate.get('contact_information'), dict) else {}
        google_profile = candidate.get('google_profile') if isinstance(candidate.get('google_profile'), dict) else {}
        reviews = self._int_or_none(google_profile.get('review_count') or candidate.get('review_count'))
        rating = self._float_or_none(google_profile.get('rating') or candidate.get('rating'))
        address = str(candidate.get('location') or '')[:260]
        city = str(candidate.get('city') or candidate.get('route_group') or 'Pinellas County, FL')[:160]
        fingerprint = str(candidate.get('fingerprint') or self.scout_policy.fingerprint(candidate))
        sources = candidate.get('sources') or []
        source_urls = [str(x.get('url')) for x in sources if isinstance(x, dict) and x.get('url')]
        with self._connect() as con:
            existing = con.execute('SELECT id FROM prospects WHERE scout_fingerprint=? OR (lower(business_name)=lower(?) AND lower(city)=lower(?)) LIMIT 1',
                                   (fingerprint, candidate.get('business_name'), city)).fetchone()
        if existing:
            pid = existing['id']
            created = False
            with self._connect() as con:
                con.execute('''UPDATE prospects SET category=?, city=?, website_status=?, logo_status=?, google_presence=?, review_count=?, rating=?, current_photos=?, notes=?, source_urls_json=?, contact_email=?, contact_phone=?, updated_at=? WHERE id=?''',
                            (str(candidate.get('category') or 'unknown')[:120], city, website_status, logo_status, google_status, reviews, rating, photo_status,
                             str(candidate.get('why_price_marketing_fits') or '')[:12000], json.dumps(source_urls[:40]), str(contact.get('email') or '')[:240] or None,
                             str(contact.get('phone') or '')[:80] or None, utcnow(), pid))
        else:
            p = self.add_prospect({
                'business_name': candidate.get('business_name'), 'category': candidate.get('category') or 'unknown', 'city': city,
                'website_status': website_status, 'logo_status': logo_status, 'google_presence': google_status,
                'review_count': reviews, 'rating': rating, 'current_photos': photo_status,
                'notes': str(candidate.get('why_price_marketing_fits') or ''), 'source_urls': source_urls,
                'contact_email': contact.get('email'), 'contact_phone': contact.get('phone'),
            })
            pid = p['id']
            created = True
        q = self.get(pid).get('qualification') or {}
        q['verdict'] = 'QUALIFIED'
        q['score'] = float(candidate.get('marketing_need_score') or 0)
        q['reasons'] = list(candidate.get('verified_marketing_gaps') or [])
        q['unknowns'] = []
        with self._connect() as con:
            con.execute('''UPDATE prospects SET qualification_json=?, crm_stage=CASE WHEN crm_stage IN ('NEW','QUALIFIED','NOT_A_FIT','NEEDS_ATTENTION') THEN 'QUALIFIED' ELSE crm_stage END,
                           address=?, website_url=?, public_email=?, business_status=?, lead_classification=?, marketing_need_score=?, first_project=?, spec_asset=?, pitch_angle=?, route_group=?,
                           verified_strengths_json=?, verified_gaps_json=?, scout_sources_json=?, second_pass_json=?, source_scout_mission_id=?, scout_fingerprint=?, scout_policy_hash=?,
                           conversion_segment=?,conversion_offer_id=?,conversion_fit_evidence=?,conversion_learning_status=?,updated_at=? WHERE id=?''',
                        (json.dumps(q), address, str(contact.get('website') or candidate.get('website_url') or '')[:500] or None, str(contact.get('email') or '')[:240] or None,
                         str(candidate.get('status') or '')[:80], candidate.get('classification'), float(candidate.get('marketing_need_score') or 0),
                         str(candidate.get('best_first_project') or '')[:1000], str(candidate.get('spec_asset') or '')[:1000], str(candidate.get('pitch_angle') or '')[:2000],
                         str(candidate.get('route_group') or '')[:180], json.dumps(candidate.get('verified_strengths') or []), json.dumps(candidate.get('verified_marketing_gaps') or []),
                         json.dumps(sources[:40]), json.dumps(candidate.get('second_pass') or {}), mission_id, fingerprint,
                         str(candidate.get('policy_hash') or self.scout_policy.source_policy_hash()),
                         str(candidate.get('conversion_segment') or '')[:120], str(candidate.get('conversion_offer_id') or '')[:120],
                         str(candidate.get('conversion_fit_evidence') or '')[:1200], str(candidate.get('conversion_learning_status') or '')[:80],
                         utcnow(), pid))
            self._event(con, pid, 'SCOUT_IMPORT', f"{candidate.get('classification')} / need score {candidate.get('marketing_need_score')}",
                        {'mission_id': mission_id, 'first_project': candidate.get('best_first_project'), 'route_group': candidate.get('route_group')})
        return pid, created

    def import_scout_mission(self, scout_row: Dict[str, Any], mission_id: str) -> Dict[str, Any]:
        normalized = self._load_shortlist(mission_id)
        imported_ids = []
        created = 0
        for candidate in normalized.get('strong_leads', []) + normalized.get('possibilities', []):
            candidate['policy_hash'] = normalized.get('policy_hash')
            pid, was_created = self._upsert_scout_candidate(candidate, mission_id)
            if pid:
                imported_ids.append(pid)
                created += 1 if was_created else 0

        learning = self._conversion_learning_snapshot()
        requested_limit = max(0, int(scout_row.get('auto_prepare_count') or 0))
        effective_limit = requested_limit
        learning_status = 'NOT_CONNECTED'
        if learning is not None:
            next_batch = learning.get('next_batch') or {}
            learning_status = str(next_batch.get('status') or 'UNKNOWN')
            try:
                effective_limit = min(requested_limit, max(0, int(next_batch.get('max_new_drafts') or 0)))
            except Exception:
                effective_limit = 0

        strong_fps = {x.get('fingerprint') for x in normalized.get('strong_leads', [])}
        strong_pool = []
        for pid in imported_ids:
            p = self.get(pid)
            if (
                p.get('scout_fingerprint') in strong_fps
                and not p.get('automation_job_id')
                and p.get('crm_stage') == 'QUALIFIED'
            ):
                strong_pool.append(p)

        selected, selection_plan = self._select_scout_preparation(strong_pool, effective_limit, learning)
        selection_plan.update({
            'learning_status': learning_status,
            'requested_auto_prepare_count': requested_limit,
            'effective_auto_prepare_count': effective_limit,
            'review_backlog_gate_applied': learning is not None,
        })

        counts = dict(normalized.get('counts') or {})
        counts.update({
            'imported': len(imported_ids),
            'new_prospects': created,
            'selected_for_preparation': len(selected),
            'requested_auto_prepare_count': requested_limit,
            'effective_auto_prepare_count': effective_limit,
        })
        with self._connect() as con:
            con.execute(
                'UPDATE scout_runs SET mission_id=?, state=?, imported_at=?, counts_json=?, updated_at=? WHERE id=?',
                (mission_id, 'IMPORTED', utcnow(), json.dumps(counts), utcnow(), scout_row['id']),
            )

        prepared = []
        for p in selected:
            try:
                prepared.append(self.enqueue(p['id'], priority=80)['job']['id'])
            except Exception as exc:
                self.store.event(
                    'SCOUT',
                    f"auto-prepare failed for {p.get('business_name')}: {exc}",
                    mission_id,
                    prospect_id=p['id'],
                )

        # Deterministic, non-sending asset handoff. Only prospects selected by the
        # same conversion-aware batch plan may create new source-backed asset requests.
        handoff = {'status': 'NOT_STAGED'}
        try:
            from tools.price_asset_handoff import stage_shortlist
            path = self.runs_dir / mission_id / 'workspace' / 'output' / 'prospect_shortlist.json'
            selected_fps = {str(p.get('scout_fingerprint') or '') for p in selected if p.get('scout_fingerprint')}
            asset_limit = min(8, len(selected))
            handoff = stage_shortlist(
                path,
                self.db_path,
                self.db_path.parent / 'price_asset_handoff',
                limit=asset_limit,
                allowed_fingerprints=selected_fps,
            )
            self.store.event(
                'SCOUT',
                f"Staged {len(handoff.get('staged') or [])} source-backed Price Marketing asset request(s)",
                mission_id,
                status=handoff.get('status'),
                conversion_learning_status=learning_status,
            )
        except Exception as exc:
            handoff = {'status': 'STAGING_FAILED', 'error': str(exc)}
            self.store.event('SCOUT', f'asset request staging needs attention: {exc}', mission_id)

        self.store.event(
            'SCOUT',
            f"Imported {len(imported_ids)} verified prospect(s); selected {len(selected)}; auto-prepared {len(prepared)} sales pack(s)",
            mission_id,
            imported=len(imported_ids),
            selected=len(selected),
            prepared=len(prepared),
            counts=normalized.get('counts'),
            selection_plan=selection_plan,
        )
        return {
            'counts': counts,
            'imported_ids': imported_ids,
            'prepared_job_ids': prepared,
            'selection_plan': selection_plan,
            'asset_handoff': handoff,
        }

    def _reconcile_scouts(self, automation_snapshot: Dict[str, Any], missions: List[Dict[str, Any]]):
        jobs = {j.get('id'): j for j in automation_snapshot.get('jobs', [])}
        mm = {m.get('id'): m for m in missions}
        with self._connect() as con:
            self._ensure_scout_rows_from_jobs(con, jobs)
            rows = con.execute('SELECT * FROM scout_runs ORDER BY created_at DESC').fetchall()
        for raw in rows:
            row = self._scout_row(raw)
            job = jobs.get(row['job_id'])
            if not job:
                continue
            mission_id = job.get('mission_id') or row.get('mission_id')
            state = str(job.get('state') or row.get('state') or 'QUEUED')
            with self._connect() as con:
                con.execute('UPDATE scout_runs SET mission_id=?, state=?, updated_at=? WHERE id=?', (mission_id, state, utcnow(), row['id']))
            if row.get('imported_at') or state not in {'WAITING_HUMAN', 'COMPLETE'} or not mission_id:
                continue
            mission = mm.get(mission_id)
            if not mission or mission.get('status') not in {'AWAITING_APPROVAL', 'COMPLETE'}:
                continue
            try:
                self.import_scout_mission(self.get_scout_run(row['id']), mission_id)
            except Exception as exc:
                with self._connect() as con:
                    con.execute('UPDATE scout_runs SET state=?, error=?, updated_at=? WHERE id=?', ('NEEDS_ATTENTION', str(exc)[:2000], utcnow(), row['id']))
                self.store.event('SCOUT', f'scout import needs attention: {exc}', mission_id, scout_run_id=row['id'])


    def reconcile(self, automation_snapshot: Dict[str, Any], missions: List[Dict[str, Any]]):
        self._reconcile_scouts(automation_snapshot, missions)
        jobs = {j.get('id'): j for j in automation_snapshot.get('jobs', [])}
        mm = {m.get('id'): m for m in missions}
        with self._connect() as con:
            rows = con.execute('SELECT * FROM prospects WHERE automation_job_id IS NOT NULL').fetchall()
            for row in rows:
                job = jobs.get(row['automation_job_id'])
                if not job: continue
                mission_id = job.get('mission_id') or row['mission_id']
                mission = mm.get(mission_id) if mission_id else None
                current = row['crm_stage']
                desired = current
                if current in self.MANUAL_STAGES:
                    desired = current
                elif job.get('state') in {'QUEUED','STARTING','RUNNING'}:
                    desired = 'RESEARCHING'
                elif job.get('state') == 'WAITING_HUMAN':
                    desired = 'REVIEW'
                elif job.get('state') == 'COMPLETE':
                    desired = 'READY_TO_VISIT'
                elif job.get('state') in {'FAILED','PAUSED'}:
                    desired = 'NEEDS_ATTENTION'
                elif job.get('state') == 'CANCELLED':
                    desired = 'QUALIFIED'
                if desired != current or mission_id != row['mission_id']:
                    con.execute('UPDATE prospects SET crm_stage=?, mission_id=?, updated_at=? WHERE id=?', (desired, mission_id, utcnow(), row['id']))
                    if desired != current:
                        self._event(con, row['id'], 'AUTO_STAGE', f'{current} -> {desired}', {'job_state': job.get('state'), 'mission_id': mission_id})

    def snapshot(self, missions: List[Dict[str, Any]]) -> Dict[str, Any]:
        auto = self.automation.snapshot()
        self.reconcile(auto, missions)
        prospects = self.list()
        counts: Dict[str, int] = {}
        for p in prospects: counts[p['crm_stage']] = counts.get(p['crm_stage'], 0) + 1
        review = []
        for p in prospects:
            if p['crm_stage'] != 'REVIEW' or not p.get('mission_id'): continue
            m = next((x for x in missions if x.get('id') == p['mission_id']), None)
            if m:
                review.append({'prospect': p, 'mission': {'id':m.get('id'),'title':m.get('title'),'status':m.get('status'),'approval':m.get('approval'),'outbox_file':m.get('outbox_file'),'revision_count':m.get('revision_count')}})
        with self._connect() as con:
            events = [dict(r) for r in con.execute('SELECT * FROM crm_events ORDER BY id DESC LIMIT 100').fetchall()]
        packages = self.config.get('packages', [])
        pipeline_value = 0
        pkg_map = {p['id']: p for p in packages}
        for p in prospects:
            if p['crm_stage'] not in {'NOT_A_FIT','CLIENT'}:
                package = pkg_map.get(p.get('recommended_package_id'))
                if package: pipeline_value += int(package.get('price') or 0)
        client_value = sum(int(pkg_map.get(p.get('recommended_package_id'), {}).get('price') or 0) for p in prospects if p['crm_stage']=='CLIENT')
        return {
            'brand': self.config.get('brand', {}), 'packages': packages, 'qualification': self.config.get('qualification', {}),
            'prospects': prospects, 'counts': counts, 'review_inbox': review, 'revenue_inbox': self.revenue_inbox(missions), 'events': events,
            'scout_runs': self.scout_runs(), 'live_scout_available': self.live_research,
            'prospect_finder_policy': self.scout_policy.config.get('qualification_law', {}) if self.scout_policy else {},
            'pipeline_value_if_all_closed': pipeline_value, 'booked_package_value': client_value,
            'warning': 'Pipeline/package values are simple package-price sums, not revenue forecasts or probabilities.'
        }