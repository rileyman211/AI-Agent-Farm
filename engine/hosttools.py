from __future__ import annotations

import hashlib
import html
from io import BytesIO
import ipaddress
import os
import re
import shlex
import socket
import subprocess
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, Iterable
from urllib.parse import parse_qs, quote_plus, unquote, urljoin, urlparse
from urllib.request import Request, urlopen

from PIL import Image

from .power import PowerBroker, PowerError
from .state import utcnow


class HostToolError(PermissionError):
    pass


EXTERNAL_COMMAND_RE = re.compile(
    r'(?i)(?:\bcurl\b|\bwget\b|\binvoke-webrequest\b|\binvoke-restmethod\b|\bssh\b|\bscp\b|\bsftp\b|\bftp\b|\bnc\b|\bnetcat\b|\bgit\s+push\b|\bgh\s+(?:pr|repo|api|release|workflow)\b|https?://)'
)
SECRET_PATH_RE = re.compile(r'(?i)(?:^|[\\/])(?:\.ssh|\.aws|\.azure|\.gnupg|\.git|credentials?)(?:[\\/]|$)|(?:^|[\\/])\.env(?:\.|$)')
CATASTROPHIC_RE = re.compile(r'(?i)(?:\brm\s+-rf\s+[/~]|\bdel\s+/[fsq].*[a-z]:\\|\bformat\s+[a-z]:|\bdiskpart\b|\bmkfs\b|\bshutdown\b|\breboot\b)')

class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.links = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        tag = str(tag).lower()
        if tag in {'script', 'style', 'noscript', 'svg'}:
            self._skip += 1
        if tag == 'a' and not self._skip:
            href = dict(attrs).get('href')
            if href:
                self.links.append(str(href))

    def handle_endtag(self, tag):
        if str(tag).lower() in {'script', 'style', 'noscript', 'svg'} and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            text = ' '.join(str(data).split())
            if text:
                self.parts.append(text)



class _MediaExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.images = []

    def handle_starttag(self, tag, attrs):
        if str(tag).lower() != 'img':
            return
        data = {str(k).lower(): str(v or '') for k, v in attrs}
        candidates = [
            data.get('src'), data.get('data-src'), data.get('data-lazy-src'),
            data.get('data-original'),
        ]
        srcset = data.get('srcset') or data.get('data-srcset') or ''
        if srcset:
            for item in srcset.split(','):
                part = item.strip().split(' ', 1)[0].strip()
                if part:
                    candidates.append(part)
        src = next((x for x in candidates if str(x or '').strip()), '')
        if src:
            self.images.append({
                'src': src,
                'alt': data.get('alt', '')[:300],
                'title': data.get('title', '')[:300],
            })


def _public_http_url(raw: str) -> str:
    raw = str(raw or '').strip()
    parsed = urlparse(raw)
    if parsed.scheme not in {'http', 'https'} or not parsed.hostname:
        raise HostToolError('web tool requires an http/https public URL')
    host = parsed.hostname.strip().lower()
    if host in {'localhost'} or host.endswith('.local'):
        raise HostToolError('private/local hosts are blocked')
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == 'https' else 80), type=socket.SOCK_STREAM)
    except OSError as exc:
        raise HostToolError(f'web host could not be resolved: {exc}') from exc
    for info in infos:
        addr = info[4][0]
        try:
            ip = ipaddress.ip_address(addr.split('%', 1)[0])
        except ValueError:
            continue
        if not ip.is_global:
            raise HostToolError('private, loopback, link-local, multicast, and reserved addresses are blocked')
    return raw


def _clean_ddg_url(raw: str) -> str:
    raw = html.unescape(str(raw or ''))
    if raw.startswith('//'):
        raw = 'https:' + raw
    parsed = urlparse(raw)
    if parsed.netloc.endswith('duckduckgo.com') and parsed.path.startswith('/l/'):
        target = (parse_qs(parsed.query).get('uddg') or [''])[0]
        if target:
            return unquote(target)
    return raw



