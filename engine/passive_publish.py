from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, Iterable


FACTORY_PACKAGES = {
    'product_1': 'output/PRODUCT_1_DOWNLOAD.zip',
    'product_2': 'output/PRODUCT_2_DOWNLOAD.zip',
    'lead_magnet': 'output/LEAD_MAGNET_DOWNLOAD.zip',
}

DISTRIBUTION_DOCS = {
    'strategy': 'plans/distribution_strategy.md',
    'channel_matrix': 'output/distribution_channel_matrix.md',
    'primary_launch': 'output/primary_storefront_launch.md',
    'product_1_listing': 'output/product_1_listing.md',
    'product_2_listing': 'output/product_2_listing.md',
    'bundle_listing': 'output/bundle_listing.md',
    'lead_magnet_capture': 'output/lead_magnet_capture.md',
    'payment_fulfillment_map': 'output/payment_fulfillment_map.md',
    'publish_checklist': 'output/publish_checklist.md',
}

PROVIDER_LABELS = {
    'direct_stripe_wix': 'Direct Stripe + Wix',
    'gumroad': 'Gumroad',
    'payhip': 'Payhip',
    'lemon_squeezy': 'Lemon Squeezy',
    'ko_fi': 'Ko-fi',
    'other': 'Other / custom provider',
}

PROVIDER_MARKER = re.compile(
    r'(?im)^\s*PRIMARY_PROVIDER\s*:\s*(direct_stripe_wix|gumroad|payhip|lemon_squeezy|ko_fi|other)\s*$'
)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False)


def _artifact(root: Path, rel: str, *, role: str) -> Dict[str, Any]:
    path = root / rel
    exists = path.is_file() and not path.is_symlink()
    return {
        'role': role,
        'path': rel,
        'exists': exists,
        'size': path.stat().st_size if exists else 0,
        'sha256': _sha256(path) if exists else None,
    }


def _read(root: Path, rel: str) -> str:
    path = root / rel
    if not path.is_file() or path.is_symlink():
        return ''
    return path.read_text(encoding='utf-8', errors='replace')


def _shipped(mission: Dict[str, Any]) -> bool:
    return any(
        str(step.get('agent_id') or '').lower() == 'shipper'
        and str(step.get('status') or '').upper() == 'COMPLETE'
        for step in (mission.get('steps') or [])
    )


