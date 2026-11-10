from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import uuid
import zipfile
import zlib
from pathlib import Path
from typing import Any, Dict

from .fs_safety import checked_path, regular_tree


def safe_slug(text: str) -> str:
    slug = re.sub(r'[^a-zA-Z0-9]+', '-', text).strip('-').lower()
    return slug[:60] or 'mission'


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


class ArtifactStore:
    def __init__(self, runs_dir: Path, outbox_dir: Path):
        self.runs_dir = Path(runs_dir).resolve()
        self.outbox_dir = Path(outbox_dir).resolve()
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self.outbox_dir.mkdir(parents=True, exist_ok=True)

    def mission_dir(self, mission_id: str) -> Path:
        if not mission_id or Path(mission_id).name != mission_id or mission_id in {'.', '..'}:
            raise RuntimeError('unsafe mission artifact id')
        path = checked_path(self.runs_dir, mission_id)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def write_step(self, mission: Dict[str, Any], step: Dict[str, Any]) -> str:
        path = self.mission_dir(mission['id'])
        index = len(mission.get('steps', []))
        filename = f"{index:02d}_{safe_slug(step.get('stage_id', 'step'))}_{safe_slug(step.get('agent', 'agent'))}.md"
        tool_lines = []
        for action in step.get('tool_actions', []) or []:
            tool_lines.append(f"- `{action.get('tool')}` `{action.get('path')}` ({action.get('size', 0)} bytes) sha256 `{action.get('sha256', '')[:16]}…`")
        provider_lines = []
        meta = step.get('provider_metadata') or {}
        if meta:
            provider_lines += [
                f"- Provider: `{step.get('provider', '')}`",
                f"- Model/agent: `{step.get('provider_model', '')}`",
                f"- Transport: `{meta.get('transport', '')}`",
            ]
            if meta.get('run_id'):
                provider_lines.append(f"- StarNet run: `{meta.get('run_id')}`")
            if meta.get('provider_event_count') is not None:
                provider_lines.append(f"- Provider lifecycle events: `{meta.get('provider_event_count')}`")
        content = [
            f"# {step.get('agent')} — {step.get('label')}", '',
            f"Mission: {mission.get('title')}", f"Stage: `{step.get('stage_id')}`", f"Attempt: {step.get('attempt', 1)}", f"Status: {step.get('status')}", '',
            '## Agent summary', step.get('output', ''), '',
            '## Provider execution', '\n'.join(provider_lines) if provider_lines else '(local/simulation provider metadata unavailable)', '',
            '## Runtime tool actions', '\n'.join(tool_lines) if tool_lines else '(no filesystem writes)',
        ]
        checked_path(self.runs_dir, (path / filename).relative_to(self.runs_dir)).write_text('\n'.join(content), encoding='utf-8')
        return filename

    def write_manifest(self, mission: Dict[str, Any]) -> str:
        path = checked_path(self.runs_dir, Path(mission['id']) / 'manifest.json')
        self.mission_dir(mission['id'])
        path.write_text(json.dumps(mission, indent=2), encoding='utf-8')
        return str(path.name)

    def ship(self, mission: Dict[str, Any]) -> str:
        qa_steps = [s for s in mission.get('steps', []) if s.get('agent_id') == 'watchdog' and s.get('status') == 'COMPLETE']
        if not qa_steps or qa_steps[-1].get('qa', {}).get('decision') != 'PASS':
            raise RuntimeError('cannot ship mission without WATCHDOG PASS')
        host_quality = mission.get('host_quality') or {}
        if host_quality.get('decision') != 'PASS':
            raise RuntimeError('cannot ship mission without host quality PASS')
        approval = mission.get('approval') or {}
        if approval.get('status') != 'APPROVED':
            raise RuntimeError('cannot ship mission without Commander approval')
        ship_steps = [s for s in mission.get('steps', []) if s.get('agent_id') == 'shipper' and s.get('status') == 'COMPLETE']
        if not ship_steps:
            raise RuntimeError('cannot ship mission before SHIPPING completes')

        mission_dir = self.mission_dir(mission['id'])
        source_workspace = checked_path(self.runs_dir, Path(mission['id']) / 'workspace')
        trees = ('output', 'qa', 'shipping', 'meta')
        source_files = {name: regular_tree(self.runs_dir, source_workspace.relative_to(self.runs_dir) / name)
                        for name in trees}
        if not source_files['output']:
            raise RuntimeError('cannot ship mission without physical workspace output files')
        source_snapshot = {
            path.relative_to(source_workspace).as_posix(): sha256_file(path)
            for files in source_files.values() for path in files
        }

        base = f"{mission['id'][:8]}_{safe_slug(mission['title'])}"
        final_bundle = checked_path(self.runs_dir, Path(mission['id']) / 'verified_bundle')
        # Validate every source and existing destination before replacing anything.
        regular_tree(self.runs_dir, final_bundle.relative_to(self.runs_dir))
        zip_name = f'{base}_verified.zip'
        zip_path = checked_path(self.outbox_dir, zip_name)
        with tempfile.TemporaryDirectory(prefix='.bundle-stage-', dir=mission_dir) as temporary:
            work = Path(temporary)
            bundle_dir = work / 'verified_bundle'
            bundle_dir.mkdir()
            for relative in source_snapshot:
                source = checked_path(self.runs_dir, source_workspace.relative_to(self.runs_dir) / relative)
                destination = checked_path(work, Path('verified_bundle') / relative)
                destination.parent.mkdir(parents=True, exist_ok=True)
                # A raced-in final-component symlink is copied as a link and then
                # rejected; only the preflight file inventory can enter staging.
                shutil.copy2(source, destination, follow_symlinks=False)
                checked_path(self.runs_dir, source.relative_to(self.runs_dir))
            staged_snapshot = {
                path.relative_to(bundle_dir).as_posix(): sha256_file(path)
                for path in regular_tree(work, 'verified_bundle')
            }
            if staged_snapshot != source_snapshot:
                raise RuntimeError('source files changed while staging the bundle')
            self._verify_staged_approval(bundle_dir, approval.get('snapshot'))
            self._write_bundle(mission, qa_steps, host_quality, approval, bundle_dir)
            sealed = self._bundle_snapshot(work, bundle_dir)
            generated = {'README.md', 'bundle_manifest.json', 'integrity_manifest.json'}
            if (set(sealed) != set(source_snapshot) | generated
                    or any(sealed.get(name, {}).get('sha256') != digest
                           for name, digest in source_snapshot.items())):
                raise RuntimeError('approved staged files changed while assembling the bundle')
            self._verify_integrity_manifest(bundle_dir, sealed)
            with tempfile.NamedTemporaryFile(prefix='.' + base + '-', suffix='.tmp',
                                             dir=self.outbox_dir, delete=False) as stream:
                staged_zip = Path(stream.name)
            moved_previous = False
            installed_bundle = False
            previous_bundle = mission_dir / ('.previous-bundle-' + uuid.uuid4().hex)
            try:
                with zipfile.ZipFile(staged_zip, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
                    for path in regular_tree(work, 'verified_bundle'):
                        zf.write(path, path.relative_to(bundle_dir))
                # Verify actual compressed bytes, not just the source files or
                # ZIP headers. Nothing accepted is replaced before readback.
                self._verify_archive(staged_zip, sealed)
                if self._bundle_snapshot(work, bundle_dir) != sealed:
                    raise RuntimeError('sealed bundle changed during archive creation')
                checked_path(self.outbox_dir, zip_name)
                regular_tree(self.runs_dir, final_bundle.relative_to(self.runs_dir))
                if final_bundle.exists():
                    final_bundle.rename(previous_bundle)
                    moved_previous = True
                bundle_dir.rename(final_bundle)
                installed_bundle = True
                os.replace(staged_zip, zip_path)
            except Exception:
                if installed_bundle:
                    shutil.rmtree(final_bundle)
                if moved_previous:
                    previous_bundle.rename(final_bundle)
                raise
            finally:
                staged_zip.unlink(missing_ok=True)
            if moved_previous:
                # A cleanup failure may retain an old local bundle, never erase
                # the sole prior copy during failed publication/recovery.
                shutil.rmtree(previous_bundle, ignore_errors=True)
        return zip_name

    @staticmethod
    def _bundle_snapshot(work: Path, bundle_dir: Path):
        return {
            path.relative_to(bundle_dir).as_posix(): {
                'size': path.stat().st_size, 'sha256': sha256_file(path),
            }
            for path in regular_tree(work, bundle_dir.relative_to(work))
        }

    @staticmethod
    def _verify_integrity_manifest(bundle_dir: Path, sealed):
        try:
            manifest = json.loads((bundle_dir / 'integrity_manifest.json').read_bytes())
        except (OSError, ValueError) as exc:
            raise RuntimeError('bundle integrity manifest is unreadable or malformed') from exc
        expected = [{'path': name, 'bytes': row['size'], 'sha256': row['sha256']}
                    for name, row in sealed.items() if name != 'integrity_manifest.json']
        if (not isinstance(manifest, dict) or set(manifest) != {'version', 'files'}
                or type(manifest['version']) is not int or manifest['version'] != 1
                or not isinstance(manifest['files'], list)
                or not all(isinstance(row, dict) and isinstance(row.get('path'), str)
                           and type(row.get('bytes')) is int and isinstance(row.get('sha256'), str)
                           for row in manifest['files'])
                or sorted(manifest['files'], key=lambda row: row['path'])
                != sorted(expected, key=lambda row: row['path'])):
            raise RuntimeError('bundle integrity manifest differs from sealed files')

    @staticmethod
    def _verify_archive(path: Path, sealed):
        """Stream each member within its host-observed size and verify hashes."""
        try:
            with zipfile.ZipFile(path, 'r') as archive:
                entries = archive.infolist()
                if (len(entries) != len(sealed)
                        or {row.filename for row in entries} != set(sealed)):
                    raise RuntimeError('shipping archive member inventory differs from sealed bundle')
                for entry in entries:
                    expected = sealed[entry.filename]
                    if (entry.is_dir() or entry.flag_bits & 1 or entry.external_attr & 0x18
                            or stat.S_IFMT(entry.external_attr >> 16) not in {0, stat.S_IFREG}
                            or entry.file_size != expected['size']
                            or entry.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}):
                        raise RuntimeError('shipping archive member metadata differs from sealed bundle')
                    total, digest = 0, hashlib.sha256()
                    with archive.open(entry, 'r') as stream:
                        while True:
                            # One extra byte detects an oversized stream even
                            # if its untrusted header claims the expected size.
                            chunk = stream.read(min(1024 * 1024, expected['size'] - total + 1))
                            if not chunk:
                                break
                            total += len(chunk)
                            if total > expected['size']:
                                raise RuntimeError('shipping archive member exceeds sealed size')
                            digest.update(chunk)
                    if total != expected['size'] or digest.hexdigest() != expected['sha256']:
                        raise RuntimeError('shipping archive member bytes differ from sealed bundle')
        except (zipfile.BadZipFile, EOFError, OSError, NotImplementedError, zlib.error) as exc:
            raise RuntimeError('shipping archive is unreadable or corrupt during readback') from exc

    @staticmethod
    def _verify_staged_approval(bundle_dir: Path, snapshot):
        if not isinstance(snapshot, dict) or not snapshot.get('outputs'):
            raise RuntimeError('cannot ship without a physical output approval snapshot')
        outputs = [
            {'path': p.relative_to(bundle_dir).as_posix(), 'size': p.stat().st_size, 'sha256': sha256_file(p)}
            for p in regular_tree(bundle_dir, 'output')
        ]
        outputs.sort(key=lambda x: x['path'])
        if sorted(snapshot['outputs'], key=lambda x: x['path']) != outputs:
            raise RuntimeError('approved output changed while staging the bundle')
        for key, relative in [('quality_report_sha256', 'meta/quality_report.json'),
                              ('lineage_sha256', 'meta/lineage.json')]:
            path = checked_path(bundle_dir, relative)
            actual = sha256_file(path) if path.is_file() else None
            if actual != snapshot.get(key):
                raise RuntimeError('approved host evidence changed while staging the bundle')

    @staticmethod
    def _write_bundle(mission, qa_steps, host_quality, approval, bundle_dir):
        review = qa_steps[-1].get('review_context') or {}
        output_paths = {path.relative_to(bundle_dir).as_posix()
                        for path in regular_tree(bundle_dir, 'output')}
        text_paths = output_paths & set(review.get('verified_text_paths') or [])
        binary_paths = output_paths & set(review.get('binary_metadata_paths') or [])
        review_scope = {
            'qa_verified_text_paths': sorted(text_paths),
            'binary_metadata_only_paths': sorted(binary_paths),
            'unclassified_output_paths': sorted(output_paths - text_paths - binary_paths),
        }
        bundle_manifest = {
            'mission_id': mission['id'], 'title': mission['title'], 'workflow_id': mission.get('workflow_id'),
            'revision_count': mission.get('revision_count', 0), 'human_revision_count': mission.get('human_revision_count', 0), 'qa': qa_steps[-1].get('qa'),
            'host_quality': host_quality, 'approval': approval,
            'output_review_scope': review_scope,
            'token_budget': mission.get('token_budget'), 'tokens_used': mission.get('tokens_used'),
            'workspace_files': mission.get('workspace_files', []), 'tool_audit': mission.get('tool_audit', []),
            'provider_runs': [
                {
                    'stage_id': s.get('stage_id'), 'agent_id': s.get('agent_id'),
                    'provider': s.get('provider'), 'model': s.get('provider_model'),
                    'run_id': (s.get('provider_metadata') or {}).get('run_id'),
                    'transport': (s.get('provider_metadata') or {}).get('transport'),
                    'input_tokens': s.get('input_tokens', 0), 'output_tokens': s.get('output_tokens', 0),
                }
                for s in mission.get('steps', [])
            ],
        }
        (bundle_dir / 'bundle_manifest.json').write_text(json.dumps(bundle_manifest, indent=2), encoding='utf-8')
        binary_note = (
            '\nBinary output metadata only; the text QA did not semantically inspect content: '
            + ', '.join(review_scope['binary_metadata_only_paths']) + '.\n'
            if review_scope['binary_metadata_only_paths'] else ''
        )
        (bundle_dir / 'README.md').write_text(
            f"# {mission['title']}\n\nQA status: PASS\nHost quality gate: PASS\nCommander approval: APPROVED\nSHIPPING stage: COMPLETE\n\n"
            "Output bytes are checked against the approved snapshot. QA, provenance, and integrity evidence are included.\n"
            + binary_note,
            encoding='utf-8',
        )

        # Hash every payload file after the bundle is assembled. This is runtime-owned and is not available to
        # an agent before shipping, so an agent cannot fabricate the final chain-of-custody manifest.
        integrity = []
        for p in sorted(bundle_dir.rglob('*')):
            if p.is_file() and p.relative_to(bundle_dir).as_posix() != 'integrity_manifest.json':
                integrity.append({'path': p.relative_to(bundle_dir).as_posix(), 'bytes': p.stat().st_size, 'sha256': sha256_file(p)})
        (bundle_dir / 'integrity_manifest.json').write_text(json.dumps({'version': 1, 'files': integrity}, indent=2), encoding='utf-8')
