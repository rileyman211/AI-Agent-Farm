"""Bounded read-only safety preflight for digital product ZIP files.

No extraction or writes. Reject noncanonical, duplicate or unsafe names; guard
aggregate uncompressed size and member counts across nested ZIP archives.
"""
from __future__ import annotations
from pathlib import Path, PurePosixPath
from io import BytesIO
import stat
import zipfile

ALLOWED={'.csv','.json','.xlsx','.txt','.png','.jpg','.jpeg','.pdf','.docx','.md','.svg','.zip'}
MAX_FILES=300
MAX_BYTES=60*1024*1024
MAX_DEPTH=2
SECRET_MARKERS=(b'-----BEGIN OPENSSH PRIVATE KEY-----',b'-----BEGIN RSA PRIVATE KEY-----',b'ghp_',b'github_pat_')


def inspect_zip(payload: bytes, *, depth: int=0) -> dict:
    if not isinstance(payload,bytes) or len(payload)>MAX_BYTES:
        raise ValueError('Archive input exceeds allowed size')
    if depth>MAX_DEPTH:
        raise ValueError('Nested ZIP depth exceeded')
    with zipfile.ZipFile(BytesIO(payload)) as archive:
        infos=archive.infolist()
        names=set()
        count=0
        used_bytes=0
        for info in infos:
            name=info.filename.replace('\\','/')
            parts=PurePosixPath(name).parts
            # Canonical path check is intentionally strict: no hidden aliases.
            if (not name or name.startswith('/') or '\x00' in name or not parts
                    or '..' in parts or ':' in name or name.strip('/') != '/'.join(parts)):
                raise ValueError('Unsafe or noncanonical archive member path')
            normalized='/'.join(parts).rstrip('/').casefold()
            if normalized in names:
                raise ValueError('Duplicate archive member path')
            names.add(normalized)
            if stat.S_ISLNK(info.external_attr>>16):
                raise ValueError('Symlink member')
            if info.flag_bits&1:
                raise ValueError('Encrypted member')
            if info.is_dir():
                continue
            if PurePosixPath(name).suffix.lower() not in ALLOWED:
                raise ValueError('Disallowed executable or unknown buyer file')
            lower=name.lower()
            if any(x in lower for x in ('.env','id_ed25519','secret_key','credentials.json')):
                raise ValueError('Potential credential file in archive')
            used_bytes+=info.file_size
            count+=1
            if count>MAX_FILES or used_bytes>MAX_BYTES:
                raise ValueError('Archive contains too much data')
            data=archive.read(info)
            if any(marker in data for marker in SECRET_MARKERS):
                raise ValueError('Credential-like content in archive')
            if lower.endswith('.zip'):
                child=inspect_zip(data,depth=depth+1)
                count+=child['files']
                used_bytes+=child['uncompressed_bytes']
                if count>MAX_FILES or used_bytes>MAX_BYTES:
                    raise ValueError('Nested archive total exceeds limits')
        if archive.testzip() is not None:
            raise ValueError('Archive checksum mismatch')
    return {'passed':True,'files':count,'nested_depth':depth,'uncompressed_bytes':used_bytes}


def preflight(path: Path | str) -> dict:
    candidate=Path(path)
    if candidate.stat().st_size>MAX_BYTES:
        raise ValueError('Archive input exceeds allowed size')
    return inspect_zip(candidate.read_bytes())


if __name__=='__main__':
    import json,sys
    for filename in sys.argv[1:]:
        print(filename,json.dumps(preflight(filename)))