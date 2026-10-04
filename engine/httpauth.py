from __future__ import annotations

import hmac
from urllib.parse import urlparse


def _host_only(host: str) -> str:
    h = str(host or '').strip().lower()
    if h.startswith('['):
        end = h.find(']')
        return h[1:end] if end > 0 else h
    if h.count(':') == 1:
        return h.rsplit(':', 1)[0]
    return h


def is_allowed_host(host: str) -> bool:
    return _host_only(host) in {'127.0.0.1', 'localhost', '::1'}


def is_allowed_origin(origin: str | None, port: int) -> bool:
    if not origin:
        return True
    if origin == 'null':
        return False
    try:
        u = urlparse(origin)
    except Exception:
        return False
    if u.scheme != 'http':
        return False
    if (u.hostname or '').lower() not in {'127.0.0.1', 'localhost', '::1'}:
        return False
    try:
        op = u.port
    except ValueError:
        return False
    return op == int(port)


def token_ok(presented: str, expected: str) -> bool:
    a, b = str(presented or ''), str(expected or '')
    return bool(a and b and hmac.compare_digest(a, b))