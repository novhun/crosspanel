import io
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import time
import urllib.request
import zipfile
from datetime import datetime
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.core.config import settings
from app.db.database import get_db
from app.models.settings import DeployedApp, DeploymentRecord, Website
from app.services.docker_service import DockerService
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
    auto_deploy: Optional[bool] = True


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
    variables: List[DeployVariablePayload]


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
    out: Dict[str, str] = {}
    try:
        raw = json.loads(row.env_vars or "{}")
        if isinstance(raw, dict):
            for k, v in raw.items():
                if str(k).strip():
                    out[str(k).strip()] = str(v)
    except Exception:
        pass
    s = _parse_settings_json(row)
    variables = s.get("variables")
    if isinstance(variables, list):
        for var in variables:
            if isinstance(var, dict) and str(var.get("name") or "").strip():
                if (var.get("environment") or "Production") == "Production":
                    out[str(var["name"]).strip()] = str(var.get("value") or "")
    return out


def _sync_env_file(app_dir: str, work_dir: str, env_map: Dict[str, str]) -> None:
    lines = []
    for k, v in env_map.items():
        if "\n" in v or " " in v or "#" in v:
            safe_v = v.replace('"', '\\"')
            lines.append(f'{k}="{safe_v}"')
        else:
            lines.append(f"{k}={v}")
    content = "\n".join(lines) + ("\n" if lines else "")
    for d in {os.path.realpath(app_dir), os.path.realpath(work_dir)}:
        if os.path.isdir(d):
            try:
                with open(os.path.join(d, ".env"), "w", encoding="utf-8") as f:
                    f.write(content)
            except Exception:
                pass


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


def _infer_start_command(work_dir: str, runtime: str, port: int, explicit_start: str, output_dir: str = "./") -> str:
    if explicit_start and explicit_start.strip():
        return explicit_start.strip()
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
    out_target = os.path.join(work_dir, output_dir) if output_dir and output_dir != "./" else work_dir
    for cand in (out_target, os.path.join(work_dir, "dist"), os.path.join(work_dir, "build"), work_dir):
        if os.path.isfile(os.path.join(cand, "index.html")):
            return f'"{sys.executable}" -m http.server {port} --directory "{cand}"'
    if runtime.lower() == "static site":
        return f'"{sys.executable}" -m http.server {port} --directory "{work_dir}"'
    return ""


