import asyncio
import io
import json
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
import zipfile
from datetime import datetime
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.core.config import settings
from app.db.database import get_db
from app.models.settings import CloudConnection, DeployedApp, DeploymentRecord, GitConnection, Website
from app.models.user import User
from app.services.auth_service import AuthService
from app.services.docker_service import DockerService
from app.services.env_sync_service import (
    emit_sync_event,
    extract_app_env_dict,
    format_env_text,
    get_sync_state,
    parse_env_text,
    subscribe_sync_events,
    unsubscribe_sync_events,
    write_project_env_files,
)
from app.services.git_provider_service import (
    build_oauth_start_url,
    complete_oauth_callback,
    get_oauth_config,
    list_provider_repos,
    list_repo_branches,
    render_oauth_callback_html,
    run_git_with_connection,
    save_oauth_config,
    serialize_git_connection,
    upsert_git_connection,
    verify_provider_token,
)
from app.services.package_manager import PACKAGE_CATALOG, PackageManagerService, get_os_type
from app.services.task_queue import TaskQueueManager

router = APIRouter(prefix="/deploy", tags=["Deployment & Applications"])
public_deploy_router = APIRouter(prefix="/deploy", tags=["Deploy Webhooks"])

_VALID_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,80}$")


class OneClickDeployRequest(BaseModel):
    name: str
    template_name: str
    port: int
    mode: str = "docker"
    env_vars: Optional[Dict[str, str]] = None


class CatalogInstallRequest(BaseModel):
    app_name: str
    mode: str = "native"
    version: Optional[str] = "latest"
    port: Optional[int] = None
    instance_name: Optional[str] = None


class CatalogUninstallRequest(BaseModel):
    app_name: str
    mode: Optional[str] = None


class CustomComposeRequest(BaseModel):
    name: str
    compose_yaml: str


class GitDeployRequest(BaseModel):
    name: str
    repo_url: str = ""
    branch: str = "main"
    port: int = 3000
    mode: str = "native"
    runtime: Optional[str] = None
    runtime_version: Optional[str] = None
    deploy_method: Optional[str] = "Git push"
    domain: Optional[str] = None
    root_directory: Optional[str] = "./"
    install_command: Optional[str] = None
    build_command: Optional[str] = None
    start_command: Optional[str] = None
    output_directory: Optional[str] = "./"
    env_vars: Optional[Dict[str, str]] = None
    env_text: Optional[str] = None
    auto_deploy: Optional[bool] = True
    git_connection_id: Optional[int] = None


class GitProviderConnectRequest(BaseModel):
    provider: str
    token: str
    base_url: Optional[str] = None


class GitOAuthConfigRequest(BaseModel):
    provider: str
    client_id: str
    client_secret: Optional[str] = None
    base_url: Optional[str] = None


class GitOAuthStartRequest(BaseModel):
    provider: str
    redirect_origin: str
    base_url: Optional[str] = None


class DeployVariablePayload(BaseModel):
    id: str = ""
    name: str
    value: str
    environment: str = "Production"


class ProjectSettingsUpdateRequest(BaseModel):
    name: Optional[str] = None
    domain: Optional[str] = None
    repo: Optional[str] = None
    branch: Optional[str] = None
    runtime: Optional[str] = None
    version: Optional[str] = None
    rootDirectory: Optional[str] = None
    installCommand: Optional[str] = None
    buildCommand: Optional[str] = None
    startCommand: Optional[str] = None
    outputDirectory: Optional[str] = None
    autoDeploy: Optional[bool] = None
    https: Optional[bool] = None
    redirectHttps: Optional[bool] = None
    port: Optional[int] = None
    cpu: Optional[str] = None
    memory: Optional[str] = None
    instances: Optional[str] = None
    healthPath: Optional[str] = None
    restart: Optional[str] = None
    variables: Optional[List[DeployVariablePayload]] = None


class ProjectEnvUpdateRequest(BaseModel):
    variables: Optional[List[DeployVariablePayload]] = None
    rawEnv: Optional[str] = None
    restart: bool = False


# Maps every Application Library app name -> native strategy + docker template key
APP_CATALOG_SPECS: Dict[str, Dict[str, Any]] = {
    "WordPress": {"slug": "wordpress", "native_kind": "php_archive", "docker_template": "wordpress", "default_port": 8080},
    "FastAPI": {"slug": "fastapi", "native_kind": "python_venv", "packages": ["fastapi", "uvicorn"], "docker_template": "fastapi", "default_port": 8000},
    "Node.js": {"slug": "nodejs", "native_kind": "os_package", "pkg_key": "nodejs", "docker_template": "nodejs", "default_port": 3000},
    "React": {"slug": "react", "native_kind": "node_project", "npm_packages": ["react", "react-dom", "vite"], "docker_template": "react", "default_port": 5173},
    "Next.js": {"slug": "nextjs", "native_kind": "node_project", "npm_packages": ["next", "react", "react-dom"], "docker_template": "nextjs", "default_port": 3001},
    "Vue.js": {"slug": "vuejs", "native_kind": "node_project", "npm_packages": ["vue", "vite"], "docker_template": "vuejs", "default_port": 5174},
    "Laravel": {"slug": "laravel", "native_kind": "php_scaffold", "docker_template": "laravel", "default_port": 8001},
    "Django": {"slug": "django", "native_kind": "python_venv", "packages": ["django"], "docker_template": "django", "default_port": 8002},
    "Express.js": {"slug": "express", "native_kind": "node_project", "npm_packages": ["express"], "docker_template": "express", "default_port": 4000},
    "PostgreSQL": {"slug": "postgresql", "native_kind": "os_package", "pkg_key": "postgresql", "docker_template": "postgres", "default_port": 5432},
    "MySQL": {"slug": "mysql", "native_kind": "os_package", "pkg_key": "mysql", "docker_template": "mysql", "default_port": 3306},
    "Redis": {"slug": "redis", "native_kind": "os_package", "pkg_key": "redis", "docker_template": "redis", "default_port": 6379},
    "MongoDB": {"slug": "mongodb", "native_kind": "os_package", "pkg_key": "mongodb", "docker_template": "mongodb", "default_port": 27017},
    "Docker": {"slug": "docker", "native_kind": "os_package", "pkg_key": "docker", "docker_template": None, "default_port": 2375},
    "Nginx": {"slug": "nginx", "native_kind": "os_package", "pkg_key": "nginx", "docker_template": "nginx", "default_port": 80},
    "PHP-FPM": {"slug": "php-fpm", "native_kind": "os_package", "pkg_key": "php-fpm", "docker_template": "php-fpm", "default_port": 9000},
    "Tailwind CSS": {"slug": "tailwind", "native_kind": "node_project", "npm_packages": ["tailwindcss"], "docker_template": "tailwind", "default_port": 5175},
    "Supabase": {"slug": "supabase", "native_kind": "node_project", "npm_packages": ["supabase"], "docker_template": "supabase", "default_port": 54321},
    "Flask": {"slug": "flask", "native_kind": "python_venv", "packages": ["flask"], "docker_template": "flask", "default_port": 5000},
    "Golang": {"slug": "golang", "native_kind": "os_package", "pkg_key": "golang", "docker_template": "golang", "default_port": 8082},
    "Rust": {"slug": "rust", "native_kind": "os_package", "pkg_key": "rust", "docker_template": "rust", "default_port": 8083},
    ".NET SDK (C#)": {"slug": "dotnet", "native_kind": "os_package", "pkg_key": "dotnet", "docker_template": "dotnet", "default_port": 5000},
    "Python": {"slug": "python", "native_kind": "os_package", "pkg_key": "python", "docker_template": "python", "default_port": 8000},
    "Java (OpenJDK)": {"slug": "java", "native_kind": "os_package", "pkg_key": "java", "docker_template": "java", "default_port": 8080},
    "Ruby": {"slug": "ruby", "native_kind": "os_package", "pkg_key": "ruby", "docker_template": "ruby", "default_port": 3000},
    "Bun": {"slug": "bun", "native_kind": "os_package", "pkg_key": "bun", "docker_template": "bun", "default_port": 3000},
    "Deno": {"slug": "deno", "native_kind": "os_package", "pkg_key": "deno", "docker_template": "deno", "default_port": 8000},
    "Apache HTTP": {"slug": "apache", "native_kind": "os_package", "pkg_key": "apache", "docker_template": "apache", "default_port": 80},
    "Caddy": {"slug": "caddy", "native_kind": "os_package", "pkg_key": "caddy", "docker_template": "caddy", "default_port": 80},
    "Traefik": {"slug": "traefik", "native_kind": "os_package", "pkg_key": "traefik", "docker_template": "traefik", "default_port": 8080},
    "MariaDB": {"slug": "mariadb", "native_kind": "os_package", "pkg_key": "mariadb", "docker_template": "mariadb", "default_port": 3306},
    "SQLite": {"slug": "sqlite", "native_kind": "os_package", "pkg_key": "sqlite", "docker_template": "sqlite", "default_port": 0},
    "Memcached": {"slug": "memcached", "native_kind": "os_package", "pkg_key": "memcached", "docker_template": "memcached", "default_port": 11211},
    "RabbitMQ": {"slug": "rabbitmq", "native_kind": "os_package", "pkg_key": "rabbitmq", "docker_template": "rabbitmq", "default_port": 15672},
    "phpMyAdmin": {"slug": "phpmyadmin", "native_kind": "docker_only", "docker_template": "phpmyadmin", "default_port": 8081, "native_supported": False},
    "Git": {"slug": "git", "native_kind": "os_package", "pkg_key": "git", "docker_template": None, "default_port": 0},
    "Cloudflared": {"slug": "cloudflared", "native_kind": "os_package", "pkg_key": "cloudflared", "docker_template": "cloudflared", "default_port": 0},
    "PM2": {"slug": "pm2", "native_kind": "os_package", "pkg_key": "pm2", "docker_template": "pm2", "default_port": 9615},
    "FFmpeg": {"slug": "ffmpeg", "native_kind": "os_package", "pkg_key": "ffmpeg", "docker_template": "ffmpeg", "default_port": 0},
    "Supervisor": {"slug": "supervisor", "native_kind": "os_package", "pkg_key": "supervisor", "docker_template": "supervisor", "default_port": 9001},
    "Grafana": {"slug": "grafana", "native_kind": "os_package", "pkg_key": "grafana", "docker_template": "grafana", "default_port": 3000},
    "Prometheus": {"slug": "prometheus", "native_kind": "os_package", "pkg_key": "prometheus", "docker_template": "prometheus", "default_port": 9090},
    "MinIO": {"slug": "minio", "native_kind": "os_package", "pkg_key": "minio", "docker_template": "minio", "default_port": 9000},
    "Gitea": {"slug": "gitea", "native_kind": "os_package", "pkg_key": "gitea", "docker_template": "gitea", "default_port": 3000},
    "n8n": {"slug": "n8n", "native_kind": "os_package", "pkg_key": "n8n", "docker_template": "n8n", "default_port": 5678},
    "Portainer": {"slug": "portainer", "native_kind": "docker_only", "docker_template": "portainer", "default_port": 9443, "native_supported": False},
    "Uptime Kuma": {"slug": "uptime-kuma", "native_kind": "docker_only", "docker_template": "uptime-kuma", "default_port": 3001, "native_supported": False},
    "Ghost CMS": {"slug": "ghost", "native_kind": "docker_only", "docker_template": "ghost", "default_port": 2368, "native_supported": False},
    "NestJS": {"slug": "nestjs", "native_kind": "node_project", "npm_packages": ["express"], "docker_template": "nestjs", "default_port": 3000},
    "SvelteKit": {"slug": "svelte", "native_kind": "node_project", "npm_packages": ["vite"], "docker_template": "svelte", "default_port": 5173},
    "Spring Boot": {"slug": "spring", "native_kind": "docker_only", "docker_template": "spring", "default_port": 8080, "native_supported": False},
    "Flutter": {"slug": "flutter", "native_kind": "os_package", "pkg_key": "flutter", "docker_template": None, "default_port": 8080},
}


def _sanitize_project_name(name: str) -> str:
    cleaned = name.strip()
    if not cleaned or not _VALID_NAME_RE.match(cleaned) or ".." in cleaned:
        raise HTTPException(
            status_code=400,
            detail="Project name must use only letters, numbers, dots, underscores, or hyphens.",
        )
    return cleaned


def _safe_work_dir(app_dir: str, root_dir: str = "./") -> str:
    base = os.path.realpath(app_dir)
    sub = (root_dir or "./").strip().lstrip("/\\")
    target = os.path.realpath(os.path.join(base, sub)) if sub else base
    if target != base and not target.startswith(base + os.sep):
        raise HTTPException(status_code=400, detail="Root directory must remain inside the project folder.")
    return target


def _resolve_spec(app_name: str) -> Dict[str, Any]:
    for k, v in APP_CATALOG_SPECS.items():
        if k.lower() == app_name.lower() or v["slug"] == app_name.lower():
            return {"name": k, **v}
    slug = app_name.lower().replace(" ", "-").replace(".", "")
    return {"name": app_name, "slug": slug, "native_kind": "project_dir", "docker_template": slug, "default_port": 8080}


def _is_dotnet_runtime(runtime: Optional[str]) -> bool:
    rt = (runtime or "").lower()
    return any(k in rt for k in ("c#", ".net", "dotnet", "csharp", "aspnet"))


def _is_flutter_runtime(runtime: Optional[str]) -> bool:
    rt = (runtime or "").lower()
    return any(k in rt for k in ("flutter", "dart"))


def _find_flutter_binary() -> Optional[str]:
    return PackageManagerService.find_binary(
        ["flutter", "flutter.bat", "flutter.exe"],
        [
            r"C:\src\flutter\bin\flutter.bat",
            r"C:\flutter\bin\flutter.bat",
            r"C:\tools\flutter\bin\flutter.bat",
            r"C:\Users\*\development\flutter\bin\flutter.bat",
            r"C:\Users\*\flutter\bin\flutter.bat",
            r"C:\Users\*\fvm\default\bin\flutter.bat",
        ],
    )


def _is_flutter_project(work_dir: str) -> bool:
    pubspec = os.path.join(work_dir, "pubspec.yaml")
    if not os.path.isfile(pubspec):
        return False
    try:
        txt = open(pubspec, "r", encoding="utf-8", errors="ignore").read(8192)
        return ("sdk: flutter" in txt) or ("\nflutter:" in txt) or txt.lstrip().startswith("flutter:")
    except Exception:
        return False


def _is_prebuilt_flutter_web(work_dir: str, output_dir: str = "./") -> Optional[str]:
    out_target = os.path.join(work_dir, output_dir) if output_dir and output_dir not in ("./", ".") else work_dir
    candidates = [
        out_target,
        os.path.join(work_dir, "build", "web"),
        work_dir,
    ]
    seen = set()
    for cand in candidates:
        real = os.path.realpath(cand)
        if real in seen or not os.path.isdir(real):
            continue
        seen.add(real)
        if os.path.isfile(os.path.join(real, "index.html")):
            markers = ("flutter_bootstrap.js", "flutter.js", "main.dart.js", "flutter_service_worker.js")
            if any(os.path.isfile(os.path.join(real, m)) for m in markers):
                return real
    return None


