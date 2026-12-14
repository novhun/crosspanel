import asyncio
import base64
import html
import os
import secrets
import shutil
import tempfile
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote, urlencode, urlparse

import httpx
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.models.settings import GitConnection, SystemSetting
from app.services.framework_detector import detect_project_framework, resolve_framework_icon
from app.services.package_manager import PackageManagerService

PROVIDER_SPECS: Dict[str, Dict[str, str]] = {
    "github": {
        "name": "GitHub",
        "default_web_url": "https://github.com",
        "default_api_url": "https://api.github.com",
        "authorize_path": "/login/oauth/authorize",
        "token_path": "/login/oauth/access_token",
        "scopes": "repo read:user user:email",
        "git_username": "x-access-token",
    },
    "gitlab": {
        "name": "GitLab",
        "default_web_url": "https://gitlab.com",
        "default_api_url": "https://gitlab.com/api/v4",
        "authorize_path": "/oauth/authorize",
        "token_path": "/oauth/token",
        "scopes": "api read_user read_repository",
        "git_username": "oauth2",
    },
}

_OAUTH_STATES: Dict[str, Dict[str, Any]] = {}
_OAUTH_STATE_TTL_SECONDS = 600


def normalize_provider(provider: str) -> str:
    p = (provider or "").strip().lower()
    if p not in PROVIDER_SPECS:
        raise HTTPException(status_code=400, detail="Unsupported git provider. Expected 'github' or 'gitlab'.")
    return p


def normalize_token(raw: str) -> str:
    cleaned = (raw or "").strip()
    if len(cleaned) >= 2 and ((cleaned[0] == cleaned[-1] == '"') or (cleaned[0] == cleaned[-1] == "'")):
        cleaned = cleaned[1:-1].strip()
    if cleaned.lower().startswith("bearer "):
        cleaned = cleaned[7:].strip()
    return cleaned


def mask_token(token: str) -> str:
    tok = token or ""
    if len(tok) <= 8:
        return "••••"
    return f"{tok[:4]}••••{tok[-4:]}"


def normalize_provider_urls(provider: str, raw_base_url: Optional[str]) -> Tuple[str, str]:
    """Return (web_url, api_url) for github or gitlab (including self-hosted GitLab)."""
    prov = normalize_provider(provider)
    spec = PROVIDER_SPECS[prov]
    raw = (raw_base_url or "").strip().rstrip("/")
    if not raw:
        return spec["default_web_url"], spec["default_api_url"]

    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise HTTPException(status_code=400, detail="Base URL must start with http:// or https:// and include a host.")

    if prov == "github":
        if parsed.netloc.lower() in ("github.com", "api.github.com"):
            return "https://github.com", "https://api.github.com"
        # GitHub Enterprise Server
        clean_root = f"{parsed.scheme}://{parsed.netloc}"
        api_url = raw if raw.endswith("/api/v3") else f"{clean_root}/api/v3"
        return clean_root, api_url

    # GitLab (gitlab.com or self-hosted)
    if raw.endswith("/api/v4"):
        return raw[:-7].rstrip("/"), raw
    return raw, f"{raw}/api/v4"


def _provider_headers(provider: str, token: str, auth_method: str = "pat") -> Dict[str, str]:
    headers = {"User-Agent": "CrossPanel-Deploy/1.0", "Accept": "application/json"}
    if provider == "github":
        headers["Authorization"] = f"Bearer {token}"
        headers["Accept"] = "application/vnd.github+json"
        headers["X-GitHub-Api-Version"] = "2022-11-28"
    elif auth_method == "oauth":
        headers["Authorization"] = f"Bearer {token}"
    else:
        headers["PRIVATE-TOKEN"] = token
    return headers


def _extract_http_error(resp: httpx.Response, fallback: str) -> str:
    try:
        data = resp.json()
        if isinstance(data, dict):
            msg = data.get("message") or data.get("error_description") or data.get("error")
            if msg:
                return f"HTTP {resp.status_code}: {msg}"
    except Exception:
        pass
    return f"HTTP {resp.status_code}: {fallback}"


async def verify_provider_token(
    provider: str,
    token: str,
    base_url: Optional[str] = None,
    auth_method: str = "pat",
) -> Dict[str, Any]:
    """Verify credentials live against GitHub/GitLab API and return user identity."""
    prov = normalize_provider(provider)
    tok = normalize_token(token)
    if not tok:
        raise HTTPException(status_code=400, detail="Access token is required.")

    _, api_url = normalize_provider_urls(prov, base_url)
    headers = _provider_headers(prov, tok, auth_method)

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(f"{api_url}/user", headers=headers)
            # Some GitLab setups only accept Bearer even for PATs, or PRIVATE-TOKEN for PATs
            if prov == "gitlab" and resp.status_code == 401 and "PRIVATE-TOKEN" in headers:
                alt_headers = _provider_headers(prov, tok, "oauth")
                resp2 = await client.get(f"{api_url}/user", headers=alt_headers)
                if resp2.status_code == 200:
                    resp = resp2
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Could not reach {PROVIDER_SPECS[prov]['name']} API: {exc}")

    if resp.status_code >= 400:
        raise HTTPException(status_code=401, detail=_extract_http_error(resp, "Invalid or expired token"))

    data = resp.json() if resp.content else {}
    scopes = resp.headers.get("x-oauth-scopes", "")
    login = str(data.get("login") or data.get("username") or "").strip()
    if not login:
        raise HTTPException(status_code=502, detail="Provider /user response missing username/login.")

    return {
        "provider": prov,
        "api_url": api_url,
        "account_login": login,
        "display_name": str(data.get("name") or login),
        "avatar_url": str(data.get("avatar_url") or ""),
        "email": str(data.get("email") or ""),
        "scopes": scopes,
    }


