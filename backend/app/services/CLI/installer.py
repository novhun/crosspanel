import os
import platform
import shutil
import stat
import sys
from pathlib import Path
from typing import List


def _backend_dir() -> Path:
    return Path(__file__).resolve().parents[3]


def _python_exe() -> str:
    backend_dir = _backend_dir()
    if platform.system() == "Windows":
        venv_py = backend_dir / "venv" / "Scripts" / "python.exe"
    else:
        venv_py = backend_dir / "venv" / "bin" / "python"
    if venv_py.exists():
        return str(venv_py)
    return sys.executable


def _posix_shim_content(backend_dir: Path, python_exe: str) -> str:
    return (
        "#!/usr/bin/env bash\n"
        f'export PYTHONPATH="{backend_dir}"\n'
        f'exec "{python_exe}" -m app.services.CLI.csp "$@"\n'
    )


def _windows_shim_content(backend_dir: Path, python_exe: str) -> str:
    return (
        "@echo off\r\n"
        f'set "PYTHONPATH={backend_dir}"\r\n'
        f'"{python_exe}" -m app.services.CLI.csp %*\r\n'
    )


def get_cli_bin_dirs() -> List[str]:
    """Returns directories where the `csp` executable shim is installed."""
    backend_dir = _backend_dir()
    dirs: List[str] = []
    if platform.system() == "Windows":
        dirs.append(str(backend_dir / "venv" / "Scripts"))
        dirs.append(str(Path.home() / ".crosspanel" / "bin"))
    else:
        dirs.append(str(backend_dir / "venv" / "bin"))
        dirs.append(str(Path.home() / ".local" / "bin"))
        for sys_bin in ("/opt/homebrew/bin", "/usr/local/bin"):
            if os.path.isdir(sys_bin):
                dirs.append(sys_bin)
    return dirs


def _write_executable(path: Path, content: str) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        if platform.system() != "Windows":
            mode = path.stat().st_mode
            path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        return True
    except Exception:
        return False


def install_cli_global() -> List[str]:
    """
    Installs the `csp` CLI launcher across the active Python venv and
    OS user/system PATH directories so `csp` works from any terminal.
    Returns list of installed launcher paths.
    """
    backend_dir = _backend_dir()
    python_exe = _python_exe()
    installed: List[str] = []

    if platform.system() == "Windows":
        shim = _windows_shim_content(backend_dir, python_exe)
        candidates = [
            backend_dir / "venv" / "Scripts" / "csp.cmd",
            Path.home() / ".crosspanel" / "bin" / "csp.cmd",
        ]
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            candidates.append(Path(local_app) / "Microsoft" / "WindowsApps" / "csp.cmd")
        for target in candidates:
            if target.parent.exists() or target.parent == Path.home() / ".crosspanel" / "bin":
                if _write_executable(target, shim):
                    installed.append(str(target))
    else:
        shim = _posix_shim_content(backend_dir, python_exe)
        candidates = [
            backend_dir / "venv" / "bin" / "csp",
            Path.home() / ".local" / "bin" / "csp",
        ]
        for sys_dir in ("/opt/homebrew/bin", "/usr/local/bin"):
            if os.path.isdir(sys_dir) and os.access(sys_dir, os.W_OK):
                candidates.append(Path(sys_dir) / "csp")

        for target in candidates:
            if _write_executable(target, shim):
                installed.append(str(target))

    return installed


if __name__ == "__main__":
    paths = install_cli_global()
    print("Installed csp CLI to:", paths)
