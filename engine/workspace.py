from __future__ import annotations

import base64
import hashlib
import json
import mimetypes
import shutil
from pathlib import Path
from typing import Any, Dict, Iterable, List

from .ingest import InputIngestor
from .fs_safety import checked_path, regular_tree

TEXT_EXTENSIONS = {
    '.txt', '.md', '.json', '.csv', '.tsv', '.html', '.css', '.js', '.py', '.xml', '.yaml', '.yml', '.log'
}
MAX_PREVIEW_CHARS = 12000
MAX_INPUT_BYTES = 5 * 1024 * 1024


class WorkspaceError(RuntimeError):
    pass


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class WorkspaceManager:
    """Role-scoped physical files under runs/<id>/workspace.

    Static aliases are refused. This boundary is not an OS sandbox against an
    arbitrary concurrent editor swapping filesystem components after validation.
    """

    def __init__(self, runs_dir: Path, permissions):
        # Trust the configured base once; mission/role descendants must never be
        # aliases. This also permits platform aliases such as macOS /var -> /private/var.
        self.runs_dir = Path(runs_dir).resolve()
        self.permissions = permissions
        self.ingestor = InputIngestor()

    def root(self, mission_id: str) -> Path:
        try:
            root = checked_path(self.runs_dir, Path(mission_id) / 'workspace')
            # Preflight every directory before creating any: a preexisting role
            # alias must not let initialization write through to another tree.
            directories = [checked_path(self.runs_dir, (root / name).relative_to(self.runs_dir))
                           for name in ('input', 'intelligence', 'plans', 'output', 'qa', 'shipping', 'meta', 'temp')]
            for directory in directories:
                directory.mkdir(parents=True, exist_ok=True)
        except (RuntimeError, ValueError) as exc:
            raise WorkspaceError(str(exc)) from exc
        return root

    def _resolve(self, mission_id: str, rel: str) -> Path:
        root = self.root(mission_id)
        clean = str(rel or '').replace('\\', '/').lstrip('/')
        if not clean or clean.startswith('../') or '/..' in clean:
            raise WorkspaceError('unsafe workspace path')
        try:
            return checked_path(self.runs_dir, (root / clean).relative_to(self.runs_dir))
        except (RuntimeError, ValueError) as exc:
            raise WorkspaceError(str(exc)) from exc

    def stage_inputs(self, mission_id: str, inputs: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
        staged = []
        for item in inputs or []:
            name = Path(str(item.get('name') or 'input.txt')).name
            if not name or name in {'.', '..'}:
                continue
            encoding = str(item.get('encoding') or 'utf-8').lower()
            content = item.get('content', '')
            if encoding == 'base64':
                try:
                    raw = base64.b64decode(str(content), validate=True)
                except Exception as exc:
                    raise WorkspaceError(f'invalid base64 input: {name}') from exc
            else:
                raw = str(content).encode('utf-8')
            if len(raw) > MAX_INPUT_BYTES:
                raise WorkspaceError(f'input too large ({len(raw)} bytes): {name}')
            path = self._resolve(mission_id, f'input/{name}')
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
            staged.append({'path': f'input/{name}', 'size': len(raw), 'sha256': _sha256(raw)})
        return staged

    def ingest_inputs(self, mission_id: str, staged: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Create deterministic evidence sidecars for rich local inputs. Original files are never modified."""
        root = self.root(mission_id)
        extracted_dir = self._resolve(mission_id, 'input/_extracted')
        extracted_dir.mkdir(parents=True, exist_ok=True)
        records: List[Dict[str, Any]] = []
        for item in staged or []:
            rel = str(item.get('path') or '')
            if not rel.startswith('input/') or rel.startswith('input/_extracted/'):
                continue
            source = self._resolve(mission_id, rel)
            if not source.is_file():
                continue
            ext = self.ingestor.extract(source)
            sidecar_rel = None
            if ext.text:
                sidecar_rel = f"input/_extracted/{self.ingestor.sidecar_name(source.name)}"
                sidecar = self._resolve(mission_id, sidecar_rel)
                sidecar.parent.mkdir(parents=True, exist_ok=True)
                sidecar.write_text(ext.text, encoding='utf-8')
            record = self.ingestor.manifest_entry(rel, ext, sidecar_rel)
            record['source_sha256'] = self.current_hash(mission_id, rel)
            record['sidecar_sha256'] = self.current_hash(mission_id, sidecar_rel) if sidecar_rel else None
            records.append(record)
        manifest_rel = 'input/_manifest.json'
        manifest = self._resolve(mission_id, manifest_rel)
        manifest.write_text(self.ingestor.manifest_text(records), encoding='utf-8')
        return records

    def copy_input_file(self, mission_id: str, source: Path, name: str | None = None) -> Dict[str, Any]:
        source = Path(source)
        if not source.is_file():
            raise WorkspaceError(f'input file not found: {source}')
        size = source.stat().st_size
        if size > MAX_INPUT_BYTES:
            raise WorkspaceError(f'input too large ({size} bytes): {source.name}')
        dest_name = Path(name or source.name).name
        dest = self._resolve(mission_id, f'input/{dest_name}')
        shutil.copy2(source, dest)
        raw = dest.read_bytes()
        return {'path': f'input/{dest_name}', 'size': size, 'sha256': _sha256(raw)}

    def _check_read(self, agent_id: str, rel: str):
        self.permissions.require(agent_id, 'read_workspace')
        if not self.permissions.path_allowed(agent_id, rel, mode='read'):
            raise WorkspaceError(f"{agent_id} may not read workspace path '{rel}'")

    def _check_write(self, agent_id: str, rel: str):
        self.permissions.require(agent_id, 'write_workspace')
        if not self.permissions.path_allowed(agent_id, rel, mode='write'):
            raise WorkspaceError(f"{agent_id} may not write workspace path '{rel}'")

    def read_text(self, mission_id: str, agent_id: str, rel: str, limit: int = MAX_PREVIEW_CHARS) -> str:
        self._check_read(agent_id, rel)
        path = self._resolve(mission_id, rel)
        if not path.is_file():
            raise WorkspaceError(f'workspace file not found: {rel}')
        raw = path.read_bytes()
        if path.suffix.lower() not in TEXT_EXTENSIONS:
            return f'[binary file: {rel}, {len(raw)} bytes, sha256={_sha256(raw)}]'
        return raw.decode('utf-8', 'replace')[:limit]

    def write_text(self, mission_id: str, agent_id: str, rel: str, content: str) -> Dict[str, Any]:
        self._check_write(agent_id, rel)
        path = self._resolve(mission_id, rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        previous_hash = None
        if path.exists() and path.is_file():
            previous_hash = _sha256(path.read_bytes())
        raw = str(content).encode('utf-8')
        path.write_bytes(raw)
        return {
            'tool': 'write_text', 'path': rel.replace('\\', '/'), 'size': len(raw),
            'sha256': _sha256(raw), 'previous_sha256': previous_hash,
        }


    def runtime_write_json(self, mission_id: str, rel: str, payload: Any) -> Dict[str, Any]:
        """Write host-owned metadata under meta/. Agents cannot call this path.

        The runtime uses this for provenance, quality reports, and recovery receipts. Keeping the
        write primitive separate from agent write_text prevents a model from impersonating host evidence.
        """
        clean = str(rel or '').replace('\\', '/').lstrip('/')
        if not clean.startswith('meta/'):
            raise WorkspaceError('runtime metadata writes are restricted to meta/')
        path = self._resolve(mission_id, clean)
        path.parent.mkdir(parents=True, exist_ok=True)
        previous_hash = _sha256(path.read_bytes()) if path.exists() and path.is_file() else None
        raw = json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True).encode('utf-8')
        path.write_bytes(raw)
        return {
            'tool': 'runtime_write_json', 'path': clean, 'size': len(raw),
            'sha256': _sha256(raw), 'previous_sha256': previous_hash, 'host_owned': True,
        }

    def current_hash(self, mission_id: str, rel: str) -> str | None:
        path = self._resolve(mission_id, rel)
        if not path.is_file():
            return None
        return _sha256(path.read_bytes())

    def verify_inputs(self, mission_id: str, staged: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Return immutable-input integrity checks without modifying any source file."""
        rows = []
        for item in staged or []:
            rel = str(item.get('path') or '')
            expected = str(item.get('sha256') or '')
            actual = self.current_hash(mission_id, rel) if rel else None
            rows.append({
                'path': rel, 'expected_sha256': expected, 'actual_sha256': actual,
                'ok': bool(expected and actual and expected == actual),
            })
        return rows

    def list_files(self, mission_id: str, agent_id: str | None = None, include_preview: bool = True) -> List[Dict[str, Any]]:
        root = self.root(mission_id)
        files = []
        try:
            physical_files = regular_tree(self.runs_dir, root.relative_to(self.runs_dir))
        except RuntimeError as exc:
            raise WorkspaceError(str(exc)) from exc
        for path in physical_files:
            rel = path.relative_to(root).as_posix()
            if agent_id and not self.permissions.path_allowed(agent_id, rel, mode='read'):
                continue
            raw = path.read_bytes()
            item = {
                'path': rel,
                'size': len(raw),
                'sha256': _sha256(raw),
                'mime': mimetypes.guess_type(path.name)[0] or 'application/octet-stream',
            }
            text = None
            if path.suffix.lower() in TEXT_EXTENSIONS and b'\x00' not in raw:
                try:
                    text = raw.decode('utf-8')
                except UnicodeDecodeError:
                    pass
            item['kind'] = ('text' if text is not None else
                            ('unreadable_text' if path.suffix.lower() in TEXT_EXTENSIONS else 'binary_metadata'))
            item['text_chars'] = len(text) if text is not None else None
            if include_preview:
                if text is not None:
                    item['preview'] = text[:MAX_PREVIEW_CHARS]
                elif item['kind'] == 'unreadable_text':
                    item['preview'] = f'[unreadable text: invalid UTF-8 or NUL bytes; {len(raw)} bytes]'
                else:
                    item['preview'] = f'[binary {len(raw)} bytes]'
            files.append(item)
        return files

    def snapshot(self, mission_id: str, agent_id: str, max_files: int = 24, max_chars_each: int = 5000) -> str:
        self.permissions.require(agent_id, 'read_workspace')
        parts = []
        for item in self.list_files(mission_id, agent_id=agent_id, include_preview=True)[:max_files]:
            preview = str(item.get('preview', ''))[:max_chars_each]
            parts.append(f"--- {item['path']} ({item['size']} bytes) ---\n{preview}")
        return '\n\n'.join(parts) if parts else '(workspace contains no readable files yet)'
