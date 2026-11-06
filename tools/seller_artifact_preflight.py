"""Read-only safety preflight for digital product archives (no extraction)."""
from __future__ import annotations
from pathlib import PurePosixPath, Path
from io import BytesIO
import stat
import zipfile

ALLOWED={'.csv','.json','.xlsx','.txt','.png','.jpg','.jpeg','.pdf','.docx','.md','.svg','.zip'}
MAX_FILES=300
MAX_BYTES=60*1024*1024
SECRET_MARKERS=(b'-----BEGIN OPENSSH PRIVATE KEY-----',b'-----BEGIN RSA PRIVATE KEY-----',b'ghp_',b'github_pat_')


def inspect_zip(payload: bytes, *, depth: int=0) -> dict:
    if depth>2:raise ValueError('Nested ZIP depth exceeded')
    with zipfile.ZipFile(BytesIO(payload)) as archive:
        files=[f for f in archive.infolist() if not f.is_dir()]
        if len(files)>MAX_FILES or sum(f.file_size for f in files)>MAX_BYTES:
            raise ValueError('Archive contains too much data')
        count=0
        for info in files:
            name=info.filename.replace('\\','/')
            parts=PurePosixPath(name).parts
            if not name or name.startswith('/') or not parts or '..' in parts or ':' in name:
                raise ValueError('Unsafe archive member path')
            if (info.external_attr>>16)&stat.S_IFMT(0o777777)==stat.S_IFLNK:
                raise ValueError('Symlink member')
            if info.flag_bits&1:
                raise ValueError('Encrypted member')
            if PurePosixPath(name).suffix.lower() not in ALLOWED:
                raise ValueError('Disallowed executable or unknown buyer file')
            lower=name.lower()
            if any(x in lower for x in ('.env','id_ed25519','secret_key','credentials.json')):
                raise ValueError('Potential credential file in archive')
            data=archive.read(info)
            if any(marker in data for marker in SECRET_MARKERS):
                raise ValueError('Credential-like content in archive')
            if name.lower().endswith('.zip'):
                child=inspect_zip(data,depth=depth+1)
                count+=child['files']
            count+=1
        if archive.testzip() is not None:raise ValueError('Archive checksum mismatch')
    return {'passed':True,'files':count,'nested_depth':depth}


def preflight(path: Path | str) -> dict:
    return inspect_zip(Path(path).read_bytes())


if __name__=='__main__':
    import sys,json
    for filename in sys.argv[1:]:print(filename,json.dumps(preflight(filename)))
