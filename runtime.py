#!/usr/bin/env python3
from __future__ import annotations

import hmac
import json
import os
import secrets
import threading
import time
from http.server import SimpleHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from engine.runtime_lock import RuntimeSingletonLock

# Fence maintenance before source capture or execution-module imports. The lock
# also rejects an interrupted update whose OS owner has already exited.
RUNTIME_SINGLETON = RuntimeSingletonLock(Path(__file__).resolve().parent / 'data' / 'runtime.singleton.lock')

from engine.source_identity import source_fingerprint, require_source_identity

# Pin Python source before importing the execution modules. Later file hashes
# must not certify old imported code as a freshly loaded repair.
_RUNTIME_IMPORT_SOURCE = source_fingerprint(Path(__file__).resolve().parent, code_only=True)

from engine.artifacts import ArtifactStore
from engine.permissions import CapabilityRegistry
from engine.providers import build_provider
from engine.runner import WorkflowEngine
from engine.memory import MemoryStore
from engine.evidence import EvidenceLedger
from engine.httpauth import is_allowed_host, is_allowed_origin, token_ok
from engine.bounded_http import BoundedThreadingHTTPServer
from engine.power import PowerBroker
from engine.hosttools import HostToolBroker
from engine.connectors import ExternalActionBroker
from engine.recipes import ActionRecipeRegistry
from engine.packs import WorkflowPackRegistry
from engine.queueing import AutomationQueue, QueueError
from engine.agent_supervisor import AgentSupervisor
from engine.commander import CommanderBatchRouter, CommanderBatchError
from engine.price_pipeline import PricePipeline
from engine.price_outreach import PriceOutreach
from engine.revenue import PriceMarketingRevenueOS, RevenueError
from engine.readiness import RevenueLaunchDoctor, ReadinessError
from engine.conversion import ClientConversionOS, ConversionError
from engine.marketplace import DigitalMarketplaceDesk, MarketplaceError
from engine.farm_control import FarmControlPlane, FarmControlError
from engine.active_cash import ActiveCashEngine, ActiveCashError
from engine.buyer_scout import BuyerScoutOS, BuyerScoutError
from engine.application_conversion import ApplicationConversionDesk, ApplicationConversionError
from engine.application_followthrough import plan_followthrough
from engine.cash_closer import CashCloserDesk, CashCloserError
from engine.outreach_bridge import OutreachConnectorBridge, OutreachBridgeError
from engine.price_marketing_learning import PriceMarketingConversionLearning
from engine.price_marketing_reconciliation import PriceMarketingReconciliation, PriceMarketingReconciliationError
from engine.price_marketing_outcome_observer import PriceMarketingOutcomeObserver, OutcomeObserverError
from engine.connector_work import ConnectorWorkQueue, ConnectorWorkError
from engine.payment_router import PaymentCloseRouter, PaymentRouterError
from engine.payment_connector import PaymentConnectorBridge, PaymentConnectorError
from engine.direct_sales import DirectSaleIntakeRouter, DirectSaleError
from engine.external_evidence import ExternalEvidenceVault
from engine.evidence_renewal import EvidenceRenewalLedger
from engine.fulfillment import FulfillmentService, PACKAGES, FulfillmentError
from engine.client_projects import ClientProjects, ProjectError
from engine.client_delivery import ClientDeliveryPackets, ClientDeliveryError
from engine.review_resources import ReviewResources
from engine.revision_jobs import RevisionJobs
from engine.revision_acceptance import RevisionAcceptanceDesk, RevisionAcceptanceError
from engine.content import ContentPilot
from engine.publication import PublicationDesk
from engine.short_video_publish import ShortVideoPublishDesk, ShortVideoPublishError
from engine.short_video_social import ShortVideoSocialDesk, SocialConnectorError
from engine.short_video_social_supervisor import ShortVideoSocialSupervisor
from engine.campaigns import CampaignLinks
from engine.inquiries import InquiryLedger
from engine.affiliate import AffiliateLedger, AffiliateError
from engine.state import StateStore, utcnow
from engine.watcher import InboxWatcher
from engine.workflows import WorkflowRegistry
from engine.workspace import WorkspaceManager
from engine.swarm import SwarmRegistry
from engine.passive_launch import PassiveLaunchDesk
from engine.passive_publication import PassivePublicationLedger, PassivePublicationError
from engine.cancel_policy import protected_cancel_requires_force, protected_schedule_pause_requires_force

ROOT = Path(__file__).resolve().parent
FRONTEND = ROOT / 'frontend'
DATA = ROOT / 'data'
RUNS = ROOT / 'runs'
OUTBOX = ROOT / 'outbox'
INBOX = ROOT / 'inbox'
CONFIG = ROOT / 'config'
HOST = os.environ.get('ULTRON_HOST', '127.0.0.1')
PORT = int(os.environ.get('ULTRON_PORT', '8765'))
MODE = os.environ.get('ULTRON_MODE', 'simulation').strip().lower()
WEBHOOK_TOKEN = os.environ.get('ULTRON_WEBHOOK_TOKEN', '').strip()
_configured_api_token = os.environ.get('ULTRON_API_TOKEN', '').strip()
if _configured_api_token and len(_configured_api_token) < 16:
    raise RuntimeError('ULTRON_API_TOKEN must be at least 16 characters when explicitly configured')
API_TOKEN = _configured_api_token or secrets.token_urlsafe(32)

def default_state():
    return {
        'version': '0.50', 'booted_at': utcnow(), 'event_seq': 0,
        'missions': [], 'events': [], 'agents': [],
        'runtime': {'mode': MODE, 'event_stream': True, 'workspace_tools': True, 'watcher': True, 'semantic_ingestion': True, 'provider_bridge': provider.name if 'provider' in globals() else MODE, 'native_provider_projection': MODE == 'starnet', 'deterministic_quality_gate': True, 'evidence_lineage': True, 'token_budgets': True, 'crash_recovery': True, 'delivery_policy': 'human_approved_shipping', 'persistent_memory': True, 'research_evidence_ledger': True, 'human_approval_gate': True, 'shipping_agent': True, 'floor_roles': 5, 'commander_power_console': True, 'host_tool_broker': True, 'controlled_external_actions': True, 'external_action_double_approval': True, 'action_recipe_bay': True, 'raw_external_actions_enabled': False, 'generic_external_actions_disabled': True, 'host_shell_is_not_a_sandbox': True, 'workflow_packs': True, 'automation_queue': True, 'durable_scheduler': True, 'agent_supervisor': True, 'scheduler_never_auto_approves': True, 'price_marketing_revenue_os': True, 'sales_crm': True, 'revenue_review_inbox': True, 'live_prospect_scout': True, 'prospect_false_positive_second_pass': True, 'auto_sales_pack_from_scout': True, 'revenue_launch_doctor': True, 'active_oracle_web_probe': True, 'commander_revenue_inbox': True, 'field_visit_logging': True, 'follow_up_due_queue': True, 'batch_sales_pack_review': True, 'client_conversion_os': True, 'truthful_signed_paid_attestations': True, 'client_onboarding_gate': True, 'fulfillment_kickoff_queue': True, 'digital_marketplace_truth_ledger': True, 'money_lane_control_plane': True, 'live_commander_launch_desk': True, 'canonical_lane_merge': True, 'revision_acceptance_gate': True, 'client_delivery_packets': True, 'content_publication_desk': True, 'affiliate_truth_ledger': True, 'external_evidence_vault': True, 'active_cash_engine': True, 'non_price_cash_first': True, 'active_cash_buyer_scout': True, 'buyer_scout_auto_import': True, 'autonomous_buyer_scout': True, 'cash_closer_desk': True, 'human_approved_outreach': True, 'outcome_informed_price_marketing_ranking': True, 'autonomous_price_marketing_refill': True, 'etsy_continuous_demand_factory': True, 'five_service_continuous_demand_factory': True, 'price_marketing_conversion_learning': True, 'exact_draft_send_approval_gate': True, 'connector_handoff_bridge': True, 'gmail_draft_handoff': True, 'provider_id_sync': True, 'payment_close_router': True, 'verified_paid_fulfillment': True, 'connector_work_queue': True, 'connector_receipt_gate': True, 'payment_connector_bridge': True, 'stripe_payment_links_bridge': True, 'stripe_settlement_receipt_bridge': True, 'stripe_settlement_reconciliation': True, 'stripe_payout_observation_journal': True, 'idempotent_paid_fulfillment': True, 'direct_stripe_sales_router': True, 'morning_launch_queue': True, 'commander_one_prompt': True, 'commander_build_only': True, 'passive_publication_truth_ledger': True},
        'metrics': {
            'runs': 0, 'completed': 0, 'failed': 0, 'cancelled': 0, 'revisions': 0, 'spend': 0.0,
            'input_tokens': 0, 'output_tokens': 0, 'tool_writes': 0, 'triggered': 0, 'ingested_files': 0, 'extracted_chars': 0, 'provider_events': 0, 'provider_tool_events': 0, 'quality_downgrades': 0, 'budget_failures': 0, 'recovered_missions': 0, 'approval_requests': 0, 'approvals': 0, 'approval_rejections': 0, 'approval_stale': 0, 'memories_committed': 0, 'memory_candidates': 0, 'evidence_sources': 0, 'tool_backed_sources': 0, 'power_grants': 0, 'power_revokes': 0, 'host_tool_requests': 0, 'host_tool_execs': 0, 'host_tool_denials': 0, 'external_action_plans': 0, 'external_action_approvals': 0, 'external_action_rejections': 0, 'external_action_execs': 0, 'external_action_failures': 0, 'external_action_uncertain': 0, 'action_recipe_plans': 0, 'raw_external_action_blocks': 0, 'automation_jobs_queued': 0, 'automation_jobs_started': 0, 'automation_schedule_fires': 0,
        },
    }


provider = build_provider(MODE)
LOCAL_WEB_RESEARCH = str(os.environ.get('ULTRON_LOCAL_WEB_RESEARCH', '')).strip().lower() in {'1','true','yes','on'}
LIVE_RESEARCH = (provider.name == 'starnet') or (provider.name == 'ollama' and LOCAL_WEB_RESEARCH)
store = StateStore(DATA / 'state.json', default_state)

