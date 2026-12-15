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
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.core.config import settings
from app.controllers.auth_controller import get_current_user, require_staff
from app.db.database import AsyncSessionLocal, get_db
from app.models.settings import CloudConnection, DeployedApp, DeploymentRecord, GitConnection, SubAccount, SystemSetting, Website
from app.models.user import User
from app.services.auth_service import AuthService
from app.services.docker_service import DockerService
from app.services.sub_account_guard import check_domain, check_project_name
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
    inspect_repo_stack,
    list_provider_repos,
    list_repo_branches,
    render_oauth_callback_html,
    run_git_with_connection,
    save_oauth_config,
    serialize_git_connection,
    upsert_git_connection,
    verify_provider_token,
)
from app.services.package_manager import (
    MULTI_VERSION_PROGRAMS,
    PACKAGE_CATALOG,
    PackageManagerService,
    get_os_type,
    normalize_version_slot,
)
from app.services.framework_detector import (
    detect_launch_path,
    detect_node_package_manager,
    detect_project_framework,
    find_angular_output_dir,
    find_cpp_binary,
    find_django_wsgi_module,
    find_fastapi_target,
    find_flask_target,
    find_go_entry_package,
    find_host_python,
    find_java_project,
    find_java_runnable_artifact,
    find_rust_binary,
    find_swift_binary,
    generate_framework_dockerfile,
    get_venv_bins,
    merge_laravel_env,
    node_install_command,
    node_run_command,
    resolve_framework_icon,
)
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
    storage_path: Optional[str] = None


class CatalogInstallRequest(BaseModel):
    app_name: str
    mode: str = "native"
    version: Optional[str] = "latest"
    port: Optional[int] = None
    instance_name: Optional[str] = None
    domain: Optional[str] = None
    engine: Optional[str] = "Nginx"
    ssl: Optional[bool] = False
    redirect_https: Optional[bool] = False
    create_website: Optional[bool] = None
    create_new: Optional[bool] = False
    env_vars: Optional[Dict[str, str]] = None
    storage_path: Optional[str] = None


class CatalogUninstallRequest(BaseModel):
    app_name: str
    mode: Optional[str] = None
    version: Optional[str] = None
    instance_name: Optional[str] = None


class SetDefaultVersionRequest(BaseModel):
    app_name: str
    version: str


class CustomComposeRequest(BaseModel):
    name: str
    compose_yaml: str
    port: int = 0
    domain: Optional[str] = None


class ZipUrlDeployRequest(BaseModel):
    name: str
    zip_url: str
    port: int = 3000
    mode: str = "native"
    runtime: Optional[str] = "Static site"
    domain: Optional[str] = None
    async_mode: Optional[bool] = True
    storage_path: Optional[str] = None


class GitDeployRequest(BaseModel):
    name: str
    repo_url: str = ""
    branch: str = ""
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
    async_mode: Optional[bool] = False
    storage_path: Optional[str] = None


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
    engine: Optional[str] = None
    websocket: Optional[bool] = None
    restartNow: Optional[bool] = None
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


