from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List


SOURCE_FILES = (
    'output/product_1.md',
    'output/product_1_quick_start.md',
    'output/product_1_sales_page.md',
    'output/product_2.md',
    'output/product_2_quick_start.md',
    'output/product_2_sales_page.md',
    'output/lead_magnet.md',
    'output/content_cluster.md',
    'output/fulfillment_plan.md',
    'output/storefront_bundle.md',
)

PACKAGE_FILES = (
    ('PRODUCT 1', 'output/PRODUCT_1_DOWNLOAD.zip', 'customer_download'),
    ('PRODUCT 2', 'output/PRODUCT_2_DOWNLOAD.zip', 'customer_download'),
    ('LEAD MAGNET', 'output/LEAD_MAGNET_DOWNLOAD.zip', 'lead_magnet'),
    ('SELLER LAUNCH BUNDLE', 'output/PASSIVE_SELLER_LAUNCH.zip', 'seller_bundle'),
)

RENDERED_FILES = (
    'output/product_1.pdf',
    'output/product_1_quick_start.pdf',
    'output/product_2.pdf',
    'output/product_2_quick_start.pdf',
    'output/lead_magnet.pdf',
)

DISTRIBUTION_FILES = (
    'output/distribution_channel_matrix.md',
    'output/primary_storefront_launch.md',
    'output/product_1_listing.md',
    'output/product_2_listing.md',
    'output/bundle_listing.md',
    'output/lead_magnet_capture.md',
    'output/payment_fulfillment_map.md',
    'output/publish_checklist.md',
)

PASSIVE_STAGE_ORDER = (
    'research',
    'research_qa',
    'strategy',
    'scope_qa',
    'production',
    'qa',
    'ship',
)

PASSIVE_STAGE_LABELS = {
    'research': 'NICHE + DEMAND RESEARCH',
    'research_qa': 'NICHE RESEARCH QA',
    'strategy': 'AUDIENCE + PRODUCT LADDER',
    'scope_qa': 'CATALOG STRATEGY QA',
    'production': 'BUILD TWO-PRODUCT FLYWHEEL',
    'qa': 'PASSIVE FACTORY OUTPUT QA',
    'ship': 'HUMAN-APPROVED PASSIVE INCOME PACKAGE',
    'approval': 'HUMAN PRODUCT PACKAGE APPROVAL',
}



def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


