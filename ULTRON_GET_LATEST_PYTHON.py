from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path

REPO = "rileyman211/AI-Agent-Farm"
BRANCH_API = f"https://api.github.com/repos/{REPO}/branches/main"
USER_AGENT = "ULTRON-Python-Updater/1.0"

EXCLUDED_DIRS = {
    ".git", "data", "runs", "outbox", "inbox", "_update_backups",
    "node_modules", ".venv", "venv", "__pycache__", "dist", "build",
}
EXCLUDED_NAMES = {".env"}
EXCLUDED_SUFFIXES = {".sqlite3", ".db", ".log"}

def request_bytes(url: str, attempts: int = 5) -> bytes:
    last = None
    for attempt in range(1, attempts + 1):
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": USER_AGENT,
                    "Cache-Control": "no-cache",
                    "Pragma": "no-cache",
                    "Accept": "application/vnd.github+json",
                },
            )
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = resp.read()
            if not data:
                raise RuntimeError("empty download")
            return data
        except Exception as exc:
            last = exc
            if attempt < attempts:
                time.sleep(min(attempt * 2, 8))
    raise RuntimeError(f"download failed after {attempts} attempts: {url}: {last}")

def request_json(url: str):
    return json.loads(request_bytes(url).decode("utf-8"))

def safe_root(candidate: str | None) -> Path | None:
    if not candidate:
        return None
    raw = os.path.expandvars(str(candidate)).replace("\r", "").replace("\n", "").strip().strip('"')
    if not raw:
        return None
    lowered = raw.lower().replace("/", "\\")
    blocked = (
        "updater_hotfix", "\\_update_backups\\", "\\_safe_batch_requeue_backup_",
        "\\$recycle.bin\\", "\\system volume information\\", "\\recovery\\",
        "\\windows.old\\", "\\$windows.~bt\\", "\\$windows.~ws\\", "migration_backups",
    )
    if any(x in lowered for x in blocked):
        return None
    p = Path(raw)
    try:
        p = p.resolve()
    except Exception:
        return None
    if not (p / "runtime.py").is_file() or not (p / "data").is_dir():
        return None
    return p

def resolve_root(requested: str | None) -> Path:
    candidates = [
        os.environ.get("ULTRON_INSTALL_ROOT"),
        requested,
        r"F:\Documents\Ultron\ULTRON_CURRENT\src",
        r"F:\Documents\Ultron\Ultron v v0.4\src",
    ]
    home = Path.home()
    candidates += [
        str(home / "Documents" / "Ultron" / "ULTRON_CURRENT" / "src"),
        str(home / "Documents" / "Ultron" / "Ultron v v0.4" / "src"),
    ]
    for item in candidates:
        p = safe_root(item)
        if p:
            return p
    raise RuntimeError("Could not resolve a safe ULTRON install root. No files were changed.")

def excluded_relative(rel: Path) -> bool:
    parts = rel.parts
    if any(part in EXCLUDED_DIRS for part in parts):
        return True
    if rel.name in EXCLUDED_NAMES:
        return True
    if rel.suffix.lower() in EXCLUDED_SUFFIXES:
        return True
    return False

def backup_existing(source: Path, root: Path, backup: Path) -> int:
    count = 0
    for src in source.rglob("*"):
        if not src.is_file():
            continue
        rel = src.relative_to(source)
        if excluded_relative(rel):
            continue
        current = root / rel
        if current.is_file():
            dest = backup / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(current, dest)
            count += 1
    return count

def overlay(source: Path, root: Path) -> int:
    count = 0
    for src in source.rglob("*"):
        if not src.is_file():
            continue
        rel = src.relative_to(source)
        if excluded_relative(rel):
            continue
        dest = root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        count += 1
    return count

def restore_backup(backup: Path, root: Path):
    if not backup.is_dir():
        return
    for src in backup.rglob("*"):
        if src.is_file():
            rel = src.relative_to(backup)
            dest = root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)

def run(cmd, cwd: Path, *, check=True):
    print("      RUN:", " ".join(str(x) for x in cmd))
    return subprocess.run(cmd, cwd=str(cwd), check=check)