def _enforce_cash_machine_focus_config():
    """Normalize only durable cash-machine invariants; never reset strategy at boot."""
    offers_path = CONFIG / 'active_cash_offers.json'
    try:
        offers_data = json.loads(offers_path.read_text(encoding='utf-8-sig'))
        changed = False

        blocked = [str(x or '').strip().lower() for x in (offers_data.get('blocked_source_hosts') or []) if str(x or '').strip()]
        for host in ('upwork.com', 'fiverr.com', 'etsy.com'):
            if host not in blocked:
                blocked.append(host)
                changed = True
        offers_data['blocked_source_hosts'] = blocked

        policy = (
            'TODAY CASH / MONETIZATION MODE: convert existing sent applications and replies first; keep the verified live '
            '$29 Restaurant Direct-Order Starter Kit active for zero-cost owned distribution; use only bounded fresh short-cycle '
            'opportunity refills when backlog is low. Upwork/Connects, Fiverr paid routes, Etsy spend, paid ads, application fees, '
            'stale/expired links, legacy $19 promotion, and disabled $49/$149 tiers remain blocked.'
        )
        if offers_data.get('policy') != policy:
            offers_data['policy'] = policy
            changed = True
        if int(offers_data.get('version') or 0) < 6:
            offers_data['version'] = 6
            changed = True

        enable_priority = {
            'direct_employer_application': 210,
            'life_science_b2b_prospecting': 190,
            'ai_microservice': 135,
            'white_label_fulfillment': 125,
            'restaurant_starter_29': 200,
        }
        force_disabled = {'direct_digital_product', 'restaurant_growth_49', 'price_marketing_custom_149'}

        for row in offers_data.get('offers', []):
            oid = str(row.get('id') or '')
            if oid in enable_priority:
                if not bool(row.get('enabled')):
                    row['enabled'] = True
                    changed = True
                desired = int(enable_priority[oid])
                if int(row.get('cash_priority') or 0) != desired:
                    row['cash_priority'] = desired
                    changed = True
            elif oid in force_disabled:
                if bool(row.get('enabled')):
                    row['enabled'] = False
                    changed = True
                if int(row.get('cash_priority') or 0) != 0:
                    row['cash_priority'] = 0
                    changed = True

            if oid == 'restaurant_starter_29':
                canonical = {
                    'readiness': 'LIVE_AUTODELIVERY',
                    'checkout_url': 'https://buy.stripe.com/cNi6oIbOA2ch7hh4m54F20c',
                    'stripe_payment_link_id': 'plink_1UNxA8IVP6IwaaNgI4mDu5oC',
                    'delivery_url': 'https://github.com/rileyman211/AI-Agent-Farm/tree/main/buyer-delivery/restaurant-starter-29',
                }
                for key, value in canonical.items():
                    if row.get(key) != value:
                        row[key] = value
                        changed = True
            elif oid == 'restaurant_growth_49':
                if row.get('readiness') != 'DISABLED_REBUILD_REQUIRED':
                    row['readiness'] = 'DISABLED_REBUILD_REQUIRED'
                    changed = True
                if row.get('checkout_url'):
                    row['checkout_url'] = ''
                    changed = True
            elif oid == 'price_marketing_custom_149':
                if row.get('readiness') != 'DISABLED_REVALIDATION_REQUIRED':
                    row['readiness'] = 'DISABLED_REVALIDATION_REQUIRED'
                    changed = True
                if row.get('checkout_url'):
                    row['checkout_url'] = ''
                    changed = True
            elif oid == 'direct_digital_product':
                if row.get('readiness') != 'RETIRED_LEGACY_19':
                    row['readiness'] = 'RETIRED_LEGACY_19'
                    changed = True

        if changed:
            text = json.dumps(offers_data, ensure_ascii=False, indent=2) + '\n'
            offers_path.write_text(text, encoding='utf-8')
            last_good = CONFIG / 'active_cash_offers.last_good.json'
            last_good.write_text(text, encoding='utf-8')
    except Exception as exc:
        raise RuntimeError(f'could not enforce canonical cash-machine focus: {exc}') from exc

_enforce_cash_machine_focus_config()
# Intentional boot normalization is complete; pin configuration before any
# execution registry caches it, and verify early imports still match their source.
require_source_identity(ROOT, _RUNTIME_IMPORT_SOURCE, code_only=True)
RUNTIME_LOADED_SOURCE = source_fingerprint(ROOT)
permissions = CapabilityRegistry(CONFIG / 'agents.json')
workflows = WorkflowRegistry(CONFIG / 'workflows')
artifacts = ArtifactStore(RUNS, OUTBOX)
workspace = WorkspaceManager(RUNS, permissions)
memory = MemoryStore(DATA / 'memory.sqlite3')
evidence = EvidenceLedger(workspace)
power = PowerBroker(DATA / 'power_grants.json')
host_tools = HostToolBroker(ROOT, RUNS, power)
action_recipes = ActionRecipeRegistry(CONFIG / 'action_recipes.json')
workflow_packs = WorkflowPackRegistry(CONFIG / 'workflow_packs.json')
swarm = SwarmRegistry(CONFIG / 'swarm.json')
external_actions = ExternalActionBroker(CONFIG / 'connectors.json', DATA / 'external_action_ledger.json', workspace_root_provider=workspace.root)
engine = WorkflowEngine(store, workflows, permissions, artifacts, workspace, provider, MODE, memory=memory, evidence=evidence, power=power, host_tools=host_tools, external_actions=external_actions, action_recipes=action_recipes, swarm=swarm)
watcher = InboxWatcher(INBOX, engine, workspace, store)
require_source_identity(ROOT, _RUNTIME_IMPORT_SOURCE, code_only=True)
require_source_identity(ROOT, RUNTIME_LOADED_SOURCE)
watcher.start()
automation = AutomationQueue(DATA / 'automation.sqlite3', workflow_packs, engine, store, max_concurrency=int(os.environ.get('ULTRON_AUTOMATION_CONCURRENCY', str(swarm.physical_concurrency)) or swarm.physical_concurrency))
review_resources = ReviewResources(ROOT, DATA / 'resource_reviews.sqlite3')
revision_jobs = RevisionJobs(review_resources, automation)
revision_acceptance = RevisionAcceptanceDesk(review_resources, DATA)
fulfillment = FulfillmentService(automation)
client_projects = ClientProjects(automation, fulfillment, store, workspace)
client_delivery = ClientDeliveryPackets(client_projects, DATA / 'client_delivery')
require_source_identity(ROOT, _RUNTIME_IMPORT_SOURCE, code_only=True)
require_source_identity(ROOT, RUNTIME_LOADED_SOURCE)
automation.start()

def _ensure_etsy_demand_lane():
    path = CONFIG / 'etsy_demand_monitor.json'
    try:
        cfg = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
    except Exception as exc:
        store.event('ETSY_DEMAND', f'Etsy demand monitor config unreadable: {str(exc)[:300]}')
        return {'enabled': False, 'error': str(exc)[:300]}
    monitor = cfg.get('monitor') or {}
    if not bool(monitor.get('enabled', False)):
        return {'enabled': False, 'reason': 'disabled by config'}
    interval = max(60, min(10080, int(monitor.get('interval_minutes') or 720)))
    priority = max(0, min(100, int(monitor.get('priority') or 72)))
    snap = automation.snapshot(job_limit=200, event_limit=20)
    schedules = [
        x for x in (snap.get('schedules') or [])
        if str(x.get('pack_id') or '') == 'etsy_demand_monitor'
    ]
    if schedules:
        schedule = schedules[0]
        if not schedule.get('enabled'):
            # A stored pause (operator, circuit or quarantine) survives startup.
            # Do not bootstrap business work around that pause either.
            return {'enabled': False, 'schedule_id': schedule.get('id'),
                    'schedule_enabled': False, 'reason': 'existing schedule is paused'}
    else:
        schedule = automation.add_schedule(
            'Etsy Demand Scout — continuous',
            'etsy_demand_monitor',
            {},
            kind='interval',
            interval_minutes=interval,
            enabled=True,
            priority=priority,
            overlap_policy=str(monitor.get('overlap_policy') or 'SKIP_IF_OPEN'),
        )
    jobs = [
        x for x in (snap.get('jobs') or [])
        if str(x.get('pack_id') or '') == 'etsy_demand_monitor'
    ]
    bootstrap_job = None
    if bool(monitor.get('bootstrap_immediately', True)) and not jobs:
        bootstrap_job = automation.enqueue(
            'etsy_demand_monitor',
            {},
            [],
            priority=priority,
            idempotency_key='etsy-demand-bootstrap:v1',
        )
    return {
        'enabled': True,
        'schedule_id': schedule.get('id'),
        'schedule_enabled': bool(schedule.get('enabled')),
        'interval_minutes': interval,
        'bootstrap_job_id': (bootstrap_job or {}).get('id'),
    }

ETSY_DEMAND_LANE = _ensure_etsy_demand_lane()

def _ensure_service_demand_lane():
    path = CONFIG / 'service_demand_monitor.json'
    try:
        cfg = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
    except Exception as exc:
        store.event('SERVICE_DEMAND', f'service demand monitor config unreadable: {str(exc)[:300]}')
        return {'enabled': False, 'error': str(exc)[:300]}
    monitor = cfg.get('monitor') or {}
    if not bool(monitor.get('enabled', False)):
        return {'enabled': False, 'reason': 'disabled by config'}
    interval = max(60, min(10080, int(monitor.get('interval_minutes') or 720)))
    priority = max(0, min(100, int(monitor.get('priority') or 76)))
    snap = automation.snapshot(job_limit=250, event_limit=20)
    schedules = [
        x for x in (snap.get('schedules') or [])
        if str(x.get('pack_id') or '') == 'service_demand_monitor'
    ]
    if schedules:
        schedule = schedules[0]
        if not schedule.get('enabled'):
            # A stored pause (operator, circuit or quarantine) survives startup.
            # Do not bootstrap business work around that pause either.
            return {'enabled': False, 'schedule_id': schedule.get('id'),
                    'schedule_enabled': False, 'reason': 'existing schedule is paused'}
    else:
        schedule = automation.add_schedule(
            'Five-Service Demand Monitor — continuous',
            'service_demand_monitor',
            {},
            kind='interval',
            interval_minutes=interval,
            enabled=True,
            priority=priority,
            overlap_policy=str(monitor.get('overlap_policy') or 'SKIP_IF_OPEN'),
        )
    jobs = [
        x for x in (snap.get('jobs') or [])
        if str(x.get('pack_id') or '') == 'service_demand_monitor'
    ]
    bootstrap_job = None
    if bool(monitor.get('bootstrap_immediately', True)) and not jobs:
        bootstrap_job = automation.enqueue(
            'service_demand_monitor',
            {},
            [],
            priority=priority,
            idempotency_key='service-demand-bootstrap:v1',
        )
    return {
        'enabled': True,
        'schedule_id': schedule.get('id'),
        'schedule_enabled': bool(schedule.get('enabled')),
        'interval_minutes': interval,
        'bootstrap_job_id': (bootstrap_job or {}).get('id'),
    }

