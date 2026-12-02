import os
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import json
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_GIT_URL = "https://github.com/novhun/crosspanel.git"
REPO_HTML_URL = "https://github.com/novhun/crosspanel"
REPO_API_COMMITS = "https://api.github.com/repos/novhun/crosspanel/commits"
REPO_ZIP_TEMPLATE = "https://github.com/novhun/crosspanel/archive/refs/heads/{branch}.zip"

PRESERVE_PATHS = {
    ".env",
    ".git",
    "data",
    "backend/venv",
    "backend/data",
    "backend/crosspanel.db",
    "frontend/node_modules",
}


def _root_dir() -> Path:
    return Path(__file__).resolve().parents[3]


def _run(cmd: List[str], cwd: Path, timeout: float = 60.0) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, timeout=timeout)


class UpdateService:
    @classmethod
    def check_for_updates(cls) -> Dict[str, Any]:
        root = _root_dir()
        is_git = (root / ".git").is_dir() and shutil.which("git") is not None

        if is_git:
            branch_res = _run(["git", "rev-parse", "--abbrev-ref", "HEAD"], root, timeout=5)
            branch = branch_res.stdout.strip() if branch_res.returncode == 0 and branch_res.stdout.strip() else "master"
            if branch == "HEAD":
                branch = "master"

            local_res = _run(["git", "rev-parse", "--short", "HEAD"], root, timeout=5)
            local_commit = local_res.stdout.strip() if local_res.returncode == 0 else "unknown"

            # Query remote repository
            fetch_res = _run(["git", "fetch", REPO_GIT_URL, branch], root, timeout=20)
            if fetch_res.returncode == 0:
                rem_res = _run(["git", "rev-parse", "--short", "FETCH_HEAD"], root, timeout=5)
                remote_commit = rem_res.stdout.strip() if rem_res.returncode == 0 else "unknown"

                cnt_res = _run(["git", "rev-list", "--count", "HEAD..FETCH_HEAD"], root, timeout=5)
                commits_behind = int(cnt_res.stdout.strip()) if cnt_res.returncode == 0 and cnt_res.stdout.strip().isdigit() else 0

                msg_res = _run(["git", "log", "-1", "--pretty=%s", "FETCH_HEAD"], root, timeout=5)
                latest_msg = msg_res.stdout.strip() if msg_res.returncode == 0 else ""

                return {
                    "success": True,
                    "method": "git",
                    "repo_url": REPO_GIT_URL,
                    "branch": branch,
                    "local_commit": local_commit,
                    "remote_commit": remote_commit,
                    "commits_behind": commits_behind,
                    "update_available": commits_behind > 0,
                    "latest_message": latest_msg,
                }

            # Fallback to ls-remote if fetch failed
            ls_res = _run(["git", "ls-remote", REPO_GIT_URL, f"refs/heads/{branch}"], root, timeout=15)
            if ls_res.returncode == 0 and ls_res.stdout.strip():
                full_sha = ls_res.stdout.strip().split()[0]
                remote_short = full_sha[:7]
                return {
                    "success": True,
                    "method": "git-ls-remote",
                    "repo_url": REPO_GIT_URL,
                    "branch": branch,
                    "local_commit": local_commit,
                    "remote_commit": remote_short,
                    "commits_behind": 1 if local_commit != remote_short else 0,
                    "update_available": local_commit != remote_short,
                    "latest_message": "",
                }

            return {
                "success": False,
                "method": "git",
                "repo_url": REPO_GIT_URL,
                "branch": branch,
                "local_commit": local_commit,
                "remote_commit": "unreachable",
                "commits_behind": 0,
                "update_available": False,
                "error": (fetch_res.stderr or ls_res.stderr).strip() or "Could not reach remote repository",
            }

        # Non-git installation: check GitHub API
        for branch in ("master", "main"):
            try:
                req = urllib.request.Request(
                    f"{REPO_API_COMMITS}/{branch}",
                    headers={"User-Agent": "CrossPanel-Updater/1.0", "Accept": "application/vnd.github+json"},
                )
                with urllib.request.urlopen(req, timeout=10) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    sha = (data.get("sha") or "")[:7]
                    msg = ((data.get("commit") or {}).get("message") or "").splitlines()[0]
                    return {
                        "success": True,
                        "method": "github-zip",
                        "repo_url": REPO_GIT_URL,
                        "branch": branch,
                        "local_commit": "zip-install",
                        "remote_commit": sha,
                        "commits_behind": 1,
                        "update_available": True,
                        "latest_message": msg,
                    }
            except Exception:
                continue

        return {
            "success": False,
            "method": "github-zip",
            "repo_url": REPO_GIT_URL,
            "update_available": False,
            "error": "Unable to reach GitHub API to check for updates.",
        }

    @classmethod
    def _download_and_extract_zip(cls, root: Path, branch: str = "master") -> Dict[str, Any]:
        branches = [branch, "main" if branch == "master" else "master"]
        with tempfile.TemporaryDirectory() as tmpdir:
            zip_path = Path(tmpdir) / "crosspanel.zip"
            downloaded_branch: Optional[str] = None
            last_err = ""
            for br in branches:
                url = REPO_ZIP_TEMPLATE.format(branch=br)
                try:
                    req = urllib.request.Request(url, headers={"User-Agent": "CrossPanel-Updater/1.0"})
                    with urllib.request.urlopen(req, timeout=45) as resp:
                        zip_path.write_bytes(resp.read())
                    downloaded_branch = br
                    break
                except Exception as e:
                    last_err = str(e)

            if not downloaded_branch:
                return {"success": False, "error": f"Failed to download update archive: {last_err}"}

            extract_dir = Path(tmpdir) / "extracted"
            with zipfile.ZipFile(zip_path, "r") as zf:
                zf.extractall(extract_dir)

            subdirs = [d for d in extract_dir.iterdir() if d.is_dir()]
            if not subdirs:
                return {"success": False, "error": "Downloaded archive is empty."}
            src_root = subdirs[0]

            copied = 0
            for item in src_root.rglob("*"):
                rel = item.relative_to(src_root).as_posix()
                if any(rel == p or rel.startswith(p + "/") for p in PRESERVE_PATHS) or rel.endswith(".db"):
                    continue
                dest = root / rel
                if item.is_dir():
                    dest.mkdir(parents=True, exist_ok=True)
                else:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(item, dest)
                    copied += 1

            return {
                "success": True,
                "branch": downloaded_branch,
                "files_updated": copied,
                "source": REPO_ZIP_TEMPLATE.format(branch=downloaded_branch),
            }

    @classmethod
    def apply_update(cls, skip_git: bool = False, skip_build: bool = False) -> Dict[str, Any]:
        from app.services.task_queue import TaskQueueManager

        task_id = TaskQueueManager.create_task("Download & Update CrossPanel", category="update")
        root = _root_dir()
        backend_dir = root / "backend"
        frontend_dir = root / "frontend"
        steps: List[Dict[str, Any]] = []

        if not skip_git:
            is_git = (root / ".git").is_dir() and shutil.which("git") is not None
            if is_git:
                branch_res = _run(["git", "rev-parse", "--abbrev-ref", "HEAD"], root, timeout=5)
                branch = branch_res.stdout.strip() if branch_res.returncode == 0 and branch_res.stdout.strip() else "master"
                if branch == "HEAD":
                    branch = "master"

                TaskQueueManager.append_log(task_id, f"Pulling latest commits from {REPO_GIT_URL} ({branch})...")
                pull_res = _run(["git", "pull", "--ff-only", REPO_GIT_URL, branch], root, timeout=60)
                out_txt = (pull_res.stdout or pull_res.stderr).strip()
                TaskQueueManager.append_log(task_id, out_txt)
                if pull_res.returncode == 0:
                    steps.append({"step": f"Git pull ({REPO_GIT_URL} {branch})", "success": True, "output": pull_res.stdout.strip()})
                else:
                    steps.append({"step": f"Git pull ({REPO_GIT_URL} {branch})", "success": False, "output": out_txt})
            else:
                TaskQueueManager.append_log(task_id, f"Downloading archive from {REPO_GIT_URL}...")
                zip_res = cls._download_and_extract_zip(root)
                TaskQueueManager.append_log(task_id, str(zip_res.get("source") or zip_res.get("error", "")))
                steps.append({
                    "step": "Download & extract archive from GitHub",
                    "success": bool(zip_res.get("success")),
                    "output": zip_res.get("source") or zip_res.get("error", ""),
                })

        # Sync backend Python requirements
        py_exe = str(backend_dir / "venv" / ("Scripts/python.exe" if platform.system() == "Windows" else "bin/python"))
        if not os.path.isfile(py_exe):
            py_exe = sys.executable
        if (backend_dir / "requirements.txt").is_file():
            TaskQueueManager.append_log(task_id, "Syncing backend Python requirements...")
            pip_res = _run([py_exe, "-m", "pip", "install", "-r", "requirements.txt"], backend_dir, timeout=180)
            TaskQueueManager.append_log(task_id, (pip_res.stdout or pip_res.stderr).strip()[-300:])
            steps.append({
                "step": "Install backend Python dependencies",
                "success": pip_res.returncode == 0,
                "output": (pip_res.stdout or pip_res.stderr).strip()[-300:],
            })

        # Sync frontend npm dependencies & build
        npm_cmd = shutil.which("npm.cmd" if platform.system() == "Windows" else "npm")
        if frontend_dir.is_dir() and npm_cmd:
            TaskQueueManager.append_log(task_id, "Installing frontend npm dependencies...")
            ni_res = _run([npm_cmd, "install", "--legacy-peer-deps"], frontend_dir, timeout=240)
            steps.append({
                "step": "Install frontend npm dependencies",
                "success": ni_res.returncode == 0,
                "output": (ni_res.stdout or ni_res.stderr).strip()[-300:],
            })
            if not skip_build:
                TaskQueueManager.append_log(task_id, "Building frontend production bundle...")
                nb_res = _run([npm_cmd, "run", "build"], frontend_dir, timeout=240)
                TaskQueueManager.append_log(task_id, (nb_res.stdout or nb_res.stderr).strip()[-300:])
                steps.append({
                    "step": "Build frontend production bundle",
                    "success": nb_res.returncode == 0,
                    "output": (nb_res.stdout or nb_res.stderr).strip()[-300:],
                })

        # Re-sync global csp CLI
        try:
            from app.services.CLI.installer import install_cli_global
            cli_paths = install_cli_global()
            steps.append({"step": "Sync global csp CLI", "success": True, "output": ", ".join(cli_paths)})
            TaskQueueManager.append_log(task_id, f"Synced csp CLI: {', '.join(cli_paths)}")
        except Exception as e:
            steps.append({"step": "Sync global csp CLI", "success": False, "output": str(e)})
            TaskQueueManager.append_log(task_id, f"csp CLI sync error: {e}")

        overall = all(s["success"] for s in steps) if steps else True
        msg = "CrossPanel updated successfully." if overall else "Update completed with warnings; check step outputs."
        TaskQueueManager.complete_task(task_id, success=overall, message=msg)
        return {
            "success": overall,
            "task_id": task_id,
            "repo_url": REPO_GIT_URL,
            "steps": steps,
            "message": msg,
        }