def _find_flutter_web_dir(work_dir: str, output_dir: str = "./") -> Optional[str]:
    prebuilt = _is_prebuilt_flutter_web(work_dir, output_dir)
    if prebuilt:
        return prebuilt
    out_target = os.path.join(work_dir, output_dir) if output_dir and output_dir not in ("./", ".") else ""
    for cand in [out_target, os.path.join(work_dir, "build", "web"), os.path.join(work_dir, "web"), work_dir]:
        if cand and os.path.isfile(os.path.join(cand, "index.html")):
            return os.path.realpath(cand)
    return None


_SPA_SERVER_SCRIPT = """import argparse
import http.server
import mimetypes
import os
import socketserver
from urllib.parse import unquote, urlsplit

mimetypes.add_type("application/wasm", ".wasm")
mimetypes.add_type("application/javascript", ".mjs")
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("application/json", ".json")
mimetypes.add_type("image/svg+xml", ".svg")
mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("font/ttf", ".ttf")
mimetypes.add_type("font/otf", ".otf")


class ThreadingSPAHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def make_handler(directory):
    root = os.path.realpath(directory)

    class SPAHandler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=root, **kwargs)

        def do_GET(self):
            req_path = unquote(urlsplit(self.path).path).lstrip("/")
            full_path = os.path.realpath(os.path.join(root, req_path))
            if full_path != root and not full_path.startswith(root + os.sep):
                self.send_error(403, "Forbidden")
                return
            if os.path.isdir(full_path):
                if os.path.isfile(os.path.join(full_path, "index.html")):
                    return super().do_GET()
            if not os.path.isfile(full_path):
                if os.path.isfile(os.path.join(root, "index.html")):
                    self.path = "/index.html"
            return super().do_GET()

        def do_HEAD(self):
            req_path = unquote(urlsplit(self.path).path).lstrip("/")
            full_path = os.path.realpath(os.path.join(root, req_path))
            if full_path != root and not full_path.startswith(root + os.sep):
                self.send_error(403, "Forbidden")
                return
            if not os.path.isfile(full_path) and os.path.isfile(os.path.join(root, "index.html")):
                self.path = "/index.html"
            return super().do_HEAD()

    return SPAHandler


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--host", default="0.0.0.0")
    args = parser.parse_args()
    srv = ThreadingSPAHTTPServer((args.host, args.port), make_handler(args.dir))
    srv.serve_forever()
"""


def _ensure_spa_server_script(app_dir: str) -> str:
    os.makedirs(app_dir, exist_ok=True)
    script_path = os.path.join(app_dir, ".crosspanel_spa_server.py")
    with open(script_path, "w", encoding="utf-8") as fp:
        fp.write(_SPA_SERVER_SCRIPT)
    return script_path


def _find_dotnet_csproj(work_dir: str) -> Optional[str]:
    skip = {".git", "bin", "obj", "node_modules", "out", ".crosspanel_dotnet_out", "publish"}
    fallback: Optional[str] = None
    for root, dirs, files in os.walk(work_dir):
        dirs[:] = [d for d in dirs if d not in skip and not d.startswith(".")]
        for fname in sorted(files):
            if fname.endswith(".csproj"):
                full = os.path.join(root, fname)
                try:
                    txt = open(full, "r", encoding="utf-8", errors="ignore").read(4096)
                    if "Microsoft.NET.Sdk.Web" in txt or "<OutputType>Exe</OutputType>" in txt:
                        return full
                except Exception:
                    pass
                if fallback is None:
                    fallback = full
    return fallback


def _find_dotnet_entry_dll(work_dir: str, output_dir: str = "./") -> Optional[str]:
    out_target = os.path.join(work_dir, output_dir) if output_dir and output_dir != "./" else work_dir
    search_dirs = [
        out_target,
        os.path.join(work_dir, "out"),
        os.path.join(work_dir, ".crosspanel_dotnet_out"),
        os.path.join(work_dir, "publish"),
        work_dir,
    ]
    checked = set()
    for base_dir in search_dirs:
        real_dir = os.path.realpath(base_dir)
        if real_dir in checked or not os.path.isdir(real_dir):
            continue
        checked.add(real_dir)
        for fname in sorted(os.listdir(real_dir)):
            if fname.endswith(".runtimeconfig.json"):
                stem = fname[:-len(".runtimeconfig.json")]
                dll_cand = os.path.join(real_dir, f"{stem}.dll")
                if os.path.isfile(dll_cand):
                    return dll_cand
    return None


def _read_csproj_assembly_name(csproj_path: str) -> str:
    stem = os.path.splitext(os.path.basename(csproj_path))[0]
    try:
        content = open(csproj_path, "r", encoding="utf-8", errors="ignore").read()
        m = re.search(r"<AssemblyName>\s*([^<]+?)\s*</AssemblyName>", content)
        if m and m.group(1).strip():
            return m.group(1).strip()
    except Exception:
        pass
    return stem


def _build_runtime_env(env_map: Dict[str, str]) -> Dict[str, str]:
    merged = {**os.environ, **env_map}
    if os.name != "nt":
        extra_paths = [
            "/usr/local/share/dotnet",
            "/usr/share/dotnet",
            os.path.expanduser("~/.dotnet"),
            "/opt/homebrew/bin",
            "/opt/homebrew/share/flutter/bin",
            "/opt/flutter/bin",
            "/usr/local/flutter/bin",
            os.path.expanduser("~/development/flutter/bin"),
            os.path.expanduser("~/flutter/bin"),
            os.path.expanduser("~/fvm/default/bin"),
            os.path.expanduser("~/snap/flutter/common/flutter/bin"),
            os.path.expanduser("~/.local/bin"),
        ]
        curr = merged.get("PATH", "")
        additions = [p for p in extra_paths if p not in curr.split(":")]
        if additions:
            merged["PATH"] = ":".join([curr, *additions]) if curr else ":".join(additions)
    else:
        extra_paths = [
            os.path.expanduser(r"~\development\flutter\bin"),
            os.path.expanduser(r"~\flutter\bin"),
            os.path.expanduser(r"~\fvm\default\bin"),
            r"C:\src\flutter\bin",
            r"C:\flutter\bin",
        ]
        curr = merged.get("PATH", "")
        additions = [p for p in extra_paths if p.lower() not in [c.lower() for c in curr.split(";")]]
        if additions:
            merged["PATH"] = ";".join([curr, *additions]) if curr else ";".join(additions)
    return merged


def _infer_runtime(template_name: str, mode: str, explicit_runtime: Optional[str] = None) -> str:
    if explicit_runtime and explicit_runtime.strip():
        return explicit_runtime.strip()
    if mode == "docker":
        return "Docker"
    low = (template_name or "").lower()
    if low in ("fastapi", "django", "flask", "python"):
        return "Python"
    if low in ("wordpress", "laravel", "php-fpm", "php"):
        return "PHP"
    if low in ("golang", "go"):
        return "Go"
    if low in ("dotnet", ".net", ".net core", "c#", "csharp", "c# (.net)", "aspnet", "asp.net"):
        return "C# (.NET)"
    if low in ("flutter", "flutter web", "flutter-web", "dart"):
        return "Flutter Web"
    if low in ("nginx", "static", "static site"):
        return "Static site"
    return "Node.js"


def _default_commands_for_runtime(runtime: str, port: int, output_dir: str = "./") -> Dict[str, str]:
    rt = runtime.lower()
    if rt == "node.js":
        return {"install": "npm install", "build": "npm run build", "start": "npm start"}
    if rt == "python":
        return {"install": "pip install -r requirements.txt", "build": "", "start": f"uvicorn main:app --host 0.0.0.0 --port {port}"}
    if rt == "php":
        return {"install": "composer install", "build": "", "start": f"php -S 0.0.0.0:{port}"}
    if rt == "go":
        return {"install": "go mod download", "build": "go build -o app .", "start": "./app"}
    if _is_dotnet_runtime(rt):
        return {"install": "dotnet restore", "build": "dotnet publish -c Release -o ./out", "start": ""}
    if _is_flutter_runtime(rt):
        return {"install": "flutter pub get", "build": "flutter build web --release", "start": ""}
    if rt == "java":
        return {"install": "", "build": "mvn -B package -DskipTests", "start": "java -jar target/app.jar"}
    if rt == "ruby":
        return {"install": "bundle install", "build": "", "start": f"bundle exec rackup -o 0.0.0.0 -p {port}"}
    if rt == "static site":
        serve_dir = output_dir.strip() or "."
        return {"install": "", "build": "", "start": f"python3 -m http.server {port} --directory {serve_dir}"}
    if rt == "docker":
        return {"install": "", "build": "docker build -t app .", "start": ""}
    return {"install": "", "build": "", "start": ""}


def _parse_settings_json(row: DeployedApp) -> Dict[str, Any]:
    try:
        raw = json.loads(row.settings_json or "{}")
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def _parse_env_dict(row: DeployedApp) -> Dict[str, str]:
    out, _ = extract_app_env_dict(row)
    return out


def _apply_production_env(row: DeployedApp, prod_map: Dict[str, str]) -> None:
    clean = {str(k).strip(): str(v if v is not None else "") for k, v in prod_map.items() if str(k).strip()}
    extra = _parse_settings_json(row)
    prev_vars = extra.get("variables")
    preview_only = (
        [v for v in prev_vars if isinstance(v, dict) and v.get("environment") == "Preview"]
        if isinstance(prev_vars, list)
        else []
    )
    prod_list = [
        {"id": f"env-{row.id or 'new'}-{idx}-{k}", "name": k, "value": v, "environment": "Production"}
        for idx, (k, v) in enumerate(clean.items())
    ]
    extra["variables"] = [*prod_list, *preview_only]
    row.settings_json = json.dumps(extra)
    row.env_vars = json.dumps(clean)


def _sync_env_file(app_dir: str, work_dir: str, env_map: Dict[str, str]) -> None:
    write_project_env_files(app_dir, work_dir, format_env_text(env_map))


def _read_pid(app_dir: str) -> Optional[int]:
    pid_file = os.path.join(app_dir, ".crosspanel.pid")
    if not os.path.isfile(pid_file):
        return None
    try:
        pid = int(open(pid_file, "r", encoding="utf-8").read().strip())
        os.kill(pid, 0)
        return pid
    except Exception:
        try:
            os.remove(pid_file)
        except Exception:
            pass
        return None


def _kill_pid(app_dir: str) -> None:
    pid_file = os.path.join(app_dir, ".crosspanel.pid")
    if not os.path.isfile(pid_file):
        return
    try:
        pid = int(open(pid_file, "r", encoding="utf-8").read().strip())
        os.kill(pid, signal.SIGTERM)
    except Exception:
        pass
    try:
        os.remove(pid_file)
    except Exception:
        pass


def _is_port_busy(port: int) -> bool:
    if port < 1 or port > 65535:
        return True
    for addr in ("0.0.0.0", "127.0.0.1"):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind((addr, port))
        except OSError:
            return True
        finally:
            s.close()
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.15)
    try:
        if s.connect_ex(("127.0.0.1", port)) == 0:
            return True
    except Exception:
        pass
    finally:
        s.close()
    return False


def _find_free_port(start_port: int) -> int:
    base = max(1024, min(65000, int(start_port or 3000)))
    for cand in range(base + 1, min(base + 200, 65535)):
        if not _is_port_busy(cand):
            return cand
    return base + 1


def _identify_port_owner(port: int) -> Dict[str, Any]:
    owner = ""
    pid: Optional[int] = None
    if os.name != "nt" and shutil.which("lsof"):
        try:
            proc = subprocess.run(
                ["lsof", f"-iTCP:{port}", "-sTCP:LISTEN", "-nP"],
                capture_output=True,
                text=True,
                timeout=3.0,
            )
            lines = [ln for ln in (proc.stdout or "").splitlines() if ln.strip()]
            if len(lines) >= 2:
                parts = lines[1].split()
                if len(parts) >= 2:
                    owner = parts[0]
                    if parts[1].isdigit():
                        pid = int(parts[1])
        except Exception:
            pass
    if not owner:
        try:
            import psutil
            for conn in psutil.net_connections(kind="tcp"):
                if conn.status == "LISTEN" and conn.laddr and conn.laddr.port == port:
                    pid = conn.pid
                    if pid:
                        try:
                            owner = psutil.Process(pid).name()
                        except Exception:
                            owner = f"PID {pid}"
                    break
        except Exception:
            pass
    return {"owner": owner, "pid": pid}


def _inspect_port(port: int) -> Dict[str, Any]:
    if port < 1 or port > 65535:
        return {
            "port": port,
            "available": False,
            "owner": "",
            "pid": None,
            "suggested_port": 8080,
            "hint": "Port must be between 1 and 65535.",
        }
    if not _is_port_busy(port):
        return {
            "port": port,
            "available": True,
            "owner": "",
            "pid": None,
            "suggested_port": port,
            "hint": "",
        }
    info = _identify_port_owner(port)
    owner = info.get("owner") or "another process"
    pid = info.get("pid")
    suggested = _find_free_port(port)
    is_mac_airplay = (
        get_os_type() == "darwin"
        and port in (5000, 7000)
        and ("controlce" in owner.lower() or owner == "another process")
    )
    if is_mac_airplay:
        hint = (
            f"Port {port} is used by macOS AirPlay Receiver ({owner}"
            f"{f', PID {pid}' if pid else ''}). Disable AirPlay Receiver in "
            f"System Settings → General → AirDrop & Handoff, or use free port {suggested}."
        )
    else:
        hint = (
            f"Port {port} is already in use by {owner}"
            f"{f' (PID {pid})' if pid else ''}. Stop that process or use free port {suggested}."
        )
    return {
        "port": port,
        "available": False,
        "owner": owner,
        "pid": pid,
        "suggested_port": suggested,
        "hint": hint,
    }


def _infer_start_command(
    work_dir: str,
    runtime: str,
    port: int,
    explicit_start: str,
    output_dir: str = "./",
    app_dir: Optional[str] = None,
) -> str:
    if explicit_start and explicit_start.strip():
        return explicit_start.strip()
    if _is_flutter_runtime(runtime) or _is_prebuilt_flutter_web(work_dir, output_dir):
        flutter_web_dir = _find_flutter_web_dir(work_dir, output_dir)
        if flutter_web_dir:
            spa_script = _ensure_spa_server_script(app_dir or work_dir)
            return f'"{sys.executable}" "{spa_script}" --dir "{flutter_web_dir}" --port {port}'
    if os.path.isfile(os.path.join(work_dir, "package.json")):
        try:
            pkg = json.loads(open(os.path.join(work_dir, "package.json"), "r", encoding="utf-8").read())
            scripts = pkg.get("scripts") or {}
            if "start" in scripts:
                return f"PORT={port} npm start" if os.name != "nt" else "npm start"
        except Exception:
            pass
        for fname in ("server.js", "index.js", "app.js"):
            if os.path.isfile(os.path.join(work_dir, fname)):
                return f"PORT={port} node {fname}" if os.name != "nt" else f"node {fname}"
    if os.path.isfile(os.path.join(work_dir, "main.py")):
        return f'"{sys.executable}" -m uvicorn main:app --host 0.0.0.0 --port {port}'
    if os.path.isfile(os.path.join(work_dir, "app.py")):
        return f'"{sys.executable}" app.py'
    if os.path.isfile(os.path.join(work_dir, "index.php")):
        return f"php -S 0.0.0.0:{port}"
    dll_entry = _find_dotnet_entry_dll(work_dir, output_dir)
    if dll_entry:
        dotnet_bin = PackageManagerService.find_binary(["dotnet", "dotnet.exe"], [r"C:\Program Files\dotnet\dotnet.exe"]) or "dotnet"
        return f'"{dotnet_bin}" "{dll_entry}" --urls http://0.0.0.0:{port}'
    csproj_entry = _find_dotnet_csproj(work_dir)
    if csproj_entry and _is_dotnet_runtime(runtime):
        dotnet_bin = PackageManagerService.find_binary(["dotnet", "dotnet.exe"], [r"C:\Program Files\dotnet\dotnet.exe"]) or "dotnet"
        return f'"{dotnet_bin}" run --project "{csproj_entry}" --no-launch-profile --urls http://0.0.0.0:{port}'
    out_target = os.path.join(work_dir, output_dir) if output_dir and output_dir != "./" else work_dir
    for cand in (out_target, os.path.join(work_dir, "build", "web"), os.path.join(work_dir, "dist"), os.path.join(work_dir, "build"), work_dir):
        if os.path.isfile(os.path.join(cand, "index.html")):
            spa_script = _ensure_spa_server_script(app_dir or work_dir)
            return f'"{sys.executable}" "{spa_script}" --dir "{cand}" --port {port}'
    if runtime.lower() == "static site":
        return f'"{sys.executable}" -m http.server {port} --directory "{work_dir}"'
    return ""