SERVICE_DEMAND_LANE = _ensure_service_demand_lane()

def _service_demand_status():
    snap = automation.snapshot(job_limit=250, event_limit=40)
    scout_jobs = [
        x for x in (snap.get('jobs') or [])
        if str(x.get('pack_id') or '') == 'service_demand_monitor'
    ]
    offer_jobs = [
        x for x in (snap.get('jobs') or [])
        if str(x.get('pack_id') or '') == 'service_offer_factory'
    ]
    schedules = [
        x for x in (snap.get('schedules') or [])
        if str(x.get('pack_id') or '') == 'service_demand_monitor'
    ]
    demand = automation.service_demand_snapshot(limit=150)
    return {
        'version': 1,
        'enabled': bool(SERVICE_DEMAND_LANE.get('enabled')),
        'schedule': schedules[0] if schedules else None,
        'latest_scout_job': scout_jobs[0] if scout_jobs else None,
        'latest_offer_job': offer_jobs[0] if offer_jobs else None,
        'scout_jobs': scout_jobs[:10],
        'offer_jobs': offer_jobs[:20],
        'open_offer_builds': sum(
            str(x.get('state') or '') in {'QUEUED','STARTING','RUNNING','WAITING_HUMAN','PAUSED'}
            for x in offer_jobs
        ),
        'demand_history': demand,
        'services': (demand.get('services') or [])[:5],
        'policy_path': 'config/service_demand_monitor.json',
        'truth_boundary': (
            'Service monitor uses public demand/supply evidence and may prepare local offer improvements. '
            'It does not prove sales, publish listings/pages, send outreach, change live prices, accept orders, '
            'authorize spend, or perform account/KYC/payout actions.'
        ),
    }

def _etsy_demand_status():
    snap = automation.snapshot(job_limit=200, event_limit=40)
    scout_jobs = [
        x for x in (snap.get('jobs') or [])
        if str(x.get('pack_id') or '') == 'etsy_demand_monitor'
    ]
    product_jobs = [
        x for x in (snap.get('jobs') or [])
        if str(x.get('pack_id') or '') == 'etsy_product_factory'
    ]
    schedules = [
        x for x in (snap.get('schedules') or [])
        if str(x.get('pack_id') or '') == 'etsy_demand_monitor'
    ]
    demand = automation.etsy_demand_snapshot(limit=120)
    return {
        'version': 1,
        'enabled': bool(ETSY_DEMAND_LANE.get('enabled')),
        'schedule': schedules[0] if schedules else None,
        'latest_scout_job': scout_jobs[0] if scout_jobs else None,
        'latest_product_job': product_jobs[0] if product_jobs else None,
        'scout_jobs': scout_jobs[:10],
        'product_jobs': product_jobs[:20],
        'open_product_builds': sum(
            str(x.get('state') or '') in {'QUEUED','STARTING','RUNNING','WAITING_HUMAN','PAUSED'}
            for x in product_jobs
        ),
        'demand_history': demand,
        'top_candidates': (demand.get('candidates') or [])[:8],
        'policy_path': 'config/etsy_demand_monitor.json',
        'truth_boundary': (
            'Etsy demand scout uses public demand signals and may prepare original local products. '
            'It does not prove sales, publish listings, authorize Etsy fees, create accounts, '
            'accept terms, or change payout/identity settings.'
        ),
    }

agent_supervisor = AgentSupervisor(DATA / 'agent_supervisor.sqlite3', automation, store, tick_seconds=float(os.environ.get('ULTRON_AGENT_SUPERVISOR_SECONDS', '20') or 20), permissions=permissions, loaded_source_fingerprint=RUNTIME_LOADED_SOURCE)
agent_supervisor.start()
commander = CommanderBatchRouter(DATA / 'commander_batch.json', workflow_packs, automation, provider, store)
revenue = PriceMarketingRevenueOS(DATA / 'price_marketing.sqlite3', CONFIG / 'price_marketing.json', automation, store, scout_config_path=CONFIG / 'prospect_finder.json', runs_dir=RUNS, live_research=LIVE_RESEARCH)
price_outreach = PriceOutreach(ROOT, DATA / 'price_outreach.sqlite3', revenue, engine)
price_pipeline = PricePipeline(price_outreach, external_actions)
price_pipeline.ensure_worker()
launch_doctor = RevenueLaunchDoctor(ROOT, provider, workflow_packs, automation, revenue, store, host_tools=host_tools)
conversion = ClientConversionOS(DATA / 'price_marketing.sqlite3', CONFIG / 'price_marketing.json', revenue, automation, store, ROOT)
marketplace = DigitalMarketplaceDesk(ROOT, DATA / 'marketplace.sqlite3')
content_pilot = ContentPilot(DATA / 'content_pilot.sqlite3', automation, ROOT / 'content_pilot' / 'topic_queue.csv', ROOT / 'content_pilot' / 'first_batch')
publication_desk = PublicationDesk(DATA / 'publication.sqlite3', OUTBOX, ROOT / 'publication_drafts', store)
short_video_publish = ShortVideoPublishDesk(DATA / 'short_video_publish.sqlite3', DATA / 'short_video_reviews', DATA / 'short_video_uploads', automation=automation)
short_video_social = ShortVideoSocialDesk(CONFIG / 'social_connectors.json', DATA / 'short_video_social.sqlite3', DATA / 'short_video_uploads', publication_recorder=short_video_publish.record_connector_publication)
short_video_social_supervisor = ShortVideoSocialSupervisor(short_video_social, store=store, tick_seconds=float(os.environ.get('ULTRON_SOCIAL_SUPERVISOR_SECONDS', '60') or 60), min_receipt_age_seconds=int(os.environ.get('ULTRON_SOCIAL_RECONCILE_MIN_AGE_SECONDS', '45') or 45))
short_video_social_supervisor.start()
campaign_links = CampaignLinks(DATA / 'publication.sqlite3', publication_desk)
inquiry_ledger = InquiryLedger(campaign_links)
affiliate_ledger = AffiliateLedger(DATA / 'publication.sqlite3', campaign_links)
external_evidence_vault = ExternalEvidenceVault(DATA / 'external_evidence', DATA / 'external_evidence.sqlite3')
evidence_renewal_ledger = EvidenceRenewalLedger(DATA / 'evidence_renewal.sqlite3')
active_cash = ActiveCashEngine(DATA / 'active_cash.sqlite3', CONFIG / 'active_cash_offers.json')
morning_launch = active_cash.seed_from_file(CONFIG / 'morning_launch_queue.json')
morning_jobs = []
for _opp in morning_launch.get('items', []):
    if str(_opp.get('status') or '') not in {'IDENTIFIED', 'PREPARING_LOCAL'}:
        continue
    _pack = str(_opp.get('workflow_pack_id') or '')
    if not _pack:
        continue
    _value = float(_opp.get('expected_value') or 0)
    _price = ('$%.0f' % _value) if _value > 0 else 'Use the offer registry range'
    _job = automation.enqueue(
        _pack,
        {
            'buyer': _opp.get('name') or ('Opportunity %s' % _opp.get('id')),
            'need': _opp.get('note') or 'Prepare a buyer-specific fast-turn offer using only supplied/public context.',
            'price': _price,
            'source': _opp.get('source_url') or _opp.get('contact_reference') or 'Operator-approved warm lead context',
        },
        [],
        priority=97,
        idempotency_key='warm-launch:%s' % int(_opp.get('id')),
    )
    morning_jobs.append({'opportunity_id': int(_opp.get('id')), 'job_id': str(_job.get('id') or ''), 'state': _job.get('state')})
    if _opp.get('status') == 'IDENTIFIED':
        active_cash.update_status({
            'id': int(_opp.get('id')),
            'status': 'PREPARING_LOCAL',
            'note': _opp.get('note') or 'Warm launch buyer pack queued locally. No outreach sent.',
        })
morning_launch['jobs'] = morning_jobs
buyer_scout = BuyerScoutOS(DATA / 'buyer_scout.sqlite3', CONFIG / 'buyer_scout.json', automation, active_cash, RUNS, live_research=LIVE_RESEARCH)
application_conversion = ApplicationConversionDesk(DATA / 'application_conversion.sqlite3', buyer_scout, automation, store, RUNS)

def _buyer_scout_reconcile_loop():
    # Import completed scout missions and queue downstream local application/proof
    # packs without requiring a dashboard/status request. This is intentionally
    # lightweight and read-mostly; external submissions remain human-gated.
    while True:
        try:
            buyer_scout.snapshot()
        except Exception as exc:
            try:
                store.event('BUYER_SCOUT_RECONCILE', f'background reconcile deferred: {str(exc)[:300]}')
            except Exception:
                pass
        try:
            application_conversion.reconcile()
        except Exception as exc:
            try:
                store.event('APPLICATION_CONVERSION_RECONCILE', f'application conversion reconcile deferred: {str(exc)[:300]}')
            except Exception:
                pass
        time.sleep(15)

threading.Thread(
    target=_buyer_scout_reconcile_loop,
    name='buyer-scout-reconcile',
    daemon=True,
).start()