def map_language_to_runtime(language: Optional[str], repo_name: str = "", description: str = "") -> str:
    lang = (language or "").strip().lower()
    hint = f"{repo_name} {description}".lower()

    # Check strong repo-name / description hints when GitHub's byte-count language
    # is ambiguous (e.g. Angular projects often report "HTML", Flutter repos report "C++").
    ambiguous_langs = ("", "html", "css", "scss", "less", "c++", "c", "cmake", "shell", "makefile")
    if lang in ambiguous_langs:
        if "flutter" in hint:
            return "Flutter Web"
        if any(k in hint for k in ("angular", "nextjs", "next-web", "next.js", "nuxt", "react", "vue", "svelte", "solid", "remix", "nestjs", "express", "node", "vite", "astro", "adonis")):
            return "Node.js"
        if any(k in hint for k in ("spring", "quarkus", "micronaut", "java")):
            return "Java"
        if any(k in hint for k in ("kotlin", "ktor")):
            return "Kotlin"
        if any(k in hint for k in ("laravel", "symfony", "wordpress", "php")):
            return "PHP"
        if any(k in hint for k in ("django", "fastapi", "flask", "streamlit", "python")):
            return "Python"
        if any(k in hint for k in ("dotnet", "aspnet", "blazor", "csharp", "-cs")):
            return "C# (.NET)"
        if any(k in hint for k in ("rails", "sinatra", "ruby")):
            return "Ruby"
        if any(k in hint for k in ("phoenix", "elixir")):
            return "Elixir"
        if any(k in hint for k in ("vapor", "swift")):
            return "Swift"
        if any(k in hint for k in ("rust", "axum", "actix", "rocket")):
            return "Rust"

    if lang in ("typescript", "javascript", "vue", "svelte", "astro", "ejs", "pug", "handlebars", "mdx"):
        return "Node.js"
    if lang == "python":
        return "Python"
    if lang in ("php", "blade", "twig"):
        return "PHP"
    if lang == "go":
        return "Go"
    if lang == "rust":
        return "Rust"
    if lang in ("c#", "csharp", "f#", "vb.net"):
        return "C# (.NET)"
    if lang == "ruby":
        return "Ruby"
    if lang == "java":
        return "Java"
    if lang == "kotlin":
        return "Kotlin"
    if lang == "dart":
        if any(k in hint for k in ("server", "api", "frog", "shelf", "serverpod", "conduit")):
            return "Dart"
        return "Flutter Web"
    if lang == "elixir":
        return "Elixir"
    if lang == "swift":
        return "Swift"
    if lang in ("c++", "cpp", "c", "cmake"):
        return "C++"
    if lang == "dockerfile":
        return "Docker"
    if lang in ("html", "css", "scss"):
        return "Static site"
    return "Node.js"


def _strip_git_suffix(slug: str) -> str:
    clean = (slug or "").strip()
    if clean.endswith(".git"):
        clean = clean[:-4]
    return clean.strip("/")


_INSPECT_DOWNLOAD_FILES = {
    "package.json",
    "angular.json",
    ".angular-cli.json",
    "bower.json",
    "next.config.js",
    "next.config.mjs",
    "next.config.ts",
    "nuxt.config.ts",
    "nuxt.config.js",
    "svelte.config.js",
    "astro.config.mjs",
    "astro.config.ts",
    "vite.config.ts",
    "vite.config.js",
    "pubspec.yaml",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "build.sbt",
    "requirements.txt",
    "pyproject.toml",
    "composer.json",
    "go.mod",
    "cargo.toml",
    "gemfile",
    "mix.exs",
    "package.swift",
    "cmakelists.txt",
}

_INSPECT_MARKER_FILES = {
    "manage.py",
    "artisan",
    "wp-config.php",
    "wp-config-sample.php",
    "trunk.toml",
    "rxconfig.py",
    "pnpm-lock.yaml",
    "yarn.lock",
    "bun.lock",
    "bun.lockb",
    "mvnw",
    "mvnw.cmd",
    "gradlew",
    "gradlew.bat",
    "spark",
    "app.py",
    "main.py",
    "server.py",
    "index.php",
    "config.ru",
    "dockerfile",
    "docker-compose.yml",
    "docker-compose.yaml",
    "index.html",
}


def _suggested_port_for_runtime(runtime: str, fw_info: Dict[str, Any]) -> int:
    rt = (runtime or "").lower()
    sub = (fw_info.get("sub_framework") or "").lower()
    if sub == "streamlit":
        return 8501
    if "c#" in rt or ".net" in rt or "dotnet" in rt:
        return 5000
    if "python" in rt:
        return 8000
    if "elixir" in rt:
        return 4000
    if any(k in rt for k in ("java", "kotlin", "go", "rust", "dart", "flutter", "swift", "c++", "cpp")):
        return 8080
    return 3000


