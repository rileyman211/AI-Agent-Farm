"""Local website intake into the existing owner queue. No model or send action.

This loopback preview is intentionally separate from the private review server.
It is not a production hosting, authentication, spam or CRM connector solution.
"""
from __future__ import annotations

import json
import re
import socket
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .price_marketing_enquiries import EnquiryConflict, EnquiryError, EnquiryStore, _text

ASSETS = Path(__file__).resolve().parents[1] / "business_setup/website"
DEFAULT_PORT = 8878
MAX_BODY = 16384
INTERESTS = {
    "AI workflow pilot", "Website build or improvement", "Website + AI workflow",
    "Local marketing project", "Restaurant Starter Kit", "Quick Marketing Audit",
    "Same-Day Promo Pack", "Not sure yet",
}
FIELDS = {"event_id", "name", "business", "email", "interest", "website", "challenge", "followup"}
CSP = "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"


def capture_payload(value: object, *, interests=None, source="price_website_local_preview") -> dict:
    allowed_interests = INTERESTS if interests is None else interests
    if not isinstance(allowed_interests, (set, frozenset, tuple, list)) or not allowed_interests or any(not isinstance(item, str) or not item or len(item)>80 for item in allowed_interests):
        raise EnquiryError("Configured service choices are invalid.")
    if not isinstance(source,str) or len(source)>80 or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]*",source):
        raise EnquiryError("Configured enquiry source is invalid.")
    if not isinstance(value, dict) or set(value) != FIELDS:
        raise EnquiryError("Enquiry fields are missing or unsupported.")
    event_id = value["event_id"]
    if not isinstance(event_id, str) or not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", event_id):
        raise EnquiryError("A valid submission identifier is required.")
    fields = {key: _text(value[key], key, limit, required=key != "website", multiline=key == "challenge")
              for key, limit in (("name", 100), ("business", 140), ("email", 180),
                                 ("interest", 80), ("website", 300), ("challenge", 1800))}
    if fields["interest"] not in allowed_interests:
        raise EnquiryError("Choose an available service interest.")
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", fields["email"]):
        raise EnquiryError("Enter a valid reply email.")
    if len(fields["challenge"]) < 10:
        raise EnquiryError("Describe the problem in at least 10 characters.")
    if fields["website"]:
        try:
            url = urlsplit(fields["website"])
            if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password:
                raise ValueError()
        except ValueError:
            raise EnquiryError("Use a public http or https website address without credentials.") from None
    if type(value["followup"]) is not bool:
        raise EnquiryError("Follow-up permission must be explicitly true or false.")
    message = ("Service interest: " + fields["interest"] + "\nWebsite / public page: " +
               (fields["website"] or "Not supplied") + "\n\n" + fields["challenge"])
    return dict(source=source, event_id=event_id, business_name=fields["business"],
                contact_name=fields["name"], email=fields["email"], message=message,
                contact_permission=value["followup"], sensitive_data=False, data_kind="LOCAL_UNVERIFIED")