# Maps every Application Library app name -> app_type (program vs web_app), native strategy + docker template key
APP_CATALOG_SPECS: Dict[str, Dict[str, Any]] = {
    "WordPress": {"slug": "wordpress", "app_type": "web_app", "multi_instance": True, "website_managed": True, "native_kind": "php_archive", "docker_template": "wordpress", "default_port": 8080},
    "FastAPI": {"slug": "fastapi", "app_type": "web_app", "multi_instance": True, "website_managed": True, "native_kind": "python_venv", "packages": ["fastapi", "uvicorn"], "docker_template": "fastapi", "default_port": 8000},
    "Node.js": {"slug": "nodejs", "app_type": "program", "multi_version": True, "native_kind": "os_package", "pkg_key": "nodejs", "docker_template": "nodejs", "default_port": 3000},
    "React": {"slug": "react", "app_type": "web_app", "multi_instance": True, "website_managed": True, "native_kind": "node_project", "npm_packages": ["react", "react-dom", "vite"], "docker_template": "react", "default_port": 5173},
    "Next.js": {"slug": "nextjs", "app_type": "web_app", "multi_instance": True, "website_managed": True, "native_kind": "node_project", "npm_packages": ["next", "react", "react-dom"], "docker_template": "nextjs", "default_port": 3001},
    "Vue.js": {"slug": "vuejs", "app_type": "web_app", "multi_instance": True, "website_managed": True, "native_kind": "node_project", "npm_packages": ["vue", "vite"], "docker_template": "vuejs", "default_port": 5174},
    "Laravel": {"slug": "laravel", "app_type": "web_app", "multi_instance": True, "website_managed": True, "native_kind": "php_scaffold", "docker_template": "laravel", "default_port": 8001},
    "Django": {"slug": "django", "app_type": "web_app", "multi_instance": True, "website_managed": True, "native_kind": "python_venv", "packages": ["django"], "docker_template": "django", "default_port": 8002},
    "Express.js": {"slug": "express", "app_type": "web_app", "multi_instance": True, "website_managed": True, "native_kind": "node_project", "npm_packages": ["express"], "docker_template": "express", "default_port": 4000},
    "PostgreSQL": {"slug": "postgresql", "app_type": "program", "multi_version": True, "native_kind": "os_package", "pkg_key": "postgresql", "docker_template": "postgres", "default_port": 5432},
    "MySQL": {"slug": "mysql", "app_type": "program", "multi_version": True, "native_kind": "os_package", "pkg_key": "mysql", "docker_template": "mysql", "default_port": 3306},
    "Redis": {"slug": "redis", "app_type": "program", "multi_version": True, "native_kind": "os_package", "pkg_key": "redis", "docker_template": "redis", "default_port": 6379},
    "MongoDB": {"slug": "mongodb", "app_type": "program", "multi_version": True, "native_kind": "os_package", "pkg_key": "mongodb", "docker_template": "mongodb", "default_port": 27017},
    "Docker": {"slug": "docker", "app_type": "program", "multi_version": False, "native_kind": "os_package", "pkg_key": "docker", "docker_template": None, "default_port": 2375},
    "Nginx": {"slug": "nginx", "app_type": "program", "multi_version": True, "native_kind": "os_package", "pkg_key": "nginx", "docker_template": "nginx", "default_port": 80},
    "PHP-FPM": {"slug": "php-fpm", "app_type": "program", "multi_version": True, "native_kind": "os_package", "pkg_key": "php-fpm", "docker_template": "php-fpm", "default_port": 9000},
    "Tailwind CSS": {"slug": "tailwind", "app_type": "web_app", "multi_instance": True, "website_managed": True, "native_kind": "node_project", "npm_packages": ["tailwindcss"], "docker_template": "tailwind", "default_port": 5175},
    "Supabase": {"slug": "supabase", "app_type": "web_app", "multi_instance": True, "website_managed": True, "native_kind": "node_project", "npm_packages": ["supabase"], "docker_template": "supabase", "default_port": 54321},
    "Flask": {"slug": "flask", "app_type": "web_app", "multi_instance": True, "website_managed": True, "native_kind": "python_venv", "packages": ["flask"], "docker_template": "flask", "default_port": 5000},
    "Golang": {"slug": "golang", "app_type": "program", "multi_version": True, "native_kind": "os_package", "pkg_key": "golang", "docker_template": "golang", "default_port": 8082},
    "Rust": {"slug": "rust", "app_type": "program", "multi_version": True, "native_kind": "os_package", "pkg_key": "rust", "docker_template": "rust", "default_port": 8083},
    ".NET SDK (C#)": {"slug": "dotnet", "app_type": "program", "multi_version": True, "native_kind": "os_package", "pkg_key": "dotnet", "docker_template": "dotnet", "default_port": 5000},
    "Flutter SDK": {"slug": "flutter", "app_type": "program", "multi_version": True, "native_kind": "os_package", "pkg_key": "flutter", "docker_template": "flutter", "default_port": 8080},
    "Python": {"slug": "python", "app_type": "program", "multi_version": True, "native_kind": "os_package", "pkg_key": "python", "docker_template": "python", "default_port": 8000},
    "Java (OpenJDK)": {"slug": "java", "app_type": "program", "multi_version": True, "native_kind": "os_package", "pkg_key": "java", "docker_template": "java", "default_port": 8080},
    "Kotlin": {"slug": "kotlin", "app_type": "program", "multi_version": True, "native_kind": "os_package", "pkg_key": "kotlin", "docker_template": "java", "default_port": 8080},
    "Dart SDK": {"slug": "dart", "app_type": "program", "multi_version": True, "native_kind": "os_package", "pkg_key": "dart", "docker_template": None, "default_port": 8080},
    "Elixir": {"slug": "elixir", "app_type": "program", "multi_version": True, "native_kind": "os_package", "pkg_key": "elixir", "docker_template": None, "default_port": 4000},
    "Swift": {"slug": "swift", "app_type": "program", "multi_version": True, "native_kind": "os_package", "pkg_key": "swift", "docker_template": None, "default_port": 8080},
    "C++ (CMake)": {"slug": "cpp", "app_type": "program", "multi_version": True, "native_kind": "os_package", "pkg_key": "cpp", "docker_template": None, "default_port": 8080},
    "Ruby": {"slug": "ruby", "app_type": "program", "multi_version": True, "native_kind": "os_package", "pkg_key": "ruby", "docker_template": "ruby", "default_port": 3000},
    "Bun": {"slug": "bun", "app_type": "program", "multi_version": True, "native_kind": "os_package", "pkg_key": "bun", "docker_template": "bun", "default_port": 3000},
    "Deno": {"slug": "deno", "app_type": "program", "multi_version": True, "native_kind": "os_package", "pkg_key": "deno", "docker_template": "deno", "default_port": 8000},
    "Apache HTTP": {"slug": "apache", "app_type": "program", "multi_version": True, "native_kind": "os_package", "pkg_key": "apache", "docker_template": "apache", "default_port": 80},
    "Caddy": {"slug": "caddy", "app_type": "program", "multi_version": True, "native_kind": "os_package", "pkg_key": "caddy", "docker_template": "caddy", "default_port": 80},
    "Traefik": {"slug": "traefik", "app_type": "program", "multi_version": True, "native_kind": "os_package", "pkg_key": "traefik", "docker_template": "traefik", "default_port": 8080},
    "MariaDB": {"slug": "mariadb", "app_type": "program", "multi_version": True, "native_kind": "os_package", "pkg_key": "mariadb", "docker_template": "mariadb", "default_port": 3306},
    "SQLite": {"slug": "sqlite", "app_type": "program", "multi_version": True, "native_kind": "os_package", "pkg_key": "sqlite", "docker_template": "sqlite", "default_port": 0},
    "Memcached": {"slug": "memcached", "app_type": "program", "multi_version": True, "native_kind": "os_package", "pkg_key": "memcached", "docker_template": "memcached", "default_port": 11211},
    "RabbitMQ": {"slug": "rabbitmq", "app_type": "program", "multi_version": True, "native_kind": "os_package", "pkg_key": "rabbitmq", "docker_template": "rabbitmq", "default_port": 15672},
    "phpMyAdmin": {"slug": "phpmyadmin", "app_type": "web_app", "multi_instance": True, "website_managed": True, "native_kind": "db_tool", "tool_id": "phpmyadmin", "docker_template": "phpmyadmin", "default_port": 8888, "native_supported": True},
    "Git": {"slug": "git", "app_type": "program", "multi_version": False, "native_kind": "os_package", "pkg_key": "git", "docker_template": None, "default_port": 0},
    "Cloudflared": {"slug": "cloudflared", "app_type": "program", "multi_version": True, "native_kind": "os_package", "pkg_key": "cloudflared", "docker_template": "cloudflared", "default_port": 0},
    "PM2": {"slug": "pm2", "app_type": "program", "multi_version": True, "native_kind": "os_package", "pkg_key": "pm2", "docker_template": "pm2", "default_port": 9615},
    "FFmpeg": {"slug": "ffmpeg", "app_type": "program", "multi_version": True, "native_kind": "os_package", "pkg_key": "ffmpeg", "docker_template": "ffmpeg", "default_port": 0},
    "Supervisor": {"slug": "supervisor", "app_type": "program", "multi_version": True, "native_kind": "os_package", "pkg_key": "supervisor", "docker_template": "supervisor", "default_port": 9001},
    "Grafana": {"slug": "grafana", "app_type": "web_app", "multi_instance": True, "website_managed": True, "native_kind": "os_package", "pkg_key": "grafana", "docker_template": "grafana", "default_port": 3000},
    "Prometheus": {"slug": "prometheus", "app_type": "web_app", "multi_instance": True, "website_managed": True, "native_kind": "os_package", "pkg_key": "prometheus", "docker_template": "prometheus", "default_port": 9090},
    "MinIO": {"slug": "minio", "app_type": "web_app", "multi_instance": True, "website_managed": True, "native_kind": "os_package", "pkg_key": "minio", "docker_template": "minio", "default_port": 9000},
    "Gitea": {"slug": "gitea", "app_type": "web_app", "multi_instance": True, "website_managed": True, "native_kind": "os_package", "pkg_key": "gitea", "docker_template": "gitea", "default_port": 3000},
    "n8n": {"slug": "n8n", "app_type": "web_app", "multi_instance": True, "website_managed": True, "native_kind": "os_package", "pkg_key": "n8n", "docker_template": "n8n", "default_port": 5678},
    "Portainer": {"slug": "portainer", "app_type": "web_app", "multi_instance": True, "website_managed": True, "native_kind": "docker_only", "docker_template": "portainer", "default_port": 9443, "native_supported": False},
    "Uptime Kuma": {"slug": "uptime-kuma", "app_type": "web_app", "multi_instance": True, "website_managed": True, "native_kind": "docker_only", "docker_template": "uptime-kuma", "default_port": 3001, "native_supported": False},
    "Ghost CMS": {"slug": "ghost", "app_type": "web_app", "multi_instance": True, "website_managed": True, "native_kind": "docker_only", "docker_template": "ghost", "default_port": 2368, "native_supported": False},
    "NestJS": {"slug": "nestjs", "app_type": "web_app", "multi_instance": True, "website_managed": True, "native_kind": "node_project", "npm_packages": ["express"], "docker_template": "nestjs", "default_port": 3000},
    "SvelteKit": {"slug": "svelte", "app_type": "web_app", "multi_instance": True, "website_managed": True, "native_kind": "node_project", "npm_packages": ["vite"], "docker_template": "svelte", "default_port": 5173},
    "Spring Boot": {"slug": "spring", "app_type": "web_app", "multi_instance": True, "website_managed": True, "native_kind": "java_app", "docker_template": "spring", "default_port": 8080, "native_supported": True},
    "Flutter": {"slug": "flutter", "app_type": "program", "multi_version": True, "native_kind": "os_package", "pkg_key": "flutter", "docker_template": None, "default_port": 8080},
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
    return {
        "name": app_name,
        "slug": slug,
        "app_type": "web_app",
        "multi_instance": True,
        "website_managed": True,
        "native_kind": "project_dir",
        "docker_template": slug,
        "default_port": 8080,
    }


def _is_dotnet_runtime(runtime: Optional[str]) -> bool:
    rt = (runtime or "").lower()
    return any(k in rt for k in ("c#", ".net", "dotnet", "csharp", "aspnet"))


def _is_flutter_runtime(runtime: Optional[str]) -> bool:
    rt = (runtime or "").lower()
    return "flutter" in rt


def _is_java_runtime(runtime: Optional[str]) -> bool:
    rt = (runtime or "").lower()
    return any(k in rt for k in ("java", "spring", "quarkus", "micronaut", "jvm", "kotlin"))


def _is_kotlin_runtime(runtime: Optional[str]) -> bool:
    rt = (runtime or "").lower()
    return any(k in rt for k in ("kotlin", "ktor", "kobweb", "http4k"))


def _is_rust_runtime(runtime: Optional[str]) -> bool:
    rt = (runtime or "").lower()
    return any(k in rt for k in ("rust", "cargo", "actix", "axum", "rocket", "leptos", "dioxus"))


def _is_dart_runtime(runtime: Optional[str]) -> bool:
    rt = (runtime or "").lower()
    return "dart" in rt and "flutter" not in rt


def _is_elixir_runtime(runtime: Optional[str]) -> bool:
    rt = (runtime or "").lower()
    return any(k in rt for k in ("elixir", "phoenix", "liveview"))


def _is_swift_runtime(runtime: Optional[str]) -> bool:
    rt = (runtime or "").lower()
    return any(k in rt for k in ("swift", "vapor", "hummingbird"))


def _is_cpp_runtime(runtime: Optional[str]) -> bool:
    rt = (runtime or "").lower()
    return any(k in rt for k in ("c++", "cpp", "cmake", "drogon", "crow", "oatpp"))


def _find_java_binary(preferred_version: Optional[str] = None) -> Optional[str]:
    if preferred_version:
        m_maj = re.search(r"(\d+)", str(preferred_version))
        if m_maj:
            maj = m_maj.group(1)
            import glob as _glob
            patterns = (
                [
                    rf"C:\Program Files\Eclipse Adoptium\jdk-{maj}*\bin\java.exe",
                    rf"C:\Program Files\Java\jdk-{maj}*\bin\java.exe",
                ]
                if os.name == "nt"
                else [
                    f"/opt/homebrew/opt/openjdk@{maj}/bin/java",
                    f"/usr/local/opt/openjdk@{maj}/bin/java",
                    f"/Library/Java/JavaVirtualMachines/*{maj}*/Contents/Home/bin/java",
                    f"/usr/lib/jvm/*{maj}*/bin/java",
                ]
            )
            for pat in patterns:
                for hit in sorted(_glob.glob(pat), reverse=True):
                    if os.path.isfile(hit):
                        return hit
    return PackageManagerService.find_binary(
        ["java", "java.exe"],
        [
            r"C:\Program Files\Eclipse Adoptium\jdk-*\bin\java.exe",
            r"C:\Program Files\Java\jdk-*\bin\java.exe",
        ],
        service_key="java",
    )


def _resolve_java_home(java_bin: Optional[str]) -> str:
    if not java_bin:
        return ""
    try:
        real_java = os.path.realpath(java_bin)
        bin_dir = os.path.dirname(real_java)
        if os.path.basename(bin_dir).lower() == "bin":
            cand = os.path.dirname(bin_dir)
            if os.path.isdir(cand):
                return cand
    except OSError:
        pass
    return ""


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


_NITRO_WORKER_RUNNER_SCRIPT = r'''import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import { Readable } from "node:stream";
import { pathToFileURL } from "node:url";

const MIME = {
  ".html": "text/html; charset=utf-8",
  ".htm": "text/html; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".mjs": "application/javascript; charset=utf-8",
  ".cjs": "application/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".webmanifest": "application/manifest+json; charset=utf-8",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".webp": "image/webp",
  ".gif": "image/gif",
  ".ico": "image/x-icon",
  ".woff": "font/woff",
  ".woff2": "font/woff2",
  ".ttf": "font/ttf",
  ".otf": "font/otf",
  ".eot": "application/vnd.ms-fontobject",
  ".txt": "text/plain; charset=utf-8",
  ".xml": "application/xml; charset=utf-8",
  ".wasm": "application/wasm",
  ".map": "application/json; charset=utf-8",
  ".pdf": "application/pdf",
};

function parseArgs(argv) {
  const out = {};
  for (let i = 0; i < argv.length; i += 1) {
    if (argv[i].startsWith("--") && i + 1 < argv.length) {
      out[argv[i].slice(2)] = argv[i + 1];
      i += 1;
    }
  }
  return out;
}

const args = parseArgs(process.argv.slice(2));
const entryPath = path.resolve(args.entry || ".output/server/index.mjs");
const publicDir = args.public ? path.resolve(args.public) : path.resolve(path.dirname(entryPath), "..", "public");
const port = Number(args.port || process.env.PORT || 3000);
const host = args.host || process.env.HOST || "0.0.0.0";

const workerMod = await import(pathToFileURL(entryPath).href);
const worker = workerMod?.default ?? workerMod;
const fetchHandler = typeof worker?.fetch === "function" ? worker.fetch.bind(worker) : null;
if (!fetchHandler) {
  console.error(`[crosspanel-nitro] Missing fetch handler in ${entryPath}`);
  process.exit(1);
}

const publicRootResolved = path.resolve(publicDir);
const assetsBinding = {
  async fetch(assetReq) {
    try {
      const reqUrl = new URL(typeof assetReq === "string" ? assetReq : assetReq.url, "http://localhost");
      const rel = decodeURIComponent(reqUrl.pathname).replace(/^\/+/, "");
      const candidate = path.resolve(publicRootResolved, rel);
      if (candidate !== publicRootResolved && !candidate.startsWith(publicRootResolved + path.sep)) {
        return new Response("Forbidden", { status: 403 });
      }
      const st = fs.existsSync(candidate) ? fs.statSync(candidate) : null;
      if (!st || !st.isFile()) {
        return new Response("Not Found", { status: 404 });
      }
      const ext = path.extname(candidate).toLowerCase();
      const headers = new Headers({
        "content-type": MIME[ext] || "application/octet-stream",
        "content-length": String(st.size),
      });
      if (reqUrl.pathname.startsWith("/assets/")) {
        headers.set("cache-control", "public, max-age=31536000, immutable");
      }
      const method = (typeof assetReq === "object" && assetReq?.method) ? assetReq.method.toUpperCase() : "GET";
      if (method === "HEAD") {
        return new Response(null, { status: 200, headers });
      }
      const stream = Readable.toWeb(fs.createReadStream(candidate));
      return new Response(stream, { status: 200, headers });
    } catch {
      return new Response("Not Found", { status: 404 });
    }
  },
};

const envObj = { ...process.env, ASSETS: assetsBinding };
const ctxObj = {
  waitUntil(promise) {
    Promise.resolve(promise).catch(() => {});
  },
  passThroughOnException() {},
};

const server = http.createServer(async (req, res) => {
  try {
    const method = (req.method || "GET").toUpperCase();
    const reqHost = req.headers.host || `127.0.0.1:${port}`;
    const fullUrl = new URL(req.url || "/", `http://${reqHost}`);
    const headers = new Headers();
    for (const [k, v] of Object.entries(req.headers)) {
      if (v === undefined) continue;
      const low = k.toLowerCase();
      if (low === "connection" || low === "keep-alive" || low === "transfer-encoding") continue;
      if (Array.isArray(v)) {
        for (const item of v) headers.append(k, item);
      } else {
        headers.set(k, v);
      }
    }
    const init = { method, headers };
    if (method !== "GET" && method !== "HEAD") {
      init.body = Readable.toWeb(req);
      init.duplex = "half";
    }
    const webReq = new Request(fullUrl.toString(), init);
    const webRes = await fetchHandler(webReq, envObj, ctxObj);
    res.statusCode = webRes.status || 200;
    const setCookies = typeof webRes.headers.getSetCookie === "function" ? webRes.headers.getSetCookie() : [];
    for (const [k, v] of webRes.headers.entries()) {
      if (k.toLowerCase() === "set-cookie") continue;
      res.setHeader(k, v);
    }
    if (setCookies.length > 0) {
      res.setHeader("set-cookie", setCookies);
    }
    if (!webRes.body || method === "HEAD") {
      res.end();
      return;
    }
    const nodeStream = Readable.fromWeb(webRes.body);
    nodeStream.on("error", () => {
      if (!res.writableEnded) res.end();
    });
    nodeStream.pipe(res);
  } catch (err) {
    if (!res.headersSent) {
      res.statusCode = 500;
      res.setHeader("content-type", "text/plain; charset=utf-8");
    }
    res.end(err instanceof Error ? err.message : "Internal Server Error");
  }
});

server.listen(port, host, () => {
  console.log(`[crosspanel-nitro] Serving worker bundle on http://${host}:${port}`);
});
'''


def _ensure_nitro_worker_script(app_dir: str) -> str:
    os.makedirs(app_dir, exist_ok=True)
    script_path = os.path.join(app_dir, ".crosspanel_nitro_worker.mjs")
    with open(script_path, "w", encoding="utf-8") as fp:
        fp.write(_NITRO_WORKER_RUNNER_SCRIPT)
    return script_path


def _inspect_nitro_output(work_dir: str) -> Tuple[bool, bool, str]:
    """Return (has_entry, is_worker_fetch_bundle, public_dir_path) for `.output/server/index.mjs`."""
    nitro_entry = os.path.join(work_dir, ".output", "server", "index.mjs")
    if not os.path.isfile(nitro_entry):
        return False, None, os.path.join(work_dir, ".output", "public")

    pub_rel = "public"
    preset = ""
    nitro_json = os.path.join(work_dir, ".output", "nitro.json")
    if os.path.isfile(nitro_json):
        try:
            meta = json.loads(open(nitro_json, "r", encoding="utf-8", errors="replace").read())
            if isinstance(meta, dict):
                preset = str(meta.get("preset") or "").strip().lower()
                pub_rel = str(meta.get("publicDir") or "public").strip("/") or "public"
        except Exception:
            pass

    pub_dir = os.path.join(work_dir, ".output", pub_rel)
    if any(k in preset for k in ("cloudflare", "vercel-edge", "netlify-edge", "deno")):
        return True, True, pub_dir
    if os.path.isfile(os.path.join(work_dir, ".output", "server", "wrangler.json")) and "node" not in preset:
        return True, True, pub_dir
    if preset and "node" not in preset and "bun" not in preset:
        return True, True, pub_dir

    # Heuristic inspection when nitro.json is absent: worker bundles export default { fetch }
    # without calling server.listen() or importing node:http.
    if not preset:
        try:
            txt = open(nitro_entry, "r", encoding="utf-8", errors="replace").read()
            tail = txt[-4096:]
            if "cloudflare_module_default" in tail or ("env.ASSETS" in tail and "createServer" not in txt):
                return True, True, pub_dir
        except Exception:
            pass

    return True, False, pub_dir


def _nitro_output_start_command(node_bin: str, work_dir: str, app_dir: Optional[str], port: int) -> str:
    has_entry, is_worker, pub_dir = _inspect_nitro_output(work_dir)
    if not has_entry:
        return ""
    nitro_entry = os.path.join(work_dir, ".output", "server", "index.mjs")
    if is_worker:
        runner = _ensure_nitro_worker_script(app_dir or work_dir)
        return f'"{node_bin}" "{runner}" --entry "{nitro_entry}" --public "{pub_dir}" --port {port}'
    return f'"{node_bin}" "{nitro_entry}"'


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


def _build_runtime_env(env_map: Dict[str, str], work_dir: Optional[str] = None) -> Dict[str, str]:
    merged = {**os.environ, **env_map}
    sep = ";" if os.name == "nt" else ":"
    prefix_paths: List[str] = []
    if work_dir:
        venv_bin = os.path.join(work_dir, ".venv", "Scripts" if os.name == "nt" else "bin")
        node_bin_dir = os.path.join(work_dir, "node_modules", ".bin")
        for p in (venv_bin, node_bin_dir):
            if os.path.isdir(p):
                prefix_paths.append(p)

    # Also include real parent dirs of discovered host toolchains (e.g. /opt/homebrew/opt/php@8.3/bin)
    discovered_dirs: List[str] = []
    java_bin = _find_java_binary(env_map.get("CROSSPANEL_JAVA_VERSION") or None)
    java_home = _resolve_java_home(java_bin)
    if java_home:
        java_home_bin = os.path.join(java_home, "bin")
        if os.path.isdir(java_home_bin):
            prefix_paths.append(java_home_bin)
    if java_bin:
        jb_dir = os.path.dirname(java_bin)
        if jb_dir and jb_dir not in prefix_paths:
            prefix_paths.append(jb_dir)

    for bins in (
        ["node", "node.exe"],
        ["php", "php.exe"],
        ["composer", "composer.bat"],
        ["python3", "python", "python.exe"],
        ["go", "go.exe"],
        ["dotnet", "dotnet.exe"],
        ["flutter", "flutter.bat", "flutter.exe"],
        ["dart", "dart.exe"],
        ["mvn", "mvn.cmd"],
        ["gradle", "gradle.bat"],
        ["kotlinc", "kotlinc.bat"],
        ["cargo", "cargo.exe"],
        ["ruby", "ruby.exe"],
        ["bundle", "bundle.bat"],
        ["elixir", "elixir.bat"],
        ["mix", "mix.bat"],
        ["swift", "swift.exe"],
        ["cmake", "cmake.exe"],
    ):
        hit = PackageManagerService.find_binary(bins)
        if hit:
            d = os.path.dirname(hit)
            if d and d not in discovered_dirs:
                discovered_dirs.append(d)

    if os.name != "nt":
        extra_paths = [
            *discovered_dirs,
            "/opt/homebrew/bin",
            "/opt/homebrew/opt/php@8.3/bin",
            "/opt/homebrew/opt/php@8.2/bin",
            "/opt/homebrew/opt/php/bin",
            "/usr/local/share/dotnet",
            "/usr/share/dotnet",
            os.path.expanduser("~/.dotnet"),
            "/opt/homebrew/share/flutter/bin",
            "/opt/flutter/bin",
            "/usr/local/flutter/bin",
            os.path.expanduser("~/development/flutter/bin"),
            os.path.expanduser("~/flutter/bin"),
            os.path.expanduser("~/fvm/default/bin"),
            os.path.expanduser("~/snap/flutter/common/flutter/bin"),
            os.path.expanduser("~/.local/bin"),
        ]
    else:
        extra_paths = [
            *discovered_dirs,
            os.path.expanduser(r"~\development\flutter\bin"),
            os.path.expanduser(r"~\flutter\bin"),
            os.path.expanduser(r"~\fvm\default\bin"),
            r"C:\src\flutter\bin",
            r"C:\flutter\bin",
        ]

    curr_parts = [p for p in merged.get("PATH", "").split(sep) if p]
    seen_cmp = {p.lower() if os.name == "nt" else p for p in prefix_paths}
    final_parts = list(prefix_paths)
    for p in [*curr_parts, *extra_paths]:
        key = p.lower() if os.name == "nt" else p
        if key not in seen_cmp:
            seen_cmp.add(key)
            final_parts.append(p)
    merged["PATH"] = sep.join(final_parts)

    if java_home:
        existing_jh = (merged.get("JAVA_HOME") or "").strip()
        if not existing_jh or not os.path.isdir(existing_jh):
            merged["JAVA_HOME"] = java_home

    # Ensure .NET CLI always has a writable home & root (prevents macOS/daemon "home directory could not be determined" error)
    dotnet_bin = PackageManagerService.find_binary(["dotnet", "dotnet.exe"], [r"C:\Program Files\dotnet\dotnet.exe"])
    if dotnet_bin:
        dotnet_home = os.path.join(settings.DATA_DIR, "dotnet_home")
        try:
            os.makedirs(dotnet_home, exist_ok=True)
        except Exception:
            pass
        merged.setdefault("DOTNET_CLI_HOME", dotnet_home)
        merged.setdefault("DOTNET_ROOT", os.path.dirname(os.path.realpath(dotnet_bin)))
        merged.setdefault("DOTNET_NOLOGO", "1")
        merged.setdefault("DOTNET_CLI_TELEMETRY_OPTOUT", "1")
        merged.setdefault("DOTNET_SKIP_FIRST_TIME_EXPERIENCE", "1")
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
    if low in ("rust", "cargo", "actix", "axum", "rocket"):
        return "Rust"
    if low in ("dotnet", ".net", ".net core", "c#", "csharp", "c# (.net)", "aspnet", "asp.net"):
        return "C# (.NET)"
    if low in ("flutter", "flutter web", "flutter-web"):
        return "Flutter Web"
    if low in ("dart", "dart-sdk", "dart_frog", "serverpod"):
        return "Dart"
    if low in ("kotlin", "ktor", "http4k", "kobweb"):
        return "Kotlin"
    if low in ("java", "spring", "spring-boot", "springboot", "quarkus", "micronaut", "jvm"):
        return "Java"
    if low in ("ruby", "rails", "sinatra", "hanami"):
        return "Ruby"
    if low in ("elixir", "phoenix", "liveview"):
        return "Elixir"
    if low in ("swift", "vapor", "hummingbird"):
        return "Swift"
    if low in ("cpp", "c++", "cmake", "drogon", "crow", "oatpp"):
        return "C++"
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
    if rt == "rust":
        return {"install": "", "build": "cargo build --release", "start": ""}
    if _is_dotnet_runtime(rt):
        return {"install": "dotnet restore", "build": "dotnet publish -c Release -o ./out", "start": ""}
    if _is_flutter_runtime(rt):
        return {"install": "flutter pub get", "build": "flutter build web --release", "start": ""}
    if rt == "dart":
        return {"install": "dart pub get", "build": "", "start": ""}
    if _is_java_runtime(rt):
        return {"install": "", "build": "", "start": ""}
    if rt == "ruby":
        return {"install": "bundle install", "build": "", "start": ""}
    if rt == "elixir":
        return {"install": "mix deps.get", "build": "mix compile", "start": "mix phx.server"}
    if rt == "swift":
        return {"install": "", "build": "swift build -c release", "start": ""}
    if rt in ("c++", "cpp"):
        return {"install": "", "build": "cmake -S . -B build -DCMAKE_BUILD_TYPE=Release && cmake --build build", "start": ""}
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


def _detached_popen_kwargs() -> Dict[str, Any]:
    if os.name == "nt":
        flags = 0
        for flag_name in ("DETACHED_PROCESS", "CREATE_NEW_PROCESS_GROUP", "CREATE_NO_WINDOW"):
            flags |= getattr(subprocess, flag_name, 0)
        return {"creationflags": flags, "stdin": subprocess.DEVNULL, "close_fds": True}
    return {"start_new_session": True, "stdin": subprocess.DEVNULL}


def _read_pid(app_dir: str) -> Optional[int]:
    pid_file = os.path.join(app_dir, ".crosspanel.pid")
    if not os.path.isfile(pid_file):
        return None
    try:
        with open(pid_file, "r", encoding="utf-8") as pf:
            pid = int(pf.read().strip())
        if pid > 0:
            try:
                import psutil

                if psutil.pid_exists(pid):
                    proc = psutil.Process(pid)
                    if proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE:
                        return pid
            except Exception:
                if os.name != "nt":
                    os.kill(pid, 0)
                    return pid
    except Exception:
        pass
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
        with open(pid_file, "r", encoding="utf-8") as pf:
            pid = int(pf.read().strip())
        if pid > 0:
            try:
                import psutil

                proc = psutil.Process(pid)
                proc.terminate()
                try:
                    proc.wait(timeout=2.0)
                except psutil.TimeoutExpired:
                    proc.kill()
            except Exception:
                if os.name != "nt":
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
    fw_info: Optional[Dict[str, Any]] = None,
) -> str:
    if explicit_start and explicit_start.strip():
        return explicit_start.strip()

    info = fw_info or detect_project_framework(work_dir)
    fw = info.get("framework") or ""

    # 1. Flutter Web
    if fw == "flutter" or _is_flutter_runtime(runtime) or _is_prebuilt_flutter_web(work_dir, output_dir):
        flutter_web_dir = _find_flutter_web_dir(work_dir, output_dir)
        if flutter_web_dir:
            spa_script = _ensure_spa_server_script(app_dir or work_dir)
            return f'"{sys.executable}" "{spa_script}" --dir "{flutter_web_dir}" --port {port}'

    # 2. Next.js (static export, standalone server, or `next start -H 0.0.0.0 -p PORT`)
    if fw == "nextjs":
        out_dir = os.path.join(work_dir, "out")
        next_build_id = os.path.join(work_dir, ".next", "BUILD_ID")
        if os.path.isfile(os.path.join(out_dir, "index.html")) and (info.get("is_static_spa") or not os.path.isfile(next_build_id)):
            spa_script = _ensure_spa_server_script(app_dir or work_dir)
            return f'"{sys.executable}" "{spa_script}" --dir "{out_dir}" --port {port}'
        standalone_srv = os.path.join(work_dir, ".next", "standalone", "server.js")
        node_bin = PackageManagerService.find_binary(["node", "node.exe"]) or "node"
        if os.path.isfile(standalone_srv):
            # Copy static/public assets into standalone dir when missing
            st_dir = os.path.dirname(standalone_srv)
            for src_rel, dst_rel in ((os.path.join(".next", "static"), os.path.join(".next", "static")), ("public", "public")):
                s_p = os.path.join(work_dir, src_rel)
                d_p = os.path.join(st_dir, dst_rel)
                if os.path.isdir(s_p) and not os.path.exists(d_p):
                    try:
                        shutil.copytree(s_p, d_p)
                    except Exception:
                        pass
            return f'"{node_bin}" "{standalone_srv}"'
        local_next = os.path.join(work_dir, "node_modules", ".bin", "next.cmd" if os.name == "nt" else "next")
        if os.path.isfile(local_next):
            return f'"{local_next}" start -H 0.0.0.0 -p {port}'
        npx_bin = PackageManagerService.find_binary(["npx", "npx.cmd"]) or "npx"
        return f'"{npx_bin}" next start -H 0.0.0.0 -p {port}'

    # 3. Nuxt (Nitro SSR `.output/server/index.mjs` or static `.output/public`)
    if fw == "nuxt":
        node_bin = PackageManagerService.find_binary(["node", "node.exe"]) or "node"
        nitro_cmd = _nitro_output_start_command(node_bin, work_dir, app_dir, port)
        if nitro_cmd:
            return nitro_cmd
        for static_cand in (os.path.join(work_dir, ".output", "public"), os.path.join(work_dir, "dist")):
            if os.path.isfile(os.path.join(static_cand, "index.html")):
                spa_script = _ensure_spa_server_script(app_dir or work_dir)
                return f'"{sys.executable}" "{spa_script}" --dir "{static_cand}" --port {port}'
        pm_name, pm_bin = detect_node_package_manager(work_dir)
        scripts = info.get("scripts") or {}
        if pm_bin and "start" in scripts:
            return node_run_command(pm_name, pm_bin, "start")

    # 4b. Angular (12-19+ CSR SPA or SSR) & AngularJS 1.x
    if fw in ("angular", "angularjs"):
        node_bin = PackageManagerService.find_binary(["node", "node.exe"]) or "node"
        browser_dir, ssr_entry = find_angular_output_dir(work_dir, output_dir)
        if ssr_entry and os.path.isfile(ssr_entry):
            return f'"{node_bin}" "{ssr_entry}"'
        if fw == "angularjs" and not info.get("is_static_spa"):
            pm_name, pm_bin = detect_node_package_manager(work_dir)
            scripts = info.get("scripts") or {}
            if pm_bin and "start" in scripts:
                return node_run_command(pm_name, pm_bin, "start")
            for rel in ("server.js", "app.js", "index.js", "dist/server.js"):
                cand = os.path.join(work_dir, rel)
                if os.path.isfile(cand):
                    return f'"{node_bin}" "{cand}"'
        if browser_dir and os.path.isfile(os.path.join(browser_dir, "index.html")):
            spa_script = _ensure_spa_server_script(app_dir or work_dir)
            return f'"{sys.executable}" "{spa_script}" --dir "{browser_dir}" --port {port}'
        pm_name, pm_bin = detect_node_package_manager(work_dir)
        scripts = info.get("scripts") or {}
        if pm_bin and "start" in scripts:
            return node_run_command(pm_name, pm_bin, "start")

    # 4. React (Vite / CRA / Remix / SolidJS), Vue, SvelteKit, Astro
    if fw in ("react", "vue", "svelte", "astro"):
        node_bin = PackageManagerService.find_binary(["node", "node.exe"]) or "node"
        if fw == "svelte" and os.path.isfile(os.path.join(work_dir, "build", "index.js")):
            return f'"{node_bin}" "{os.path.join(work_dir, "build", "index.js")}"'
        if fw == "astro" and os.path.isfile(os.path.join(work_dir, "dist", "server", "entry.mjs")):
            return f'"{node_bin}" "{os.path.join(work_dir, "dist", "server", "entry.mjs")}"'
        nitro_cmd = _nitro_output_start_command(node_bin, work_dir, app_dir, port)
        if nitro_cmd:
            return nitro_cmd
        if os.path.isfile(os.path.join(work_dir, "build", "server", "index.js")):
            for srv_bin in ("react-router-serve", "remix-serve"):
                local_srv = os.path.join(work_dir, "node_modules", ".bin", f"{srv_bin}.cmd" if os.name == "nt" else srv_bin)
                if os.path.isfile(local_srv):
                    return f'"{local_srv}" "{os.path.join(work_dir, "build", "server", "index.js")}"'
        if info.get("is_static_spa"):
            out_target = os.path.join(work_dir, output_dir) if output_dir and output_dir not in ("./", ".") else ""
            for cand in (
                out_target,
                os.path.join(work_dir, "dist"),
                os.path.join(work_dir, "build"),
                os.path.join(work_dir, "out"),
                os.path.join(work_dir, ".output", "public"),
            ):
                if cand and os.path.isfile(os.path.join(cand, "index.html")):
                    spa_script = _ensure_spa_server_script(app_dir or work_dir)
                    return f'"{sys.executable}" "{spa_script}" --dir "{cand}" --port {port}'
        pm_name, pm_bin = detect_node_package_manager(work_dir)
        scripts = info.get("scripts") or {}
        if pm_bin and "start" in scripts:
            return node_run_command(pm_name, pm_bin, "start")

    # 4b. Angular (12-19+ CSR SPA or SSR) & AngularJS 1.x
    if fw in ("angular", "angularjs"):
        node_bin = PackageManagerService.find_binary(["node", "node.exe"]) or "node"
        browser_dir, ssr_entry = find_angular_output_dir(work_dir, output_dir)
        if ssr_entry and os.path.isfile(ssr_entry):
            return f'"{node_bin}" "{ssr_entry}"'
        if fw == "angularjs" and not info.get("is_static_spa"):
            pm_name, pm_bin = detect_node_package_manager(work_dir)
            scripts = info.get("scripts") or {}
            if pm_bin and "start" in scripts:
                return node_run_command(pm_name, pm_bin, "start")
            for rel in ("server.js", "app.js", "index.js", "dist/server.js"):
                cand = os.path.join(work_dir, rel)
                if os.path.isfile(cand):
                    return f'"{node_bin}" "{cand}"'
        if browser_dir and os.path.isfile(os.path.join(browser_dir, "index.html")):
            spa_script = _ensure_spa_server_script(app_dir or work_dir)
            return f'"{sys.executable}" "{spa_script}" --dir "{browser_dir}" --port {port}'
        pm_name, pm_bin = detect_node_package_manager(work_dir)
        scripts = info.get("scripts") or {}
        if pm_bin and "start" in scripts:
            return node_run_command(pm_name, pm_bin, "start")

    # 5. Laravel (artisan serve or PHP built-in server on public/)
    if fw == "laravel":
        php_bin = PackageManagerService.find_binary(["php", "php.exe"]) or "php"
        if os.path.isfile(os.path.join(work_dir, "artisan")):
            return f'"{php_bin}" artisan serve --host=0.0.0.0 --port={port}'
        pub_dir = os.path.join(work_dir, "public")
        doc_root = pub_dir if os.path.isdir(pub_dir) else work_dir
        return f'"{php_bin}" -S 0.0.0.0:{port} -t "{doc_root}"'

    # 6. Django (gunicorn WSGI on POSIX when installed, else manage.py runserver --noreload)
    if fw == "django":
        _, venv_py, _, venv_gunicorn = get_venv_bins(work_dir)
        py_bin = venv_py if os.path.isfile(venv_py) else find_host_python()
        wsgi_mod = info.get("entry_target") or find_django_wsgi_module(work_dir)
        if os.name != "nt" and wsgi_mod and os.path.isfile(venv_gunicorn):
            return f'"{venv_gunicorn}" {wsgi_mod}:application --bind 0.0.0.0:{port} --workers 2'
        return f'"{py_bin}" manage.py runserver 0.0.0.0:{port} --noreload'

    # 7. FastAPI (isolated .venv uvicorn with auto-detected ASGI module:var)
    if fw == "fastapi":
        _, venv_py, _, _ = get_venv_bins(work_dir)
        py_bin = venv_py if os.path.isfile(venv_py) else find_host_python()
        target = info.get("entry_target") or find_fastapi_target(work_dir) or "main:app"
        return f'"{py_bin}" -m uvicorn {target} --host 0.0.0.0 --port {port}'

    # 8. Flask
    if fw == "flask":
        _, venv_py, _, venv_gunicorn = get_venv_bins(work_dir)
        py_bin = venv_py if os.path.isfile(venv_py) else find_host_python()
        target = info.get("entry_target") or find_flask_target(work_dir) or "app:app"
        if os.name != "nt" and os.path.isfile(venv_gunicorn):
            return f'"{venv_gunicorn}" {target} --bind 0.0.0.0:{port} --workers 2'
        mod_only = target.split(":", 1)[0]
        return f'"{py_bin}" -m flask --app {mod_only} run --host 0.0.0.0 --port {port}'

    # 8b. Python web frameworks (Streamlit, Gradio, Dash, Reflex, NiceGUI, Flet, Litestar, Sanic, Tornado, Pyramid, Bottle)
    if fw == "python" and info.get("sub_framework"):
        _, venv_py, _, _ = get_venv_bins(work_dir)
        py_bin = venv_py if os.path.isfile(venv_py) else find_host_python()
        sub = str(info.get("sub_framework") or "")
        entry = str(info.get("entry_target") or "app.py")
        if sub == "streamlit":
            return f'"{py_bin}" -m streamlit run "{entry}" --server.port={port} --server.address=0.0.0.0 --server.headless=true'
        if sub == "litestar":
            return f'"{py_bin}" -m uvicorn {entry} --host 0.0.0.0 --port {port}'
        if sub == "sanic":
            return f'"{py_bin}" -m sanic {entry} --host=0.0.0.0 --port={port}'
        if sub == "reflex":
            return f'"{py_bin}" -m reflex run --env prod --frontend-port {port} --backend-host 0.0.0.0'
        if os.path.isfile(os.path.join(work_dir, entry)):
            return f'"{py_bin}" "{os.path.join(work_dir, entry)}"'

    # 9. Generic Node.js / Express / NestJS
    if os.path.isfile(os.path.join(work_dir, "package.json")):
        node_bin = PackageManagerService.find_binary(["node", "node.exe"]) or "node"
        nitro_cmd = _nitro_output_start_command(node_bin, work_dir, app_dir, port)
        if nitro_cmd:
            return nitro_cmd
        pm_name, pm_bin = detect_node_package_manager(work_dir)
        try:
            pkg = json.loads(open(os.path.join(work_dir, "package.json"), "r", encoding="utf-8").read())
            scripts = pkg.get("scripts") or {}
            if "start" in scripts:
                return node_run_command(pm_name, pm_bin, "start") if pm_bin else "npm start"
            pkg_main = str(pkg.get("main") or "").strip()
            if pkg_main and os.path.isfile(os.path.join(work_dir, pkg_main)):
                return f'"{node_bin}" "{os.path.join(work_dir, pkg_main)}"'
        except Exception:
            pass
        for rel in ("dist/main.js", "dist/index.js", "dist/server.js", "server.js", "index.js", "app.js"):
            cand = os.path.join(work_dir, rel)
            if os.path.isfile(cand):
                return f'"{node_bin}" "{cand}"'

    # 10. Generic Python
    _, venv_py, _, _ = get_venv_bins(work_dir)
    py_bin = venv_py if os.path.isfile(venv_py) else find_host_python()
    if os.path.isfile(os.path.join(work_dir, "main.py")):
        return f'"{py_bin}" -m uvicorn main:app --host 0.0.0.0 --port {port}'
    if os.path.isfile(os.path.join(work_dir, "app.py")):
        return f'"{py_bin}" app.py'

    # 11. Generic PHP (Symfony, Slim, Lumen, CodeIgniter, CakePHP, Yii, WordPress, PHP)
    for php_root_rel in (output_dir, "public", "webroot", "web", "."):
        if not php_root_rel or php_root_rel == "./":
            cand_dir = work_dir
        else:
            cand_dir = os.path.join(work_dir, php_root_rel)
        if os.path.isfile(os.path.join(cand_dir, "index.php")):
            php_bin = PackageManagerService.find_binary(["php", "php.exe"]) or "php"
            return f'"{php_bin}" -S 0.0.0.0:{port} -t "{cand_dir}"'

    # 12. Go
    go_bin_out = os.path.join(work_dir, "app.exe" if os.name == "nt" else "app")
    if os.path.isfile(go_bin_out):
        return f'"{go_bin_out}"'

    # 12b. Rust (Actix Web, Axum, Rocket, Warp, Poem, Leptos, Dioxus, Loco, Yew/Sycamore WASM)
    if fw == "rust" or runtime.lower() == "rust":
        if info.get("is_static_spa"):
            dist_dir = os.path.join(work_dir, "dist")
            if os.path.isfile(os.path.join(dist_dir, "index.html")):
                spa_script = _ensure_spa_server_script(app_dir or work_dir)
                return f'"{sys.executable}" "{spa_script}" --dir "{dist_dir}" --port {port}'
        rust_bin = find_rust_binary(work_dir)
        if rust_bin:
            return f'"{rust_bin}"'

    # 12c. Ruby (Rails, Hanami, Sinatra, Grape, Roda, Bridgetown)
    if fw == "ruby" or runtime.lower() == "ruby":
        sub = str(info.get("sub_framework") or "")
        if sub == "bridgetown" and os.path.isfile(os.path.join(work_dir, "output", "index.html")):
            spa_script = _ensure_spa_server_script(app_dir or work_dir)
            return f'"{sys.executable}" "{spa_script}" --dir "{os.path.join(work_dir, "output")}" --port {port}'
        bundle_bin = PackageManagerService.find_binary(["bundle", "bundle.bat"]) or "bundle"
        ruby_bin = PackageManagerService.find_binary(["ruby", "ruby.exe"]) or "ruby"
        if sub == "rails" or os.path.isfile(os.path.join(work_dir, "bin", "rails")):
            return f'"{bundle_bin}" exec rails server -b 0.0.0.0 -p {port}'
        if sub == "hanami":
            return f'"{bundle_bin}" exec hanami server --host=0.0.0.0 --port={port}'
        if os.path.isfile(os.path.join(work_dir, "config.ru")):
            return f'"{bundle_bin}" exec rackup -o 0.0.0.0 -p {port}'
        for rb_f in ("app.rb", "server.rb", "main.rb"):
            if os.path.isfile(os.path.join(work_dir, rb_f)):
                return f'"{ruby_bin}" "{os.path.join(work_dir, rb_f)}" -o 0.0.0.0 -p {port}'

    # 12d. Dart (Dart Frog, Shelf, Serverpod, Conduit, Jaspr)
    if fw == "dart" or runtime.lower() == "dart":
        dart_bin = PackageManagerService.find_binary(["dart", "dart.exe"]) or "dart"
        compiled = os.path.join(work_dir, "build", "server.exe" if os.name == "nt" else "server")
        if os.path.isfile(compiled):
            return f'"{compiled}"'
        frog_entry = os.path.join(work_dir, "build", "bin", "server.dart")
        if os.path.isfile(frog_entry):
            return f'"{dart_bin}" "{frog_entry}"'
        entry = str(info.get("entry_target") or "bin/server.dart")
        if os.path.isfile(os.path.join(work_dir, entry)):
            return f'"{dart_bin}" run "{os.path.join(work_dir, entry)}"'

    # 12e. Elixir (Phoenix, LiveView, Surface, Absinthe, Plug)
    if fw == "elixir" or runtime.lower() == "elixir":
        mix_bin = PackageManagerService.find_binary(["mix", "mix.bat"]) or "mix"
        sub = str(info.get("sub_framework") or "")
        if sub == "phoenix":
            return f'"{mix_bin}" phx.server'
        return f'"{mix_bin}" run --no-halt'

    # 12f. Swift (Vapor, Hummingbird, Kitura, Ignite)
    if fw == "swift" or runtime.lower() == "swift":
        sub = str(info.get("sub_framework") or "")
        if sub == "ignite" and os.path.isfile(os.path.join(work_dir, "Build", "index.html")):
            spa_script = _ensure_spa_server_script(app_dir or work_dir)
            return f'"{sys.executable}" "{spa_script}" --dir "{os.path.join(work_dir, "Build")}" --port {port}'
        sw_bin = find_swift_binary(work_dir)
        if sw_bin:
            if sub == "vapor":
                return f'"{sw_bin}" serve --hostname 0.0.0.0 --port {port}'
            if sub == "hummingbird":
                return f'"{sw_bin}" --hostname 0.0.0.0 --port {port}'
            return f'"{sw_bin}"'

    # 12g. C++ (Drogon, Crow, Pistache, Oat++, Cpp-httplib, Wt)
    if fw == "cpp" or runtime.lower() in ("c++", "cpp"):
        sub = str(info.get("sub_framework") or "")
        cpp_bin = find_cpp_binary(work_dir)
        if cpp_bin:
            if sub == "wt":
                return f'"{cpp_bin}" --docroot . --http-address 0.0.0.0 --http-port {port}'
            return f'"{cpp_bin}"'

    # 13. C# (.NET / ASP.NET Core / Blazor)
    if fw == "dotnet" and info.get("is_static_spa"):
        for cand in (
            os.path.join(work_dir, ".crosspanel_dotnet_out", "wwwroot"),
            os.path.join(work_dir, "out", "wwwroot"),
            os.path.join(work_dir, "publish", "wwwroot"),
            os.path.join(work_dir, "wwwroot"),
        ):
            if os.path.isfile(os.path.join(cand, "index.html")):
                spa_script = _ensure_spa_server_script(app_dir or work_dir)
                return f'"{sys.executable}" "{spa_script}" --dir "{cand}" --port {port}'
    dll_entry = _find_dotnet_entry_dll(work_dir, output_dir)
    if dll_entry:
        dotnet_bin = PackageManagerService.find_binary(["dotnet", "dotnet.exe"], [r"C:\Program Files\dotnet\dotnet.exe"]) or "dotnet"
        return f'"{dotnet_bin}" "{dll_entry}" --urls http://0.0.0.0:{port}'
    csproj_entry = _find_dotnet_csproj(work_dir)
    if csproj_entry and (_is_dotnet_runtime(runtime) or fw == "dotnet"):
        dotnet_bin = PackageManagerService.find_binary(["dotnet", "dotnet.exe"], [r"C:\Program Files\dotnet\dotnet.exe"]) or "dotnet"
        return f'"{dotnet_bin}" run --project "{csproj_entry}" --no-launch-profile --urls http://0.0.0.0:{port}'

    # 13b. Java / Spring Boot / Quarkus / Micronaut / Maven / Gradle / Pre-built JAR/WAR
    if fw in ("spring", "java", "quarkus", "micronaut") or _is_java_runtime(runtime):
        java_bin = _find_java_binary(info.get("java_version") or None) or "java"
        jar_artifact = find_java_runnable_artifact(work_dir, output_dir, java_framework=fw)
        if jar_artifact:
            if fw == "quarkus":
                return f'"{java_bin}" -Dquarkus.http.host=0.0.0.0 -Dquarkus.http.port={port} -jar "{jar_artifact}"'
            if fw == "micronaut":
                return f'"{java_bin}" -Dmicronaut.server.host=0.0.0.0 -Dmicronaut.server.port={port} -jar "{jar_artifact}"'
            if fw == "spring":
                return f'"{java_bin}" -jar "{jar_artifact}" --server.address=0.0.0.0 --server.port={port}'
            return f'"{java_bin}" -Dserver.address=0.0.0.0 -Dserver.port={port} -jar "{jar_artifact}"'
        if fw == "spring":
            mvnw_name = "mvnw.cmd" if os.name == "nt" else "mvnw"
            mvnw_path = os.path.join(work_dir, mvnw_name)
            gradlew_name = "gradlew.bat" if os.name == "nt" else "gradlew"
            gradlew_path = os.path.join(work_dir, gradlew_name)
            if os.path.isfile(mvnw_path):
                return f'"{mvnw_path}" spring-boot:run -Dspring-boot.run.arguments="--server.address=0.0.0.0 --server.port={port}"'
            mvn_bin = PackageManagerService.find_binary(["mvn", "mvn.cmd"])
            if mvn_bin and os.path.isfile(os.path.join(work_dir, "pom.xml")):
                return f'"{mvn_bin}" spring-boot:run -Dspring-boot.run.arguments="--server.address=0.0.0.0 --server.port={port}"'
            if os.path.isfile(gradlew_path):
                return f'"{gradlew_path}" bootRun --args="--server.address=0.0.0.0 --server.port={port}"'
            gradle_bin = PackageManagerService.find_binary(["gradle", "gradle.bat"])
            if gradle_bin and (os.path.isfile(os.path.join(work_dir, "build.gradle")) or os.path.isfile(os.path.join(work_dir, "build.gradle.kts"))):
                return f'"{gradle_bin}" bootRun --args="--server.address=0.0.0.0 --server.port={port}"'

    # 14. Static site / SPA fallback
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


