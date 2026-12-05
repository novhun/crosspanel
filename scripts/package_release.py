#!/usr/bin/env python3
"""
CrossPanel Production Release Packager (Linux, macOS, Windows).

Assembles clean, production-ready CrossPanel distribution archives for any OS
(works cross-platform from Windows, macOS, or Linux using Python stdlib only):
  - Backend FastAPI app + requirements.txt
  - Pre-built production frontend bundle (copied to both frontend/.output/public
    or frontend/dist AND backend/static for zero-Node single-port production serving)
  - Native desktop launcher (desktop.py + icons)
  - OS-specific production start scripts (start-panel / start-desktop)
  - LF line endings & +x executable bits enforced on all .sh files in tar/zip
  - Version feature history, RELEASE_INFO.json, SHA256SUMS.txt, release-manifest.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tarfile
import zipfile
from pathlib import Path
from typing import List, Tuple


EXCLUDE_DIRS = {
    ".git",
    ".github",
    ".vscode",
    ".idea",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    "node_modules",
    "venv",
    ".venv",
    "data",
    "release_dist",
}

EXCLUDE_FILE_SUFFIXES = (".pyc", ".pyo", ".db", ".sqlite", ".sqlite3", ".log")
EXCLUDE_FILES = {".env", ".DS_Store", "Thumbs.db"}

DEFAULT_ARCH_BY_OS = {
    "linux": "x64",
    "macos": "arm64",
    "windows": "x64",
}


def detect_repo_version(root: Path) -> str:
    cfg = root / "backend" / "app" / "core" / "config.py"
    if cfg.is_file():
        m = re.search(r'(?m)^\s*VERSION:\s*str\s*=\s*"([^"]+)"', cfg.read_text(encoding="utf-8", errors="replace"))
        if m:
            return m.group(1).strip()
    return "1.0.0"


def detect_git_commit(root: Path) -> str:
    try:
        res = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=5,
        )
        if res.returncode == 0:
            return res.stdout.strip()
    except Exception:
        pass
    return ""


def copy_tree_filtered(src: Path, dst: Path) -> None:
    if not src.exists():
        return
    for root, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS]
        rel = Path(root).relative_to(src)
        target_dir = dst / rel
        target_dir.mkdir(parents=True, exist_ok=True)
        for fname in files:
            if fname in EXCLUDE_FILES or fname.endswith(EXCLUDE_FILE_SUFFIXES):
                continue
            sfile = Path(root) / fname
            dfile = target_dir / fname
            shutil.copy2(sfile, dfile)


def resolve_built_frontend_dir(root: Path) -> Path | None:
    candidates = [
        root / "frontend" / ".output" / "public",
        root / "frontend" / "dist" / "client",
        root / "frontend" / "dist",
    ]
    for cand in candidates:
        if not cand.is_dir():
            continue
        if (cand / "index.html").is_file():
            return cand
        assets = cand / "assets"
        if assets.is_dir() and any(
            f.name.startswith("index-") and f.name.endswith(".js")
            for f in assets.iterdir()
            if f.is_file()
        ):
            return cand
    return None


def write_text_file(path: Path, content: str, executable: bool = False, crlf: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = content.replace("\r\n", "\n")
    if crlf:
        text = text.replace("\n", "\r\n")
    path.write_bytes(text.encode("utf-8"))
    if executable and os.name != "nt":
        mode = path.stat().st_mode
        path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def normalize_unix_shell_scripts(stage_root: Path) -> None:
    """Convert all .sh scripts in stage_root to LF so Linux/macOS bundles built on Windows run cleanly."""
    for sh in stage_root.rglob("*.sh"):
        try:
            raw = sh.read_bytes()
            fixed = raw.replace(b"\r\n", b"\n")
            if fixed != raw:
                sh.write_bytes(fixed)
            if os.name != "nt":
                mode = sh.stat().st_mode
                sh.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        except Exception:
            pass


def create_production_launchers(stage: Path, target_os: str) -> None:
    """Write ready-to-run production launchers for single-port panel and desktop app."""
    if target_os == "windows":
        write_text_file(
            stage / "start-panel.cmd",
            """@echo off
setlocal enabledelayedexpansion
title CrossPanel Production Server
cd /d "%~dp0"

set "PORT=%CROSSPANEL_PORT%"
if "%PORT%"=="" set "PORT=8000"

if not exist "backend\\venv\\Scripts\\python.exe" (
    echo [INFO] Creating Python virtual environment and installing dependencies...
    where python >nul 2>&1
    if errorlevel 1 (
        echo [ERROR] Python 3.10+ is required. Run run.cmd for automatic setup or install Python from python.org.
        pause
        exit /b 1
    )
    python -m venv backend\\venv
    backend\\venv\\Scripts\\python.exe -m pip install --upgrade pip
    backend\\venv\\Scripts\\python.exe -m pip install -r backend\\requirements.txt
)

echo ====================================================
echo  CrossPanel Production Panel: http://127.0.0.1:%PORT%
echo  API Docs:                    http://127.0.0.1:%PORT%/docs
echo ====================================================
cd /d "%~dp0backend"
"venv\\Scripts\\python.exe" -m uvicorn app.main:app --host 0.0.0.0 --port %PORT%
""",
            crlf=True,
        )
        write_text_file(
            stage / "start-desktop.cmd",
            """@echo off
