import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.core.config import settings

REPO_OWNER = os.getenv("CROSSPANEL_REPO_OWNER", "novhun")
REPO_NAME = os.getenv("CROSSPANEL_REPO_NAME", "crosspanel")
REPO_GIT_URL = f"https://github.com/{REPO_OWNER}/{REPO_NAME}.git"
REPO_HTML_URL = f"https://github.com/{REPO_OWNER}/{REPO_NAME}"
REPO_RELEASES_HTML_URL = f"{REPO_HTML_URL}/releases"
REPO_API_BASE = f"https://api.github.com/repos/{REPO_OWNER}/{REPO_NAME}"
REPO_API_COMMITS = f"{REPO_API_BASE}/commits"
REPO_API_RELEASES = f"{REPO_API_BASE}/releases"
REPO_API_TAGS = f"{REPO_API_BASE}/tags"
REPO_ZIP_TEMPLATE = f"https://github.com/{REPO_OWNER}/{REPO_NAME}/archive/refs/heads/{{branch}}.zip"
REPO_TAG_ZIP_TEMPLATE = f"https://github.com/{REPO_OWNER}/{REPO_NAME}/archive/refs/tags/{{tag}}.zip"

PRESERVE_PATHS = {
    ".env",
    ".git",
    "data",
    "backend/venv",
    "backend/data",
    "backend/crosspanel.db",
    "frontend/node_modules",
}

SEMVER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:[-+].*)?$")


def _root_dir() -> Path:
    return Path(__file__).resolve().parents[3]


def _run(cmd: List[str], cwd: Path, timeout: float = 60.0) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def _github_headers() -> Dict[str, str]:
    headers = {
        "User-Agent": f"CrossPanel-Updater/{settings.VERSION}",
        "Accept": "application/vnd.github+json",
    }
    token = os.getenv("GITHUB_TOKEN") or os.getenv("CROSSPANEL_GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token.strip()}"
    return headers


def _http_get_json(url: str, timeout: float = 12.0) -> Any:
    req = urllib.request.Request(url, headers=_github_headers())
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _http_download(url: str, dest: Path, timeout: float = 120.0) -> None:
    req = urllib.request.Request(url, headers=_github_headers())
    with urllib.request.urlopen(req, timeout=timeout) as resp, dest.open("wb") as out:
        shutil.copyfileobj(resp, out)


def _parse_semver(ver: Optional[str]) -> Optional[Tuple[int, int, int]]:
    if not ver:
        return None
    m = SEMVER_RE.match(ver.strip())
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)))


def _is_newer(candidate: Optional[str], current: Optional[str]) -> bool:
    c_tuple = _parse_semver(candidate)
    cur_tuple = _parse_semver(current)
    if not c_tuple or not cur_tuple:
        return False
    return c_tuple > cur_tuple


def _normalize_tag(tag: str) -> str:
    cleaned = tag.strip()
    if not cleaned:
        return ""
    if SEMVER_RE.match(cleaned) and not cleaned.startswith("v"):
        return f"v{cleaned}"
    return cleaned


def _detect_host_os_arch() -> Tuple[str, str]:
    sys_name = platform.system().lower()
    if sys_name == "windows":
        os_key = "windows"
    elif sys_name == "darwin":
        os_key = "macos"
    else:
        os_key = "linux"

    mach = platform.machine().lower()
    if mach in ("arm64", "aarch64"):
        arch_key = "arm64"
    else:
        arch_key = "x64"
    return os_key, arch_key


def _read_disk_version(root: Path) -> str:
    cfg = root / "backend" / "app" / "core" / "config.py"
    try:
        if cfg.is_file():
            text = cfg.read_text(encoding="utf-8", errors="replace")
            m = re.search(r'(?m)^\s*VERSION:\s*str\s*=\s*"([^"]+)"', text)
            if m:
                return m.group(1).strip()
    except Exception:
        pass
    return settings.VERSION