async def _fetch_github_entries(
    client: httpx.AsyncClient,
    api_url: str,
    owner: str,
    repo: str,
    headers: Dict[str, str],
    subpath: str = "",
    branch: str = "",
) -> List[Dict[str, Any]]:
    path_part = f"/{quote(subpath.strip('/'), safe='/')}" if subpath.strip("/") else ""
    url = f"{api_url}/repos/{quote(owner, safe='')}/{quote(repo, safe='')}/contents{path_part}"
    if branch:
        url += f"?ref={quote(branch, safe='')}"
    resp = await client.get(url, headers=headers)
    if resp.status_code >= 400:
        return []
    data = resp.json()
    return data if isinstance(data, list) else []


async def _fetch_github_file_text(
    client: httpx.AsyncClient,
    api_url: str,
    owner: str,
    repo: str,
    headers: Dict[str, str],
    file_path: str,
    branch: str = "",
) -> str:
    url = f"{api_url}/repos/{quote(owner, safe='')}/{quote(repo, safe='')}/contents/{quote(file_path.lstrip('/'), safe='/')}"
    if branch:
        url += f"?ref={quote(branch, safe='')}"
    try:
        resp = await client.get(url, headers=headers)
        if resp.status_code >= 400:
            return ""
        data = resp.json()
        if isinstance(data, dict) and data.get("content"):
            raw = base64.b64decode(str(data["content"]))
            return raw[:131072].decode("utf-8", errors="replace")
    except Exception:
        return ""
    return ""


async def _fetch_gitlab_entries(
    client: httpx.AsyncClient,
    api_url: str,
    project_slug: str,
    headers: Dict[str, str],
    subpath: str = "",
    branch: str = "",
) -> List[Dict[str, Any]]:
    url = f"{api_url}/projects/{quote(project_slug, safe='')}/repository/tree?per_page=100"
    if subpath.strip("/"):
        url += f"&path={quote(subpath.strip('/'), safe='')}"
    if branch:
        url += f"&ref={quote(branch, safe='')}"
    resp = await client.get(url, headers=headers)
    if resp.status_code >= 400:
        return []
    data = resp.json()
    return data if isinstance(data, list) else []


async def _fetch_gitlab_file_text(
    client: httpx.AsyncClient,
    api_url: str,
    project_slug: str,
    headers: Dict[str, str],
    file_path: str,
    branch: str = "",
) -> str:
    url = f"{api_url}/projects/{quote(project_slug, safe='')}/repository/files/{quote(file_path.lstrip('/'), safe='')}/raw"
    if branch:
        url += f"?ref={quote(branch, safe='')}"
    try:
        resp = await client.get(url, headers=headers)
        if resp.status_code >= 400:
            return ""
        return resp.text[:131072]
    except Exception:
        return ""