_MISSING_NODE_PKG_RE = re.compile(
    r"Cannot find (?:module|package)\s+['\"]([^'\"]+)['\"]",
    re.IGNORECASE,
)
_SAFE_NPM_PKG_RE = re.compile(r"^(?:@[a-z0-9._-]+/)?[a-z0-9._-]+$", re.IGNORECASE)
_CORRUPT_NPM_SIGNALS = (
    "cannot find module",
    "cannot find package",
    "nuxt_b1018",
    "err_module_not_found",
    "module_not_found",
    "enotempty",
    "tar_entry_error",
    "ebadplatform",
    "rolldown",
    "resolve-from",
    "optionaldependencies",
    "native binding",
)


def _extract_missing_node_packages(lines: List[str]) -> List[str]:
    """Extract safe bare npm package names from Node module-not-found log lines."""
    found: List[str] = []
    for line in lines:
        for m in _MISSING_NODE_PKG_RE.finditer(line):
            raw = m.group(1).strip()
            if not raw or raw.startswith((".", "/", "\\", "node:", "file:")):
                continue
            # Convert subpath imports like 'pkg/sub' or '@scope/pkg/sub' to package root
            parts = raw.split("/")
            pkg = f"{parts[0]}/{parts[1]}" if raw.startswith("@") and len(parts) >= 2 else parts[0]
            if _SAFE_NPM_PKG_RE.match(pkg) and pkg not in found:
                found.append(pkg)
    return found


def _build_node_install_env(env_map: Dict[str, str]) -> Dict[str, str]:
    """Build env for Node package installation so devDependencies always install cleanly."""
    install_env = {
        k: v
        for k, v in env_map.items()
        if k not in ("NODE_ENV", "NPM_CONFIG_PRODUCTION", "npm_config_production")
    }
    install_env["NODE_ENV"] = "development"
    install_env["NPM_CONFIG_PRODUCTION"] = "false"
    install_env["npm_config_include"] = "dev"
    try:
        import psutil  # local optional import

        if psutil.virtual_memory().total <= 2 * 1024 * 1024 * 1024:
            install_env.setdefault("NPM_CONFIG_MAXSOCKETS", "6")
    except Exception:
        pass
    return install_env


def _build_node_build_env(env_map: Dict[str, str]) -> Dict[str, str]:
    """Build env for Node framework builds (do not force NODE_ENV=development)."""
    build_env = {k: v for k, v in env_map.items() if k != "NODE_ENV"}
    if env_map.get("NODE_ENV") and env_map["NODE_ENV"].lower() != "development":
        build_env["NODE_ENV"] = env_map["NODE_ENV"]
    return build_env


def _clean_corrupted_node_install(work_dir: str, log_lines: List[str], remove_lockfile: bool = True) -> None:
    """Remove partial/corrupted node_modules (and optional cross-OS package-lock.json) before clean retry."""
    nm_dir = os.path.join(work_dir, "node_modules")
    if os.path.isdir(nm_dir):
        log_lines.append("[npm install] Cleaning partial/corrupted node_modules directory...")
        shutil.rmtree(nm_dir, ignore_errors=True)
    if remove_lockfile:
        lock_file = os.path.join(work_dir, "package-lock.json")
        if os.path.isfile(lock_file):
            log_lines.append("[npm install] Removing stale/cross-OS package-lock.json so npm resolves native Linux/host dependencies cleanly...")
            try:
                os.remove(lock_file)
            except OSError:
                pass


async def _install_node_dependencies(
    pm_name: str,
    pm_bin: str,
    work_dir: str,
    env_map: Dict[str, str],
    scripts: Dict[str, Any],
    log_lines: List[str],
    label: Optional[str] = None,
    timeout: float = 360.0,
) -> bool:
    """Install Node.js dependencies with automatic recovery for cross-OS lockfiles, missing transitive deps, and postinstall errors."""
    install_env = _build_node_install_env(env_map)
    step_label = label or f"{pm_name} install"

    # If repo has pnpm-lock.yaml (and no package-lock.json) but pnpm wasn't found, try corepack pnpm when available
    if (
        pm_name == "npm"
        and os.path.isfile(os.path.join(work_dir, "pnpm-lock.yaml"))
        and not os.path.isfile(os.path.join(work_dir, "package-lock.json"))
    ):
        corepack_bin = PackageManagerService.find_binary(["corepack", "corepack.cmd"])
        if corepack_bin:
            log_lines.append("[node] Detected pnpm-lock.yaml without global pnpm; installing with corepack pnpm...")
            ok_cp = await _run_shell_step(
                f'"{corepack_bin}" pnpm install --no-frozen-lockfile',
                work_dir,
                install_env,
                log_lines,
                "corepack pnpm install",
                timeout=timeout,
            )
            if ok_cp:
                return True
            log_lines.append("[node] corepack pnpm failed; falling back to clean npm install...")

    start_idx = len(log_lines)
    inst_cmd = node_install_command(pm_name, pm_bin)
    ok_inst = await _run_shell_step(inst_cmd, work_dir, install_env, log_lines, step_label, timeout=timeout)
    if ok_inst or pm_name != "npm":
        return ok_inst

    attempt1_logs = log_lines[start_idx:]
    joined_1 = "\n".join(attempt1_logs).lower()
    needs_clean_retry = any(sig in joined_1 for sig in _CORRUPT_NPM_SIGNALS)

    # Stage 2: Clean corrupted node_modules / cross-OS lockfile and retry with --legacy-peer-deps
    if needs_clean_retry:
        log_lines.append("[npm install] Detected missing module / lockfile mismatch; performing clean reinstall with --legacy-peer-deps...")
        _clean_corrupted_node_install(work_dir, log_lines, remove_lockfile=True)
    else:
        log_lines.append("[npm install] Retrying with --legacy-peer-deps for peer dependency compatibility...")

    start_idx_2 = len(log_lines)
    ok_inst = await _run_shell_step(
        f'"{pm_bin}" install --include=dev --legacy-peer-deps --no-audit --no-fund',
        work_dir,
        install_env,
        log_lines,
        "npm install (clean legacy)" if needs_clean_retry else "npm install (legacy)",
        timeout=timeout,
    )
    if ok_inst:
        return True

    # Stage 3: If postinstall (e.g. `nuxt prepare`) still fails on a missing transitive module,
    # complete the tree with --ignore-scripts, install missing packages explicitly, then run postinstall.
    attempt2_logs = log_lines[start_idx_2:]
    missing_pkgs = _extract_missing_node_packages(attempt2_logs) or _extract_missing_node_packages(attempt1_logs)
    joined_2 = "\n".join(attempt2_logs).lower()
    if missing_pkgs or "postinstall" in joined_2 or "nuxt prepare" in joined_2:
        log_lines.append(
            "[npm install] Retrying clean install with --ignore-scripts"
            + (f" and explicitly restoring missing packages ({', '.join(missing_pkgs)})" if missing_pkgs else "")
            + "..."
        )
        _clean_corrupted_node_install(work_dir, log_lines, remove_lockfile=True)
        ok_base = await _run_shell_step(
            f'"{pm_bin}" install --include=dev --legacy-peer-deps --ignore-scripts --no-audit --no-fund',
            work_dir,
            install_env,
            log_lines,
            "npm install (ignore-scripts)",
            timeout=timeout,
        )
        if not ok_base:
            return False

        if missing_pkgs:
            pkg_args = " ".join(missing_pkgs)
            await _run_shell_step(
                f'"{pm_bin}" install --no-save --legacy-peer-deps --ignore-scripts --no-audit --no-fund {pkg_args}',
                work_dir,
                install_env,
                log_lines,
                "npm install (missing deps)",
                timeout=180.0,
            )

        if "postinstall" in scripts:
            return await _run_shell_step(
                node_run_command(pm_name, pm_bin, "postinstall"),
                work_dir,
                install_env,
                log_lines,
                "npm postinstall",
                timeout=240.0,
            )
        return True

    return False


_NITRO_MISSING_PATH_RE = re.compile(
    r"Cannot find (?:module|package)\s+['\"]([^'\"]*\.output[/\\]server[/\\]node_modules[/\\][^'\"]+)['\"]",
    re.IGNORECASE,
)


def _copy_missing_package_files(src_pkg_dir: str, dst_pkg_dir: str) -> int:
    """Copy only files missing in dst_pkg_dir from src_pkg_dir (preserving Nitro-patched entrypoints)."""
    copied = 0
    if not os.path.isdir(src_pkg_dir) or not os.path.isdir(dst_pkg_dir):
        return 0
    for root, dirs, files in os.walk(src_pkg_dir):
        dirs[:] = [d for d in dirs if d not in ("node_modules", ".git")]
        rel_root = os.path.relpath(root, src_pkg_dir)
        target_root = dst_pkg_dir if rel_root == "." else os.path.join(dst_pkg_dir, rel_root)
        for fname in files:
            src_f = os.path.join(root, fname)
            dst_f = os.path.join(target_root, fname)
            if not os.path.exists(dst_f):
                try:
                    os.makedirs(target_root, exist_ok=True)
                    shutil.copy2(src_f, dst_f)
                    copied += 1
                except Exception:
                    pass
    return copied


def _repair_nitro_server_output(
    work_dir: str,
    log_lines: Optional[List[str]] = None,
    error_output: str = "",
) -> int:
    """
    Auto-heal Nitro/Nuxt `.output/server/node_modules` incomplete @vercel/nft file traces
    (e.g. Vue 3.5+ `vue/timing.js` imported from `.output/server/node_modules/vue/index.mjs`).
    Copies only missing files from the project's root `node_modules` without overwriting Nitro bundles.
    """
    out_nm = os.path.join(work_dir, ".output", "server", "node_modules")
    root_nm = os.path.join(work_dir, "node_modules")
    if not os.path.isdir(out_nm) or not os.path.isdir(root_nm):
        return 0

    pkgs_to_heal: List[str] = []
    if error_output:
        for m in _NITRO_MISSING_PATH_RE.finditer(error_output):
            raw_path = m.group(1).replace("\\", "/")
            marker = ".output/server/node_modules/"
            idx = raw_path.lower().find(marker)
            if idx == -1:
                continue
            rel = raw_path[idx + len(marker) :].lstrip("/")
            parts = [p for p in rel.split("/") if p]
            if not parts:
                continue
            pkg = f"{parts[0]}/{parts[1]}" if parts[0].startswith("@") and len(parts) >= 2 else parts[0]
            if pkg not in pkgs_to_heal:
                pkgs_to_heal.append(pkg)
    else:
        # Proactive check for well-known Nitro/NFT partial-trace packages (Vue 3.5+ timing.js, etc.)
        for candidate in ("vue", "@vue/runtime-core", "@vue/runtime-dom", "@vue/server-renderer", "@vue/shared"):
            if os.path.isdir(os.path.join(out_nm, candidate)) and os.path.isdir(os.path.join(root_nm, candidate)):
                pkgs_to_heal.append(candidate)

    total_copied = 0
    healed_pkgs: List[str] = []
    for pkg in pkgs_to_heal:
        src_pkg = os.path.join(root_nm, *pkg.split("/"))
        dst_pkg = os.path.join(out_nm, *pkg.split("/"))
        if os.path.isdir(src_pkg) and os.path.isdir(dst_pkg):
            n = _copy_missing_package_files(src_pkg, dst_pkg)
            if n > 0:
                total_copied += n
                healed_pkgs.append(f"{pkg} (+{n} files)")

    if total_copied > 0 and log_lines is not None:
        log_lines.append(
            f"[nitro-fix] Restored missing traced files in .output/server/node_modules from node_modules: {', '.join(healed_pkgs)}"
        )
    return total_copied


def _spawn_shell_or_cmd(
    cmd: Any,
    cwd: str,
    env: Dict[str, str],
    out_fp: Any,
) -> subprocess.Popen:
    """Spawn a managed background app process safely across Windows, macOS, and Linux."""
    popen_kwargs = _detached_popen_kwargs()
    if os.name == "nt":
        # Avoid combining DETACHED_PROCESS + CREATE_NO_WINDOW with redirected handles on cmd.exe
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        popen_kwargs["creationflags"] = flags
        # Unwrap legacy ["cmd", "/c", "..."] so list2cmdline never escapes inner quotes
        if (
            isinstance(cmd, list)
            and len(cmd) == 3
            and str(cmd[0]).lower() in ("cmd", "cmd.exe")
            and str(cmd[1]).lower() == "/c"
        ):
            cmd = str(cmd[2])
        if isinstance(cmd, str):
            return subprocess.Popen(
                cmd,
                shell=True,
                cwd=cwd,
                env=env,
                stdout=out_fp,
                stderr=out_fp,
                **popen_kwargs,
            )
    elif isinstance(cmd, str):
        cmd = ["/bin/sh", "-c", cmd]
    return subprocess.Popen(
        cmd,
        cwd=cwd,
        env=env,
        stdout=out_fp,
        stderr=out_fp,
        **popen_kwargs,
    )