setlocal
cd /d "%~dp0"
call "%~dp0desktop.cmd" %*
""",
            crlf=True,
        )
    else:
        write_text_file(
            stage / "start-panel.sh",
            """#!/usr/bin/env bash
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PORT="${CROSSPANEL_PORT:-8000}"

if [ ! -x "$ROOT_DIR/backend/venv/bin/python" ]; then
  echo "[INFO] Setting up Python virtual environment..."
  PY_BIN="$(command -v python3 || command -v python || true)"
  if [ -z "$PY_BIN" ]; then
    echo "[ERROR] Python 3.10+ is required. Run ./run.sh for automatic installation."
    exit 1
  fi
  "$PY_BIN" -m venv "$ROOT_DIR/backend/venv"
  "$ROOT_DIR/backend/venv/bin/python" -m pip install --upgrade pip
  "$ROOT_DIR/backend/venv/bin/python" -m pip install -r "$ROOT_DIR/backend/requirements.txt"
fi

echo "===================================================="
echo " CrossPanel Production Panel: http://127.0.0.1:${PORT}"
echo " API Docs:                    http://127.0.0.1:${PORT}/docs"
echo "===================================================="
cd "$ROOT_DIR/backend"
exec "$ROOT_DIR/backend/venv/bin/python" -m uvicorn app.main:app --host 0.0.0.0 --port "$PORT"
""",
            executable=True,
        )
        write_text_file(
            stage / "start-desktop.sh",
            """#!/usr/bin/env bash
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "$ROOT_DIR/desktop.sh" "$@"
""",
            executable=True,
        )


def make_zip(src_dir: Path, out_zip: Path) -> None:
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for item in sorted(src_dir.rglob("*")):
            if item.is_dir():
                continue
            arcname = item.relative_to(src_dir.parent).as_posix()
            info = zipfile.ZipInfo.from_file(item, arcname)
            info.compress_type = zipfile.ZIP_DEFLATED
            if arcname.endswith(".sh"):
                # Ensure Unix +x permission bits even when packaged from Windows
                info.external_attr = (0o100755 & 0xFFFF) << 16
            zf.writestr(info, item.read_bytes())


def _tar_exec_filter(tarinfo: tarfile.TarInfo) -> tarfile.TarInfo:
    if tarinfo.isfile() and tarinfo.name.endswith(".sh"):
        tarinfo.mode = 0o755
    return tarinfo


def make_tar_gz(src_dir: Path, out_tar: Path) -> None:
    out_tar.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(out_tar, "w:gz") as tf:
        tf.add(src_dir, arcname=src_dir.name, filter=_tar_exec_filter)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def write_checksums_and_manifest(out_dir: Path, version: str, commit: str) -> None:
    ver = version.lstrip("v")
    archives = sorted(
        p for p in out_dir.iterdir()
        if p.is_file() and p.name.startswith("crosspanel-") and (p.name.endswith(".zip") or p.name.endswith(".tar.gz"))
    )
    if not archives:
        return

    sums_lines: List[str] = []
    assets = []
    for p in archives:
        digest = sha256_file(p)
        sums_lines.append(f"{digest}  {p.name}")
        m = re.match(r"crosspanel-v([0-9]+\.[0-9]+\.[0-9]+)-([a-z0-9]+)-([a-z0-9]+)\.(tar\.gz|zip)$", p.name)
        assets.append({
            "name": p.name,
            "os": m.group(2) if m else "unknown",
            "arch": m.group(3) if m else "unknown",
            "format": m.group(4) if m else p.suffix.lstrip("."),
            "size": p.stat().st_size,
            "sha256": digest,
        })

    write_text_file(out_dir / "SHA256SUMS.txt", "\n".join(sums_lines) + "\n")
    manifest = {
        "name": "CrossPanel",
        "version": ver,
        "tag": f"v{ver}",
        "commit": commit,
        "released_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "assets": assets,
    }
    write_text_file(out_dir / "release-manifest.json", json.dumps(manifest, indent=2) + "\n")
    print(f"[MANIFEST] Wrote SHA256SUMS.txt & release-manifest.json ({len(assets)} asset(s))")


def package_release(
    root: Path,
    version: str,
    target_os: str,
    arch: str,
    out_dir: Path,
    commit: str = "",
) -> List[Path]:
    ver = version.lstrip("v")
    bundle_name = f"crosspanel-v{ver}-{target_os}-{arch}"
    stage_root = out_dir / "_stage" / bundle_name
    if stage_root.exists():
        shutil.rmtree(stage_root)
    stage_root.mkdir(parents=True, exist_ok=True)

    # 1. Backend source & requirements
    copy_tree_filtered(root / "backend" / "app", stage_root / "backend" / "app")
    for fname in ("requirements.txt", "run.sh", "run.cmd", "Dockerfile"):
        src = root / "backend" / fname
        if src.is_file():
            shutil.copy2(src, stage_root / "backend" / fname)

    # 2. Pre-built frontend production assets (served by FastAPI on port 8000 with zero Node required)
    built_fe = resolve_built_frontend_dir(root)
    if built_fe is not None:
        rel_fe = built_fe.relative_to(root)
        copy_tree_filtered(built_fe, stage_root / rel_fe)
        copy_tree_filtered(built_fe, stage_root / "backend" / "static")
    else:
        print("[WARN] Pre-built frontend assets not found; bundle will include frontend source only.")

    # Include lightweight frontend source (excluding node_modules) so `build.sh` / updates can also rebuild locally
    if (root / "frontend").is_dir():
        for fname in ("package.json", "vite.config.ts", "tsconfig.json", "index.html", "run.sh", "run.cmd", "Dockerfile"):
            src = root / "frontend" / fname
            if src.is_file():
                (stage_root / "frontend").mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, stage_root / "frontend" / fname)
        for sub in ("src", "public"):
            if (root / "frontend" / sub).is_dir():
                copy_tree_filtered(root / "frontend" / sub, stage_root / "frontend" / sub)

    # 3. Root launchers, desktop app, scripts, docs, release history
    root_files = [
        "desktop.py",
        "desktop.sh",
        "desktop.cmd",
        "run.sh",
        "run.cmd",
        "build.sh",
        "build.cmd",
        "deploy.sh",
        "deploy.cmd",
        "version.sh",
        "version.cmd",
        "requirements.txt",
        "docker-compose.yml",
        ".env.example",
        "icon.ico",
        "icon.png",
        "README.md",
    ]
    for fname in root_files:
        src = root / fname
        if src.is_file():
            shutil.copy2(src, stage_root / fname)

    if (root / "scripts").is_dir():
        copy_tree_filtered(root / "scripts", stage_root / "scripts")
    if (root / "version_feature").is_dir():
        copy_tree_filtered(root / "version_feature", stage_root / "version_feature")

    # 4. Production start launchers & RELEASE_INFO.json
    create_production_launchers(stage_root, target_os)
    normalize_unix_shell_scripts(stage_root)

    release_info = {
        "name": "CrossPanel",
        "version": ver,
        "tag": f"v{ver}",
        "os": target_os,
        "arch": arch,
        "commit": commit,
        "built_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "prebuilt_frontend": built_fe is not None,
    }
    write_text_file(stage_root / "RELEASE_INFO.json", json.dumps(release_info, indent=2) + "\n")

    # 5. Archive according to target OS
    produced: List[Path] = []
    if target_os == "windows":
        zip_path = out_dir / f"{bundle_name}.zip"
        make_zip(stage_root, zip_path)
        produced.append(zip_path)
    elif target_os == "macos":
        tar_path = out_dir / f"{bundle_name}.tar.gz"
        zip_path = out_dir / f"{bundle_name}.zip"
        make_tar_gz(stage_root, tar_path)
        make_zip(stage_root, zip_path)
        produced.extend([tar_path, zip_path])
    else:
        tar_path = out_dir / f"{bundle_name}.tar.gz"
        make_tar_gz(stage_root, tar_path)
        produced.append(tar_path)

    # Clean staging directory
    shutil.rmtree(out_dir / "_stage", ignore_errors=True)

    for artifact in produced:
        print(f"[PACKAGED] {artifact.name} ({artifact.stat().st_size:,} bytes) sha256={sha256_file(artifact)[:16]}...")
    return produced


def main() -> int:
    parser = argparse.ArgumentParser(description="Package CrossPanel production release bundle(s).")
    parser.add_argument("--root", default=".", help="Repository root")
    parser.add_argument("--version", default="", help="Release version (defaults to backend/app/core/config.py)")
    parser.add_argument(
        "--os",
        dest="target_os",
        default="all",
        choices=["all", "linux", "macos", "windows"],
        help="Target OS to package (default: all)",
    )
    parser.add_argument("--arch", default="", help="Target architecture (defaults per OS: linux=x64, macos=arm64, windows=x64)")
    parser.add_argument("--out", default="release_dist", help="Output directory")
    parser.add_argument("--commit", default="", help="Git commit SHA (auto-detected if omitted)")
    parser.add_argument("--manifest", action="store_true", help="Also generate SHA256SUMS.txt & release-manifest.json")
    args = parser.parse_args()

    root = Path(args.root).resolve()
    out_dir = Path(args.out).resolve()
    version = args.version.strip() or detect_repo_version(root)
    commit = args.commit.strip() or detect_git_commit(root)

    targets: List[Tuple[str, str]]
    if args.target_os == "all":
        targets = [("linux", "x64"), ("macos", "arm64"), ("windows", "x64")]
    else:
        arch = args.arch.strip() or DEFAULT_ARCH_BY_OS[args.target_os]
        targets = [(args.target_os, arch)]

    for os_name, arch_name in targets:
        package_release(
            root=root,
            version=version,
            target_os=os_name,
            arch=arch_name,
            out_dir=out_dir,
            commit=commit,
        )

    if args.manifest or args.target_os == "all":
        write_checksums_and_manifest(out_dir, version, commit)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