async def inspect_repo_stack(
    conn: Optional[GitConnection],
    repo_slug: str,
    branch: str = "",
) -> Dict[str, Any]:
    """Inspect a GitHub or GitLab repository's root manifests to detect exact framework & runtime."""
    raw_repo = (repo_slug or "").strip()
    if not raw_repo:
        raise HTTPException(status_code=400, detail="Repository URL or owner/repo is required.")

    if conn is not None:
        prov = normalize_provider(conn.provider)
        _, api_url = normalize_provider_urls(prov, conn.base_url)
        tok = normalize_token(conn.access_token)
        headers = _provider_headers(prov, tok, conn.auth_method or "pat") if tok else {"Accept": "application/vnd.github+json", "User-Agent": "CrossPanel-DevOps/2.0"}
    else:
        parsed = urlparse(raw_repo) if "://" in raw_repo else None
        host = (parsed.netloc if parsed else "").lower()
        if "gitlab" in host:
            prov = "gitlab"
            api_url = f"{parsed.scheme or 'https'}://{parsed.netloc}/api/v4" if parsed and parsed.netloc else PROVIDER_SPECS["gitlab"]["default_api_url"]
            headers = {"Accept": "application/json", "User-Agent": "CrossPanel-DevOps/2.0"}
        else:
            prov = "github"
            api_url = PROVIDER_SPECS["github"]["default_api_url"]
            headers = {"Accept": "application/vnd.github+json", "User-Agent": "CrossPanel-DevOps/2.0"}

    clean_slug = raw_repo
    if "://" in clean_slug:
        clean_slug = urlparse(clean_slug).path
    elif clean_slug.startswith("git@") and ":" in clean_slug:
        clean_slug = clean_slug.split(":", 1)[1]
    clean_slug = _strip_git_suffix(clean_slug)
    parts = [p for p in clean_slug.split("/") if p]
    if len(parts) < 2:
        raise HTTPException(status_code=400, detail="Repository must be in owner/repo format.")

    owner, repo_name = parts[0], parts[1]
    clean_branch = (branch or "").strip()

    async with httpx.AsyncClient(timeout=15.0) as client:
        if prov == "github":
            entries = await _fetch_github_entries(client, api_url, owner, repo_name, headers, "", clean_branch)
        else:
            entries = await _fetch_gitlab_entries(client, api_url, clean_slug, headers, "", clean_branch)
            if not entries and conn is not None and conn.access_token and "PRIVATE-TOKEN" in headers:
                headers = _provider_headers(prov, normalize_token(conn.access_token), "oauth")
                entries = await _fetch_gitlab_entries(client, api_url, clean_slug, headers, "", clean_branch)

        if not entries:
            fallback_rt = map_language_to_runtime(None, repo_name=repo_name)
            return {
                "detected": False,
                "framework": "static" if fallback_rt == "Static site" else fallback_rt.lower(),
                "framework_name": fallback_rt,
                "framework_icon": "html" if fallback_rt == "Static site" else fallback_rt.lower(),
                "runtime": fallback_rt,
                "package_manager": "",
                "output_directory": "./",
                "is_static_spa": fallback_rt == "Static site",
                "has_dockerfile": False,
                "suggested_port": _suggested_port_for_runtime(fallback_rt, {}),
                "root_directory": "./",
                "root_files": [],
            }

        def _classify_entries(entry_list: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[str]]:
            dl_list: List[Dict[str, Any]] = []
            mk_list: List[Dict[str, Any]] = []
            names: List[str] = []
            for e in entry_list:
                ename = str(e.get("name") or "")
                etype = str(e.get("type") or "")
                if not ename:
                    continue
                names.append(ename)
                if etype in ("dir", "tree"):
                    continue
                low_name = ename.lower()
                if low_name in _INSPECT_DOWNLOAD_FILES or low_name.endswith(".csproj"):
                    dl_list.append(e)
                elif low_name in _INSPECT_MARKER_FILES:
                    mk_list.append(e)
            return dl_list, mk_list, names

        to_download, to_mark, root_names = _classify_entries(entries)
        detected_subdir = "./"

        # If no primary manifest is in root, download index.html (for AngularJS / PyScript detection)
        # or inspect a single nested project folder (common in template repos).
        if not to_download:
            html_entry = next((e for e in entries if str(e.get("name") or "").lower() == "index.html"), None)
            if html_entry:
                to_download.append(html_entry)
            else:
                skip_dirs = {".github", ".vscode", ".idea", "docs", "doc", "scripts", "assets"}
                sub_dirs = [
                    str(e.get("name") or "")
                    for e in entries
                    if str(e.get("type") or "") in ("dir", "tree")
                    and str(e.get("name") or "").lower() not in skip_dirs
                    and not str(e.get("name") or "").startswith(".")
                ]
                if len(sub_dirs) == 1:
                    sub_name = sub_dirs[0]
                    sub_entries = (
                        await _fetch_github_entries(client, api_url, owner, repo_name, headers, sub_name, clean_branch)
                        if prov == "github"
                        else await _fetch_gitlab_entries(client, api_url, clean_slug, headers, sub_name, clean_branch)
                    )
                    sub_dl, sub_mk, _ = _classify_entries(sub_entries)
                    if sub_dl:
                        to_download, to_mark = sub_dl, sub_mk
                        detected_subdir = sub_name

        # Cap parallel downloads to 8 small manifest files
        to_download = to_download[:8]

        async def _download_one(entry: Dict[str, Any]) -> Tuple[str, str]:
            fpath = str(entry.get("path") or entry.get("name") or "")
            ename = str(entry.get("name") or "")
            if not fpath or not ename:
                return ename, ""
            if prov == "github":
                txt = await _fetch_github_file_text(client, api_url, owner, repo_name, headers, fpath, clean_branch)
            else:
                txt = await _fetch_gitlab_file_text(client, api_url, clean_slug, headers, fpath, clean_branch)
            return ename, txt

        fetched_pairs = list(await asyncio.gather(*[_download_one(e) for e in to_download]))

    tmp_dir = tempfile.mkdtemp(prefix="cp_repo_inspect_")
    try:
        for ename, txt in fetched_pairs:
            if ename:
                with open(os.path.join(tmp_dir, ename), "w", encoding="utf-8") as fp:
                    fp.write(txt)
        for mk in to_mark:
            mname = str(mk.get("name") or "")
            if mname and not os.path.exists(os.path.join(tmp_dir, mname)):
                with open(os.path.join(tmp_dir, mname), "w", encoding="utf-8") as fp:
                    fp.write("")

        # Preserve directory hints like public/ or webroot/ when present
        root_lower = {n.lower() for n in root_names}
        fw_info = detect_project_framework(tmp_dir)
        icon = resolve_framework_icon(fw_info, runtime=fw_info.get("runtime", ""))
        rt = str(fw_info.get("runtime") or "Static site")
        has_dockerfile = "dockerfile" in root_lower or "docker-compose.yml" in root_lower or "docker-compose.yaml" in root_lower

        return {
            "detected": True,
            "framework": str(fw_info.get("framework") or "static"),
            "framework_name": str(fw_info.get("display_name") or rt),
            "framework_icon": icon,
            "runtime": rt,
            "package_manager": str(fw_info.get("package_manager") or ""),
            "output_directory": str(fw_info.get("output_directory") or "./"),
            "is_static_spa": bool(fw_info.get("is_static_spa")),
            "has_dockerfile": has_dockerfile,
            "suggested_port": _suggested_port_for_runtime(rt, fw_info),
            "root_directory": detected_subdir,
            "root_files": sorted(root_names)[:40],
        }
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