class PassivePublishPacketBuilder:
    """Compile a deterministic, host-owned publish handoff after local distribution SHIPPING.

    This builder performs no external network I/O. It cannot create accounts, accept terms,
    connect payment accounts, publish listings, charge buyers, or infer external state.
    """

    version = 1

    @staticmethod
    def _mission_ready(mission: Dict[str, Any], expected_pack: str) -> bool:
        return (
            str(mission.get('status') or '').upper() == 'COMPLETE'
            and str((mission.get('workflow_pack') or {}).get('pack_id') or '') == expected_pack
            and str((mission.get('approval') or {}).get('status') or '').upper() == 'APPROVED'
            and str((mission.get('host_quality') or {}).get('decision') or '').upper() == 'PASS'
            and _shipped(mission)
        )

    @staticmethod
    def _provider(strategy_text: str, launch_text: str) -> Dict[str, Any]:
        sm = PROVIDER_MARKER.search(strategy_text or '')
        lm = PROVIDER_MARKER.search(launch_text or '')
        strategy = sm.group(1) if sm else None
        launch = lm.group(1) if lm else None
        if strategy and launch and strategy == launch:
            return {'id': strategy, 'label': PROVIDER_LABELS[strategy], 'verified_marker_match': True}
        if strategy and not launch:
            return {'id': strategy, 'label': PROVIDER_LABELS[strategy], 'verified_marker_match': False}
        if launch and not strategy:
            return {'id': launch, 'label': PROVIDER_LABELS[launch], 'verified_marker_match': False}
        return {'id': None, 'label': None, 'verified_marker_match': False}

    def build(
        self,
        factory_mission: Dict[str, Any],
        distribution_mission: Dict[str, Any],
        factory_root: Path,
        distribution_root: Path,
    ) -> Dict[str, Any]:
        factory_root = Path(factory_root)
        distribution_root = Path(distribution_root)

        provider = self._provider(
            _read(distribution_root, DISTRIBUTION_DOCS['strategy']),
            _read(distribution_root, DISTRIBUTION_DOCS['primary_launch']),
        )

        factory_ready = self._mission_ready(factory_mission, 'passive_income_factory')
        distribution_ready = self._mission_ready(distribution_mission, 'passive_distribution_prep')

        factory_assets = {
            key: _artifact(factory_root, rel, role='buyer_download')
            for key, rel in FACTORY_PACKAGES.items()
        }
        dist_assets = {
            key: _artifact(distribution_root, rel, role='approved_distribution_copy')
            for key, rel in DISTRIBUTION_DOCS.items()
        }

        required_factory = ['product_1', 'product_2', 'lead_magnet']
        required_dist = list(DISTRIBUTION_DOCS)
        missing = []
        for key in required_factory:
            if not factory_assets[key]['exists']:
                missing.append(f"factory:{factory_assets[key]['path']}")
        for key in required_dist:
            if not dist_assets[key]['exists']:
                missing.append(f"distribution:{dist_assets[key]['path']}")

        products = [
            {
                'product_key': 'product_1',
                'listing': dist_assets['product_1_listing'],
                'delivery_files': [factory_assets['product_1']],
                'external_action': 'listing.publish',
            },
            {
                'product_key': 'product_2',
                'listing': dist_assets['product_2_listing'],
                'delivery_files': [factory_assets['product_2']],
                'external_action': 'listing.publish',
            },
            {
                'product_key': 'bundle',
                'listing': dist_assets['bundle_listing'],
                'delivery_files': [factory_assets['product_1'], factory_assets['product_2']],
                'external_action': 'listing.publish',
            },
            {
                'product_key': 'lead_magnet',
                'listing': dist_assets['lead_magnet_capture'],
                'delivery_files': [factory_assets['lead_magnet']],
                'external_action': 'lead_capture.publish',
            },
        ]

        blockers = [
            {
                'id': 'provider_account_access',
                'status': 'HUMAN_ACTION_REQUIRED',
                'description': 'Log in to or create the selected provider account. ULTRON does not infer account existence.',
            },
            {
                'id': 'provider_terms',
                'status': 'HUMAN_ACTION_REQUIRED_IF_PRESENTED',
                'description': 'Review and accept provider terms only when the provider presents them.',
            },
            {
                'id': 'identity_tax_payment_setup',
                'status': 'HUMAN_ACTION_REQUIRED_IF_REQUIRED_BY_PROVIDER',
                'description': 'Complete identity, tax, payout, or payment-account setup only when required by the selected provider.',
            },
            {
                'id': 'external_publish_approval',
                'status': 'HUMAN_ACTION_REQUIRED',
                'description': 'Approve the exact external listing/publication action after reviewing the bound packet.',
            },
        ]
        receipt_contract = {
            'required_for_verified_publication': [
                'provider',
                'product_key',
                'action_kind',
                'status',
                'external_listing_id_or_equivalent',
                'public_url_or_provider_receipt_reference',
                'observed_at',
                'published_artifact_sha256',
            ],
            'success_status': 'SUCCEEDED',
            'publication_rule': (
                'A listing is VERIFIED_PUBLISHED only after an external provider/public observation supplies '
                'the required receipt fields and status=SUCCEEDED. Local files, a publish packet, a checkout draft, '
                'or a user intention to publish never satisfy this rule.'
            ),
        }

        preconditions = {
            'factory_complete_approved_qa_shipped': factory_ready,
            'distribution_complete_approved_qa_shipped': distribution_ready,
            'provider_marker_match': bool(provider.get('verified_marker_match')),
            'required_artifacts_present': not missing,
        }
        if all(preconditions.values()):
            status = 'READY_FOR_OPERATOR_SETUP'
        elif not provider.get('verified_marker_match'):
            status = 'PROVIDER_REVIEW_REQUIRED'
        else:
            status = 'BLOCKED_LOCAL_PRECONDITION'

        packet = {
            'version': self.version,
            'status': status,
            'factory_mission_id': factory_mission.get('id'),
            'distribution_mission_id': distribution_mission.get('id'),
            'provider': provider,
            'preconditions': preconditions,
            'missing_artifacts': missing,
            'source_artifacts': {
                'factory': factory_assets,
                'distribution': dist_assets,
            },
            'catalog_actions': products,
            'operator_blockers': blockers,
            'receipt_contract': receipt_contract,
            'execution': {
                'external_connector_configured': False,
                'mode': 'MANUAL_EXTERNAL_GATE',
                'next_safe_step': (
                    'Complete only the selected provider account prerequisites, then review the exact bound listing/action '
                    'before any publish attempt. Do not mark publication complete without a receipt matching receipt_contract.'
                ),
            },
            'truth_boundary': (
                'This packet proves only that approved local artifacts were mapped to a selected storefront route. '
                'It does not prove account readiness, publication, a sale, successful payment, settlement, payout, bank arrival, '
                'or withdrawable cash.'
            ),
        }
        packet['packet_hash'] = hashlib.sha256(_canonical(packet).encode('utf-8')).hexdigest()
        return packet

    @staticmethod
    def write(packet: Dict[str, Any], distribution_root: Path) -> Path:
        root = Path(distribution_root)
        meta = root / 'meta'
        meta.mkdir(parents=True, exist_ok=True)
        path = meta / 'passive_publish_packet.json'
        tmp = path.with_suffix('.json.tmp')
        tmp.write_text(json.dumps(packet, indent=2, ensure_ascii=False, sort_keys=True), encoding='utf-8')
        tmp.replace(path)
        return path

)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False)