class _LiveLog(list):
    """List of build log lines that mirrors every appended line into the task queue in real time."""

    def __init__(self, task_id: str, initial: Optional[List[str]] = None):
        super().__init__()
        self.task_id = task_id
        for ln in initial or []:
            self.append(ln)

    def append(self, line: Any) -> None:  # type: ignore[override]
        text = str(line if line is not None else "")
        super().append(text)
        if self.task_id and text.strip():
            TaskQueueManager.append_log(self.task_id, text)

    def extend(self, lines: Any) -> None:  # type: ignore[override]
        for ln in lines:
            self.append(ln)


# app_id -> task_id of the deployment currently building (for live log re-attach in the UI)
_ACTIVE_DEPLOY_TASKS: Dict[int, str] = {}
# Strong references so background build coroutines are not garbage-collected mid-flight
_BACKGROUND_BUILDS: set = set()


def _active_task_for(app_id: Optional[int]) -> Optional[str]:
    if not app_id:
        return None
    tid = _ACTIVE_DEPLOY_TASKS.get(int(app_id))
    if not tid:
        return None
    task = TaskQueueManager.get_logs_since(tid, 10 ** 9)
    if not task or task["status"] not in ("running", "queued"):
        _ACTIVE_DEPLOY_TASKS.pop(int(app_id), None)
        return None
    return tid


