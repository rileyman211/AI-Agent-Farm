from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from reportlab.lib import colors

from .state import utcnow


class ConversionError(ValueError):
    pass


class ClosingConnection(sqlite3.Connection):
    def __exit__(self, exc_type, exc, tb):
        try:
            return super().__exit__(exc_type, exc, tb)
        finally:
            self.close()


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def _money(value: Any) -> str:
    try:
        return f"${float(value):,.2f}"
    except Exception:
        return '$0.00'


class ClientConversionOS:
    """Host-owned lead -> client conversion and onboarding state machine.

    Signed/payment states are explicit Commander attestations. The model cannot infer them.
    """

    TERMINAL = {'FULFILLMENT_ACTIVE', 'CLOSED_LOST'}

    def __init__(self, db_path: Path, config_path: Path, revenue, automation, store, root: Path):
        self.db_path = Path(db_path)
        self.config_path = Path(config_path)
        self.revenue = revenue
        self.automation = automation
        self.store = store
        self.root = Path(root)
        self.case_root = self.root / 'data' / 'client_cases'
        self.case_root.mkdir(parents=True, exist_ok=True)
        self.config = json.loads(self.config_path.read_text(encoding='utf-8'))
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
            CREATE TABLE IF NOT EXISTS conversion_cases (
              id TEXT PRIMARY KEY,
              prospect_id TEXT UNIQUE NOT NULL,
              package_id TEXT NOT NULL,
              quoted_price REAL NOT NULL,
              status TEXT NOT NULL,
              proposal_version INTEGER NOT NULL DEFAULT 0,
              proposal_md TEXT,
              proposal_pdf TEXT,
              proposal_sha256 TEXT,
              proposal_generated_at TEXT,
              proposal_sent_at TEXT,
              agreement_sent_at TEXT,
              agreement_signed_at TEXT,
              agreement_reference TEXT,
              invoice_sent_at TEXT,
              invoice_reference TEXT,
              payment_received_at TEXT,
              payment_amount REAL,
              payment_reference TEXT,
              onboarding_form_md TEXT,
              onboarding_form_pdf TEXT,
              onboarding_answers_json TEXT NOT NULL DEFAULT '{}',
              onboarding_completed_at TEXT,
              fulfillment_job_id TEXT,
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS conversion_status_idx ON conversion_cases(status, updated_at DESC);
            CREATE TABLE IF NOT EXISTS conversion_events (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              ts TEXT NOT NULL,
              case_id TEXT NOT NULL,
              kind TEXT NOT NULL,
              message TEXT NOT NULL,
              meta_json TEXT NOT NULL DEFAULT '{}'
            );
            ''')

    def _event(self, con, case_id: str, kind: str, message: str, meta: Optional[Dict[str, Any]] = None):
        con.execute('INSERT INTO conversion_events(ts,case_id,kind,message,meta_json) VALUES(?,?,?,?,?)',
                    (utcnow(), case_id, str(kind), str(message)[:2000], json.dumps(meta or {})))

    def _row(self, row) -> Dict[str, Any]:
        d = dict(row)
        try:
            d['onboarding_answers'] = json.loads(d.pop('onboarding_answers_json') or '{}')
        except Exception:
            d['onboarding_answers'] = {}
            d.pop('onboarding_answers_json', None)
        return d

    def get(self, case_id: str) -> Dict[str, Any]:
        with self._connect() as con:
            row = con.execute('SELECT * FROM conversion_cases WHERE id=?', (case_id,)).fetchone()
            if not row:
                raise ConversionError('conversion case not found')
            return self._row(row)

    def get_by_prospect(self, prospect_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as con:
            row = con.execute('SELECT * FROM conversion_cases WHERE prospect_id=?', (prospect_id,)).fetchone()
            return self._row(row) if row else None

    def list(self, limit: int = 200) -> List[Dict[str, Any]]:
        with self._connect() as con:
            return [self._row(r) for r in con.execute('SELECT * FROM conversion_cases ORDER BY updated_at DESC LIMIT ?', (int(limit),)).fetchall()]

    def _package(self, package_id: str) -> Dict[str, Any]:
        pkg = next((x for x in self.config.get('packages', []) if x.get('id') == package_id), None)
        if not pkg:
            raise ConversionError('unknown Price Marketing package')
        return pkg

    def open_case(self, prospect_id: str, package_id: Optional[str] = None, quoted_price: Optional[float] = None) -> Dict[str, Any]:
        existing = self.get_by_prospect(prospect_id)
        if existing:
            return existing
        prospect = self.revenue.get(prospect_id)
        if prospect.get('crm_stage') in {'NOT_A_FIT', 'NEW', 'QUALIFIED', 'RESEARCHING', 'REVIEW'}:
            raise ConversionError('prospect must be contacted/interested before opening a client conversion case')
        package_id = package_id or prospect.get('recommended_package_id') or (prospect.get('qualification') or {}).get('recommended_package_id')
        pkg = self._package(str(package_id or ''))
        price = float(quoted_price if quoted_price is not None else pkg.get('price') or 0)
        if price <= 0:
            raise ConversionError('quoted_price must be positive')
        case_id = str(uuid.uuid4())
        now = utcnow()
        with self._connect() as con:
            con.execute('''INSERT INTO conversion_cases(id,prospect_id,package_id,quoted_price,status,created_at,updated_at)
                           VALUES(?,?,?,?,?,?,?)''', (case_id, prospect_id, pkg['id'], price, 'OPEN', now, now))
            self._event(con, case_id, 'OPEN', f"Conversion case opened for {prospect.get('business_name')}", {'package_id': pkg['id'], 'quoted_price': price})
        self.store.event('CLOSE', f"{prospect.get('business_name')}: conversion case opened / {pkg['name']} {_money(price)}", prospect_id=prospect_id, conversion_case_id=case_id)
        return self.get(case_id)

    def _case_dir(self, case_id: str) -> Path:
        d = self.case_root / case_id
        d.mkdir(parents=True, exist_ok=True)
        return d

    @staticmethod
    def _clean(s: Any) -> str:
        return str(s or '').replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')

    def _proposal_markdown(self, case: Dict[str, Any], prospect: Dict[str, Any], pkg: Dict[str, Any]) -> str:
        brand = self.config.get('brand', {})
        strengths = prospect.get('verified_strengths') or []
        gaps = prospect.get('verified_gaps') or (prospect.get('qualification') or {}).get('reasons') or []
        first_project = prospect.get('first_project') or 'Initial implementation scope to be confirmed with client.'
        lines = [
            f"# Price Marketing Proposal - {prospect.get('business_name')}",
            '',
            f"Prepared by {brand.get('name','Price Marketing Co.')} | {brand.get('phone','')} | {brand.get('email','')}",
            '',
            '## Recommended Starting Scope',
            f"{pkg.get('name')} - {_money(case.get('quoted_price'))}",
            f"Best fit: {pkg.get('best_for','')}",
            '',
            '## Why This Scope',
        ]
        if strengths:
            lines += ['Verified strengths:'] + [f"- {x}" for x in strengths[:5]]
        if gaps:
            lines += ['Observed opportunity:'] + [f"- {x}" for x in gaps[:5]]
        lines += [
            '',
            '## First Project',
            str(first_project),
            '',
            '## Included in the Starting Engagement',
            '- Confirm scope, access, brand assets, and primary conversion goal.',
            '- Build the agreed Price Marketing deliverables for this package.',
            '- Complete an internal quality-control pass before client delivery.',
            '- Deliver final files/links and document the recommended next measurement step.',
            '',
            '## Client Confirmation Needed Before Production',
            '- Final deliverables and exclusions',
            '- Brand/logo/photo assets and account access required for the work',
            '- Decision-maker approval path',
            '- Target launch/delivery timing',
            '',
            '## Commercial Terms Snapshot',
            f"Quoted project price: {_money(case.get('quoted_price'))}",
            'This proposal is a scope/price summary, not a signed service agreement. Any binding agreement, payment schedule, refund/cancellation terms, ownership/licensing terms, or recurring fees must be confirmed in the actual agreement/invoice used by Price Marketing.',
            '',
            '## Next Step',
            'If this direction works, confirm the final scope and use the normal Price Marketing agreement/invoice process. ULTRON will not mark an agreement signed or payment received unless the Commander explicitly records that milestone.',
        ]
        return '\n'.join(lines).strip() + '\n'

    def _render_document(self, title: str, subtitle: str, body_lines: List[str], dst: Path):
        brand = self.config.get('brand', {})
        styles = getSampleStyleSheet()
        title_style = ParagraphStyle('Title2', parent=styles['Title'], fontName='Helvetica-Bold', fontSize=19, leading=23, textColor=colors.HexColor('#0F172A'), spaceAfter=10)
        h2 = ParagraphStyle('H2x', parent=styles['Heading2'], fontName='Helvetica-Bold', fontSize=11, leading=14, textColor=colors.HexColor('#0F172A'), spaceBefore=6, spaceAfter=4)
        body = ParagraphStyle('Bodyx', parent=styles['BodyText'], fontName='Helvetica', fontSize=8.7, leading=12, textColor=colors.HexColor('#1E293B'), spaceAfter=4)
        small = ParagraphStyle('Smallx', parent=body, fontSize=7.2, leading=9.5, textColor=colors.HexColor('#475569'))
        doc = SimpleDocTemplate(str(dst), pagesize=letter, leftMargin=.62*inch, rightMargin=.62*inch, topMargin=.62*inch, bottomMargin=.55*inch,
                                title=title, author=brand.get('name','Price Marketing Co.'))
        story = [Paragraph(self._clean(title), title_style), Paragraph(self._clean(subtitle), small), Spacer(1, 6)]
        for raw in body_lines:
            line = raw.strip()
            if not line:
                story.append(Spacer(1, 3)); continue
            if line.startswith('## '):
                story.append(Paragraph(self._clean(line[3:]), h2))
            elif line.startswith('- '):
                story.append(Paragraph('&#8226; ' + self._clean(line[2:]), body))
            elif line.startswith('# '):
                continue
            else:
                story.append(Paragraph(self._clean(line), body))
        doc.build(story)

    def generate_proposal(self, case_id: str) -> Dict[str, Any]:
        case = self.get(case_id)
        prospect = self.revenue.get(case['prospect_id'])
        pkg = self._package(case['package_id'])
        version = int(case.get('proposal_version') or 0) + 1
        root = self._case_dir(case_id)
        md = root / f'proposal_v{version}.md'
        pdf = root / f'proposal_v{version}.pdf'
        text = self._proposal_markdown(case, prospect, pkg)
        md.write_text(text, encoding='utf-8')
        self._render_document(f"{prospect.get('business_name')} - Proposal", f"{pkg.get('name')} | {_money(case.get('quoted_price'))}", text.splitlines(), pdf)
        digest = _sha(pdf)
        with self._connect() as con:
            con.execute('''UPDATE conversion_cases SET status=?, proposal_version=?, proposal_md=?, proposal_pdf=?, proposal_sha256=?, proposal_generated_at=?, proposal_sent_at=NULL, updated_at=? WHERE id=?''',
                        ('PROPOSAL_READY', version, str(md.relative_to(self.root)), str(pdf.relative_to(self.root)), digest, utcnow(), utcnow(), case_id))
            self._event(con, case_id, 'PROPOSAL', f'Proposal v{version} generated', {'sha256': digest, 'quoted_price': case.get('quoted_price')})
        self.store.event('CLOSE', f"{prospect.get('business_name')}: proposal v{version} ready for review", prospect_id=prospect['id'], conversion_case_id=case_id)
        return self.get(case_id)

    def record_milestone(self, case_id: str, milestone: str, *, confirm: str = '', note: str = '', amount: Any = None, reference: str = '') -> Dict[str, Any]:
        case = self.get(case_id)
        prospect = self.revenue.get(case['prospect_id'])
        milestone = str(milestone or '').strip().upper()
        now = utcnow()
        updates: Dict[str, Any] = {'updated_at': now}
        status = case.get('status') or 'OPEN'
        exact = {
            'PROPOSAL_SENT': 'PROPOSAL SENT',
            'AGREEMENT_SENT': 'AGREEMENT SENT',
            'AGREEMENT_SIGNED': 'AGREEMENT SIGNED',
            'INVOICE_SENT': 'INVOICE SENT',
            'PAYMENT_RECEIVED': 'PAYMENT RECEIVED',
        }
        if milestone not in exact:
            raise ConversionError('invalid conversion milestone')
        if str(confirm or '') != exact[milestone]:
            raise ConversionError(f'{milestone} requires confirm="{exact[milestone]}"')
        if milestone == 'PROPOSAL_SENT':
            if not case.get('proposal_pdf') or not case.get('proposal_sha256'):
                raise ConversionError('generate a proposal before recording PROPOSAL_SENT')
            updates['proposal_sent_at'] = now; status = 'PROPOSAL_SENT'
        elif milestone == 'AGREEMENT_SENT':
            updates['agreement_sent_at'] = now; status = 'AGREEMENT_PENDING'
        elif milestone == 'AGREEMENT_SIGNED':
            updates['agreement_signed_at'] = now; updates['agreement_reference'] = str(reference or '')[:500] or None; status = 'AGREEMENT_SIGNED'
        elif milestone == 'INVOICE_SENT':
            if not case.get('agreement_signed_at'):
                raise ConversionError('record a signed agreement before INVOICE_SENT')
            updates['invoice_sent_at'] = now; updates['invoice_reference'] = str(reference or '')[:500] or None; status = 'INVOICE_SENT'
        elif milestone == 'PAYMENT_RECEIVED':
            if not case.get('agreement_signed_at'):
                raise ConversionError('record a signed agreement before PAYMENT_RECEIVED')
            try:
                paid = float(amount)
            except Exception:
                raise ConversionError('payment amount is required')
            if paid <= 0:
                raise ConversionError('payment amount must be positive')
            updates['payment_received_at'] = now; updates['payment_amount'] = paid; updates['payment_reference'] = str(reference or '')[:500] or None; status = 'PAID'
        updates['status'] = status
        sets = ','.join(f'{k}=?' for k in updates)
        with self._connect() as con:
            con.execute(f'UPDATE conversion_cases SET {sets} WHERE id=?', tuple(updates.values()) + (case_id,))
            self._event(con, case_id, milestone, milestone.replace('_',' ').title(), {'note': str(note or '')[:2000], 'reference': str(reference or '')[:500], 'amount': amount})
        if milestone == 'PAYMENT_RECEIVED':
            self.revenue.set_stage(prospect['id'], 'CLIENT', note='Commander recorded signed agreement + payment received.')
            self.generate_onboarding(case_id)
        self.store.event('CLOSE', f"{prospect.get('business_name')}: {milestone}", prospect_id=prospect['id'], conversion_case_id=case_id)
        return self.get(case_id)

    def generate_onboarding(self, case_id: str) -> Dict[str, Any]:
        case = self.get(case_id)
        if not case.get('payment_received_at'):
            raise ConversionError('payment must be recorded before onboarding is generated')
        prospect = self.revenue.get(case['prospect_id'])
        pkg = self._package(case['package_id'])
        root = self._case_dir(case_id)
        md = root / 'onboarding_questionnaire.md'
        pdf = root / 'onboarding_questionnaire.pdf'
        questions = [
            'Primary business goal for this project',
            'Primary offer/service/product to prioritize',
            'Target customer or audience',
            'Preferred customer action (call, order, book, request quote, visit, etc.)',
            'Current website/order/booking/social links that should be used',
            'Brand assets available (logo, colors, fonts, photos, menu/service list)',
            'Account access required and who will provide it',
            'Known deadlines, launches, promotions, or blackout dates',
            'Who approves creative/scope changes',
            'Anything Price Marketing must avoid or preserve',
        ]
        text = '\n'.join([
            f"# Client Onboarding - {prospect.get('business_name')}", '',
            f"Package: {pkg.get('name')} | Quote: {_money(case.get('quoted_price'))}", '',
            '## Before Production',
            'Complete the items below with client-confirmed information. Unknown stays unknown; do not invent credentials, brand assets, deadlines, offers, or access.', '',
        ] + [f"## {i+1}. {q}\nResponse:" for i,q in enumerate(questions)]) + '\n'
        md.write_text(text, encoding='utf-8')
        self._render_document(f"{prospect.get('business_name')} - Client Onboarding", f"{pkg.get('name')} | Price Marketing", text.splitlines(), pdf)
        with self._connect() as con:
            con.execute('UPDATE conversion_cases SET status=?, onboarding_form_md=?, onboarding_form_pdf=?, updated_at=? WHERE id=?',
                        ('ONBOARDING_PENDING', str(md.relative_to(self.root)), str(pdf.relative_to(self.root)), utcnow(), case_id))
            self._event(con, case_id, 'ONBOARDING', 'Onboarding questionnaire generated', {'pdf_sha256': _sha(pdf)})
        return self.get(case_id)

    def submit_onboarding(self, case_id: str, answers: Dict[str, Any]) -> Dict[str, Any]:
        case = self.get(case_id)
        if not case.get('payment_received_at'):
            raise ConversionError('payment must be recorded before onboarding')
        if not isinstance(answers, dict) or not answers:
            raise ConversionError('onboarding answers are required')
        clean = {}
        for k,v in list(answers.items())[:50]:
            key = str(k)[:120]
            if isinstance(v, (str,int,float,bool)) or v is None:
                clean[key] = v if not isinstance(v, str) else v[:8000]
            elif isinstance(v, list):
                clean[key] = [str(x)[:1000] for x in v[:50]]
            else:
                clean[key] = str(v)[:8000]
        with self._connect() as con:
            con.execute('UPDATE conversion_cases SET status=?, onboarding_answers_json=?, onboarding_completed_at=?, updated_at=? WHERE id=?',
                        ('ONBOARDING_COMPLETE', json.dumps(clean), utcnow(), utcnow(), case_id))
            self._event(con, case_id, 'ONBOARDING_COMPLETE', 'Client onboarding answers recorded', {'keys': sorted(clean.keys())})
        prospect = self.revenue.get(case['prospect_id'])
        self.store.event('CLIENT', f"{prospect.get('business_name')}: onboarding complete", prospect_id=prospect['id'], conversion_case_id=case_id)
        return self.get(case_id)

    def launch_fulfillment(self, case_id: str, priority: int = 80) -> Dict[str, Any]:
        case = self.get(case_id)
        if not case.get('agreement_signed_at'):
            raise ConversionError('signed agreement required before fulfillment')
        if not case.get('payment_received_at'):
            raise ConversionError('payment required before fulfillment')
        if not case.get('onboarding_completed_at'):
            raise ConversionError('complete onboarding before fulfillment')
        if case.get('fulfillment_job_id'):
            return {'case': case, 'job': self.automation.get_job(case['fulfillment_job_id']), 'reused': True}
        prospect = self.revenue.get(case['prospect_id'])
        pkg = self._package(case['package_id'])
        answers = case.get('onboarding_answers') or {}
        instructions = (
            f"Create the internal kickoff/fulfillment plan for the paid Price Marketing client {prospect.get('business_name')}.\n"
            f"Package: {pkg.get('name')} / {_money(case.get('quoted_price'))}.\n"
            "Use the onboarding answers below as client-confirmed source material. Do not invent access, deadlines, offers, assets, or approvals. "
            "Produce a practical kickoff brief, ordered production checklist, dependencies/access list, approval checkpoints, and delivery/measurement plan. "
            "Stop for Commander approval before any external action.\n\nONBOARDING ANSWERS:\n" + json.dumps(answers, indent=2)
        )
        job = self.automation.enqueue('verified_production', {
            'subject': f"{prospect.get('business_name')} - client fulfillment kickoff",
            'instructions': instructions,
        }, [], priority=int(priority))
        with self._connect() as con:
            con.execute('UPDATE conversion_cases SET status=?, fulfillment_job_id=?, updated_at=? WHERE id=?', ('FULFILLMENT_QUEUED', job['id'], utcnow(), case_id))
            self._event(con, case_id, 'FULFILLMENT', 'Fulfillment kickoff queued', {'job_id': job['id']})
        self.store.event('CLIENT', f"{prospect.get('business_name')}: fulfillment kickoff queued", prospect_id=prospect['id'], conversion_case_id=case_id, job_id=job['id'])
        return {'case': self.get(case_id), 'job': job, 'reused': False}

    def reconcile(self):
        jobs = {j.get('id'): j for j in self.automation.snapshot().get('jobs', [])}
        with self._connect() as con:
            rows = con.execute('SELECT * FROM conversion_cases WHERE fulfillment_job_id IS NOT NULL').fetchall()
            for row in rows:
                job = jobs.get(row['fulfillment_job_id'])
                if not job:
                    continue
                current = row['status']
                desired = current
                if job.get('state') in {'QUEUED','STARTING','RUNNING'}:
                    desired = 'FULFILLMENT_RUNNING'
                elif job.get('state') == 'WAITING_HUMAN':
                    desired = 'FULFILLMENT_REVIEW'
                elif job.get('state') == 'COMPLETE':
                    desired = 'FULFILLMENT_ACTIVE'
                elif job.get('state') in {'FAILED','PAUSED'}:
                    desired = 'NEEDS_ATTENTION'
                if desired != current:
                    con.execute('UPDATE conversion_cases SET status=?, updated_at=? WHERE id=?', (desired, utcnow(), row['id']))
                    self._event(con, row['id'], 'AUTO_STAGE', f'{current} -> {desired}', {'job_state': job.get('state')})

    def snapshot(self) -> Dict[str, Any]:
        self.reconcile()
        cases = self.list()
        prospects = {p['id']: p for p in self.revenue.list()}
        packages = {p['id']: p for p in self.config.get('packages', [])}
        enriched = []
        for c in cases:
            p = prospects.get(c['prospect_id']) or {}
            e = dict(c)
            e['prospect'] = {
                'id': p.get('id'), 'business_name': p.get('business_name'), 'crm_stage': p.get('crm_stage'),
                'contact_email': p.get('contact_email') or p.get('public_email'), 'contact_phone': p.get('contact_phone'),
                'decision_maker': p.get('decision_maker'), 'city': p.get('city')
            }
            e['package'] = packages.get(c.get('package_id')) or {}
            enriched.append(e)
        counts: Dict[str, int] = {}
        for c in cases:
            counts[c['status']] = counts.get(c['status'], 0) + 1
        with self._connect() as con:
            events = [dict(r) for r in con.execute('SELECT * FROM conversion_events ORDER BY id DESC LIMIT 100').fetchall()]
        collected = sum(float(c.get('payment_amount') or 0) for c in cases if c.get('payment_received_at'))
        signed_unpaid = sum(float(c.get('quoted_price') or 0) for c in cases if c.get('agreement_signed_at') and not c.get('payment_received_at'))
        return {
            'cases': enriched,
            'counts': counts,
            'events': events,
            'cash_collected_recorded': round(collected, 2),
            'signed_unpaid_value': round(signed_unpaid, 2),
            'warning': 'SIGNED and PAID are Commander-recorded milestones. ULTRON does not infer legal acceptance or payment from model output or ordinary email text.'
        }