def _match_os_asset(assets: List[Dict[str, Any]], os_key: str, arch_key: str) -> Optional[Dict[str, Any]]:
    """Find the best pre-built CrossPanel bundle asset for the current OS & arch."""
    candidates: List[Tuple[int, Dict[str, Any]]] = []
    for asset in assets:
        name = str(asset.get("name") or "")
        low = name.lower()
        if not low.startswith("crosspanel-"):
            continue
        if not (low.endswith(".zip") or low.endswith(".tar.gz")):
            continue
        if f"-{os_key}-" not in low:
            continue
        score = 10
        if f"-{arch_key}." in low:
            score += 20
        if os_key == "windows" and low.endswith(".zip"):
            score += 5
        elif os_key != "windows" and low.endswith(".tar.gz"):
            score += 5
        candidates.append((score, asset))
    if not candidates:
        return None
    candidates.sort(key=lambda pair: pair[0], reverse=True)
    return candidates[0][1]


def _safe_copy_tree(src_root: Path, dest_root: Path) -> int:
    copied = 0
    for item in src_root.rglob("*"):
        rel = item.relative_to(src_root).as_posix()
        if any(rel == p or rel.startswith(p + "/") for p in PRESERVE_PATHS) or rel.endswith(".db"):
            continue
        dest = dest_root / rel
        if item.is_dir():
            dest.mkdir(parents=True, exist_ok=True)
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, dest)
            copied += 1
    return copied


def _safe_extract_archive(archive_path: Path, extract_dir: Path) -> Path:
    """Safely extract .zip or .tar.gz with path-traversal protection and return root folder."""
    extract_dir.mkdir(parents=True, exist_ok=True)
    extract_real = extract_dir.resolve()
    name_low = archive_path.name.lower()

    if name_low.endswith(".zip"):
        with zipfile.ZipFile(archive_path, "r") as zf:
            for member in zf.infolist():
                target = (extract_dir / member.filename).resolve()
                if not str(target).startswith(str(extract_real)):
                    raise ValueError(f"Unsafe zip entry blocked: {member.filename}")
            zf.extractall(extract_dir)
    elif name_low.endswith(".tar.gz") or name_low.endswith(".tgz"):
        with tarfile.open(archive_path, "r:gz") as tf:
            for member in tf.getmembers():
                target = (extract_dir / member.name).resolve()
                if not str(target).startswith(str(extract_real)):
                    raise ValueError(f"Unsafe tar entry blocked: {member.name}")
            tf.extractall(extract_dir)
    else:
        raise ValueError(f"Unsupported archive format: {archive_path.name}")

    subdirs = [d for d in extract_dir.iterdir() if d.is_dir()]
    if len(subdirs) == 1 and not any(f.is_file() for f in extract_dir.iterdir()):
        return subdirs[0]
    return extract_dir


def _verify_sha256_from_sums(archive_path: Path, sums_url: Optional[str]) -> Tuple[bool, str]:
    if not sums_url:
        return True, "No SHA256SUMS.txt attached; skipped checksum verification"
    try:
        req = urllib.request.Request(sums_url, headers=_github_headers())
        with urllib.request.urlopen(req, timeout=15) as resp:
            sums_text = resp.read().decode("utf-8", errors="replace")
    except Exception as e:
        return True, f"Checksum file fetch skipped: {e}"

    expected = None
    for line in sums_text.splitlines():
        parts = line.strip().split()
        if len(parts) >= 2 and parts[-1].lstrip("*") == archive_path.name:
            expected = parts[0].lower()
            break
    if not expected:
        return True, f"{archive_path.name} not listed in SHA256SUMS.txt"

    h = hashlib.sha256()
    with archive_path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    actual = h.hexdigest().lower()
    if actual != expected:
        return False, f"SHA256 mismatch for {archive_path.name}: expected {expected[:16]}..., got {actual[:16]}..."
    return True, f"SHA256 verified ({actual[:16]}...)"