async def _run_shell_step(cmd: str, cwd: str, env_vars: Dict[str, str], log_lines: List[str], label: str, timeout: float = 180.0) -> bool:
    """Run a build step and stream stdout/stderr line-by-line into the live build log."""
    if not cmd or not cmd.strip():
        return True
    log_lines.append(f"[{label}] $ {cmd}")
    proc_env = _build_runtime_env(env_vars)
    proc_env.setdefault("CI", "true")
    proc_env.setdefault("FORCE_COLOR", "0")
    proc_env.setdefault("PYTHONUNBUFFERED", "1")
    shell_cmd = ["cmd", "/c", cmd] if os.name == "nt" else ["/bin/sh", "-c", cmd]
    try:
        proc = await asyncio.create_subprocess_exec(
            *shell_cmd,
            cwd=cwd,
            env=proc_env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
    except FileNotFoundError as exc:
        log_lines.append(f"[{label}] FAILED: command not found ({exc})")
        return False
    except Exception as exc:
        log_lines.append(f"[{label}] FAILED: {exc}")
        return False

    ansi_re = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

    async def _pump() -> None:
        assert proc.stdout is not None
        pending = b""
        while True:
            chunk = await proc.stdout.read(4096)
            if not chunk:
                break
            pending += chunk
            # Treat both \n and \r (progress bars) as line breaks
            parts = re.split(rb"\r\n|\n|\r", pending)
            pending = parts.pop() if parts else b""
            for raw in parts:
                txt = ansi_re.sub("", raw.decode("utf-8", errors="replace")).rstrip()
                if txt:
                    log_lines.append(txt)
        if pending.strip():
            log_lines.append(ansi_re.sub("", pending.decode("utf-8", errors="replace")).rstrip())

    try:
        await asyncio.wait_for(_pump(), timeout=timeout)
        rc = await asyncio.wait_for(proc.wait(), timeout=10.0)
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except Exception:
            pass
        log_lines.append(f"[{label}] FAILED: timed out after {int(timeout)}s")
        return False

    if rc != 0:
        log_lines.append(f"[{label}] FAILED (exit code {rc})")
        return False
    log_lines.append(f"[{label}] ✓ completed")
    return True


def _serialize_record(r: DeploymentRecord) -> Dict[str, Any]:
    return {
        "id": r.id,
        "app_id": r.app_id,
        "project_name": r.project_name,
        "commit_sha": r.commit_sha or f"#{r.id}",
        "message": r.message or "Deployment executed",
        "branch": r.branch or "main",
        "method": r.method or "Git push",
        "status": r.status or "Ready",
        "duration_ms": int(r.duration_ms or 0),
        "logs": r.logs or "",
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


def _serialize_project_settings(row: DeployedApp) -> Dict[str, Any]:
    s = _parse_settings_json(row)
    mode = "docker" if (row.compose_content or (row.container_id or "").startswith("docker") or (row.container_id or "").startswith("crosspanel_") or (row.source_url or "") == "docker") else "native"
    runtime = row.runtime or _infer_runtime(row.template_name, mode)
    port = int(row.port or 3000)
    defaults = _default_commands_for_runtime(runtime, port, row.output_directory or "./")

    variables = s.get("variables")
    if not isinstance(variables, list):
        env_dict = _parse_env_dict(row)
        variables = [
            {"id": f"var-{idx}", "name": k, "value": v, "environment": "Production"}
            for idx, (k, v) in enumerate(env_dict.items())
        ]

    domain = (row.domain or "").strip() or f"{row.name}.localhost"
    default_version = "latest" if runtime == "Docker" else ("stable" if _is_flutter_runtime(runtime) else "20")
    default_output = "build/web" if _is_flutter_runtime(runtime) else "./"
    return {
        "name": row.name,
        "domain": domain,
        "repo": row.source_url or "",
        "branch": row.git_branch or "main",
        "runtime": runtime,
        "version": row.runtime_version or default_version,
        "rootDirectory": row.root_directory or "./",
        "installCommand": row.install_command if row.install_command is not None else defaults["install"],
        "buildCommand": row.build_command if row.build_command is not None else defaults["build"],
        "startCommand": row.start_command if row.start_command is not None else defaults["start"],
        "outputDirectory": row.output_directory or default_output,
        "autoDeploy": bool(row.auto_deploy if row.auto_deploy is not None else True),
        "https": bool(s.get("https", False)),
        "redirectHttps": bool(s.get("redirectHttps", False)),
        "port": str(port),
        "cpu": str(s.get("cpu", "1")),
        "memory": str(s.get("memory", "1024")),
        "instances": str(s.get("instances", "1")),
        "healthPath": str(s.get("healthPath", "/")),
        "restart": str(s.get("restart", "On failure")),
        "variables": variables,
    }


async def _serialize_app(row: DeployedApp, is_docker_up: bool) -> Dict[str, Any]:
    mode = "docker" if (row.compose_content or (row.container_id or "").startswith("docker") or (row.container_id or "").startswith("crosspanel_")) else "native"
    if row.source_url == "native":
        mode = "native"
    elif row.source_url == "docker":
        mode = "docker"

    running = row.status == "running"
    app_dir = os.path.join(settings.PROJECTS_DIR, row.name)
    if row.status != "failed":
        if mode == "native":
            spec = _resolve_spec(row.template_name)
            if spec["native_kind"] == "os_package":
                info = await PackageManagerService.detect_package(spec["pkg_key"])
                running = bool(info.get("is_active"))
            else:
                running = _read_pid(app_dir) is not None
        elif is_docker_up:
            info = await DockerService.get_service_container_info(row.name)
            if info.get("installed"):
                running = bool(info.get("is_active"))
            elif row.container_id:
                res = await DockerService.run_cmd(["docker", "inspect", "--format", "{{.State.Running}}", row.container_id], timeout=4.0)
                if res["success"]:
                    running = res["stdout"].strip().lower() == "true"

    status_out = "failed" if row.status == "failed" else ("running" if running else "stopped")
    runtime = row.runtime or _infer_runtime(row.template_name, mode)
    domain = (row.domain or "").strip() or (f"{row.name}.localhost" if row.name else f"localhost:{row.port or 3000}")

    return {
        "id": row.id,
        "name": row.name,
        "template_name": row.template_name,
        "status": status_out,
        "port": row.port or 3000,
        "mode": mode,
        "container_id": row.container_id,
        "env_vars": row.env_vars,
        "source_url": row.source_url,
        "branch": row.git_branch or "main",
        "domain": domain,
        "runtime": runtime,
        "runtime_version": row.runtime_version or ("latest" if mode == "docker" else "20"),
        "deploy_method": row.deploy_method or "Git push",
        "builds_count": int(row.builds_count or 1),
        "last_commit": row.last_commit or "",
        "webhook_token": row.webhook_token or "",
        "webhook_url": f"/api/deploy/webhook/{row.webhook_token}" if row.webhook_token else "",
        "auto_deploy": bool(row.auto_deploy if row.auto_deploy is not None else True),
        "git_connection_id": row.git_connection_id,
        "settings": _serialize_project_settings(row),
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


async def _resolve_git_connection(
    db: AsyncSession,
    git_connection_id: Optional[int],
    repo_url: Optional[str],
) -> Optional[GitConnection]:
    if git_connection_id:
        conn = await db.get(GitConnection, git_connection_id)
        if conn:
            return conn
    clean_url = (repo_url or "").strip().lower()
    if clean_url and "://" in clean_url:
        target_host = urlparse(clean_url).netloc.lower()
        conns = (await db.execute(select(GitConnection).where(GitConnection.status == "connected"))).scalars().all()
        for c in conns:
            c_host = urlparse(c.base_url or "").netloc.lower()
            if (c.provider == "github" and target_host == "github.com") or (c.provider == "gitlab" and (target_host in c_host or target_host == "gitlab.com")):
                return c
    return None


async def _sync_website_entry(db: AsyncSession, app_row: DeployedApp, app_dir: str) -> None:
    domain = (app_row.domain or "").strip().lower()
    if not domain:
        return
    proj_settings = _serialize_project_settings(app_row)
    work_dir = _safe_work_dir(app_dir, app_row.root_directory or "./")
    doc_root = work_dir if os.path.isdir(work_dir) else app_dir
    if _is_flutter_runtime(app_row.runtime):
        f_web = _find_flutter_web_dir(work_dir, app_row.output_directory or "./")
        if f_web and os.path.isdir(f_web):
            doc_root = f_web
    prod_env, _ = extract_app_env_dict(app_row)
    env_text = format_env_text(prod_env)
    if not env_text:
        for cand_dir in (doc_root, app_dir):
            env_file = os.path.join(cand_dir, ".env")
            if os.path.isfile(env_file):
                try:
                    raw = open(env_file, "r", encoding="utf-8", errors="replace").read()
                    parsed_disk = parse_env_text(raw)
                    # Only expose non-trivial user variables if present
                    user_vars = {k: v for k, v in parsed_disk.items() if k not in ("PORT",)}
                    if user_vars:
                        env_text = format_env_text(user_vars)
                        break
                except Exception:
                    pass
    env_enabled = bool(env_text.strip())

    is_proxy = app_row.runtime != "Static site" and app_row.runtime != "PHP"
    target = f"http://127.0.0.1:{app_row.port or 3000}" if is_proxy else ""
    existing_by_app = (await db.execute(select(Website).where(Website.source_app == app_row.name))).scalar_one_or_none()
    existing_by_dom = (await db.execute(select(Website).where(Website.domain == domain))).scalar_one_or_none()
    site = existing_by_app or existing_by_dom
    if site:
        site.domain = domain
        site.root = doc_root
        site.port = str(app_row.port or 3000)
        site.runtime = app_row.runtime or site.runtime
        site.target = target or site.target
        site.active = app_row.status == "running"
        site.ssl = bool(proj_settings.get("https", site.ssl))
        site.redirect = bool(proj_settings.get("redirectHttps", site.redirect))
        site.env_enabled = env_enabled
        site.env_vars = env_text
        site.source_app = app_row.name
    else:
        db.add(
            Website(
                domain=domain,
                project_type="Proxy Project" if is_proxy else "Website",
                root=doc_root,
                runtime=app_row.runtime or "Node.js",
                engine="Nginx",
                mode="Docker" if (app_row.container_id or "").startswith("crosspanel_") else "Native",
                port=str(app_row.port or 3000),
                target=target,
                ssl=bool(proj_settings.get("https", False)),
                redirect=bool(proj_settings.get("redirectHttps", False)),
                active=(app_row.status == "running"),
                env_enabled=env_enabled,
                env_vars=env_text,
                source_app=app_row.name,
            )
        )


async def _execute_deployment_build(
    db: AsyncSession,
    app_row: DeployedApp,
    app_dir: str,
    trigger_method: str,
    task_id: str,
) -> Dict[str, Any]:
    """Run build & startup pipeline (native or docker) and save a real DeploymentRecord."""
    t0 = time.monotonic()
    log_lines: List[str] = [f"Starting {trigger_method} deployment for '{app_row.name}' ({app_row.runtime})..."]
    work_dir = _safe_work_dir(app_dir, app_row.root_directory or "./")
    os.makedirs(work_dir, exist_ok=True)
    port = int(app_row.port or 3000)

    csproj_path = _find_dotnet_csproj(work_dir)
    entry_dll = _find_dotnet_entry_dll(work_dir, app_row.output_directory or "./")
    is_dotnet = _is_dotnet_runtime(app_row.runtime or "") or bool(csproj_path) or bool(entry_dll)
    has_pubspec = _is_flutter_project(work_dir)
    prebuilt_flutter_dir = _is_prebuilt_flutter_web(work_dir, app_row.output_directory or "./")
    is_flutter = _is_flutter_runtime(app_row.runtime or "") or has_pubspec or bool(prebuilt_flutter_dir)
    if is_flutter and (not app_row.runtime or app_row.runtime == "Static site"):
        app_row.runtime = "Flutter Web"
    if is_flutter and (not app_row.output_directory or app_row.output_directory in ("./", ".")) and has_pubspec:
        app_row.output_directory = "build/web"

    env_map = _parse_env_dict(app_row)
    env_map["PORT"] = str(port)
    if is_dotnet:
        env_map.setdefault("ASPNETCORE_URLS", f"http://0.0.0.0:{port}")
        env_map.setdefault("DOTNET_URLS", f"http://0.0.0.0:{port}")
        env_map.setdefault("ASPNETCORE_ENVIRONMENT", "Production")
    _sync_env_file(app_dir, work_dir, env_map)

    commit_sha = app_row.last_commit or ""
    commit_msg = f"{trigger_method} deployment"
    if os.path.isdir(os.path.join(app_dir, ".git")):
        git_bin = PackageManagerService.find_binary(["git", "git.exe"])
        if git_bin:
            log_res = await PackageManagerService.run_exec([git_bin, "log", "-1", "--format=%h|||%s"], cwd=app_dir, timeout=15.0)
            if log_res.get("success") and "|||" in (log_res.get("stdout") or ""):
                sha, msg = log_res["stdout"].strip().split("|||", 1)
                commit_sha = sha.strip()
                commit_msg = msg.strip()[:240]
                app_row.last_commit = commit_sha

    mode = "docker" if (app_row.source_url == "docker" or (app_row.container_id or "").startswith("crosspanel_") or (app_row.runtime or "").lower() == "docker") else "native"
    build_ok = True

    if app_row.install_command:
        if not await _run_shell_step(app_row.install_command, work_dir, env_map, log_lines, "install", timeout=240.0):
            build_ok = False
    if build_ok and app_row.build_command:
        if not await _run_shell_step(app_row.build_command, work_dir, env_map, log_lines, "build", timeout=240.0):
            build_ok = False

    if build_ok:
        if mode == "docker":
            compose_path = os.path.join(work_dir, "docker-compose.yml")
            dockerfile_path = os.path.join(work_dir, "Dockerfile")
            if not os.path.isfile(compose_path) and not os.path.isfile(dockerfile_path) and is_dotnet and csproj_path:
                ver_match = re.search(r"(\d+\.\d+)", app_row.runtime_version or "8.0")
                dotnet_ver = ver_match.group(1) if ver_match else "8.0"
                rel_csproj = os.path.relpath(csproj_path, work_dir).replace("\\", "/")
                asm_name = _read_csproj_assembly_name(csproj_path)
                with open(dockerfile_path, "w", encoding="utf-8") as df:
                    df.write(
                        f"FROM mcr.microsoft.com/dotnet/sdk:{dotnet_ver} AS build\n"
                        "WORKDIR /src\n"
                        "COPY . .\n"
                        f'RUN dotnet restore "{rel_csproj}" && dotnet publish "{rel_csproj}" -c Release -o /app/publish /p:UseAppHost=false\n'
                        f"FROM mcr.microsoft.com/dotnet/aspnet:{dotnet_ver}\n"
                        "WORKDIR /app\n"
                        "COPY --from=build /app/publish .\n"
                        f"ENV ASPNETCORE_URLS=http://+:{port}\n"
                        f"EXPOSE {port}\n"
                        f'ENTRYPOINT ["dotnet", "{asm_name}.dll"]\n'
                    )
                log_lines.append(f"[docker] Generated .NET {dotnet_ver} multi-stage Dockerfile for {asm_name}.dll")
            elif not os.path.isfile(compose_path) and not os.path.isfile(dockerfile_path) and is_flutter:
                nginx_spa_conf = (
                    f"server {{\n"
                    f"    listen {port};\n"
                    f"    server_name _;\n"
                    f"    root /usr/share/nginx/html;\n"
                    f"    index index.html;\n"
                    f"    location / {{\n"
                    f"        try_files $uri $uri/ /index.html;\n"
                    f"    }}\n"
                    f"}}\n"
                )
                with open(os.path.join(work_dir, ".crosspanel_nginx.conf"), "w", encoding="utf-8") as nf:
                    nf.write(nginx_spa_conf)
                if prebuilt_flutter_dir and not has_pubspec:
                    rel_web = os.path.relpath(prebuilt_flutter_dir, work_dir).replace("\\", "/")
                    with open(dockerfile_path, "w", encoding="utf-8") as df:
                        df.write(
                            "FROM nginx:alpine\n"
                            "COPY .crosspanel_nginx.conf /etc/nginx/conf.d/default.conf\n"
                            f"COPY {rel_web} /usr/share/nginx/html\n"
                            f"EXPOSE {port}\n"
                        )
                    log_lines.append("[docker] Generated Nginx SPA Dockerfile for pre-built Flutter Web bundle")
                else:
                    ver_tag = (app_row.runtime_version or "stable").strip() or "stable"
                    if ver_tag not in ("stable", "beta", "master") and not re.match(r"^\d+\.\d+", ver_tag):
                        ver_tag = "stable"
                    with open(dockerfile_path, "w", encoding="utf-8") as df:
                        df.write(
                            f"FROM ghcr.io/cirruslabs/flutter:{ver_tag} AS build\n"
                            "WORKDIR /app\n"
                            "COPY . .\n"
                            "RUN flutter pub get && flutter build web --release\n"
                            "FROM nginx:alpine\n"
                            "COPY .crosspanel_nginx.conf /etc/nginx/conf.d/default.conf\n"
                            "COPY --from=build /app/build/web /usr/share/nginx/html\n"
                            f"EXPOSE {port}\n"
                        )
                    log_lines.append(f"[docker] Generated Flutter Web ({ver_tag}) multi-stage Dockerfile with Nginx SPA fallback")

            if os.path.isfile(compose_path):
                dc_res = await DockerService.run_cmd(["docker", "compose", "up", "-d", "--build"], cwd=work_dir, timeout=240.0)
                if dc_res.get("stdout"):
                    log_lines.extend(dc_res["stdout"].splitlines()[-40:])
                if dc_res.get("stderr"):
                    log_lines.extend(dc_res["stderr"].splitlines()[-40:])
                build_ok = bool(dc_res.get("success"))
            elif os.path.isfile(dockerfile_path):
                cname = f"crosspanel_{app_row.name}"
                img = f"crosspanel-app-{app_row.name.lower()}:latest"
                await DockerService.run_cmd(["docker", "rm", "-f", cname], timeout=15.0)
                b_res = await DockerService.run_cmd(["docker", "build", "-t", img, "."], cwd=work_dir, timeout=240.0)
                if b_res.get("stdout"):
                    log_lines.extend(b_res["stdout"].splitlines()[-40:])
                if b_res.get("stderr"):
                    log_lines.extend(b_res["stderr"].splitlines()[-40:])
                if b_res.get("success"):
                    docker_env_args = ["-e", f"PORT={port}"]
                    for ek, ev in env_map.items():
                        docker_env_args.extend(["-e", f"{ek}={ev}"])
                    r_res = await DockerService.run_cmd(["docker", "run", "-d", "--name", cname, "-p", f"{port}:{port}", *docker_env_args, img], cwd=work_dir, timeout=60.0)
                    build_ok = bool(r_res.get("success"))
                    if r_res.get("stderr"):
                        log_lines.append(r_res["stderr"])
                    app_row.container_id = cname
                else:
                    build_ok = False
            else:
                log_lines.append("[docker] No Dockerfile or docker-compose.yml found; writing app manifest and checking compose...")
                if app_row.compose_content:
                    d_res = await DockerService.deploy_custom_compose(app_row.name, app_row.compose_content)
                    build_ok = bool(d_res.get("success"))
                    log_lines.append(d_res.get("message") or "")
        else:
            if is_dotnet and csproj_path and not app_row.build_command and not app_row.start_command and not _find_dotnet_entry_dll(work_dir, app_row.output_directory or "./"):
                dotnet_bin = PackageManagerService.find_binary(["dotnet", "dotnet.exe"], [r"C:\Program Files\dotnet\dotnet.exe"])
                if not dotnet_bin:
                    log_lines.append("[dotnet] FAILED: .NET SDK (dotnet) is not installed on this host. Install .NET 8/9 SDK or switch Deployment Target to Docker Container.")
                    build_ok = False
                else:
                    pub_dir = os.path.join(work_dir, ".crosspanel_dotnet_out")
                    if not await _run_shell_step(f'"{dotnet_bin}" publish "{csproj_path}" -c Release -o "{pub_dir}"', work_dir, env_map, log_lines, "dotnet publish", timeout=240.0):
                        build_ok = False

            if build_ok and is_flutter:
                if prebuilt_flutter_dir and not has_pubspec:
                    log_lines.append(f"[flutter] Detected pre-built Flutter Web bundle in {prebuilt_flutter_dir} — serving directly.")
                elif has_pubspec and not app_row.build_command:
                    flutter_bin = _find_flutter_binary()
                    if not flutter_bin:
                        if prebuilt_flutter_dir:
                            log_lines.append(f"[flutter] Flutter SDK not installed; serving existing pre-built bundle at {prebuilt_flutter_dir}.")
                        else:
                            log_lines.append("[flutter] FAILED: Flutter SDK (flutter) is not installed on this host. Install Flutter SDK, upload a pre-built build/web ZIP, or switch Deployment Target to Docker Container.")
                            build_ok = False
                    else:
                        if not app_row.install_command:
                            if not await _run_shell_step(f'"{flutter_bin}" pub get', work_dir, env_map, log_lines, "flutter pub get", timeout=240.0):
                                build_ok = False
                        if build_ok:
                            if not await _run_shell_step(f'"{flutter_bin}" build web --release', work_dir, env_map, log_lines, "flutter build web", timeout=420.0):
                                build_ok = False

            if build_ok:
                start_cmd_str = _infer_start_command(
                    work_dir,
                    app_row.runtime or "Node.js",
                    port,
                    app_row.start_command or "",
                    app_row.output_directory or "./",
                    app_dir=app_dir,
                )
                had_prev_pid = _read_pid(app_dir) is not None
                _kill_pid(app_dir)
                if had_prev_pid:
                    await asyncio.sleep(0.2)
                runtime_log_path = os.path.join(app_dir, "runtime.log")
                shell_cmd = ["cmd", "/c", start_cmd_str] if os.name == "nt" else ["/bin/sh", "-c", start_cmd_str]
                with open(os.path.join(app_dir, ".crosspanel_manifest.json"), "w", encoding="utf-8") as mf:
                    json.dump(
                        {
                            "name": app_row.name,
                            "runtime": app_row.runtime,
                            "port": port,
                            "work_dir": work_dir,
                            "start_cmd": shell_cmd if start_cmd_str else [],
                            "start_command_str": start_cmd_str,
                        },
                        mf,
                        indent=2,
                    )
                if start_cmd_str:
                    port_check = _inspect_port(port)
                    if not port_check["available"]:
                        log_lines.append(f"[start] FAILED: {port_check['hint']}")
                        build_ok = False
                    else:
                        log_lines.append(f"[start] Launching {start_cmd_str} in {work_dir}")
                        out_fp = open(runtime_log_path, "wb")
                        proc = subprocess.Popen(
                            shell_cmd,
                            cwd=work_dir,
                            env=_build_runtime_env(env_map),
                            stdout=out_fp,
                            stderr=out_fp,
                            start_new_session=True,
                        )
                        with open(os.path.join(app_dir, ".crosspanel.pid"), "w", encoding="utf-8") as pf:
                            pf.write(str(proc.pid))
                        await asyncio.sleep(0.45)
                        exit_code = proc.poll()
                        if exit_code is not None:
                            _kill_pid(app_dir)
                            err_tail = ""
                            try:
                                err_tail = open(runtime_log_path, "r", encoding="utf-8", errors="replace").read().strip()
                            except Exception:
                                pass
                            log_lines.append(f"[start] FAILED: Process exited immediately with code {exit_code}.")
                            if err_tail:
                                log_lines.extend(err_tail.splitlines()[-20:])
                            build_ok = False
                        else:
                            log_lines.append(f"[start] Process running PID {proc.pid} on port {port}")
                else:
                    log_lines.append("[start] Files staged cleanly (add a Start command in Settings to keep a background daemon running).")

    duration_ms = int((time.monotonic() - t0) * 1000)
    app_row.status = "running" if build_ok else "failed"
    app_row.builds_count = int(app_row.builds_count or 0) + 1
    app_row.updated_at = datetime.utcnow()

    with open(os.path.join(app_dir, "build.log"), "w", encoding="utf-8") as bf:
        bf.write("\n".join(log_lines) + "\n")

    rec = DeploymentRecord(
        app_id=app_row.id,
        project_name=app_row.name,
        commit_sha=commit_sha or f"b{app_row.builds_count}",
        message=commit_msg,
        branch=app_row.git_branch or "main",
        method=trigger_method,
        status="Ready" if build_ok else "Failed",
        duration_ms=duration_ms,
        logs="\n".join(log_lines),
    )
    db.add(rec)
    await _sync_website_entry(db, app_row, app_dir)
    await db.commit()
    await db.refresh(app_row)
    await db.refresh(rec)

    for ln in log_lines:
        TaskQueueManager.append_log(task_id, ln)
    fail_reason = ""
    if not build_ok:
        for ln in reversed(log_lines):
            if "FAILED:" in ln:
                fail_reason = ln.split("FAILED:", 1)[1].strip()
                break
    summary = (
        f"Deployed {app_row.name} on port {port} ({duration_ms} ms)"
        if build_ok
        else (f"{app_row.name} failed: {fail_reason}" if fail_reason else f"Deployment failed for {app_row.name} ({duration_ms} ms)")
    )
    TaskQueueManager.complete_task(task_id, success=build_ok, message=summary)
    emit_sync_event("deployment", "deployed", project_name=app_row.name, domain=app_row.domain or "")

    return {"success": build_ok, "message": summary, "record": _serialize_record(rec), "logs": "\n".join(log_lines)}


async def _detect_app_status(
    spec: Dict[str, Any],
    docker_available: Optional[bool] = None,
    docker_containers: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    slug = spec["slug"]
    native_kind = spec["native_kind"]
    native_supported = bool(spec.get("native_supported", native_kind != "docker_only"))
    native_installed = False
    native_running = False
    native_version = ""
    install_cmd = ""
    uninstall_cmd = ""
    pkg_manager = native_kind

    if native_kind == "os_package":
        info = await PackageManagerService.detect_package(spec["pkg_key"])
        native_installed = bool(info.get("installed"))
        native_running = bool(info.get("is_active"))
        native_version = info.get("version") or ""
        install_cmd = info.get("install_command") or ""
        uninstall_cmd = info.get("uninstall_command") or ""
        pkg_manager = info.get("manager") or native_kind
    elif native_supported:
        app_dir = os.path.join(settings.PROJECTS_DIR, f"{slug}-native")
        marker = os.path.join(app_dir, ".crosspanel_manifest.json")
        if os.path.isfile(marker):
            native_installed = True
            try:
                meta = json.loads(open(marker, "r", encoding="utf-8").read())
                native_version = meta.get("version", "")
            except Exception:
                pass
            native_running = _read_pid(app_dir) is not None

    if docker_available is None:
        docker_available = await DockerService.is_docker_running()
    docker_installed = False
    docker_running = False
    if docker_available:
        d_info = await DockerService.get_service_container_info(slug)
        if d_info.get("installed"):
            docker_installed = True
            docker_running = bool(d_info.get("is_active"))
        else:
            containers = docker_containers if docker_containers is not None else await DockerService.list_containers()
            for c in containers:
                cname = (c.get("Names") or "").lower()
                if f"{slug}_" in cname or f"crosspanel_{slug}" in cname or f"{slug}-docker" in cname:
                    docker_installed = True
                    state = (c.get("State") or "").lower()
                    if state == "running":
                        docker_running = True
                    break

    return {
        "name": spec["name"],
        "slug": slug,
        "native_kind": native_kind,
        "native_supported": native_supported,
        "native_installed": native_installed,
        "native_running": native_running,
        "native_version": native_version,
        "docker_installed": docker_installed,
        "docker_running": docker_running,
        "docker_available": docker_available,
        "docker_supported": spec.get("docker_template") is not None,
        "installed": native_installed or docker_installed,
        "running": native_running or docker_running,
        "install_command": install_cmd,
        "uninstall_command": uninstall_cmd,
        "package_manager": pkg_manager,
        "supported_os": ["linux", "darwin", "windows"],
        "os_type": get_os_type(),
    }


async def _install_native_app(spec: Dict[str, Any], instance_name: str, port: int, version: str) -> Dict[str, Any]:
    kind = spec["native_kind"]
    slug = spec["slug"]

    if kind == "docker_only" or spec.get("native_supported") is False:
        return {
            "success": False,
            "requires_terminal": False,
            "message": f"{spec['name']} runs as a Docker container. Switch Execution Engine to Docker.",
        }

    if kind == "os_package":
        return await PackageManagerService.install_package(spec["pkg_key"], version=version)

    app_dir = os.path.join(settings.PROJECTS_DIR, instance_name)
    os.makedirs(app_dir, exist_ok=True)
    log_file = os.path.join(app_dir, "runtime.log")

    if kind == "python_venv":
        venv_dir = os.path.join(app_dir, ".venv")
        py_bin = sys.executable
        if not os.path.isdir(venv_dir):
            res = await PackageManagerService.run_exec([py_bin, "-m", "venv", venv_dir], timeout=120.0)
            if not res["success"]:
                return {"success": False, "requires_terminal": False, "message": res["stderr"] or "Failed to create Python venv"}
        pip_bin = os.path.join(venv_dir, "Scripts" if os.name == "nt" else "bin", "pip")
        vpy_bin = os.path.join(venv_dir, "Scripts" if os.name == "nt" else "bin", "python")
        pkgs = spec.get("packages", [])
        if pkgs:
            pip_res = await PackageManagerService.run_exec([pip_bin, "install", "--quiet"] + pkgs, timeout=240.0)
            if not pip_res["success"]:
                return {"success": False, "requires_terminal": False, "message": pip_res["stderr"] or "pip install failed", "output": pip_res["stderr"]}

        if slug == "fastapi":
            with open(os.path.join(app_dir, "main.py"), "w", encoding="utf-8") as f:
                f.write('from fastapi import FastAPI\napp = FastAPI()\n\n@app.get("/")\ndef root():\n    return {"app": "FastAPI", "managed_by": "CrossPanel"}\n')
            start_cmd = [vpy_bin, "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", str(port)]
        elif slug == "flask":
            with open(os.path.join(app_dir, "app.py"), "w", encoding="utf-8") as f:
                f.write(f'from flask import Flask\napp = Flask(__name__)\n\n@app.route("/")\ndef index():\n    return {{"app": "Flask", "managed_by": "CrossPanel"}}\n\nif __name__ == "__main__":\n    app.run(host="0.0.0.0", port={port})\n')
            start_cmd = [vpy_bin, "app.py"]
        else:
            if not os.path.isfile(os.path.join(app_dir, "manage.py")):
                await PackageManagerService.run_exec([vpy_bin, "-m", "django", "startproject", "sitecore", "."], cwd=app_dir, timeout=60.0)
            start_cmd = [vpy_bin, "manage.py", "runserver", f"0.0.0.0:{port}"]

    elif kind == "node_project":
        npm_bin = PackageManagerService.find_binary(["npm", "npm.cmd"])
        if not npm_bin:
            return {
                "success": False,
                "requires_terminal": False,
                "message": "Node.js / npm is not installed on this host. Install Node.js first or use Docker mode.",
            }
        pkg_json = os.path.join(app_dir, "package.json")
        if not os.path.isfile(pkg_json):
            with open(pkg_json, "w", encoding="utf-8") as f:
                json.dump({"name": instance_name, "version": "1.0.0", "private": True}, f, indent=2)
        npm_pkgs = spec.get("npm_packages", [])
        if npm_pkgs:
            npm_res = await PackageManagerService.run_exec([npm_bin, "install", "--no-audit", "--no-fund"] + npm_pkgs, cwd=app_dir, timeout=240.0)
            if not npm_res["success"]:
                return {"success": False, "requires_terminal": False, "message": npm_res["stderr"] or "npm install failed"}

        node_bin = PackageManagerService.find_binary(["node", "node.exe"]) or "node"
        with open(os.path.join(app_dir, "server.js"), "w", encoding="utf-8") as f:
            f.write(
                f"const http = require('http');\n"
                f"const s = http.createServer((req, res) => {{ res.writeHead(200, {{'Content-Type': 'application/json'}}); res.end(JSON.stringify({{app: '{spec['name']}', managed_by: 'CrossPanel'}})); }});\n"
                f"s.listen({port}, '0.0.0.0');\n"
            )
        start_cmd = [node_bin, "server.js"]

    elif kind == "php_archive":
        zip_path = os.path.join(app_dir, "wordpress.zip")
        if not os.path.isfile(os.path.join(app_dir, "wp-config-sample.php")):
            try:
                urllib.request.urlretrieve("https://wordpress.org/latest.zip", zip_path)
                with zipfile.ZipFile(zip_path, "r") as zf:
                    zf.extractall(app_dir)
                wp_sub = os.path.join(app_dir, "wordpress")
                if os.path.isdir(wp_sub):
                    for item in os.listdir(wp_sub):
                        shutil.move(os.path.join(wp_sub, item), os.path.join(app_dir, item))
                    os.rmdir(wp_sub)
                os.remove(zip_path)
            except Exception as e:
                return {"success": False, "requires_terminal": False, "message": f"Failed to download WordPress: {e}"}
        php_bin = PackageManagerService.find_binary(["php", "php.exe"])
        start_cmd = [php_bin, "-S", f"0.0.0.0:{port}", "-t", app_dir] if php_bin else []

    else:
        os.makedirs(app_dir, exist_ok=True)
        with open(os.path.join(app_dir, "index.php"), "w", encoding="utf-8") as f:
            f.write(f"<?php echo 'CrossPanel {spec['name']} Native Ready'; ?>\n")
        php_bin = PackageManagerService.find_binary(["php", "php.exe"])
        start_cmd = [php_bin, "-S", f"0.0.0.0:{port}", "-t", app_dir] if php_bin else []

    with open(os.path.join(app_dir, ".crosspanel_manifest.json"), "w", encoding="utf-8") as f:
        json.dump({"name": spec["name"], "slug": slug, "version": version, "port": port, "start_cmd": start_cmd}, f, indent=2)

    if start_cmd:
        _kill_pid(app_dir)
        out_fp = open(log_file, "ab")
        proc = subprocess.Popen(start_cmd, cwd=app_dir, stdout=out_fp, stderr=out_fp, start_new_session=True)
        with open(os.path.join(app_dir, ".crosspanel.pid"), "w", encoding="utf-8") as f:
            f.write(str(proc.pid))

    return {
        "success": True,
        "requires_terminal": False,
        "app_dir": app_dir,
        "message": f"{spec['name']} installed natively in {app_dir} (port {port}).",
    }


@router.get("/templates")
async def get_templates():
    return [
        {
            "name": key,
            "display_name": val["name"],
            "description": val["description"],
            "category": val["category"],
            "default_port": val["default_port"],
            "env_defaults": val["default_env"],
        }
        for key, val in DockerService.TEMPLATES.items()
    ]


_DEPLOY_RUNTIME_SPECS: List[Dict[str, Any]] = [
    {
        "name": "Node.js",
        "binaries": ["node", "node.exe"],
        "win_globs": [r"C:\Program Files\nodejs\node.exe"],
        "version_args": ["-v"],
        "versions": ["18", "20", "22"],
        "note": "npm / pnpm / yarn builds",
        "default_port": 3000,
        "install_command": "npm install",
        "build_command": "npm run build",
        "start_command": "npm start",
        "output_directory": "dist",
    },
    {
        "name": "Python",
        "binaries": ["python3", "python", "python.exe"],
        "win_globs": [r"C:\Program Files\Python*\python.exe", r"C:\Users\*\AppData\Local\Programs\Python\Python*\python.exe"],
        "version_args": ["--version"],
        "versions": ["3.10", "3.11", "3.12"],
        "note": "FastAPI, Django, Flask & Gunicorn",
        "default_port": 8000,
        "install_command": "pip install -r requirements.txt",
        "build_command": "",
        "start_command": "uvicorn main:app --host 0.0.0.0 --port 8000",
        "output_directory": "./",
    },
    {
        "name": "PHP",
        "binaries": ["php", "php.exe"],
        "win_globs": [r"C:\laragon\bin\php\*\php.exe", r"C:\php\php.exe", r"C:\tools\php*\php.exe"],
        "version_args": ["-v"],
        "versions": ["8.1", "8.2", "8.3"],
        "note": "Laravel, WordPress & Composer",
        "default_port": 8000,
        "install_command": "composer install",
        "build_command": "",
        "start_command": "php -S 0.0.0.0:8000",
        "output_directory": "./",
    },
    {
        "name": "Go",
        "binaries": ["go", "go.exe"],
        "win_globs": [r"C:\Program Files\Go\bin\go.exe"],
        "version_args": ["version"],
        "versions": ["1.21", "1.22", "1.23"],
        "note": "Compiled single binary",
        "default_port": 8080,
        "install_command": "go mod download",
        "build_command": "go build -o app .",
        "start_command": "./app",
        "output_directory": "./",
    },
    {
        "name": "C# (.NET)",
        "binaries": ["dotnet", "dotnet.exe"],
        "win_globs": [r"C:\Program Files\dotnet\dotnet.exe"],
        "version_args": ["--version"],
        "versions": ["8.0", "9.0", "10.0"],
        "note": "ASP.NET Core, Blazor & Minimal APIs",
        "default_port": 5000,
        "install_command": "dotnet restore",
        "build_command": "dotnet publish -c Release -o ./out",
        "start_command": "",
        "output_directory": "./out",
    },
    {
        "name": "Java",
        "binaries": ["java", "java.exe"],
        "win_globs": [r"C:\Program Files\Eclipse Adoptium\jdk-*\bin\java.exe", r"C:\Program Files\Java\jdk-*\bin\java.exe"],
        "version_args": ["-version"],
        "versions": ["17", "21"],
        "note": "Spring Boot & Maven/Gradle",
        "default_port": 8080,
        "install_command": "",
        "build_command": "mvn -B package -DskipTests",
        "start_command": "java -jar target/app.jar",
        "output_directory": "./",
    },
    {
        "name": "Ruby",
        "binaries": ["ruby", "ruby.exe"],
        "win_globs": [r"C:\Ruby*\bin\ruby.exe"],
        "version_args": ["-v"],
        "versions": ["3.2", "3.3"],
        "note": "Rails & Puma apps",
        "default_port": 3000,
        "install_command": "bundle install",
        "build_command": "",
        "start_command": "bundle exec rackup -o 0.0.0.0 -p 3000",
        "output_directory": "./",
    },
    {
        "name": "Flutter Web",
        "binaries": ["flutter", "flutter.bat", "flutter.exe"],
        "win_globs": [
            r"C:\src\flutter\bin\flutter.bat",
            r"C:\flutter\bin\flutter.bat",
            r"C:\tools\flutter\bin\flutter.bat",
            r"C:\Users\*\development\flutter\bin\flutter.bat",
            r"C:\Users\*\flutter\bin\flutter.bat",
            r"C:\Users\*\fvm\default\bin\flutter.bat",
        ],
        "version_args": ["--version"],
        "versions": ["stable", "3.24", "3.27", "3.29"],
        "note": "flutter pub get & flutter build web --release (SPA hosting)",
        "default_port": 8080,
        "install_command": "flutter pub get",
        "build_command": "flutter build web --release",
        "start_command": "",
        "output_directory": "build/web",
    },
    {
        "name": "Static site",
        "always_installed": True,
        "binaries": [],
        "win_globs": [],
        "version_args": [],
        "versions": ["HTML/JS/CSS"],
        "note": "SPA / static hosting (HTML, React dist, pre-built Flutter Web)",
        "default_port": 8080,
        "install_command": "",
        "build_command": "",
        "start_command": "",
        "output_directory": "./",
    },
    {
        "name": "Docker",
        "binaries": ["docker", "docker.exe"],
        "win_globs": [r"C:\Program Files\Docker\Docker\resources\bin\docker.exe"],
        "version_args": ["--version"],
        "versions": ["latest"],
        "note": "Build from Dockerfile or Compose",
        "default_port": 3000,
        "install_command": "",
        "build_command": "docker build -t app .",
        "start_command": "",
        "output_directory": "./",
    },
]


def _extract_version_number(raw: str) -> str:
    txt = (raw or "").strip()
    if not txt:
        return ""
    m = re.search(r"(?<![0-9.])(?:v|go)?(\d+\.\d+(?:\.\d+)?)", txt, re.IGNORECASE)
    if m:
        return m.group(1)
    first_line = txt.splitlines()[0].strip()
    return first_line[:32]


def _read_flutter_sdk_version_file(flutter_bin: str) -> str:
    try:
        real_bin = os.path.realpath(flutter_bin)
        sdk_root = os.path.dirname(os.path.dirname(real_bin))
        for fname in ("version", os.path.join("bin", "cache", "flutter.version.json")):
            cand = os.path.join(sdk_root, fname)
            if os.path.isfile(cand):
                raw = open(cand, "r", encoding="utf-8", errors="ignore").read(1024).strip()
                if fname.endswith(".json"):
                    data = json.loads(raw)
                    ver = str(data.get("frameworkVersion") or data.get("flutterVersion") or "").strip()
                    if ver:
                        return ver
                elif raw:
                    return raw.splitlines()[0].strip()
    except Exception:
        pass
    return ""


async def _probe_single_runtime(spec: Dict[str, Any], docker_running: bool) -> Dict[str, Any]:
    name = spec["name"]
    base_versions = list(spec.get("versions") or [])
    result = {
        "name": name,
        "installed": False,
        "running": False,
        "detected_version": "",
        "versions": base_versions,
        "binary": "",
        "note": spec.get("note", ""),
        "default_port": int(spec.get("default_port", 3000)),
        "install_command": spec.get("install_command", ""),
        "build_command": spec.get("build_command", ""),
        "start_command": spec.get("start_command", ""),
        "output_directory": spec.get("output_directory", "./"),
    }

    if spec.get("always_installed"):
        result["installed"] = True
        result["running"] = True
        result["detected_version"] = "built-in"
        return result

    binary = PackageManagerService.find_binary(spec.get("binaries") or [], spec.get("win_globs") or None)
    if not binary:
        return result

    # Reject Windows Store app execution alias stubs if they don't actually run
    detected_ver = ""
    is_valid = False

    if name == "Flutter Web":
        file_ver = _read_flutter_sdk_version_file(binary)
        if file_ver:
            detected_ver = file_ver
            is_valid = True
        else:
            res = await PackageManagerService.run_exec([binary, "--version"], timeout=8.0)
            out = (res.get("stdout") or res.get("stderr") or "").strip()
            if res.get("success") and out:
                detected_ver = _extract_version_number(out) or "stable"
                is_valid = True
    else:
        vargs = spec.get("version_args") or ["--version"]
        res = await PackageManagerService.run_exec([binary, *vargs], timeout=4.0)
        out = (res.get("stdout") or res.get("stderr") or "").strip()
        low_out = out.lower()
        # macOS ships a /usr/bin/java stub that prints "Unable to locate a Java Runtime" and exits non-zero
        if res.get("success") and out and "unable to locate a java runtime" not in low_out and "microsoft store" not in low_out:
            detected_ver = _extract_version_number(out)
            is_valid = True

    if not is_valid:
        return result

    result["installed"] = True
    result["binary"] = binary
    result["detected_version"] = detected_ver or (base_versions[0] if base_versions else "latest")
    result["running"] = docker_running if name == "Docker" else True

    if detected_ver:
        merged_versions = [detected_ver] + [v for v in base_versions if v != detected_ver]
        result["versions"] = merged_versions
    return result


@router.get("/check-port")
async def check_deploy_port(port: int = Query(..., ge=1, le=65535)):
    return _inspect_port(port)


@router.get("/runtimes")
async def list_deploy_runtimes(installed_only: bool = Query(True)):
    docker_running = await DockerService.is_docker_running()
    probed = list(await asyncio.gather(*[_probe_single_runtime(s, docker_running) for s in _DEPLOY_RUNTIME_SPECS]))
    docker_entry = next((r for r in probed if r["name"] == "Docker"), None)
    installed_list = [r for r in probed if r["installed"]]
    return {
        "os": get_os_type(),
        "docker_installed": bool(docker_entry and docker_entry["installed"]),
        "docker_running": bool(docker_running),
        "installed_count": len(installed_list),
        "hidden_count": len(probed) - len(installed_list),
        "runtimes": installed_list if installed_only else probed,
    }


@router.get("/catalog")
async def get_catalog_status():
    import asyncio
    docker_available = await DockerService.is_docker_running()
    containers = await DockerService.list_containers() if docker_available else []
    tasks = [
        _detect_app_status({"name": app_name, **spec}, docker_available=docker_available, docker_containers=containers)
        for app_name, spec in APP_CATALOG_SPECS.items()
    ]
    return list(await asyncio.gather(*tasks))


@router.get("/apps")
async def list_deployed_apps(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(DeployedApp).order_by(DeployedApp.created_at.desc()))
    apps = result.scalars().all()
    is_docker = await DockerService.is_docker_running()
    return [await _serialize_app(a, is_docker) for a in apps]


@router.get("/history")
async def list_deployment_history(app_id: Optional[int] = None, limit: int = 50, db: AsyncSession = Depends(get_db)):
    q = select(DeploymentRecord)
    if app_id is not None:
        q = q.where(DeploymentRecord.app_id == app_id)
    q = q.order_by(DeploymentRecord.id.desc()).limit(min(limit, 200))
    rows = (await db.execute(q)).scalars().all()
    return [_serialize_record(r) for r in rows]


@router.get("/apps/{app_id}")
async def get_deployed_app(app_id: int, db: AsyncSession = Depends(get_db)):
    app_row = await db.get(DeployedApp, app_id)
    if not app_row:
        raise HTTPException(status_code=404, detail="Deployment project not found")
    is_docker = await DockerService.is_docker_running()
    hist_rows = (
        await db.execute(
            select(DeploymentRecord).where(DeploymentRecord.app_id == app_id).order_by(DeploymentRecord.id.desc()).limit(25)
        )
    ).scalars().all()
    return {
        "app": await _serialize_app(app_row, is_docker),
        "settings": _serialize_project_settings(app_row),
        "history": [_serialize_record(r) for r in hist_rows],
    }


@router.post("/install")
async def install_catalog_app(req: CatalogInstallRequest, db: AsyncSession = Depends(get_db)):
    spec = _resolve_spec(req.app_name)
    mode = req.mode.lower()
    if mode not in ("native", "docker"):
        raise HTTPException(status_code=400, detail="Mode must be 'native' or 'docker'")

    port = req.port or spec["default_port"]
    slug = spec["slug"]
    instance_name = req.instance_name or f"{slug}-{'native' if mode == 'native' else 'docker'}"
    task_id = TaskQueueManager.create_task(f"Install app {spec['name']} ({mode})", category="install")
    TaskQueueManager.append_log(task_id, f"Installing {spec['name']} on port {port} ({mode} mode)...")

    if mode == "native":
        res = await _install_native_app(spec, instance_name, port, req.version or "latest")
        if not res.get("success"):
            TaskQueueManager.append_log(task_id, res.get("output") or res.get("message") or "")
            TaskQueueManager.complete_task(task_id, success=False, message=res.get("message") or "Native installation failed.")
            return {
                "success": False,
                "task_id": task_id,
                "app_name": spec["name"],
                "mode": mode,
                "requires_terminal": bool(res.get("requires_terminal", False)),
                "command": res.get("command") or "",
                "output": res.get("output") or "",
                "message": res.get("message") or "Native installation failed.",
            }
        container_id = f"native:{instance_name}"
        compose_yaml = ""
    else:
        tmpl = spec.get("docker_template")
        if not tmpl:
            return {"success": False, "app_name": spec["name"], "mode": mode, "requires_terminal": False, "message": f"{spec['name']} cannot be installed as a Docker container here — install it in Native OS mode."}
        if tmpl in DockerService.TEMPLATES:
            res = await DockerService.deploy_template(instance_name, tmpl, port)
            compose_yaml = res.get("compose_yaml", "")
        else:
            res = await DockerService.install_service_container(tmpl, req.version or "latest")
            compose_yaml = ""
        if not res.get("success"):
            return {
                "success": False,
                "app_name": spec["name"],
                "mode": mode,
                "requires_terminal": False,
                "command": "",
                "output": res.get("output") or "",
                "message": res.get("message") or "Docker installation failed.",
            }
        container_id = res.get("container_name") or f"crosspanel_{instance_name}"

    existing = (await db.execute(select(DeployedApp).where(DeployedApp.name == instance_name))).scalar_one_or_none()
    if existing:
        existing.status = "running"
        existing.port = port
        existing.container_id = container_id
        existing.source_url = mode
        existing.compose_content = compose_yaml
        app_row = existing
    else:
        app_row = DeployedApp(
            name=instance_name,
            template_name=slug,
            status="running",
            port=port,
            container_id=container_id,
            source_url=mode,
            compose_content=compose_yaml,
            runtime=_infer_runtime(slug, mode),
            deploy_method="One-Click",
            webhook_token=f"cpdep_{secrets.token_hex(12)}",
        )
        db.add(app_row)
    await db.commit()
    await db.refresh(app_row)

    from app.controllers.website_controller import ensure_website_for_app
    website_row = await ensure_website_for_app(
        db=db,
        app_name=instance_name,
        slug=slug,
        mode=mode,
        port=port,
        app_dir=res.get("app_dir"),
        active=True,
    )
    if website_row:
        TaskQueueManager.append_log(task_id, f"Auto-registered website: {website_row.domain} (port {port})")

    TaskQueueManager.complete_task(task_id, success=True, message=res.get("message") or f"{spec['name']} installed ({mode}).")

    return {
        "success": True,
        "task_id": task_id,
        "app_name": spec["name"],
        "mode": mode,
        "requires_terminal": False,
        "website_created": website_row is not None,
        "website_domain": website_row.domain if website_row else None,
        "message": res.get("message") or f"{spec['name']} installed cleanly ({mode}).",
        "app": await _serialize_app(app_row, await DockerService.is_docker_running()),
    }


@router.post("/uninstall")
async def uninstall_catalog_app(req: CatalogUninstallRequest, db: AsyncSession = Depends(get_db)):
    spec = _resolve_spec(req.app_name)
    slug = spec["slug"]
    mode = (req.mode or "native").lower()

    if mode == "docker":
        instance_name = f"{slug}-docker"
        res = await DockerService.delete_compose_project(instance_name)
        if spec.get("docker_template"):
            await DockerService.uninstall_service_container(spec["docker_template"])
            await DockerService.uninstall_service_container(slug)
        for cand_name in (instance_name, slug):
            row = (await db.execute(select(DeployedApp).where(DeployedApp.name == cand_name))).scalar_one_or_none()
            if row:
                await db.delete(row)
        await db.commit()
        return {"success": bool(res.get("success", True)), "mode": "docker", "requires_terminal": False, "message": res.get("message")}

    instance_name = f"{slug}-native"
    app_dir = os.path.join(settings.PROJECTS_DIR, instance_name)
    _kill_pid(app_dir)
    if os.path.isdir(app_dir):
        shutil.rmtree(app_dir, ignore_errors=True)

    if spec["native_kind"] == "os_package":
        res = await PackageManagerService.uninstall_package(spec["pkg_key"])
    else:
        res = {"success": True, "requires_terminal": False, "message": f"{spec['name']} native installation removed from {app_dir}."}

    if res.get("success"):
        row = (await db.execute(select(DeployedApp).where(DeployedApp.name == instance_name))).scalar_one_or_none()
        if row:
            await db.delete(row)
            await db.commit()

    return {
        "success": bool(res.get("success", False)),
        "mode": "native",
        "requires_terminal": bool(res.get("requires_terminal", False)),
        "command": res.get("command") or "",
        "output": res.get("output") or "",
        "message": res.get("message") or "",
    }


@router.post("/one-click")
async def deploy_one_click(req: OneClickDeployRequest, db: AsyncSession = Depends(get_db)):
    clean_name = _sanitize_project_name(req.name)
    spec = _resolve_spec(req.template_name)
    mode = req.mode.lower()
    if mode == "native":
        res = await _install_native_app(spec, clean_name, req.port, "latest")
        if not res.get("success"):
            raise HTTPException(status_code=400, detail=res.get("message") or "Native deploy failed")
        new_app = DeployedApp(
            name=clean_name,
            template_name=req.template_name,
            status="running",
            port=req.port,
            container_id=f"native:{clean_name}",
            source_url="native",
            runtime=_infer_runtime(req.template_name, "native"),
            deploy_method="One-Click",
            webhook_token=f"cpdep_{secrets.token_hex(12)}",
            env_vars=json.dumps(req.env_vars or {}),
        )
        db.add(new_app)
        await db.commit()
        await db.refresh(new_app)
        return {"success": True, "mode": "native", "app": new_app, "message": res.get("message")}

    result = await DockerService.deploy_template(clean_name, spec.get("docker_template") or req.template_name, req.port, req.env_vars)
    if not result.get("success"):
        raise HTTPException(status_code=400, detail=result.get("message", "Deploy failed"))

    new_app = DeployedApp(
        name=clean_name,
        template_name=req.template_name,
        status="running",
        port=req.port,
        container_id=f"{clean_name}_app",
        source_url="docker",
        runtime="Docker",
        deploy_method="One-Click",
        webhook_token=f"cpdep_{secrets.token_hex(12)}",
        compose_content=result.get("compose_yaml", ""),
        env_vars=json.dumps(req.env_vars or {}),
    )
    db.add(new_app)
    await db.commit()
    await db.refresh(new_app)
    return {"success": True, "mode": "docker", "app": new_app, "message": result.get("message")}


@router.post("/custom-compose")
async def deploy_custom_compose(req: CustomComposeRequest, db: AsyncSession = Depends(get_db)):
    clean_name = _sanitize_project_name(req.name)
    result = await DockerService.deploy_custom_compose(clean_name, req.compose_yaml)
    if not result.get("success"):
        raise HTTPException(status_code=400, detail=result.get("message"))

    new_app = DeployedApp(
        name=clean_name,
        template_name="custom-compose",
        status="running",
        port=0,
        container_id=f"crosspanel_{clean_name}",
        source_url="docker",
        runtime="Docker",
        deploy_method="Compose",
        webhook_token=f"cpdep_{secrets.token_hex(12)}",
        compose_content=req.compose_yaml,
    )
    db.add(new_app)
    await db.commit()
    return {"success": True, "message": result.get("message"), "app_id": new_app.id}


@router.post("/git")
async def deploy_from_git(req: GitDeployRequest, db: AsyncSession = Depends(get_db)):
    clean_name = _sanitize_project_name(req.name)
    mode = (req.mode or "native").lower()
    runtime = _infer_runtime("git-repo", mode, req.runtime)
    method = (req.deploy_method or "Git push").strip() or "Git push"
    app_dir = os.path.join(settings.PROJECTS_DIR, clean_name)

    task_id = TaskQueueManager.create_task(f"Deploy {clean_name} ({method})", category="deploy")
    TaskQueueManager.append_log(task_id, f"Deploying '{clean_name}' via {method} ({runtime}, mode={mode})...")

    git_conn = await _resolve_git_connection(db, req.git_connection_id, req.repo_url)

    if req.repo_url and req.repo_url.strip():
        git_bin = PackageManagerService.find_binary(["git", "git.exe"])
        if not git_bin:
            TaskQueueManager.complete_task(task_id, success=False, message="git CLI is not installed on this host.")
            raise HTTPException(status_code=400, detail="git CLI is not installed on this host.")
        if os.path.isdir(app_dir):
            _kill_pid(app_dir)
            shutil.rmtree(app_dir, ignore_errors=True)
        res = await run_git_with_connection(
            [git_bin, "clone", "--depth", "1", "-b", req.branch, req.repo_url.strip(), app_dir],
            conn=git_conn,
            timeout=120.0,
        )
        if not res["success"]:
            TaskQueueManager.append_log(task_id, res.get("stderr") or "git clone failed")
            TaskQueueManager.complete_task(task_id, success=False, message=res.get("stderr") or "Git clone failed")
            raise HTTPException(status_code=400, detail=f"Git clone failed: {res['stderr']}")
    else:
        os.makedirs(app_dir, exist_ok=True)

    work_dir_check = _safe_work_dir(app_dir, req.root_directory or "./")
    if not req.runtime and (_is_flutter_project(work_dir_check) or _is_prebuilt_flutter_web(work_dir_check)):
        runtime = "Flutter Web"
    out_dir_resolved = (req.output_directory or "").strip()
    if not out_dir_resolved or out_dir_resolved in ("./", "."):
        out_dir_resolved = "build/web" if _is_flutter_runtime(runtime) else "./"

    initial_env: Dict[str, str] = {}
    if req.env_vars:
        initial_env.update({str(k).strip(): str(v) for k, v in req.env_vars.items() if str(k).strip()})
    if req.env_text:
        initial_env.update(parse_env_text(req.env_text))

    app_row = (await db.execute(select(DeployedApp).where(DeployedApp.name == clean_name))).scalar_one_or_none()
    if not app_row:
        app_row = DeployedApp(
            name=clean_name,
            template_name="git-repo",
            status="building",
            port=req.port,
            container_id=f"{'crosspanel_' if mode == 'docker' else 'native:'}{clean_name}",
            source_url=req.repo_url.strip() if req.repo_url else mode,
            git_branch=req.branch.strip() or "main",
            domain=(req.domain or "").strip() or f"{clean_name}.localhost",
            runtime=runtime,
            runtime_version=(req.runtime_version or ("latest" if mode == "docker" else ("stable" if _is_flutter_runtime(runtime) else "20"))).strip(),
            deploy_method=method,
            install_command=(req.install_command or "").strip(),
            build_command=(req.build_command or "").strip(),
            start_command=(req.start_command or "").strip(),
            output_directory=out_dir_resolved,
            root_directory=(req.root_directory or "./").strip(),
            webhook_token=f"cpdep_{secrets.token_hex(12)}",
            auto_deploy=bool(req.auto_deploy if req.auto_deploy is not None else True),
            builds_count=0,
            git_connection_id=git_conn.id if git_conn else req.git_connection_id,
            env_vars=json.dumps(initial_env),
        )
        _apply_production_env(app_row, initial_env)
        db.add(app_row)
        await db.commit()
        await db.refresh(app_row)
    else:
        app_row.port = req.port
        app_row.source_url = req.repo_url.strip() if req.repo_url else app_row.source_url
        app_row.git_branch = req.branch.strip() or "main"
        app_row.runtime = runtime
        if git_conn:
            app_row.git_connection_id = git_conn.id
        elif req.git_connection_id is not None:
            app_row.git_connection_id = req.git_connection_id
        if req.runtime_version:
            app_row.runtime_version = req.runtime_version.strip()
        if req.domain:
            app_row.domain = req.domain.strip()
        if req.install_command is not None:
            app_row.install_command = req.install_command.strip()
        if req.build_command is not None:
            app_row.build_command = req.build_command.strip()
        if req.start_command is not None:
            app_row.start_command = req.start_command.strip()
        if initial_env:
            merged_env = _parse_env_dict(app_row)
            merged_env.update(initial_env)
            _apply_production_env(app_row, merged_env)
        await db.commit()

    build_res = await _execute_deployment_build(db, app_row, app_dir, method, task_id)
    is_docker = await DockerService.is_docker_running()
    return {
        "success": build_res["success"],
        "task_id": task_id,
        "message": build_res["message"],
        "log": build_res["logs"],
        "record": build_res["record"],
        "app": await _serialize_app(app_row, is_docker),
    }


@router.post("/upload-zip")
async def deploy_from_zip(
    name: str = Form(...),
    file: UploadFile = File(...),
    port: int = Form(3000),
    mode: str = Form("native"),
    runtime: str = Form("Static site"),
    runtime_version: str = Form("latest"),
    domain: str = Form(""),
    install_command: str = Form(""),
    build_command: str = Form(""),
    start_command: str = Form(""),
    output_directory: str = Form(""),
    env_vars: str = Form("{}"),
    db: AsyncSession = Depends(get_db),
):
    clean_name = _sanitize_project_name(name)
    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Uploaded ZIP file is empty.")

    app_dir = os.path.join(settings.PROJECTS_DIR, clean_name)
    _kill_pid(app_dir)
    if os.path.isdir(app_dir):
        shutil.rmtree(app_dir, ignore_errors=True)
    os.makedirs(app_dir, exist_ok=True)

    try:
        with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
            real_base = os.path.realpath(app_dir)
            for member in zf.infolist():
                target_path = os.path.realpath(os.path.join(real_base, member.filename))
                if target_path != real_base and not target_path.startswith(real_base + os.sep):
                    raise HTTPException(status_code=400, detail=f"Unsafe ZIP entry path: {member.filename}")
            zf.extractall(real_base)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid ZIP archive: {exc}")

    # Unwrap single nested folder (typical GitHub/macOS ZIP archive)
    entries = [e for e in os.listdir(app_dir) if e != "__MACOSX"]
    if len(entries) == 1 and os.path.isdir(os.path.join(app_dir, entries[0])):
        nested = os.path.join(app_dir, entries[0])
        for child in os.listdir(nested):
            shutil.move(os.path.join(nested, child), os.path.join(app_dir, child))
        shutil.rmtree(nested, ignore_errors=True)

    parsed_env: Dict[str, str] = {}
    raw_env_input = (env_vars or "").strip()
    if raw_env_input.startswith("{"):
        try:
            loaded = json.loads(raw_env_input)
            if isinstance(loaded, dict):
                parsed_env = {str(k).strip(): str(v) for k, v in loaded.items() if str(k).strip()}
        except Exception:
            parsed_env = {}
    elif raw_env_input:
        parsed_env = parse_env_text(raw_env_input)

    clean_mode = mode.lower() if mode else "native"
    resolved_runtime = runtime or "Static site"
    if resolved_runtime == "Static site" and (_is_flutter_project(app_dir) or _is_prebuilt_flutter_web(app_dir)):
        resolved_runtime = "Flutter Web"
    resolved_output = (output_directory or "").strip()
    if not resolved_output:
        resolved_output = "build/web" if (_is_flutter_runtime(resolved_runtime) and _is_flutter_project(app_dir)) else "./"
    task_id = TaskQueueManager.create_task(f"Deploy ZIP {clean_name}", category="deploy")

    app_row = (await db.execute(select(DeployedApp).where(DeployedApp.name == clean_name))).scalar_one_or_none()
    if not app_row:
        app_row = DeployedApp(
            name=clean_name,
            template_name="zip-upload",
            status="building",
            port=port,
            container_id=f"{'crosspanel_' if clean_mode == 'docker' else 'native:'}{clean_name}",
            source_url=f"zip:{file.filename or 'bundle.zip'}",
            git_branch="upload",
            domain=domain.strip() or f"{clean_name}.localhost",
            runtime=resolved_runtime,
            runtime_version=runtime_version or ("stable" if _is_flutter_runtime(resolved_runtime) else "latest"),
            deploy_method="Upload ZIP",
            install_command=install_command.strip(),
            build_command=build_command.strip(),
            start_command=start_command.strip(),
            output_directory=resolved_output,
            webhook_token=f"cpdep_{secrets.token_hex(12)}",
            builds_count=0,
            env_vars=json.dumps(parsed_env),
        )
        _apply_production_env(app_row, parsed_env)
        db.add(app_row)
        await db.commit()
        await db.refresh(app_row)
    else:
        app_row.port = port
        app_row.source_url = f"zip:{file.filename or 'bundle.zip'}"
        app_row.runtime = runtime or app_row.runtime
        app_row.deploy_method = "Upload ZIP"
        if domain.strip():
            app_row.domain = domain.strip()
        if install_command.strip():
            app_row.install_command = install_command.strip()
        if build_command.strip():
            app_row.build_command = build_command.strip()
        if start_command.strip():
            app_row.start_command = start_command.strip()
        if parsed_env:
            merged_env = _parse_env_dict(app_row)
            merged_env.update(parsed_env)
            _apply_production_env(app_row, merged_env)
        await db.commit()

    build_res = await _execute_deployment_build(db, app_row, app_dir, "Upload ZIP", task_id)
    is_docker = await DockerService.is_docker_running()
    return {
        "success": build_res["success"],
        "task_id": task_id,
        "message": build_res["message"],
        "log": build_res["logs"],
        "record": build_res["record"],
        "app": await _serialize_app(app_row, is_docker),
    }


async def _redeploy_app_internal(db: AsyncSession, app_row: DeployedApp, trigger_method: str) -> Dict[str, Any]:
    task_id = TaskQueueManager.create_task(f"Redeploy {app_row.name} ({trigger_method})", category="deploy")
    app_dir = os.path.join(settings.PROJECTS_DIR, app_row.name)
    os.makedirs(app_dir, exist_ok=True)

    # Pull latest git commits if repo URL exists
    if app_row.source_url and ("://" in app_row.source_url or app_row.source_url.endswith(".git")):
        git_bin = PackageManagerService.find_binary(["git", "git.exe"])
        if git_bin:
            git_conn = await _resolve_git_connection(db, app_row.git_connection_id, app_row.source_url)
            if os.path.isdir(os.path.join(app_dir, ".git")):
                TaskQueueManager.append_log(task_id, f"Pulling latest from {app_row.git_branch or 'main'}...")
                await run_git_with_connection([git_bin, "fetch", "origin"], conn=git_conn, cwd=app_dir, timeout=60.0)
                await run_git_with_connection([git_bin, "reset", "--hard", f"origin/{app_row.git_branch or 'main'}"], conn=git_conn, cwd=app_dir, timeout=60.0)
            else:
                await run_git_with_connection(
                    [git_bin, "clone", "--depth", "1", "-b", app_row.git_branch or "main", app_row.source_url, app_dir],
                    conn=git_conn,
                    timeout=120.0,
                )

    build_res = await _execute_deployment_build(db, app_row, app_dir, trigger_method, task_id)
    is_docker = await DockerService.is_docker_running()
    return {
        "success": build_res["success"],
        "task_id": task_id,
        "message": build_res["message"],
        "record": build_res["record"],
        "logs": build_res["logs"],
        "app": await _serialize_app(app_row, is_docker),
    }


@router.post("/apps/{app_id}/redeploy")
async def redeploy_app(app_id: int, db: AsyncSession = Depends(get_db)):
    app_row = await db.get(DeployedApp, app_id)
    if not app_row:
        raise HTTPException(status_code=404, detail="App not found")
    return await _redeploy_app_internal(db, app_row, app_row.deploy_method or "Git push")


@router.post("/apps/{app_id}/rotate-webhook")
async def rotate_deploy_webhook(app_id: int, db: AsyncSession = Depends(get_db)):
    app_row = await db.get(DeployedApp, app_id)
    if not app_row:
        raise HTTPException(status_code=404, detail="App not found")
    app_row.webhook_token = f"cpdep_{secrets.token_hex(12)}"
    await db.commit()
    await db.refresh(app_row)
    return {"success": True, "webhook_token": app_row.webhook_token, "webhook_url": f"/api/deploy/webhook/{app_row.webhook_token}"}


@public_deploy_router.post("/webhook/{webhook_token}")
async def trigger_deploy_webhook(webhook_token: str, db: AsyncSession = Depends(get_db)):
    app_row = (await db.execute(select(DeployedApp).where(DeployedApp.webhook_token == webhook_token))).scalar_one_or_none()
    if not app_row:
        raise HTTPException(status_code=404, detail="Deploy webhook token not found")
    return await _redeploy_app_internal(db, app_row, "Webhook")


@router.put("/apps/{app_id}/settings")
async def update_app_settings(app_id: int, req: ProjectSettingsUpdateRequest, db: AsyncSession = Depends(get_db)):
    app_row = await db.get(DeployedApp, app_id)
    if not app_row:
        raise HTTPException(status_code=404, detail="Project not found")

    if req.name is not None and req.name.strip() and req.name.strip() != app_row.name:
        new_name = _sanitize_project_name(req.name)
        old_dir = os.path.join(settings.PROJECTS_DIR, app_row.name)
        new_dir = os.path.join(settings.PROJECTS_DIR, new_name)
        if os.path.isdir(old_dir) and not os.path.exists(new_dir):
            _kill_pid(old_dir)
            shutil.move(old_dir, new_dir)
        app_row.name = new_name

    if req.domain is not None:
        app_row.domain = req.domain.strip()
    if req.repo is not None:
        app_row.source_url = req.repo.strip()
    if req.branch is not None:
        app_row.git_branch = req.branch.strip()
    if req.runtime is not None:
        app_row.runtime = req.runtime.strip()
    if req.version is not None:
        app_row.runtime_version = req.version.strip()
    if req.rootDirectory is not None:
        app_row.root_directory = req.rootDirectory.strip() or "./"
    if req.installCommand is not None:
        app_row.install_command = req.installCommand.strip()
    if req.buildCommand is not None:
        app_row.build_command = req.buildCommand.strip()
    if req.startCommand is not None:
        app_row.start_command = req.startCommand.strip()
    if req.outputDirectory is not None:
        app_row.output_directory = req.outputDirectory.strip() or "./"
    if req.autoDeploy is not None:
        app_row.auto_deploy = bool(req.autoDeploy)
    if req.port is not None:
        app_row.port = int(req.port)

    extra = _parse_settings_json(app_row)
    for k in ("https", "redirectHttps", "cpu", "memory", "instances", "healthPath", "restart"):
        val = getattr(req, k)
        if val is not None:
            extra[k] = val

    if req.variables is not None:
        extra["variables"] = [v.model_dump() for v in req.variables]
        prod_env = {v.name.strip(): v.value for v in req.variables if v.name.strip() and v.environment == "Production"}
        app_row.env_vars = json.dumps(prod_env)

    app_row.settings_json = json.dumps(extra)
    app_row.updated_at = datetime.utcnow()

    app_dir = os.path.join(settings.PROJECTS_DIR, app_row.name)
    os.makedirs(app_dir, exist_ok=True)
    work_dir = _safe_work_dir(app_dir, app_row.root_directory or "./")
    os.makedirs(work_dir, exist_ok=True)
    _sync_env_file(app_dir, work_dir, _parse_env_dict(app_row))
    await _sync_website_entry(db, app_row, app_dir)
    await db.commit()
    await db.refresh(app_row)
    emit_sync_event("deployment", "settings_updated", project_name=app_row.name, domain=app_row.domain or "")

    is_docker = await DockerService.is_docker_running()
    return {
        "success": True,
        "message": f"Saved settings & environment for {app_row.name}.",
        "app": await _serialize_app(app_row, is_docker),
        "settings": _serialize_project_settings(app_row),
    }


@router.put("/apps/{app_id}/env")
async def update_app_env(app_id: int, req: ProjectEnvUpdateRequest, db: AsyncSession = Depends(get_db)):
    app_row = await db.get(DeployedApp, app_id)
    if not app_row:
        raise HTTPException(status_code=404, detail="Project not found")

    extra = _parse_settings_json(app_row)
    if req.rawEnv is not None:
        parsed_prod = parse_env_text(req.rawEnv)
        existing_vars = extra.get("variables")
        preview_only = (
            [v for v in existing_vars if isinstance(v, dict) and v.get("environment") == "Preview"]
            if isinstance(existing_vars, list)
            else []
        )
        prod_list = [
            {"id": f"env-{app_row.id}-{idx}-{k}", "name": k, "value": v, "environment": "Production"}
            for idx, (k, v) in enumerate(parsed_prod.items())
        ]
        extra["variables"] = [*prod_list, *preview_only]
        app_row.settings_json = json.dumps(extra)
        app_row.env_vars = json.dumps(parsed_prod)
        saved_count = len(prod_list) + len(preview_only)
    elif req.variables is not None:
        extra["variables"] = [v.model_dump() for v in req.variables]
        app_row.settings_json = json.dumps(extra)
        prod_env = {v.name.strip(): v.value for v in req.variables if v.name.strip() and v.environment == "Production"}
        app_row.env_vars = json.dumps(prod_env)
        saved_count = len(req.variables)
    else:
        raise HTTPException(status_code=400, detail="Provide either variables list or rawEnv text.")

    app_row.updated_at = datetime.utcnow()

    app_dir = os.path.join(settings.PROJECTS_DIR, app_row.name)
    os.makedirs(app_dir, exist_ok=True)
    work_dir = _safe_work_dir(app_dir, app_row.root_directory or "./")
    os.makedirs(work_dir, exist_ok=True)
    _sync_env_file(app_dir, work_dir, _parse_env_dict(app_row))
    await _sync_website_entry(db, app_row, app_dir)

    await db.commit()
    await db.refresh(app_row)

    if req.restart and app_row.status == "running":
        await control_app(app_id, "restart", db)
        await db.refresh(app_row)

    emit_sync_event("deployment", "env_updated", project_name=app_row.name, domain=app_row.domain or "")
    is_docker = await DockerService.is_docker_running()
    return {
        "success": True,
        "message": f"Updated {saved_count} environment variables for {app_row.name} (synced .env & Website).",
        "app": await _serialize_app(app_row, is_docker),
        "settings": _serialize_project_settings(app_row),
    }


@router.post("/apps/{app_id}/{action}")
async def control_app(app_id: int, action: str, db: AsyncSession = Depends(get_db)):
    if action not in ("start", "stop", "restart"):
        raise HTTPException(status_code=400, detail="Unsupported action")
    app_row = await db.get(DeployedApp, app_id)
    if not app_row:
        raise HTTPException(status_code=404, detail="App not found")

    mode = "native" if app_row.source_url == "native" or (app_row.container_id or "").startswith("native:") else "docker"
    app_dir = os.path.join(settings.PROJECTS_DIR, app_row.name)

    if mode == "native":
        spec = _resolve_spec(app_row.template_name)
        if spec["native_kind"] == "os_package":
            ctrl = await PackageManagerService.control_service(spec["pkg_key"], action)
            if not ctrl.get("success"):
                return ctrl
        else:
            if action in ("stop", "restart"):
                _kill_pid(app_dir)
                await asyncio.sleep(0.2)
            if action in ("start", "restart"):
                work_dir = _safe_work_dir(app_dir, app_row.root_directory or "./")
                os.makedirs(work_dir, exist_ok=True)
                p = int(app_row.port or 3000)
                env_map = {**_parse_env_dict(app_row), "PORT": str(p)}
                if _is_dotnet_runtime(app_row.runtime or "") or _find_dotnet_csproj(work_dir) or _find_dotnet_entry_dll(work_dir, app_row.output_directory or "./"):
                    env_map.setdefault("ASPNETCORE_URLS", f"http://0.0.0.0:{p}")
                    env_map.setdefault("DOTNET_URLS", f"http://0.0.0.0:{p}")
                    env_map.setdefault("ASPNETCORE_ENVIRONMENT", "Production")
                port_check = _inspect_port(p)
                if not port_check["available"]:
                    app_row.status = "failed"
                    await db.commit()
                    raise HTTPException(status_code=409, detail=port_check["hint"])
                manifest = os.path.join(app_dir, ".crosspanel_manifest.json")
                cmd: Any = []
                if os.path.isfile(manifest):
                    meta = json.loads(open(manifest, "r", encoding="utf-8").read())
                    if int(meta.get("port") or 0) == p and (not app_row.start_command or meta.get("start_command_str") == app_row.start_command):
                        cmd = meta.get("start_cmd") or []
                if not cmd:
                    inferred = _infer_start_command(
                        work_dir,
                        app_row.runtime or "Node.js",
                        p,
                        app_row.start_command or "",
                        app_row.output_directory or "./",
                        app_dir=app_dir,
                    )
                    if inferred:
                        cmd = ["cmd", "/c", inferred] if os.name == "nt" else ["/bin/sh", "-c", inferred]
                        with open(manifest, "w", encoding="utf-8") as mf:
                            json.dump(
                                {
                                    "name": app_row.name,
                                    "runtime": app_row.runtime,
                                    "port": p,
                                    "work_dir": work_dir,
                                    "start_cmd": cmd,
                                    "start_command_str": inferred,
                                },
                                mf,
                                indent=2,
                            )
                if cmd:
                    runtime_log = os.path.join(app_dir, "runtime.log")
                    out_fp = open(runtime_log, "wb")
                    proc = subprocess.Popen(cmd, cwd=work_dir, env=_build_runtime_env(env_map), stdout=out_fp, stderr=out_fp, start_new_session=True)
                    with open(os.path.join(app_dir, ".crosspanel.pid"), "w", encoding="utf-8") as f:
                        f.write(str(proc.pid))
                    await asyncio.sleep(0.45)
                    exit_code = proc.poll()
                    if exit_code is not None:
                        _kill_pid(app_dir)
                        err_tail = ""
                        try:
                            err_tail = open(runtime_log, "r", encoding="utf-8", errors="replace").read().strip().splitlines()[-1]
                        except Exception:
                            pass
                        app_row.status = "failed"
                        await db.commit()
                        raise HTTPException(
                            status_code=500,
                            detail=f"Process exited immediately (code {exit_code}): {err_tail or 'Check Logs for details.'}",
                        )
        app_row.status = "stopped" if action == "stop" else "running"
        await _sync_website_entry(db, app_row, app_dir)
        await db.commit()
        emit_sync_event("deployment", action, project_name=app_row.name, domain=app_row.domain or "")
        return {"success": True, "message": f"{app_row.name} {action}ed cleanly."}

    compose_file = os.path.join(app_dir, "docker-compose.yml")
    if os.path.isfile(compose_file) and await DockerService.is_docker_running():
        dc_action = {"start": ["docker", "compose", "start"], "stop": ["docker", "compose", "stop"], "restart": ["docker", "compose", "restart"]}[action]
        out = await DockerService.run_cmd(dc_action, cwd=app_dir, timeout=60.0)
    elif action == "start":
        out = await DockerService.start_container(app_row.container_id or f"crosspanel_{app_row.name}")
    elif action == "stop":
        out = await DockerService.stop_container(app_row.container_id or f"crosspanel_{app_row.name}")
    else:
        out = await DockerService.restart_container(app_row.container_id or f"crosspanel_{app_row.name}")

    if out.get("success"):
        app_row.status = "stopped" if action == "stop" else "running"
        await _sync_website_entry(db, app_row, app_dir)
        await db.commit()
        emit_sync_event("deployment", action, project_name=app_row.name, domain=app_row.domain or "")
    return out


@router.delete("/apps/{app_id}")
async def delete_app(app_id: int, db: AsyncSession = Depends(get_db)):
    app_row = await db.get(DeployedApp, app_id)
    if not app_row:
        raise HTTPException(status_code=404, detail="App not found")

    mode = "native" if app_row.source_url == "native" or (app_row.container_id or "").startswith("native:") else "docker"
    app_dir = os.path.join(settings.PROJECTS_DIR, app_row.name)
    _kill_pid(app_dir)

    if mode == "docker":
        await DockerService.delete_compose_project(app_row.name, app_row.container_id)
    elif os.path.isdir(app_dir):
        shutil.rmtree(app_dir, ignore_errors=True)

    hist = (await db.execute(select(DeploymentRecord).where(DeploymentRecord.app_id == app_id))).scalars().all()
    for rec in hist:
        await db.delete(rec)
    synced_sites = (await db.execute(select(Website).where(Website.source_app == app_row.name))).scalars().all()
    for site in synced_sites:
        await db.delete(site)
    deleted_name = app_row.name
    deleted_domain = app_row.domain or ""
    await db.delete(app_row)
    await db.commit()
    emit_sync_event("deployment", "deleted", project_name=deleted_name, domain=deleted_domain)
    return {"success": True, "message": f"Application '{deleted_name}' removed cleanly."}


@router.get("/apps/{app_id}/logs")
async def get_app_logs(app_id: int, lines: int = 120, db: AsyncSession = Depends(get_db)):
    app_row = await db.get(DeployedApp, app_id)
    if not app_row:
        raise HTTPException(status_code=404, detail="App not found")

    chunks: List[str] = []
    build_log = os.path.join(settings.PROJECTS_DIR, app_row.name, "build.log")
    if os.path.isfile(build_log):
        chunks.append("── BUILD LOG ──\n" + "\n".join(open(build_log, "r", encoding="utf-8", errors="replace").read().splitlines()[-lines:]))

    log_file = os.path.join(settings.PROJECTS_DIR, app_row.name, "runtime.log")
    if os.path.isfile(log_file):
        text = open(log_file, "r", encoding="utf-8", errors="replace").read()
        chunks.append("── RUNTIME LOG ──\n" + ("\n".join(text.splitlines()[-lines:]) or "No runtime output yet."))
    elif (app_row.container_id or "") and not (app_row.container_id or "").startswith("native:"):
        d_logs = await DockerService.get_container_logs(app_row.container_id or f"crosspanel_{app_row.name}", lines=lines)
        chunks.append("── DOCKER LOGS ──\n" + (d_logs or "No container logs."))

    return {"logs": "\n\n".join(chunks) if chunks else "No build or runtime logs recorded yet."}


# ─────────────────────────────────────────────────────────────────────────────
# GitHub & GitLab Account Login, OAuth 2.0, Repository & Branch Browsing
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/git-providers")
async def list_git_providers(db: AsyncSession = Depends(get_db)):
    conns = (await db.execute(select(GitConnection).order_by(GitConnection.updated_at.desc()))).scalars().all()
    gh_oauth = await get_oauth_config(db, "github")
    gl_oauth = await get_oauth_config(db, "gitlab")
    cloud_git_rows = (
        await db.execute(
            select(CloudConnection).where(
                CloudConnection.provider.in_(["github", "gitlab"]),
                CloudConnection.api_token != "",
            )
        )
    ).scalars().all()
    return {
        "connections": [serialize_git_connection(c) for c in conns],
        "oauth": {"github": gh_oauth, "gitlab": gl_oauth},
        "cloud_importable": len(cloud_git_rows),
    }


@router.post("/git-providers/connect")
async def connect_git_provider(req: GitProviderConnectRequest, db: AsyncSession = Depends(get_db)):
    conn = await upsert_git_connection(
        db,
        provider=req.provider,
        token=req.token,
        base_url=req.base_url,
        auth_method="pat",
    )
    return {
        "success": True,
        "message": f"Connected {conn.provider.title()} account @{conn.account_login}.",
        "connection": serialize_git_connection(conn),
    }


@router.post("/git-providers/import-cloud")
async def import_git_from_cloud(db: AsyncSession = Depends(get_db)):
    cloud_rows = (
        await db.execute(
            select(CloudConnection).where(
                CloudConnection.provider.in_(["github", "gitlab"]),
                CloudConnection.api_token != "",
            )
        )
    ).scalars().all()
    if not cloud_rows:
        raise HTTPException(status_code=404, detail="No GitHub or GitLab profiles found in Cloud Connect.")

    imported: List[Dict[str, Any]] = []
    errors: List[str] = []
    for row in cloud_rows:
        try:
            conn = await upsert_git_connection(
                db,
                provider=row.provider,
                token=row.api_token,
                base_url=row.base_url,
                auth_method="pat",
            )
            imported.append(serialize_git_connection(conn))
        except HTTPException as exc:
            errors.append(f"{row.name}: {exc.detail}")

    if not imported and errors:
        raise HTTPException(status_code=400, detail="; ".join(errors))

    return {
        "success": True,
        "message": f"Imported {len(imported)} Git account(s) from Cloud Connect.",
        "connections": imported,
        "errors": errors,
    }


@router.get("/git-providers/oauth/config")
async def get_git_oauth_config(db: AsyncSession = Depends(get_db)):
    return {
        "github": await get_oauth_config(db, "github"),
        "gitlab": await get_oauth_config(db, "gitlab"),
    }


@router.put("/git-providers/oauth/config")
async def update_git_oauth_config(req: GitOAuthConfigRequest, db: AsyncSession = Depends(get_db)):
    if not req.client_id.strip():
        raise HTTPException(status_code=400, detail="OAuth Client ID is required.")
    cfg = await save_oauth_config(db, req.provider, req.client_id, req.client_secret, req.base_url)
    return {"success": True, "message": f"Saved {req.provider.title()} OAuth app settings.", "config": cfg}


@router.post("/git-providers/oauth/start")
async def start_git_oauth(req: GitOAuthStartRequest, db: AsyncSession = Depends(get_db)):
    return await build_oauth_start_url(db, req.provider, req.redirect_origin, req.base_url)


@public_deploy_router.get("/git-providers/oauth/callback/{provider}", response_class=HTMLResponse)
async def git_oauth_callback(
    provider: str,
    code: Optional[str] = None,
    state: Optional[str] = None,
    error: Optional[str] = None,
    error_description: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
):
    result = await complete_oauth_callback(
        db,
        provider,
        code or "",
        state or "",
        oauth_error=error_description or error if error else None,
    )
    return HTMLResponse(render_oauth_callback_html(result, provider))


@router.post("/git-providers/{conn_id}/verify")
async def verify_git_provider_connection(conn_id: int, db: AsyncSession = Depends(get_db)):
    conn = await db.get(GitConnection, conn_id)
    if not conn:
        raise HTTPException(status_code=404, detail="Git account connection not found")
    try:
        info = await verify_provider_token(
            conn.provider,
            conn.access_token,
            base_url=conn.base_url,
            auth_method=conn.auth_method or "pat",
        )
        conn.account_login = info["account_login"]
        conn.display_name = info["display_name"]
        conn.avatar_url = info["avatar_url"]
        conn.email = info["email"]
        conn.scopes = info["scopes"] or conn.scopes
        conn.status = "connected"
        conn.last_error = ""
        await db.commit()
        await db.refresh(conn)
        return {"success": True, "connection": serialize_git_connection(conn)}
    except HTTPException as exc:
        conn.status = "error"
        conn.last_error = str(exc.detail)
        await db.commit()
        raise


@router.delete("/git-providers/{conn_id}")
async def disconnect_git_provider(conn_id: int, db: AsyncSession = Depends(get_db)):
    conn = await db.get(GitConnection, conn_id)
    if not conn:
        raise HTTPException(status_code=404, detail="Git account connection not found")
    apps = (await db.execute(select(DeployedApp).where(DeployedApp.git_connection_id == conn_id))).scalars().all()
    for a in apps:
        a.git_connection_id = None
    login = conn.account_login
    await db.delete(conn)
    await db.commit()
    return {"success": True, "message": f"Disconnected @{login}."}


@router.get("/git-providers/{conn_id}/repos")
async def get_git_provider_repos(conn_id: int, search: str = "", db: AsyncSession = Depends(get_db)):
    conn = await db.get(GitConnection, conn_id)
    if not conn:
        raise HTTPException(status_code=404, detail="Git account connection not found")
    return await list_provider_repos(conn, search=search)


@router.get("/git-providers/{conn_id}/branches")
async def get_git_repo_branches(conn_id: int, repo: str, db: AsyncSession = Depends(get_db)):
    conn = await db.get(GitConnection, conn_id)
    if not conn:
        raise HTTPException(status_code=404, detail="Git account connection not found")
    return await list_repo_branches(conn, repo)


@router.get("/sync/version")
async def get_deploy_sync_version():
    return get_sync_state()


@public_deploy_router.get("/sync/events")
async def stream_sync_events(token: str = "", db: AsyncSession = Depends(get_db)):
    clean_tok = (token or "").strip()
    payload = AuthService.decode_jwt_token(clean_tok) if clean_tok else None
    user_id = None
    if payload and "sub" in payload:
        try:
            user_id = int(payload["sub"])
        except (TypeError, ValueError):
            user_id = None
    user = await db.get(User, user_id) if user_id is not None else None
    if not user or user.status != "active":
        raise HTTPException(status_code=401, detail="Valid authentication token required for real-time sync stream.")

    async def event_generator():
        q = subscribe_sync_events()
        try:
            yield f"event: sync\ndata: {json.dumps(get_sync_state()['last_event'])}\n\n"
            while True:
                try:
                    evt = await asyncio.wait_for(q.get(), timeout=25.0)
                    yield f"event: sync\ndata: {json.dumps(evt)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            unsubscribe_sync_events(q)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


