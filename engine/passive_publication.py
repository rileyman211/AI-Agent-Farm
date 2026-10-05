from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict
from urllib.parse import urlparse

from .sqlite_utils import connect


PROVIDERS = {'direct_stripe_wix', 'gumroad', 'payhip', 'lemon_squeezy', 'ko_fi', 'other'}
PRODUCT_KEYS = {'product_1', 'product_2', 'bundle', 'lead_magnet'}


class PassivePublicationError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha(path: Path) -> str:
    h=hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''): h.update(chunk)
    return h.hexdigest()


class PassivePublicationLedger:
    """Truth ledger for passive storefront publication.

    Operator reports remain UNVERIFIED. Provider/public observations may upgrade only the
    observation level they actually prove; they never prove the bound buyer ZIP bytes unless
    the provider supplies an independently verifiable artifact hash.
    """

    def __init__(self, db_path: Path, runs_dir: Path):
        self.db_path=Path(db_path); self.db_path.parent.mkdir(parents=True,exist_ok=True)
        self.runs_dir=Path(runs_dir)
        self.lock=threading.RLock()
        with closing(self.db()) as c,c:
            c.execute('''CREATE TABLE IF NOT EXISTS passive_publications(
              id TEXT PRIMARY KEY, distribution_mission_id TEXT NOT NULL, factory_mission_id TEXT NOT NULL,
              provider TEXT NOT NULL, product_key TEXT NOT NULL, state TEXT NOT NULL,
              public_url TEXT NOT NULL, external_ref TEXT NOT NULL, reported_at TEXT NOT NULL,
              evidence TEXT NOT NULL, packet_hash TEXT NOT NULL, listing_sha256 TEXT NOT NULL,
              delivery_sha256_json TEXT NOT NULL, provider_observed_at TEXT, provider_observation TEXT,
              artifact_verified INTEGER NOT NULL DEFAULT 0,
              UNIQUE(distribution_mission_id,provider,product_key)
            )''')
            c.execute('''CREATE TABLE IF NOT EXISTS passive_publication_audit(
              id INTEGER PRIMARY KEY AUTOINCREMENT, publication_id TEXT NOT NULL,
              event TEXT NOT NULL, data TEXT NOT NULL, created_at TEXT NOT NULL
            )''')

    def db(self):
        c=connect(self.db_path,timeout=5); c.row_factory=sqlite3.Row; return c

    def _packet(self, distribution_mission_id: str) -> Dict[str,Any]:
        mid=str(distribution_mission_id or '').strip()
        if not mid or len(mid)>100 or not all(ch.isalnum() or ch in '-_' for ch in mid):
            raise PassivePublicationError('Invalid distribution mission ID')
        path=self.runs_dir/mid/'workspace'/'meta'/'passive_publish_packet.json'
        if not path.is_file() or path.is_symlink():
            raise PassivePublicationError('Host publish packet is missing')
        try: packet=json.loads(path.read_text(encoding='utf-8'))
        except Exception as exc: raise PassivePublicationError('Host publish packet is unreadable') from exc
        if not isinstance(packet,dict) or packet.get('status')!='READY_FOR_OPERATOR_SETUP':
            raise PassivePublicationError('Host publish packet is not ready for operator setup')
        return packet

    @staticmethod
    def _action(packet: Dict[str,Any], product_key: str) -> Dict[str,Any]:
        key=str(product_key or '').strip()
        if key not in PRODUCT_KEYS: raise PassivePublicationError('Unknown passive product key')
        action=next((x for x in packet.get('catalog_actions') or [] if x.get('product_key')==key),None)
        if not action: raise PassivePublicationError('Product is not present in the host publish packet')
        return action

    @staticmethod
    def _validate_url(value: Any) -> str:
        url=str(value or '').strip()
        if len(url)>2000: raise PassivePublicationError('Public URL is too long')
        u=urlparse(url)
        if u.scheme!='https' or not u.hostname or u.username or u.password:
            raise PassivePublicationError('Use a public HTTPS listing URL without credentials')
        return url

    @staticmethod
    def _public(row) -> Dict[str,Any]:
        r=dict(row)
        r['artifact_verified']=bool(r.get('artifact_verified'))
        try:r['delivery_sha256']=json.loads(r.pop('delivery_sha256_json'))
        except Exception:r['delivery_sha256']=[]
        return r

    def report(self, data: Dict[str,Any]) -> Dict[str,Any]:
        required={'distribution_mission_id','product_key','provider','public_url','external_ref','evidence','confirm'}
        if not isinstance(data,dict) or set(data)!=required:
            raise PassivePublicationError('Invalid passive publication report fields')
        if data.get('confirm')!='REPORT EXTERNAL LISTING':
            raise PassivePublicationError('Publication reporting requires confirm="REPORT EXTERNAL LISTING"')
        packet=self._packet(str(data['distribution_mission_id']))
        provider=str(data.get('provider') or '').strip().lower()
        if provider not in PROVIDERS: raise PassivePublicationError('Unknown storefront provider')
        expected=str((packet.get('provider') or {}).get('id') or '')
        if provider!=expected: raise PassivePublicationError('Reported provider does not match the host publish packet')
        action=self._action(packet,str(data.get('product_key') or ''))
        url=self._validate_url(data.get('public_url'))
        ref=str(data.get('external_ref') or '').strip()
        if not ref or len(ref)>200 or any(ord(ch)<32 for ch in ref):
            raise PassivePublicationError('Use a nonsecret external listing reference')
        evidence=str(data.get('evidence') or '').strip()
        if not evidence or len(evidence)>2000:
            raise PassivePublicationError('Describe how the external listing was observed')

        listing=action.get('listing') or {}
        delivery=action.get('delivery_files') or []
        if not listing.get('sha256') or not delivery or any(not x.get('sha256') for x in delivery):
            raise PassivePublicationError('Host publish packet lacks bound artifact hashes')
        record={
            'id':'ppub_'+uuid.uuid4().hex,
            'distribution_mission_id':str(packet.get('distribution_mission_id') or data['distribution_mission_id']),
            'factory_mission_id':str(packet.get('factory_mission_id') or ''),
            'provider':provider,
            'product_key':str(action['product_key']),
            'state':'OPERATOR_REPORTED_UNVERIFIED',
            'public_url':url,
            'external_ref':ref,
            'reported_at':_now(),
            'evidence':evidence,
            'packet_hash':str(packet.get('packet_hash') or ''),
            'listing_sha256':str(listing['sha256']),
            'delivery_sha256_json':json.dumps([str(x['sha256']) for x in delivery]),
            'provider_observed_at':None,
            'provider_observation':None,
            'artifact_verified':0,
        }
        with self.lock,closing(self.db()) as c,c:
            prior=c.execute('''SELECT * FROM passive_publications
              WHERE distribution_mission_id=? AND provider=? AND product_key=?''',
              (record['distribution_mission_id'],provider,record['product_key'])).fetchone()
            if prior:
                p=self._public(prior)
                same=(p['public_url']==url and p['external_ref']==ref and p['packet_hash']==record['packet_hash']
                      and p['listing_sha256']==record['listing_sha256']
                      and p['delivery_sha256']==json.loads(record['delivery_sha256_json']))
                if same:return p
                raise PassivePublicationError('This product already has a different publication report; do not overwrite history')
            c.execute('''INSERT INTO passive_publications(
              id,distribution_mission_id,factory_mission_id,provider,product_key,state,public_url,external_ref,
              reported_at,evidence,packet_hash,listing_sha256,delivery_sha256_json,provider_observed_at,
              provider_observation,artifact_verified
            ) VALUES(:id,:distribution_mission_id,:factory_mission_id,:provider,:product_key,:state,:public_url,:external_ref,
              :reported_at,:evidence,:packet_hash,:listing_sha256,:delivery_sha256_json,:provider_observed_at,
              :provider_observation,:artifact_verified)''',record)
            c.execute('INSERT INTO passive_publication_audit(publication_id,event,data,created_at) VALUES(?,?,?,?)',
                      (record['id'],'OPERATOR_REPORTED',json.dumps({'provider':provider,'product_key':record['product_key'],'url':url,'packet_hash':record['packet_hash']}),_now()))
        return self._public(record)

    def record_provider_observation(self, data: Dict[str,Any]) -> Dict[str,Any]:
        """Record externally observed provider state without claiming artifact identity.

        Intended for a connector/browser verifier. This endpoint is deliberately not equivalent
        to verified publication of the bound buyer ZIP because most storefront APIs do not expose
        downloadable-file hashes.
        """
        required={'id','status','provider_reference','observed_at','confirm'}
        if not isinstance(data,dict) or set(data)!=required:
            raise PassivePublicationError('Invalid provider observation fields')
        if data.get('confirm')!='RECORD PROVIDER OBSERVATION':
            raise PassivePublicationError('Provider observation requires exact confirmation')
        status=str(data.get('status') or '').strip().upper()
        if status not in {'PUBLISHED','LIVE','ACTIVE'}:
            raise PassivePublicationError('Provider observation must indicate PUBLISHED, LIVE, or ACTIVE')
        ref=str(data.get('provider_reference') or '').strip()
        if not ref or len(ref)>1000: raise PassivePublicationError('Provider observation reference is required')
        try:
            at=datetime.fromisoformat(str(data.get('observed_at') or '').replace('Z','+00:00'))
            if at.tzinfo is None or at.utcoffset() is None or at>datetime.now(timezone.utc): raise ValueError()
        except Exception as exc: raise PassivePublicationError('observed_at must be a nonfuture timezone-aware timestamp') from exc
        with self.lock,closing(self.db()) as c,c:
            row=c.execute('SELECT * FROM passive_publications WHERE id=?',(str(data.get('id') or ''),)).fetchone()
            if not row: raise PassivePublicationError('Unknown passive publication report')
            state='PROVIDER_LIVE_OBSERVED_ARTIFACT_UNVERIFIED'
            observation=json.dumps({'status':status,'reference':ref})
            c.execute('UPDATE passive_publications SET state=?,provider_observed_at=?,provider_observation=?,artifact_verified=0 WHERE id=?',
                      (state,at.astimezone(timezone.utc).isoformat(),observation,row['id']))
            c.execute('INSERT INTO passive_publication_audit(publication_id,event,data,created_at) VALUES(?,?,?,?)',
                      (row['id'],'PROVIDER_LIVE_OBSERVED',observation,_now()))
            row=dict(row); row.update(state=state,provider_observed_at=at.astimezone(timezone.utc).isoformat(),provider_observation=observation,artifact_verified=0)
        return self._public(row)

    def snapshot(self) -> Dict[str,Any]:
        with self.lock,closing(self.db()) as c:
            rows=[self._public(r) for r in c.execute('SELECT * FROM passive_publications ORDER BY reported_at DESC')]
            audit=[dict(r) for r in c.execute('SELECT publication_id,event,data,created_at FROM passive_publication_audit ORDER BY id DESC LIMIT 100')]
        counts={}
        for r in rows:counts[r['state']]=counts.get(r['state'],0)+1
        return {
            'publications':rows,'audit':audit,'counts':counts,
            'verified_bound_artifact_publications':sum(bool(r['artifact_verified']) for r in rows),
            'truth_boundary':(
                'Operator-reported URLs are unverified. A provider LIVE/PUBLISHED observation proves only provider-visible state, '
                'not that the hash-bound buyer ZIP bytes match what the provider will deliver. No publication record proves a sale, '
                'payment, settlement, payout, bank arrival, or withdrawable cash.'
            ),
        }