cash_closer = CashCloserDesk(DATA / 'cash_closer.sqlite3', active_cash, buyer_scout, automation, RUNS)
outreach_bridge = OutreachConnectorBridge(DATA / 'outreach_bridge.sqlite3', active_cash, cash_closer)
price_marketing_learning = PriceMarketingConversionLearning(ROOT / 'active_cash' / 'PRICE_MARKETING_REVIEW_QUEUE_2026-10-08.json', CONFIG / 'price_marketing_conversion_learning.json')
connector_work = ConnectorWorkQueue(DATA / 'connector_work.sqlite3', outreach_bridge)
payment_router = PaymentCloseRouter(DATA / 'payment_router.sqlite3', CONFIG / 'payment_router.json', active_cash, automation)
payment_connector = PaymentConnectorBridge(DATA / 'payment_connector.sqlite3', payment_router)
direct_sales = DirectSaleIntakeRouter(DATA / 'direct_sales.sqlite3', CONFIG / 'direct_sales.json', automation, store)
revenue.set_conversion_learning_provider(
    lambda: price_marketing_learning.snapshot(outreach_bridge.snapshot(), direct_sales.snapshot())
)
price_marketing_reconciliation = PriceMarketingReconciliation(
    DATA / 'price_marketing_reconciliation.sqlite3', outreach_bridge, direct_sales
)
price_marketing_outcome_observer = PriceMarketingOutcomeObserver(
    DATA / 'price_marketing_outcome_observer.sqlite3',
    price_marketing_reconciliation,
    recheck_seconds=int(os.environ.get('ULTRON_PRICE_MARKETING_OBSERVER_RECHECK_SECONDS', '300') or 300),
)

def _price_marketing_refill_loop():
    while True:
        try:
            revenue.autonomous_refill_tick()
        except Exception as exc:
            try:
                store.event('SCOUT_REFILL', f'autonomous Price Marketing refill deferred: {str(exc)[:300]}')
            except Exception:
                pass
        try:
            configured = int(
                os.environ.get(
                    'ULTRON_PRICE_MARKETING_REFILL_SECONDS',
                    str(revenue.refill_snapshot().get('check_interval_seconds') or 60),
                ) or 60
            )
        except Exception:
            configured = 60
        time.sleep(max(15, min(3600, configured)))

threading.Thread(
    target=_price_marketing_refill_loop,
    name='price-marketing-refill',
    daemon=True,
).start()

passive_launch = PassiveLaunchDesk(RUNS)
passive_publication = PassivePublicationLedger(DATA / 'passive_publication.sqlite3', RUNS)
farm_control = FarmControlPlane(ROOT, DATA / 'farm_control.sqlite3', store, revenue, conversion, launch_doctor, workflow_packs, marketplace,
                                affiliate=affiliate_ledger, content=content_pilot, publication=publication_desk,
                                client_projects=client_projects, client_delivery=client_delivery,
                                revision_acceptance=revision_acceptance, evidence_vault=external_evidence_vault, renewal_ledger=evidence_renewal_ledger, active_cash=active_cash, buyer_scout=buyer_scout)
with store.lock:
    store.state['version'] = '0.50'
    store.state.setdefault('runtime', {}).update({'live_prospect_scout': True, 'prospect_false_positive_second_pass': True, 'auto_sales_pack_from_scout': True, 'revenue_launch_doctor': True, 'active_oracle_web_probe': True, 'commander_revenue_inbox': True, 'field_visit_logging': True, 'follow_up_due_queue': True, 'batch_sales_pack_review': True, 'client_conversion_os': True, 'truthful_signed_paid_attestations': True, 'client_onboarding_gate': True, 'fulfillment_kickoff_queue': True, 'digital_marketplace_truth_ledger': True, 'money_lane_control_plane': True, 'live_commander_launch_desk': True, 'canonical_lane_merge': True, 'revision_acceptance_gate': True, 'client_delivery_packets': True, 'content_publication_desk': True, 'affiliate_truth_ledger': True, 'external_evidence_vault': True, 'evidence_renewal_ledger': True, 'active_cash_engine': True, 'non_price_cash_first': True, 'active_cash_buyer_scout': True, 'buyer_scout_auto_import': True, 'autonomous_buyer_scout': True, 'cash_closer_desk': True, 'human_approved_outreach': True, 'connector_handoff_bridge': True, 'gmail_draft_handoff': True, 'provider_id_sync': True, 'payment_close_router': True, 'verified_paid_fulfillment': True, 'connector_work_queue': True, 'connector_receipt_gate': True, 'payment_connector_bridge': True, 'stripe_payment_links_bridge': True, 'stripe_settlement_receipt_bridge': True, 'stripe_settlement_reconciliation': True, 'stripe_payout_observation_journal': True, 'idempotent_paid_fulfillment': True, 'direct_stripe_sales_router': True, 'morning_launch_queue': True, 'passive_publication_truth_ledger': True})
    store.save()
if not store.state.get('events'):
    store.event('BOOT', 'ULTRON Replica v0.50 Windows Safe Upgrade + Payout Journal initialized')
store.event('RUNTIME', f'provider mode: {MODE} / model: {provider.model}')
if MODE == 'simulation':
    store.event('SAFETY', 'simulation mode makes no external model/API calls')


