"""Local owner-review HTTP interface. No farm, model inference or sending."""
from __future__ import annotations

import json
import re
import secrets
import socket
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .httpauth import token_ok
from .price_marketing_enquiries import EnquiryConflict, EnquiryError, EnquiryStore
from .price_marketing_enquiry_model import EnquiryModelProcessor
from .price_marketing_opportunities import OpportunityStore
from .price_marketing_discovery import DiscoveryStore
from .price_marketing_readiness import ReadinessStore
from .price_marketing_onboarding import OnboardingStore
from .price_marketing_economics import EconomicsStore
from .price_marketing_qualification import QualificationStore
from .price_marketing_messages import SalesMessageStore
from .price_marketing_support import SupportStore
from .price_marketing_acquisition import AcquisitionStore
from .price_marketing_destination import DestinationHandoff


ASSETS = Path(__file__).resolve().parents[1] / "frontend/price-marketing-review"
DEFAULT_PORT = 8877
MAX_BODY = 16384
CSP = "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"


class ReviewServer(ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def create_server(db_path: Path, port: int = DEFAULT_PORT) -> ReviewServer:
    if type(port) is not int or not 0 <= port <= 65535:
        raise ValueError("port must be an integer between 0 and 65535")
    assets = {}
    for url, name, content_type in (
        ("/", "index.html", "text/html; charset=utf-8"),
        ("/review.js", "review.js", "text/javascript; charset=utf-8"),
        ("/readiness.js", "readiness.js", "text/javascript; charset=utf-8"),
        ("/onboarding.js", "onboarding.js", "text/javascript; charset=utf-8"),
        ("/economics.js", "economics.js", "text/javascript; charset=utf-8"),
        ("/qualification.js", "qualification.js", "text/javascript; charset=utf-8"),
        ("/messages.js", "messages.js", "text/javascript; charset=utf-8"),
        ("/support.js", "support.js", "text/javascript; charset=utf-8"),
        ("/acquisition.html", "acquisition.html", "text/html; charset=utf-8"),
        ("/acquisition.js", "acquisition.js", "text/javascript; charset=utf-8"),
        ("/review.css", "review.css", "text/css; charset=utf-8"),
    ):
        path = ASSETS / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 256 * 1024:
            raise ValueError("review UI assets are missing or invalid")
        assets[url] = (path.read_bytes(), content_type)
    store = EnquiryStore(db_path)
    processor = EnquiryModelProcessor(store)
    opportunities = OpportunityStore(store)
    discovery = DiscoveryStore(opportunities)
    readiness = ReadinessStore(discovery)
    onboarding = OnboardingStore(readiness)
    economics = EconomicsStore(discovery)
    qualification = QualificationStore(discovery)
    messages = SalesMessageStore(qualification)
    support = SupportStore(onboarding)
    acquisition = AcquisitionStore(store)
    handoffs = DestinationHandoff(store)
    session_token = secrets.token_urlsafe(32)

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def log_message(self, *_args):
            pass

        def reply(self, status: int, content: bytes, content_type: str = "application/json; charset=utf-8"):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(content)

        def json_reply(self, status: int, value: dict):
            self.reply(status, json.dumps(value, ensure_ascii=False).encode("utf-8"))

        def error(self, status: int, message: str):
            self.json_reply(status, {"error": message})

        def allowed(self, *, api: bool = False, mutation: bool = False) -> bool:
            hosts = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
            host = self.headers.get("Host", "")
            if len(self.headers.get_all("Host", [])) != 1 or host not in hosts:
                self.error(403, "This review workspace accepts its local host only.")
                return False
            origin = self.headers.get("Origin")
            if (origin is not None and origin != "http://" + host) or (mutation and origin is None):
                self.error(403, "Open the local workspace before recording a decision.")
                return False
            if self.headers.get("Sec-Fetch-Site") == "cross-site":
                self.error(403, "Cross-site access is unavailable.")
                return False
            if api:
                presented = self.headers.get("X-Review-Token", "")
                if not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", presented) or not token_ok(presented, session_token):
                    self.error(401, "Reopen the session link from the local launcher.")
                    return False
            return True

        def do_GET(self):
            if not self.allowed():
                return
            parsed = urlsplit(self.path)
            if parsed.scheme or parsed.netloc:
                return self.error(400, "Use a local workspace path.")
            if parsed.path in assets and not parsed.query:
                content, kind = assets[parsed.path]
                return self.reply(200, content, kind)
            if parsed.path == "/favicon.ico":
                return self.reply(204, b"", "image/x-icon")
            if parsed.path == "/health" and not parsed.query:
                return self.json_reply(200, {"app": "price-marketing-owner-review", "loopback_only": True,
                                            "model_inference_enabled": False, "sending_enabled": False})
            if not parsed.path.startswith("/api/"):
                return self.error(404, "Page not found.")
            if not self.allowed(api=True):
                return
            try:
                if parsed.path == '/api/acquisition' and not parsed.query:
                    return self.json_reply(200, acquisition.queue())
                acquisition_get = re.fullmatch(r'/api/acquisition/([A-Z0-9][A-Z0-9-]{0,100})', parsed.path)
                if acquisition_get and not parsed.query:
                    return self.json_reply(200, acquisition.bundle(acquisition_get[1]))
                if parsed.path == '/api/processing' and not parsed.query:
                    return self.json_reply(200, {'control': processor.processing_control()})
                if parsed.path in {"/api/enquiries", "/api/opportunities"}:
                    query = parse_qs(parsed.query, keep_blank_values=True)
                    if set(query) - {"include_closed"} or query.get("include_closed", ["false"]) not in (["true"], ["false"]):
                        return self.error(400, "Unsupported queue filter.")
                    queue = opportunities if parsed.path == "/api/opportunities" else store
                    return self.json_reply(200, {"records": queue.queue(include_closed=query.get("include_closed") == ["true"], limit=500), "limit": 500})
                opportunity_match = re.fullmatch(r"/api/opportunities/([1-9][0-9]{0,9})", parsed.path)
                if opportunity_match and not parsed.query:
                    opportunity_id = int(opportunity_match[1])
                    return self.json_reply(200, {"opportunity": opportunities.get(opportunity_id), "history": opportunities.history(opportunity_id),
                                                 "sales_discovery": discovery.bundle(opportunity_id), "sales_readiness": readiness.bundle(opportunity_id),
                                                 "offer_economics": economics.bundle(opportunity_id),
                                                 "service_qualification": qualification.bundle(opportunity_id),
                                                 "sales_messages": messages.bundle(opportunity_id),
                                                 "delivery_project": onboarding.bundle(opportunity_id), "support": support.bundle(opportunity_id)})
                support_match = re.fullmatch(r"/api/(support-cases|support-reviews)/([1-9][0-9]{0,9})", parsed.path)
                if support_match and not parsed.query:
                    value = support.case_history(int(support_match[2])) if support_match[1] == 'support-cases' else support.review_revision(int(support_match[2]))
                    return self.json_reply(200, {"support_case" if support_match[1] == 'support-cases' else "support_review": value})
                message_match = re.fullmatch(r"/api/opportunities/([1-9][0-9]{0,9})/messages/([1-9][0-9]{0,9})", parsed.path)
                if message_match and not parsed.query:
                    return self.json_reply(200, {"message": messages.snapshot(int(message_match[1]), int(message_match[2]))})
                qualification_match = re.fullmatch(r"/api/opportunities/([1-9][0-9]{0,9})/qualification/([1-9][0-9]{0,9})", parsed.path)
                if qualification_match and not parsed.query:
                    return self.json_reply(200, {"qualification": qualification.snapshot(int(qualification_match[1]), int(qualification_match[2]))})
                estimate_match = re.fullmatch(r"/api/opportunities/([1-9][0-9]{0,9})/economics/([1-9][0-9]{0,9})", parsed.path)
                if estimate_match and not parsed.query:
                    return self.json_reply(200, {"estimate": economics.snapshot(int(estimate_match[1]), int(estimate_match[2]))})
                project_match = re.fullmatch(r"/api/project-revisions/([1-9][0-9]{0,9})", parsed.path)
                if project_match and not parsed.query:
                    return self.json_reply(200, {"revision": onboarding.revision(int(project_match[1]))})
                draft_match = re.fullmatch(r"/api/proposal-drafts/([1-9][0-9]{0,9})", parsed.path)
                if draft_match and not parsed.query:
                    return self.json_reply(200, {"draft": discovery.draft(int(draft_match[1]))})
                match = re.fullmatch(r"/api/enquiries/([1-9][0-9]{0,9})", parsed.path)
                if match and not parsed.query:
                    enquiry_id = int(match[1])
                    opportunity = opportunities.for_enquiry(enquiry_id)
                    return self.json_reply(200, {"record": store.get(enquiry_id), "history": store.history(enquiry_id),
                                                 "destination_handoffs": handoffs.list(enquiry_id),
                                                 "model_runs": processor.runs(enquiry_id), "opportunity": opportunity,
                                                 "opportunity_history": opportunities.history(opportunity["id"]) if opportunity else [],
                                                 "sales_discovery": discovery.bundle(opportunity["id"]) if opportunity else None,
                                                 "sales_readiness": readiness.bundle(opportunity["id"]) if opportunity else None,
                                                 "offer_economics": economics.bundle(opportunity["id"]) if opportunity else None,
                                                 "service_qualification": qualification.bundle(opportunity["id"]) if opportunity else None,
                                                 "sales_messages": messages.bundle(opportunity["id"]) if opportunity else None,
                                                 "delivery_project": onboarding.bundle(opportunity["id"]) if opportunity else None,
                                                 "support": support.bundle(opportunity["id"]) if opportunity else None})
                self.error(404, "Review endpoint not found.")
            except EnquiryError as exc:
                self.error(404, str(exc))
            except sqlite3.Error:
                self.error(503, "The local database is unavailable. Reload before continuing.")

        def do_POST(self):
            if not self.allowed(api=True, mutation=True):
                return
            parsed = urlsplit(self.path)
            match = re.fullmatch(r"/api/enquiries/([1-9][0-9]{0,9})/(review|resolve-model|opportunity)", parsed.path)
            opportunity_match = re.fullmatch(r"/api/opportunities/([1-9][0-9]{0,9})/(update|discovery|proposal-draft|readiness|readiness-check|project|economics|qualification|messages|message-review|support-cases|support-reviews)", parsed.path)
            acquisition_match = re.fullmatch(r'/api/acquisition/([A-Z0-9][A-Z0-9-]{0,100})/reviews', parsed.path)
            is_control = parsed.path == '/api/processing'
            if (not match and not is_control and not opportunity_match and not acquisition_match) or parsed.query or parsed.scheme or parsed.netloc:
                return self.error(404, "Review endpoint not found.")
            if self.headers.get("Content-Type", "").split(";", 1)[0].strip() != "application/json":
                return self.error(415, "Review decisions require JSON.")
            lengths = self.headers.get_all("Content-Length", [])
            if len(lengths) != 1 or len(lengths[0]) > 7 or not re.fullmatch(r"[0-9]+", lengths[0]) or self.headers.get("Transfer-Encoding"):
                return self.error(400, "A single content length is required.")
            length = int(lengths[0])
            if not 1 <= length <= MAX_BODY:
                return self.error(413, "Review request is too large or empty.")
            try:
                raw = self.rfile.read(length)
                if len(raw) != length:
                    return self.error(400, "Review request was incomplete.")
                payload = json.loads(raw.decode("utf-8"))
                sales_fields = {'expected_enquiry_version','owner','next_action','next_action_due_date','note'}
                discovery_fields = {'expected_opportunity_version','expected_enquiry_version','owner'}
                if acquisition_match:
                    fields = {'expected_revision','expected_binding_sha256','owner','next_action','next_action_due_date','review'}
                elif opportunity_match and opportunity_match[2] == 'support-cases':
                    fields = {'case_key','expected_revision','project_revision_id','project_sha256','owner','case'}
                elif opportunity_match and opportunity_match[2] == 'support-reviews':
                    fields = {'expected_revision','project_revision_id','project_sha256','support_sha256','owner','review'}
                elif opportunity_match and opportunity_match[2] == 'messages':
                    fields = {'expected_revision','expected_binding_sha256','owner','options'}
                elif opportunity_match and opportunity_match[2] == 'message-review':
                    fields = {'expected_message_revision','expected_review_revision','expected_body_sha256','disposition','owner','note'}
                elif opportunity_match and opportunity_match[2] == 'qualification':
                    fields = discovery_fields | {'expected_revision','expected_discovery_revision','expected_proof_sha256','assessment'}
                elif opportunity_match and opportunity_match[2] == 'economics':
                    fields = discovery_fields | {'expected_revision','expected_discovery_revision','expected_catalog_sha256','assumptions'}
                elif opportunity_match and opportunity_match[2] == 'project':
                    fields = discovery_fields | {'expected_revision','readiness_id','readiness_sha256','proposal_id','proposal_sha256','plan'}
                elif opportunity_match and opportunity_match[2] == 'readiness':
                    fields = discovery_fields | {'expected_revision','proposal_id','proposal_sha256','readiness'}
                elif opportunity_match and opportunity_match[2] == 'readiness-check':
                    fields = {'expected_revision','owner','check_key'}
                elif opportunity_match and opportunity_match[2] == 'discovery':
                    fields = discovery_fields | {'expected_revision','discovery'}
                elif opportunity_match and opportunity_match[2] == 'proposal-draft':
                    fields = discovery_fields | {'expected_discovery_revision'}
                elif opportunity_match:
                    fields = sales_fields | {'expected_version','stage'}
                elif match and match[2] == 'opportunity':
                    fields = sales_fields
                elif is_control:
                    fields = {'paused','expected_version','owner','note'}
                elif match[2] == 'resolve-model':
                    fields = {'run_id','expected_attempt','expected_version','request_sha256','disposition','owner','note','evidence_reference','prior_attempt_resolved'}
                else:
                    fields = {"expected_version", "disposition", "owner", "note"}
                if not isinstance(payload, dict) or set(payload) != fields:
                    return self.error(400, "Review fields are missing or unsupported.")
                if acquisition_match:
                    result = acquisition.save(acquisition_match[1], **payload)
                    self.json_reply(200, {'saved':True, 'record':result['record'], 'duplicate':result['duplicate'], 'external_actions':0})
                elif opportunity_match and opportunity_match[2] in {'support-cases','support-reviews'}:
                    operation = support.save_case if opportunity_match[2] == 'support-cases' else support.save_review
                    result = operation(int(opportunity_match[1]), **payload)
                    self.json_reply(200, {'record': result['record'], 'duplicate': result['duplicate'], 'saved': True, 'external_actions': 0})
                elif opportunity_match and opportunity_match[2] in {'messages','message-review'}:
                    action = messages.prepare if opportunity_match[2] == 'messages' else messages.review
                    result = action(int(opportunity_match[1]), **payload)
                    self.json_reply(200, {'message': result['record'], 'duplicate': result['duplicate'], 'saved': True, 'messages_sent': 0, 'model_calls': 0})
                elif opportunity_match and opportunity_match[2] == 'qualification':
                    result = qualification.save(int(opportunity_match[1]), **payload)
                    self.json_reply(200, {'qualification': result['record'], 'duplicate': result['duplicate'], 'saved': True, 'buyer_verified': False, 'messages_sent': 0})
                elif opportunity_match and opportunity_match[2] == 'economics':
                    result = economics.save(int(opportunity_match[1]), **payload)
                    self.json_reply(200, {'estimate': result['record'], 'duplicate': result['duplicate'], 'saved': True, 'price_approved': False, 'messages_sent': 0})
                elif opportunity_match and opportunity_match[2] == 'project':
                    result = onboarding.save(int(opportunity_match[1]), **payload)
                    self.json_reply(200, {'project': result['record'], 'duplicate': result['duplicate'], 'saved': True, 'delivery_started': False})
                elif opportunity_match and opportunity_match[2] == 'readiness':
                    result = readiness.save(int(opportunity_match[1]), **payload)
                    self.json_reply(200, {'readiness': result['record'], 'duplicate': result['duplicate'], 'saved': True, 'delivery_started': False})
                elif opportunity_match and opportunity_match[2] == 'readiness-check':
                    result = readiness.check(int(opportunity_match[1]), **payload)
                    self.json_reply(200, {'check': result['record'], 'duplicate': result['duplicate'], 'saved': True, 'delivery_started': False})
                elif opportunity_match and opportunity_match[2] == 'discovery':
                    result = discovery.save(int(opportunity_match[1]), **payload)
                    self.json_reply(200, {'discovery': result['record'], 'duplicate': result['duplicate'], 'saved': True, 'messages_sent': 0})
                elif opportunity_match and opportunity_match[2] == 'proposal-draft':
                    result = discovery.prepare(int(opportunity_match[1]), **payload)
                    self.json_reply(200, {'draft': result['record'], 'duplicate': result['duplicate'], 'saved': True, 'messages_sent': 0, 'model_calls': 0})
                elif opportunity_match:
                    opportunity = opportunities.update(int(opportunity_match[1]), **payload)
                    self.json_reply(200, {'opportunity': opportunity, 'saved': True, 'messages_sent': 0})
                elif match and match[2] == 'opportunity':
                    result = opportunities.create(int(match[1]), **payload)
                    self.json_reply(200, {'opportunity': result['record'], 'duplicate': result['duplicate'], 'saved': True, 'messages_sent': 0})
                elif is_control:
                    self.json_reply(200, {'control': processor.set_processing_paused(**payload), 'saved': True})
                elif match[2] == 'resolve-model':
                    run = processor.resolve_run(int(match[1]), **payload)
                    self.json_reply(200, {'run': run, 'record': store.get(int(match[1])), 'saved': True, 'model_calls': 0})
                else:
                    record = store.review(int(match[1]), **payload)
                    self.json_reply(200, {"record": record, "saved": True, "messages_sent": 0})
            except EnquiryConflict as exc:
                self.error(409, str(exc))
            except EnquiryError as exc:
                self.error(400, str(exc))
            except (UnicodeError, ValueError, RecursionError):
                self.error(400, "Review fields are invalid. Check the owner, note, decision and version.")
            except (sqlite3.Error, OSError):
                self.error(503, "Save could not be confirmed. Reload the record before trying again.")

        def do_OPTIONS(self):
            self.error(405, "Method unavailable.")

        do_PUT = do_DELETE = do_PATCH = do_OPTIONS

    server = ReviewServer(("127.0.0.1", port), Handler)
    server.session_token = session_token
    server.session_url = f"http://127.0.0.1:{server.server_port}/#session={session_token}"
    return server