async def list_provider_repos(conn: GitConnection, search: str = "") -> List[Dict[str, Any]]:
    prov = normalize_provider(conn.provider)
    _, api_url = normalize_provider_urls(prov, conn.base_url)
    tok = normalize_token(conn.access_token)
    if not tok:
        raise HTTPException(status_code=400, detail="Connection has no stored access token.")

    headers = _provider_headers(prov, tok, conn.auth_method or "pat")
    url = (
        f"{api_url}/user/repos?sort=updated&per_page=100&affiliation=owner,collaborator,organization_member"
        if prov == "github"
        else f"{api_url}/projects?membership=true&simple=true&order_by=last_activity_at&per_page=100"
    )

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.get(url, headers=headers)
            if prov == "gitlab" and resp.status_code == 401 and "PRIVATE-TOKEN" in headers:
                resp = await client.get(url, headers=_provider_headers(prov, tok, "oauth"))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to fetch repositories: {exc}")

    if resp.status_code >= 400:
        raise HTTPException(status_code=502, detail=_extract_http_error(resp, "Failed to list repositories"))

    raw_items = resp.json() if isinstance(resp.json(), list) else []
    needle = (search or "").strip().lower()
    repos: List[Dict[str, Any]] = []

    for item in raw_items:
        full_name = str(item.get("full_name") or item.get("path_with_namespace") or item.get("name") or "")
        desc = str(item.get("description") or "")
        if needle and needle not in full_name.lower() and needle not in desc.lower():
            continue
        is_private = bool(item.get("private")) if prov == "github" else (item.get("visibility") != "public")
        clone_url = str(item.get("clone_url") or item.get("http_url_to_repo") or "")
        html_url = str(item.get("html_url") or item.get("web_url") or "")
        lang = item.get("language") or None
        repo_short = str(item.get("name") or full_name.split("/")[-1])
        repos.append({
            "id": str(item.get("id") or full_name),
            "full_name": full_name,
            "name": repo_short,
            "clone_url": clone_url,
            "html_url": html_url,
            "default_branch": str(item.get("default_branch") or "main"),
            "private": is_private,
            "language": lang,
            "suggested_runtime": map_language_to_runtime(lang, repo_name=repo_short, description=desc),
            "description": desc,
            "updated_at": str(item.get("updated_at") or item.get("last_activity_at") or ""),
        })
    return repos


async def list_repo_branches(conn: GitConnection, repo_slug: str) -> List[Dict[str, Any]]:
    prov = normalize_provider(conn.provider)
    clean_slug = _strip_git_suffix(repo_slug)
    if not clean_slug:
        raise HTTPException(status_code=400, detail="Repository slug or ID is required.")

    _, api_url = normalize_provider_urls(prov, conn.base_url)
    tok = normalize_token(conn.access_token)
    headers = _provider_headers(prov, tok, conn.auth_method or "pat")

    if prov == "github":
        # Support either owner/repo or full URL
        if "://" in clean_slug:
            clean_slug = urlparse(clean_slug).path.strip("/")
        parts = [p for p in clean_slug.split("/") if p]
        if len(parts) < 2:
            raise HTTPException(status_code=400, detail="GitHub repository must be in owner/repo format.")
        url = f"{api_url}/repos/{quote(parts[0], safe='')}/{quote(parts[1], safe='')}/branches?per_page=100"
    else:
        if "://" in clean_slug:
            clean_slug = urlparse(clean_slug).path.strip("/")
        url = f"{api_url}/projects/{quote(clean_slug, safe='')}/repository/branches?per_page=100"

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(url, headers=headers)
            if prov == "gitlab" and resp.status_code == 401 and "PRIVATE-TOKEN" in headers:
                resp = await client.get(url, headers=_provider_headers(prov, tok, "oauth"))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to list branches: {exc}")

    if resp.status_code >= 400:
        raise HTTPException(status_code=502, detail=_extract_http_error(resp, "Failed to list branches"))

    items = resp.json() if isinstance(resp.json(), list) else []
    return [
        {
            "name": str(b.get("name") or ""),
            "protected": bool(b.get("protected", False)),
            "default": bool(b.get("default", False)),
        }
        for b in items
        if b.get("name")
    ]


def serialize_git_connection(conn: GitConnection) -> Dict[str, Any]:
    prov = (conn.provider or "github").lower()
    web_url, api_url = normalize_provider_urls(prov, conn.base_url)
    return {
        "id": conn.id,
        "provider": prov,
        "account_login": conn.account_login,
        "display_name": conn.display_name or conn.account_login,
        "avatar_url": conn.avatar_url or "",
        "email": conn.email or "",
        "base_url": api_url,
        "web_url": web_url,
        "auth_method": conn.auth_method or "pat",
        "masked_token": mask_token(conn.access_token or ""),
        "scopes": conn.scopes or "",
        "status": conn.status or "connected",
        "last_error": conn.last_error or "",
        "created_at": conn.created_at.isoformat() if conn.created_at else None,
        "updated_at": conn.updated_at.isoformat() if conn.updated_at else None,
    }