async def _run_shell_step_threaded(
    cmd: str,
    cwd: str,
    proc_env: Dict[str, str],
    log_lines: List[str],
    label: str,
    timeout: float = 180.0,
) -> bool:
    """Thread-backed shell runner that streams stdout/stderr live and works on Windows SelectorEventLoop."""
    import threading

    ansi_re = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
    popen_kwargs: Dict[str, Any] = {
        "cwd": cwd,
        "env": proc_env,
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.STDOUT,
    }
    if os.name == "nt":
        popen_kwargs["shell"] = True
        popen_kwargs["creationflags"] = (
            getattr(subprocess, "CREATE_NO_WINDOW", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        )
        target: Any = cmd
    else:
        target = ["/bin/sh", "-c", cmd]

    try:
        proc = subprocess.Popen(target, **popen_kwargs)
    except FileNotFoundError as exc:
        log_lines.append(f"[{label}] FAILED: command not found ({exc})")
        return False
    except Exception as exc:
        log_lines.append(f"[{label}] FAILED: {type(exc).__name__}: {exc}")
        return False

    state: Dict[str, Any] = {"rc": None, "error": None}

    def _reader() -> None:
        try:
            assert proc.stdout is not None
            fd = proc.stdout.fileno()
            pending = b""
            while True:
                chunk = os.read(fd, 4096)
                if not chunk:
                    break
                pending += chunk
                parts = re.split(rb"\r\n|\n|\r", pending)
                pending = parts.pop() if parts else b""
                for raw in parts:
                    txt = ansi_re.sub("", raw.decode("utf-8", errors="replace")).rstrip()
                    if txt:
                        log_lines.append(txt)
            if pending.strip():
                log_lines.append(ansi_re.sub("", pending.decode("utf-8", errors="replace")).rstrip())
            state["rc"] = proc.wait()
        except Exception as exc:
            state["error"] = f"{type(exc).__name__}: {exc}"

    worker = threading.Thread(target=_reader, daemon=True)
    worker.start()

    deadline = time.monotonic() + timeout
    while worker.is_alive():
        if time.monotonic() >= deadline:
            try:
                if os.name == "nt":
                    subprocess.call(
                        ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                else:
                    proc.kill()
            except Exception:
                pass
            log_lines.append(f"[{label}] FAILED: timed out after {int(timeout)}s")
            return False
        await asyncio.sleep(0.05)

    if state["error"]:
        log_lines.append(f"[{label}] FAILED: {state['error']}")
        return False

    rc = state["rc"] if state["rc"] is not None else proc.poll()
    if rc != 0:
        log_lines.append(f"[{label}] FAILED (exit code {rc})")
        return False
    log_lines.append(f"[{label}] ✓ completed")
    return True


async def _run_shell_step(cmd: str, cwd: str, env_vars: Dict[str, str], log_lines: List[str], label: str, timeout: float = 180.0) -> bool:
    """Run a build step and stream stdout/stderr line-by-line into the live build log."""
    if not cmd or not cmd.strip():
        return True
    log_lines.append(f"[{label}] $ {cmd}")
    proc_env = _build_runtime_env(env_vars, work_dir=cwd)
    proc_env.setdefault("CI", "true")
    proc_env.setdefault("FORCE_COLOR", "0")
    proc_env.setdefault("PYTHONUNBUFFERED", "1")

    # On Windows, use shell=True in a worker thread to avoid both SelectorEventLoop
    # NotImplementedError (uvicorn --reload) and cmd /c double-quote escaping issues.
    if os.name == "nt":
        return await _run_shell_step_threaded(cmd, cwd, proc_env, log_lines, label, timeout=timeout)

    shell_cmd = ["/bin/sh", "-c", cmd]
    try:
        proc = await asyncio.create_subprocess_exec(
            *shell_cmd,
            cwd=cwd,
            env=proc_env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
    except NotImplementedError:
        return await _run_shell_step_threaded(cmd, cwd, proc_env, log_lines, label, timeout=timeout)
    except FileNotFoundError as exc:
        log_lines.append(f"[{label}] FAILED: command not found ({exc})")
        return False
    except Exception as exc:
        log_lines.append(f"[{label}] FAILED: {type(exc).__name__}: {exc}")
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


def _get_app_dir(row: DeployedApp) -> str:
    """Resolve an app's real directory (honoring custom block storage / external HDD path when configured)."""
    extra = _parse_settings_json(row)
    custom_dir = str(extra.get("app_dir") or "").strip()
    if custom_dir:
        return custom_dir
    from app.services.storage_service import StorageService
    return os.path.join(StorageService.get_projects_root(), row.name)


def _resolve_new_app_dir(clean_name: str, storage_path: Optional[str] = None) -> str:
    from app.services.storage_service import StorageService
    if storage_path and storage_path.strip():
        base = StorageService.ensure_directory_writable(storage_path.strip(), create=True)
        return os.path.join(base, clean_name)
    return os.path.join(StorageService.get_projects_root(), clean_name)


def _set_app_dir_metadata(row: DeployedApp, app_dir: str, storage_path: Optional[str] = None) -> None:
    extra = _parse_settings_json(row)
    extra["app_dir"] = app_dir.replace("\\", "/")
    if storage_path and storage_path.strip():
        extra["storage_path"] = storage_path.strip().replace("\\", "/")
    row.settings_json = json.dumps(extra)


async def _serialize_app(
    row: DeployedApp,
    is_docker_up: bool,
    website_row: Optional[Website] = None,
) -> Dict[str, Any]:
    mode = "docker" if (row.compose_content or (row.container_id or "").startswith("docker") or (row.container_id or "").startswith("crosspanel_")) else "native"
    if row.source_url == "native":
        mode = "native"
    elif row.source_url == "docker":
        mode = "docker"

    spec = _resolve_spec(row.template_name)
    app_type = str(spec.get("app_type") or "web_app")
    if (row.deploy_method or "") in ("Git push", "Zip upload", "Custom Compose"):
        app_type = "web_app"

    running = row.status == "running"
    app_dir = _get_app_dir(row)
    has_instance_manifest = os.path.isfile(os.path.join(app_dir, ".crosspanel_manifest.json"))
    if row.status != "failed":
        if mode == "native":
            if has_instance_manifest:
                running = _read_pid(app_dir) is not None
            elif spec["native_kind"] == "os_package":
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

    active_task_id = _active_task_for(row.id)
    if active_task_id or row.status == "building":
        status_out = "building"
    elif row.status == "failed":
        status_out = "failed"
    else:
        status_out = "running" if running else "stopped"
    runtime = row.runtime or _infer_runtime(row.template_name, mode)
    extra_settings = _parse_settings_json(row)
    domain = (
        (website_row.domain if website_row and website_row.domain else "")
        or (row.domain or "").strip()
        or (f"{row.name}.localhost" if row.name else f"localhost:{row.port or 3000}")
    )
    launch_path = str(extra_settings.get("launchPath") or "").strip()
    fw_detected: Dict[str, Any] = {}
    if os.path.isdir(app_dir):
        try:
            wd = _safe_work_dir(app_dir, row.root_directory or "./")
            fw_detected = detect_project_framework(wd)
            if not launch_path:
                fw_hint = (
                    fw_detected.get("framework")
                    or (
                        "dotnet"
                        if _is_dotnet_runtime(runtime)
                        else ("spring" if _is_java_runtime(runtime) else ("fastapi" if runtime == "Python" else ""))
                    )
                )
                launch_path = detect_launch_path(wd, str(fw_hint))
        except Exception:
            fw_detected = {}
            if not launch_path:
                launch_path = ""

    framework_slug = str(fw_detected.get("framework") or "")
    framework_name = str(fw_detected.get("display_name") or "")
    if framework_slug == "static" and (row.template_name or "").lower() not in ("", "git-repo", "zip-upload"):
        tpl_spec = _resolve_spec(row.template_name)
        framework_name = tpl_spec.get("name") or framework_name
        framework_slug = tpl_spec.get("slug") or framework_slug
    framework_icon = resolve_framework_icon(fw_detected, template_name=row.template_name or "", runtime=runtime)

    return {
        "id": row.id,
        "name": row.name,
        "template_name": row.template_name,
        "app_type": app_type,
        "status": status_out,
        "active_task_id": active_task_id,
        "port": row.port or 3000,
        "mode": mode,
        "container_id": row.container_id,
        "env_vars": row.env_vars,
        "source_url": row.source_url,
        "branch": row.git_branch or "main",
        "domain": domain,
        "launch_path": launch_path,
        "runtime": runtime,
        "runtime_version": row.runtime_version or ("latest" if mode == "docker" else "latest"),
        "framework": framework_slug,
        "framework_name": framework_name,
        "framework_icon": framework_icon,
        "version": row.runtime_version or "latest",
        "deploy_method": row.deploy_method or "Git push",
        "builds_count": int(row.builds_count or 1),
        "last_commit": row.last_commit or "",
        "webhook_token": row.webhook_token or "",
        "webhook_url": f"/api/deploy/webhook/{row.webhook_token}" if row.webhook_token else "",
        "auto_deploy": bool(row.auto_deploy if row.auto_deploy is not None else True),
        "git_connection_id": row.git_connection_id,
        "website_id": website_row.id if website_row else None,
        "website_domain": website_row.domain if website_row else domain,
        "website_engine": (website_row.engine if website_row else str(extra_settings.get("engine") or "Nginx")),
        "website_ssl": bool(website_row.ssl) if website_row else bool(extra_settings.get("https", False)),
        "website_redirect": bool(website_row.redirect) if website_row else bool(extra_settings.get("redirectHttps", False)),
        "website_websocket": bool(website_row.websocket) if website_row else bool(extra_settings.get("websocket", True)),
        "website_project_type": website_row.project_type if website_row else "Proxy Project",
        "website_active": bool(website_row.active) if website_row else (status_out == "running"),
        "app_dir": app_dir.replace("\\", "/"),
        "storage_path": str(extra_settings.get("storage_path") or ""),
        "settings": _serialize_project_settings(row),
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


async def _resolve_git_connection(
    db: AsyncSession,
    git_connection_id: Optional[int],
    repo_url: Optional[str],
    owner_email: Optional[str] = None,
) -> Optional[GitConnection]:
    clean_owner = (owner_email or "").strip().lower() if owner_email is not None else None
    if git_connection_id:
        conn = await db.get(GitConnection, git_connection_id)
        if conn:
            if clean_owner is not None and (conn.owner_email or "").strip().lower() != clean_owner:
                raise HTTPException(status_code=403, detail="You do not have access to this Git connection.")
            return conn
    clean_url = (repo_url or "").strip().lower()
    if clean_url and "://" in clean_url:
        target_host = urlparse(clean_url).netloc.lower()
        q = select(GitConnection).where(GitConnection.status == "connected")
        if clean_owner is not None:
            q = q.where(GitConnection.owner_email == clean_owner)
        conns = (await db.execute(q)).scalars().all()
        for c in conns:
            c_host = urlparse(c.base_url or "").netloc.lower()
            if (c.provider == "github" and target_host == "github.com") or (c.provider == "gitlab" and (target_host in c_host or target_host == "gitlab.com")):
                return c
    return None


def _is_sub_account_user(user: Optional[User]) -> bool:
    return bool(user is not None and (getattr(user, "role", "") or "").lower() == "subaccount")


def _parse_sub_resources(sub: Optional[SubAccount]) -> List[str]:
    if not sub:
        return []
    try:
        items = json.loads(sub.resources or "[]")
        return [str(x) for x in items if str(x).strip()] if isinstance(items, list) else []
    except Exception:
        return []


def _is_deployment_project_row(app: DeployedApp) -> bool:
    tpl = (app.template_name or "").lower()
    if tpl in ("git-repo", "zip-upload", "custom", "custom-compose"):
        return True
    if app.source_url and ("://" in app.source_url or app.source_url.startswith("zip:")):
        return True
    return False


async def _get_sub_account_profile(db: AsyncSession, user: User) -> SubAccount:
    acc = (
        await db.execute(select(SubAccount).where(SubAccount.email == user.email.lower()))
    ).scalar_one_or_none()
    if not acc:
        raise HTTPException(status_code=403, detail="Sub-account profile not found for this user.")
    if not acc.enabled:
        raise HTTPException(status_code=403, detail="This sub-account is currently suspended.")
    return acc


async def _get_sub_deployment_limit(db: AsyncSession, sub: SubAccount) -> int:
    if sub.deployments is not None:
        return max(0, int(sub.deployments))
    s_row = (
        await db.execute(select(SystemSetting).where(SystemSetting.key == "sub_account_default_deployments"))
    ).scalar_one_or_none()
    try:
        return max(0, int(s_row.value)) if s_row and s_row.value is not None else 2
    except (TypeError, ValueError):
        return 2


async def _count_sub_deployments(db: AsyncSession, sub: SubAccount) -> int:
    allowed = set(_parse_sub_resources(sub))
    if not allowed:
        return 0
    apps = (await db.execute(select(DeployedApp))).scalars().all()
    return sum(1 for a in apps if _is_deployment_project_row(a) and a.name in allowed)


async def _ensure_deploy_app_access(db: AsyncSession, user: Optional[User], app_row: DeployedApp) -> None:
    if not _is_sub_account_user(user):
        return
    assert user is not None
    sub = await _get_sub_account_profile(db, user)
    allowed = set(_parse_sub_resources(sub))
    dom = (app_row.domain or "").strip().lower()
    allowed_lower = {r.lower() for r in allowed}
    if app_row.name not in allowed and (not dom or dom not in allowed_lower):
        raise HTTPException(status_code=403, detail="You do not have access to this deployment project.")


def _ensure_git_conn_access(user: Optional[User], conn: GitConnection) -> None:
    if not _is_sub_account_user(user):
        return
    assert user is not None
    if (conn.owner_email or "").strip().lower() != user.email.lower():
        raise HTTPException(status_code=403, detail="You do not have access to this Git connection.")


async def _check_sub_deployment_quota(db: AsyncSession, user: Optional[User], clean_name: str, domain: Optional[str] = "") -> Optional[SubAccount]:
    if not _is_sub_account_user(user):
        return None
    assert user is not None
    sub = await _get_sub_account_profile(db, user)
    allowed = set(_parse_sub_resources(sub))
    existing = (await db.execute(select(DeployedApp).where(DeployedApp.name == clean_name))).scalar_one_or_none()
    if existing:
        if existing.name not in allowed:
            raise HTTPException(
                status_code=403,
                detail=f"Project name '{clean_name}' is already owned by another account. Choose a different name.",
            )
        await check_domain(db, sub, domain)
        return sub
    limit = await _get_sub_deployment_limit(db, sub)
    used = await _count_sub_deployments(db, sub)
    if used >= limit:
        raise HTTPException(
            status_code=403,
            detail=f"Deployment quota limit reached ({used} / {limit}). Contact your administrator to increase your deployment limit.",
        )
    await check_project_name(db, sub, clean_name)
    await check_domain(db, sub, domain)
    return sub


async def _register_sub_deployment(db: AsyncSession, sub: Optional[SubAccount], app_row: DeployedApp) -> None:
    if sub is None:
        return
    resources = _parse_sub_resources(sub)
    changed = False
    if app_row.name and app_row.name not in resources:
        resources.append(app_row.name)
        changed = True
    dom = (app_row.domain or "").strip()
    if dom and dom not in resources:
        resources.append(dom)
        changed = True
    if changed:
        sub.resources = json.dumps(resources)
        await db.commit()


async def _unregister_sub_deployment(db: AsyncSession, user: Optional[User], deleted_name: str, deleted_domain: str) -> None:
    if not _is_sub_account_user(user):
        return
    assert user is not None
    sub = (
        await db.execute(select(SubAccount).where(SubAccount.email == user.email.lower()))
    ).scalar_one_or_none()
    if not sub:
        return
    resources = _parse_sub_resources(sub)
    next_res = [r for r in resources if r != deleted_name and (not deleted_domain or r.lower() != deleted_domain.lower())]
    if len(next_res) != len(resources):
        sub.resources = json.dumps(next_res)
        await db.commit()


async def _sync_website_entry(
    db: AsyncSession,
    app_row: DeployedApp,
    app_dir: str,
    previous_name: Optional[str] = None,
) -> Optional[Website]:
    domain = (app_row.domain or "").strip().lower()
    if not domain:
        return None
    proj_settings = _serialize_project_settings(app_row)
    extra_meta = _parse_settings_json(app_row)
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
    target = f"http://127.0.0.1:{app_row.port or 3000}"
    engine_val = str(extra_meta.get("engine") or "").strip()
    ws_val = extra_meta.get("websocket")
    is_docker_mode = (
        (app_row.source_url or "").lower() == "docker"
        or bool(app_row.compose_content)
        or (app_row.container_id or "").startswith("crosspanel_")
    )
    lookup_names = [n for n in (app_row.name, previous_name) if n]
    existing_by_app = (
        (await db.execute(select(Website).where(Website.source_app.in_(lookup_names)))).scalars().first()
        if lookup_names
        else None
    )
    existing_by_dom = (await db.execute(select(Website).where(Website.domain == domain))).scalars().first()
    site = existing_by_app or existing_by_dom
    if site:
        if site.domain != domain:
            conflict = (await db.execute(select(Website).where(Website.domain == domain, Website.id != site.id))).scalars().first()
            if not conflict:
                site.domain = domain
                site.host = domain
        site.root = doc_root
        site.port = str(app_row.port or 3000)
        site.runtime = app_row.runtime or site.runtime
        site.target = target
        site.mode = "Docker" if is_docker_mode else "Native"
        if engine_val:
            site.engine = engine_val
        if ws_val is not None:
            site.websocket = bool(ws_val)
        site.active = app_row.status == "running"
        site.ssl = bool(proj_settings.get("https", site.ssl))
        site.redirect = bool(site.ssl and proj_settings.get("redirectHttps", site.redirect))
        site.env_enabled = env_enabled
        site.env_vars = env_text
        site.source_app = app_row.name
    else:
        ssl_on = bool(proj_settings.get("https", False))
        site = Website(
            domain=domain,
            project_type="Proxy Project" if is_proxy else "Website",
            root=doc_root,
            runtime=app_row.runtime or "Node.js",
            engine=engine_val or "Nginx",
            mode="Docker" if is_docker_mode else "Native",
            port=str(app_row.port or 3000),
            target=target,
            host=domain,
            websocket=True if ws_val is None else bool(ws_val),
            ssl=ssl_on,
            redirect=bool(ssl_on and proj_settings.get("redirectHttps", False)),
            active=(app_row.status == "running"),
            env_enabled=env_enabled,
            env_vars=env_text,
            source_app=app_row.name,
        )
        db.add(site)
    return site


async def _execute_deployment_build(
    db: AsyncSession,
    app_row: DeployedApp,
    app_dir: str,
    trigger_method: str,
    task_id: str,
) -> Dict[str, Any]:
    """Run build & startup pipeline (native or docker) and save a real DeploymentRecord."""
    t0 = time.monotonic()
    if app_row.id:
        _ACTIVE_DEPLOY_TASKS[int(app_row.id)] = task_id
    log_lines: List[str] = _LiveLog(
        task_id,
        [f"Starting {trigger_method} deployment for '{app_row.name}' ({app_row.runtime})..."],
    )
    work_dir = _safe_work_dir(app_dir, app_row.root_directory or "./")
    os.makedirs(work_dir, exist_ok=True)
    port = int(app_row.port or 3000)

    csproj_path = _find_dotnet_csproj(work_dir)
    entry_dll = _find_dotnet_entry_dll(work_dir, app_row.output_directory or "./")
    is_dotnet = _is_dotnet_runtime(app_row.runtime or "") or bool(csproj_path) or bool(entry_dll)
    has_pubspec = _is_flutter_project(work_dir)
    prebuilt_flutter_dir = _is_prebuilt_flutter_web(work_dir, app_row.output_directory or "./")
    is_flutter = _is_flutter_runtime(app_row.runtime or "") or has_pubspec or bool(prebuilt_flutter_dir)

    fw_info = detect_project_framework(work_dir)
    fw = fw_info.get("framework") or "static"
    pm_tag = f", pm: {fw_info['package_manager']}" if fw_info.get("package_manager") else ""
    log_lines.append(
        f"[detect] Framework: {fw_info.get('display_name', 'Auto')} "
        f"(runtime: {fw_info.get('runtime') or app_row.runtime}{pm_tag})"
    )

    if is_flutter and (not app_row.runtime or app_row.runtime == "Static site"):
        app_row.runtime = "Flutter Web"
    elif (fw == "dotnet" or is_dotnet) and app_row.runtime != "Docker":
        app_row.runtime = "C# (.NET)"
    elif app_row.runtime != "Docker" and fw_info.get("runtime") and fw_info.get("runtime") != "Static site":
        detected_rt = fw_info["runtime"]
        if (
            detected_rt in ("Java", "Kotlin", "Rust", "Ruby", "Dart", "Elixir", "Swift", "C++", "Go")
            or not app_row.runtime
            or app_row.runtime in ("Static site", "Node.js", "Python", "PHP")
        ):
            app_row.runtime = detected_rt

    if is_flutter and (not app_row.output_directory or app_row.output_directory in ("./", ".")) and has_pubspec:
        app_row.output_directory = "build/web"
    elif fw_info.get("output_directory") and (not app_row.output_directory or app_row.output_directory in ("./", ".")):
        if fw in ("react", "vue", "svelte", "astro", "angular", "laravel"):
            app_row.output_directory = fw_info["output_directory"]

    # Load .env.example defaults first (user-configured CrossPanel env vars always take priority)
    env_map: Dict[str, str] = {}
    env_example_path = os.path.join(work_dir, ".env.example")
    if os.path.isfile(env_example_path):
        try:
            example_vars = parse_env_text(open(env_example_path, "r", encoding="utf-8", errors="replace").read())
            env_map.update(example_vars)
            if example_vars:
                log_lines.append(f"[env] Loaded {len(example_vars)} default variable(s) from .env.example")
        except Exception:
            pass
    env_map.update(_parse_env_dict(app_row))
    env_map["PORT"] = str(port)
    env_map.setdefault("HOST", "0.0.0.0")
    env_map.setdefault("HOSTNAME", "0.0.0.0")
    if fw == "nuxt":
        env_map.setdefault("NITRO_HOST", "0.0.0.0")
        env_map.setdefault("NITRO_PORT", str(port))
        env_map.setdefault("NUXT_TELEMETRY_DISABLED", "1")
    elif fw == "nextjs":
        env_map.setdefault("NEXT_TELEMETRY_DISABLED", "1")
    elif fw == "angular":
        env_map.setdefault("NG_CLI_ANALYTICS", "false")
    elif fw == "django":
        env_map.setdefault("DJANGO_ALLOWED_HOSTS", "*")
        env_map.setdefault("PYTHONUNBUFFERED", "1")
    elif fw in ("fastapi", "flask", "python"):
        env_map.setdefault("PYTHONUNBUFFERED", "1")
        if fw_info.get("sub_framework") == "gradio":
            env_map["GRADIO_SERVER_NAME"] = "0.0.0.0"
            env_map["GRADIO_SERVER_PORT"] = str(port)
    elif fw == "rust":
        env_map["ROCKET_ADDRESS"] = "0.0.0.0"
        env_map["ROCKET_PORT"] = str(port)
    elif fw == "ruby":
        env_map.setdefault("RAILS_ENV", "production")
    elif fw == "elixir":
        env_map.setdefault("MIX_ENV", "prod")
        env_map["PHX_SERVER"] = "true"
    elif fw == "laravel":
        env_map.setdefault("COMPOSER_ALLOW_SUPERUSER", "1")
        env_map.setdefault("APP_URL", f"http://localhost:{port}")
    if is_dotnet or fw == "dotnet":
        env_map["ASPNETCORE_URLS"] = f"http://0.0.0.0:{port}"
        env_map["DOTNET_URLS"] = f"http://0.0.0.0:{port}"
        env_map.setdefault("ASPNETCORE_ENVIRONMENT", "Production")
    if (
        fw in ("spring", "java", "quarkus", "micronaut", "ktor", "http4k", "kobweb", "vaadin", "helidon", "javalin", "vertx", "dropwizard", "jakarta", "grails", "play", "jhipster", "kotlin")
        or fw_info.get("runtime") in ("Java", "Kotlin")
        or _is_java_runtime(app_row.runtime or "")
    ):
        env_map["SERVER_PORT"] = str(port)
        env_map["SERVER_ADDRESS"] = "0.0.0.0"
        if app_row.runtime_version:
            env_map.setdefault("CROSSPANEL_JAVA_VERSION", str(app_row.runtime_version))
        elif fw_info.get("java_version"):
            env_map.setdefault("CROSSPANEL_JAVA_VERSION", str(fw_info["java_version"]))
        if fw == "quarkus":
            env_map["QUARKUS_HTTP_PORT"] = str(port)
            env_map["QUARKUS_HTTP_HOST"] = "0.0.0.0"
        elif fw == "micronaut":
            env_map["MICRONAUT_SERVER_PORT"] = str(port)
            env_map["MICRONAUT_SERVER_HOST"] = "0.0.0.0"

    detected_launch = detect_launch_path(work_dir, fw)
    if detected_launch:
        extra_s = _parse_settings_json(app_row)
        if extra_s.get("launchPath") != detected_launch:
            extra_s["launchPath"] = detected_launch
            app_row.settings_json = json.dumps(extra_s)
        log_lines.append(f"[detect] Launch URL path: {detected_launch}")

    if fw == "laravel":
        merge_laravel_env(work_dir, env_map, port)
    else:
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
            elif not os.path.isfile(compose_path) and not os.path.isfile(dockerfile_path):
                auto_df = generate_framework_dockerfile(fw_info, work_dir, port)
                if auto_df:
                    df_content, df_note = auto_df
                    with open(dockerfile_path, "w", encoding="utf-8") as df:
                        df.write(df_content)
                    log_lines.append(f"[docker] {df_note}")

            if os.path.isfile(compose_path):
                build_ok = await _run_shell_step(
                    "docker compose up -d --build",
                    work_dir,
                    env_map,
                    log_lines,
                    "docker compose",
                    timeout=300.0,
                )
            elif os.path.isfile(dockerfile_path):
                cname = f"crosspanel_{app_row.name}"
                img = f"crosspanel-app-{app_row.name.lower()}:latest"
                await DockerService.run_cmd(["docker", "rm", "-f", cname], timeout=15.0)
                build_ok = await _run_shell_step(
                    f'docker build --progress=plain -t "{img}" .',
                    work_dir,
                    env_map,
                    log_lines,
                    "docker build",
                    timeout=300.0,
                )
                if build_ok:
                    docker_env_args = ["-e", f"PORT={port}"]
                    for ek, ev in env_map.items():
                        docker_env_args.extend(["-e", f"{ek}={ev}"])
                    log_lines.append(f"[docker] Starting container {cname} on port {port}...")
                    r_res = await DockerService.run_cmd(["docker", "run", "-d", "--name", cname, "-p", f"{port}:{port}", *docker_env_args, img], cwd=work_dir, timeout=60.0)
                    build_ok = bool(r_res.get("success"))
                    if r_res.get("stderr"):
                        log_lines.append(r_res["stderr"])
                    app_row.container_id = cname
            else:
                log_lines.append("[docker] No Dockerfile or docker-compose.yml found; writing app manifest and checking compose...")
                if app_row.compose_content:
                    d_res = await DockerService.deploy_custom_compose(app_row.name, app_row.compose_content)
                    build_ok = bool(d_res.get("success"))
                    log_lines.append(d_res.get("message") or "")
        else:
            if (is_dotnet or fw == "dotnet") and csproj_path and not app_row.build_command and not app_row.start_command:
                dotnet_bin = PackageManagerService.find_binary(["dotnet", "dotnet.exe"], [r"C:\Program Files\dotnet\dotnet.exe"])
                if not dotnet_bin:
                    log_lines.append("[dotnet] FAILED: .NET SDK (dotnet) is not installed on this host. Install .NET 8/9/10 SDK or switch Deployment Target to Docker Container.")
                    build_ok = False
                else:
                    pub_dir = os.path.join(work_dir, ".crosspanel_dotnet_out")
                    if not app_row.install_command:
                        if not await _run_shell_step(f'"{dotnet_bin}" restore "{csproj_path}"', work_dir, env_map, log_lines, "dotnet restore", timeout=240.0):
                            build_ok = False
                    if build_ok:
                        if not await _run_shell_step(f'"{dotnet_bin}" publish "{csproj_path}" -c Release -o "{pub_dir}" --no-restore', work_dir, env_map, log_lines, "dotnet publish", timeout=300.0):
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

            # Auto-install & Auto-build for Next.js, Nuxt, Angular, AngularJS, React/Vite/Vue/Svelte/Astro, Node.js
            if build_ok and fw in ("nextjs", "nuxt", "angular", "angularjs", "react", "vue", "svelte", "astro", "node") and os.path.isfile(os.path.join(work_dir, "package.json")):
                pm_name, pm_bin = detect_node_package_manager(work_dir)
                scripts = fw_info.get("scripts") or {}
                if not pm_bin:
                    log_lines.append("[node] FAILED: Node.js / npm is not installed on this host. Install Node.js in Applications or use Docker mode.")
                    build_ok = False
                else:
                    if not app_row.install_command:
                        ok_inst = await _install_node_dependencies(
                            pm_name,
                            pm_bin,
                            work_dir,
                            env_map,
                            scripts,
                            log_lines,
                            timeout=360.0,
                        )
                        if not ok_inst:
                            build_ok = False

                    build_env = _build_node_build_env(env_map)
                    if build_ok and not app_row.build_command:
                        if "build" in scripts:
                            if not await _run_shell_step(
                                node_run_command(pm_name, pm_bin, "build"),
                                work_dir,
                                build_env,
                                log_lines,
                                f"{fw_info.get('display_name', 'node')} build",
                                timeout=420.0,
                            ):
                                build_ok = False
                        elif fw == "nextjs":
                            npx_bin = PackageManagerService.find_binary(["npx", "npx.cmd"]) or "npx"
                            if not await _run_shell_step(f'"{npx_bin}" next build', work_dir, build_env, log_lines, "next build", timeout=420.0):
                                build_ok = False
                        elif fw == "nuxt":
                            npx_bin = PackageManagerService.find_binary(["npx", "npx.cmd"]) or "npx"
                            if not await _run_shell_step(f'"{npx_bin}" nuxi build', work_dir, build_env, log_lines, "nuxt build", timeout=420.0):
                                build_ok = False
                        elif fw == "angular":
                            npx_bin = PackageManagerService.find_binary(["npx", "npx.cmd"]) or "npx"
                            if not await _run_shell_step(
                                f'"{npx_bin}" ng build --configuration production',
                                work_dir,
                                build_env,
                                log_lines,
                                "Angular build",
                                timeout=480.0,
                            ):
                                build_ok = False

            # Auto-install & Prep for FastAPI, Django, Flask, Python (isolated .venv)
            if build_ok and fw in ("fastapi", "django", "flask", "python"):
                venv_dir, venv_py, venv_pip, _ = get_venv_bins(work_dir)
                host_py = find_host_python()
                if not app_row.install_command:
                    if not os.path.isfile(venv_py):
                        log_lines.append(f"[python] Creating isolated virtual environment at {venv_dir}...")
                        if not await _run_shell_step(f'"{host_py}" -m venv "{venv_dir}"', work_dir, env_map, log_lines, "python venv", timeout=120.0):
                            build_ok = False
                    if build_ok and os.path.isfile(os.path.join(work_dir, "requirements.txt")):
                        if not await _run_shell_step(
                            f'"{venv_pip}" install --disable-pip-version-check -r requirements.txt',
                            work_dir,
                            env_map,
                            log_lines,
                            "pip install",
                            timeout=360.0,
                        ):
                            build_ok = False
                    elif build_ok and os.path.isfile(os.path.join(work_dir, "pyproject.toml")):
                        if not await _run_shell_step(
                            f'"{venv_pip}" install --disable-pip-version-check .',
                            work_dir,
                            env_map,
                            log_lines,
                            "pip install",
                            timeout=360.0,
                        ):
                            build_ok = False

                    if build_ok and fw == "fastapi" and os.path.isfile(venv_py):
                        chk = await PackageManagerService.run_exec([venv_py, "-c", "import uvicorn"], cwd=work_dir, timeout=10.0)
                        if not chk.get("success"):
                            log_lines.append("[fastapi] Installing uvicorn ASGI server into .venv...")
                            await _run_shell_step(f'"{venv_pip}" install --disable-pip-version-check uvicorn', work_dir, env_map, log_lines, "pip uvicorn", timeout=180.0)
                    elif build_ok and fw == "django" and os.path.isfile(venv_py):
                        chk = await PackageManagerService.run_exec([venv_py, "-c", "import django"], cwd=work_dir, timeout=10.0)
                        if not chk.get("success"):
                            log_lines.append("[django] Installing Django into .venv...")
                            await _run_shell_step(f'"{venv_pip}" install --disable-pip-version-check django', work_dir, env_map, log_lines, "pip django", timeout=180.0)
                    elif build_ok and fw == "flask" and os.path.isfile(venv_py):
                        chk = await PackageManagerService.run_exec([venv_py, "-c", "import flask"], cwd=work_dir, timeout=10.0)
                        if not chk.get("success"):
                            log_lines.append("[flask] Installing Flask into .venv...")
                            await _run_shell_step(f'"{venv_pip}" install --disable-pip-version-check flask', work_dir, env_map, log_lines, "pip flask", timeout=180.0)

                if build_ok and fw == "django" and os.path.isfile(os.path.join(work_dir, "manage.py")):
                    py_exec = venv_py if os.path.isfile(venv_py) else host_py
                    mig_ok = await _run_shell_step(f'"{py_exec}" manage.py migrate --noinput', work_dir, env_map, log_lines, "django migrate", timeout=120.0)
                    if not mig_ok:
                        log_lines.append("[django] Note: migrate skipped/failed (configure DB env vars in .env if using an external database).")
                    cs_ok = await _run_shell_step(f'"{py_exec}" manage.py collectstatic --noinput', work_dir, env_map, log_lines, "django collectstatic", timeout=120.0)
                    if not cs_ok:
                        log_lines.append("[django] Note: collectstatic skipped (STATIC_ROOT may not be configured).")

            # Auto-install & Prep for Laravel & PHP
            if build_ok and fw in ("laravel", "php"):
                php_bin = PackageManagerService.find_binary(["php", "php.exe"])
                composer_bin = PackageManagerService.find_binary(["composer", "composer.bat", "composer.phar"])
                if not php_bin:
                    log_lines.append("[php] FAILED: PHP CLI is not installed on this host. Install PHP in Applications or use Docker mode.")
                    build_ok = False
                elif fw == "laravel":
                    for rel_dir in (
                        os.path.join("storage", "framework", "sessions"),
                        os.path.join("storage", "framework", "views"),
                        os.path.join("storage", "framework", "cache"),
                        os.path.join("storage", "logs"),
                        os.path.join("bootstrap", "cache"),
                    ):
                        os.makedirs(os.path.join(work_dir, rel_dir), exist_ok=True)

                    if not app_row.install_command and os.path.isfile(os.path.join(work_dir, "composer.json")):
                        if not composer_bin:
                            log_lines.append("[laravel] FAILED: Composer is not installed on this host. Install Composer to deploy Laravel projects.")
                            build_ok = False
                        else:
                            if not await _run_shell_step(
                                f'"{composer_bin}" install --no-interaction --prefer-dist --optimize-autoloader',
                                work_dir,
                                env_map,
                                log_lines,
                                "composer install",
                                timeout=360.0,
                            ):
                                build_ok = False

                    if build_ok and os.path.isfile(os.path.join(work_dir, "artisan")):
                        # Generate APP_KEY if blank in .env
                        env_txt = ""
                        env_file_p = os.path.join(work_dir, ".env")
                        if os.path.isfile(env_file_p):
                            env_txt = open(env_file_p, "r", encoding="utf-8", errors="ignore").read()
                        if re.search(r"^APP_KEY=\s*$", env_txt, re.MULTILINE) or "APP_KEY=" not in env_txt:
                            await _run_shell_step(
                                f'"{php_bin}" artisan key:generate --force --no-interaction',
                                work_dir,
                                env_map,
                                log_lines,
                                "laravel key:generate",
                                timeout=60.0,
                            )
                        # Create SQLite database file if configured for sqlite
                        if "DB_CONNECTION=sqlite" in env_txt or "DB_CONNECTION=" not in env_txt:
                            db_dir = os.path.join(work_dir, "database")
                            os.makedirs(db_dir, exist_ok=True)
                            sqlite_file = os.path.join(db_dir, "database.sqlite")
                            if not os.path.isfile(sqlite_file):
                                open(sqlite_file, "a", encoding="utf-8").close()
                        mig_ok = await _run_shell_step(
                            f'"{php_bin}" artisan migrate --force --no-interaction',
                            work_dir,
                            env_map,
                            log_lines,
                            "laravel migrate",
                            timeout=90.0,
                        )
                        if not mig_ok:
                            log_lines.append("[laravel] Note: artisan migrate skipped/failed (configure DB credentials in .env if needed).")

                    # Build Vite/Mix frontend assets for Laravel when package.json has a build script
                    laravel_scripts = fw_info.get("scripts") or {}
                    if build_ok and not app_row.build_command and "build" in laravel_scripts:
                        pm_name, pm_bin = detect_node_package_manager(work_dir)
                        if pm_bin:
                            if await _install_node_dependencies(pm_name, pm_bin, work_dir, env_map, laravel_scripts, log_lines, label="laravel assets install", timeout=240.0):
                                build_env = _build_node_build_env(env_map)
                                await _run_shell_step(node_run_command(pm_name, pm_bin, "build"), work_dir, build_env, log_lines, "laravel assets build", timeout=240.0)
                elif not app_row.install_command and os.path.isfile(os.path.join(work_dir, "composer.json")) and composer_bin:
                    if not await _run_shell_step(
                        f'"{composer_bin}" install --no-interaction --prefer-dist',
                        work_dir,
                        env_map,
                        log_lines,
                        "composer install",
                        timeout=300.0,
                    ):
                        build_ok = False

            # Auto-build for Go (supports root main.go and ./cmd/<app>/main.go)
            if build_ok and fw == "go" and not app_row.build_command and os.path.isfile(os.path.join(work_dir, "go.mod")):
                go_bin = PackageManagerService.find_binary(["go", "go.exe"])
                if not go_bin:
                    log_lines.append("[go] FAILED: Go compiler (go) is not installed on this host.")
                    build_ok = False
                else:
                    out_bin = "app.exe" if os.name == "nt" else "app"
                    go_pkg = str(fw_info.get("entry_target") or find_go_entry_package(work_dir))
                    if not await _run_shell_step(f'"{go_bin}" build -o {out_bin} {go_pkg}', work_dir, env_map, log_lines, "go build", timeout=300.0):
                        build_ok = False

            # Auto-build for Rust (Cargo release binary or Trunk WASM SPA)
            if build_ok and fw == "rust" and not app_row.build_command and os.path.isfile(os.path.join(work_dir, "Cargo.toml")):
                cargo_bin = PackageManagerService.find_binary(["cargo", "cargo.exe"])
                if not cargo_bin:
                    log_lines.append("[rust] FAILED: Rust / Cargo is not installed on this host. Install Rust in Applications or use Docker mode.")
                    build_ok = False
                elif fw_info.get("is_static_spa"):
                    trunk_bin = PackageManagerService.find_binary(["trunk", "trunk.exe"])
                    if trunk_bin:
                        if not await _run_shell_step(f'"{trunk_bin}" build --release', work_dir, env_map, log_lines, "trunk build", timeout=600.0):
                            build_ok = False
                    else:
                        if not await _run_shell_step(f'"{cargo_bin}" build --release', work_dir, env_map, log_lines, "cargo build", timeout=600.0):
                            build_ok = False
                else:
                    if not await _run_shell_step(f'"{cargo_bin}" build --release', work_dir, env_map, log_lines, "cargo build", timeout=600.0):
                        build_ok = False

            # Auto-install & Prep for Ruby (Rails, Sinatra, Hanami, Grape, Roda, Bridgetown)
            if build_ok and fw == "ruby" and os.path.isfile(os.path.join(work_dir, "Gemfile")):
                bundle_bin = PackageManagerService.find_binary(["bundle", "bundle.bat"])
                if not bundle_bin:
                    log_lines.append("[ruby] FAILED: Ruby Bundler (bundle) is not installed on this host. Install Ruby in Applications or use Docker mode.")
                    build_ok = False
                else:
                    if not app_row.install_command:
                        if not await _run_shell_step(f'"{bundle_bin}" install', work_dir, env_map, log_lines, "bundle install", timeout=360.0):
                            build_ok = False
                    if build_ok and not app_row.build_command:
                        sub_rb = str(fw_info.get("sub_framework") or "")
                        if sub_rb == "bridgetown":
                            await _run_shell_step(f'"{bundle_bin}" exec bridgetown build', work_dir, env_map, log_lines, "bridgetown build", timeout=240.0)
                        elif sub_rb == "rails" and os.path.isfile(os.path.join(work_dir, "bin", "rails")):
                            await _run_shell_step(f'"{bundle_bin}" exec rails assets:precompile', work_dir, env_map, log_lines, "rails assets:precompile", timeout=240.0)

            # Auto-build for Dart (Dart Frog, Shelf, Serverpod, Conduit, Jaspr)
            if build_ok and fw == "dart" and os.path.isfile(os.path.join(work_dir, "pubspec.yaml")):
                dart_bin = PackageManagerService.find_binary(["dart", "dart.exe"])
                if not dart_bin:
                    log_lines.append("[dart] FAILED: Dart SDK (dart) is not installed on this host. Install Dart SDK in Applications or use Docker mode.")
                    build_ok = False
                else:
                    if not app_row.install_command:
                        if not await _run_shell_step(f'"{dart_bin}" pub get', work_dir, env_map, log_lines, "dart pub get", timeout=240.0):
                            build_ok = False
                    if build_ok and not app_row.build_command:
                        sub_d = str(fw_info.get("sub_framework") or "")
                        entry_d = str(fw_info.get("entry_target") or "bin/server.dart")
                        os.makedirs(os.path.join(work_dir, "build"), exist_ok=True)
                        if sub_d == "dart_frog":
                            df_bin = PackageManagerService.find_binary(["dart_frog", "dart_frog.bat"])
                            if df_bin:
                                await _run_shell_step(f'"{df_bin}" build', work_dir, env_map, log_lines, "dart_frog build", timeout=300.0)
                        elif os.path.isfile(os.path.join(work_dir, entry_d)):
                            out_srv = os.path.join("build", "server.exe" if os.name == "nt" else "server")
                            await _run_shell_step(f'"{dart_bin}" compile exe "{entry_d}" -o "{out_srv}"', work_dir, env_map, log_lines, "dart compile", timeout=300.0)

            # Auto-build for Elixir (Phoenix, LiveView, Surface, Absinthe, Plug)
            if build_ok and fw == "elixir" and os.path.isfile(os.path.join(work_dir, "mix.exs")):
                mix_bin = PackageManagerService.find_binary(["mix", "mix.bat"])
                if not mix_bin:
                    log_lines.append("[elixir] FAILED: Elixir / Mix is not installed on this host. Install Elixir in Applications or use Docker mode.")
                    build_ok = False
                else:
                    if not app_row.install_command:
                        if not await _run_shell_step(f'"{mix_bin}" deps.get --only prod', work_dir, env_map, log_lines, "mix deps.get", timeout=360.0):
                            build_ok = False
                    if build_ok and not app_row.build_command:
                        if not await _run_shell_step(f'"{mix_bin}" compile', work_dir, env_map, log_lines, "mix compile", timeout=480.0):
                            build_ok = False

            # Auto-build for Swift (Vapor, Hummingbird, Kitura, Ignite)
            if build_ok and fw == "swift" and not app_row.build_command and os.path.isfile(os.path.join(work_dir, "Package.swift")):
                swift_bin = PackageManagerService.find_binary(["swift", "swift.exe"])
                if not swift_bin:
                    log_lines.append("[swift] FAILED: Swift toolchain is not installed on this host. Install Swift in Applications or use Docker mode.")
                    build_ok = False
                else:
                    if not await _run_shell_step(f'"{swift_bin}" build -c release', work_dir, env_map, log_lines, "swift build", timeout=600.0):
                        build_ok = False

            # Auto-build for C++ (Drogon, Crow, Pistache, Oat++, Cpp-httplib, Wt)
            if build_ok and fw == "cpp" and not app_row.build_command and os.path.isfile(os.path.join(work_dir, "CMakeLists.txt")):
                cmake_bin = PackageManagerService.find_binary(["cmake", "cmake.exe"])
                if not cmake_bin:
                    log_lines.append("[cpp] FAILED: CMake is not installed on this host. Install C++ (CMake) in Applications or use Docker mode.")
                    build_ok = False
                else:
                    if not await _run_shell_step(
                        f'"{cmake_bin}" -S . -B build -DCMAKE_BUILD_TYPE=Release && "{cmake_bin}" --build build --parallel',
                        work_dir,
                        env_map,
                        log_lines,
                        "cmake build",
                        timeout=600.0,
                    ):
                        build_ok = False

            # Auto-build for Java / Spring Boot / Quarkus / Micronaut (Maven Wrapper, Maven, Gradle Wrapper, Gradle, or Pre-built JAR/WAR)
            if build_ok and (fw in ("spring", "java", "quarkus", "micronaut") or _is_java_runtime(app_row.runtime or "")):
                java_bin = _find_java_binary(app_row.runtime_version or fw_info.get("java_version"))
                if not java_bin:
                    log_lines.append("[java] FAILED: Java JDK (java) is not installed on this host. Install Java (OpenJDK) in Applications or switch Deployment Target to Docker Container.")
                    build_ok = False
                else:
                    java_home_log = _resolve_java_home(java_bin)
                    if java_home_log:
                        log_lines.append(f"[java] Using JDK at {java_home_log}")
                    build_tool = str(fw_info.get("build_tool") or "")
                    packaging = str(fw_info.get("packaging") or "jar")
                    if build_tool == "jar":
                        prebuilt_jar = find_java_runnable_artifact(work_dir, app_row.output_directory or "./", java_framework=fw)
                        if prebuilt_jar:
                            log_lines.append(f"[java] Detected pre-built runnable artifact: {os.path.relpath(prebuilt_jar, work_dir)}")
                    elif not app_row.build_command and build_tool in ("mvnw", "mvn"):
                        mvnw_path = os.path.join(work_dir, "mvnw.cmd" if os.name == "nt" else "mvnw")
                        mvn_exec = ""
                        if os.path.isfile(mvnw_path):
                            if os.name != "nt":
                                try:
                                    os.chmod(mvnw_path, os.stat(mvnw_path).st_mode | 0o111)
                                except OSError:
                                    pass
                            mvn_exec = mvnw_path
                        else:
                            mvn_exec = PackageManagerService.find_binary(["mvn", "mvn.cmd"]) or ""
                        if not mvn_exec:
                            log_lines.append("[java] FAILED: Maven (mvn) is not installed and no mvnw wrapper was found in the project. Add mvnw or install Maven.")
                            build_ok = False
                        else:
                            if not await _run_shell_step(
                                f'"{mvn_exec}" -B package -DskipTests',
                                work_dir,
                                env_map,
                                log_lines,
                                f"{fw_info.get('display_name', 'Maven')} build",
                                timeout=600.0,
                            ):
                                build_ok = False
                    elif not app_row.build_command and build_tool in ("gradlew", "gradle"):
                        gradlew_path = os.path.join(work_dir, "gradlew.bat" if os.name == "nt" else "gradlew")
                        gradle_exec = ""
                        if os.path.isfile(gradlew_path):
                            if os.name != "nt":
                                try:
                                    os.chmod(gradlew_path, os.stat(gradlew_path).st_mode | 0o111)
                                except OSError:
                                    pass
                            gradle_exec = gradlew_path
                        else:
                            gradle_exec = PackageManagerService.find_binary(["gradle", "gradle.bat"]) or ""
                        if not gradle_exec:
                            log_lines.append("[java] FAILED: Gradle (gradle) is not installed and no gradlew wrapper was found in the project. Add gradlew or install Gradle.")
                            build_ok = False
                        else:
                            primary_task = ("bootWar" if packaging == "war" else "bootJar") if fw == "spring" else ("quarkusBuild" if fw == "quarkus" else "build")
                            g_ok = await _run_shell_step(
                                f'"{gradle_exec}" {primary_task} -x test --no-daemon',
                                work_dir,
                                env_map,
                                log_lines,
                                f"{fw_info.get('display_name', 'Gradle')} build",
                                timeout=600.0,
                            )
                            if not g_ok and primary_task != "build":
                                log_lines.append(f"[java] Retrying Gradle build with generic 'build' task...")
                                g_ok = await _run_shell_step(
                                    f'"{gradle_exec}" build -x test --no-daemon',
                                    work_dir,
                                    env_map,
                                    log_lines,
                                    "Gradle build",
                                    timeout=600.0,
                                )
                            if not g_ok:
                                build_ok = False

                    if build_ok and not app_row.start_command:
                        built_artifact = find_java_runnable_artifact(work_dir, app_row.output_directory or "./", java_framework=fw)
                        if built_artifact:
                            log_lines.append(f"[java] Runnable artifact ready: {os.path.relpath(built_artifact, work_dir)}")

            if build_ok:
                start_cmd_str = _infer_start_command(
                    work_dir,
                    app_row.runtime or "Node.js",
                    port,
                    app_row.start_command or "",
                    app_row.output_directory or "./",
                    app_dir=app_dir,
                    fw_info=fw_info,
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
                            "framework": fw,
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
                        run_env = dict(env_map)
                        if fw in ("nextjs", "nuxt", "node") or os.path.isfile(os.path.join(work_dir, ".output", "server", "index.mjs")):
                            run_env.setdefault("NODE_ENV", "production")
                        if fw in ("nuxt", "node") or os.path.isdir(os.path.join(work_dir, ".output", "server", "node_modules")):
                            _repair_nitro_server_output(work_dir, log_lines=log_lines)

                        started_ok = False
                        last_exit_code = None
                        last_err_tail = ""
                        for launch_attempt in range(1, 4):
                            if launch_attempt == 1:
                                log_lines.append(f"[start] Launching {start_cmd_str} in {work_dir}")
                            else:
                                log_lines.append(f"[start] Retrying launch (attempt {launch_attempt}) after Nitro module repair...")
                            with open(runtime_log_path, "wb") as out_fp:
                                proc = _spawn_shell_or_cmd(
                                    start_cmd_str if os.name == "nt" else shell_cmd,
                                    cwd=work_dir,
                                    env=_build_runtime_env(run_env, work_dir=work_dir),
                                    out_fp=out_fp,
                                )
                            with open(os.path.join(app_dir, ".crosspanel.pid"), "w", encoding="utf-8") as pf:
                                pf.write(str(proc.pid))
                            await asyncio.sleep(
                                1.25
                                if fw in ("spring", "java", "quarkus", "micronaut")
                                else (0.85 if fw in ("nextjs", "nuxt", "angular", "django", "fastapi", "laravel", "dotnet") else 0.45)
                            )
                            exit_code = proc.poll()
                            if exit_code is None:
                                log_lines.append(f"[start] Process running PID {proc.pid} on port {port}")
                                started_ok = True
                                break
                            _kill_pid(app_dir)
                            last_exit_code = exit_code
                            last_err_tail = ""
                            try:
                                last_err_tail = open(runtime_log_path, "r", encoding="utf-8", errors="replace").read().strip()
                            except Exception:
                                pass
                            healed = _repair_nitro_server_output(work_dir, log_lines=log_lines, error_output=last_err_tail)
                            if healed <= 0:
                                break

                        if not started_ok:
                            log_lines.append(f"[start] FAILED: Process exited immediately with code {last_exit_code}.")
                            if last_err_tail:
                                log_lines.extend(last_err_tail.splitlines()[-20:])
                            build_ok = False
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
    if app_row.id and _ACTIVE_DEPLOY_TASKS.get(int(app_row.id)) == task_id:
        _ACTIVE_DEPLOY_TASKS.pop(int(app_row.id), None)
    TaskQueueManager.complete_task(task_id, success=build_ok, message=summary)
    emit_sync_event("deployment", "deployed", project_name=app_row.name, domain=app_row.domain or "")

    return {"success": build_ok, "message": summary, "record": _serialize_record(rec), "logs": "\n".join(log_lines)}


async def _detect_app_status(
    spec: Dict[str, Any],
    docker_available: Optional[bool] = None,
    docker_containers: Optional[List[Dict[str, Any]]] = None,
    deployed_rows: Optional[List[DeployedApp]] = None,
    website_by_app: Optional[Dict[str, Website]] = None,
) -> Dict[str, Any]:
    slug = spec["slug"]
    app_type = str(spec.get("app_type") or "web_app")
    multi_version = bool(spec.get("multi_version", app_type == "program"))
    multi_instance = bool(spec.get("multi_instance", app_type == "web_app"))
    website_managed = bool(spec.get("website_managed", app_type == "web_app"))
    native_kind = spec["native_kind"]
    native_supported = bool(spec.get("native_supported", native_kind != "docker_only"))
    native_installed = False
    native_running = False
    native_version = ""
    install_cmd = ""
    uninstall_cmd = ""
    pkg_manager = native_kind
    installed_versions: List[Dict[str, Any]] = []

    if native_kind == "os_package":
        info = await PackageManagerService.detect_package(spec["pkg_key"])
        native_installed = bool(info.get("installed"))
        native_running = bool(info.get("is_active"))
        native_version = info.get("version") or ""
        install_cmd = info.get("install_command") or ""
        uninstall_cmd = info.get("uninstall_command") or ""
        pkg_manager = info.get("manager") or native_kind
        installed_versions = list(info.get("installed_versions") or [])
    elif native_kind == "db_tool":
        try:
            from app.controllers.database_controller import _detect_tool

            t_info = await _detect_tool(spec.get("tool_id") or slug)
            native_installed = bool(t_info.get("native_installed"))
            native_running = bool(t_info.get("native_running"))
            native_version = "5.2" if native_installed else ""
            pkg_manager = "native"
        except Exception:
            pass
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

    # Aggregate deployed instances for this catalog app (supports multi-instance web apps + multi-version docker programs)
    instances: List[Dict[str, Any]] = []
    matching_slugs = {slug.lower(), spec["name"].lower()}
    if spec.get("docker_template"):
        matching_slugs.add(str(spec["docker_template"]).lower())
    for row in (deployed_rows or []):
        tpl = (row.template_name or "").lower()
        if tpl not in matching_slugs:
            continue
        rmode = "native" if (row.source_url == "native" or (row.container_id or "").startswith("native:")) else "docker"
        site = (website_by_app or {}).get(row.name)
        is_up = row.status == "running"
        if rmode == "native":
            rdir = os.path.join(settings.PROJECTS_DIR, row.name)
            if os.path.isfile(os.path.join(rdir, ".crosspanel_manifest.json")):
                is_up = _read_pid(rdir) is not None
                native_installed = True
                if is_up:
                    native_running = True
        elif rmode == "docker":
            docker_installed = True
            if is_up:
                docker_running = True
            d_ver = row.runtime_version or "latest"
            if app_type == "program":
                installed_versions.append(
                    {
                        "version": d_ver,
                        "slot": normalize_version_slot(d_ver) or d_ver,
                        "mode": "docker",
                        "source": "docker",
                        "path": row.container_id or row.name,
                        "instance_name": row.name,
                        "port": row.port or spec.get("default_port", 0),
                        "active": is_up,
                    }
                )
        instances.append(
            {
                "id": row.id,
                "name": row.name,
                "mode": rmode,
                "port": row.port or spec.get("default_port", 0),
                "domain": (site.domain if site else None) or row.domain or f"{row.name}.localhost",
                "version": row.runtime_version or "latest",
                "status": "running" if is_up else (row.status or "stopped"),
                "website_id": site.id if site else None,
                "website_engine": site.engine if site else "Nginx",
                "website_ssl": bool(site.ssl) if site else False,
            }
        )

    return {
        "name": spec["name"],
        "slug": slug,
        "app_type": app_type,
        "multi_version": multi_version,
        "multi_instance": multi_instance,
        "website_managed": website_managed,
        "default_port": int(spec.get("default_port") or 0),
        "native_kind": native_kind,
        "native_supported": native_supported,
        "native_installed": native_installed,
        "native_running": native_running,
        "native_version": native_version,
        "installed_versions": installed_versions,
        "instances_count": len(instances),
        "instances": instances,
        "docker_installed": docker_installed,
        "docker_running": docker_running,
        "docker_available": docker_available,
        "docker_supported": spec.get("docker_template") is not None,
        "installed": native_installed or docker_installed or len(instances) > 0,
        "running": native_running or docker_running or any(i["status"] == "running" for i in instances),
        "install_command": install_cmd,
        "uninstall_command": uninstall_cmd,
        "package_manager": pkg_manager,
        "supported_os": ["linux", "darwin", "windows"],
        "os_type": get_os_type(),
    }


async def _install_native_app(
    spec: Dict[str, Any],
    instance_name: str,
    port: int,
    version: str,
    task_id: Optional[str] = None,
    env_vars: Optional[Dict[str, str]] = None,
    storage_path: Optional[str] = None,
) -> Dict[str, Any]:
    kind = spec["native_kind"]
    slug = spec["slug"]
    app_type = str(spec.get("app_type") or "web_app")

    if kind == "docker_only" or spec.get("native_supported") is False:
        return {
            "success": False,
            "requires_terminal": False,
            "message": f"{spec['name']} runs as a Docker container. Switch Execution Engine to Docker.",
        }

    # Pure system programs / runtimes / daemons install natively via PackageManagerService (supports multi-version & external storage!)
    if kind == "os_package" and app_type == "program":
        return await PackageManagerService.install_package(
            spec["pkg_key"],
            version=version,
            task_id=task_id,
            storage_path=storage_path,
        )

    app_dir = _resolve_new_app_dir(instance_name, storage_path)
    os.makedirs(app_dir, exist_ok=True)
    log_file = os.path.join(app_dir, "runtime.log")
    proc_env = dict(os.environ)
    if env_vars:
        proc_env.update({str(k): str(v) for k, v in env_vars.items() if str(k).strip()})

    # Native web tools (Grafana, Prometheus, MinIO, Gitea, n8n) -> ensure binary installed, then run isolated per-instance process on custom port!
    if kind == "os_package" and app_type == "web_app":
        pkg_key = spec["pkg_key"]
        info = await PackageManagerService.detect_package(pkg_key)
        if not info.get("installed"):
            inst_res = await PackageManagerService.install_package(pkg_key, version=version, task_id=task_id)
            if not inst_res.get("success"):
                return inst_res
            info = await PackageManagerService.detect_package(pkg_key)

        bin_path = info.get("binary_path") or PackageManagerService.find_binary(
            (PACKAGE_CATALOG.get(pkg_key) or {}).get("binaries", []),
            service_key=pkg_key,
        )
        data_dir = os.path.join(app_dir, "data")
        os.makedirs(data_dir, exist_ok=True)
        start_cmd: List[str] = []
        extra_env: Dict[str, str] = {"PORT": str(port)}
        if bin_path:
            if slug == "n8n":
                extra_env.update({"N8N_PORT": str(port), "N8N_USER_FOLDER": app_dir, "N8N_HOST": "0.0.0.0"})
                start_cmd = [bin_path, "start"]
            elif slug == "gitea":
                start_cmd = [bin_path, "web", "--port", str(port), "--work-path", app_dir]
            elif slug == "minio":
                console_port = 9001 if int(port) == 9000 else int(port) + 1
                extra_env.setdefault("MINIO_ROOT_USER", "admin")
                extra_env.setdefault("MINIO_ROOT_PASSWORD", "crosspanel_minio")
                start_cmd = [bin_path, "server", data_dir, "--address", f":{port}", "--console-address", f":{console_port}"]
            elif slug == "prometheus":
                prom_cfg = os.path.join(app_dir, "prometheus.yml")
                if not os.path.isfile(prom_cfg):
                    with open(prom_cfg, "w", encoding="utf-8") as pf:
                        pf.write("global:\n  scrape_interval: 15s\nscrape_configs:\n  - job_name: 'prometheus'\n    static_configs:\n      - targets: ['localhost:9090']\n")
                start_cmd = [bin_path, f"--config.file={prom_cfg}", f"--web.listen-address=:{port}", f"--storage.tsdb.path={data_dir}"]
            elif slug == "grafana":
                ini_path = os.path.join(app_dir, "custom.ini")
                logs_dir = os.path.join(app_dir, "logs")
                os.makedirs(logs_dir, exist_ok=True)
                with open(ini_path, "w", encoding="utf-8") as gf:
                    gf.write(f"[server]\nhttp_addr = 0.0.0.0\nhttp_port = {port}\n[paths]\ndata = {data_dir}\nlogs = {logs_dir}\n")
                if os.path.basename(bin_path).startswith("grafana-server"):
                    start_cmd = [bin_path, "--config", ini_path]
                else:
                    start_cmd = [bin_path, "server", "--config", ini_path]

        proc_env.update(extra_env)
        if env_vars:
            proc_env.update({str(k): str(v) for k, v in env_vars.items() if str(k).strip()})
        if start_cmd:
            with open(os.path.join(app_dir, ".crosspanel_manifest.json"), "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "name": spec["name"],
                        "slug": slug,
                        "app_type": "web_app",
                        "version": version,
                        "port": port,
                        "start_cmd": start_cmd,
                        "env": extra_env,
                    },
                    f,
                    indent=2,
                )
            _kill_pid(app_dir)
            TaskQueueManager.append_log(task_id, f"Starting {spec['name']} instance '{instance_name}' on port {port}...")
            with open(log_file, "ab") as out_fp:
                proc = subprocess.Popen(start_cmd, cwd=app_dir, env=proc_env, stdout=out_fp, stderr=out_fp, **_detached_popen_kwargs())
            with open(os.path.join(app_dir, ".crosspanel.pid"), "w", encoding="utf-8") as f:
                f.write(str(proc.pid))
        return {
            "success": True,
            "requires_terminal": False,
            "app_dir": app_dir,
            "message": f"{spec['name']} instance '{instance_name}' started natively on port {port}.",
        }

    if kind == "db_tool":
        from types import SimpleNamespace
        from app.controllers.database_controller import DbToolActionRequest, install_database_tool

        tool_id = spec.get("tool_id") or slug
        cli_admin = SimpleNamespace(id=0, username="cli", email="cli@localhost", role="superadmin", is_active=True)
        TaskQueueManager.append_log(task_id, f"Installing {spec['name']} natively via database tool installer (port {port})...")
        db_res = await install_database_tool(tool_id, DbToolActionRequest(mode="native", port=port), _admin=cli_admin)
        if not db_res.get("success"):
            return db_res
        # Support multiple isolated phpMyAdmin instances pointing to the shared installed web root on distinct ports
        pma_root = os.path.join(settings.DATA_DIR, "tools", tool_id)
        if os.path.isdir(pma_root) and instance_name != f"{slug}-native":
            php_names = ["php.exe", "php"] if os.name == "nt" else ["php", "php.exe"]
            php_bin = PackageManagerService.find_binary(php_names, service_key="php-fpm") or PackageManagerService.find_binary(php_names)
            if php_bin:
                pma_cmd = [php_bin, "-S", f"0.0.0.0:{port}", "-t", pma_root]
                with open(os.path.join(app_dir, ".crosspanel_manifest.json"), "w", encoding="utf-8") as f:
                    json.dump({"name": spec["name"], "slug": slug, "app_type": "web_app", "version": version, "port": port, "start_cmd": pma_cmd}, f, indent=2)
                _kill_pid(app_dir)
                with open(log_file, "ab") as out_fp:
                    proc = subprocess.Popen(pma_cmd, cwd=pma_root, env=proc_env, stdout=out_fp, stderr=out_fp, **_detached_popen_kwargs())
                with open(os.path.join(app_dir, ".crosspanel.pid"), "w", encoding="utf-8") as f:
                    f.write(str(proc.pid))
                return {"success": True, "requires_terminal": False, "app_dir": app_dir, "message": f"{spec['name']} instance '{instance_name}' running on port {port}."}
        db_res.setdefault("app_dir", pma_root if os.path.isdir(pma_root) else app_dir)
        return db_res

    if kind == "python_venv":
        venv_dir = os.path.join(app_dir, ".venv")
        py_bin = sys.executable
        if not os.path.isdir(venv_dir):
            TaskQueueManager.append_log(task_id, f"Creating Python virtual environment in {venv_dir}...")
            res = await PackageManagerService.run_exec([py_bin, "-m", "venv", venv_dir], timeout=120.0, task_id=task_id)
            if not res["success"]:
                return {"success": False, "requires_terminal": False, "message": res["stderr"] or "Failed to create Python venv"}
        vpy_bin = os.path.join(venv_dir, "Scripts" if os.name == "nt" else "bin", "python.exe" if os.name == "nt" else "python")
        pkgs = spec.get("packages", [])
        if pkgs:
            TaskQueueManager.append_log(task_id, f"Installing Python packages: {', '.join(pkgs)}...")
            pip_res = await PackageManagerService.run_exec([vpy_bin, "-m", "pip", "install"] + pkgs, timeout=240.0, task_id=task_id)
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
                await PackageManagerService.run_exec([vpy_bin, "-m", "django", "startproject", "sitecore", "."], cwd=app_dir, timeout=60.0, task_id=task_id)
            start_cmd = [vpy_bin, "manage.py", "runserver", f"0.0.0.0:{port}"]

    elif kind == "node_project":
        npm_names = ["npm.cmd", "npm"] if os.name == "nt" else ["npm", "npm.cmd"]
        node_names = ["node.exe", "node"] if os.name == "nt" else ["node", "node.exe"]
        npm_bin = PackageManagerService.find_binary(npm_names, service_key="nodejs") or PackageManagerService.find_binary(npm_names)
        if not npm_bin:
            return {
                "success": False,
                "requires_terminal": False,
                "message": "Node.js / npm is not installed on this host. Install Node.js from Application Library first or use Docker mode.",
            }
        npm_dir = os.path.dirname(npm_bin)
        if npm_dir and npm_dir not in proc_env.get("PATH", ""):
            proc_env["PATH"] = f"{npm_dir}{os.pathsep}{proc_env.get('PATH', '')}"
        pkg_json = os.path.join(app_dir, "package.json")
        if not os.path.isfile(pkg_json):
            with open(pkg_json, "w", encoding="utf-8") as f:
                json.dump({"name": instance_name, "version": "1.0.0", "private": True}, f, indent=2)
        npm_pkgs = spec.get("npm_packages", [])
        if npm_pkgs:
            TaskQueueManager.append_log(task_id, f"Installing npm packages: {', '.join(npm_pkgs)}...")
            npm_res = await PackageManagerService.run_exec(
                [npm_bin, "install", "--no-audit", "--no-fund"] + npm_pkgs,
                cwd=app_dir,
                timeout=240.0,
                env=proc_env,
                task_id=task_id,
            )
            if not npm_res["success"]:
                return {"success": False, "requires_terminal": False, "message": npm_res["stderr"] or "npm install failed"}

        node_bin = PackageManagerService.find_binary(node_names, service_key="nodejs") or PackageManagerService.find_binary(node_names) or "node"
        with open(os.path.join(app_dir, "server.js"), "w", encoding="utf-8") as f:
            f.write(
                f"const http = require('http');\n"
                f"const s = http.createServer((req, res) => {{ res.writeHead(200, {{'Content-Type': 'application/json'}}); res.end(JSON.stringify({{app: '{spec['name']}', managed_by: 'CrossPanel'}})); }});\n"
                f"s.listen({port}, '0.0.0.0');\n"
            )
        start_cmd = [node_bin, "server.js"]

    elif kind == "java_app":
        java_bin = _find_java_binary()
        javac_bin = PackageManagerService.find_binary(
            ["javac", "javac.exe"],
            [
                r"C:\Program Files\Eclipse Adoptium\jdk-*\bin\javac.exe",
                r"C:\Program Files\Java\jdk-*\bin\javac.exe",
            ],
            service_key="java",
        )
        if not java_bin:
            return {
                "success": False,
                "requires_terminal": False,
                "message": "Java (OpenJDK) is not installed on this host. Install Java (OpenJDK) from Application Library first or switch Execution Engine to Docker.",
            }
        proc_env = _build_runtime_env({**proc_env, "PORT": str(port), "SERVER_PORT": str(port), "SERVER_ADDRESS": "0.0.0.0"}, work_dir=app_dir)
        existing_jar = find_java_runnable_artifact(app_dir)
        if existing_jar:
            start_cmd = [java_bin, "-jar", existing_jar, "--server.address=0.0.0.0", f"--server.port={port}"]
        else:
            src_file = os.path.join(app_dir, "SpringBootApp.java")
            if not os.path.isfile(src_file):
                with open(src_file, "w", encoding="utf-8") as jf:
                    jf.write(
                        "import com.sun.net.httpserver.HttpServer;\n"
                        "import java.io.OutputStream;\n"
                        "import java.net.InetSocketAddress;\n"
                        "import java.nio.charset.StandardCharsets;\n\n"
                        "public class SpringBootApp {\n"
                        "    public static void main(String[] args) throws Exception {\n"
                        "        int port = Integer.parseInt(System.getenv().getOrDefault(\"PORT\", \"8080\"));\n"
                        "        HttpServer server = HttpServer.create(new InetSocketAddress(\"0.0.0.0\", port), 0);\n"
                        "        String payload = \"{\\\"app\\\":\\\"Spring Boot\\\",\\\"managed_by\\\":\\\"CrossPanel\\\",\\\"status\\\":\\\"UP\\\",\\\"port\\\":\" + port + \"}\";\n"
                        "        byte[] body = payload.getBytes(StandardCharsets.UTF_8);\n"
                        "        server.createContext(\"/\", exchange -> {\n"
                        "            exchange.getResponseHeaders().add(\"Content-Type\", \"application/json\");\n"
                        "            exchange.sendResponseHeaders(200, body.length);\n"
                        "            try (OutputStream os = exchange.getResponseBody()) { os.write(body); }\n"
                        "        });\n"
                        "        server.setExecutor(null);\n"
                        "        server.start();\n"
                        "        System.out.println(\"Spring Boot native service listening on 0.0.0.0:\" + port);\n"
                        "    }\n"
                        "}\n"
                    )
            if javac_bin:
                comp_res = await PackageManagerService.run_exec([javac_bin, src_file], cwd=app_dir, env=proc_env, timeout=60.0, task_id=task_id)
                if not comp_res["success"]:
                    return {"success": False, "requires_terminal": False, "message": comp_res["stderr"] or "Failed to compile Java service"}
                start_cmd = [java_bin, "-cp", app_dir, "SpringBootApp"]
            else:
                start_cmd = [java_bin, src_file]

    elif kind == "php_archive":
        zip_path = os.path.join(app_dir, "wordpress.zip")
        if not os.path.isfile(os.path.join(app_dir, "wp-config-sample.php")):
            try:
                await asyncio.to_thread(
                    PackageManagerService._download_url_to_file,
                    "https://wordpress.org/latest.zip",
                    zip_path,
                    30.0,
                    task_id,
                    (0, 70),
                )
                await asyncio.to_thread(
                    PackageManagerService._safe_extract_zip,
                    zip_path,
                    app_dir,
                    task_id,
                    (70, 95),
                )
                try:
                    os.remove(zip_path)
                except OSError:
                    pass
            except Exception as e:
                return {"success": False, "requires_terminal": False, "message": f"Failed to download WordPress: {e}"}
        php_names = ["php.exe", "php"] if os.name == "nt" else ["php", "php.exe"]
        php_bin = PackageManagerService.find_binary(php_names, service_key="php-fpm") or PackageManagerService.find_binary(php_names)
        if php_bin:
            php_dir = os.path.dirname(php_bin)
            if php_dir and php_dir not in proc_env.get("PATH", ""):
                proc_env["PATH"] = f"{php_dir}{os.pathsep}{proc_env.get('PATH', '')}"
            php_ini = PackageManagerService.ensure_php_win_extensions(php_bin) if os.name == "nt" else None
            start_cmd = [php_bin]
            if php_ini and os.path.isfile(php_ini):
                start_cmd.extend(["-c", php_ini])
            start_cmd.extend(["-S", f"0.0.0.0:{port}", "-t", app_dir])
        else:
            start_cmd = []

    else:
        os.makedirs(app_dir, exist_ok=True)
        with open(os.path.join(app_dir, "index.php"), "w", encoding="utf-8") as f:
            f.write(f"<?php echo 'CrossPanel {spec['name']} Native Ready'; ?>\n")
        php_names = ["php.exe", "php"] if os.name == "nt" else ["php", "php.exe"]
        php_bin = PackageManagerService.find_binary(php_names, service_key="php-fpm") or PackageManagerService.find_binary(php_names)
        if php_bin:
            php_dir = os.path.dirname(php_bin)
            if php_dir and php_dir not in proc_env.get("PATH", ""):
                proc_env["PATH"] = f"{php_dir}{os.pathsep}{proc_env.get('PATH', '')}"
            php_ini = PackageManagerService.ensure_php_win_extensions(php_bin) if os.name == "nt" else None
            start_cmd = [php_bin]
            if php_ini and os.path.isfile(php_ini):
                start_cmd.extend(["-c", php_ini])
            start_cmd.extend(["-S", f"0.0.0.0:{port}", "-t", app_dir])
        else:
            start_cmd = []

    with open(os.path.join(app_dir, ".crosspanel_manifest.json"), "w", encoding="utf-8") as f:
        json.dump({"name": spec["name"], "slug": slug, "version": version, "port": port, "start_cmd": start_cmd}, f, indent=2)

    if start_cmd:
        _kill_pid(app_dir)
        TaskQueueManager.append_log(task_id, f"Starting {spec['name']} on port {port}...")
        with open(log_file, "ab") as out_fp:
            proc = subprocess.Popen(start_cmd, cwd=app_dir, env=proc_env, stdout=out_fp, stderr=out_fp, **_detached_popen_kwargs())
        with open(os.path.join(app_dir, ".crosspanel.pid"), "w", encoding="utf-8") as f:
            f.write(str(proc.pid))

    return {
        "success": True,
        "requires_terminal": False,
        "app_dir": app_dir,
        "message": f"{spec['name']} installed natively in {app_dir} (port {port}).",
    }


@router.get("/templates")
async def get_templates(_staff: User = Depends(require_staff)):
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
        "note": "Auto-detects Next.js, Nuxt, Angular/AngularJS, React/Vite, Vue, Astro, Express & NestJS",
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
        "versions": ["3.10", "3.11", "3.12", "3.13"],
        "note": "Auto-detects Django, FastAPI, Flask, Litestar, Sanic, Tornado, Streamlit, Gradio, Dash & Reflex",
        "default_port": 8000,
        "install_command": "pip install -r requirements.txt",
        "build_command": "",
        "start_command": "",
        "output_directory": "./",
    },
    {
        "name": "PHP",
        "binaries": ["php", "php.exe"],
        "win_globs": [r"C:\laragon\bin\php\*\php.exe", r"C:\php\php.exe", r"C:\tools\php*\php.exe"],
        "version_args": ["-v"],
        "versions": ["8.1", "8.2", "8.3", "8.4"],
        "note": "Auto-detects Laravel, Symfony, Slim, Lumen, CodeIgniter, CakePHP, Yii & WordPress",
        "default_port": 8000,
        "install_command": "composer install",
        "build_command": "",
        "start_command": "",
        "output_directory": "./",
    },
    {
        "name": "Go",
        "binaries": ["go", "go.exe"],
        "win_globs": [r"C:\Program Files\Go\bin\go.exe"],
        "version_args": ["version"],
        "versions": ["1.21", "1.22", "1.23"],
        "note": "Auto-detects Gin, Echo, Fiber, Chi, Gorilla Mux, Buffalo, Templ & cmd/* binaries",
        "default_port": 8080,
        "install_command": "go mod download",
        "build_command": "",
        "start_command": "",
        "output_directory": "./",
    },
    {
        "name": "Rust",
        "binaries": ["cargo", "rustc", "cargo.exe"],
        "win_globs": [r"C:\Users\*\.cargo\bin\cargo.exe"],
        "version_args": ["--version"],
        "versions": ["1.80", "1.82", "1.84"],
        "note": "Auto-detects Actix Web, Axum, Rocket, Warp, Poem, Leptos, Dioxus, Yew & Loco",
        "default_port": 8080,
        "install_command": "",
        "build_command": "",
        "start_command": "",
        "output_directory": "target/release",
    },
    {
        "name": "C# (.NET)",
        "binaries": ["dotnet", "dotnet.exe"],
        "win_globs": [r"C:\Program Files\dotnet\dotnet.exe"],
        "version_args": ["--version"],
        "versions": ["8.0", "9.0", "10.0"],
        "note": "Auto-detects ASP.NET Core, Minimal APIs, FastEndpoints, Carter, MVC, Razor & Blazor",
        "default_port": 5001,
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
        "versions": ["17", "21", "23"],
        "note": "Auto-detects Spring Boot, Quarkus, Micronaut, Jakarta EE, Javalin, Vert.x, Helidon & Vaadin",
        "default_port": 8080,
        "install_command": "",
        "build_command": "",
        "start_command": "",
        "output_directory": "./",
    },
    {
        "name": "Kotlin",
        "binaries": ["kotlinc", "kotlin", "kotlinc.bat"],
        "win_globs": [r"C:\ProgramData\chocolatey\lib\kotlinc\tools\kotlinc\bin\kotlinc.bat"],
        "version_args": ["-version"],
        "versions": ["1.9", "2.0", "2.1"],
        "note": "Auto-detects Ktor, Spring Boot (Kotlin), Micronaut, Http4k & Kobweb",
        "default_port": 8080,
        "install_command": "",
        "build_command": "",
        "start_command": "",
        "output_directory": "./",
    },
    {
        "name": "Ruby",
        "binaries": ["ruby", "ruby.exe"],
        "win_globs": [r"C:\Ruby*\bin\ruby.exe"],
        "version_args": ["-v"],
        "versions": ["3.2", "3.3", "3.4"],
        "note": "Auto-detects Ruby on Rails, Sinatra, Hanami, Grape, Roda & Bridgetown",
        "default_port": 3000,
        "install_command": "bundle install",
        "build_command": "",
        "start_command": "",
        "output_directory": "./",
    },
    {
        "name": "Dart",
        "binaries": ["dart", "dart.exe"],
        "win_globs": [r"C:\tools\dart-sdk\bin\dart.exe", r"C:\src\flutter\bin\dart.bat"],
        "version_args": ["--version"],
        "versions": ["3.5", "3.6", "3.7"],
        "note": "Auto-detects Dart Frog, Shelf, Serverpod, Conduit & Jaspr",
        "default_port": 8080,
        "install_command": "dart pub get",
        "build_command": "",
        "start_command": "",
        "output_directory": "build",
    },
    {
        "name": "Elixir",
        "binaries": ["elixir", "elixir.bat"],
        "win_globs": [r"C:\Program Files (x86)\Elixir\bin\elixir.bat"],
        "version_args": ["--version"],
        "versions": ["1.16", "1.17", "1.18"],
        "note": "Auto-detects Phoenix, LiveView, Surface, Absinthe & Plug",
        "default_port": 4000,
        "install_command": "mix deps.get",
        "build_command": "mix compile",
        "start_command": "mix phx.server",
        "output_directory": "./",
    },
    {
        "name": "Swift",
        "binaries": ["swift", "swift.exe"],
        "win_globs": [r"C:\Library\Developer\Toolchains\*\usr\bin\swift.exe"],
        "version_args": ["--version"],
        "versions": ["5.10", "6.0"],
        "note": "Auto-detects Vapor, Hummingbird, Kitura & Ignite",
        "default_port": 8080,
        "install_command": "",
        "build_command": "swift build -c release",
        "start_command": "",
        "output_directory": ".build/release",
    },
    {
        "name": "C++",
        "binaries": ["cmake", "g++", "clang++", "cmake.exe"],
        "win_globs": [r"C:\Program Files\CMake\bin\cmake.exe"],
        "version_args": ["--version"],
        "versions": ["C++17", "C++20", "C++23"],
        "note": "Auto-detects Drogon, Crow, Pistache, Oat++, Cpp-httplib & Wt (CMake)",
        "default_port": 8080,
        "install_command": "",
        "build_command": "",
        "start_command": "",
        "output_directory": "build",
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
    elif name == "C# (.NET)":
        dotnet_home = os.path.join(settings.DATA_DIR, "dotnet_home")
        try:
            os.makedirs(dotnet_home, exist_ok=True)
        except Exception:
            pass
        probe_env = {
            **os.environ,
            "DOTNET_CLI_HOME": dotnet_home,
            "DOTNET_ROOT": os.path.dirname(os.path.realpath(binary)),
            "DOTNET_NOLOGO": "1",
            "DOTNET_CLI_TELEMETRY_OPTOUT": "1",
            "DOTNET_SKIP_FIRST_TIME_EXPERIENCE": "1",
        }
        res = await PackageManagerService.run_exec([binary, "--version"], env=probe_env, timeout=8.0)
        out = (res.get("stdout") or res.get("stderr") or "").strip()
        if res.get("success") and out:
            detected_ver = _extract_version_number(out)
            is_valid = True
        else:
            # Fallback: inspect <dotnet_root>/sdk/ directory directly
            sdk_dir = os.path.join(os.path.dirname(os.path.realpath(binary)), "sdk")
            if os.path.isdir(sdk_dir):
                sdks = sorted([d for d in os.listdir(sdk_dir) if re.match(r"^\d+\.\d+", d)], reverse=True)
                if sdks:
                    detected_ver = sdks[0]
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
async def get_catalog_status(_staff: User = Depends(require_staff), db: AsyncSession = Depends(get_db)):
    import asyncio
    docker_available = await DockerService.is_docker_running()
    containers = await DockerService.list_containers() if docker_available else []
    deployed_rows = (await db.execute(select(DeployedApp).order_by(DeployedApp.created_at.desc()))).scalars().all()
    websites = (await db.execute(select(Website))).scalars().all()
    website_by_app: Dict[str, Website] = {w.source_app: w for w in websites if w.source_app}
    tasks = [
        _detect_app_status(
            {"name": app_name, **spec},
            docker_available=docker_available,
            docker_containers=containers,
            deployed_rows=deployed_rows,
            website_by_app=website_by_app,
        )
        for app_name, spec in APP_CATALOG_SPECS.items()
    ]
    return list(await asyncio.gather(*tasks))


@router.get("/apps")
async def list_deployed_apps(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(DeployedApp).order_by(DeployedApp.created_at.desc()))
    apps = result.scalars().all()
    if _is_sub_account_user(current_user):
        sub = (
            await db.execute(select(SubAccount).where(SubAccount.email == current_user.email.lower()))
        ).scalar_one_or_none()
        allowed = set(_parse_sub_resources(sub))
        allowed_lower = {r.lower() for r in allowed}
        apps = [
            a for a in apps
            if _is_deployment_project_row(a)
            and (a.name in allowed or ((a.domain or "").strip().lower() in allowed_lower))
        ]
    websites = (await db.execute(select(Website))).scalars().all()
    website_by_app: Dict[str, Website] = {w.source_app: w for w in websites if w.source_app}
    website_by_dom: Dict[str, Website] = {w.domain.lower(): w for w in websites if w.domain}
    is_docker = await DockerService.is_docker_running()
    out = []
    for a in apps:
        w = website_by_app.get(a.name) or (website_by_dom.get((a.domain or "").strip().lower()) if a.domain else None)
        out.append(await _serialize_app(a, is_docker, website_row=w))
    return out


@router.get("/history")
async def list_deployment_history(
    app_id: Optional[int] = None,
    limit: int = 50,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    q = select(DeploymentRecord)
    if _is_sub_account_user(current_user):
        sub = (
            await db.execute(select(SubAccount).where(SubAccount.email == current_user.email.lower()))
        ).scalar_one_or_none()
        allowed = set(_parse_sub_resources(sub))
        all_apps = (await db.execute(select(DeployedApp))).scalars().all()
        allowed_ids = [a.id for a in all_apps if a.name in allowed]
        if not allowed_ids:
            return []
        if app_id is not None:
            if app_id not in allowed_ids:
                raise HTTPException(status_code=403, detail="You do not have access to this deployment history.")
            q = q.where(DeploymentRecord.app_id == app_id)
        else:
            q = q.where(DeploymentRecord.app_id.in_(allowed_ids))
    elif app_id is not None:
        q = q.where(DeploymentRecord.app_id == app_id)
    q = q.order_by(DeploymentRecord.id.desc()).limit(min(limit, 200))
    rows = (await db.execute(q)).scalars().all()
    return [_serialize_record(r) for r in rows]


@router.get("/apps/{app_id}")
async def get_deployed_app(
    app_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    app_row = await db.get(DeployedApp, app_id)
    if not app_row:
        raise HTTPException(status_code=404, detail="Deployment project not found")
    await _ensure_deploy_app_access(db, current_user, app_row)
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
async def install_catalog_app(
    req: CatalogInstallRequest,
    _staff: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    spec = _resolve_spec(req.app_name)
    mode = req.mode.lower()
    if mode not in ("native", "docker"):
        raise HTTPException(status_code=400, detail="Mode must be 'native' or 'docker'")

    app_type = str(spec.get("app_type") or "web_app")
    slug = spec["slug"]
    req_version = (req.version or "latest").strip() or "latest"
    ver_slot = normalize_version_slot(req_version)
    existing_all = (await db.execute(select(DeployedApp))).scalars().all()
    existing_names = {a.name.lower() for a in existing_all}
    used_ports = {int(a.port) for a in existing_all if a.port}

    # Resolve instance_name cleanly (multi-instance web apps + multi-version docker programs!)
    if req.instance_name and req.instance_name.strip():
        instance_name = _sanitize_project_name(req.instance_name)
    elif app_type == "program" and mode == "docker" and ver_slot:
        ver_slug = re.sub(r"[^a-zA-Z0-9]+", "-", ver_slot).strip("-")
        base_ver_name = f"{slug}-v{ver_slug}-docker"
        instance_name = base_ver_name
    else:
        default_name = f"{slug}-{'native' if mode == 'native' else 'docker'}"
        if app_type == "web_app" and req.create_new and default_name.lower() in existing_names:
            idx = 2
            while f"{slug}-{idx}".lower() in existing_names:
                idx += 1
            instance_name = f"{slug}-{idx}"
        else:
            instance_name = default_name

    # Resolve port cleanly: auto-pick free port when creating an additional instance without explicit port
    base_port = int(req.port) if req.port else int(spec.get("default_port") or 8080)
    if req.port:
        port = int(req.port)
        # If creating a brand-new web_app instance on an explicitly occupied port, warn clearly
        if app_type == "web_app" and instance_name.lower() not in existing_names and port > 0:
            pcheck = _inspect_port(port)
            if not pcheck["available"]:
                raise HTTPException(status_code=409, detail=pcheck["hint"])
    else:
        port = base_port
        if port > 0 and (app_type == "web_app" or mode == "docker"):
            if instance_name.lower() not in existing_names and (port in used_ports or _is_port_busy(port)):
                cand = max(port + 1, 8081) if port < 1024 else port + 1
                while cand in used_ports or _is_port_busy(cand):
                    cand += 1
                port = cand

    clean_domain = (req.domain or "").strip().lower()
    if app_type == "web_app" and not clean_domain:
        dom_slug = re.sub(r"[^a-z0-9-]+", "-", instance_name.lower().replace("_", "-")).strip("-") or slug
        clean_domain = f"{dom_slug}.localhost"

    task_id = TaskQueueManager.create_task(f"Install {spec['name']} ({req_version} · {mode})", category="install")
    TaskQueueManager.append_log(task_id, f"Installing {spec['name']} [{instance_name}] v{req_version} on port {port} ({mode} mode)...")

    if mode == "native":
        try:
            res = await _install_native_app(
                spec,
                instance_name,
                port,
                req_version,
                task_id=task_id,
                env_vars=req.env_vars,
                storage_path=req.storage_path,
            )
        except Exception as exc:
            TaskQueueManager.append_log(task_id, f"[ERROR] {exc}")
            TaskQueueManager.complete_task(task_id, success=False, message=str(exc))
            raise
        if not res.get("success"):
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
            msg = f"{spec['name']} cannot be installed as a Docker container here — install it in Native OS mode."
            TaskQueueManager.complete_task(task_id, success=False, message=msg)
            return {"success": False, "task_id": task_id, "app_name": spec["name"], "mode": mode, "requires_terminal": False, "message": msg}
        if tmpl in DockerService.TEMPLATES:
            res = await DockerService.deploy_template(
                instance_name,
                tmpl,
                port,
                env_vars=req.env_vars,
                version=req_version,
                storage_path=req.storage_path,
            )
            compose_yaml = res.get("compose_yaml", "")
        else:
            res = await DockerService.install_service_container(
                tmpl,
                req_version,
                task_id=task_id,
                storage_path=req.storage_path,
            )
            compose_yaml = ""
        if not res.get("success"):
            TaskQueueManager.complete_task(task_id, success=False, message=res.get("message") or "Docker installation failed.")
            return {
                "success": False,
                "task_id": task_id,
                "app_name": spec["name"],
                "mode": mode,
                "requires_terminal": False,
                "command": "",
                "output": res.get("output") or "",
                "message": res.get("message") or "Docker installation failed.",
            }
        container_id = res.get("container_name") or f"crosspanel_{instance_name}"

    resolved_app_dir = str(res.get("app_dir") or res.get("install_path") or "").replace("\\", "/")
    extra_json = json.dumps(
        {
            "engine": req.engine or "Nginx",
            "https": bool(req.ssl),
            "redirectHttps": bool(req.ssl and req.redirect_https),
            "websocket": True,
            **({"app_dir": resolved_app_dir} if resolved_app_dir else {}),
            **({"storage_path": req.storage_path.strip().replace("\\", "/")} if (req.storage_path and req.storage_path.strip()) else {}),
        }
    )

    existing = (await db.execute(select(DeployedApp).where(DeployedApp.name == instance_name))).scalar_one_or_none()
    if existing:
        existing.status = "running"
        existing.port = port
        existing.container_id = container_id
        existing.source_url = mode
        existing.compose_content = compose_yaml
        existing.runtime_version = req_version
        if clean_domain:
            existing.domain = clean_domain
        if req.env_vars:
            existing.env_vars = json.dumps(req.env_vars)
        existing.settings_json = extra_json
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
            domain=clean_domain,
            runtime=_infer_runtime(slug, mode),
            runtime_version=req_version,
            deploy_method="One-Click",
            env_vars=json.dumps(req.env_vars or {}),
            settings_json=extra_json,
            webhook_token=f"cpdep_{secrets.token_hex(12)}",
        )
        db.add(app_row)
    await db.commit()
    await db.refresh(app_row)

    should_create_website = (
        bool(req.create_website)
        if req.create_website is not None
        else (app_type == "web_app")
    )
    website_row = None
    if should_create_website:
        from app.controllers.website_controller import ensure_website_for_app

        website_row = await ensure_website_for_app(
            db=db,
            app_name=instance_name,
            slug=slug,
            mode=mode,
            port=port,
            app_dir=res.get("app_dir"),
            active=True,
            domain=clean_domain or None,
            engine=req.engine or "Nginx",
            ssl=bool(req.ssl),
            redirect=bool(req.redirect_https),
            force=True,
        )
        if website_row:
            app_row.domain = website_row.domain
            await db.commit()
            await db.refresh(app_row)
            TaskQueueManager.append_log(task_id, f"Registered website: {website_row.domain} -> port {port} ({website_row.engine})")

    emit_sync_event("deployment", "installed", project_name=app_row.name, domain=app_row.domain or "")
    TaskQueueManager.complete_task(task_id, success=True, message=res.get("message") or f"{spec['name']} installed ({mode}).")

    return {
        "success": True,
        "task_id": task_id,
        "app_name": spec["name"],
        "app_type": app_type,
        "instance_name": instance_name,
        "version": req_version,
        "port": port,
        "mode": mode,
        "requires_terminal": False,
        "website_created": website_row is not None,
        "website_id": website_row.id if website_row else None,
        "website_domain": website_row.domain if website_row else None,
        "installed_versions": res.get("installed_versions"),
        "install_path": resolved_app_dir,
        "message": res.get("message") or f"{spec['name']} installed cleanly ({mode}).",
        "app": await _serialize_app(app_row, await DockerService.is_docker_running(), website_row=website_row),
    }


@router.post("/programs/default-version")
async def set_program_default_version(
    req: SetDefaultVersionRequest,
    _staff: User = Depends(require_staff),
):
    spec = _resolve_spec(req.app_name)
    if spec.get("native_kind") != "os_package" or not spec.get("pkg_key"):
        raise HTTPException(status_code=400, detail=f"{spec['name']} does not use a native multi-version runtime.")
    res = await PackageManagerService.set_default_version(spec["pkg_key"], req.version)
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("message") or "Unable to switch version.")
    return res


@router.post("/uninstall")
async def uninstall_catalog_app(
    req: CatalogUninstallRequest,
    _staff: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    spec = _resolve_spec(req.app_name)
    slug = spec["slug"]
    mode = (req.mode or "native").lower()

    # If uninstalling a specific named instance (web app or versioned docker container)
    if req.instance_name and req.instance_name.strip():
        target_row = (await db.execute(select(DeployedApp).where(DeployedApp.name == req.instance_name.strip()))).scalar_one_or_none()
        if target_row:
            return await delete_app(target_row.id, db)

    if mode == "docker":
        ver_slot = normalize_version_slot(req.version)
        candidates = [f"{slug}-docker", slug]
        if ver_slot:
            ver_slug = re.sub(r"[^a-zA-Z0-9]+", "-", ver_slot).strip("-")
            candidates.insert(0, f"{slug}-v{ver_slug}-docker")
        removed_any = False
        last_msg = ""
        for cand_name in candidates:
            row = (await db.execute(select(DeployedApp).where(DeployedApp.name == cand_name))).scalar_one_or_none()
            if row:
                del_res = await delete_app(row.id, db)
                last_msg = del_res.get("message", "")
                removed_any = True
                if ver_slot:
                    break
        if not removed_any:
            res = await DockerService.delete_compose_project(candidates[0])
            if spec.get("docker_template") and not ver_slot:
                await DockerService.uninstall_service_container(spec["docker_template"])
                await DockerService.uninstall_service_container(slug)
            last_msg = res.get("message") or f"Removed Docker {spec['name']}."
        return {"success": True, "mode": "docker", "requires_terminal": False, "message": last_msg}

    instance_name = f"{slug}-native"
    app_dir = os.path.join(settings.PROJECTS_DIR, instance_name)
    if not req.version:
        _kill_pid(app_dir)
        if os.path.isdir(app_dir):
            shutil.rmtree(app_dir, ignore_errors=True)

    if spec["native_kind"] == "os_package":
        res = await PackageManagerService.uninstall_package(spec["pkg_key"], version=req.version)
    elif spec["native_kind"] == "db_tool":
        from types import SimpleNamespace
        from app.controllers.database_controller import DbToolActionRequest, uninstall_database_tool

        cli_admin = SimpleNamespace(id=0, username="cli", email="cli@localhost", role="superadmin", is_active=True)
        res = await uninstall_database_tool(spec.get("tool_id") or slug, DbToolActionRequest(mode="native"), _admin=cli_admin)
    else:
        res = {"success": True, "requires_terminal": False, "message": f"{spec['name']} native installation removed from {app_dir}."}

    if res.get("success") and not res.get("installed", False):
        row = (await db.execute(select(DeployedApp).where(DeployedApp.name == instance_name))).scalar_one_or_none()
        if row:
            synced_sites = (await db.execute(select(Website).where(Website.source_app == row.name))).scalars().all()
            for site in synced_sites:
                await db.delete(site)
            await db.delete(row)
            await db.commit()

    return {
        "success": bool(res.get("success", False)),
        "mode": "native",
        "requires_terminal": bool(res.get("requires_terminal", False)),
        "command": res.get("command") or "",
        "output": res.get("output") or "",
        "installed_versions": res.get("installed_versions"),
        "message": res.get("message") or "",
    }


@router.post("/one-click")
async def deploy_one_click(
    req: OneClickDeployRequest,
    _staff: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    clean_name = _sanitize_project_name(req.name)
    spec = _resolve_spec(req.template_name)
    mode = req.mode.lower()
    if mode == "native":
        res = await _install_native_app(spec, clean_name, req.port, "latest", storage_path=req.storage_path)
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
        if res.get("app_dir"):
            _set_app_dir_metadata(new_app, res["app_dir"], req.storage_path)
        db.add(new_app)
        await db.commit()
        await db.refresh(new_app)
        return {"success": True, "mode": "native", "app": new_app, "message": res.get("message")}

    result = await DockerService.deploy_template(
        clean_name,
        spec.get("docker_template") or req.template_name,
        req.port,
        req.env_vars,
        storage_path=req.storage_path,
    )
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
    if result.get("app_dir"):
        _set_app_dir_metadata(new_app, result["app_dir"], req.storage_path)
    db.add(new_app)
    await db.commit()
    await db.refresh(new_app)
    return {"success": True, "mode": "docker", "app": new_app, "message": result.get("message")}


def _extract_compose_host_port(compose_yaml: str) -> int:
    m = re.search(r"-\s*[\"']?(?:\d+\.\d+\.\d+\.\d+:)?(\d{2,5}):\d{2,5}(?:/[a-z]+)?[\"']?", compose_yaml or "", re.IGNORECASE)
    if m:
        try:
            p = int(m.group(1))
            if 1 <= p <= 65535:
                return p
        except ValueError:
            pass
    return 0


def _extract_zip_bytes_to_dir(raw_bytes: bytes, app_dir: str) -> None:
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

    entries = [e for e in os.listdir(app_dir) if e != "__MACOSX"]
    if len(entries) == 1 and os.path.isdir(os.path.join(app_dir, entries[0])):
        nested = os.path.join(app_dir, entries[0])
        for child in os.listdir(nested):
            shutil.move(os.path.join(nested, child), os.path.join(app_dir, child))
        shutil.rmtree(nested, ignore_errors=True)


@router.post("/custom-compose")
async def deploy_custom_compose(
    req: CustomComposeRequest,
    _staff: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    clean_name = _sanitize_project_name(req.name)
    if not (req.compose_yaml or "").strip():
        raise HTTPException(status_code=400, detail="Compose YAML configuration cannot be empty.")

    task_id = TaskQueueManager.create_task(f"Deploy Custom Compose: {clean_name}", category="deploy")
    result = await DockerService.deploy_custom_compose(clean_name, req.compose_yaml, task_id=task_id)
    TaskQueueManager.complete_task(task_id, success=bool(result.get("success")), message=str(result.get("message") or ""))
    if not result.get("success"):
        raise HTTPException(status_code=400, detail=result.get("message") or "Docker Compose failed.")

    resolved_port = int(req.port or 0) or _extract_compose_host_port(req.compose_yaml)
    resolved_domain = (req.domain or "").strip() or (f"{clean_name}.localhost" if resolved_port > 0 else "")
    app_dir = os.path.join(settings.PROJECTS_DIR, clean_name)

    app_row = (await db.execute(select(DeployedApp).where(DeployedApp.name == clean_name))).scalar_one_or_none()
    if not app_row:
        app_row = DeployedApp(
            name=clean_name,
            template_name="custom-compose",
            status="running",
            port=resolved_port,
            container_id=f"crosspanel_{clean_name}",
            source_url="docker",
            domain=resolved_domain,
            runtime="Docker",
            deploy_method="Compose",
            webhook_token=f"cpdep_{secrets.token_hex(12)}",
            compose_content=req.compose_yaml,
            builds_count=1,
        )
        db.add(app_row)
    else:
        app_row.status = "running"
        app_row.template_name = app_row.template_name or "custom-compose"
        app_row.port = resolved_port or app_row.port
        app_row.container_id = f"crosspanel_{clean_name}"
        app_row.source_url = "docker"
        app_row.runtime = "Docker"
        app_row.deploy_method = "Compose"
        app_row.compose_content = req.compose_yaml
        app_row.builds_count = int(app_row.builds_count or 0) + 1
        app_row.updated_at = datetime.utcnow()
        if resolved_domain:
            app_row.domain = resolved_domain

    await db.commit()
    await db.refresh(app_row)
    if app_row.port and app_row.domain:
        await _sync_website_entry(db, app_row, app_dir)
        await db.commit()
    emit_sync_event("deployment", "deployed", project_name=app_row.name, domain=app_row.domain or "")
    return {"success": True, "message": result.get("message"), "app_id": app_row.id}


def _spawn_background_build(
    app_id: int,
    app_dir: str,
    trigger_method: str,
    task_id: str,
    do_git_sync: bool = False,
    fresh_clone: bool = False,
    explicit_runtime: Optional[str] = None,
) -> None:
    """Launch deployment clone/pull + build in the background so live logs stream immediately."""
    _ACTIVE_DEPLOY_TASKS[int(app_id)] = task_id

    async def _runner() -> None:
        try:
            async with AsyncSessionLocal() as bg_db:
                app_row = await bg_db.get(DeployedApp, app_id)
                if not app_row:
                    TaskQueueManager.complete_task(task_id, success=False, message="Deployment app record not found.")
                    return

                if do_git_sync and app_row.source_url and ("://" in app_row.source_url or app_row.source_url.endswith(".git")):
                    git_bin = PackageManagerService.find_binary(["git", "git.exe"])
                    if not git_bin:
                        TaskQueueManager.append_log(task_id, "[git] FAILED: git CLI is not installed on this host.")
                        app_row.status = "failed"
                        await bg_db.commit()
                        TaskQueueManager.complete_task(task_id, success=False, message="git CLI is not installed on this host.")
                        emit_sync_event("deployment", "deployed", project_name=app_row.name, domain=app_row.domain or "")
                        return

                    git_conn = await _resolve_git_connection(bg_db, app_row.git_connection_id, app_row.source_url)
                    raw_branch = (app_row.git_branch or "").strip()
                    use_default_branch = raw_branch.lower() in ("", "auto")
                    branch = "main" if use_default_branch else raw_branch
                    if fresh_clone or not os.path.isdir(os.path.join(app_dir, ".git")):
                        branch_label = "default branch" if use_default_branch else f"branch: {branch}"
                        TaskQueueManager.append_log(task_id, f"[git] Cloning {app_row.source_url} ({branch_label})...")
                        if os.path.isdir(app_dir):
                            _kill_pid(app_dir)
                            shutil.rmtree(app_dir, ignore_errors=True)
                        clone_cmd = (
                            [git_bin, "clone", "--depth", "1", app_row.source_url.strip(), app_dir]
                            if use_default_branch
                            else [git_bin, "clone", "--depth", "1", "-b", branch, app_row.source_url.strip(), app_dir]
                        )
                        res = await run_git_with_connection(
                            clone_cmd,
                            conn=git_conn,
                            timeout=180.0,
                        )
                        if res.get("stdout"):
                            TaskQueueManager.append_log(task_id, res["stdout"])
                        if res.get("stderr"):
                            TaskQueueManager.append_log(task_id, res["stderr"])
                        if not res.get("success"):
                            err_msg = res.get("stderr") or "Git clone failed"
                            app_row.status = "failed"
                            await bg_db.commit()
                            TaskQueueManager.complete_task(task_id, success=False, message=f"Git clone failed: {err_msg}")
                            emit_sync_event("deployment", "deployed", project_name=app_row.name, domain=app_row.domain or "")
                            return
                        if use_default_branch:
                            head_res = await PackageManagerService.run_exec([git_bin, "rev-parse", "--abbrev-ref", "HEAD"], cwd=app_dir, timeout=10.0)
                            resolved_br = (head_res.get("stdout") or "").strip()
                            if resolved_br and resolved_br != "HEAD":
                                app_row.git_branch = resolved_br
                                await bg_db.commit()
                        TaskQueueManager.append_log(task_id, "[git] ✓ Repository cloned")
                    else:
                        TaskQueueManager.append_log(task_id, f"[git] Fetching latest from origin/{branch}...")
                        f_res = await run_git_with_connection([git_bin, "fetch", "origin"], conn=git_conn, cwd=app_dir, timeout=90.0)
                        if f_res.get("stderr"):
                            TaskQueueManager.append_log(task_id, f_res["stderr"])
                        r_res = await run_git_with_connection([git_bin, "reset", "--hard", f"origin/{branch}"], conn=git_conn, cwd=app_dir, timeout=60.0)
                        if r_res.get("stdout"):
                            TaskQueueManager.append_log(task_id, r_res["stdout"])
                        if r_res.get("stderr"):
                            TaskQueueManager.append_log(task_id, r_res["stderr"])
                        TaskQueueManager.append_log(task_id, "[git] ✓ Repository synced")

                    work_dir_check = _safe_work_dir(app_dir, app_row.root_directory or "./")
                    if not explicit_runtime or explicit_runtime == "Static site":
                        fw_pre = detect_project_framework(work_dir_check)
                        if _is_flutter_project(work_dir_check) or _is_prebuilt_flutter_web(work_dir_check):
                            app_row.runtime = "Flutter Web"
                            if not app_row.output_directory or app_row.output_directory in ("./", "."):
                                app_row.output_directory = "build/web"
                            await bg_db.commit()
                        elif fw_pre.get("runtime") and fw_pre.get("runtime") != "Static site":
                            app_row.runtime = fw_pre["runtime"]
                            await bg_db.commit()
                        elif find_java_project(work_dir_check):
                            app_row.runtime = "Java"
                            await bg_db.commit()

                await _execute_deployment_build(bg_db, app_row, app_dir, trigger_method, task_id)
        except Exception as exc:
            TaskQueueManager.append_log(task_id, f"[error] Unexpected build exception: {exc}")
            try:
                async with AsyncSessionLocal() as err_db:
                    row = await err_db.get(DeployedApp, app_id)
                    if row:
                        row.status = "failed"
                        await err_db.commit()
            except Exception:
                pass
            TaskQueueManager.complete_task(task_id, success=False, message=f"Build crashed: {exc}")
            emit_sync_event("deployment", "deployed", project_name=str(app_id), domain="")
        finally:
            if _ACTIVE_DEPLOY_TASKS.get(int(app_id)) == task_id:
                _ACTIVE_DEPLOY_TASKS.pop(int(app_id), None)

    bg_task = asyncio.create_task(_runner())
    _BACKGROUND_BUILDS.add(bg_task)
    bg_task.add_done_callback(_BACKGROUND_BUILDS.discard)


@router.post("/git")
async def deploy_from_git(
    req: GitDeployRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    clean_name = _sanitize_project_name(req.name)
    sub_owner = await _check_sub_deployment_quota(db, current_user, clean_name, req.domain)
    mode = (req.mode or "native").lower()
    runtime = _infer_runtime("git-repo", mode, req.runtime)
    method = (req.deploy_method or "Git push").strip() or "Git push"
    try:
        app_dir = _resolve_new_app_dir(clean_name, req.storage_path)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    task_id = TaskQueueManager.create_task(f"Deploy {clean_name} ({method})", category="deploy")
    TaskQueueManager.append_log(task_id, f"Deploying '{clean_name}' via {method} ({runtime}, mode={mode})...")

    git_owner_email = current_user.email.lower() if _is_sub_account_user(current_user) else None
    git_conn = await _resolve_git_connection(db, req.git_connection_id, req.repo_url, owner_email=git_owner_email)

    if req.async_mode:
        if req.repo_url and req.repo_url.strip():
            git_bin = PackageManagerService.find_binary(["git", "git.exe"])
            if not git_bin:
                TaskQueueManager.complete_task(task_id, success=False, message="git CLI is not installed on this host.")
                raise HTTPException(status_code=400, detail="git CLI is not installed on this host.")
        else:
            os.makedirs(app_dir, exist_ok=True)
    elif req.repo_url and req.repo_url.strip():
        git_bin = PackageManagerService.find_binary(["git", "git.exe"])
        if not git_bin:
            TaskQueueManager.complete_task(task_id, success=False, message="git CLI is not installed on this host.")
            raise HTTPException(status_code=400, detail="git CLI is not installed on this host.")
        if os.path.isdir(app_dir):
            _kill_pid(app_dir)
            shutil.rmtree(app_dir, ignore_errors=True)
        req_branch = (req.branch or "").strip()
        clone_cmd = (
            [git_bin, "clone", "--depth", "1", req.repo_url.strip(), app_dir]
            if req_branch.lower() in ("", "auto")
            else [git_bin, "clone", "--depth", "1", "-b", req_branch, req.repo_url.strip(), app_dir]
        )
        res = await run_git_with_connection(
            clone_cmd,
            conn=git_conn,
            timeout=120.0,
        )
        if not res["success"]:
            TaskQueueManager.append_log(task_id, res.get("stderr") or "git clone failed")
            TaskQueueManager.complete_task(task_id, success=False, message=res.get("stderr") or "Git clone failed")
            raise HTTPException(status_code=400, detail=f"Git clone failed: {res['stderr']}")
    else:
        os.makedirs(app_dir, exist_ok=True)

    if not req.async_mode:
        work_dir_check = _safe_work_dir(app_dir, req.root_directory or "./")
        if not req.runtime or req.runtime == "Static site":
            fw_sync = detect_project_framework(work_dir_check)
            if _is_flutter_project(work_dir_check) or _is_prebuilt_flutter_web(work_dir_check):
                runtime = "Flutter Web"
            elif fw_sync.get("runtime") and fw_sync.get("runtime") != "Static site":
                runtime = fw_sync["runtime"]
            elif find_java_project(work_dir_check):
                runtime = "Java"
    out_dir_resolved = (req.output_directory or "").strip()
    if not out_dir_resolved or out_dir_resolved in ("./", "."):
        out_dir_resolved = "build/web" if _is_flutter_runtime(runtime) else "./"

    initial_env: Dict[str, str] = {}
    if req.env_vars:
        initial_env.update({str(k).strip(): str(v) for k, v in req.env_vars.items() if str(k).strip()})
    if req.env_text:
        initial_env.update(parse_env_text(req.env_text))

    git_branch_val = (req.branch or "").strip()
    if not git_branch_val and not req.async_mode and os.path.isdir(os.path.join(app_dir, ".git")):
        git_bin_br = PackageManagerService.find_binary(["git", "git.exe"])
        if git_bin_br:
            br_res = await PackageManagerService.run_exec([git_bin_br, "rev-parse", "--abbrev-ref", "HEAD"], cwd=app_dir, timeout=10.0)
            if (br_res.get("stdout") or "").strip():
                git_branch_val = br_res["stdout"].strip()

    app_row = (await db.execute(select(DeployedApp).where(DeployedApp.name == clean_name))).scalar_one_or_none()
    if not app_row:
        app_row = DeployedApp(
            name=clean_name,
            template_name="git-repo",
            status="building",
            port=req.port,
            container_id=f"{'crosspanel_' if mode == 'docker' else 'native:'}{clean_name}",
            source_url=req.repo_url.strip() if req.repo_url else mode,
            git_branch=git_branch_val,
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
        _set_app_dir_metadata(app_row, app_dir, req.storage_path)
        db.add(app_row)
        await db.commit()
        await db.refresh(app_row)
    else:
        app_row.status = "building"
        app_row.port = req.port
        app_row.source_url = req.repo_url.strip() if req.repo_url else app_row.source_url
        if git_branch_val:
            app_row.git_branch = git_branch_val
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
        if req.output_directory is not None:
            app_row.output_directory = out_dir_resolved
        if initial_env:
            merged_env = _parse_env_dict(app_row)
            merged_env.update(initial_env)
            _apply_production_env(app_row, merged_env)
        await db.commit()

    await _register_sub_deployment(db, sub_owner, app_row)

    if req.async_mode:
        _spawn_background_build(
            app_id=app_row.id,
            app_dir=app_dir,
            trigger_method=method,
            task_id=task_id,
            do_git_sync=bool(req.repo_url and req.repo_url.strip()),
            fresh_clone=True,
            explicit_runtime=req.runtime,
        )
        emit_sync_event("deployment", "building", project_name=app_row.name, domain=app_row.domain or "")
        is_docker = await DockerService.is_docker_running()
        return {
            "success": True,
            "building": True,
            "task_id": task_id,
            "message": f"Build started for {app_row.name} — streaming live logs...",
            "app": await _serialize_app(app_row, is_docker),
        }

    build_res = await _execute_deployment_build(db, app_row, app_dir, method, task_id)
    is_docker = await DockerService.is_docker_running()
    return {
        "success": build_res["success"],
        "building": False,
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
    async_mode: bool = Form(False),
    storage_path: str = Form(""),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    clean_name = _sanitize_project_name(name)
    sub_owner = await _check_sub_deployment_quota(db, current_user, clean_name, domain)
    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Uploaded ZIP file is empty.")

    try:
        app_dir = _resolve_new_app_dir(clean_name, storage_path or None)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    _extract_zip_bytes_to_dir(raw_bytes, app_dir)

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
    if resolved_runtime == "Static site":
        fw_zip = detect_project_framework(app_dir)
        if _is_flutter_project(app_dir) or _is_prebuilt_flutter_web(app_dir):
            resolved_runtime = "Flutter Web"
        elif fw_zip.get("runtime") and fw_zip.get("runtime") != "Static site":
            resolved_runtime = fw_zip["runtime"]
        elif find_java_project(app_dir):
            resolved_runtime = "Java"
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
        _set_app_dir_metadata(app_row, app_dir, storage_path or None)
        db.add(app_row)
        await db.commit()
        await db.refresh(app_row)
    else:
        app_row.status = "building"
        app_row.port = port
        app_row.source_url = f"zip:{file.filename or 'bundle.zip'}"
        app_row.runtime = resolved_runtime or app_row.runtime
        app_row.deploy_method = "Upload ZIP"
        if domain.strip():
            app_row.domain = domain.strip()
        if install_command.strip():
            app_row.install_command = install_command.strip()
        if build_command.strip():
            app_row.build_command = build_command.strip()
        if start_command.strip():
            app_row.start_command = start_command.strip()
        if resolved_output:
            app_row.output_directory = resolved_output
        if parsed_env:
            merged_env = _parse_env_dict(app_row)
            merged_env.update(parsed_env)
            _apply_production_env(app_row, merged_env)
        await db.commit()

    await _register_sub_deployment(db, sub_owner, app_row)

    if async_mode:
        _spawn_background_build(
            app_id=app_row.id,
            app_dir=app_dir,
            trigger_method="Upload ZIP",
            task_id=task_id,
            do_git_sync=False,
        )
        emit_sync_event("deployment", "building", project_name=app_row.name, domain=app_row.domain or "")
        is_docker = await DockerService.is_docker_running()
        return {
            "success": True,
            "building": True,
            "task_id": task_id,
            "message": f"Build started for {app_row.name} — streaming live logs...",
            "app": await _serialize_app(app_row, is_docker),
        }

    build_res = await _execute_deployment_build(db, app_row, app_dir, "Upload ZIP", task_id)
    is_docker = await DockerService.is_docker_running()
    return {
        "success": build_res["success"],
        "building": False,
        "task_id": task_id,
        "message": build_res["message"],
        "log": build_res["logs"],
        "record": build_res["record"],
        "app": await _serialize_app(app_row, is_docker),
    }


@router.post("/zip-url")
async def deploy_from_zip_url(
    req: ZipUrlDeployRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    import httpx

    zip_url = (req.zip_url or "").strip()
    parsed = urlparse(zip_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise HTTPException(status_code=400, detail="Enter a valid http:// or https:// ZIP archive URL.")

    clean_name = _sanitize_project_name(req.name)
    sub_owner = await _check_sub_deployment_quota(db, current_user, clean_name, req.domain)
    try:
        app_dir = _resolve_new_app_dir(clean_name, req.storage_path)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    try:
        async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
            resp = await client.get(zip_url)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to download ZIP archive: {exc}")

    if resp.status_code >= 400:
        raise HTTPException(status_code=502, detail=f"ZIP download returned HTTP {resp.status_code}.")
    raw_bytes = resp.content
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Downloaded ZIP archive is empty.")
    if len(raw_bytes) > 150 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="ZIP archive exceeds 150 MB limit.")

    _extract_zip_bytes_to_dir(raw_bytes, app_dir)

    clean_mode = (req.mode or "native").lower()
    resolved_runtime = (req.runtime or "Static site").strip() or "Static site"
    if resolved_runtime == "Static site":
        fw_zip = detect_project_framework(app_dir)
        if _is_flutter_project(app_dir) or _is_prebuilt_flutter_web(app_dir):
            resolved_runtime = "Flutter Web"
        elif fw_zip.get("runtime") and fw_zip.get("runtime") != "Static site":
            resolved_runtime = fw_zip["runtime"]
        elif find_java_project(app_dir):
            resolved_runtime = "Java"
    resolved_output = "build/web" if (_is_flutter_runtime(resolved_runtime) and _is_flutter_project(app_dir)) else "./"
    task_id = TaskQueueManager.create_task(f"Deploy ZIP URL {clean_name}", category="deploy")

    app_row = (await db.execute(select(DeployedApp).where(DeployedApp.name == clean_name))).scalar_one_or_none()
    if not app_row:
        app_row = DeployedApp(
            name=clean_name,
            template_name="zip-upload",
            status="building",
            port=req.port,
            container_id=f"{'crosspanel_' if clean_mode == 'docker' else 'native:'}{clean_name}",
            source_url=zip_url,
            git_branch="upload",
            domain=(req.domain or "").strip() or f"{clean_name}.localhost",
            runtime=resolved_runtime,
            runtime_version="stable" if _is_flutter_runtime(resolved_runtime) else "latest",
            deploy_method="Upload ZIP",
            output_directory=resolved_output,
            webhook_token=f"cpdep_{secrets.token_hex(12)}",
            builds_count=0,
            env_vars=json.dumps({}),
        )
        _set_app_dir_metadata(app_row, app_dir, req.storage_path)
        db.add(app_row)
        await db.commit()
        await db.refresh(app_row)
    else:
        app_row.status = "building"
        app_row.port = req.port
        app_row.source_url = zip_url
        app_row.runtime = resolved_runtime or app_row.runtime
        app_row.deploy_method = "Upload ZIP"
        app_row.output_directory = resolved_output
        if req.domain and req.domain.strip():
            app_row.domain = req.domain.strip()
        await db.commit()

    await _register_sub_deployment(db, sub_owner, app_row)

    if req.async_mode:
        _spawn_background_build(
            app_id=app_row.id,
            app_dir=app_dir,
            trigger_method="Upload ZIP",
            task_id=task_id,
            do_git_sync=False,
        )
        emit_sync_event("deployment", "building", project_name=app_row.name, domain=app_row.domain or "")
        is_docker = await DockerService.is_docker_running()
        return {
            "success": True,
            "building": True,
            "task_id": task_id,
            "message": f"Build started for {app_row.name} — streaming live logs...",
            "app": await _serialize_app(app_row, is_docker),
        }

    build_res = await _execute_deployment_build(db, app_row, app_dir, "Upload ZIP", task_id)
    is_docker = await DockerService.is_docker_running()
    return {
        "success": build_res["success"],
        "building": False,
        "task_id": task_id,
        "message": build_res["message"],
        "log": build_res["logs"],
        "record": build_res["record"],
        "app": await _serialize_app(app_row, is_docker),
    }


async def _redeploy_app_internal(db: AsyncSession, app_row: DeployedApp, trigger_method: str) -> Dict[str, Any]:
    task_id = TaskQueueManager.create_task(f"Redeploy {app_row.name} ({trigger_method})", category="deploy")
    app_dir = _get_app_dir(app_row)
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
async def redeploy_app(
    app_id: int,
    async_mode: bool = Query(False),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    app_row = await db.get(DeployedApp, app_id)
    if not app_row:
        raise HTTPException(status_code=404, detail="App not found")
    await _ensure_deploy_app_access(db, current_user, app_row)
    if async_mode:
        trigger_method = app_row.deploy_method or "Git push"
        task_id = TaskQueueManager.create_task(f"Redeploy {app_row.name} ({trigger_method})", category="deploy")
        app_dir = _get_app_dir(app_row)
        os.makedirs(app_dir, exist_ok=True)
        app_row.status = "building"
        await db.commit()
        await db.refresh(app_row)
        _spawn_background_build(
            app_id=app_row.id,
            app_dir=app_dir,
            trigger_method=trigger_method,
            task_id=task_id,
            do_git_sync=bool(app_row.source_url and ("://" in app_row.source_url or app_row.source_url.endswith(".git"))),
            fresh_clone=False,
        )
        emit_sync_event("deployment", "building", project_name=app_row.name, domain=app_row.domain or "")
        is_docker = await DockerService.is_docker_running()
        return {
            "success": True,
            "building": True,
            "task_id": task_id,
            "message": f"Redeploy started for {app_row.name} — streaming live logs...",
            "app": await _serialize_app(app_row, is_docker),
        }
    return await _redeploy_app_internal(db, app_row, app_row.deploy_method or "Git push")


@router.post("/apps/{app_id}/rotate-webhook")
async def rotate_deploy_webhook(
    app_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    app_row = await db.get(DeployedApp, app_id)
    if not app_row:
        raise HTTPException(status_code=404, detail="App not found")
    await _ensure_deploy_app_access(db, current_user, app_row)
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
async def update_app_settings(
    app_id: int,
    req: ProjectSettingsUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    app_row = await db.get(DeployedApp, app_id)
    if not app_row:
        raise HTTPException(status_code=404, detail="Project not found")
    await _ensure_deploy_app_access(db, current_user, app_row)

    old_name = app_row.name
    old_domain = (app_row.domain or "").strip()
    old_port = int(app_row.port or 0)
    mode = "native" if app_row.source_url == "native" or (app_row.container_id or "").startswith("native:") else "docker"

    if req.port is not None and int(req.port) != old_port and int(req.port) > 0:
        pcheck = _inspect_port(int(req.port))
        if not pcheck["available"]:
            raise HTTPException(status_code=409, detail=pcheck["hint"])

    if req.name is not None and req.name.strip() and req.name.strip() != app_row.name:
        new_name = _sanitize_project_name(req.name)
        dup_name = (await db.execute(select(DeployedApp).where(DeployedApp.name == new_name, DeployedApp.id != app_id))).scalar_one_or_none()
        if dup_name:
            raise HTTPException(status_code=400, detail=f"An application named '{new_name}' already exists.")
        if _is_sub_account_user(current_user):
            await check_project_name(db, await _get_sub_account_profile(db, current_user), new_name)
        old_dir = _get_app_dir(app_row)
        new_dir = os.path.join(os.path.dirname(old_dir), new_name)
        if os.path.isdir(old_dir) and not os.path.exists(new_dir):
            _kill_pid(old_dir)
            shutil.move(old_dir, new_dir)
            _set_app_dir_metadata(app_row, new_dir)
        app_row.name = new_name

    if req.domain is not None:
        if _is_sub_account_user(current_user) and req.domain.strip().lower() != old_domain.lower():
            await check_domain(db, await _get_sub_account_profile(db, current_user), req.domain)
        app_row.domain = req.domain.strip().lower()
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
    port_changed = False
    if req.port is not None and int(req.port) > 0:
        port_changed = int(req.port) != old_port
        app_row.port = int(req.port)

    extra = _parse_settings_json(app_row)
    for k in ("https", "redirectHttps", "engine", "websocket", "cpu", "memory", "instances", "healthPath", "restart"):
        val = getattr(req, k)
        if val is not None:
            extra[k] = val

    if req.variables is not None:
        extra["variables"] = [v.model_dump() for v in req.variables]
        prod_env = {v.name.strip(): v.value for v in req.variables if v.name.strip() and v.environment == "Production"}
        app_row.env_vars = json.dumps(prod_env)

    app_row.settings_json = json.dumps(extra)
    app_row.updated_at = datetime.utcnow()

    app_dir = _get_app_dir(app_row)
    os.makedirs(app_dir, exist_ok=True)
    work_dir = _safe_work_dir(app_dir, app_row.root_directory or "./")
    os.makedirs(work_dir, exist_ok=True)

    # Rewrite manifest/compose port bindings whenever port changes so restarts bind the new port
    new_port = int(app_row.port or 3000)
    if port_changed and old_port > 0:
        if mode == "native":
            manifest_path = os.path.join(app_dir, ".crosspanel_manifest.json")
            if os.path.isfile(manifest_path):
                try:
                    m_data = json.loads(open(manifest_path, "r", encoding="utf-8").read())
                    m_data["port"] = new_port
                    if isinstance(m_data.get("start_cmd"), list):
                        m_data["start_cmd"] = [
                            str(tok).replace(f":{old_port}", f":{new_port}") if f":{old_port}" in str(tok) else (str(new_port) if str(tok) == str(old_port) else tok)
                            for tok in m_data["start_cmd"]
                        ]
                    if isinstance(m_data.get("env"), dict):
                        for ek in ("PORT", "N8N_PORT"):
                            if ek in m_data["env"]:
                                m_data["env"][ek] = str(new_port)
                    with open(manifest_path, "w", encoding="utf-8") as mf:
                        json.dump(m_data, mf, indent=2)
                except Exception:
                    pass
            # Also update scaffold files if generated by CrossPanel one-click
            for fname in ("server.js", "app.py", "custom.ini"):
                fpath = os.path.join(app_dir, fname)
                if os.path.isfile(fpath):
                    try:
                        txt = open(fpath, "r", encoding="utf-8", errors="replace").read()
                        updated_txt = txt.replace(f"listen({old_port}", f"listen({new_port}").replace(f"port={old_port}", f"port={new_port}").replace(f"http_port = {old_port}", f"http_port = {new_port}")
                        if updated_txt != txt:
                            with open(fpath, "w", encoding="utf-8") as ff:
                                ff.write(updated_txt)
                    except Exception:
                        pass
        else:
            upd = await DockerService.update_compose_port(
                app_row.name,
                old_port,
                new_port,
                restart=(app_row.status == "running" or bool(req.restartNow)),
            )
            if upd.get("compose_yaml"):
                app_row.compose_content = upd["compose_yaml"]

    _sync_env_file(app_dir, work_dir, _parse_env_dict(app_row))
    site_row = await _sync_website_entry(db, app_row, app_dir, previous_name=old_name)
    if _is_sub_account_user(current_user):
        sub_profile = await _get_sub_account_profile(db, current_user)
        res_list = _parse_sub_resources(sub_profile)
        updated_res = False
        if old_name != app_row.name:
            res_list = [app_row.name if r == old_name else r for r in res_list]
            if app_row.name not in res_list:
                res_list.append(app_row.name)
            updated_res = True
        new_dom = (app_row.domain or "").strip()
        if new_dom and new_dom.lower() != old_domain.lower():
            if old_domain:
                res_list = [r for r in res_list if r.lower() != old_domain.lower()]
            if new_dom not in res_list:
                res_list.append(new_dom)
            updated_res = True
        if updated_res:
            sub_profile.resources = json.dumps(res_list)
    await db.commit()
    await db.refresh(app_row)
    if site_row:
        await db.refresh(site_row)

    if mode == "native" and (port_changed or bool(req.restartNow)) and app_row.status == "running":
        try:
            await control_app(app_id, "restart", current_user=current_user, db=db)
            await db.refresh(app_row)
        except HTTPException:
            raise
        except Exception:
            pass

    emit_sync_event("deployment", "settings_updated", project_name=app_row.name, domain=app_row.domain or "")

    is_docker = await DockerService.is_docker_running()
    return {
        "success": True,
        "message": f"Saved settings & website configuration for {app_row.name}.",
        "app": await _serialize_app(app_row, is_docker, website_row=site_row),
        "settings": _serialize_project_settings(app_row),
    }


@router.put("/apps/{app_id}/env")
async def update_app_env(
    app_id: int,
    req: ProjectEnvUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    app_row = await db.get(DeployedApp, app_id)
    if not app_row:
        raise HTTPException(status_code=404, detail="Project not found")
    await _ensure_deploy_app_access(db, current_user, app_row)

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

    app_dir = _get_app_dir(app_row)
    os.makedirs(app_dir, exist_ok=True)
    work_dir = _safe_work_dir(app_dir, app_row.root_directory or "./")
    os.makedirs(work_dir, exist_ok=True)
    _sync_env_file(app_dir, work_dir, _parse_env_dict(app_row))
    await _sync_website_entry(db, app_row, app_dir)

    await db.commit()
    await db.refresh(app_row)

    if req.restart and app_row.status == "running":
        await control_app(app_id, "restart", current_user=current_user, db=db)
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
async def control_app(
    app_id: int,
    action: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if action not in ("start", "stop", "restart"):
        raise HTTPException(status_code=400, detail="Unsupported action")
    app_row = await db.get(DeployedApp, app_id)
    if not app_row:
        raise HTTPException(status_code=404, detail="App not found")
    await _ensure_deploy_app_access(db, current_user, app_row)

    mode = "native" if app_row.source_url == "native" or (app_row.container_id or "").startswith("native:") else "docker"
    app_dir = _get_app_dir(app_row)

    if mode == "native":
        spec = _resolve_spec(app_row.template_name)
        manifest_file = os.path.join(app_dir, ".crosspanel_manifest.json")
        if spec["native_kind"] == "os_package" and not os.path.isfile(manifest_file):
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
                fw_info_ctrl = detect_project_framework(work_dir)
                env_map: Dict[str, str] = {}
                env_example_ctrl = os.path.join(work_dir, ".env.example")
                if os.path.isfile(env_example_ctrl):
                    try:
                        env_map.update(parse_env_text(open(env_example_ctrl, "r", encoding="utf-8", errors="replace").read()))
                    except Exception:
                        pass
                env_map.update({
                    **_parse_env_dict(app_row),
                    "PORT": str(p),
                    "HOST": "0.0.0.0",
                    "HOSTNAME": "0.0.0.0",
                })
                if fw_info_ctrl.get("framework") == "nuxt":
                    env_map.setdefault("NITRO_HOST", "0.0.0.0")
                    env_map.setdefault("NITRO_PORT", str(p))
                elif fw_info_ctrl.get("framework") == "django":
                    env_map.setdefault("DJANGO_ALLOWED_HOSTS", "*")
                if _is_dotnet_runtime(app_row.runtime or "") or _find_dotnet_csproj(work_dir) or _find_dotnet_entry_dll(work_dir, app_row.output_directory or "./"):
                    env_map.setdefault("ASPNETCORE_URLS", f"http://0.0.0.0:{p}")
                    env_map.setdefault("DOTNET_URLS", f"http://0.0.0.0:{p}")
                    env_map.setdefault("ASPNETCORE_ENVIRONMENT", "Production")
                fw_ctrl_name = fw_info_ctrl.get("framework") or ""
                fw_ctrl_sub = fw_info_ctrl.get("sub_framework") or ""
                if fw_ctrl_name == "gradio" or fw_ctrl_sub == "gradio":
                    env_map.setdefault("GRADIO_SERVER_NAME", "0.0.0.0")
                    env_map.setdefault("GRADIO_SERVER_PORT", str(p))
                elif fw_ctrl_name == "rust" or _is_rust_runtime(app_row.runtime or ""):
                    env_map.setdefault("ROCKET_ADDRESS", "0.0.0.0")
                    env_map.setdefault("ROCKET_PORT", str(p))
                elif fw_ctrl_name == "ruby" or (app_row.runtime or "").lower() == "ruby":
                    env_map.setdefault("RAILS_ENV", "production")
                    env_map.setdefault("RACK_ENV", "production")
                    env_map.setdefault("RAILS_SERVE_STATIC_FILES", "true")
                    env_map.setdefault("RAILS_LOG_TO_STDOUT", "true")
                elif fw_ctrl_name == "elixir" or _is_elixir_runtime(app_row.runtime or ""):
                    env_map.setdefault("MIX_ENV", "prod")
                    env_map.setdefault("PHX_SERVER", "true")
                    env_map.setdefault("PHX_HOST", app_row.domain or "localhost")
                if (
                    fw_ctrl_name in ("spring", "java", "quarkus", "micronaut", "ktor", "http4k", "kobweb", "vaadin", "helidon", "javalin", "vertx", "dropwizard", "jakarta", "grails", "play", "jhipster", "kotlin")
                    or fw_info_ctrl.get("runtime") in ("Java", "Kotlin")
                    or _is_java_runtime(app_row.runtime or "")
                    or _is_kotlin_runtime(app_row.runtime or "")
                ):
                    env_map["SERVER_PORT"] = str(p)
                    env_map["SERVER_ADDRESS"] = "0.0.0.0"
                    if fw_ctrl_name == "quarkus":
                        env_map["QUARKUS_HTTP_PORT"] = str(p)
                        env_map["QUARKUS_HTTP_HOST"] = "0.0.0.0"
                    elif fw_ctrl_name == "micronaut":
                        env_map["MICRONAUT_SERVER_PORT"] = str(p)
                        env_map["MICRONAUT_SERVER_HOST"] = "0.0.0.0"
                port_check = _inspect_port(p)
                if not port_check["available"]:
                    app_row.status = "failed"
                    await db.commit()
                    raise HTTPException(status_code=409, detail=port_check["hint"])
                manifest = os.path.join(app_dir, ".crosspanel_manifest.json")
                cmd: Any = []
                if os.path.isfile(manifest):
                    meta = json.loads(open(manifest, "r", encoding="utf-8").read())
                    if isinstance(meta.get("env"), dict):
                        for mk, mv in meta["env"].items():
                            env_map.setdefault(str(mk), str(mv))
                    if int(meta.get("port") or 0) == p and (not app_row.start_command or meta.get("start_command_str") == app_row.start_command):
                        cached_cmd_str = str(meta.get("start_command_str") or "")
                        _, is_worker_nitro, _ = _inspect_nitro_output(work_dir)
                        stale_direct_nitro = bool(
                            is_worker_nitro
                            and ".output" in cached_cmd_str
                            and ".crosspanel_nitro_worker.mjs" not in cached_cmd_str
                        )
                        if not stale_direct_nitro:
                            cmd = meta.get("start_cmd") or []
                if not cmd:
                    inferred = _infer_start_command(
                        work_dir,
                        app_row.runtime or "Node.js",
                        p,
                        app_row.start_command or "",
                        app_row.output_directory or "./",
                        app_dir=app_dir,
                        fw_info=fw_info_ctrl,
                    )
                    if inferred:
                        cmd = ["cmd", "/c", inferred] if os.name == "nt" else ["/bin/sh", "-c", inferred]
                        with open(manifest, "w", encoding="utf-8") as mf:
                            json.dump(
                                {
                                    "name": app_row.name,
                                    "runtime": app_row.runtime,
                                    "framework": fw_info_ctrl.get("framework", ""),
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
                    if os.path.isdir(os.path.join(work_dir, ".output", "server", "node_modules")):
                        _repair_nitro_server_output(work_dir)
                    started_ok = False
                    last_exit_code = None
                    last_err_full = ""
                    for _attempt in range(3):
                        with open(runtime_log, "wb") as out_fp:
                            proc = _spawn_shell_or_cmd(
                                cmd,
                                cwd=work_dir,
                                env=_build_runtime_env(env_map, work_dir=work_dir),
                                out_fp=out_fp,
                            )
                        with open(os.path.join(app_dir, ".crosspanel.pid"), "w", encoding="utf-8") as f:
                            f.write(str(proc.pid))
                        await asyncio.sleep(0.75)
                        exit_code = proc.poll()
                        if exit_code is None:
                            started_ok = True
                            break
                        _kill_pid(app_dir)
                        last_exit_code = exit_code
                        last_err_full = ""
                        try:
                            last_err_full = open(runtime_log, "r", encoding="utf-8", errors="replace").read().strip()
                        except Exception:
                            pass
                        if _repair_nitro_server_output(work_dir, error_output=last_err_full) <= 0:
                            break
                    if not started_ok:
                        err_tail = last_err_full.splitlines()[-1] if last_err_full else ""
                        app_row.status = "failed"
                        await db.commit()
                        raise HTTPException(
                            status_code=500,
                            detail=f"Process exited immediately (code {last_exit_code}): {err_tail or 'Check Logs for details.'}",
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
async def delete_app(
    app_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    app_row = await db.get(DeployedApp, app_id)
    if not app_row:
        raise HTTPException(status_code=404, detail="App not found")
    await _ensure_deploy_app_access(db, current_user, app_row)

    mode = "native" if app_row.source_url == "native" or (app_row.container_id or "").startswith("native:") else "docker"
    app_dir = _get_app_dir(app_row)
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
    await _unregister_sub_deployment(db, current_user, deleted_name, deleted_domain)
    emit_sync_event("deployment", "deleted", project_name=deleted_name, domain=deleted_domain)
    return {"success": True, "message": f"Application '{deleted_name}' removed cleanly."}


@router.get("/apps/{app_id}/logs")
async def get_app_logs(
    app_id: int,
    lines: int = 120,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    app_row = await db.get(DeployedApp, app_id)
    if not app_row:
        raise HTTPException(status_code=404, detail="App not found")
    await _ensure_deploy_app_access(db, current_user, app_row)

    chunks: List[str] = []
    app_dir = _get_app_dir(app_row)
    build_log = os.path.join(app_dir, "build.log")
    if os.path.isfile(build_log):
        chunks.append("── BUILD LOG ──\n" + "\n".join(open(build_log, "r", encoding="utf-8", errors="replace").read().splitlines()[-lines:]))

    log_file = os.path.join(app_dir, "runtime.log")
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
async def list_git_providers(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if _is_sub_account_user(current_user):
        conns = (
            await db.execute(
                select(GitConnection)
                .where(GitConnection.owner_email == current_user.email.lower())
                .order_by(GitConnection.updated_at.desc())
            )
        ).scalars().all()
        gh_oauth = await get_oauth_config(db, "github")
        gl_oauth = await get_oauth_config(db, "gitlab")
        return {
            "connections": [serialize_git_connection(c) for c in conns],
            "oauth": {"github": gh_oauth, "gitlab": gl_oauth},
            "cloud_importable": 0,
        }

    conns = (
        await db.execute(
            select(GitConnection)
            .where((GitConnection.owner_email == "") | (GitConnection.owner_email.is_(None)))
            .order_by(GitConnection.updated_at.desc())
        )
    ).scalars().all()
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
async def connect_git_provider(
    req: GitProviderConnectRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    owner_email = current_user.email.lower() if _is_sub_account_user(current_user) else ""
    conn = await upsert_git_connection(
        db,
        provider=req.provider,
        token=req.token,
        base_url=req.base_url,
        auth_method="pat",
        owner_email=owner_email,
    )
    return {
        "success": True,
        "message": f"Connected {conn.provider.title()} account @{conn.account_login}.",
        "connection": serialize_git_connection(conn),
    }


@router.post("/git-providers/import-cloud")
async def import_git_from_cloud(
    _staff: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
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
async def get_git_oauth_config(
    _staff: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    return {
        "github": await get_oauth_config(db, "github"),
        "gitlab": await get_oauth_config(db, "gitlab"),
    }


@router.put("/git-providers/oauth/config")
async def update_git_oauth_config(
    req: GitOAuthConfigRequest,
    _staff: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    if not req.client_id.strip():
        raise HTTPException(status_code=400, detail="OAuth Client ID is required.")
    cfg = await save_oauth_config(db, req.provider, req.client_id, req.client_secret, req.base_url)
    return {"success": True, "message": f"Saved {req.provider.title()} OAuth app settings.", "config": cfg}


@router.post("/git-providers/oauth/start")
async def start_git_oauth(
    req: GitOAuthStartRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    owner_email = current_user.email.lower() if _is_sub_account_user(current_user) else ""
    return await build_oauth_start_url(db, req.provider, req.redirect_origin, req.base_url, owner_email=owner_email)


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
async def verify_git_provider_connection(
    conn_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    conn = await db.get(GitConnection, conn_id)
    if not conn:
        raise HTTPException(status_code=404, detail="Git account connection not found")
    _ensure_git_conn_access(current_user, conn)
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
async def disconnect_git_provider(
    conn_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    conn = await db.get(GitConnection, conn_id)
    if not conn:
        raise HTTPException(status_code=404, detail="Git account connection not found")
    _ensure_git_conn_access(current_user, conn)
    apps = (await db.execute(select(DeployedApp).where(DeployedApp.git_connection_id == conn_id))).scalars().all()
    for a in apps:
        a.git_connection_id = None
    login = conn.account_login
    await db.delete(conn)
    await db.commit()
    return {"success": True, "message": f"Disconnected @{login}."}


@router.get("/git-providers/{conn_id}/repos")
async def get_git_provider_repos(
    conn_id: int,
    search: str = "",
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    conn = await db.get(GitConnection, conn_id)
    if not conn:
        raise HTTPException(status_code=404, detail="Git account connection not found")
    _ensure_git_conn_access(current_user, conn)
    return await list_provider_repos(conn, search=search)


@router.get("/git-providers/{conn_id}/branches")
async def get_git_repo_branches(
    conn_id: int,
    repo: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    conn = await db.get(GitConnection, conn_id)
    if not conn:
        raise HTTPException(status_code=404, detail="Git account connection not found")
    _ensure_git_conn_access(current_user, conn)
    return await list_repo_branches(conn, repo)


@router.get("/git-providers/{conn_id}/inspect")
async def inspect_git_provider_repo(
    conn_id: int,
    repo: str,
    branch: str = "",
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    conn = await db.get(GitConnection, conn_id)
    if not conn:
        raise HTTPException(status_code=404, detail="Git account connection not found")
    _ensure_git_conn_access(current_user, conn)
    return await inspect_repo_stack(conn, repo, branch=branch)


@router.get("/inspect-repo")
async def inspect_any_repo(
    repo: str,
    branch: str = "",
    git_connection_id: Optional[int] = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    owner_email = current_user.email.lower() if _is_sub_account_user(current_user) else None
    conn = await _resolve_git_connection(db, git_connection_id, repo, owner_email=owner_email)
    return await inspect_repo_stack(conn, repo, branch=branch)


@router.get("/tasks/{task_id}/logs")
async def get_deploy_task_logs(task_id: str, offset: int = Query(0, ge=0)):
    snap = TaskQueueManager.get_logs_since(task_id, offset=offset)
    if not snap:
        raise HTTPException(status_code=404, detail="Build task not found")
    return snap


@public_deploy_router.get("/tasks/{task_id}/stream")
async def stream_deploy_task_logs(task_id: str, token: str = "", offset: int = Query(0, ge=0), db: AsyncSession = Depends(get_db)):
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
        raise HTTPException(status_code=401, detail="Valid authentication token required for live build log stream.")

    initial = TaskQueueManager.get_logs_since(task_id, offset=offset)
    if not initial:
        raise HTTPException(status_code=404, detail="Build task not found")

    async def event_generator():
        cursor = offset
        idle_ticks = 0
        while True:
            snap = TaskQueueManager.get_logs_since(task_id, offset=cursor)
            if not snap:
                yield f"event: done\ndata: {json.dumps({'status': 'failed', 'offset': cursor})}\n\n"
                break
            if snap["lines"]:
                cursor = snap["offset"]
                idle_ticks = 0
                yield f"event: log\ndata: {json.dumps(snap)}\n\n"
            if snap["status"] in ("completed", "failed", "canceled"):
                # Flush any final lines appended concurrently
                final_snap = TaskQueueManager.get_logs_since(task_id, offset=cursor)
                if final_snap and final_snap["lines"]:
                    cursor = final_snap["offset"]
                    yield f"event: log\ndata: {json.dumps(final_snap)}\n\n"
                yield f"event: done\ndata: {json.dumps({'id': task_id, 'status': snap['status'], 'offset': cursor, 'finished_at': snap.get('finished_at')})}\n\n"
                break
            idle_ticks += 1
            if idle_ticks >= 100:
                idle_ticks = 0
                yield ": keepalive\n\n"
            await asyncio.sleep(0.15)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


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

    own = None
    if _is_sub_account_user(user):
        own = {r.lower() for r in _parse_sub_resources(await _get_sub_account_profile(db, user))}

    def visible(evt: Dict[str, Any]) -> Dict[str, Any]:
        """Sub-accounts still learn that something changed, but not another customer's names."""
        names = [str(evt.get(k) or "").lower() for k in ("project_name", "domain")] if evt else []
        if own is None or not evt or all(not n or n in own for n in names):
            return evt
        return {**evt, "project_name": "", "domain": ""}

    async def event_generator():
        q = subscribe_sync_events()
        try:
            yield f"event: sync\ndata: {json.dumps(visible(get_sync_state()['last_event']))}\n\n"
            while True:
                try:
                    evt = await asyncio.wait_for(q.get(), timeout=25.0)
                    yield f"event: sync\ndata: {json.dumps(visible(evt))}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            unsubscribe_sync_events(q)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