def stop_local_runtime():
    if os.name != "nt":
        return
    ps = (
        "$rows=Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue;"
        "foreach($row in $rows){$pid=[int]$row.OwningProcess;"
        "$p=Get-CimInstance Win32_Process -Filter ('ProcessId='+$pid) -ErrorAction SilentlyContinue;"
        "if($p -and $p.CommandLine -match 'runtime\\.py'){Stop-Process -Id $pid -Force -ErrorAction SilentlyContinue}}"
    )
    subprocess.run(
        ["powershell.exe", "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
    )

def verify_frontend(root: Path):
    app = root / "frontend" / "app.js"
    if not app.is_file():
        raise RuntimeError("frontend/app.js is missing after update")
    text = app.read_text(encoding="utf-8")
    expected = "excluding Price Marketing prospecting/services and excluding Etsy"
    stale = "Use the assets I already have: Price Marketing, my Wix site/blog"
    if expected not in text:
        raise RuntimeError("updated frontend does not contain the required non-Price/non-Etsy Commander default")
    if stale in text:
        raise RuntimeError("stale Price Marketing Commander default is still present after update")
    print("      Commander default prompt verified: NON-PRICE / NON-ETSY.")

def safe_requeue(root: Path):
    helper = root / "tools" / "requeue_latest_commander_safe_failures.py"
    if not helper.is_file():
        print("      [WARN] Safe Commander recovery helper is not present.")
        return
    env = os.environ.copy()
    env["ULTRON_REQUEUE_ROOT"] = str(root)
    proc = subprocess.run([sys.executable, str(helper)], cwd=str(root), env=env)
    if proc.returncode == 0:
        print("      Safe Commander recovery requeued one or more eligible local jobs.")
    elif proc.returncode == 5:
        print("      No eligible safe Commander failures needed requeue.")
    else:
        print(f"      [WARN] Safe Commander recovery exited with code {proc.returncode}. Update remains valid.")

def validate(root: Path):
    run(
        [
            sys.executable, "-m", "py_compile",
            "engine/commander.py",
            "engine/runner.py",
            "engine/state.py",
            "engine/hosttools.py",
            "engine/queueing.py",
            "runtime.py",
            "ULTRON_VACATION_MODE_WINDOWS.py",
            "ULTRON_CHAT_CONTROL_WINDOWS.py",
            "ULTRON_GET_LATEST_PYTHON.py",
        ],
        root,
    )
    run(
        [
            sys.executable, "-m", "unittest",
            "tests.test_commander_batch",
            "tests.test_vacation_mode",
            "tests.test_runner_web_research_fallback",
            "tests.test_windows_get_latest_bootstrap",
            "-v",
        ],
        root,
    )
    verify_frontend(root)
    node = shutil.which("node")
    if node:
        run([node, "--check", "frontend/app.js"], root)

def start_ultron(root: Path):
    ps1 = root / "launch_local_ollama_farm_windows.ps1"
    bat = root / "ULTRON_LIVE_WINDOWS.bat"
    fallback = root / "ULTRON_START_WINDOWS.bat"
    if not ps1.is_file() and not bat.is_file() and not fallback.is_file():
        raise RuntimeError("no ULTRON launcher found after update")

    log = root / "data" / "updater_runtime_start.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    handle = log.open("a", encoding="utf-8")
    flags = 0
    if os.name == "nt":
        flags = (
            getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )
    try:
        if ps1.is_file():
            cmd = [
                "powershell.exe", "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass",
                "-File", str(ps1),
            ]
        elif bat.is_file():
            cmd = ["cmd.exe", "/d", "/c", str(bat)]
        else:
            cmd = ["cmd.exe", "/d", "/c", str(fallback)]
        subprocess.Popen(
            cmd,
            cwd=str(root),
            stdin=subprocess.DEVNULL,
            stdout=handle,
            stderr=subprocess.STDOUT,
            creationflags=flags,
            close_fds=True,
        )
    finally:
        handle.close()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=None)
    ap.add_argument("--no-start", action="store_true")
    args = ap.parse_args()

    root = resolve_root(args.root)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = root / "_update_backups" / stamp
    backup.mkdir(parents=True, exist_ok=True)

    print("=" * 60)
    print("ULTRON - PYTHON GET LATEST + VALIDATE + RECOVER")
    print("=" * 60)
    print("INSTALL ROOT:", root)
    print()

    connector = root / "config" / "connectors.json"
    connector_bytes = connector.read_bytes() if connector.is_file() else None

    print("[1/7] Resolving current GitHub main with Python TLS...")
    branch = request_json(BRANCH_API)
    head = str(((branch or {}).get("commit") or {}).get("sha") or "").strip()
    if len(head) < 7:
        raise RuntimeError("GitHub branch response contained no valid head SHA")
    print("      GitHub main:", head)

    print("[2/7] Downloading exact repository archive with Python TLS...")
    archive_urls = [
        f"https://github.com/{REPO}/archive/{head}.zip",
        f"https://api.github.com/repos/{REPO}/zipball/{head}",
    ]
    archive = None
    errors = []
    for url in archive_urls:
        try:
            archive = request_bytes(url)
            print("      Archive source:", url)
            break
        except Exception as exc:
            errors.append(str(exc))
    if not archive:
        raise RuntimeError("repository archive download failed: " + " | ".join(errors))

    with tempfile.TemporaryDirectory(prefix="ultron-python-update-") as td:
        temp = Path(td)
        zip_path = temp / "main.zip"
        extract = temp / "extract"
        zip_path.write_bytes(archive)
        extract.mkdir()
        with zipfile.ZipFile(zip_path) as zf:
            zf.extractall(extract)
        dirs = [p for p in extract.iterdir() if p.is_dir()]
        if not dirs:
            raise RuntimeError("downloaded repository archive contained no source directory")
        source = dirs[0]
        if not (source / "runtime.py").is_file() or not (source / "engine" / "commander.py").is_file():
            raise RuntimeError("downloaded repository archive is missing required ULTRON files")

        print("[3/7] Creating targeted rollback backup...")
        backed = backup_existing(source, root, backup)
        print(f"      Backed up {backed} application file(s).")

        try:
            print("[4/7] Overlaying latest application code while preserving local state...")
            copied = overlay(source, root)
            print(f"      Installed {copied} application file(s).")
            if connector_bytes is not None:
                connector.parent.mkdir(parents=True, exist_ok=True)
                connector.write_bytes(connector_bytes)

            print("[5/7] Validating updated Commander/runtime/frontend...")
            validate(root)
        except Exception:
            print()
            print("[ROLLBACK] Validation failed. Restoring previous application files...")
            restore_backup(backup, root)
            if connector_bytes is not None:
                connector.parent.mkdir(parents=True, exist_ok=True)
                connector.write_bytes(connector_bytes)
            raise

    print("[6/7] Stopping stale local ULTRON runtime and recovering safe failed Commander jobs...")
    stop_local_runtime()
    safe_requeue(root)

    print("[7/7] Update validated.")
    print("      Python network path bypassed Windows curl/Invoke-WebRequest Schannel.")
    print("      Rollback backup:", backup)

    if not args.no_start:
        print()
        print("Starting ULTRON...")
        start_ultron(root)

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        raise
    except Exception as exc:
        print()
        print("[FAILED]", exc)
        raise SystemExit(1)
