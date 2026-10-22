from __future__ import annotations

import hashlib
import json
import os
import smtplib
import ssl
import threading
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Dict, Iterable, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, build_opener, HTTPRedirectHandler


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=False)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


class ConnectorError(RuntimeError):
    def __init__(self, message: str, *, uncertain: bool = False):
        super().__init__(message)
        self.uncertain = bool(uncertain)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class ExternalActionBroker:
    """Host-owned connector registry, action planner, idempotency ledger and executor.

    Destinations live in config. Every action is normalized, hash-bound, separately approved,
    and durably marked STARTED before network I/O. STARTED-without-terminal becomes UNCERTAIN
    on restart and is never automatically replayed.
    """

    def __init__(self, config_path: Path, ledger_path: Path, timeout: int = 20, workspace_root_provider: Callable[[str], Path] | None = None):
        self.config_path = Path(config_path)
        self.ledger_path = Path(ledger_path)
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        self.timeout = max(2, min(int(timeout), 60))
        self.workspace_root_provider = workspace_root_provider
        self.lock = threading.RLock()
        self.connectors = self._load_config()
        self.ledger = self._load_ledger()
        self._recover_uncertain()

    def _load_config(self) -> Dict[str, Dict[str, Any]]:
        if not self.config_path.exists():
            return {}
        raw = json.loads(self.config_path.read_text(encoding='utf-8-sig'))
        out = {}
        for row in raw.get('connectors', []) if isinstance(raw, dict) else []:
            if not isinstance(row, dict):
                continue
            cid = str(row.get('id') or '').strip()
            if cid:
                out[cid] = dict(row)
        return out

    def _load_ledger(self):
        if not self.ledger_path.exists():
            data = {'version': 2, 'actions': {}, 'audit': []}
            self._save_ledger(data)
            return data
        try:
            raw = json.loads(self.ledger_path.read_text(encoding='utf-8'))
            return raw if isinstance(raw, dict) else {'version': 2, 'actions': {}, 'audit': []}
        except Exception:
            data = {'version': 2, 'actions': {}, 'audit': [{'ts': utcnow(), 'event': 'corrupt_ledger_fail_closed'}]}
            self._save_ledger(data)
            return data

    def _save_ledger(self, data=None):
        data = data or self.ledger
        tmp = self.ledger_path.with_suffix(self.ledger_path.suffix + '.tmp')
        tmp.write_text(json.dumps(data, indent=2, sort_keys=True), encoding='utf-8')
        tmp.replace(self.ledger_path)

    def _recover_uncertain(self):
        changed = False
        for row in self.ledger.setdefault('actions', {}).values():
            if row.get('status') == 'STARTED':
                row['status'] = 'UNCERTAIN'
                row['uncertain_at'] = utcnow()
                row['uncertain_reason'] = 'runtime restarted after dispatch began; automatic replay refused'
                changed = True
        if changed:
            self.ledger.setdefault('audit', []).append({'ts': utcnow(), 'event': 'recovered_uncertain_actions'})
            self._save_ledger()

    def status(self) -> Dict[str, Any]:
        rows = []
        for cid, cfg in self.connectors.items():
            kind = str(cfg.get('kind') or '')
            enabled = bool(cfg.get('enabled'))
            secret_envs = []
            for key in ('token_env','auth_env','username_env','password_env'):
                env = str(cfg.get(key) or '').strip()
                if env:
                    secret_envs.append(env)
            ready = enabled and all(bool(os.environ.get(env, '').strip()) for env in secret_envs if env != str(cfg.get('username_env') or '') or cfg.get('require_username', False))
            if kind == 'smtp_email':
                password_env = str(cfg.get('password_env') or '').strip()
                remote = str(cfg.get('host') or '').strip() not in {'127.0.0.1','localhost','::1'}
                ready = enabled and (not remote or (password_env and bool(os.environ.get(password_env, '').strip())))
            rows.append({
                'id': cid, 'kind': kind, 'enabled': enabled, 'ready': ready,
                'destination': self._destination(cfg),
                'credential_envs': secret_envs,
                'credentials_present': {env: bool(os.environ.get(env, '').strip()) for env in secret_envs},
                'recipient_aliases': sorted((cfg.get('recipient_aliases') or {}).keys()) if kind == 'smtp_email' else None,
            })
        counts = {}
        for row in self.ledger.get('actions', {}).values():
            counts[row.get('status','UNKNOWN')] = counts.get(row.get('status','UNKNOWN'),0)+1
        return {'connectors': rows, 'ledger_counts': counts}

    @staticmethod
    def _destination(cfg: Dict[str, Any]) -> str:
        kind = cfg.get('kind')
        if kind == 'webhook':
            u = urlparse(str(cfg.get('url') or ''))
            return f'{u.scheme}://{u.netloc}{u.path}' if u.scheme and u.netloc else str(cfg.get('url') or '')
        if kind == 'github_issue':
            return f"github:{cfg.get('repository','')}"
        if kind == 'smtp_email':
            return f"smtp:{cfg.get('host','')}:{cfg.get('port',587)}"
        return str(cfg.get('id') or '')

    def _connector(self, cid: str, expected_kind: str | None = None) -> Dict[str, Any]:
        cfg = self.connectors.get(str(cid or ''))
        if not cfg:
            raise ConnectorError(f'unknown connector: {cid}')
        if not cfg.get('enabled'):
            raise ConnectorError(f'connector disabled: {cid}')
        if expected_kind and cfg.get('kind') != expected_kind:
            raise ConnectorError(f'connector {cid} is {cfg.get("kind")}, not {expected_kind}')
        return cfg

    def _workspace_attachment(self, mission_id: str, rel: str) -> Dict[str, Any]:
        if not self.workspace_root_provider:
            raise ConnectorError('email attachments require a workspace root provider')
        clean = str(rel or '').replace('\\','/').lstrip('/')
        if not (clean.startswith('output/') or clean.startswith('shipping/') or clean.startswith('qa/')):
            raise ConnectorError('email attachments are restricted to output/, shipping/, or qa/')
        root = Path(self.workspace_root_provider(mission_id)).resolve()
        path = (root / clean).resolve()
        if root not in path.parents or not path.is_file():
            raise ConnectorError(f'attachment missing or escaped workspace: {clean}')
        size = path.stat().st_size
        if size > 10 * 1024 * 1024:
            raise ConnectorError(f'attachment exceeds 10 MiB: {clean}')
        return {'path': clean, 'size': size, 'sha256': sha256_file(path), 'name': path.name}

    def normalize_action(self, mission_id: str, raw: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(raw, dict):
            raise ConnectorError('external action must be an object')
        kind = str(raw.get('kind') or '').strip()
        cid = str(raw.get('connector_id') or '').strip()
        recipe_meta = raw.get('_recipe') if isinstance(raw.get('_recipe'), dict) else None
        if kind == 'webhook.post':
            cfg = self._connector(cid, 'webhook')
            payload = raw.get('payload')
            if not isinstance(payload, (dict, list)):
                raise ConnectorError('webhook.post payload must be JSON object/array')
            if len(canonical(payload).encode('utf-8')) > 256 * 1024:
                raise ConnectorError('webhook payload exceeds 256 KiB')
            action = {'kind': kind, 'connector_id': cid, 'destination': self._destination(cfg), 'payload': payload}
        elif kind == 'github.issue.create':
            cfg = self._connector(cid, 'github_issue')
            title = str(raw.get('title') or '').strip()[:256]
            body = str(raw.get('body') or '')[:50000]
            if not title:
                raise ConnectorError('github.issue.create requires title')
            action = {'kind': kind, 'connector_id': cid, 'destination': self._destination(cfg), 'repository': str(cfg.get('repository') or ''), 'title': title, 'body': body}
        elif kind == 'github.issue.comment':
            cfg = self._connector(cid, 'github_issue')
            try:
                issue_number = int(raw.get('issue_number'))
            except Exception as exc:
                raise ConnectorError('github.issue.comment requires issue_number') from exc
            if issue_number < 1:
                raise ConnectorError('github.issue.comment issue_number must be positive')
            body = str(raw.get('body') or '')[:50000]
            if not body.strip():
                raise ConnectorError('github.issue.comment requires body')
            action = {'kind': kind, 'connector_id': cid, 'destination': self._destination(cfg), 'repository': str(cfg.get('repository') or ''), 'issue_number': issue_number, 'body': body}
        elif kind == 'email.send':
            cfg = self._connector(cid, 'smtp_email')
            alias = str(raw.get('recipient_alias') or '').strip()
            aliases = cfg.get('recipient_aliases') or {}
            to_address = str(aliases.get(alias) or '').strip()
            if not alias or not to_address or '@' not in to_address:
                raise ConnectorError('email recipient alias is not allowlisted')
            subject = str(raw.get('subject') or '').strip()[:240]
            body = str(raw.get('body') or '')[:100000]
            if not subject or not body.strip():
                raise ConnectorError('email.send requires subject and body')
            attachments = [self._workspace_attachment(mission_id, p) for p in (raw.get('attachment_paths') or [])[:5]]
            action = {
                'kind': kind, 'connector_id': cid,
                'destination': f'email:{to_address}', 'recipient_alias': alias, 'to_address': to_address,
                'subject': subject, 'body': body, 'attachments': attachments,
            }
        else:
            raise ConnectorError(f'unsupported external action kind: {kind}')
        if recipe_meta:
            action['recipe'] = {
                'recipe_id': recipe_meta.get('recipe_id'),
                'recipe_hash': recipe_meta.get('recipe_hash'),
                'recipe_label': recipe_meta.get('recipe_label'),
                'artifact_binding': recipe_meta.get('artifact_binding'),
            }
        body = canonical(action)
        action['action_hash'] = sha256_text(body)
        action['action_id'] = sha256_text(f'{mission_id}:{body}')[:32]
        return action

    def plan(self, mission_id: str, raw_actions: Iterable[Dict[str, Any]], *, source: str = 'raw') -> Dict[str, Any]:
        rows = [self.normalize_action(mission_id, raw) for raw in list(raw_actions or [])[:8]]
        material = [{k: v for k, v in row.items() if k not in {'action_hash','action_id'}} | {'action_hash': row['action_hash'], 'action_id': row['action_id']} for row in rows]
        return {
            'version': 2, 'mission_id': mission_id, 'created_at': utcnow(), 'actions': rows,
            'plan_hash': sha256_text(canonical(material)), 'source': source,
            'policy': 'requires separate Commander external-action approval; destinations/scopes are host-owned',
        }

    def _execute_webhook(self, cfg: Dict[str, Any], action: Dict[str, Any]) -> Dict[str, Any]:
        url = str(cfg.get('url') or '').strip(); u = urlparse(url)
        if u.scheme not in {'https', 'http'} or not u.hostname: raise ConnectorError('invalid webhook URL')
        if u.scheme == 'http' and u.hostname not in {'127.0.0.1', 'localhost', '::1'}: raise ConnectorError('remote webhooks must use HTTPS')
        if action.get('destination') != self._destination(cfg): raise ConnectorError('configured webhook destination changed after plan creation; re-plan and re-approve')
        headers = {'Content-Type': 'application/json', 'User-Agent': 'ULTRON-Replica/0.10', 'Idempotency-Key': action['action_id']}
        env = str(cfg.get('auth_env') or '').strip()
        if env:
            token = os.environ.get(env, '').strip()
            if not token: raise ConnectorError(f'missing connector credential env: {env}')
            headers['Authorization'] = 'Bearer ' + token
        req = Request(url, data=canonical(action['payload']).encode('utf-8'), method='POST', headers=headers)
        opener = build_opener(_NoRedirect())
        try:
            with opener.open(req, timeout=self.timeout) as resp:
                body = resp.read(128 * 1024)
                return {'http_status': int(resp.status), 'response_sha256': hashlib.sha256(body).hexdigest(), 'response_preview': body.decode('utf-8','replace')[:2000]}
        except HTTPError as exc:
            body = exc.read(32 * 1024); raise ConnectorError(f'webhook HTTP {exc.code}: {body.decode("utf-8","replace")[:1000]}')
        except URLError as exc:
            raise ConnectorError(f'webhook network result is uncertain: {exc}', uncertain=True)

    def _github_request(self, cfg: Dict[str, Any], action: Dict[str, Any], path: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        repo = str(cfg.get('repository') or '').strip()
        if action.get('destination') != self._destination(cfg): raise ConnectorError('configured GitHub destination changed after plan creation; re-plan and re-approve')
        if '/' not in repo or repo != action.get('repository'): raise ConnectorError('GitHub repository is not allowlisted')
        env = str(cfg.get('token_env') or 'ULTRON_GITHUB_TOKEN'); token = os.environ.get(env, '').strip()
        if not token: raise ConnectorError(f'missing GitHub token env: {env}')
        api_base = str(cfg.get('api_base') or 'https://api.github.com').rstrip('/'); parsed = urlparse(api_base)
        remote_ok = parsed.scheme == 'https' and parsed.hostname == 'api.github.com'; local_ok = parsed.scheme == 'http' and parsed.hostname in {'127.0.0.1','localhost','::1'}
        if not (remote_ok or local_ok): raise ConnectorError('GitHub API base must be exactly api.github.com over HTTPS or a localhost test server')
        url = api_base + path
        headers = {'Content-Type':'application/json','Accept':'application/vnd.github+json','Authorization':'Bearer '+token,'User-Agent':'ULTRON-Replica/0.10','Idempotency-Key':action['action_id']}
        req = Request(url, data=canonical(payload).encode('utf-8'), method='POST', headers=headers); opener = build_opener(_NoRedirect())
        try:
            with opener.open(req, timeout=self.timeout) as resp:
                body = resp.read(128 * 1024); decoded = json.loads(body.decode('utf-8','replace') or '{}') if body else {}
                return {'http_status': int(resp.status), 'issue_number': decoded.get('number'), 'comment_id': decoded.get('id'), 'html_url': decoded.get('html_url'), 'response_sha256': hashlib.sha256(body).hexdigest()}
        except HTTPError as exc:
            body = exc.read(32 * 1024); raise ConnectorError(f'GitHub HTTP {exc.code}: {body.decode("utf-8","replace")[:1000]}')
        except URLError as exc:
            raise ConnectorError(f'GitHub network result is uncertain: {exc}', uncertain=True)

    def _execute_github_issue(self, cfg: Dict[str, Any], action: Dict[str, Any]) -> Dict[str, Any]:
        repo = str(cfg.get('repository') or '').strip()
        return self._github_request(cfg, action, f'/repos/{repo}/issues', {'title': action['title'], 'body': action.get('body','')})

    def _execute_github_comment(self, cfg: Dict[str, Any], action: Dict[str, Any]) -> Dict[str, Any]:
        repo = str(cfg.get('repository') or '').strip(); n = int(action['issue_number'])
        return self._github_request(cfg, action, f'/repos/{repo}/issues/{n}/comments', {'body': action.get('body','')})

    def _execute_email(self, cfg: Dict[str, Any], action: Dict[str, Any], mission_id: str) -> Dict[str, Any]:
        aliases = cfg.get('recipient_aliases') or {}; current_to = str(aliases.get(action.get('recipient_alias')) or '').strip()
        if f'email:{current_to}' != action.get('destination') or current_to != action.get('to_address'):
            raise ConnectorError('configured email recipient changed after plan creation; re-plan and re-approve')
        host = str(cfg.get('host') or '').strip(); port = int(cfg.get('port') or 587); security = str(cfg.get('security') or 'starttls').lower()
        if not host: raise ConnectorError('SMTP host is missing')
        remote = host not in {'127.0.0.1','localhost','::1'}
        if remote and security not in {'starttls','ssl'}: raise ConnectorError('remote SMTP requires starttls or ssl')
        from_addr = str(cfg.get('from_address') or '').strip();
        if not from_addr or '@' not in from_addr: raise ConnectorError('SMTP from_address is invalid')
        username = os.environ.get(str(cfg.get('username_env') or ''), '').strip() if cfg.get('username_env') else ''
        password = os.environ.get(str(cfg.get('password_env') or ''), '').strip() if cfg.get('password_env') else ''
        if remote and not password: raise ConnectorError('remote SMTP credential is missing')
        msg = EmailMessage(); msg['From'] = from_addr; msg['To'] = current_to; msg['Subject'] = action['subject']; msg['X-ULTRON-Action-ID'] = action['action_id']; msg.set_content(action['body'])
        root = Path(self.workspace_root_provider(mission_id)).resolve() if self.workspace_root_provider else None
        for att in action.get('attachments') or []:
            if root is None: raise ConnectorError('workspace unavailable for email attachment')
            path = (root / att['path']).resolve()
            if root not in path.parents or not path.is_file() or sha256_file(path) != att.get('sha256'):
                raise ConnectorError(f'email attachment changed after approval: {att.get("path")}')
            raw = path.read_bytes(); msg.add_attachment(raw, maintype='application', subtype='octet-stream', filename=att.get('name') or path.name)
        try:
            if security == 'ssl':
                client = smtplib.SMTP_SSL(host, port, timeout=self.timeout, context=ssl.create_default_context())
            else:
                client = smtplib.SMTP(host, port, timeout=self.timeout)
            with client:
                if security == 'starttls': client.starttls(context=ssl.create_default_context())
                if username or password: client.login(username or from_addr, password)
                refused = client.send_message(msg)
                if refused: raise ConnectorError('SMTP refused recipient(s): ' + ','.join(refused.keys()), uncertain=False)
        except ConnectorError:
            raise
        except (smtplib.SMTPException, OSError) as exc:
            raise ConnectorError(f'SMTP delivery result is uncertain: {exc}', uncertain=True)
        return {'smtp_host': host, 'smtp_port': port, 'to': current_to, 'subject_sha256': sha256_text(action['subject']), 'attachments': action.get('attachments') or []}

    def execute_action(self, mission_id: str, action: Dict[str, Any]) -> Dict[str, Any]:
        action_id = str(action.get('action_id') or '')
        if not action_id: raise ConnectorError('action_id missing')
        with self.lock:
            prior = self.ledger.setdefault('actions', {}).get(action_id)
            if prior:
                if prior.get('status') == 'SUCCEEDED': return dict(prior, replayed=False, duplicate_suppressed=True)
                if prior.get('status') in {'STARTED','UNCERTAIN'}: raise ConnectorError(f'action {action_id} is {prior.get("status")}; manual reconciliation required before retry')
            row = {'action_id': action_id, 'mission_id': mission_id, 'action_hash': action.get('action_hash'), 'kind': action.get('kind'), 'connector_id': action.get('connector_id'), 'destination': action.get('destination'), 'recipe': action.get('recipe'), 'status': 'STARTED', 'started_at': utcnow()}
            self.ledger['actions'][action_id] = row; self.ledger.setdefault('audit', []).append({'ts': utcnow(), 'event': 'action_started', 'action_id': action_id, 'mission_id': mission_id}); self._save_ledger()
        try:
            kind = action.get('kind')
            if kind == 'webhook.post': result = self._execute_webhook(self._connector(action.get('connector_id'), 'webhook'), action)
            elif kind == 'github.issue.create': result = self._execute_github_issue(self._connector(action.get('connector_id'), 'github_issue'), action)
            elif kind == 'github.issue.comment': result = self._execute_github_comment(self._connector(action.get('connector_id'), 'github_issue'), action)
            elif kind == 'email.send': result = self._execute_email(self._connector(action.get('connector_id'), 'smtp_email'), action, mission_id)
            else: raise ConnectorError(f'unsupported action kind: {kind}')
        except Exception as exc:
            uncertain = bool(getattr(exc, 'uncertain', True)); status = 'UNCERTAIN' if uncertain else 'FAILED'
            with self.lock:
                row = self.ledger['actions'][action_id]; row.update(status=status, error=str(exc)[:2000]); row['uncertain_at' if uncertain else 'failed_at'] = utcnow()
                if uncertain: row['uncertain_reason'] = 'dispatch may have reached the destination; automatic replay refused'
                self.ledger.setdefault('audit', []).append({'ts': utcnow(), 'event': 'action_uncertain' if uncertain else 'action_failed', 'action_id': action_id, 'error': str(exc)[:1000]}); self._save_ledger()
            return dict(row)
        with self.lock:
            row = self.ledger['actions'][action_id]; row.update(status='SUCCEEDED', completed_at=utcnow(), result=result); self.ledger.setdefault('audit', []).append({'ts': utcnow(), 'event': 'action_succeeded', 'action_id': action_id}); self._save_ledger(); return dict(row)

    def execute_plan(self, mission_id: str, plan: Dict[str, Any], *, cancel_check=None, receipt_sink=None) -> list[Dict[str, Any]]:
        results = []
        for action in plan.get('actions', []):
            # A previously admitted action may finish; never admit the next one
            # after a stop or a failed/uncertain result. Receipt persistence is a
            # required boundary, so callback errors must stop this batch too.
            if callable(cancel_check) and cancel_check():
                break
            result = self.execute_action(mission_id, action)
            results.append(result)
            if callable(receipt_sink):
                receipt_sink(result)
            if result.get('status') != 'SUCCEEDED':
                break
        return results

    def ledger_snapshot(self, mission_id: str | None = None) -> Dict[str, Any]:
        rows = [dict(x) for x in self.ledger.get('actions', {}).values() if not mission_id or x.get('mission_id') == mission_id]
        return {'actions': rows, 'audit': list(self.ledger.get('audit', [])[-100:])}