async def _get_setting(db: AsyncSession, key: str) -> str:
    row = (await db.execute(select(SystemSetting).where(SystemSetting.key == key))).scalar_one_or_none()
    return (row.value or "") if row else ""


async def _set_setting(db: AsyncSession, key: str, value: str, description: str) -> None:
    row = (await db.execute(select(SystemSetting).where(SystemSetting.key == key))).scalar_one_or_none()
    if row:
        row.value = value
    else:
        db.add(SystemSetting(key=key, value=value, description=description))


async def get_oauth_config(db: AsyncSession, provider: str) -> Dict[str, Any]:
    prov = normalize_provider(provider)
    env_cid = os.getenv(f"{prov.upper()}_CLIENT_ID", "").strip()
    env_sec = os.getenv(f"{prov.upper()}_CLIENT_SECRET", "").strip()
    db_cid = (await _get_setting(db, f"git_oauth_{prov}_client_id")).strip()
    db_sec = (await _get_setting(db, f"git_oauth_{prov}_client_secret")).strip()
    db_base = (await _get_setting(db, f"git_oauth_{prov}_base_url")).strip()

    client_id = db_cid or env_cid
    client_secret = db_sec or env_sec
    web_url, api_url = normalize_provider_urls(prov, db_base or None)
    return {
        "provider": prov,
        "configured": bool(client_id and client_secret),
        "client_id": client_id,
        "has_client_secret": bool(client_secret),
        "client_secret_masked": mask_token(client_secret) if client_secret else "",
        "base_url": web_url,
        "api_url": api_url,
    }


async def get_oauth_credentials_raw(db: AsyncSession, provider: str) -> Tuple[str, str, str]:
    prov = normalize_provider(provider)
    cid = (await _get_setting(db, f"git_oauth_{prov}_client_id")).strip() or os.getenv(f"{prov.upper()}_CLIENT_ID", "").strip()
    sec = (await _get_setting(db, f"git_oauth_{prov}_client_secret")).strip() or os.getenv(f"{prov.upper()}_CLIENT_SECRET", "").strip()
    base = (await _get_setting(db, f"git_oauth_{prov}_base_url")).strip()
    return cid, sec, base


async def save_oauth_config(
    db: AsyncSession,
    provider: str,
    client_id: str,
    client_secret: Optional[str],
    base_url: Optional[str] = None,
) -> Dict[str, Any]:
    prov = normalize_provider(provider)
    web_url, _ = normalize_provider_urls(prov, base_url)
    await _set_setting(db, f"git_oauth_{prov}_client_id", client_id.strip(), f"{prov} OAuth Client ID")
    if client_secret is not None and client_secret.strip():
        await _set_setting(db, f"git_oauth_{prov}_client_secret", client_secret.strip(), f"{prov} OAuth Client Secret")
    await _set_setting(db, f"git_oauth_{prov}_base_url", web_url, f"{prov} OAuth Base URL")
    await db.commit()
    return await get_oauth_config(db, prov)


def _prune_expired_states() -> None:
    now = time.time()
    expired = [k for k, v in _OAUTH_STATES.items() if now - float(v.get("created_at", 0)) > _OAUTH_STATE_TTL_SECONDS]
    for k in expired:
        _OAUTH_STATES.pop(k, None)


async def build_oauth_start_url(
    db: AsyncSession,
    provider: str,
    redirect_origin: str,
    base_url: Optional[str] = None,
    owner_email: str = "",
) -> Dict[str, str]:
    prov = normalize_provider(provider)
    cid, sec, saved_base = await get_oauth_credentials_raw(db, prov)
    if not cid or not sec:
        raise HTTPException(
            status_code=400,
            detail=f"{PROVIDER_SPECS[prov]['name']} OAuth Client ID & Secret are not configured yet. Save them in OAuth Setup or sign in directly with a Personal Access Token.",
        )

    origin = (redirect_origin or "").strip().rstrip("/")
    parsed_origin = urlparse(origin)
    if parsed_origin.scheme not in ("http", "https") or not parsed_origin.netloc:
        raise HTTPException(status_code=400, detail="Invalid redirect_origin URL.")

    web_url, _ = normalize_provider_urls(prov, base_url or saved_base or None)
    redirect_uri = f"{origin}/api/deploy/git-providers/oauth/callback/{prov}"
    _prune_expired_states()
    state = secrets.token_urlsafe(24)
    _OAUTH_STATES[state] = {
        "provider": prov,
        "web_url": web_url,
        "redirect_uri": redirect_uri,
        "origin": origin,
        "owner_email": (owner_email or "").strip().lower(),
        "created_at": time.time(),
    }

    params = {
        "client_id": cid,
        "redirect_uri": redirect_uri,
        "scope": PROVIDER_SPECS[prov]["scopes"],
        "state": state,
    }
    if prov == "gitlab":
        params["response_type"] = "code"

    authorize_url = f"{web_url}{PROVIDER_SPECS[prov]['authorize_path']}?{urlencode(params)}"
    return {"authorize_url": authorize_url, "redirect_uri": redirect_uri, "state": state}


