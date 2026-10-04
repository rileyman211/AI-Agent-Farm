from __future__ import annotations

import json
import shutil
import threading
import time
from pathlib import Path


class InboxWatcher:
    """Processes local *.job.json trigger files into missions."""

    def __init__(self, inbox_dir: Path, engine, workspace, store, interval: float = 1.0):
        self.inbox_dir = inbox_dir
        self.jobs_dir = inbox_dir / 'jobs'
        self.files_dir = inbox_dir / 'files'
        self.processed_dir = inbox_dir / 'processed'
        self.failed_dir = inbox_dir / 'failed'
        self.engine = engine
        self.workspace = workspace
        self.store = store
        self.interval = interval
        self._stop = threading.Event()
        self.thread = None
        for p in (self.jobs_dir, self.files_dir, self.processed_dir, self.failed_dir):
            p.mkdir(parents=True, exist_ok=True)

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.thread = threading.Thread(target=self._loop, daemon=True, name='ultron-inbox-watcher')
        self.thread.start()
        self.store.event('WATCHER', f'local inbox watcher active: {self.jobs_dir}')

    def stop(self):
        self._stop.set()

    def status(self):
        return {
            'active': bool(self.thread and self.thread.is_alive()),
            'jobs_path': str(self.jobs_dir),
            'files_path': str(self.files_dir),
            'pending_jobs': len(list(self.jobs_dir.glob('*.job.json'))),
        }

    def _loop(self):
        while not self._stop.is_set():
            for job_path in sorted(self.jobs_dir.glob('*.job.json')):
                self._process(job_path)
            self._stop.wait(self.interval)

    def _process(self, job_path: Path):
        try:
            payload = json.loads(job_path.read_text(encoding='utf-8'))
            input_specs = []
            for name in payload.get('input_files', []) or []:
                safe = Path(str(name)).name
                source = self.files_dir / safe
                if not source.is_file():
                    raise FileNotFoundError(f'inbox input missing: {safe}')
                raw = source.read_bytes()
                try:
                    content = raw.decode('utf-8')
                    input_specs.append({'name': safe, 'content': content, 'encoding': 'utf-8'})
                except UnicodeDecodeError:
                    import base64
                    input_specs.append({'name': safe, 'content': base64.b64encode(raw).decode('ascii'), 'encoding': 'base64'})
            mission = self.engine.create_mission(
                str(payload.get('title') or job_path.stem),
                str(payload.get('brief') or 'Process the attached local workspace inputs.'),
                str(payload.get('workflow_id') or 'core_handoff'),
                str(payload.get('run_mode') or 'auto'),
                inputs=input_specs,
                trigger={'type': 'watched_folder', 'source': job_path.name},
                token_budget=payload.get('token_budget'), stage_token_limit=payload.get('stage_token_limit'),
            )
            target = self.processed_dir / f"{job_path.stem}.{mission['id'][:8]}.json"
            shutil.move(str(job_path), str(target))
            self.store.event('TRIGGER', f"watched-folder mission created from {job_path.name}", mission['id'])
        except Exception as exc:
            target = self.failed_dir / job_path.name
            try:
                shutil.move(str(job_path), str(target))
                (target.with_suffix(target.suffix + '.error.txt')).write_text(str(exc), encoding='utf-8')
            except Exception:
                pass
            self.store.event('ERROR', f'inbox job failed: {job_path.name}: {exc}')