class Handler(SimpleHTTPRequestHandler):
    def end_headers(self):
        # Frontend code changes (including the Commander startup prompt) must be
        # visible immediately after an ULTRON update/restart, not served from a
        # stale browser cache. API responses set their own cache policy.
        if not urlparse(self.path).path.startswith('/api/'):
            self.send_header('Cache-Control', 'no-store')
        super().end_headers()

    def log_message(self, fmt, *args):
        print('[ULTRON]', fmt % args)

    def translate_path(self, path):
        parsed = urlparse(path).path
        if parsed.startswith('/outbox/'):
            base = OUTBOX.resolve()
            candidate = (OUTBOX / parsed[len('/outbox/'):]).resolve()
            if candidate != base and base not in candidate.parents:
                return str(OUTBOX / '__blocked__')
            return str(candidate)
        if parsed.startswith('/runs/'):
            base = RUNS.resolve()
            candidate = (RUNS / parsed[len('/runs/'):]).resolve()
            if candidate != base and base not in candidate.parents:
                return str(RUNS / '__blocked__')
            return str(candidate)
        if parsed.startswith('/client_cases/'):
            base = (DATA / 'client_cases').resolve()
            candidate = (base / parsed[len('/client_cases/'):]).resolve()
            if candidate != base and base not in candidate.parents:
                return str(base / '__blocked__')
            return str(candidate)
        frontend_resolved = FRONTEND.resolve()
        rel = parsed.lstrip('/') or 'index.html'
        candidate = (FRONTEND / rel).resolve()
        if candidate != frontend_resolved and frontend_resolved not in candidate.parents:
            return str(FRONTEND / '__blocked__')
        return str(candidate)

    def json_response(self, payload, status=200):
        body = json.dumps(payload).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        length = int(self.headers.get('Content-Length', '0') or 0)
        if not length:
            return {}
        return json.loads(self.rfile.read(length).decode('utf-8'))

    def _mission_by_id(self, mission_id):
        return next((m for m in store.state.get('missions', []) if m.get('id') == mission_id), None)

    def _request_origin_ok(self):
        return is_allowed_host(self.headers.get('Host', '')) and is_allowed_origin(self.headers.get('Origin'), PORT)

    def _ui_token_ok(self, parsed=None):
        if not self._request_origin_ok():
            return False
        presented = self.headers.get('X-ULTRON-Token', '')
        if token_ok(presented, API_TOKEN):
            return True
        if parsed is not None and parsed.path == '/api/events':
            qs = parse_qs(parsed.query)
            return token_ok((qs.get('token') or [''])[0], API_TOKEN)
        return False

    def _reject_guard(self, code=403, message='forbidden'):
        return self.json_response({'error': message}, code)

    def do_GET(self):
        parsed = urlparse(self.path)
        if not self._request_origin_ok():
            return self._reject_guard(403, 'forbidden host/origin')
        if parsed.path == '/api/health':
            return self.json_response({
                'ok': True, 'version': '0.50', 'mode': MODE, 'model': provider.model,
                'provider_bridge': provider.name,
                'local_web_research': LOCAL_WEB_RESEARCH,
                'live_research': LIVE_RESEARCH,
                'automation_max_concurrency': automation.max_concurrency,
                'logical_swarm': swarm.enabled,
                'swarm_logical_slots': swarm.summary().get('logical_slots', 0),
                'event_stream': True, 'workspace_tools': True, 'semantic_ingestion': True,
                'native_provider_projection': provider.name == 'starnet', 'deterministic_quality_gate': True, 'evidence_lineage': True, 'token_budgets': True, 'crash_recovery': True, 'delivery_policy': 'human_approved_shipping', 'persistent_memory': True, 'research_evidence_ledger': True, 'human_approval_gate': True, 'shipping_agent': True, 'floor_roles': 5, 'commander_power_console': True, 'host_tool_broker': True, 'controlled_external_actions': True, 'external_action_double_approval': True, 'action_recipe_bay': True, 'raw_external_actions_enabled': False, 'generic_external_actions_disabled': True, 'host_shell_is_not_a_sandbox': True, 'workflow_packs': True, 'automation_queue': True, 'durable_scheduler': True, 'scheduler_never_auto_approves': True, 'price_marketing_revenue_os': True, 'sales_crm': True, 'revenue_review_inbox': True, 'live_prospect_scout': True, 'prospect_false_positive_second_pass': True, 'auto_sales_pack_from_scout': True, 'revenue_launch_doctor': True, 'active_oracle_web_probe': True, 'commander_revenue_inbox': True, 'field_visit_logging': True, 'follow_up_due_queue': True, 'batch_sales_pack_review': True, 'watcher': watcher.status(),
            })
        if parsed.path == '/api/bootstrap':
            return self.json_response({'ok': True, 'token': API_TOKEN, 'version': '0.50'})
        if parsed.path.startswith('/api/') and not self._ui_token_ok(parsed):
            return self._reject_guard(403, 'forbidden token')
        if parsed.path == '/api/state':
            with store.lock:
                payload = dict(store.state)
                payload['runtime'] = dict(payload.get('runtime', {}), watcher=watcher.status())
                return self.json_response(payload)
        if parsed.path == '/api/provider/status':
            return self.json_response(provider.status())
        if parsed.path == '/api/readiness':
            return self.json_response(launch_doctor.snapshot())
        if parsed.path == '/api/workflows':
            return self.json_response({'workflows': workflows.list()})
        if parsed.path == '/api/outbox':
            files = []
            OUTBOX.mkdir(parents=True, exist_ok=True)
            for p in sorted(OUTBOX.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
                if p.name.startswith('.'):
                    continue
                files.append({'name': p.name, 'size': p.stat().st_size if p.is_file() else 0, 'mtime': p.stat().st_mtime, 'type': 'file' if p.is_file() else 'directory'})
            return self.json_response({'files': files})
        if parsed.path == '/api/workspace':
            qs = parse_qs(parsed.query)
            mission_id = (qs.get('mission_id') or [''])[0]
            mission = self._mission_by_id(mission_id)
            if not mission:
                return self.json_response({'error': 'mission not found'}, 404)
            return self.json_response({'mission_id': mission_id, 'files': workspace.list_files(mission_id, include_preview=True), 'tool_audit': mission.get('tool_audit', []), 'host_tool_audit': mission.get('host_tool_audit', [])})
        if parsed.path == '/api/memory':
            qs = parse_qs(parsed.query)
            agent_id = (qs.get('agent_id') or [None])[0]
            try:
                limit = min(300, max(1, int((qs.get('limit') or ['100'])[0])))
            except Exception:
                limit = 100
            return self.json_response({'stats': memory.stats(), 'memories': memory.list(agent_id=agent_id, limit=limit)})
        if parsed.path == '/api/power':
            qs = parse_qs(parsed.query)
            mission_id = (qs.get('mission_id') or [None])[0]
            snap = power.snapshot(mission_id=mission_id)
            if mission_id:
                snap['effective'] = {aid: power.effective(aid, mission_id) for aid in permissions.agents}
            return self.json_response(snap)
        if parsed.path == '/api/evidence':
            qs = parse_qs(parsed.query)
            mission_id = (qs.get('mission_id') or [''])[0]
            mission = self._mission_by_id(mission_id)
            if not mission:
                return self.json_response({'error': 'mission not found'}, 404)
            return self.json_response({'mission_id': mission_id, 'ledger': mission.get('evidence_ledger') or {}})
        if parsed.path == '/api/floor':
            active = next((m for m in store.state.get('missions', []) if m.get('status') in {'RUNNING','QUEUED','PAUSED','AWAITING_APPROVAL'}), None)
            return self.json_response({
                'version': '0.50', 'agents': store.state.get('agents', []),
                'active_mission': active, 'approval_gate': (active or {}).get('approval') if active else None,
                'provider_events': (active or {}).get('provider_events', [])[-80:] if active else [],
                'memory': memory.stats(),
            })
        if parsed.path == '/api/connectors':
            return self.json_response(external_actions.status())
        if parsed.path == '/api/recipes':
            return self.json_response({'recipes': action_recipes.list(), 'raw_external_actions_enabled': engine.allow_raw_external_actions})
        if parsed.path == '/api/packs':
            return self.json_response({'packs': workflow_packs.list()})
        if parsed.path == '/api/automation':
            return self.json_response(automation.snapshot())
        if parsed.path == '/api/agent-supervisor':
            return self.json_response(agent_supervisor.snapshot())
        if parsed.path == '/api/commander':
            return self.json_response(commander.snapshot())
        if parsed.path == '/api/passive-launch':
            return self.json_response(passive_launch.snapshot(store.state.get('missions', []), automation.snapshot(), passive_publication.snapshot()))
        if parsed.path == '/api/passive-publication':
            return self.json_response(passive_publication.snapshot())
        if parsed.path == '/api/revisions':
            payload = revision_jobs.snapshot(); payload['acceptance'] = revision_acceptance.snapshot()
            return self.json_response(payload)
        if parsed.path == '/api/resources':
            return self.json_response(review_resources.snapshot())
        if parsed.path.startswith('/api/resources/'):
            resource_id = parsed.path[len('/api/resources/'):]
            try: path = review_resources.resolve(resource_id)
            except (KeyError,OSError,ValueError): return self.json_response({'error':'Prepared resource not found'},404)
            content = path.read_bytes(); self.send_response(200); self.send_header('Content-Type','application/octet-stream')
            self.send_header('Content-Disposition','attachment; filename="'+path.name+'"'); self.send_header('Content-Length',str(len(content)))
            self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff'); self.end_headers(); self.wfile.write(content); return
        if parsed.path == '/api/fulfillment':
            return self.json_response({'orders':fulfillment.list(),'packages':[{'id':k,'name':v[0],'price':v[1]} for k,v in PACKAGES.items()],'mode':MODE})
        if parsed.path == '/api/client-projects': return self.json_response(client_projects.snapshot())
        if parsed.path == '/api/client-delivery': return self.json_response(client_delivery.snapshot())
        if parsed.path == '/api/content': return self.json_response(content_pilot.snapshot())
        if parsed.path == '/api/content/publications': return self.json_response(publication_desk.snapshot())
        if parsed.path == '/api/short-video/publishing': return self.json_response(short_video_publish.snapshot())
        if parsed.path == '/api/short-video/social':
            payload=short_video_social.snapshot(); payload['supervisor']=short_video_social_supervisor.snapshot(); return self.json_response(payload)
        if parsed.path == '/api/content/affiliate': return self.json_response(affiliate_ledger.snapshot())
        if parsed.path == '/api/active-cash':
            payload=active_cash.snapshot(); _ob=outreach_bridge.snapshot(); _ds=direct_sales.snapshot(); payload['buyer_scout']=buyer_scout.snapshot(); payload['cash_closer']=cash_closer.snapshot(); payload['outreach_bridge']=_ob; payload['conversion_learning']=price_marketing_learning.snapshot(_ob,_ds); payload['price_marketing_refill']=revenue.refill_snapshot(); payload['etsy_demand_monitor']=_etsy_demand_status(); payload['service_demand_monitor']=_service_demand_status(); payload['conversion_reconciliation']=price_marketing_reconciliation.snapshot(); payload['outcome_observer']=price_marketing_outcome_observer.snapshot(); payload['connector_work']=connector_work.snapshot(); payload['payment_router']=payment_router.snapshot(); payload['payment_connector']=payment_connector.snapshot(); payload['direct_sales']=_ds; payload['morning_launch']=morning_launch; return self.json_response(payload)
        if parsed.path == '/api/active-cash/scout':
            return self.json_response(buyer_scout.snapshot())
        if parsed.path == '/api/buyer-scout':
            return self.json_response(buyer_scout.snapshot())
        if parsed.path == '/api/application-conversion':
            return self.json_response(application_conversion.snapshot())
        if parsed.path == '/api/application-followthrough':
            return self.json_response(plan_followthrough(application_conversion.snapshot()))
        if parsed.path == '/api/cash-closer':
            return self.json_response(cash_closer.snapshot())
        if parsed.path == '/api/outreach-bridge':
            return self.json_response(outreach_bridge.snapshot())
        if parsed.path == '/api/price-marketing-learning':
            _ob=outreach_bridge.snapshot(); _ds=direct_sales.snapshot(); return self.json_response(price_marketing_learning.snapshot(_ob,_ds))
        if parsed.path == '/api/price-marketing-refill':
            return self.json_response(revenue.refill_snapshot())
        if parsed.path == '/api/etsy-demand-monitor':
            return self.json_response(_etsy_demand_status())
        if parsed.path == '/api/service-demand-monitor':
            return self.json_response(_service_demand_status())
        if parsed.path == '/api/price-marketing-reconciliation':
            return self.json_response(price_marketing_reconciliation.snapshot())
        if parsed.path == '/api/price-marketing-outcome-observer':
            return self.json_response(price_marketing_outcome_observer.snapshot())
        if parsed.path == '/api/connector-work':
            return self.json_response(connector_work.snapshot())
        if parsed.path == '/api/payment-router':
            return self.json_response(payment_router.snapshot())
        if parsed.path == '/api/payment-connector':
            return self.json_response(payment_connector.snapshot())
        if parsed.path == '/api/direct-sales':
            return self.json_response(direct_sales.snapshot())
        if parsed.path == '/api/farm-control':
            return self.json_response(farm_control.snapshot())
        if parsed.path == '/api/external-evidence':
            return self.json_response(external_evidence_vault.snapshot())
        if parsed.path == '/api/operator-queue':
            snap=farm_control.snapshot()
            return self.json_response({'version':'0.50','tasks':snap.get('priority_queue',[]),'next_operator_action':snap.get('next_operator_action'),'truth_boundary':snap.get('truth_boundary')})
        if parsed.path == '/api/digital-marketplace':
            return self.json_response(marketplace.snapshot())
        # PRICE_PIPELINE_GET
        if parsed.path == '/api/price-outreach/pipeline':
            return self.json_response(price_pipeline.snapshot())
        # PRICE_ASSET_OUTREACH_GET
        if parsed.path == '/api/price-outreach':
            revenue.snapshot(store.state['missions'])
            return self.json_response(price_outreach.snapshot())
        if parsed.path == '/api/price-outreach/export':
            try:
                content=price_outreach.export(int((parse_qs(parsed.query).get('id') or ['0'])[0]))
                self.send_response(200);self.send_header('Content-Type','message/rfc822')
                self.send_header('Content-Disposition','attachment; filename="price-outreach.eml"')
                self.send_header('Content-Length',str(len(content)));self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(content);return
            except (ValueError,KeyError,OSError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/revenue':
            return self.json_response(revenue.snapshot(store.state.get('missions', [])))
        if parsed.path == '/api/conversion':
            return self.json_response(conversion.snapshot())
        if parsed.path == '/api/actions':
            qs = parse_qs(parsed.query)
            mission_id = (qs.get('mission_id') or [None])[0]
            mission = self._mission_by_id(mission_id) if mission_id else None
            return self.json_response({'mission_id': mission_id, 'recipe_plan': (mission or {}).get('external_recipe_plan') if mission else None, 'plan': (mission or {}).get('external_action_plan') if mission else None, 'approval': (mission or {}).get('external_action_approval') if mission else None, 'receipts': (mission or {}).get('external_action_receipts', []) if mission else [], 'ledger': external_actions.ledger_snapshot(mission_id)})
        if parsed.path == '/api/triggers/status':
            return self.json_response({'watched_folder': watcher.status(), 'webhook': {'enabled': True, 'token_required': bool(WEBHOOK_TOKEN)}})
        if parsed.path == '/api/events':
            return self._event_stream()
        if parsed.path == '/':
            self.path = '/index.html'
        return super().do_GET()

    def _event_stream(self):
        try:
            seq = int(self.headers.get('Last-Event-ID', '0') or 0)
        except ValueError:
            seq = 0
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Cache-Control', 'no-cache')
        self.send_header('Connection', 'keep-alive')
        self.end_headers()
        deadline = time.time() + 55
        try:
            while time.time() < deadline:
                events = store.wait_for_events_after(seq, timeout=10.0)
                if not events:
                    self.wfile.write(b': heartbeat\n\n')
                    self.wfile.flush()
                    continue
                for event in events:
                    seq = int(event.get('seq', seq))
                    payload = json.dumps(event).encode('utf-8')
                    self.wfile.write(f'id: {seq}\n'.encode('utf-8'))
                    self.wfile.write(b'event: runtime\n')
                    self.wfile.write(b'data: ' + payload + b'\n\n')
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            return

    def _webhook_authorized(self):
        if not WEBHOOK_TOKEN:
            return True
        auth = self.headers.get('Authorization', '')
        expected = f'Bearer {WEBHOOK_TOKEN}'
        return hmac.compare_digest(auth, expected)

    def do_POST(self):
        parsed = urlparse(self.path)
        if not self._request_origin_ok():
            return self._reject_guard(403, 'forbidden host/origin')
        if parsed.path != '/api/triggers/webhook' and parsed.path.startswith('/api/') and not self._ui_token_ok(parsed):
            return self._reject_guard(403, 'forbidden token')
        try:
            data = self.read_json()
        except Exception:
            return self.json_response({'error': 'invalid JSON'}, 400)

        # PRICE_PIPELINE_POST
        if parsed.path in ('/api/price-outreach/start','/api/price-outreach/tick','/api/price-outreach/plan-send','/api/price-outreach/send'):
            try:
                if parsed.path.endswith('/start'):result=price_pipeline.start(data)
                elif parsed.path.endswith('/tick'):result=price_pipeline.tick()
                elif parsed.path.endswith('/plan-send'):result=price_pipeline.plan_send(data)
                else:result=price_pipeline.send(data)
                return self.json_response(result)
            except Exception as exc:return self.json_response({'error':str(exc)},400)
        # PRICE_ASSET_OUTREACH_POST
        if parsed.path in ('/api/price-outreach/prepare','/api/price-outreach/approve'):
            try:
                action=price_outreach.prepare if parsed.path.endswith('/prepare') else price_outreach.approve
                return self.json_response(action(data))
            except (ValueError,KeyError,OSError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/revisions/candidates/stage':
            try:return self.json_response(revision_acceptance.stage(data),201)
            except (RevisionAcceptanceError,ValueError,OSError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/revisions/candidates/install':
            try:return self.json_response(revision_acceptance.install(data),201)
            except (RevisionAcceptanceError,ValueError,OSError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/revisions/enqueue':
            try:return self.json_response(revision_jobs.enqueue(data),201)
            except Exception as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/revisions/update':
            try:return self.json_response(review_resources.update_revision(data),200)
            except Exception as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/resources/review':
            try:return self.json_response(review_resources.save_review(data),201)
            except Exception as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/fulfillment/start':
            try:return self.json_response(fulfillment.start(data,data.get('inputs') or []),201)
            except Exception as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/client-delivery/build':
            try:return self.json_response(client_delivery.build(str(data.get('order_id') or ''),confirm=str(data.get('confirm') or ''),note=str(data.get('note') or '')),201)
            except (ClientDeliveryError,ProjectError,ValueError,OSError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/client-projects/action':
            try:
                action=str(data.get('action') or '').lower();oid=str(data.get('order_id') or '')
                if action=='review': result=client_projects.review(oid,data.get('checks') or {},str(data.get('note') or ''))
                elif action=='revise': result=client_projects.revise(oid,str(data.get('request_id') or ''),str(data.get('feedback') or ''))
                elif action=='delivered': result=client_projects.delivered(oid,str(data.get('note') or ''))
                else: raise ProjectError('unknown client project action')
                return self.json_response(result,201)
            except Exception as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/content/affiliate/offer':
            try:return self.json_response(affiliate_ledger.offer(data),201)
            except (AffiliateError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/content/affiliate/attach':
            try:return self.json_response(affiliate_ledger.attach(data),201)
            except (AffiliateError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/content/affiliate/commission':
            try:return self.json_response(affiliate_ledger.commission(data),201)
            except (AffiliateError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/content/affiliate/reversal':
            try:return self.json_response(affiliate_ledger.reversal(data),201)
            except (AffiliateError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/content/inquiries':
            try:return self.json_response(inquiry_ledger.record(data),201)
            except Exception as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path in {'/api/content/campaigns/create','/api/content/campaigns/retire'}:
            try:return self.json_response(campaign_links.create(data) if parsed.path.endswith('/create') else campaign_links.retire(data),201)
            except Exception as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path in {'/api/content/calendar/plan','/api/content/calendar/revise'}:
            try:return self.json_response(publication_desk.plan(data) if parsed.path.endswith('/plan') else publication_desk.revise_plan(data),201)
            except Exception as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path in {'/api/content/publication/prepare','/api/content/publication/report'}:
            try:
                result=publication_desk.prepare(str(data.get('mission_id') or '')) if parsed.path.endswith('/prepare') else publication_desk.report(data)
                return self.json_response(result,201)
            except Exception as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/content/publication/results':
            try:return self.json_response(publication_desk.record_results(data),201)
            except Exception as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/short-video/approve':
            try:return self.json_response(short_video_publish.approve_video(data),201)
            except (ShortVideoPublishError,ValueError,OSError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/short-video/package':
            try:return self.json_response(short_video_publish.prepare_upload(data),201)
            except (ShortVideoPublishError,ValueError,OSError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/short-video/publication':
            try:return self.json_response(short_video_publish.report_publication(data),201)
            except (ShortVideoPublishError,ValueError,OSError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/short-video/metrics':
            try:return self.json_response(short_video_publish.record_metrics(data),201)
            except (ShortVideoPublishError,ValueError,OSError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/short-video/feedback':
            try:return self.json_response(short_video_publish.build_feedback(str(data.get('mission_id') or '')),200)
            except (ShortVideoPublishError,ValueError,OSError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/short-video/next-batch':
            try:return self.json_response(short_video_publish.queue_next_batch(data),201)
            except (ShortVideoPublishError,ValueError,OSError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/short-video/social/plan':
            try:return self.json_response(short_video_social.plan(data),201)
            except (SocialConnectorError,ValueError,OSError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/short-video/social/approve':
            try:return self.json_response(short_video_social.approve_and_execute(data),201)
            except (SocialConnectorError,ValueError,OSError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/short-video/social/refresh':
            try:return self.json_response(short_video_social.refresh(data),200)
            except (SocialConnectorError,ValueError,OSError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/short-video/social/reconcile':
            try:return self.json_response(short_video_social_supervisor.run_once(),200)
            except (SocialConnectorError,ValueError,OSError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/content/topics':
            try:return self.json_response(content_pilot.add_topic(data),201)
            except Exception as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path in {'/api/content/enqueue','/api/content/prepared','/api/content/results'}:
            try:
                result=content_pilot.enqueue(str(data.get('content_id') or ''),data.get('evidence'),prepared=parsed.path.endswith('/prepared')) if not parsed.path.endswith('/results') else content_pilot.record(data)
                return self.json_response(result,201)
            except Exception as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/application-conversion/action':
            try:
                return self.json_response(application_conversion.action(data), 200)
            except (ApplicationConversionError, ValueError) as exc:
                return self.json_response({'error': str(exc)}, 400)
        if parsed.path == '/api/buyer-scout/start':
            try:
                return self.json_response(buyer_scout.start(
                    str(data.get('query') or ''), str(data.get('buyer_types') or ''),
                    int(data.get('quantity') or 20), int(data.get('auto_prepare_count') or 3),
                    priority=int(data.get('priority') or 98)
                ), 201)
            except (BuyerScoutError, ValueError) as exc:
                return self.json_response({'error': str(exc)}, 400)
        if parsed.path == '/api/buyer-scout/schedule':
            try:
                return self.json_response(buyer_scout.schedule(
                    str(data.get('query') or ''), str(data.get('buyer_types') or ''),
                    int(data.get('quantity') or 20), int(data.get('auto_prepare_count') or 3),
                    interval_hours=int(data.get('interval_hours') or 4), max_runs=int(data.get('max_runs')) if data.get('max_runs') else None
                ), 201)
            except (BuyerScoutError, ValueError) as exc:
                return self.json_response({'error': str(exc)}, 400)
        if parsed.path == '/api/cash-closer/sent':
            try:return self.json_response(cash_closer.report_sent(data),200)
            except (CashCloserError,ActiveCashError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/cash-closer/reply':
            try:return self.json_response(cash_closer.report_reply(data),200)
            except (CashCloserError,ActiveCashError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/outreach-bridge/prepare':
            try:return self.json_response(outreach_bridge.prepare(data),201)
            except (OutreachBridgeError,CashCloserError,ActiveCashError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/outreach-bridge/draft-created':
            try:return self.json_response(outreach_bridge.record_draft_created(data),200)
            except (OutreachBridgeError,CashCloserError,ActiveCashError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/outreach-bridge/import-existing-draft':
            try:return self.json_response(outreach_bridge.import_verified_existing_draft(data),201)
            except (OutreachBridgeError,CashCloserError,ActiveCashError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/outreach-bridge/approve-send':
            try:return self.json_response(outreach_bridge.approve_send(data),200)
            except (OutreachBridgeError,CashCloserError,ActiveCashError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/outreach-bridge/approve-batch':
            try:return self.json_response(outreach_bridge.approve_send_batch(data),200)
            except (OutreachBridgeError,CashCloserError,ActiveCashError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/outreach-bridge/revoke-send-approval':
            try:return self.json_response(outreach_bridge.revoke_send_approval(data),200)
            except (OutreachBridgeError,CashCloserError,ActiveCashError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/outreach-bridge/send-observed':
            try:return self.json_response(outreach_bridge.record_send_observed(data),200)
            except (OutreachBridgeError,CashCloserError,ActiveCashError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/outreach-bridge/reply-observed':
            try:return self.json_response(outreach_bridge.record_reply_observed(data),200)
            except (OutreachBridgeError,CashCloserError,ActiveCashError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/price-marketing-outcome-observer/lease':
            try:return self.json_response(price_marketing_outcome_observer.lease(data),200)
            except (OutcomeObserverError,PriceMarketingReconciliationError,OutreachBridgeError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/price-marketing-outcome-observer/complete':
            try:return self.json_response(price_marketing_outcome_observer.complete(data),200)
            except (OutcomeObserverError,PriceMarketingReconciliationError,OutreachBridgeError,CashCloserError,ActiveCashError,DirectSaleError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/price-marketing-outcome-observer/fail':
            try:return self.json_response(price_marketing_outcome_observer.fail(data),200)
            except (OutcomeObserverError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/price-marketing-outcome-observer/retry':
            try:return self.json_response(price_marketing_outcome_observer.retry(data),200)
            except (OutcomeObserverError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/connector-work/enqueue':
            try:return self.json_response(connector_work.enqueue(data),201)
            except (ConnectorWorkError,OutreachBridgeError,CashCloserError,ActiveCashError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/connector-work/lease':
            try:return self.json_response(connector_work.lease(data),200)
            except (ConnectorWorkError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/connector-work/complete':
            try:return self.json_response(connector_work.complete(data),200)
            except (ConnectorWorkError,OutreachBridgeError,CashCloserError,ActiveCashError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/connector-work/reconcile':
            try:return self.json_response(connector_work.reconcile_receipt(data),200)
            except (ConnectorWorkError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/connector-work/fail':
            try:return self.json_response(connector_work.fail(data),200)
            except (ConnectorWorkError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/connector-work/retry':
            try:return self.json_response(connector_work.retry(data),200)
            except (ConnectorWorkError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/payment-router/prepare':
            try:return self.json_response(payment_router.prepare(data),201)
            except (PaymentRouterError,ActiveCashError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/payment-router/request-created':
            try:return self.json_response(payment_router.record_request_created(data),200)
            except (PaymentRouterError,ActiveCashError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/payment-router/payment-observed':
            try:return self.json_response(payment_router.record_payment_observed(data),200)
            except (PaymentRouterError,ActiveCashError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/direct-sales/receipt':
            try:return self.json_response(direct_sales.record(data),201)
            except (DirectSaleError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/price-marketing-reconciliation/gmail-send':
            try:return self.json_response(price_marketing_reconciliation.record_gmail_send(data),201)
            except (PriceMarketingReconciliationError,OutreachBridgeError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/price-marketing-reconciliation/gmail-reply':
            try:return self.json_response(price_marketing_reconciliation.record_gmail_reply(data),201)
            except (PriceMarketingReconciliationError,OutreachBridgeError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/price-marketing-reconciliation/stripe-sale':
            try:return self.json_response(price_marketing_reconciliation.record_stripe_sale(data),201)
            except (PriceMarketingReconciliationError,DirectSaleError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/passive-publication/report':
            try:return self.json_response(passive_publication.report(data),201)
            except (PassivePublicationError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/passive-publication/provider-observation':
            try:return self.json_response(passive_publication.record_provider_observation(data),200)
            except (PassivePublicationError,ValueError) as exc:return self.json_response({'error':str(exc)},400)

        if parsed.path == '/api/payment-connector/prepare':
            try:return self.json_response(payment_connector.prepare(data),201)
            except (PaymentConnectorError,PaymentRouterError,ActiveCashError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/payment-connector/link-created':
            try:return self.json_response(payment_connector.record_link_created(data),200)
            except (PaymentConnectorError,PaymentRouterError,ActiveCashError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/payment-connector/settlement-observed':
            try:return self.json_response(payment_connector.record_settlement_observed(data),200)
            except (PaymentConnectorError,PaymentRouterError,ActiveCashError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/payment-connector/settlement-reconcile':
            try:return self.json_response(payment_connector.reconcile_settlement(data),200)
            except (PaymentConnectorError,PaymentRouterError,ActiveCashError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/payment-connector/payout-observed':
            try:return self.json_response(payment_connector.record_payout_observed(data),200)
            except (PaymentConnectorError,PaymentRouterError,ActiveCashError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/active-cash/opportunity':
            try:return self.json_response(active_cash.create(data),201)
            except (ActiveCashError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/active-cash/status':
            try:return self.json_response(active_cash.update_status(data),200)
            except (ActiveCashError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/active-cash/scout':
            try:
                return self.json_response(buyer_scout.start(str(data.get('query') or ''), str(data.get('buyer_types') or ''), int(data.get('quantity') or 20), int(data.get('auto_prepare_count') or 3), priority=int(data.get('priority') or 98)),201)
            except (BuyerScoutError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/active-cash/scout/schedule':
            try:
                return self.json_response(buyer_scout.schedule(str(data.get('query') or ''), str(data.get('buyer_types') or ''), int(data.get('quantity') or 20), int(data.get('auto_prepare_count') or 3), interval_hours=int(data.get('interval_hours') or 6), max_runs=int(data.get('max_runs')) if data.get('max_runs') else None),201)
            except (BuyerScoutError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/farm-control/checkpoint':
            try:return self.json_response(farm_control.record_checkpoint(data),201)
            except (FarmControlError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/farm-control/checkpoint/clear':
            try:return self.json_response(farm_control.clear_checkpoint(data),200)
            except (FarmControlError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/farm-control/checkpoint/attest':
            try:return self.json_response(farm_control.attest_checkpoint(data),200)
            except (FarmControlError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/digital-marketplace/prepare':
            try:return self.json_response(marketplace.prepare(data),201)
            except (MarketplaceError,OSError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/digital-marketplace/publish':
            try:return self.json_response(marketplace.publish(data),201)
            except (MarketplaceError,OSError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/digital-marketplace/sale':
            try:return self.json_response(marketplace.sale(data),201)
            except (MarketplaceError,OSError,ValueError) as exc:return self.json_response({'error':str(exc)},400)
        if parsed.path == '/api/digital-marketplace/refund':
            try:return self.json_response(marketplace.refund(data),201)
            except (MarketplaceError,OSError,ValueError) as exc:return self.json_response({'error':str(exc)},400)

        if parsed.path == '/api/readiness/probe-web':
            try:
                return self.json_response(launch_doctor.probe_web())
            except Exception as exc:
                return self.json_response({'error': str(exc)}, 400)

        if parsed.path == '/api/readiness/arm':
            try:
                result = launch_doctor.arm_revenue(
                    area=str(data.get('area') or 'Pinellas County, FL'),
                    quantity=int(data.get('quantity') or 10),
                    categories=str(data.get('categories') or ''),
                    auto_prepare_count=int(data.get('auto_prepare_count') or 3),
                    interval_hours=int(data.get('interval_hours') or 24),
                    max_runs=int(data.get('max_runs') or 0) or None,
                )
                return self.json_response(result, 201)
            except Exception as exc:
                return self.json_response({'error': str(exc)}, 400)

        if parsed.path == '/api/readiness/clear-probe':
            return self.json_response(launch_doctor.clear_probe())

        if parsed.path == '/api/power/grant':
            agent_id = str(data.get('agent_id') or '').strip().lower()
            mission_id = str(data.get('mission_id') or '').strip()
            tier = str(data.get('tier') or '').strip().upper()
            scope = str(data.get('scope') or 'MISSION').strip().upper()
            if agent_id not in permissions.agents:
                return self.json_response({'error': 'unknown agent'}, 400)
            mission_for_power = self._mission_by_id(mission_id)
            if not mission_for_power:
                return self.json_response({'error': 'mission not found'}, 404)
            if mission_for_power.get('status') in {'COMPLETE','FAILED','CANCELLED'}:
                return self.json_response({'error': 'cannot grant power to a terminal mission'}, 400)
            if mission_for_power.get('step_in_progress'):
                return self.json_response({'error': 'pause/wait for the active stage to finish before changing power'}, 409)
            if tier == 'FULL_POWER' and str(data.get('confirm') or '') != 'FULL POWER':
                return self.json_response({'error': 'FULL_POWER requires confirm="FULL POWER"'}, 400)
            try:
                grant = power.grant(agent_id, tier, mission_id, scope=scope, duration_minutes=int(data.get('duration_minutes') or 0), reason=str(data.get('reason') or 'Commander console'))
                with store.lock:
                    store.state['metrics']['power_grants'] += 1
                    mission = self._mission_by_id(mission_id)
                    if mission:
                        mission.setdefault('power_history', []).append({'ts': utcnow(), 'event': 'GRANT', **{k: grant.get(k) for k in ('id','agent_id','tier','scope','expires_at')}})
                    store.save()
                store.event('POWER', f"{agent_id} -> {grant.get('tier')} / {grant.get('scope')}", mission_id, grant_id=grant.get('id'))
                return self.json_response({'ok': True, 'grant': grant, 'effective': power.effective(agent_id, mission_id)})
            except Exception as exc:
                return self.json_response({'error': str(exc)}, 400)

        if parsed.path == '/api/power/revoke':
            count = power.revoke(grant_id=str(data.get('grant_id') or '') or None, agent_id=str(data.get('agent_id') or '') or None, mission_id=str(data.get('mission_id') or '') or None)
            with store.lock:
                store.state['metrics']['power_revokes'] += count
                store.save()
            store.event('POWER', f'revoked {count} power grant(s)', str(data.get('mission_id') or '') or None)
            return self.json_response({'ok': True, 'revoked': count})

        if parsed.path == '/api/revenue/scout':
            try:
                result = revenue.start_scout(
                    str(data.get('area') or 'Pinellas County, FL'),
                    quantity=int(data.get('quantity') or 30),
                    categories=str(data.get('categories') or ''),
                    auto_prepare_count=int(data.get('auto_prepare_count') or 5),
                    priority=int(data.get('priority') or 90),
                )
                return self.json_response(result, 201)
            except Exception as exc:
                return self.json_response({'error': str(exc)}, 400)

        if parsed.path == '/api/revenue/scout/schedule':
            try:
                result = revenue.schedule_scout(
                    str(data.get('area') or 'Pinellas County, FL'),
                    quantity=int(data.get('quantity') or 30),
                    categories=str(data.get('categories') or ''),
                    auto_prepare_count=int(data.get('auto_prepare_count') or 5),
                    interval_hours=int(data.get('interval_hours') or 24),
                    max_runs=int(data.get('max_runs') or 0) or None,
                )
                return self.json_response(result, 201)
            except Exception as exc:
                return self.json_response({'error': str(exc)}, 400)

        if parsed.path == '/api/revenue/review/batch':
            try:
                result = revenue.batch_review(data.get('prospect_ids') or [], str(data.get('decision') or ''), engine, note=str(data.get('note') or ''))
                return self.json_response(result)
            except Exception as exc:
                return self.json_response({'error': str(exc)}, 400)

        if parsed.path == '/api/revenue/prospects':
            try:
                prospect = revenue.add_prospect(data)
                return self.json_response(prospect, 201)
            except Exception as exc:
                return self.json_response({'error': str(exc)}, 400)

        parts_rev = [p for p in parsed.path.split('/') if p]
        if len(parts_rev) == 5 and parts_rev[:3] == ['api','revenue','prospects']:
            prospect_id, action = parts_rev[3], parts_rev[4]
            try:
                if action == 'enqueue':
                    result = revenue.enqueue(prospect_id, data.get('inputs') or [], priority=int(data.get('priority') or 70))
                    return self.json_response(result, 201)
                if action == 'stage':
                    return self.json_response(revenue.set_stage(prospect_id, str(data.get('stage') or ''), note=str(data.get('note') or '')))
                if action == 'visit':
                    return self.json_response(revenue.log_visit(
                        prospect_id, str(data.get('outcome') or ''), str(data.get('note') or ''),
                        contact_name=str(data.get('contact_name') or ''), contact_email=str(data.get('contact_email') or ''), contact_phone=str(data.get('contact_phone') or ''),
                        follow_up_at=data.get('follow_up_at') or None,
                    ))
                if action == 'follow-up':
                    return self.json_response(revenue.set_follow_up(prospect_id, data.get('follow_up_at') or None, note=str(data.get('note') or '')))
            except Exception as exc:
                return self.json_response({'error': str(exc)}, 400)

        if parsed.path == '/api/conversion/cases':
            try:
                case = conversion.open_case(str(data.get('prospect_id') or ''), package_id=data.get('package_id') or None, quoted_price=data.get('quoted_price'))
                return self.json_response(case, 201)
            except Exception as exc:
                return self.json_response({'error': str(exc)}, 400)

        parts_conv = [p for p in parsed.path.split('/') if p]
        if len(parts_conv) == 5 and parts_conv[:3] == ['api','conversion','cases']:
            case_id, action = parts_conv[3], parts_conv[4]
            try:
                if action == 'proposal':
                    return self.json_response(conversion.generate_proposal(case_id))
                if action == 'milestone':
                    return self.json_response(conversion.record_milestone(case_id, str(data.get('milestone') or ''), confirm=str(data.get('confirm') or ''), note=str(data.get('note') or ''), amount=data.get('amount'), reference=str(data.get('reference') or '')))
                if action == 'onboarding':
                    return self.json_response(conversion.generate_onboarding(case_id))
                if action == 'onboarding-submit':
                    return self.json_response(conversion.submit_onboarding(case_id, data.get('answers') or {}))
                if action == 'fulfillment':
                    return self.json_response(conversion.launch_fulfillment(case_id, priority=int(data.get('priority') or 80)), 201)
            except Exception as exc:
                return self.json_response({'error': str(exc)}, 400)

        if parsed.path == '/api/commander/run':
            try:
                return self.json_response(commander.run(str(data.get('prompt') or ''), mode=str(data.get('mode') or 'build_only')), 201)
            except CommanderBatchError as exc:
                return self.json_response({'error': str(exc)}, 400)
            except Exception as exc:
                return self.json_response({'error': str(exc)}, 500)

        if parsed.path == '/api/commander/plan':
            try:
                return self.json_response(commander.plan(str(data.get('prompt') or ''), mode=str(data.get('mode') or 'build_only')))
            except CommanderBatchError as exc:
                return self.json_response({'error': str(exc)}, 400)
            except Exception as exc:
                return self.json_response({'error': str(exc)}, 500)

        if parsed.path == '/api/automation/enqueue':
            try:
                job = automation.enqueue(str(data.get('pack_id') or ''), data.get('params') or {}, data.get('inputs') or [], priority=int(data.get('priority') or 50))
                return self.json_response(job, 201)
            except Exception as exc:
                return self.json_response({'error': str(exc)}, 400)

        if parsed.path == '/api/automation/schedules':
            try:
                sched = automation.add_schedule(
                    str(data.get('name') or data.get('pack_id') or 'Automation schedule'), str(data.get('pack_id') or ''), data.get('params') or {},
                    kind=str(data.get('kind') or 'interval'), interval_minutes=data.get('interval_minutes'), run_at=data.get('run_at'),
                    enabled=bool(data.get('enabled', True)), max_runs=data.get('max_runs'), priority=int(data.get('priority') or 50), overlap_policy=str(data.get('overlap_policy') or 'SKIP_IF_OPEN'),
                )
                return self.json_response(sched, 201)
            except Exception as exc:
                return self.json_response({'error': str(exc)}, 400)

        parts_auto = [p for p in parsed.path.split('/') if p]
        if len(parts_auto) == 4 and parts_auto[:2] == ['api','automation']:
            ident, action = parts_auto[2], parts_auto[3]
            try:
                if action == 'cancel':
                    job = automation.get_job(ident)
                    if protected_cancel_requires_force(job.get('pack_id')) and not bool(data.get('force')):
                        return self.json_response({
                            'error': 'protected money/passive automation requires explicit force=true to cancel',
                            'requires_force': True,
                            'pack_id': job.get('pack_id'),
                        }, 409)
                    return self.json_response(automation.cancel_job(ident))
                if action == 'enable':
                    return self.json_response(automation.set_schedule_enabled(ident, True))
                if action == 'pause':
                    schedule = automation.get_schedule(ident)
                    if (
                        protected_schedule_pause_requires_force(
                            schedule.get('pack_id'),
                            schedule.get('interval_minutes'),
                        )
                        and not bool(data.get('force'))
                    ):
                        return self.json_response({
                            'error': 'protected hourly active-cash schedule requires explicit force=true to pause',
                            'requires_force': True,
                            'pack_id': schedule.get('pack_id'),
                        }, 409)
                    return self.json_response(
                        automation.set_schedule_enabled(
                            ident,
                            False,
                        )
                    )
            except Exception as exc:
                return self.json_response({'error': str(exc)}, 400)

        if parsed.path in {'/api/missions', '/api/triggers/webhook'}:
            if parsed.path.endswith('/webhook') and not self._webhook_authorized():
                return self.json_response({'error': 'unauthorized webhook'}, 401)
            brief = str(data.get('brief') or '').strip()
            if not brief:
                return self.json_response({'error': 'brief is required'}, 400)
            try:
                mission = engine.create_mission(
                    str(data.get('title') or 'Untitled mission'), brief,
                    str(data.get('workflow_id') or 'core_handoff'), str(data.get('run_mode') or 'auto'),
                    inputs=data.get('inputs') or [],
                    trigger={'type': 'webhook'} if parsed.path.endswith('/webhook') else {'type': 'manual'},
                    token_budget=data.get('token_budget'), stage_token_limit=data.get('stage_token_limit'), delivery_recipe_id=data.get('delivery_recipe_id'),
                )
            except Exception as exc:
                return self.json_response({'error': str(exc)}, 400)
            return self.json_response(mission, 201)

        parts = [p for p in parsed.path.split('/') if p]
        if len(parts) == 4 and parts[:2] == ['api', 'missions']:
            mission_id, action = parts[2], parts[3]
            try:
                if action == 'step':
                    return self.json_response(engine.step(mission_id))
                if action == 'pause':
                    return self.json_response(engine.pause(mission_id))
                if action == 'resume':
                    return self.json_response(engine.resume(mission_id))
                if action == 'cancel':
                    mission = self._mission_by_id(mission_id)
                    pack_id = str(((mission or {}).get('workflow_pack') or {}).get('pack_id') or (mission or {}).get('workflow_id') or '')
                    if protected_cancel_requires_force(pack_id) and not bool(data.get('force')):
                        return self.json_response({
                            'error': 'protected money/passive mission requires explicit force=true to cancel',
                            'requires_force': True,
                            'pack_id': pack_id,
                        }, 409)
                    return self.json_response(engine.cancel(mission_id))
                if action == 'approve':
                    return self.json_response(engine.approve(mission_id, note=str(data.get('note') or ''), scope=str(data.get('scope') or 'verified_outbox_bundle')))
                if action == 'reject':
                    return self.json_response(engine.reject_approval(mission_id, note=str(data.get('note') or 'Commander requested changes')))
                if action == 'action-approve':
                    return self.json_response(engine.approve_external_actions(mission_id, note=str(data.get('note') or ''), confirm=str(data.get('confirm') or '')))
                if action == 'action-reject':
                    return self.json_response(engine.reject_external_actions(mission_id, note=str(data.get('note') or 'Commander declined external delivery')))
            except KeyError:
                return self.json_response({'error': 'mission not found'}, 404)
            except Exception as exc:
                return self.json_response({'error': str(exc)}, 400)

        if parsed.path == '/api/reset':
            power.revoke(reason='runtime_reset')
            store.reset()
            engine._migrate_state()
            store.event('BOOT', 'runtime state reset')
            return self.json_response({'ok': True})

        return self.json_response({'error': 'not found'}, 404)


if __name__ == '__main__':
    print(f'ULTRON Replica v0.50 running at http://{HOST}:{PORT}')
    print(f'Mode: {MODE} / model: {provider.model}')
    print('Workspace tools: ON / semantic ingestion: ON / durable memory: ON / evidence ledger: ON / native provider projection: ON in StarNet mode / human approval + SHIPPING: ON / Commander Power Console: ON / host tool broker: ON / Action Recipe Bay: ON / reusable workflow packs: ON / durable automation queue+scheduler: ON / Price Marketing Revenue OS + CRM: ON / Revenue Inbox + field follow-up: ON / Production Launch Doctor: ON / controlled connectors + second approval gate: ON / raw external actions: OFF by default / UI API token: ON')
    server = BoundedThreadingHTTPServer((HOST, PORT), Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        watcher.stop()
        try:
            agent_supervisor.stop()
        except Exception:
            pass
        try:
            short_video_social_supervisor.stop()
        except Exception:
            pass
        print('\nShutting down.')