async def complete_oauth_callback(
    db: AsyncSession,
    provider: str,
    code: str,
    state: str,
    oauth_error: Optional[str] = None,
) -> Dict[str, Any]:
    prov = normalize_provider(provider)
    _prune_expired_states()
    entry = _OAUTH_STATES.pop(state or "", None)
    if not entry or entry.get("provider") != prov:
        return {"success": False, "error": oauth_error or "Invalid or expired OAuth state. Please start login again.", "origin": "*"}

    origin = str(entry.get("origin") or "*")
    if oauth_error:
        return {"success": False, "error": oauth_error, "origin": origin}
    if not code:
        return {"success": False, "error": "Missing OAuth authorization code.", "origin": origin}
    cid, sec, _ = await get_oauth_credentials_raw(db, prov)
    if not cid or not sec:
        return {"success": False, "error": "OAuth app credentials are missing.", "origin": origin}

    web_url = str(entry["web_url"])
    redirect_uri = str(entry["redirect_uri"])
    token_url = f"{web_url}{PROVIDER_SPECS[prov]['token_path']}"

    payload: Dict[str, str] = {
        "client_id": cid,
        "client_secret": sec,
        "code": code,
        "redirect_uri": redirect_uri,
    }
    if prov == "gitlab":
        payload["grant_type"] = "authorization_code"

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            t_resp = await client.post(token_url, data=payload, headers={"Accept": "application/json"})
    except Exception as exc:
        return {"success": False, "error": f"Token exchange failed: {exc}", "origin": origin}

    if t_resp.status_code >= 400:
        return {"success": False, "error": _extract_http_error(t_resp, "OAuth token exchange failed"), "origin": origin}

    t_data = t_resp.json() if t_resp.content else {}
    access_token = str(t_data.get("access_token") or "").strip()
    if not access_token:
        err = t_data.get("error_description") or t_data.get("error") or "Provider did not return an access_token."
        return {"success": False, "error": str(err), "origin": origin}

    try:
        conn = await upsert_git_connection(
            db,
            provider=prov,
            token=access_token,
            base_url=web_url,
            auth_method="oauth",
            scopes=str(t_data.get("scope") or ""),
            owner_email=str(entry.get("owner_email") or ""),
        )
    except HTTPException as exc:
        return {"success": False, "error": str(exc.detail), "origin": origin}

    return {"success": True, "connection": serialize_git_connection(conn), "origin": origin}


def render_oauth_callback_html(result: Dict[str, Any], provider: str) -> str:
    import json

    ok = bool(result.get("success"))
    title = f"Connected to {PROVIDER_SPECS.get(provider, {}).get('name', provider)}" if ok else "Git Login Failed"
    msg = (
        f"Signed in as @{(result.get('connection') or {}).get('account_login', '')}. You can close this window."
        if ok
        else str(result.get("error") or "Authentication failed")
    )
    payload_json = json.dumps({"type": "crosspanel-git-oauth", "provider": provider, **result})
    origin_json = json.dumps(str(result.get("origin") or "*"))
    return f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8" /><title>{html.escape(title)}</title>