async def _run_shell_step(cmd: str, cwd: str, env_vars: Dict[str, str], log_lines: List[str], label: str, timeout: float = 180.0) -> bool:
    if not cmd or not cmd.strip():
        return True
    log_lines.append(f"[{label}] $ {cmd}")
    full_env = {**os.environ, **env_vars}
    shell_cmd = ["cmd", "/c", cmd] if os.name == "nt" else ["/bin/sh", "-c", cmd]
    proc_env = full_env
    try:
        res = await PackageManagerService.run_exec(shell_cmd, cwd=cwd, env=proc_env, timeout=timeout)
    except TypeError:
        res = await PackageManagerService.run_exec(shell_cmd, cwd=cwd, timeout=timeout)
    if res.get("stdout"):
        log_lines.extend(res["stdout"].splitlines()[-60:])
    if res.get("stderr"):
        log_lines.extend(res["stderr"].splitlines()[-60:])
    if not res.get("success"):
        log_lines.append(f"[{label}] FAILED (exit error)")
        return False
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
    return {
        "name": row.name,
        "domain": domain,
        "repo": row.source_url or "",
        "branch": row.git_branch or "main",
        "runtime": runtime,
        "version": row.runtime_version or ("latest" if runtime == "Docker" else "20"),
        "rootDirectory": row.root_directory or "./",
        "installCommand": row.install_command if row.install_command is not None else defaults["install"],
        "buildCommand": row.build_command if row.build_command is not None else defaults["build"],
        "startCommand": row.start_command if row.start_command is not None else defaults["start"],
        "outputDirectory": row.output_directory or "./",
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
        "settings": _serialize_project_settings(row),
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


async def _sync_website_entry(db: AsyncSession, app_row: DeployedApp, app_dir: str) -> None:
    domain = (app_row.domain or "").strip().lower()
    if not domain:
        return
    proj_settings = _serialize_project_settings(app_row)
    is_proxy = app_row.runtime != "Static site" and app_row.runtime != "PHP"
    target = f"http://127.0.0.1:{app_row.port or 3000}" if is_proxy else ""
    existing_by_app = (await db.execute(select(Website).where(Website.source_app == app_row.name))).scalar_one_or_none()
    existing_by_dom = (await db.execute(select(Website).where(Website.domain == domain))).scalar_one_or_none()
    site = existing_by_app or existing_by_dom
    if site:
        site.domain = domain
        site.root = app_dir
        site.port = str(app_row.port or 3000)
        site.runtime = app_row.runtime or site.runtime
        site.target = target or site.target
        site.active = app_row.status == "running"
        site.ssl = bool(proj_settings.get("https", site.ssl))
        site.redirect = bool(proj_settings.get("redirectHttps", site.redirect))
        site.source_app = app_row.name
    else:
        db.add(
            Website(
                domain=domain,
                project_type="Proxy Project" if is_proxy else "Website",
                root=app_dir,
                runtime=app_row.runtime or "Node.js",
                engine="Nginx",
                mode="Docker" if (app_row.container_id or "").startswith("crosspanel_") else "Native",
                port=str(app_row.port or 3000),
                target=target,
                ssl=bool(proj_settings.get("https", False)),
                redirect=bool(proj_settings.get("redirectHttps", False)),
                active=(app_row.status == "running"),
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

    env_map = _parse_env_dict(app_row)
    env_map["PORT"] = str(port)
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
                    r_res = await DockerService.run_cmd(["docker", "run", "-d", "--name", cname, "-p", f"{port}:{port}", img], cwd=work_dir, timeout=60.0)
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
            start_cmd_str = _infer_start_command(
                work_dir,
                app_row.runtime or "Node.js",
                port,
                app_row.start_command or "",
                app_row.output_directory or "./",
            )
            _kill_pid(app_dir)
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
                log_lines.append(f"[start] Launching {start_cmd_str} in {work_dir}")
                out_fp = open(runtime_log_path, "ab")
                proc = subprocess.Popen(
                    shell_cmd,
                    cwd=work_dir,
                    env={**os.environ, **env_map},
                    stdout=out_fp,
                    stderr=out_fp,
                    start_new_session=True,
                )
                with open(os.path.join(app_dir, ".crosspanel.pid"), "w", encoding="utf-8") as pf:
                    pf.write(str(proc.pid))
                log_lines.append(f"[start] Process spawned PID {proc.pid} on port {port}")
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
    summary = f"{'Deployed' if build_ok else 'Deployment failed for'} {app_row.name} ({duration_ms} ms)"
    TaskQueueManager.complete_task(task_id, success=build_ok, message=summary)

    return {"success": build_ok, "message": summary, "record": _serialize_record(rec), "logs": "\n".join(log_lines)}


async def _detect_app_status(spec: Dict[str, Any]) -> Dict[str, Any]:
    slug = spec["slug"]
    native_kind = spec["native_kind"]
    native_installed = False
    native_running = False
    native_version = ""
    install_cmd = ""
    uninstall_cmd = ""

    if native_kind == "os_package":
        info = await PackageManagerService.detect_package(spec["pkg_key"])
        native_installed = bool(info.get("installed"))
        native_running = bool(info.get("is_active"))
        native_version = info.get("version") or ""
        install_cmd = info.get("install_command") or ""
        uninstall_cmd = info.get("uninstall_command") or ""
    else:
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

    docker_available = await DockerService.is_docker_running()
    docker_installed = False
    docker_running = False
    if docker_available:
        d_info = await DockerService.get_service_container_info(slug)
        if d_info.get("installed"):
            docker_installed = True
            docker_running = bool(d_info.get("is_active"))
        else:
            containers = await DockerService.list_containers()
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
        "os_type": get_os_type(),
    }


async def _install_native_app(spec: Dict[str, Any], instance_name: str, port: int, version: str) -> Dict[str, Any]:
    kind = spec["native_kind"]
    slug = spec["slug"]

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


@router.get("/catalog")
async def get_catalog_status():
    results = []
    for app_name, spec in APP_CATALOG_SPECS.items():
        results.append(await _detect_app_status({"name": app_name, **spec}))
    return results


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

    if req.repo_url and req.repo_url.strip():
        git_bin = PackageManagerService.find_binary(["git", "git.exe"])
        if not git_bin:
            TaskQueueManager.complete_task(task_id, success=False, message="git CLI is not installed on this host.")
            raise HTTPException(status_code=400, detail="git CLI is not installed on this host.")
        if os.path.isdir(app_dir):
            _kill_pid(app_dir)
            shutil.rmtree(app_dir, ignore_errors=True)
        res = await PackageManagerService.run_exec(
            [git_bin, "clone", "--depth", "1", "-b", req.branch, req.repo_url.strip(), app_dir],
            timeout=120.0,
        )
        if not res["success"]:
            TaskQueueManager.append_log(task_id, res.get("stderr") or "git clone failed")
            TaskQueueManager.complete_task(task_id, success=False, message=res.get("stderr") or "Git clone failed")
            raise HTTPException(status_code=400, detail=f"Git clone failed: {res['stderr']}")
    else:
        os.makedirs(app_dir, exist_ok=True)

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
            runtime_version=(req.runtime_version or ("latest" if mode == "docker" else "20")).strip(),
            deploy_method=method,
            install_command=(req.install_command or "").strip(),
            build_command=(req.build_command or "").strip(),
            start_command=(req.start_command or "").strip(),
            output_directory=(req.output_directory or "./").strip(),
            root_directory=(req.root_directory or "./").strip(),
            webhook_token=f"cpdep_{secrets.token_hex(12)}",
            auto_deploy=bool(req.auto_deploy if req.auto_deploy is not None else True),
            builds_count=0,
            env_vars=json.dumps(req.env_vars or {}),
        )
        db.add(app_row)
        await db.commit()
        await db.refresh(app_row)
    else:
        app_row.port = req.port
        app_row.source_url = req.repo_url.strip() if req.repo_url else app_row.source_url
        app_row.git_branch = req.branch.strip() or "main"
        app_row.runtime = runtime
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
        if req.env_vars:
            merged_env = _parse_env_dict(app_row)
            merged_env.update(req.env_vars)
            app_row.env_vars = json.dumps(merged_env)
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

    try:
        parsed_env = json.loads(env_vars or "{}")
        if not isinstance(parsed_env, dict):
            parsed_env = {}
    except Exception:
        parsed_env = {}

    clean_mode = mode.lower() if mode else "native"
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
            runtime=runtime or "Static site",
            runtime_version=runtime_version or "latest",
            deploy_method="Upload ZIP",
            install_command=install_command.strip(),
            build_command=build_command.strip(),
            start_command=start_command.strip(),
            webhook_token=f"cpdep_{secrets.token_hex(12)}",
            builds_count=0,
            env_vars=json.dumps({str(k): str(v) for k, v in parsed_env.items()}),
        )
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
            if os.path.isdir(os.path.join(app_dir, ".git")):
                TaskQueueManager.append_log(task_id, f"Pulling latest from {app_row.git_branch or 'main'}...")
                await PackageManagerService.run_exec([git_bin, "fetch", "origin"], cwd=app_dir, timeout=60.0)
                await PackageManagerService.run_exec([git_bin, "reset", "--hard", f"origin/{app_row.git_branch or 'main'}"], cwd=app_dir, timeout=60.0)
            else:
                await PackageManagerService.run_exec(
                    [git_bin, "clone", "--depth", "1", "-b", app_row.git_branch or "main", app_row.source_url, app_dir],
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
    extra["variables"] = [v.model_dump() for v in req.variables]
    app_row.settings_json = json.dumps(extra)
    prod_env = {v.name.strip(): v.value for v in req.variables if v.name.strip() and v.environment == "Production"}
    app_row.env_vars = json.dumps(prod_env)
    app_row.updated_at = datetime.utcnow()

    app_dir = os.path.join(settings.PROJECTS_DIR, app_row.name)
    if os.path.isdir(app_dir):
        work_dir = _safe_work_dir(app_dir, app_row.root_directory or "./")
        _sync_env_file(app_dir, work_dir, _parse_env_dict(app_row))

    await db.commit()
    await db.refresh(app_row)
    return {
        "success": True,
        "message": f"Updated {len(req.variables)} environment variables for {app_row.name}.",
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
            if action in ("start", "restart"):
                work_dir = _safe_work_dir(app_dir, app_row.root_directory or "./")
                os.makedirs(work_dir, exist_ok=True)
                env_map = {**_parse_env_dict(app_row), "PORT": str(app_row.port or 3000)}
                manifest = os.path.join(app_dir, ".crosspanel_manifest.json")
                cmd: Any = []
                if os.path.isfile(manifest):
                    meta = json.loads(open(manifest, "r", encoding="utf-8").read())
                    cmd = meta.get("start_cmd") or []
                if not cmd:
                    inferred = _infer_start_command(
                        work_dir,
                        app_row.runtime or "Node.js",
                        int(app_row.port or 3000),
                        app_row.start_command or "",
                        app_row.output_directory or "./",
                    )
                    if inferred:
                        cmd = ["cmd", "/c", inferred] if os.name == "nt" else ["/bin/sh", "-c", inferred]
                if cmd:
                    out_fp = open(os.path.join(app_dir, "runtime.log"), "ab")
                    proc = subprocess.Popen(cmd, cwd=work_dir, env={**os.environ, **env_map}, stdout=out_fp, stderr=out_fp, start_new_session=True)
                    with open(os.path.join(app_dir, ".crosspanel.pid"), "w", encoding="utf-8") as f:
                        f.write(str(proc.pid))
        app_row.status = "stopped" if action == "stop" else "running"
        await _sync_website_entry(db, app_row, app_dir)
        await db.commit()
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
    await db.delete(app_row)
    await db.commit()
    return {"success": True, "message": f"Application '{app_row.name}' removed cleanly."}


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
