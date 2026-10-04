from __future__ import annotations

import hashlib
import json
import re
import shutil
import zipfile
from pathlib import Path
from typing import Any, Dict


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
        self.runs_dir = runs_dir
        self.outbox_dir = outbox_dir
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self.outbox_dir.mkdir(parents=True, exist_ok=True)

    def mission_dir(self, mission_id: str) -> Path:
        path = self.runs_dir / mission_id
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
        (path / filename).write_text('\n'.join(content), encoding='utf-8')
        return filename

    def write_manifest(self, mission: Dict[str, Any]) -> str:
        path = self.mission_dir(mission['id']) / 'manifest.json'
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

        source_workspace = self.mission_dir(mission['id']) / 'workspace'
        source_output = source_workspace / 'output'
        if not source_output.exists() or not any(p.is_file() for p in source_output.rglob('*')):
            raise RuntimeError('cannot ship mission without physical workspace output files')

        base = f"{mission['id'][:8]}_{safe_slug(mission['title'])}"
        bundle_dir = self.mission_dir(mission['id']) / 'verified_bundle'
        if bundle_dir.exists():
            shutil.rmtree(bundle_dir)
        bundle_dir.mkdir(parents=True, exist_ok=True)
        shutil.copytree(source_output, bundle_dir / 'output')
        qa_dir = source_workspace / 'qa'
        if qa_dir.exists():
            shutil.copytree(qa_dir, bundle_dir / 'qa')
        shipping_dir = source_workspace / 'shipping'
        if shipping_dir.exists():
            shutil.copytree(shipping_dir, bundle_dir / 'shipping')
        meta_dir = source_workspace / 'meta'
        if meta_dir.exists():
            shutil.copytree(meta_dir, bundle_dir / 'meta')

        bundle_manifest = {
            'mission_id': mission['id'], 'title': mission['title'], 'workflow_id': mission.get('workflow_id'),
            'revision_count': mission.get('revision_count', 0), 'human_revision_count': mission.get('human_revision_count', 0), 'qa': qa_steps[-1].get('qa'),
            'host_quality': host_quality, 'approval': approval,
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
        (bundle_dir / 'README.md').write_text(
            f"# {mission['title']}\n\nQA status: PASS\nHost quality gate: PASS\nCommander approval: APPROVED\nSHIPPING stage: COMPLETE\n\n"
            "This bundle contains only the verified physical output workspace plus QA, provenance, and integrity evidence.\n",
            encoding='utf-8',
        )

        # Hash every payload file after the bundle is assembled. This is runtime-owned and is not available to
        # an agent before shipping, so an agent cannot fabricate the final chain-of-custody manifest.
        integrity = []
        for p in sorted(bundle_dir.rglob('*')):
            if p.is_file() and p.name != 'integrity_manifest.json':
                integrity.append({'path': p.relative_to(bundle_dir).as_posix(), 'bytes': p.stat().st_size, 'sha256': sha256_file(p)})
        (bundle_dir / 'integrity_manifest.json').write_text(json.dumps({'version': 1, 'files': integrity}, indent=2), encoding='utf-8')

        zip_name = f'{base}_verified.zip'
        zip_path = self.outbox_dir / zip_name
        if zip_path.exists():
            zip_path.unlink()
        with zipfile.ZipFile(zip_path, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
            for p in sorted(bundle_dir.rglob('*')):
                if p.is_file():
                    zf.write(p, p.relative_to(bundle_dir))
        return zip_name