<style>body{{font-family:system-ui,-apple-system,sans-serif;background:#0b1120;color:#e2e8f0;display:grid;place-items:center;min-height:100vh;margin:0;padding:24px}}
.card{{max-width:420px;border:1px solid rgba(148,163,184,.25);border-radius:16px;padding:24px;background:#0f172a;text-align:center}}
h1{{font-size:18px;margin:0 0 8px}}p{{font-size:13px;color:#94a3b8;line-height:1.5;margin:0 0 16px}}</style></head>
<body><div class="card"><h1>{html.escape(title)}</h1><p>{html.escape(msg)}</p>
<button onclick="window.close()" style="padding:8px 16px;border-radius:8px;border:none;background:#06b6d4;color:#042f2e;font-weight:600;cursor:pointer">Close Window</button></div>
<script>try{{if(window.opener){{window.opener.postMessage({payload_json},{origin_json});}}if({json.dumps(ok)}){{setTimeout(function(){{window.close();}},600);}}}}catch(e){{}}</script>
</body></html>"""


async def upsert_git_connection(
    db: AsyncSession,
    provider: str,
    token: str,
    base_url: Optional[str] = None,
    auth_method: str = "pat",
    scopes: str = "",
    owner_email: str = "",
) -> GitConnection:
    prov = normalize_provider(provider)
    tok = normalize_token(token)
    clean_owner = (owner_email or "").strip().lower()
    info = await verify_provider_token(prov, tok, base_url=base_url, auth_method=auth_method)

    existing = (
        await db.execute(
            select(GitConnection).where(
                GitConnection.provider == prov,
                GitConnection.account_login == info["account_login"],
                GitConnection.base_url == info["api_url"],
                GitConnection.owner_email == clean_owner,
            )
        )
    ).scalar_one_or_none()

    if existing:
        existing.display_name = info["display_name"]
        existing.avatar_url = info["avatar_url"]
        existing.email = info["email"]
        existing.auth_method = auth_method
        existing.access_token = tok
        existing.scopes = scopes or info["scopes"]
        existing.status = "connected"
        existing.last_error = ""
        existing.owner_email = clean_owner
        row = existing
    else:
        row = GitConnection(
            owner_email=clean_owner,
            provider=prov,
            account_login=info["account_login"],
            display_name=info["display_name"],
            avatar_url=info["avatar_url"],
            email=info["email"],
            base_url=info["api_url"],
            auth_method=auth_method,
            access_token=tok,
            scopes=scopes or info["scopes"],
            status="connected",
            last_error="",
        )
        db.add(row)

    await db.commit()
    await db.refresh(row)
    return row


_TRANSIENT_GIT_NET_ERRORS = (
    "failed to connect",
    "could not connect to server",
    "connection timed out",
    "operation timed out",
    "connection reset",
    "recv failure",
    "empty reply from server",
    "could not resolve host",
    "http/2 stream",
    "ssl_error_syscall",
    "gnutls_handshake",
    "schannel",
)


def _is_transient_git_net_error(stderr: str) -> bool:
    low = (stderr or "").lower()
    return any(sig in low for sig in _TRANSIENT_GIT_NET_ERRORS)


def _with_ipv4_and_http11(cmd: List[str]) -> List[str]:
    """Return a copy of git cmd forcing HTTP/1.1 and IPv4 for clone/fetch/pull/ls-remote."""
    if not cmd:
        return cmd
    out = [cmd[0], "-c", "http.version=HTTP/1.1"]
    rest = list(cmd[1:])
    inserted_ipv4 = False
    for tok in rest:
        out.append(tok)
        if not inserted_ipv4 and tok in ("clone", "fetch", "pull", "ls-remote"):
            out.append("--ipv4")
            inserted_ipv4 = True
    return out


async def run_git_with_connection(
    cmd_args: List[str],
    conn: Optional[GitConnection] = None,
    cwd: Optional[str] = None,
    timeout: float = 120.0,
) -> Dict[str, Any]:
    """Run git safely using ephemeral GIT_ASKPASS when a GitConnection token exists, scrubbing secrets from output."""
    import asyncio

    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    askpass_dir: Optional[str] = None
    token_secret = normalize_token(conn.access_token) if conn and conn.access_token else ""

    final_cmd = list(cmd_args)
    try:
        if conn and token_secret:
            prov = (conn.provider or "github").lower()
            git_user = PROVIDER_SPECS.get(prov, PROVIDER_SPECS["github"])["git_username"]
            askpass_dir = tempfile.mkdtemp(prefix="cp_git_auth_")
            if os.name == "nt":
                script_path = os.path.join(askpass_dir, "askpass.cmd")
                with open(script_path, "w", encoding="utf-8") as fp:
                    fp.write(
                        "@echo off\r\n"
                        'echo %~1 | findstr /i "username" >nul && (echo %CP_GIT_USER%) || (echo %CP_GIT_TOKEN%)\r\n'
                    )
                env["CP_GIT_USER"] = git_user
                env["CP_GIT_TOKEN"] = token_secret
            else:
                script_path = os.path.join(askpass_dir, "askpass.sh")
                with open(script_path, "w", encoding="utf-8") as fp:
                    fp.write(
                        "#!/bin/sh\n"
                        'case "$1" in\n'
                        '  *[Uu]sername*) printf "%s\\n" "$CP_GIT_USER" ;;\n'
                        '  *) printf "%s\\n" "$CP_GIT_TOKEN" ;;\n'
                        "esac\n"
                    )
                os.chmod(script_path, 0o700)
                env["CP_GIT_USER"] = git_user
                env["CP_GIT_TOKEN"] = token_secret
            env["GIT_ASKPASS"] = script_path
            # Insert `-c credential.helper=` right after the git binary so stale local keychains don't conflict
            if len(final_cmd) >= 1:
                final_cmd = [final_cmd[0], "-c", "credential.helper=", *final_cmd[1:]]

        # Retry transient network / IPv6 / HTTP2 timeouts (up to 3 total attempts)
        is_clone = "clone" in final_cmd[1:5]
        clone_dest = final_cmd[-1] if is_clone and len(final_cmd) >= 3 else ""
        res: Dict[str, Any] = {"success": False, "stdout": "", "stderr": ""}
        for attempt in range(3):
            attempt_cmd = final_cmd if attempt == 0 else _with_ipv4_and_http11(final_cmd)
            if attempt > 0 and is_clone and clone_dest and os.path.isdir(clone_dest):
                shutil.rmtree(clone_dest, ignore_errors=True)
            res = await PackageManagerService.run_exec(attempt_cmd, cwd=cwd, timeout=timeout, env=env)
            if res.get("success") or not _is_transient_git_net_error(str(res.get("stderr") or "")):
                break
            if attempt < 2:
                await asyncio.sleep(2.0 * (attempt + 1))

        if token_secret:
            for k in ("stdout", "stderr"):
                if res.get(k):
                    res[k] = str(res[k]).replace(token_secret, "***")
        return res
    finally:
        if askpass_dir:
            shutil.rmtree(askpass_dir, ignore_errors=True)