class HostToolBroker:
    """Executes model-requested host tools only after a host-owned power decision.

    This is not a general sandbox. FULL_POWER is explicitly powerful. The broker still keeps
    non-negotiable hardlines around outbound/exfiltration-shaped commands and common credential stores.
    """

    def __init__(self, project_root: Path, runs_root: Path, power: PowerBroker):
        self.project_root = Path(project_root).resolve()
        self.runs_root = Path(runs_root).resolve()
        self.power = power
        self.max_read = 20000
        self.max_output = 20000
        self.max_web_bytes = max(50_000, min(int(os.environ.get('ULTRON_WEB_MAX_BYTES', '750000') or 750000), 2_000_000))
        self.timeout = max(3, min(int(os.environ.get('ULTRON_HOST_TOOL_TIMEOUT', '20') or 20), 120))
        self.web_timeout = max(3, min(int(os.environ.get('ULTRON_WEB_TIMEOUT', '12') or 12), 30))
        self.web_enabled = str(os.environ.get('ULTRON_LOCAL_WEB_RESEARCH', '')).strip().lower() in {'1','true','yes','on'}

    def _workspace_root(self, mission_id: str) -> Path:
        return (self.runs_root / mission_id / 'workspace').resolve()

    @staticmethod
    def _inside(path: Path, root: Path) -> bool:
        return path == root or root in path.parents

    def _resolve(self, raw: str, mission_id: str) -> Path:
        raw = str(raw or '').strip()
        ws = self._workspace_root(mission_id)
        if raw.startswith('workspace:'):
            return (ws / raw.split(':', 1)[1].lstrip('/\\')).resolve()
        p = Path(raw).expanduser()
        if not p.is_absolute():
            p = ws / p
        return p.resolve()

    def _guard_path(self, path: Path, mission_id: str, tier: str, *, write=False):
        ws = self._workspace_root(mission_id)
        if SECRET_PATH_RE.search(str(path)):
            raise HostToolError('credential/secret path is on the host hardline')
        if tier == 'NORMAL':
            raise HostToolError('NORMAL tier does not grant host filesystem tools')
        if tier == 'ELEVATED':
            if write and not self._inside(path, ws):
                raise HostToolError('ELEVATED writes are confined to the mission workspace')
            if not write and not (self._inside(path, ws) or self._inside(path, self.project_root)):
                raise HostToolError('ELEVATED reads are confined to ULTRON project + mission workspace')
        # FULL_POWER may reach any local non-hardline path.

    def _safe_env(self):
        keep = ('PATH', 'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'TEMP', 'TMP', 'HOME', 'USERPROFILE', 'LANG')
        return {k: v for k, v in os.environ.items() if k.upper() in keep}

    def execute(self, agent_id: str, mission_id: str, action: Dict[str, Any]) -> Dict[str, Any]:
        grant = self.power.effective(agent_id, mission_id)
        tier = grant.get('tier', 'NORMAL')
        tool = str(action.get('tool') or '').strip().lower()
        base = {'ts': utcnow(), 'agent_id': agent_id, 'mission_id': mission_id, 'tier': tier, 'tool': tool, 'grant_id': grant.get('id')}

        # Public read-only research is a separate hard-bounded capability. It is allowed at
        # NORMAL power only when the operator explicitly launched local web research mode.
        if tool in {'web.search', 'web.fetch', 'web.media', 'web.fetch_image'}:
            if not self.web_enabled:
                raise HostToolError('local public-web research is disabled')
            headers = {
                'User-Agent': 'Mozilla/5.0 (compatible; ULTRON-LocalResearch/0.50; +http://127.0.0.1)',
                'Accept': ('image/avif,image/webp,image/png,image/jpeg,image/*;q=0.8,*/*;q=0.2' if tool == 'web.fetch_image' else 'text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.2'),
            }
            if tool == 'web.search':
                query = str(action.get('query') or '').strip()[:500]
                if not query:
                    raise HostToolError('web.search requires query')
                limit = max(1, min(int(action.get('limit') or 8), 12))

                # Public-search HTML endpoints occasionally return a challenge/empty page.
                # Try a bounded fallback rather than treating an empty parser result as evidence.
                backends = [
                    ('duckduckgo-html', 'https://html.duckduckgo.com/html/?q=' + quote_plus(query)),
                    ('bing-html', 'https://www.bing.com/search?q=' + quote_plus(query)),
                ]
                backend_errors = []
                for backend, url in backends:
                    try:
                        req = Request(url, method='GET', headers=headers)
                        with urlopen(req, timeout=self.web_timeout) as resp:
                            data = resp.read(self.max_web_bytes + 1)
                        if len(data) > self.max_web_bytes:
                            data = data[:self.max_web_bytes]
                        page = data.decode('utf-8', 'replace')
                        rows = []
                        if backend == 'duckduckgo-html':
                            matches = re.finditer(
                                r'<a[^>]+class="[^"]*result__a[^"]*"[^>]+href="([^"]+)"[^>]*>(.*?)</a>',
                                page, re.I | re.S,
                            )
                        else:
                            matches = re.finditer(
                                r'<li[^>]+class="[^"]*b_algo[^"]*"[^>]*>.*?<h2[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>',
                                page, re.I | re.S,
                            )
                        for m in matches:
                            href = _clean_ddg_url(m.group(1)) if backend == 'duckduckgo-html' else html.unescape(m.group(1))
                            title = re.sub(r'<[^>]+>', ' ', m.group(2))
                            title = html.unescape(' '.join(title.split()))[:300]
                            try:
                                href = _public_http_url(href)
                            except Exception:
                                continue
                            if not any(x.get('url') == href for x in rows):
                                rows.append({'title': title, 'url': href})
                            if len(rows) >= limit:
                                break
                        if rows:
                            return {**base, 'ok': True, 'query': query, 'results': rows, 'source': backend}
                        backend_errors.append(f'{backend}: no public results parsed')
                    except Exception as exc:
                        backend_errors.append(f'{backend}: {str(exc)[:240]}')
                raise HostToolError('web.search produced no usable public results; ' + ' | '.join(backend_errors))

            url = _public_http_url(action.get('url'))
            req = Request(url, method='GET', headers=headers)
            image_cap = max(self.max_web_bytes, min(int(os.environ.get('ULTRON_WEB_IMAGE_MAX_BYTES', '6000000') or 6000000), 10_000_000))
            cap = image_cap if tool == 'web.fetch_image' else self.max_web_bytes
            with urlopen(req, timeout=self.web_timeout) as resp:
                final_url = _public_http_url(resp.geturl())
                ctype = str(resp.headers.get('Content-Type') or '').lower()
                data = resp.read(cap + 1)
            truncated = len(data) > cap
            data = data[:cap]

            if tool == 'web.fetch_image':
                if truncated:
                    raise HostToolError('web.fetch_image exceeded bounded image size limit')
                if ctype and not ctype.startswith('image/'):
                    raise HostToolError(f'web.fetch_image refuses non-image content type: {ctype[:120]}')
                try:
                    probe = Image.open(BytesIO(data))
                    fmt = str(probe.format or '').upper()
                    width, height = probe.size
                    probe.verify()
                except Exception as exc:
                    raise HostToolError(f'web.fetch_image could not verify image bytes: {exc}') from exc
                if fmt not in {'JPEG', 'PNG', 'WEBP'}:
                    raise HostToolError(f'web.fetch_image unsupported image format: {fmt or "unknown"}')
                if width < 120 or height < 120:
                    raise HostToolError('web.fetch_image refuses tiny image assets')
                requested_name = re.sub(r'[^A-Za-z0-9._-]+', '_', str(action.get('name') or '')).strip('._')
                ext = {'JPEG': '.jpg', 'PNG': '.png', 'WEBP': '.webp'}[fmt]
                if requested_name:
                    if not requested_name.lower().endswith(ext):
                        requested_name += ext
                else:
                    requested_name = hashlib.sha256(data).hexdigest()[:16] + ext
                media_dir = self._workspace_root(mission_id) / 'media'
                media_dir.mkdir(parents=True, exist_ok=True)
                dest = (media_dir / requested_name).resolve()
                if not self._inside(dest, self._workspace_root(mission_id)):
                    raise HostToolError('web.fetch_image destination escaped mission workspace')
                dest.write_bytes(data)
                return {
                    **base, 'ok': True, 'url': final_url, 'content_type': ctype,
                    'path': f'workspace:media/{dest.name}', 'size': len(data),
                    'width': width, 'height': height, 'format': fmt,
                    'sha256': hashlib.sha256(data).hexdigest(),
                }

            if not any(x in ctype for x in ('text/', 'html', 'json', 'xml')) and ctype:
                raise HostToolError(f'{tool} refuses non-text content type: {ctype[:120]}')
            raw = data.decode('utf-8', 'replace')

            if tool == 'web.media':
                if not ('html' in ctype or '<html' in raw[:1000].lower()):
                    raise HostToolError('web.media requires an HTML page')
                parser = _MediaExtractor()
                parser.feed(raw)
                limit = max(1, min(int(action.get('limit') or 12), 30))
                rows = []
                for item in parser.images:
                    try:
                        asset_url = _public_http_url(urljoin(final_url, item.get('src') or ''))
                    except Exception:
                        continue
                    if any(x.get('url') == asset_url for x in rows):
                        continue
                    rows.append({
                        'url': asset_url,
                        'alt': item.get('alt') or '',
                        'title': item.get('title') or '',
                    })
                    if len(rows) >= limit:
                        break
                return {
                    **base, 'ok': True, 'url': final_url, 'content_type': ctype,
                    'images': rows, 'image_count': len(rows),
                    'sha256': hashlib.sha256(data).hexdigest(),
                }

            if 'html' in ctype or '<html' in raw[:1000].lower():
                parser = _TextExtractor()
                parser.feed(raw)
                text = '\n'.join(parser.parts)
            else:
                text = raw
            text = text[:self.max_read]
            return {**base, 'ok': True, 'url': final_url, 'content_type': ctype, 'content': text, 'truncated': truncated, 'sha256': hashlib.sha256(data).hexdigest()}

        if tier == 'NORMAL':
            raise HostToolError(f'{agent_id} has NORMAL power; host tool {tool!r} denied')

        if tool in {'fs.read', 'fs.list', 'fs.write'}:
            path = self._resolve(action.get('path', ''), mission_id)
            self._guard_path(path, mission_id, tier, write=(tool == 'fs.write'))
            if tool == 'fs.read':
                if not path.is_file():
                    raise HostToolError('fs.read target is not a file')
                data = path.read_bytes()
                if b'\x00' in data[:4096]:
                    raise HostToolError('binary host file read is not exposed to the model')
                text = data.decode('utf-8', 'replace')[:self.max_read]
                return {**base, 'ok': True, 'path': str(path), 'size': len(data), 'content': text, 'sha256': hashlib.sha256(data).hexdigest()}
            if tool == 'fs.list':
                if not path.is_dir():
                    raise HostToolError('fs.list target is not a directory')
                rows = []
                for p in sorted(path.iterdir(), key=lambda x: x.name.lower())[:250]:
                    rows.append({'name': p.name, 'type': 'dir' if p.is_dir() else 'file', 'size': p.stat().st_size if p.is_file() else 0})
                return {**base, 'ok': True, 'path': str(path), 'entries': rows}
            content = str(action.get('content') or '')
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding='utf-8')
            data = path.read_bytes()
            return {**base, 'ok': True, 'path': str(path), 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}

        if tool == 'shell.exec':
            command = str(action.get('command') or '').strip()
            if not command:
                raise HostToolError('shell.exec requires a command')
            if EXTERNAL_COMMAND_RE.search(command):
                raise HostToolError('outbound/network/publish-shaped shell command is hard-gated; separate external-action approval is required')
            if CATASTROPHIC_RE.search(command):
                raise HostToolError('catastrophic host command is on the hardline')
            cwd = self._resolve(action.get('cwd') or 'workspace:', mission_id)
            self._guard_path(cwd, mission_id, tier, write=False)
            if tier == 'ELEVATED' and not self._inside(cwd, self._workspace_root(mission_id)):
                raise HostToolError('ELEVATED shell cwd must stay inside the mission workspace')
            if not cwd.is_dir():
                raise HostToolError('shell cwd is not a directory')
            proc = subprocess.run(command, cwd=str(cwd), shell=True, capture_output=True, text=True, timeout=self.timeout, env=self._safe_env())
            stdout = (proc.stdout or '')[:self.max_output]
            stderr = (proc.stderr or '')[:self.max_output]
            return {**base, 'ok': proc.returncode == 0, 'command': command, 'cwd': str(cwd), 'exit_code': proc.returncode, 'stdout': stdout, 'stderr': stderr}

        raise HostToolError(f'unknown host tool: {tool}')

    def execute_many(self, agent_id: str, mission_id: str, actions: Iterable[Dict[str, Any]]) -> list[Dict[str, Any]]:
        results = []
        for raw in list(actions or [])[:8]:
            if not isinstance(raw, dict):
                continue
            try:
                results.append(self.execute(agent_id, mission_id, raw))
            except Exception as exc:
                results.append({'ts': utcnow(), 'agent_id': agent_id, 'mission_id': mission_id, 'tier': self.power.effective(agent_id, mission_id).get('tier', 'NORMAL'), 'tool': str(raw.get('tool') or ''), 'ok': False, 'error': str(exc)[:1200]})
        return results