from __future__ import annotations

import base64
import hashlib
import html
import ipaddress
import json
import os
import re
import shlex
import socket
import subprocess
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, Iterable
from urllib.parse import parse_qs, quote_plus, unquote, urlparse
from urllib.request import Request, urlopen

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


def _clean_bing_url(raw: str) -> str:
    """Unwrap Bing /ck redirect URLs when the real target is embedded in u=a1<base64url>."""
    raw = html.unescape(str(raw or ''))
    if raw.startswith('//'):
        raw = 'https:' + raw
    parsed = urlparse(raw)
    host = (parsed.hostname or '').lower()
    if host.endswith('bing.com') and parsed.path.startswith('/ck/'):
        token = (parse_qs(parsed.query).get('u') or [''])[0]
        if token.startswith('a1') and len(token) > 2:
            try:
                encoded = token[2:]
                encoded += '=' * ((4 - len(encoded) % 4) % 4)
                target = base64.urlsafe_b64decode(encoded.encode('ascii')).decode('utf-8', 'strict').strip()
                parsed_target = urlparse(target)
                if parsed_target.scheme in {'http', 'https'} and parsed_target.hostname:
                    return target
            except Exception:
                pass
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

    @staticmethod
    def _plain_text(value: Any, limit: int = 1000) -> str:
        raw = html.unescape(str(value or ''))
        raw = re.sub(r'<[^>]+>', ' ', raw)
        return ' '.join(raw.split())[:limit]

    def _jobfeed_search(self, query: str, limit: int) -> list[Dict[str, Any]]:
        """Read a fixed allowlist of public job feeds and normalize current listings."""
        query = ' '.join(str(query or '').split()).strip().lower()
        tokens = [x for x in re.findall(r'[a-z0-9+#.-]{3,}', query) if x not in {'remote','current','public','zero-upfront','free-to-apply','hiring','buyer','demand'}]
        sector_terms = ('biotech','biotechnology','pharma','pharmaceutical','biopharma','life science','lifescience','cro','cdmo','medtech','specialty pharmacy','market access','health system','health systems','clinical ai')
        task_terms = ('research','analyst','analytics','intelligence','market','insights','data','operations','content','commercial','strategy','workflow','automation','ai','sales')
        strong_task_terms = ('research','analyst','analytics','intelligence','market','insights','data','operations','content','commercial','strategy','workflow','automation','ai')
        headers = {
            'User-Agent': 'Mozilla/5.0 (compatible; ULTRON-LocalResearch/0.50; +http://127.0.0.1)',
            'Accept': 'application/json,text/plain;q=0.9,*/*;q=0.2',
        }
        feeds = [
            ('jobicy', 'https://jobicy.com/api/v2/remote-jobs?count=50'),
            ('himalayas', 'https://himalayas.app/jobs/api'),
        ]
        normalized = []
        for provider, raw_url in feeds:
            try:
                url = _public_http_url(raw_url)
                req = Request(url, method='GET', headers=headers)
                with urlopen(req, timeout=self.web_timeout) as resp:
                    data = resp.read(self.max_web_bytes + 1)
                if len(data) > self.max_web_bytes:
                    data = data[:self.max_web_bytes]
                payload = json.loads(data.decode('utf-8', 'replace'))
            except Exception:
                continue
            rows = payload.get('jobs') if isinstance(payload, dict) else []
            if not isinstance(rows, list):
                continue
            for row in rows[:250]:
                if not isinstance(row, dict):
                    continue
                if provider == 'jobicy':
                    title = self._plain_text(row.get('jobTitle'), 240)
                    company = self._plain_text(row.get('companyName'), 180)
                    url = str(row.get('url') or '').strip()
                    published = str(row.get('pubDate') or '')[:80]
                    job_type = ', '.join(str(x) for x in (row.get('jobType') or [])) if isinstance(row.get('jobType'), list) else str(row.get('jobType') or '')
                    location = self._plain_text(row.get('jobGeo'), 180)
                    categories = ' '.join(str(x) for x in (row.get('jobIndustry') or [])) if isinstance(row.get('jobIndustry'), list) else str(row.get('jobIndustry') or '')
                    excerpt = self._plain_text(row.get('jobExcerpt') or row.get('jobDescription'), 700)
                else:
                    title = self._plain_text(row.get('title'), 240)
                    company = self._plain_text(row.get('companyName'), 180)
                    url = str(row.get('applicationLink') or row.get('guid') or '').strip()
                    published = str(row.get('pubDate') or '')[:80]
                    job_type = self._plain_text(row.get('employmentType'), 120)
                    loc = row.get('locationRestrictions') or []
                    location = ', '.join(str(x) for x in loc[:8]) if isinstance(loc, list) else self._plain_text(loc, 180)
                    cats = (row.get('categories') or []) + (row.get('parentCategories') or []) if isinstance(row.get('categories'), list) else []
                    categories = ' '.join(str(x).replace('-', ' ') for x in cats)
                    excerpt = self._plain_text(row.get('excerpt') or row.get('description'), 700)
                if not title or not company or not url.startswith(('http://','https://')):
                    continue
                identity_hay = f'{company} {title} {categories}'.lower()
                title_hay = str(title).lower()
                hay = f'{identity_hay} {excerpt}'.lower()
                def hits(terms, text):
                    return sum(1 for term in terms if re.search(r'(?<![a-z0-9])' + re.escape(term) + r'(?![a-z0-9])', text, re.I))
                identity_sector_score = hits(sector_terms, identity_hay)
                sector_score = hits(sector_terms, hay)
                task_score = hits(task_terms, hay)
                title_task_score = hits(strong_task_terms, title_hay)
                token_score = hits(tokens, hay)
                contract_score = 2 if any(term in str(job_type).lower() for term in ('contract','freelance','part-time','part time')) else 0
                score = identity_sector_score * 8 + sector_score * 3 + title_task_score * 5 + task_score + token_score + contract_score
                # Life-science first-cash mode should not admit generic remote jobs merely
                # because a long description mentions the sector or a task word. Require a
                # strong sector identity and a title that maps to work this farm can prepare.
                if any(term in query for term in ('biotech','pharma','life science','lifescience','cro','specialty pharmacy','market access')):
                    if (identity_sector_score < 1 and sector_score < 2) or title_task_score < 1:
                        continue
                elif score < 2:
                    continue
                normalized.append({
                    'provider': provider,
                    'company': company,
                    'title': title,
                    'url': url,
                    'published_at': published,
                    'job_type': job_type[:160],
                    'location': location[:220],
                    'excerpt': excerpt,
                    'score': score,
                })
        # De-duplicate by application URL, then rank relevance before recency string.
        best = {}
        for row in normalized:
            old = best.get(row['url'])
            if old is None or int(row.get('score') or 0) > int(old.get('score') or 0):
                best[row['url']] = row
        rows = sorted(best.values(), key=lambda x: (int(x.get('score') or 0), str(x.get('published_at') or '')), reverse=True)
        return rows[:limit]

    @staticmethod
    def _ats_remote_location_eligible(query: str, location: str, workplace: str = '') -> bool:
        """Never label an office-only posting remote merely because the search asked for remote.

        Location 'Remote' without jurisdiction remains discovery-only; downstream verifier
        must separately establish US eligibility and employer-owned live application path.
        """
        if 'remote' not in str(query or '').lower():
            return True
        loc = ' '.join(str(location or '').lower().split())
        work = ' '.join(str(workplace or '').lower().split())
        if not ('remote' in loc or 'distributed' in loc or 'remote' in work):
            return False
        foreign = (
            'india','singapore','united kingdom','germany','france','australia',
            'canada','spain','turkey','italy','netherlands','poland','portugal',
            'ireland','mexico','brazil','argentina','philippines','south africa',
            'pakistan','romania','sweden','switzerland','japan',
        )
        if any(re.search(r'(?<![a-z])' + re.escape(word) + r'(?![a-z])', loc) for word in foreign):
            return False
        return True

    def _ats_search(self, query: str, limit: int) -> Dict[str, Any]:
        """Query a small operator-controlled registry of direct public ATS boards."""
        query = ' '.join(str(query or '').split()).strip().lower()
        registry_path = self.project_root / 'config' / 'life_science_ats_sources.json'
        if not registry_path.is_file():
            return {'jobs': [], 'boards_scanned': 0, 'board_errors': ['registry missing']}
        try:
            registry = json.loads(registry_path.read_text(encoding='utf-8-sig'))
        except Exception as exc:
            return {'jobs': [], 'boards_scanned': 0, 'board_errors': [f'registry invalid: {exc}']}
        sources = registry.get('sources') or []
        if not isinstance(sources, list):
            sources = []
        tokens = [
            x for x in re.findall(r'[a-z0-9+#.-]{3,}', query)
            if x not in {
                'life-science','life','science','current','free-to-apply','direct-employer',
                'employer','roles','role','pages','page','find','opened','application','apply',
                'biotech','pharma','cro','cdmo','payer','pbm','healthcare'
            }
        ]
        role_terms = (
            'analyst','analytics','research','data','operations','commercial','market access',
            'market','intelligence','insights','strategy','project','program','coordinator',
            'associate','quality','regulatory','business','automation','ai','engineer',
            'communications','marketing','sales operations','customer operations','workforce'
        )
        remote_terms = ('remote','united states - remote','remote - united states','remote, united states')
        early_terms = ('analyst','associate','coordinator','specialist','assistant','engineer')
        senior_terms = ('vice president','vp,','svp','chief ','director','senior manager','executive director')
        credential_heavy_terms = ('scientist','physician','medical director','medical science liaison','regulatory affairs','regulatory operations','clinical operations','pharmacovigilance')
        headers = {
            'User-Agent': 'Mozilla/5.0 (compatible; ULTRON-ATSResearch/0.50; +http://127.0.0.1)',
            'Accept': 'application/json,text/plain;q=0.9,*/*;q=0.2',
        }
        rows = []
        errors = []
        scanned = 0
        for source in sources[:24]:
            if not isinstance(source, dict):
                continue
            provider = str(source.get('provider') or '').strip().lower()
            slug = str(source.get('slug') or '').strip()
            company = self._plain_text(source.get('company'), 180)
            sector = self._plain_text(source.get('sector'), 120)
            if not provider or not slug or not company:
                continue
            try:
                if provider == 'greenhouse':
                    raw_url = f'https://boards-api.greenhouse.io/v1/boards/{quote_plus(slug)}/jobs'
                elif provider == 'lever':
                    raw_url = f'https://api.lever.co/v0/postings/{quote_plus(slug)}?mode=json'
                else:
                    continue
                url = _public_http_url(raw_url)
                req = Request(url, method='GET', headers=headers)
                with urlopen(req, timeout=self.web_timeout) as resp:
                    data = resp.read(self.max_web_bytes + 1)
                if len(data) > self.max_web_bytes:
                    data = data[:self.max_web_bytes]
                payload = json.loads(data.decode('utf-8', 'replace'))
                scanned += 1
            except Exception as exc:
                errors.append(f'{company} ({provider}): {str(exc)[:180]}')
                continue

            if provider == 'greenhouse':
                jobs = payload.get('jobs') if isinstance(payload, dict) else []
                if not isinstance(jobs, list):
                    jobs = []
                for job in jobs[:300]:
                    if not isinstance(job, dict):
                        continue
                    title = self._plain_text(job.get('title'), 240)
                    loc_value = (job.get('location') or {}).get('name') if isinstance(job.get('location'), dict) else job.get('location')
                    location = self._plain_text(loc_value, 200)
                    job_url = str(job.get('absolute_url') or '').strip()
                    updated = str(job.get('updated_at') or '')[:100]
                    excerpt = self._plain_text(job.get('content'), 900) if job.get('content') else ''
                    if not title or not job_url.startswith(('http://','https://')):
                        continue
                    if not self._ats_remote_location_eligible(query, location):
                        continue
                    hay = f'{title} {location} {excerpt}'.lower()
                    role_score = sum(1 for term in role_terms if term in hay)
                    token_score = sum(1 for term in tokens if term in hay)
                    remote_score = 3 if any(term in hay for term in remote_terms) else 0
                    early_score = 10 if any(term in title.lower() for term in early_terms) else 0
                    senior_penalty = 18 if any(term in title.lower() for term in senior_terms) else 0
                    credential_penalty = 10 if any(term in title.lower() for term in credential_heavy_terms) else 0
                    loc_lower = location.lower().strip()
                    foreign_location = any(term in loc_lower for term in ('india','singapore','united kingdom','germany','france','australia','canada','spain','turkey','italy','netherlands','poland','portugal','ireland','mexico','brazil','argentina'))
                    remote_non_us = (
                        'remote' in query and 'remote' in loc_lower
                        and 'united states' not in loc_lower
                        and loc_lower not in {'remote', 'remote (u.s.)', 'remote (us)', 'remote - us', 'remote, us'}
                    )
                    if 'remote' in query and (foreign_location or remote_non_us) and 'united states' not in loc_lower:
                        continue
                    score = role_score * 5 + token_score + remote_score + early_score - senior_penalty - credential_penalty
                    if role_score < 1:
                        continue
                    rows.append({
                        'provider': 'greenhouse', 'company': company, 'sector': sector,
                        'title': title, 'url': job_url, 'application_url': job_url,
                        'published_at': updated, 'job_type': '', 'location': location,
                        'excerpt': excerpt, 'score': score, 'direct_ats': True,
                    })
            elif provider == 'lever':
                jobs = payload if isinstance(payload, list) else []
                for job in jobs[:300]:
                    if not isinstance(job, dict):
                        continue
                    title = self._plain_text(job.get('text'), 240)
                    cats = job.get('categories') or {}
                    if not isinstance(cats, dict):
                        cats = {}
                    location = self._plain_text(cats.get('location'), 200)
                    commitment = self._plain_text(cats.get('commitment'), 120)
                    workplace = self._plain_text(job.get('workplaceType'), 120)
                    job_url = str(job.get('hostedUrl') or '').strip()
                    apply_url = str(job.get('applyUrl') or job_url).strip()
                    created = str(job.get('createdAt') or '')[:100]
                    excerpt = self._plain_text(job.get('descriptionPlain') or job.get('description'), 900)
                    if not title or not job_url.startswith(('http://','https://')):
                        continue
                    if not self._ats_remote_location_eligible(query, location, workplace):
                        continue
                    hay = f'{title} {location} {commitment} {workplace} {excerpt}'.lower()
                    role_score = sum(1 for term in role_terms if term in hay)
                    token_score = sum(1 for term in tokens if term in hay)
                    remote_score = 3 if 'remote' in hay else 0
                    early_score = 10 if any(term in title.lower() for term in early_terms) else 0
                    senior_penalty = 18 if any(term in title.lower() for term in senior_terms) else 0
                    credential_penalty = 10 if any(term in title.lower() for term in credential_heavy_terms) else 0
                    loc_lower = location.lower().strip()
                    foreign_location = any(term in loc_lower for term in ('india','singapore','united kingdom','germany','france','australia','canada','spain','turkey','italy','netherlands','poland','portugal','ireland','mexico','brazil','argentina'))
                    remote_non_us = (
                        'remote' in query and 'remote' in loc_lower
                        and 'united states' not in loc_lower
                        and loc_lower not in {'remote', 'remote (u.s.)', 'remote (us)', 'remote - us', 'remote, us'}
                    )
                    if 'remote' in query and (foreign_location or remote_non_us) and 'united states' not in loc_lower:
                        continue
                    score = role_score * 5 + token_score + remote_score + early_score - senior_penalty - credential_penalty
                    if role_score < 1:
                        continue
                    rows.append({
                        'provider': 'lever', 'company': company, 'sector': sector,
                        'title': title, 'url': job_url,
                        'application_url': apply_url if apply_url.startswith(('http://','https://')) else job_url,
                        'published_at': created, 'job_type': commitment or workplace,
                        'location': location, 'excerpt': excerpt, 'score': score, 'direct_ats': True,
                    })
        best = {}
        for row in rows:
            key = row.get('application_url') or row.get('url')
            old = best.get(key)
            if old is None or int(row.get('score') or 0) > int(old.get('score') or 0):
                best[key] = row
        ranked = sorted(
            best.values(),
            key=lambda x: (int(x.get('score') or 0), str(x.get('published_at') or '')),
            reverse=True,
        )
        return {
            'jobs': ranked[:max(1, min(int(limit or 12), 20))],
            'boards_scanned': scanned,
            'board_errors': errors[:12],
        }

    def execute(self, agent_id: str, mission_id: str, action: Dict[str, Any]) -> Dict[str, Any]:
        grant = self.power.effective(agent_id, mission_id)
        tier = grant.get('tier', 'NORMAL')
        tool = str(action.get('tool') or '').strip().lower()
        base = {'ts': utcnow(), 'agent_id': agent_id, 'mission_id': mission_id, 'tier': tier, 'tool': tool, 'grant_id': grant.get('id')}

        # Public read-only research is a separate hard-bounded capability. It is allowed at
        # NORMAL power only when the operator explicitly launched local web research mode.
        if tool in {'web.search', 'web.fetch', 'jobfeed.search', 'ats.search'}:
            if not self.web_enabled:
                raise HostToolError('local public-web research is disabled')
            headers = {
                'User-Agent': 'Mozilla/5.0 (compatible; ULTRON-LocalResearch/0.50; +http://127.0.0.1)',
                'Accept': 'text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.2',
            }
            if tool == 'jobfeed.search':
                query = str(action.get('query') or '').strip()[:500]
                if not query:
                    raise HostToolError('jobfeed.search requires query')
                limit = max(1, min(int(action.get('limit') or 12), 20))
                jobs = self._jobfeed_search(query, limit)
                return {**base, 'ok': True, 'query': query, 'jobs': jobs, 'source': 'jobicy+himalayas'}

            if tool == 'ats.search':
                query = str(action.get('query') or '').strip()[:500]
                if not query:
                    raise HostToolError('ats.search requires query')
                limit = max(1, min(int(action.get('limit') or 12), 20))
                result = self._ats_search(query, limit)
                return {
                    **base, 'ok': True, 'query': query,
                    'jobs': result.get('jobs') or [],
                    'source': 'direct-ats-registry',
                    'boards_scanned': int(result.get('boards_scanned') or 0),
                    'board_errors': result.get('board_errors') or [],
                }

            if tool == 'web.search':
                query = str(action.get('query') or '').strip()[:500]
                if not query:
                    raise HostToolError('web.search requires query')
                limit = max(1, min(int(action.get('limit') or 8), 12))
                # Search engines sometimes ignore site: operators. Treat explicit site:
                # constraints as a host-side allowlist so noisy unrelated results never
                # become model evidence.
                site_hosts = {
                    x.lower().strip('.')
                    for x in re.findall(r'(?i)(?:^|\s)site:([a-z0-9.-]+)', query)
                    if x.strip('.')
                }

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
                            href = _clean_ddg_url(m.group(1)) if backend == 'duckduckgo-html' else _clean_bing_url(m.group(1))
                            title = re.sub(r'<[^>]+>', ' ', m.group(2))
                            title = html.unescape(' '.join(title.split()))[:300]
                            try:
                                href = _public_http_url(href)
                            except Exception:
                                continue
                            if site_hosts:
                                try:
                                    result_host = (urlparse(href).hostname or '').lower().strip('.')
                                except Exception:
                                    result_host = ''
                                if not any(
                                    result_host == allowed or result_host.endswith('.' + allowed)
                                    for allowed in site_hosts
                                ):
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
            with urlopen(req, timeout=self.web_timeout) as resp:
                final_url = _public_http_url(resp.geturl())
                ctype = str(resp.headers.get('Content-Type') or '').lower()
                data = resp.read(self.max_web_bytes + 1)
            truncated = len(data) > self.max_web_bytes
            data = data[:self.max_web_bytes]
            if not any(x in ctype for x in ('text/', 'html', 'json', 'xml')) and ctype:
                raise HostToolError(f'web.fetch refuses non-text content type: {ctype[:120]}')
            raw = data.decode('utf-8', 'replace')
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