def _artifact(root: Path, rel: str, *, role: str) -> Dict[str, Any]:
    path = root / rel
    exists = path.is_file() and not path.is_symlink()
    return {
        'role': role,
        'path': rel,
        'exists': exists,
        'size': path.stat().st_size if exists else 0,
        'sha256': _sha256(path) if exists else None,
    }


def _read(root: Path, rel: str) -> str:
    path = root / rel
    if not path.is_file() or path.is_symlink():
        return ''
    return path.read_text(encoding='utf-8', errors='replace')


def _shipped(mission: Dict[str, Any]) -> bool:
    return any(
        str(step.get('agent_id') or '').lower() == 'shipper'
        and str(step.get('status') or '').upper() == 'COMPLETE'
        for step in (mission.get('steps') or [])
    )


class PassivePublishPacketBuilder:
    """Compile a deterministic, host-owned publish handoff after local distribution SHIPPING.

    This builder performs no external network I/O. It cannot create accounts, accept terms,
    connect payment accounts, publish listings, charge buyers, or infer external state.
    """

    version = 1

    @staticmethod
    def _mission_ready(mission: Dict[str, Any], expected_pack: str) -> bool:
        return (
            str(mission.get('status') or '').upper() == 'COMPLETE'
            and str((mission.get('workflow_pack') or {}).get('pack_id') or '') == expected_pack
            and str((mission.get('approval') or {}).get('status') or '').upper() == 'APPROVED'
            and str((mission.get('host_quality') or {}).get('decision') or '').upper() == 'PASS'
            and _shipped(mission)
        )

    @staticmethod
    def _provider(strategy_text: str, launch_text: str) -> Dict[str, Any]:
        sm = PROVIDER_MARKER.search(strategy_text or '')
        lm = PROVIDER_MARKER.search(launch_text or '')
        strategy = sm.group(1) if sm else None
        launch = lm.group(1) if lm else None
        if strategy and launch and strategy == launch:
            return {'id': strategy, 'label': PROVIDER_LABELS[strategy], 'verified_marker_match': True}
        if strategy and not launch:
            return {'id': strategy, 'label': PROVIDER_LABELS[strategy], 'verified_marker_match': False}
        if launch and not strategy:
            return {'id': launch, 'label': PROVIDER_LABELS[launch], 'verified_marker_match': False}
        return {'id': None, 'label': None, 'verified_marker_match': False}

    def build(
        self,
        factory_mission: Dict[str, Any],
        distribution_mission: Dict[str, Any],
        factory_root: Path,
        distribution_root: Path,
    ) -> Dict[str, Any]:
        factory_root = Path(factory_root)
        distribution_root = Path(distribution_root)

        provider = self._provider(
            _read(distribution_root, DISTRIBUTION_DOCS['strategy']),
            _read(distribution_root, DISTRIBUTION_DOCS['primary_launch']),
        )

        factory_ready = self._mission_ready(factory_mission, 'passive_income_factory')
        distribution_ready = self._mission_ready(distribution_mission, 'passive_distribution_prep')

        factory_assets = {
            key: _artifact(factory_root, rel, role='buyer_download')
            for key, rel in FACTORY_PACKAGES.items()
        }
        dist_assets = {
            key: _artifact(distribution_root, rel, role='approved_distribution_copy')
            for key, rel in DISTRIBUTION_DOCS.items()
        }

        required_factory = ['product_1', 'product_2', 'lead_magnet']
        required_dist = list(DISTRIBUTION_DOCS)
        missing = []
        for key in required_factory:
            if not factory_assets[key]['exists']:
                missing.append(f"factory:{factory_assets[key]['path']}")
        for key in required_dist:
            if not dist_assets[key]['exists']:
                missing.append(f"distribution:{dist_assets[key]['path']}")

        products = [
            {
                'product_key': 'product_1',
                'listing': dist_assets['product_1_listing'],
                'delivery_files': [factory_assets['product_1']],
                'external_action': 'listing.publish',
            },
            {
                'product_key': 'product_2',
                'listing': dist_assets['product_2_listing'],
                'delivery_files': [factory_assets['product_2']],
                'external_action': 'listing.publish',
            },
            {
                'product_key': 'bundle',
                'listing': dist_assets['bundle_listing'],
                'delivery_files': [factory_assets['product_1'], factory_assets['product_2']],
                'external_action': 'listing.publish',
            },
            {
                'product_key': 'lead_magnet',
                'listing': dist_assets['lead_magnet_capture'],
                'delivery_files': [factory_assets['lead_magnet']],
                'external_action': 'lead_capture.publish',
            },
        ]

        blockers = [
            {
                'id': 'provider_account_access',
                'status': 'HUMAN_ACTION_REQUIRED',
                'description': 'Log in to or create the selected provider account. ULTRON does not infer account existence.',
            },
            {
                'id': 'provider_terms',
                'status': 'HUMAN_ACTION_REQUIRED_IF_PRESENTED',
                'description': 'Review and accept provider terms only when the provider presents them.',
            },
            {
                'id': 'identity_tax_payment_setup',
                'status': 'HUMAN_ACTION_REQUIRED_IF_REQUIRED_BY_PROVIDER',
                'description': 'Complete identity, tax, payout, or payment-account setup only when required by the selected provider.',
            },
            {
                'id': 'external_publish_approval',
                'status': 'HUMAN_ACTION_REQUIRED',
                'description': 'Approve the exact external listing/publication action after reviewing the bound packet.',
            },
        ]

        receipt_contract = {
            'required_for_verified_publication': [
                'provider',
                'product_key',
                'action_kind',
                'status',
                'external_listing_id_or_equivalent',
                'public_url_or_provider_receipt_reference',
                'observed_at',
                'published_artifact_sha256',
            ],
            'success_status': 'SUCCEEDED',
            'publication_rule': (
                'A listing is VERIFIED_PUBLISHED only after an external provider/public observation supplies '
                'the required receipt fields and status=SUCCEEDED. Local files, a publish packet, a checkout draft, '
                'or a user intention to publish never satisfy this rule.'
            ),
        }

        preconditions = {
            'factory_complete_approved_qa_shipped': factory_ready,
            'distribution_complete_approved_qa_shipped': distribution_ready,
            'provider_marker_match': bool(provider.get('verified_marker_match')),
            'required_artifacts_present': not missing,
        }
        if all(preconditions.values()):
            status = 'READY_FOR_OPERATOR_SETUP'
        elif not provider.get('verified_marker_match'):
            status = 'PROVIDER_REVIEW_REQUIRED'
        else:
            status = 'BLOCKED_LOCAL_PRECONDITION'

        packet = {
            'version': self.version,
            'status': status,
            'factory_mission_id': factory_mission.get('id'),
            'distribution_mission_id': distribution_mission.get('id'),
            'provider': provider,
            'preconditions': preconditions,
            'missing_artifacts': missing,
            'source_artifacts': {
                'factory': factory_assets,
                'distribution': dist_assets,
            },
            'catalog_actions': products,
            'operator_blockers': blockers,
            'receipt_contract': receipt_contract,
            'execution': {
                'external_connector_configured': False,
                'mode': 'MANUAL_EXTERNAL_GATE',
                'next_safe_step': (
                    'Complete only the selected provider account prerequisites, then review the exact bound listing/action '
                    'before any publish attempt. Do not mark publication complete without a receipt matching receipt_contract.'
                ),
            },
            'truth_boundary': (
                'This packet proves only that approved local artifacts were mapped to a selected storefront route. '
                'It does not prove account readiness, publication, a sale, successful payment, settlement, payout, bank arrival, '
                'or withdrawable cash.'
            ),
        }
        packet['packet_hash'] = hashlib.sha256(_canonical(packet).encode('utf-8')).hexdigest()
        return packet

    @staticmethod
    def write(packet: Dict[str, Any], distribution_root: Path) -> Path:
        root = Path(distribution_root)
        meta = root / 'meta'
        meta.mkdir(parents=True, exist_ok=True)
        path = meta / 'passive_publish_packet.json'
        tmp = path.with_suffix('.json.tmp')
        tmp.write_text(json.dumps(packet, indent=2, ensure_ascii=False, sort_keys=True), encoding='utf-8')
        tmp.replace(path)
        return path