class WebsiteServer(ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def create_server(db_path: Path, port: int = DEFAULT_PORT, *, asset_root=None, asset_names=None,
                  payload_adapter=None, receipt_prefix="PM") -> WebsiteServer:
    if type(port) is not int or not 0 <= port <= 65535:
        raise ValueError("port must be an integer between 0 and 65535")
    if not isinstance(receipt_prefix,str) or not re.fullmatch(r"[A-Z0-9]{2,12}",receipt_prefix):
        raise ValueError("Receipt prefix is invalid.")
    if payload_adapter is not None and not callable(payload_adapter):
        raise ValueError("Payload adapter must be callable.")
    root = Path(ASSETS if asset_root is None else asset_root).absolute()
    if root.is_symlink() or root.resolve()!=root or not root.is_dir():
        raise ValueError("Website asset root must be a real directory.")
    database = Path(db_path).resolve()
    if database==root or root in database.parents:
        raise ValueError("The database must stay outside public website assets.")
    names = asset_names if asset_names is not None else (("index.html", "text/html"), ("privacy.html", "text/html"),
                       ("websites.html", "text/html"), ("ai-workflows.html", "text/html"),
                       ("app.js", "text/javascript"), ("styles.css", "text/css"))
    if not isinstance(names,(list,tuple)) or not 1<=len(names)<=12:
        raise ValueError("Website asset list is invalid.")
    assets = {}
    kinds = {"html":"text/html","css":"text/css","js":"text/javascript"}
    for pair in names:
        if not isinstance(pair,(tuple,list)) or len(pair)!=2:
            raise ValueError("Website asset entry is invalid.")
        name,kind = pair
        if not isinstance(name,str) or not re.fullmatch(r"[a-z][a-z0-9-]*\.(html|css|js)",name) or kind!=kinds[name.rsplit('.',1)[1]] or "/"+name in assets:
            raise ValueError("Website asset name/type is invalid or repeated.")
        path = root / name
        if path.is_symlink() or not path.is_file() or path.resolve()!=path or path.stat().st_nlink!=1 or path.stat().st_size > 256 * 1024:
            raise ValueError("Website assets are missing or invalid.")
        assets["/" + name] = (path.read_bytes(), kind + "; charset=utf-8")
    if "/index.html" not in assets:
        raise ValueError("Website homepage is missing.")
    assets["/"] = assets["/index.html"]
    store = EnquiryStore(db_path)

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def log_message(self, *_args):
            pass  # No contact information in access logs.

        def reply(self, status, content, kind="application/json; charset=utf-8"):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(content)

        def json_reply(self, status, value):
            self.reply(status, json.dumps(value).encode("utf-8"))

        def error(self, status, message):
            self.json_reply(status, {"error": message})

        def allowed(self, mutation=False):
            host = self.headers.get("Host", "")
            hosts = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
            if len(self.headers.get_all("Host", [])) != 1 or host not in hosts:
                self.error(403, "This preview accepts its local host only.")
                return False
            origin = self.headers.get("Origin")
            if (origin is not None and origin != "http://" + host) or (mutation and origin is None) or self.headers.get("Sec-Fetch-Site") == "cross-site":
                self.error(403, "Open this local website before submitting.")
                return False
            return True

        def do_GET(self):
            if not self.allowed():
                return
            parsed = urlsplit(self.path)
            if parsed.scheme or parsed.netloc:
                return self.error(404, "Page not found.")
            if parsed.query:
                # Only non-personal service selection is supported on the home
                # page. Queries never authorize processing or customer contact.
                query = parse_qs(parsed.query, keep_blank_values=True)
                if (parsed.path not in {"/", "/index.html"} or set(query) != {"service"}
                        or query["service"] not in (["website"], ["ai"], ["combined"])):
                    return self.error(404, "Page not found.")
            if parsed.path in assets:
                return self.reply(200, *assets[parsed.path])
            if parsed.path == "/api/capture-status":
                return self.json_reply(200, {"schema": 1, "mode": "LOCAL_PREVIEW", "destination": "LOCAL_OWNER_REVIEW", "model_calls": 0, "messages_sent": 0})
            if parsed.path == "/favicon.ico":
                return self.reply(204, b"", "image/x-icon")
            self.error(404, "Page not found.")

        def do_POST(self):
            if not self.allowed(mutation=True):
                return
            if self.path != "/api/enquiries":
                return self.error(404, "Intake endpoint not found.")
            if self.headers.get("Content-Type", "").split(";", 1)[0].strip() != "application/json":
                return self.error(415, "Enquiries require JSON.")
            lengths = self.headers.get_all("Content-Length", [])
            if len(lengths) != 1 or len(lengths[0]) > 7 or not re.fullmatch(r"[0-9]+", lengths[0]) or self.headers.get("Transfer-Encoding"):
                return self.error(400, "A single content length is required.")
            length = int(lengths[0])
            if not 1 <= length <= MAX_BODY:
                return self.error(413, "Enquiry is too large or empty.")
            try:
                raw = self.rfile.read(length)
                if len(raw) != length:
                    return self.error(400, "Submission was incomplete.")
                def unique_keys(pairs):
                    result = {}
                    for key, item in pairs:
                        if key in result:
                            raise ValueError("Duplicate field")
                        result[key] = item
                    return result
                value = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_keys)
                adapter = payload_adapter or capture_payload
                result = store.ingest(adapter(value))
                record = result["record"]
                # An intake client never receives any queue/contact/review data.
                self.json_reply(200 if result["duplicate"] else 201, {
                    "saved": True, "mode": "LOCAL_PREVIEW", "event_id": record["event_id"],
                    "receipt": f"{receipt_prefix}-{record['id']:06d}", "duplicate": result["duplicate"],
                    "contact_permission": record["enquiry"]["contact_permission"],
                    "model_calls": 0, "messages_sent": 0,
                })
            except EnquiryConflict:
                self.error(409, "This submission identifier already has different content. Keep this page open and ask the owner to reconcile it.")
            except EnquiryError as exc:
                self.error(400, str(exc))
            except (UnicodeError, ValueError, RecursionError):
                self.error(400, "Enquiry fields are invalid.")
            except (sqlite3.Error, OSError):
                self.error(503, "Save could not be confirmed. Retry this unchanged submission.")

        def do_OPTIONS(self):
            self.error(405, "Method unavailable.")

        do_DELETE = do_PATCH = do_PUT = do_OPTIONS

    server = WebsiteServer(("127.0.0.1", port), Handler)
    server.local_url = f"http://127.0.0.1:{server.server_port}/"
    return server