def _has_prebuilt_frontend(root: Path) -> bool:
    for rel in ("frontend/.output/public", "frontend/dist/client", "frontend/dist", "backend/static"):
        d = root / rel
        if (d / "index.html").is_file():
            return True
        assets = d / "assets"
        if assets.is_dir() and any(f.name.startswith("index-") and f.name.endswith(".js") for f in assets.iterdir() if f.is_file()):
            return True
    return False


class UpdateService:
    @classmethod
    def list_releases(cls, limit: int = 15) -> Dict[str, Any]:
        """Fetch available GitHub Releases (with fallback to GitHub/git tags)."""
        root = _root_dir()
        current_version = _read_disk_version(root)
        os_key, arch_key = _detect_host_os_arch()
        releases: List[Dict[str, Any]] = []
        seen_tags = set()
        error_msg: Optional[str] = None

        # 1. Primary: GitHub Releases API
        try:
            raw_releases = _http_get_json(f"{REPO_API_RELEASES}?per_page={limit}", timeout=12.0)
            if isinstance(raw_releases, list):
                for rel in raw_releases:
                    if rel.get("draft"):
                        continue
                    tag = str(rel.get("tag_name") or "").strip()
                    if not tag or tag in seen_tags:
                        continue
                    seen_tags.add(tag)
                    ver = tag.lstrip("v")
                    raw_assets = rel.get("assets") or []
                    norm_assets = [
                        {
                            "name": a.get("name"),
                            "size": a.get("size", 0),
                            "download_url": a.get("browser_download_url"),
                        }
                        for a in raw_assets
                        if a.get("name") and a.get("browser_download_url")
                    ]
                    os_asset = _match_os_asset(norm_assets, os_key, arch_key)
                    sums_asset = next((a for a in norm_assets if a["name"] == "SHA256SUMS.txt"), None)

                    releases.append({
                        "tag": tag,
                        "version": ver,
                        "name": str(rel.get("name") or f"CrossPanel {tag}"),
                        "published_at": rel.get("published_at") or rel.get("created_at") or "",
                        "prerelease": bool(rel.get("prerelease", False)),
                        "html_url": rel.get("html_url") or f"{REPO_RELEASES_HTML_URL}/tag/{tag}",
                        "body": str(rel.get("body") or ""),
                        "is_current": ver == current_version,
                        "is_newer": _is_newer(ver, current_version),
                        "has_os_bundle": os_asset is not None,
                        "os_asset_name": os_asset["name"] if os_asset else None,
                        "os_asset_url": os_asset["download_url"] if os_asset else None,
                        "os_asset_size": os_asset["size"] if os_asset else 0,
                        "checksums_url": sums_asset["download_url"] if sums_asset else None,
                        "zipball_url": REPO_TAG_ZIP_TEMPLATE.format(tag=tag),
                        "assets": norm_assets,
                        "source": "github-release",
                    })
        except Exception as e:
            error_msg = str(e)

        # 2. Supplement / fallback: GitHub Tags API (catches tags without a Release object yet)
        if len(releases) < limit:
            try:
                raw_tags = _http_get_json(f"{REPO_API_TAGS}?per_page={limit}", timeout=10.0)
                if isinstance(raw_tags, list):
                    for t in raw_tags:
                        tag = str(t.get("name") or "").strip()
                        if not tag or tag in seen_tags or not _parse_semver(tag):
                            continue
                        seen_tags.add(tag)
                        ver = tag.lstrip("v")
                        releases.append({
                            "tag": tag,
                            "version": ver,
                            "name": f"Tag {tag}",
                            "published_at": "",
                            "prerelease": "-" in ver,
                            "html_url": f"{REPO_HTML_URL}/releases/tag/{tag}",
                            "body": "",
                            "is_current": ver == current_version,
                            "is_newer": _is_newer(ver, current_version),
                            "has_os_bundle": False,
                            "os_asset_name": None,
                            "os_asset_url": None,
                            "os_asset_size": 0,
                            "checksums_url": None,
                            "zipball_url": REPO_TAG_ZIP_TEMPLATE.format(tag=tag),
                            "assets": [],
                            "source": "github-tag",
                        })
            except Exception as e:
                if not error_msg:
                    error_msg = str(e)

        # 3. Offline / rate-limit fallback: git ls-remote --tags
        if not releases and shutil.which("git") is not None:
            ls_res = _run(["git", "ls-remote", "--tags", "--refs", REPO_GIT_URL], root, timeout=15)
            if ls_res.returncode == 0 and ls_res.stdout.strip():
                for line in ls_res.stdout.splitlines():
                    parts = line.strip().split()
                    if len(parts) < 2 or not parts[1].startswith("refs/tags/"):
                        continue
                    tag = parts[1][len("refs/tags/"):]
                    if tag in seen_tags or not _parse_semver(tag):
                        continue
                    seen_tags.add(tag)
                    ver = tag.lstrip("v")
                    releases.append({
                        "tag": tag,
                        "version": ver,
                        "name": f"Tag {tag}",
                        "published_at": "",
                        "prerelease": "-" in ver,
                        "html_url": f"{REPO_HTML_URL}/releases/tag/{tag}",
                        "body": "",
                        "is_current": ver == current_version,
                        "is_newer": _is_newer(ver, current_version),
                        "has_os_bundle": False,
                        "os_asset_name": None,
                        "os_asset_url": None,
                        "os_asset_size": 0,
                        "checksums_url": None,
                        "zipball_url": REPO_TAG_ZIP_TEMPLATE.format(tag=tag),
                        "assets": [],
                        "source": "git-tag",
                    })

        # Sort newest semver first (prefer GitHub Release over bare tag on equal version)
        releases.sort(
            key=lambda r: (
                _parse_semver(r["version"]) or (0, 0, 0),
                1 if r["source"] == "github-release" else 0,
            ),
            reverse=True,
        )
        releases = releases[:limit]

        stable = [r for r in releases if not r["prerelease"]]
        latest = stable[0] if stable else (releases[0] if releases else None)

        return {
            "success": True if (releases or error_msg is None) else False,
            "current_version": current_version,
            "running_version": settings.VERSION,
            "current_tag": f"v{current_version}",
            "host_os": os_key,
            "host_arch": arch_key,
            "repo_url": REPO_HTML_URL,
            "releases_url": REPO_RELEASES_HTML_URL,
            "latest_release": latest,
            "latest_version": latest["version"] if latest else None,
            "latest_tag": latest["tag"] if latest else None,
            "release_update_available": bool(latest and latest["is_newer"]),
            "releases": releases,
            "error": error_msg if not releases else None,
        }

    @classmethod
    def check_for_updates(cls) -> Dict[str, Any]:
        root = _root_dir()
        current_version = _read_disk_version(root)
        os_key, arch_key = _detect_host_os_arch()
        rel_info = cls.list_releases(limit=15)

        latest_release = rel_info.get("latest_release")
        latest_version = rel_info.get("latest_version")
        latest_tag = rel_info.get("latest_tag")
        release_update_available = bool(rel_info.get("release_update_available"))

        base_meta: Dict[str, Any] = {
            "current_version": current_version,
            "running_version": settings.VERSION,
            "current_tag": f"v{current_version}",
            "restart_required": current_version != settings.VERSION,
            "host_os": os_key,
            "host_arch": arch_key,
            "repo_url": REPO_GIT_URL,
            "releases_url": REPO_RELEASES_HTML_URL,
            "latest_release": latest_release,
            "latest_version": latest_version,
            "latest_tag": latest_tag,
            "release_update_available": release_update_available,
            "releases": rel_info.get("releases", []),
        }

        is_git = (root / ".git").is_dir() and shutil.which("git") is not None

        if is_git:
            branch_res = _run(["git", "rev-parse", "--abbrev-ref", "HEAD"], root, timeout=5)
            branch = branch_res.stdout.strip() if branch_res.returncode == 0 and branch_res.stdout.strip() else "master"
            if branch == "HEAD":
                branch = "master"

            local_res = _run(["git", "rev-parse", "--short", "HEAD"], root, timeout=5)
            local_commit = local_res.stdout.strip() if local_res.returncode == 0 else "unknown"

            fetch_res = _run(["git", "fetch", REPO_GIT_URL, branch], root, timeout=20)
            if fetch_res.returncode == 0:
                rem_res = _run(["git", "rev-parse", "--short", "FETCH_HEAD"], root, timeout=5)
                remote_commit = rem_res.stdout.strip() if rem_res.returncode == 0 else "unknown"

                cnt_res = _run(["git", "rev-list", "--count", "HEAD..FETCH_HEAD"], root, timeout=5)
                commits_behind = int(cnt_res.stdout.strip()) if cnt_res.returncode == 0 and cnt_res.stdout.strip().isdigit() else 0

                msg_res = _run(["git", "log", "-1", "--pretty=%s", "FETCH_HEAD"], root, timeout=5)
                latest_msg = msg_res.stdout.strip() if msg_res.returncode == 0 else ""

                return {
                    **base_meta,
                    "success": True,
                    "method": "release+git" if latest_release else "git",
                    "branch": branch,
                    "local_commit": local_commit,
                    "remote_commit": remote_commit,
                    "commits_behind": commits_behind,
                    "update_available": release_update_available or (commits_behind > 0),
                    "latest_message": latest_msg,
                }

            ls_res = _run(["git", "ls-remote", REPO_GIT_URL, f"refs/heads/{branch}"], root, timeout=15)
            if ls_res.returncode == 0 and ls_res.stdout.strip():
                full_sha = ls_res.stdout.strip().split()[0]
                remote_short = full_sha[:7]
                return {
                    **base_meta,
                    "success": True,
                    "method": "release+git-ls-remote" if latest_release else "git-ls-remote",
                    "branch": branch,
                    "local_commit": local_commit,
                    "remote_commit": remote_short,
                    "commits_behind": 1 if local_commit != remote_short else 0,
                    "update_available": release_update_available or (local_commit != remote_short),
                    "latest_message": "",
                }

            # If git unreachable but GitHub releases succeeded, still return success!
            if latest_release:
                return {
                    **base_meta,
                    "success": True,
                    "method": "github-release",
                    "branch": branch,
                    "local_commit": local_commit,
                    "remote_commit": latest_tag,
                    "commits_behind": 0,
                    "update_available": release_update_available,
                    "latest_message": latest_release.get("name", ""),
                }

            return {
                **base_meta,
                "success": False,
                "method": "git",
                "branch": branch,
                "local_commit": local_commit,
                "remote_commit": "unreachable",
                "commits_behind": 0,
                "update_available": False,
                "error": (fetch_res.stderr or ls_res.stderr).strip() or rel_info.get("error") or "Could not reach remote repository",
            }

        # Non-git installation: prefer GitHub Releases if available, else check branch HEAD
        if latest_release:
            return {
                **base_meta,
                "success": True,
                "method": "github-release",
                "branch": "release",
                "local_commit": f"v{current_version}",
                "remote_commit": latest_tag,
                "commits_behind": 1 if release_update_available else 0,
                "update_available": release_update_available,
                "latest_message": latest_release.get("name") or f"Release {latest_tag}",
            }

        for branch in ("master", "main"):
            try:
                data = _http_get_json(f"{REPO_API_COMMITS}/{branch}", timeout=10.0)
                sha = (data.get("sha") or "")[:7]
                msg = ((data.get("commit") or {}).get("message") or "").splitlines()[0]
                return {
                    **base_meta,
                    "success": True,
                    "method": "github-zip",
                    "branch": branch,
                    "local_commit": f"v{current_version}",
                    "remote_commit": sha,
                    "commits_behind": 1,
                    "update_available": True,
                    "latest_message": msg,
                }
            except Exception:
                continue

        return {
            **base_meta,
            "success": False,
            "method": "github-release",
            "update_available": False,
            "error": rel_info.get("error") or "Unable to reach GitHub API to check for updates.",
        }

    @classmethod
    def _install_from_release_tag(cls, root: Path, tag: str, task_id: str) -> Dict[str, Any]:
        """Download and install CrossPanel from a GitHub Release tag (OS bundle preferred, tag zip fallback)."""
        from app.services.task_queue import TaskQueueManager

        norm_tag = _normalize_tag(tag)
        rel_info = cls.list_releases(limit=25)
        matched = next(
            (r for r in rel_info.get("releases", []) if r["tag"].lower() == norm_tag.lower() or r["version"] == norm_tag.lstrip("v")),
            None,
        )

        # Pick download URL: prefer pre-built OS production bundle, fall back to GitHub tag source zip
        download_candidates: List[Tuple[str, str, Optional[str], bool]] = []
        if matched and matched.get("os_asset_url"):
            download_candidates.append((
                matched["os_asset_name"] or f"crosspanel-{norm_tag}.zip",
                matched["os_asset_url"],
                matched.get("checksums_url"),
                True,
            ))
        download_candidates.append((
            f"crosspanel-{norm_tag}.zip",
            (matched.get("zipball_url") if matched else None) or REPO_TAG_ZIP_TEMPLATE.format(tag=norm_tag),
            None,
            False,
        ))

        last_err = ""
        with tempfile.TemporaryDirectory(prefix="crosspanel-update-") as tmpdir:
            tmp_path = Path(tmpdir)
            for filename, url, sums_url, is_prebuilt_bundle in download_candidates:
                archive_path = tmp_path / filename
                try:
                    TaskQueueManager.append_log(task_id, f"Downloading {norm_tag} from {url} ...")
                    _http_download(url, archive_path, timeout=180.0)
                    if archive_path.stat().st_size < 512:
                        raise RuntimeError("Downloaded archive is unexpectedly small or invalid")

                    ok_sha, sha_msg = _verify_sha256_from_sums(archive_path, sums_url)
                    TaskQueueManager.append_log(task_id, sha_msg)
                    if not ok_sha:
                        raise RuntimeError(sha_msg)

                    extract_dir = tmp_path / "extracted"
                    src_root = _safe_extract_archive(archive_path, extract_dir)
                    copied = _safe_copy_tree(src_root, root)
                    TaskQueueManager.append_log(
                        task_id,
                        f"Installed {norm_tag} ({copied} files updated; preserved .env, data/, venv, DB).",
                    )
                    return {
                        "success": True,
                        "tag": norm_tag,
                        "source": url,
                        "asset_name": filename,
                        "prebuilt_bundle": is_prebuilt_bundle,
                        "files_updated": copied,
                        "checksum": sha_msg,
                    }
                except Exception as e:
                    last_err = str(e)
                    TaskQueueManager.append_log(task_id, f"Download/extract attempt failed ({filename}): {e}")
                    continue

        return {
            "success": False,
            "tag": norm_tag,
            "error": f"Failed to install release tag {norm_tag}: {last_err}",
        }

    @classmethod
    def _download_and_extract_zip(cls, root: Path, branch: str = "master") -> Dict[str, Any]:
        branches = [branch, "main" if branch == "master" else "master"]
        with tempfile.TemporaryDirectory(prefix="crosspanel-zip-") as tmpdir:
            zip_path = Path(tmpdir) / "crosspanel.zip"
            downloaded_branch: Optional[str] = None
            last_err = ""
            for br in branches:
                url = REPO_ZIP_TEMPLATE.format(branch=br)
                try:
                    _http_download(url, zip_path, timeout=90.0)
                    downloaded_branch = br
                    break
                except Exception as e:
                    last_err = str(e)

            if not downloaded_branch:
                return {"success": False, "error": f"Failed to download update archive: {last_err}"}

            extract_dir = Path(tmpdir) / "extracted"
            src_root = _safe_extract_archive(zip_path, extract_dir)
            copied = _safe_copy_tree(src_root, root)

            return {
                "success": True,
                "branch": downloaded_branch,
                "files_updated": copied,
                "source": REPO_ZIP_TEMPLATE.format(branch=downloaded_branch),
            }

    @classmethod
    def apply_update(
        cls,
        skip_git: bool = False,
        skip_build: bool = False,
        target_tag: Optional[str] = None,
        source: str = "auto",
    ) -> Dict[str, Any]:
        from app.services.task_queue import TaskQueueManager

        root = _root_dir()
        previous_version = _read_disk_version(root)
        requested_tag = (target_tag or "").strip()

        # Resolve effective release tag when source is 'release' or 'auto'
        resolved_tag: Optional[str] = None
        if requested_tag and requested_tag.lower() not in ("latest", "branch"):
            resolved_tag = _normalize_tag(requested_tag)
        elif source == "release" or requested_tag.lower() == "latest":
            rel_info = cls.list_releases(limit=10)
            if rel_info.get("latest_tag"):
                resolved_tag = str(rel_info["latest_tag"])
        elif source == "auto":
            rel_info = cls.list_releases(limit=10)
            if rel_info.get("release_update_available") and rel_info.get("latest_tag"):
                resolved_tag = str(rel_info["latest_tag"])

        title = f"Install CrossPanel {resolved_tag}" if resolved_tag else "Download & Update CrossPanel"
        task_id = TaskQueueManager.create_task(title, category="update")

        backend_dir = root / "backend"
        frontend_dir = root / "frontend"
        steps: List[Dict[str, Any]] = []
        used_prebuilt_bundle = False

        if not skip_git:
            if resolved_tag and source != "branch":
                rel_res = cls._install_from_release_tag(root, resolved_tag, task_id)
                used_prebuilt_bundle = bool(rel_res.get("prebuilt_bundle")) and _has_prebuilt_frontend(root)
                steps.append({
                    "step": f"Download & install release {resolved_tag}" + (" (OS production bundle)" if rel_res.get("prebuilt_bundle") else " (tag archive)"),
                    "success": bool(rel_res.get("success")),
                    "output": (
                        f"{rel_res.get('asset_name')} ({rel_res.get('files_updated', 0)} files) · {rel_res.get('checksum', '')}"
                        if rel_res.get("success")
                        else str(rel_res.get("error", "Release download failed"))
                    ),
                })
                if not rel_res.get("success"):
                    msg = str(rel_res.get("error") or f"Failed to install release {resolved_tag}")
                    TaskQueueManager.complete_task(task_id, success=False, message=msg)
                    return {
                        "success": False,
                        "task_id": task_id,
                        "repo_url": REPO_HTML_URL,
                        "previous_version": previous_version,
                        "installed_version": _read_disk_version(root),
                        "target_tag": resolved_tag,
                        "steps": steps,
                        "message": msg,
                    }
            else:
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
                    steps.append({
                        "step": f"Git pull ({REPO_OWNER}/{REPO_NAME} {branch})",
                        "success": pull_res.returncode == 0,
                        "output": out_txt,
                    })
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

        # Sync frontend npm dependencies & build (skip rebuild when pre-built OS bundle already provided production UI)
        if used_prebuilt_bundle:
            TaskQueueManager.append_log(task_id, "Using pre-built production frontend assets included in release bundle.")
            steps.append({
                "step": "Verify pre-built frontend production assets",
                "success": True,
                "output": "Pre-built UI assets extracted from OS release bundle.",
            })
        else:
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

        installed_version = _read_disk_version(root)
        overall = all(s["success"] for s in steps) if steps else True
        if overall:
            msg = (
                f"CrossPanel updated to v{installed_version}. Restart panel to apply."
                if installed_version != previous_version
                else f"CrossPanel ({resolved_tag or f'v{installed_version}'}) updated successfully."
            )
        else:
            msg = "Update completed with warnings; check step outputs."

        TaskQueueManager.complete_task(task_id, success=overall, message=msg)
        return {
            "success": overall,
            "task_id": task_id,
            "repo_url": REPO_HTML_URL,
            "previous_version": previous_version,
            "installed_version": installed_version,
            "target_tag": resolved_tag,
            "restart_required": installed_version != settings.VERSION,
            "steps": steps,
            "message": msg,
        }