class PassiveLaunchDesk:
    """Read-only truth surface for the latest passive-income factory mission."""

    def __init__(self, runs_dir: Path):
        self.runs_dir = Path(runs_dir)

    @staticmethod
    def _is_passive(mission: Dict[str, Any]) -> bool:
        pack_id = str((mission.get('workflow_pack') or {}).get('pack_id') or '')
        return pack_id == 'passive_income_factory' or str(mission.get('workflow_id') or '') == 'passive_income_factory'

    def _artifact(self, mission_id: str, label: str, rel: str, kind: str) -> Dict[str, Any]:
        path = self.runs_dir / mission_id / 'workspace' / rel
        exists = path.is_file() and not path.is_symlink()
        return {
            'label': label,
            'kind': kind,
            'path': rel,
            'exists': exists,
            'size': path.stat().st_size if exists else 0,
            'sha256': _sha256(path) if exists else None,
            'url': f'/runs/{mission_id}/workspace/{rel}' if exists else None,
        }

    def _load_json(self, mission_id: str, rel: str) -> Dict[str, Any] | None:
        path = self.runs_dir / mission_id / 'workspace' / rel
        if not path.is_file() or path.is_symlink():
            return None
        try:
            raw = json.loads(path.read_text(encoding='utf-8'))
            return raw if isinstance(raw, dict) else None
        except Exception:
            return None

    @staticmethod
    def _mission_summary(mission: Dict[str, Any] | None) -> Dict[str, Any] | None:
        if not mission:
            return None
        shipped = any(
            str(step.get('agent_id') or '').lower() == 'shipper'
            and str(step.get('status') or '').upper() == 'COMPLETE'
            for step in (mission.get('steps') or [])
        )
        return {
            'id': mission.get('id'),
            'title': mission.get('title'),
            'workflow_id': mission.get('workflow_id'),
            'status': str(mission.get('status') or 'UNKNOWN').upper(),
            'approval_status': str((mission.get('approval') or {}).get('status') or 'NOT_REQUESTED').upper(),
            'host_qa': (mission.get('host_quality') or {}).get('decision'),
            'revision_count': int(mission.get('revision_count') or 0),
            'max_revisions': int(mission.get('max_revisions') or 0),
            'error': mission.get('error'),
            'shipped': shipped,
            'outbox_file': mission.get('outbox_file'),
        }

    @staticmethod
    def _passive_progress(mission: Dict[str, Any], sources: List[Dict[str, Any]], rendered: List[Dict[str, Any]], packages: List[Dict[str, Any]]) -> Dict[str, Any]:
        steps = mission.get('steps') or []
        completed = []
        running_step = None
        for step in steps:
            stage_id = str(step.get('stage_id') or '')
            status = str(step.get('status') or '').upper()
            if stage_id in PASSIVE_STAGE_ORDER and status == 'COMPLETE' and stage_id not in completed:
                completed.append(stage_id)
            if status == 'RUNNING':
                running_step = {
                    'stage_id': stage_id or None,
                    'label': step.get('label'),
                    'agent_id': step.get('agent_id'),
                    'status': status,
                    'attempt': step.get('attempt'),
                    'started_at': step.get('started_at'),
                }

        status = str(mission.get('status') or '').upper()
        next_stage = str(mission.get('next_stage_id') or '')
        approval = str((mission.get('approval') or {}).get('status') or '').upper()
        if running_step:
            current_stage = running_step.get('stage_id') or next_stage or None
            current_label = running_step.get('label') or PASSIVE_STAGE_LABELS.get(current_stage)
            active_agent = running_step.get('agent_id') or mission.get('active_agent')
        elif status == 'AWAITING_APPROVAL':
            current_stage = 'approval'
            current_label = PASSIVE_STAGE_LABELS['approval']
            active_agent = None
        else:
            current_stage = next_stage or None
            current_label = PASSIVE_STAGE_LABELS.get(current_stage, current_stage)
            active_agent = mission.get('active_agent')

        # Progress is intentionally bounded and stage-based, not a time estimate.
        # Approval and SHIPPING are not counted complete until actually observed.
        total = len(PASSIVE_STAGE_ORDER)
        completed_count = len([x for x in PASSIVE_STAGE_ORDER if x in completed])
        percent = int(round(100 * completed_count / total)) if total else 0
        if status == 'COMPLETE':
            percent = 100
        elif status == 'AWAITING_APPROVAL' and 'qa' in completed:
            percent = max(percent, 86)
        elif current_stage == 'production':
            built = sum(1 for x in sources if x.get('exists'))
            percent = max(percent, min(70, 57 + int(round((built / max(1, len(sources))) * 13))))
        elif current_stage == 'qa':
            percent = max(percent, 71)
        elif current_stage == 'ship':
            percent = max(percent, 90)

        return {
            'current_stage_id': current_stage,
            'current_stage_label': current_label,
            'active_agent': active_agent,
            'next_stage_id': next_stage or None,
            'completed_stage_ids': completed,
            'completed_stage_count': completed_count,
            'total_stage_count': total,
            'stage_progress_percent': max(0, min(100, percent)),
            'source_files_ready': sum(1 for x in sources if x.get('exists')),
            'source_files_total': len(sources),
            'rendered_files_ready': sum(1 for x in rendered if x.get('exists')),
            'rendered_files_total': len(rendered),
            'packages_ready_count': sum(1 for x in packages if x.get('exists')),
            'packages_total': len(packages),
            'approval_status': approval or 'NOT_REQUESTED',
            'running_step': running_step,
            'truth_boundary': 'Progress is derived from observed stage completion and physical local artifacts; it is not a time-to-completion estimate.',
        }

    @staticmethod
    def _published_receipt(mission: Dict[str, Any]) -> bool:
        for receipt in mission.get('external_action_receipts') or []:
            if str(receipt.get('status') or '').upper() != 'SUCCEEDED':
                continue
            kind = str(receipt.get('kind') or receipt.get('action_kind') or '').lower()
            if 'publish' in kind or 'listing' in kind:
                return True
        return False

    @staticmethod
    def _followup(mission_id: str, jobs: Iterable[Dict[str, Any]], kind: str = 'content') -> Dict[str, Any] | None:
        key = f'passive-{kind}-followup:{mission_id}'
        for job in jobs or []:
            if str(job.get('idempotency_key') or '') == key:
                return {
                    'id': job.get('id'),
                    'state': job.get('state'),
                    'mission_id': job.get('mission_id'),
                    'pack_id': job.get('pack_id'),
                    'error': job.get('error'),
                }
        return None

    def snapshot(self, missions: List[Dict[str, Any]], automation_snapshot: Dict[str, Any] | None = None, publication_snapshot: Dict[str, Any] | None = None) -> Dict[str, Any]:
        passive = [m for m in (missions or []) if self._is_passive(m)]
        if not passive:
            return {
                'version': 1,
                'available': False,
                'state': 'NOT_STARTED',
                'next_action': 'RUN_PASSIVE_COMMANDER',
                'operator_required': True,
                'packages_ready': False,
                'external_publication_verified': False,
                'truth_boundary': 'No passive factory mission exists yet. No product, publication, sale, payment, payout, or revenue is being claimed.',
                'packages': [],
                'progress': {'current_stage_id': None, 'current_stage_label': None, 'active_agent': None, 'completed_stage_ids': [], 'completed_stage_count': 0, 'total_stage_count': len(PASSIVE_STAGE_ORDER), 'stage_progress_percent': 0, 'source_files_ready': 0, 'source_files_total': len(SOURCE_FILES), 'rendered_files_ready': 0, 'rendered_files_total': len(RENDERED_FILES), 'packages_ready_count': 0, 'packages_total': len(PACKAGE_FILES), 'approval_status': 'NOT_REQUESTED'},
                'supporting_files': [],
                'distribution_followup': None,
                'distribution_mission': None,
                'distribution_files': [],
                'publish_packet': None,
                'publish_packet_url': None,
                'content_followup': None,
                'publication_ledger': {'publications': [], 'counts': {}, 'verified_bound_artifact_publications': 0},
            }

        mission = passive[0]
        mission_id = str(mission.get('id') or '')
        packages = [self._artifact(mission_id, label, rel, kind) for label, rel, kind in PACKAGE_FILES]
        rendered = [self._artifact(mission_id, Path(rel).stem.replace('_', ' ').upper(), rel, 'rendered_pdf') for rel in RENDERED_FILES]
        sources = [self._artifact(mission_id, Path(rel).name, rel, 'source') for rel in SOURCE_FILES]
        packages_ready = all(x['exists'] for x in packages)
        progress = self._passive_progress(mission, sources, rendered, packages)
        rendered_ready = all(x['exists'] for x in rendered)
        sources_ready = all(x['exists'] for x in sources)
        qa_pass = str((mission.get('host_quality') or {}).get('decision') or '').upper() == 'PASS'
        approval = str((mission.get('approval') or {}).get('status') or 'NOT_REQUESTED').upper()
        shipped = any(
            str(step.get('agent_id') or '').lower() == 'shipper'
            and str(step.get('status') or '').upper() == 'COMPLETE'
            for step in (mission.get('steps') or [])
        )
        status = str(mission.get('status') or 'UNKNOWN').upper()
        jobs = (automation_snapshot or {}).get('jobs') or []
        distribution = self._followup(mission_id, jobs, 'distribution')
        followup = self._followup(mission_id, jobs, 'content')
        distribution_mission = next((m for m in (missions or []) if distribution and str(m.get('id') or '') == str(distribution.get('mission_id') or '')), None)
        distribution_details = self._mission_summary(distribution_mission)
        distribution_files = []
        if distribution_mission:
            distribution_files = [
                self._artifact(str(distribution_mission.get('id') or ''), Path(rel).name, rel, 'distribution_output')
                for rel in DISTRIBUTION_FILES
            ]
        publish_packet = self._load_json(str(distribution_mission.get('id') or ''), 'meta/passive_publish_packet.json') if distribution_mission else None
        pub_snap = publication_snapshot or {}
        publication_rows = [
            x for x in (pub_snap.get('publications') or [])
            if distribution_mission and str(x.get('distribution_mission_id') or '') == str(distribution_mission.get('id') or '')
        ]
        publication_counts = {}
        for row in publication_rows:
            key = str(row.get('state') or 'UNKNOWN')
            publication_counts[key] = publication_counts.get(key, 0) + 1
        publication_ledger = {
            'publications': publication_rows,
            'counts': publication_counts,
            'verified_bound_artifact_publications': sum(bool(x.get('artifact_verified')) for x in publication_rows),
            'truth_boundary': pub_snap.get('truth_boundary'),
        }
        published = self._published_receipt(mission) or self._published_receipt(distribution_mission or {}) or bool(publication_ledger.get('verified_bound_artifact_publications'))

        reported_count = len(publication_rows)
        operator_required = False
        if status in {'QUEUED', 'RUNNING', 'PAUSED'}:
            state, next_action = 'BUILDING', 'LET_FARM_WORK'
        elif status == 'AWAITING_APPROVAL':
            state, next_action, operator_required = 'READY_FOR_REVIEW', 'REVIEW_AND_APPROVE_PACKAGE', True
        elif status == 'AWAITING_ACTION_APPROVAL':
            state, next_action, operator_required = 'EXTERNAL_ACTION_REVIEW', 'REVIEW_EXACT_EXTERNAL_ACTION', True
        elif status == 'ACTION_REVIEW':
            state, next_action, operator_required = 'EXTERNAL_ACTION_UNCERTAIN', 'RECONCILE_EXTERNAL_ACTION', True
        elif status == 'FAILED':
            state, next_action, operator_required = 'FAILED', 'REVIEW_FAILURE', True
        elif status == 'CANCELLED':
            state, next_action, operator_required = 'CANCELLED', 'RUN_NEW_PASSIVE_FACTORY', True
        elif status == 'COMPLETE' and approval == 'APPROVED' and shipped and distribution_details and str(distribution_details.get('status') or '') == 'AWAITING_APPROVAL':
            state, next_action, operator_required = 'DISTRIBUTION_READY_FOR_REVIEW', 'REVIEW_DISTRIBUTION_PREP', True
        elif status == 'COMPLETE' and approval == 'APPROVED' and shipped and distribution and str(distribution.get('state') or '') == 'WAITING_HUMAN':
            state, next_action, operator_required = 'DISTRIBUTION_READY_FOR_REVIEW', 'REVIEW_DISTRIBUTION_PREP', True
        elif published:
            state, next_action = 'PUBLICATION_VERIFIED', 'MONITOR_VERIFIED_SALES_AND_CONTENT'
        elif reported_count:
            state, next_action, operator_required = 'PUBLICATION_REPORTED_UNVERIFIED', 'VERIFY_REPORTED_STOREFRONT_STATE', True
        elif publish_packet and str(publish_packet.get('status') or '') == 'READY_FOR_OPERATOR_SETUP':
            state, next_action, operator_required = 'STOREFRONT_SETUP_REQUIRED', 'COMPLETE_SELECTED_STOREFRONT_SETUP', True
        elif publish_packet and str(publish_packet.get('status') or '') == 'PROVIDER_REVIEW_REQUIRED':
            state, next_action, operator_required = 'PROVIDER_REVIEW_REQUIRED', 'REVIEW_PROVIDER_SELECTION', True
        elif publish_packet and str(publish_packet.get('status') or '') == 'BLOCKED_LOCAL_PRECONDITION':
            state, next_action, operator_required = 'PUBLISH_PACKET_BLOCKED', 'REVIEW_LOCAL_PACKET_BLOCKER', True
        elif status == 'COMPLETE' and approval == 'APPROVED' and shipped and distribution and followup:
            state, next_action = 'LOCAL_PACKAGE_COMPLETE', 'DISTRIBUTION_AND_CONTENT_QUEUED'
        elif status == 'COMPLETE' and approval == 'APPROVED' and shipped:
            state, next_action = 'LOCAL_PACKAGE_COMPLETE', 'WAIT_FOR_PASSIVE_HANDOFFS'
        elif status == 'COMPLETE':
            state, next_action = 'LOCAL_COMPLETE', 'REVIEW_LOCAL_RESULT'
        else:
            state, next_action = status, 'REVIEW_STATE'

        return {
            'version': 1,
            'available': True,
            'state': state,
            'next_action': next_action,
            'operator_required': operator_required,
            'mission': {
                'id': mission_id,
                'title': mission.get('title'),
                'status': status,
                'created_at': mission.get('created_at'),
                'completed_at': mission.get('completed_at'),
                'approval_status': approval,
                'host_qa': (mission.get('host_quality') or {}).get('decision'),
                'revision_count': int(mission.get('revision_count') or 0),
                'max_revisions': int(mission.get('max_revisions') or 0),
                'outbox_file': mission.get('outbox_file'),
                'error': mission.get('error'),
                'shipped': shipped,
            },
            'sources_ready': sources_ready,
            'rendered_ready': rendered_ready,
            'packages_ready': packages_ready,
            'qa_pass': qa_pass,
            'progress': progress,
            'external_publication_verified': published,
            'packages': packages,
            'rendered_files': rendered,
            'supporting_files': sources,
            'distribution_followup': distribution,
            'distribution_mission': distribution_details,
            'distribution_files': distribution_files,
            'publish_packet': publish_packet,
            'publish_packet_url': (f'/runs/{distribution_mission.get("id")}/workspace/meta/passive_publish_packet.json' if distribution_mission and publish_packet else None),
            'publication_ledger': publication_ledger,
            'content_followup': followup,
            'truth_boundary': (
                'Local product files and mission state are host-observed. '
                + ('A successful publish/listing receipt is recorded. ' if published else 'No successful external publication/listing receipt is recorded. ')
                + 'A local package is not a sale; a sale is not settlement, payout, bank arrival, or withdrawable cash.'
            ),
        }
