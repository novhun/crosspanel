import json
import os
import platform
import re
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.request
import zipfile
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.controllers.auth_controller import get_current_user, require_admin, require_staff
from app.core.config import settings
from app.db.database import get_db
from app.models.settings import DeployedApp, SSLCertificate, SubAccount, Website
from app.models.user import User
from app.services.env_sync_service import (
    emit_sync_event,
    extract_app_env_dict,
    format_env_text,
    sync_website_to_deployed_app,
)
from app.services.package_manager import PackageManagerService
from app.services.sub_account_guard import check_domain, check_site_root

router = APIRouter(prefix="/websites", tags=["Website Management"])

WEBSITE_APP_SLUGS = {
    "wordpress": {"runtime": "PHP 8.3", "index": "index.php", "project_type": "Website"},
    "laravel": {"runtime": "PHP 8.3", "index": "index.php", "project_type": "Website"},
    "react": {"runtime": "Node.js 22", "index": "index.html", "project_type": "Proxy Project"},
    "nextjs": {"runtime": "Node.js 22", "index": "index.html", "project_type": "Proxy Project"},
    "vuejs": {"runtime": "Node.js 22", "index": "index.html", "project_type": "Proxy Project"},
    "nodejs": {"runtime": "Node.js 22", "index": "server.js", "project_type": "Proxy Project"},
    "express": {"runtime": "Node.js 22", "index": "server.js", "project_type": "Proxy Project"},
    "tailwind": {"runtime": "Node.js 22", "index": "index.html", "project_type": "Proxy Project"},
    "fastapi": {"runtime": "Python 3.12", "index": "main.py", "project_type": "Proxy Project"},
    "django": {"runtime": "Python 3.12", "index": "manage.py", "project_type": "Proxy Project"},
    "flask": {"runtime": "Python 3.12", "index": "app.py", "project_type": "Proxy Project"},
    "nestjs": {"runtime": "Node.js 22", "index": "main.js", "project_type": "Proxy Project"},
    "svelte": {"runtime": "Node.js 22", "index": "index.html", "project_type": "Proxy Project"},
    "spring": {"runtime": "Java 21", "index": "index.html", "project_type": "Proxy Project"},
    "nginx": {"runtime": "Static", "index": "index.html", "project_type": "Website"},
    "flutter": {"runtime": "Flutter Web", "index": "index.html", "project_type": "Website"},
    "flutter-web": {"runtime": "Flutter Web", "index": "index.html", "project_type": "Website"},
    "ghost": {"runtime": "Node.js 22", "index": "index.js", "project_type": "Proxy Project"},
    "phpmyadmin": {"runtime": "PHP 8.3", "index": "index.php", "project_type": "Proxy Project"},
    "supabase": {"runtime": "PostgreSQL · Web", "index": "index.html", "project_type": "Proxy Project"},
    "grafana": {"runtime": "Web Tool", "index": "index.html", "project_type": "Proxy Project"},
    "prometheus": {"runtime": "Web Tool", "index": "index.html", "project_type": "Proxy Project"},
    "minio": {"runtime": "Web Tool", "index": "index.html", "project_type": "Proxy Project"},
    "gitea": {"runtime": "Go · Web Tool", "index": "index.html", "project_type": "Proxy Project"},
    "n8n": {"runtime": "Node.js · Web Tool", "index": "index.html", "project_type": "Proxy Project"},
    "portainer": {"runtime": "Docker · Web Tool", "index": "index.html", "project_type": "Proxy Project"},
    "uptime-kuma": {"runtime": "Node.js · Web Tool", "index": "index.html", "project_type": "Proxy Project"},
    "custom": {"runtime": "Static", "index": "index.html", "project_type": "Proxy Project"},
}

PROGRAM_ONLY_SLUGS = {
    "nodejs",
    "nginx",
    "flutter",
    "python",
    "php-fpm",
    "golang",
    "rust",
    "dotnet",
    "java",
    "ruby",
    "bun",
    "deno",
    "postgresql",
    "postgres",
    "mysql",
    "mariadb",
    "redis",
    "mongodb",
    "sqlite",
    "memcached",
    "rabbitmq",
    "apache",
    "caddy",
    "traefik",
    "docker",
    "git",
    "cloudflared",
    "pm2",
    "ffmpeg",
    "supervisor",
}


class WebsitePayload(BaseModel):
    domain: str
    projectType: str = "Website"
    root: str = "/var/www/"
    runtime: str = "Static"
    engine: str = "Nginx"
    mode: str = "Native"
    port: str = "80"
    target: str = ""
    proxyPath: str = "/"
    host: str = ""
    websocket: bool = True
    timeout: str = "60"
    ssl: bool = False
    redirect: bool = False
    index: str = "index.html"
    notes: str = ""
    active: bool = True
    envEnabled: bool = False
    envContent: str = ""
    envVars: str = ""
    database: str = "None"
    serverConfigs: Dict[str, str] = {}
    sourceApp: Optional[str] = None


def _read_env_file(root: str, fallback: str) -> str:
    env_path = os.path.join(root, ".env") if root else ""
    if env_path and os.path.isfile(env_path):
        try:
            with open(env_path, "r", encoding="utf-8", errors="replace") as f:
                return f.read()
        except Exception:
            pass
    return fallback


def _write_env_file(root: str, enabled: bool, content: str):
    if not enabled or not root or not os.path.isdir(root):
        return
    try:
        with open(os.path.join(root, ".env"), "w", encoding="utf-8") as f:
            f.write(content)
    except Exception:
        pass


def _is_wordpress_site(row: Website) -> bool:
    root = row.root or ""
    if root and os.path.isdir(root):
        if any(os.path.exists(os.path.join(root, marker)) for marker in ("wp-config.php", "wp-config-sample.php", "wp-content", "wp-includes")):
            return True
    haystack = f"{row.domain} {row.source_app or ''} {row.notes or ''}".lower()
    return "wordpress" in haystack


def _resolve_ssl_cert_paths(root: str, domain: str) -> Tuple[Optional[str], Optional[str]]:
    candidates: List[Tuple[str, str]] = []
    if domain:
        candidates.append((
            f"/etc/letsencrypt/live/{domain}/fullchain.pem",
            f"/etc/letsencrypt/live/{domain}/privkey.pem",
        ))
        if root:
            candidates.append((
                os.path.join(root, ".ssl", f"{domain}.crt"),
                os.path.join(root, ".ssl", f"{domain}.key"),
            ))
    for cert_path, key_path in candidates:
        if os.path.isfile(cert_path) and os.path.isfile(key_path):
            return cert_path, key_path
    return None, None


def _match_storage_volume(root_path: str, volumes: Optional[List[Dict[str, Any]]]) -> Optional[Dict[str, Any]]:
    if not root_path or not volumes:
        return None
    norm = root_path.replace("\\", "/").rstrip("/")
    is_win = os.name == "nt"
    cmp_root = norm.lower() if is_win else norm
    best: Optional[Dict[str, Any]] = None
    best_len = -1
    for v in volumes:
        mp = str(v.get("mountpoint") or "").replace("\\", "/")
        if not mp or not v.get("mounted"):
            continue
        cmp_mp = mp.lower() if is_win else mp
        prefix = cmp_mp if cmp_mp.endswith("/") else cmp_mp + "/"
        if cmp_root == cmp_mp.rstrip("/") or cmp_root == cmp_mp or cmp_root.startswith(prefix):
            if len(cmp_mp) > best_len:
                best_len = len(cmp_mp)
                best = {
                    "label": v.get("label") or mp,
                    "mountpoint": mp,
                    "device": v.get("device") or "",
                    "filesystem": v.get("filesystem") or "",
                    "is_external": bool(v.get("is_external")),
                    "transport": v.get("transport") or "",
                    "free_formatted": v.get("free_formatted") or "",
                    "total_formatted": v.get("total_formatted") or "",
                    "online": os.path.isdir(root_path) if root_path else True,
                }
    return best


def _serialize_website(row: Website, volumes: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    try:
        server_configs = json.loads(row.server_configs or "{}")
    except Exception:
        server_configs = {}
    env_text = _read_env_file(row.root or "", row.env_vars or "")
    ssl_cert_path, ssl_key_path = _resolve_ssl_cert_paths(row.root or "", row.domain or "")
    return {
        "id": row.id,
        "domain": row.domain,
        "projectType": row.project_type or "Website",
        "root": row.root or "/var/www/",
        "runtime": row.runtime or "Static",
        "engine": row.engine or "Nginx",
        "mode": "Docker" if (row.mode or "").lower() == "docker" else "Native",
        "port": row.port or "80",
        "target": row.target or "",
        "proxyPath": row.proxy_path or "/",
        "host": row.host or "",
        "websocket": bool(row.websocket),
        "timeout": row.timeout or "60",
        "ssl": bool(row.ssl),
        "redirect": bool(row.redirect),
        "index": row.index or "index.html",
        "notes": row.notes or "",
        "active": bool(row.active),
        "envEnabled": bool(row.env_enabled),
        "envContent": env_text,
        "envVars": env_text,
        "database": row.database or "None",
        "serverConfigs": server_configs if isinstance(server_configs, dict) else {},
        "sourceApp": row.source_app,
        "isWordPress": _is_wordpress_site(row),
        "sslCertPath": ssl_cert_path,
        "sslKeyPath": ssl_key_path,
        "storageVolume": _match_storage_volume(row.root or "", volumes),
    }


def is_website_app(slug: str) -> bool:
    return (slug or "").lower() in WEBSITE_APP_SLUGS


async def ensure_website_for_app(
    db: AsyncSession,
    app_name: str,
    slug: str,
    mode: str,
    port: int,
    app_dir: Optional[str] = None,
    active: bool = True,
    domain: Optional[str] = None,
    engine: Optional[str] = None,
    ssl: Optional[bool] = None,
    redirect: Optional[bool] = None,
    websocket: Optional[bool] = None,
    project_type: Optional[str] = None,
    force: bool = False,
) -> Optional[Website]:
    slug_low = (slug or "").lower()
    if not force and slug_low not in WEBSITE_APP_SLUGS:
        return None

    meta = WEBSITE_APP_SLUGS.get(slug_low) or {"runtime": "Web Tool", "index": "index.html", "project_type": "Proxy Project"}
    clean_slug = re.sub(r"[^a-z0-9-]+", "-", app_name.lower().replace("_", "-").replace(" ", "-")).strip("-") or "app"
    app_q = await db.execute(select(DeployedApp).where(DeployedApp.name == app_name))
    linked_app = app_q.scalar_one_or_none()
    explicit_dom = (domain or "").strip().lower()
    linked_dom = (linked_app.domain or "").strip().lower() if linked_app else ""
    final_domain = explicit_dom or linked_dom or f"{clean_slug}.localhost"
    linked_custom_dir = ""
    if linked_app and linked_app.settings_json:
        try:
            linked_custom_dir = str(json.loads(linked_app.settings_json or "{}").get("app_dir") or "").strip()
        except Exception:
            linked_custom_dir = ""
    doc_root = (app_dir or linked_custom_dir or os.path.join(settings.PROJECTS_DIR, app_name)).replace("\\", "/")
    mode_label = "Docker" if (mode or "").lower() == "docker" else "Native"
    resolved_engine = (engine or "Nginx").strip() or "Nginx"
    resolved_type = project_type or meta.get("project_type") or "Proxy Project"

    q = await db.execute(
        select(Website).where((Website.source_app == app_name) | (Website.domain == final_domain))
    )
    env_text = ""
    if linked_app:
        prod_env, _ = extract_app_env_dict(linked_app)
        env_text = format_env_text(prod_env)
    env_enabled = bool(env_text.strip())

    row = q.scalars().first()
    if row:
        if explicit_dom and row.domain != explicit_dom:
            conflict = (await db.execute(select(Website).where(Website.domain == explicit_dom, Website.id != row.id))).scalar_one_or_none()
            if not conflict:
                row.domain = explicit_dom
                row.host = explicit_dom
        row.active = active
        row.mode = mode_label
        row.port = str(port)
        row.root = doc_root
        row.target = f"http://127.0.0.1:{port}"
        row.source_app = app_name
        if engine:
            row.engine = resolved_engine
        if ssl is not None:
            row.ssl = bool(ssl)
        if redirect is not None:
            row.redirect = bool(row.ssl and redirect)
        if websocket is not None:
            row.websocket = bool(websocket)
        if env_enabled and not row.env_enabled:
            row.env_enabled = True
            row.env_vars = env_text
    else:
        ssl_val = bool(ssl) if ssl is not None else False
        row = Website(
            domain=final_domain,
            project_type=resolved_type,
            root=doc_root,
            runtime=meta["runtime"],
            engine=resolved_engine,
            mode=mode_label,
            port=str(port),
            target=f"http://127.0.0.1:{port}",
            proxy_path="/",
            host=final_domain,
            websocket=True if websocket is None else bool(websocket),
            timeout="60",
            ssl=ssl_val,
            redirect=bool(ssl_val and redirect),
            index=meta["index"],
            notes=f"Managed web application: {app_name} ({mode_label})",
            active=active,
            env_enabled=env_enabled,
            env_vars=env_text,
            database="None",
            server_configs="{}",
            source_app=app_name,
        )
        db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


@router.get("")
async def list_websites(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> List[Dict[str, Any]]:
    # Auto-sync any installed web apps / web tools from deployed_apps that aren't yet in websites
    apps_q = await db.execute(select(DeployedApp))
    for app_row in apps_q.scalars().all():
        tpl = (app_row.template_name or "").lower()
        # Do not auto-create websites for bare OS program/runtime installs without a custom domain
        is_bare_program = tpl in PROGRAM_ONLY_SLUGS and (app_row.deploy_method or "") == "One-Click" and not (app_row.domain or "").strip()
        if is_website_app(tpl) and not is_bare_program:
            mode_val = "docker" if (app_row.source_url or "").lower() == "docker" else "native"
            await ensure_website_for_app(
                db=db,
                app_name=app_row.name,
                slug=tpl,
                mode=mode_val,
                port=app_row.port or 80,
                active=(app_row.status == "running"),
                domain=(app_row.domain or "").strip() or None,
            )

    res = await db.execute(select(Website).order_by(Website.id.desc()))
    sites = res.scalars().all()
    if _is_sub_account_user(current_user):
        sub_q = await db.execute(select(SubAccount).where(SubAccount.email == current_user.email.lower()))
        sub = sub_q.scalar_one_or_none()
        allowed = _parse_sub_resources(sub)
        allowed_set = set(allowed)
        allowed_lower = {r.lower() for r in allowed}
        sites = [
            s for s in sites
            if (s.domain or "").strip().lower() in allowed_lower
            or (s.source_app and s.source_app in allowed_set)
        ]
    volumes: Optional[List[Dict[str, Any]]] = None
    if not _is_sub_account_user(current_user):
        try:
            from app.services.storage_service import StorageService
            volumes = StorageService.list_mounted_volumes()
        except Exception:
            volumes = None
    return [_serialize_website(r, volumes=volumes) for r in sites]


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


async def _get_sub_account_profile(db: AsyncSession, user: User) -> SubAccount:
    acc = (
        await db.execute(select(SubAccount).where(SubAccount.email == user.email.lower()))
    ).scalar_one_or_none()
    if not acc:
        raise HTTPException(status_code=403, detail="Sub-account profile not found for this user.")
    if not acc.enabled:
        raise HTTPException(status_code=403, detail="This sub-account is currently suspended.")
    return acc


async def _ensure_site_access(db: AsyncSession, user: User, domain: str):
    if _is_sub_account_user(user):
        sub = await _get_sub_account_profile(db, user)
        allowed_lower = {r.lower() for r in _parse_sub_resources(sub)}
        if (domain or "").strip().lower() not in allowed_lower:
            raise HTTPException(status_code=403, detail="You do not have access to this website.")


async def _check_sub_website_quota(
    db: AsyncSession,
    user: User,
    source_app: Optional[str] = None,
) -> Optional[SubAccount]:
    if not _is_sub_account_user(user):
        return None
    sub = await _get_sub_account_profile(db, user)
    allowed = _parse_sub_resources(sub)
    allowed_set = set(allowed)
    allowed_lower = {r.lower() for r in allowed}
    if source_app and source_app not in allowed_set:
        raise HTTPException(
            status_code=403,
            detail=f"You do not have access to deployment '{source_app}'.",
        )
    all_sites = (await db.execute(select(Website))).scalars().all()
    used = sum(1 for s in all_sites if (s.domain or "").strip().lower() in allowed_lower)
    limit = max(0, int(sub.sites if sub.sites is not None else 2))
    if used >= limit:
        raise HTTPException(
            status_code=403,
            detail=f"Website quota limit reached ({used} / {limit}). Contact your administrator to increase your website quota.",
        )
    return sub


async def _register_sub_website(db: AsyncSession, sub: Optional[SubAccount], domain: str) -> None:
    if sub is None or not domain:
        return
    resources = _parse_sub_resources(sub)
    if domain.lower() not in {r.lower() for r in resources}:
        resources.append(domain)
        sub.resources = json.dumps(resources)
        await db.commit()


async def _rename_sub_website(db: AsyncSession, user: User, old_domain: str, new_domain: str) -> None:
    if not _is_sub_account_user(user) or not new_domain or old_domain.lower() == new_domain.lower():
        return
    sub = (
        await db.execute(select(SubAccount).where(SubAccount.email == user.email.lower()))
    ).scalar_one_or_none()
    if not sub:
        return
    resources = _parse_sub_resources(sub)
    next_res = [r for r in resources if r.lower() != old_domain.lower()]
    if new_domain.lower() not in {r.lower() for r in next_res}:
        next_res.append(new_domain)
    sub.resources = json.dumps(next_res)
    await db.commit()


async def _unregister_sub_website(db: AsyncSession, user: User, domain: str) -> None:
    if not _is_sub_account_user(user) or not domain:
        return
    sub = (
        await db.execute(select(SubAccount).where(SubAccount.email == user.email.lower()))
    ).scalar_one_or_none()
    if not sub:
        return
    resources = _parse_sub_resources(sub)
    next_res = [r for r in resources if r.lower() != domain.lower()]
    if len(next_res) != len(resources):
        sub.resources = json.dumps(next_res)
        await db.commit()


@router.post("")
async def create_website(
    payload: WebsitePayload,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    role_low = (current_user.role or "").lower()
    if role_low not in ("superadmin", "administrator", "admin", "operator", "developer", "subaccount"):
        raise HTTPException(status_code=403, detail="Insufficient permissions to create websites.")

    domain = payload.domain.strip().lower()
    if not domain:
        raise HTTPException(status_code=400, detail="Domain cannot be empty.")
    existing = await db.execute(select(Website).where(Website.domain == domain))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="This domain already exists.")

    source_app = (payload.sourceApp or "").strip() or None
    sub_owner = await _check_sub_website_quota(db, current_user, source_app=source_app)

    resolved_project_type = payload.projectType
    resolved_target = payload.target.strip()
    resolved_root = payload.root.strip().replace("\\", "/")
    resolved_mode = payload.mode
    if source_app:
        app_row = (await db.execute(select(DeployedApp).where(DeployedApp.name == source_app))).scalar_one_or_none()
        if app_row:
            if not resolved_target and app_row.port:
                resolved_target = f"http://127.0.0.1:{app_row.port}"
                resolved_project_type = "Proxy Project"
            if not resolved_root or resolved_root == "/var/www/":
                custom_app_dir = ""
                try:
                    custom_app_dir = str(json.loads(app_row.settings_json or "{}").get("app_dir") or "").strip()
                except Exception:
                    custom_app_dir = ""
                resolved_root = (custom_app_dir or os.path.join(settings.PROJECTS_DIR, app_row.name)).replace("\\", "/")
            if not resolved_mode:
                resolved_mode = "Docker" if (app_row.source_url or "").lower() == "docker" else "Native"
    if sub_owner is not None:
        await check_domain(db, sub_owner, domain)
        resolved_root = await check_site_root(db, sub_owner, resolved_root, domain)
        payload.serverConfigs = {}
    else:
        from app.services.storage_service import StorageService, is_absolute_cross_os_path
        if resolved_project_type == "Website":
            if not resolved_root or resolved_root in ("/var/www", "/var/www/"):
                safe_dom = re.sub(r"[^a-zA-Z0-9._-]+", "_", domain) or "site"
                resolved_root = os.path.join(StorageService.get_websites_root(), safe_dom).replace("\\", "/")
            if not is_absolute_cross_os_path(resolved_root):
                raise HTTPException(
                    status_code=400,
                    detail="Document root must be an absolute path (e.g. /var/www/site, /Volumes/HDD/websites/site, /mnt/data/site, or D:/websites/site).",
                )
            try:
                resolved_root = StorageService.ensure_directory_writable(resolved_root, create=True)
                index_name = (payload.index or "index.html").strip() or "index.html"
                if index_name.lower().endswith(".html") and not os.listdir(resolved_root):
                    starter = os.path.join(resolved_root, os.path.basename(index_name))
                    with open(starter, "w", encoding="utf-8") as sf:
                        sf.write(f"<!doctype html><html><head><meta charset='utf-8'><title>{domain}</title></head><body><h1>{domain}</h1><p>Hosted with CrossPanel on {resolved_root}</p></body></html>\n")
            except (ValueError, PermissionError, FileNotFoundError) as exc:
                raise HTTPException(status_code=400, detail=f"Cannot prepare document root on storage: {exc}")
            except OSError as exc:
                raise HTTPException(status_code=400, detail=f"Cannot access storage directory '{resolved_root}': {exc}")

    env_text = payload.envContent if payload.envContent or not payload.envVars else payload.envVars
    row = Website(
        domain=domain,
        project_type=resolved_project_type,
        root=resolved_root,
        runtime=payload.runtime,
        engine=payload.engine,
        mode=resolved_mode,
        port=str(payload.port),
        target=resolved_target,
        proxy_path=payload.proxyPath,
        host=payload.host.strip(),
        websocket=payload.websocket,
        timeout=str(payload.timeout),
        ssl=payload.ssl,
        redirect=bool(payload.ssl and payload.redirect),
        index=payload.index.strip(),
        notes=payload.notes.strip(),
        active=payload.active,
        env_enabled=payload.envEnabled,
        env_vars=env_text,
        database=payload.database,
        server_configs=json.dumps(payload.serverConfigs or {}),
        source_app=source_app,
    )
    db.add(row)
    _write_env_file(row.root or "", bool(payload.envEnabled), env_text)
    await sync_website_to_deployed_app(db, row, env_text, bool(payload.envEnabled))
    await db.commit()
    await db.refresh(row)
    await _register_sub_website(db, sub_owner, row.domain)
    emit_sync_event("website", "created", project_name=row.source_app or "", domain=row.domain)
    return _serialize_website(row)


@router.put("/{site_id}")
async def update_website(
    site_id: int,
    payload: WebsitePayload,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(select(Website).where(Website.id == site_id))
    row = res.scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Website not found")
    await _ensure_site_access(db, current_user, row.domain)

    old_domain = row.domain
    domain = payload.domain.strip().lower()
    dup = await db.execute(select(Website).where(Website.domain == domain, Website.id != site_id))
    if dup.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="This domain already exists.")

    if payload.sourceApp is not None:
        next_source = payload.sourceApp.strip() or None
        if _is_sub_account_user(current_user) and next_source:
            sub = await _get_sub_account_profile(db, current_user)
            if next_source not in set(_parse_sub_resources(sub)):
                raise HTTPException(status_code=403, detail=f"You do not have access to deployment '{next_source}'.")
        row.source_app = next_source

    next_root = payload.root.strip().replace("\\", "/")
    if _is_sub_account_user(current_user):
        sub = await _get_sub_account_profile(db, current_user)
        if not domain:
            raise HTTPException(status_code=400, detail="Domain cannot be empty.")
        if domain != old_domain:
            await check_domain(db, sub, domain)
        next_root = await check_site_root(db, sub, next_root, domain, current=row.root)
        # Server configuration runs as root, so only staff may write it.
        payload.serverConfigs = json.loads(row.server_configs or "{}")
    elif payload.projectType == "Website" and next_root:
        from app.services.storage_service import StorageService, is_absolute_cross_os_path
        if is_absolute_cross_os_path(next_root):
            try:
                next_root = StorageService.ensure_directory_writable(next_root, create=True)
            except (ValueError, PermissionError, FileNotFoundError, OSError) as exc:
                raise HTTPException(status_code=400, detail=f"Cannot access storage directory '{next_root}': {exc}")
    row.domain = domain
    row.project_type = payload.projectType
    row.root = next_root
    row.runtime = payload.runtime
    row.engine = payload.engine
    row.mode = payload.mode
    row.port = str(payload.port)
    row.target = payload.target.strip()
    row.proxy_path = payload.proxyPath
    row.host = payload.host.strip()
    row.websocket = payload.websocket
    row.timeout = str(payload.timeout)
    row.ssl = payload.ssl
    row.redirect = bool(payload.ssl and payload.redirect)
    row.index = payload.index.strip()
    row.notes = payload.notes.strip()
    row.active = payload.active
    row.env_enabled = payload.envEnabled
    env_text = payload.envContent if (payload.envContent != payload.envVars or not payload.envVars) else payload.envVars
    row.env_vars = env_text
    row.database = payload.database
    row.server_configs = json.dumps(payload.serverConfigs or {})
    _write_env_file(row.root or "", bool(payload.envEnabled), env_text)
    await sync_website_to_deployed_app(db, row, env_text, bool(payload.envEnabled))
    await db.commit()
    await db.refresh(row)
    await _rename_sub_website(db, current_user, old_domain, row.domain)
    emit_sync_event("website", "updated", project_name=row.source_app or "", domain=row.domain)
    return _serialize_website(row)


def _find_web_server_binary(engine: str) -> Optional[str]:
    is_apache = engine.lower() == "apache"
    if is_apache:
        names = ["apachectl", "apache2ctl", "httpd", "httpd.exe"]
        extra_paths = [
            "/opt/homebrew/bin/apachectl",
            "/opt/homebrew/bin/httpd",
            "/usr/local/bin/apachectl",
            "/usr/local/bin/httpd",
            "/usr/sbin/apache2ctl",
            "/usr/sbin/apachectl",
            "/usr/sbin/httpd",
            r"C:\Apache24\bin\httpd.exe",
            r"C:\xampp\apache\bin\httpd.exe",
        ]
    else:
        names = ["nginx", "nginx.exe"]
        extra_paths = [
            "/opt/homebrew/bin/nginx",
            "/usr/local/bin/nginx",
            "/usr/sbin/nginx",
            "/sbin/nginx",
            r"C:\nginx\nginx.exe",
        ]

    for name in names:
        found = PackageManagerService.find_binary(name)
        if found:
            return found
    for path in extra_paths:
        if os.path.isfile(path):
            return path
    return None


def _get_vhost_targets(engine: str) -> List[Dict[str, Optional[str]]]:
    sys_name = platform.system().lower()
    is_apache = engine.lower() == "apache"
    if sys_name == "darwin":
        if is_apache:
            return [
                {"dir": "/opt/homebrew/etc/httpd/extra/vhosts", "enabled_dir": None},
                {"dir": "/opt/homebrew/etc/httpd/extra", "enabled_dir": None},
                {"dir": "/usr/local/etc/httpd/extra", "enabled_dir": None},
                {"dir": "/etc/apache2/other", "enabled_dir": None},
            ]
        return [
            {"dir": "/opt/homebrew/etc/nginx/servers", "enabled_dir": None},
            {"dir": "/usr/local/etc/nginx/servers", "enabled_dir": None},
        ]
    if sys_name == "windows":
        if is_apache:
            return [
                {"dir": r"C:\Apache24\conf\extra", "enabled_dir": None},
                {"dir": r"C:\xampp\apache\conf\extra", "enabled_dir": None},
            ]
        return [
            {"dir": r"C:\nginx\conf\sites", "enabled_dir": None},
            {"dir": r"C:\nginx\conf\conf.d", "enabled_dir": None},
        ]
    # Linux
    if is_apache:
        return [
            {"dir": "/etc/apache2/sites-available", "enabled_dir": "/etc/apache2/sites-enabled"},
            {"dir": "/etc/httpd/conf.d", "enabled_dir": None},
        ]
    return [
        {"dir": "/etc/nginx/sites-available", "enabled_dir": "/etc/nginx/sites-enabled"},
        {"dir": "/etc/nginx/conf.d", "enabled_dir": None},
    ]


def _lint_server_config_structure(engine: str, config_text: str) -> Tuple[bool, List[str], List[str]]:
    errors: List[str] = []
    warnings: List[str] = []
    is_apache = engine.lower() == "apache"

    # Strip full-line comments for structural validation
    code_lines = [
        line for line in config_text.splitlines() if not line.lstrip().startswith("#")
    ]
    cleaned = "\n".join(code_lines)

    if is_apache:
        open_vh = len(re.findall(r"<VirtualHost\b", cleaned, flags=re.IGNORECASE))
        close_vh = len(re.findall(r"</VirtualHost>", cleaned, flags=re.IGNORECASE))
        if open_vh == 0:
            errors.append("Missing <VirtualHost ...> block.")
        elif open_vh != close_vh:
            errors.append(f"Unbalanced <VirtualHost> tags ({open_vh} opened, {close_vh} closed).")

        for tag in ("Directory", "IfModule", "FilesMatch", "Location", "Proxy"):
            opened = len(re.findall(rf"<{tag}\b", cleaned, flags=re.IGNORECASE))
            closed = len(re.findall(rf"</{tag}>", cleaned, flags=re.IGNORECASE))
            if opened != closed:
                errors.append(f"Unbalanced <{tag}> tags ({opened} opened, {closed} closed).")

        if not re.search(r"^\s*ServerName\s+\S+", cleaned, flags=re.IGNORECASE | re.MULTILINE):
            warnings.append("No ServerName directive found.")
        if re.search(r"Options\s+[^\n]*\+Indexes", cleaned, flags=re.IGNORECASE):
            warnings.append("Directory listing (+Indexes) is enabled; prefer `-Indexes` in production.")
        if re.search(r"SSLProtocol\b[^\n]*(?<!-)SSLv3", cleaned, flags=re.IGNORECASE):
            warnings.append("Insecure SSLv3 protocol detected.")
    else:
        depth = 0
        for idx, line in enumerate(code_lines, start=1):
            for ch in line:
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth < 0:
                        errors.append(f"Unexpected closing brace '}}' on line {idx}.")
                        break
            if depth < 0:
                break
        if depth > 0:
            errors.append(f"Unclosed '{{' brace ({depth} unclosed block(s)).")

        if not re.search(r"\bserver\s*\{", cleaned):
            errors.append("Missing `server { ... }` block.")
        if not re.search(r"\bserver_name\s+[^;]+;", cleaned):
            warnings.append("No `server_name` directive found.")
        if re.search(r"\bserver_tokens\s+on\s*;", cleaned):
            warnings.append("`server_tokens on;` exposes Nginx version; use `server_tokens off;` in production.")
        if re.search(r"ssl_protocols\b[^;]*\b(?:SSLv3|TLSv1\b|TLSv1\.1)\b", cleaned):
            warnings.append("Legacy TLS/SSL protocol detected; restrict `ssl_protocols` to `TLSv1.2 TLSv1.3;`.")
        if re.search(r"\bip_hash\s*;", cleaned) and re.search(r"\bbackup\s*;", cleaned):
            errors.append("Nginx does not allow `backup` servers inside an `ip_hash` upstream block.")

    return len(errors) == 0, errors, warnings


def _run_web_server_syntax_test(
    engine: str,
    binary_path: Optional[str],
    config_text: str,
    system_applied: bool = False,
) -> Tuple[bool, str, List[str]]:
    struct_ok, struct_errors, warnings = _lint_server_config_structure(engine, config_text)
    if not struct_ok:
        return False, "Syntax lint failed:\n- " + "\n- ".join(struct_errors), warnings

    is_apache = engine.lower() == "apache"
    if not binary_path:
        return (
            True,
            f"Structure & production lint passed ({engine} binary not installed locally).",
            warnings,
        )

    if is_apache:
        try:
            proc = subprocess.run(
                [binary_path, "-t"],
                capture_output=True,
                text=True,
                timeout=8,
            )
            raw_out = (proc.stderr or proc.stdout or "").strip()
            if proc.returncode == 0:
                prefix = "Apache syntax check passed" if system_applied else "Structure lint passed · System Apache check"
                return True, f"{prefix}: {raw_out or 'Syntax OK'}", warnings
            if not system_applied:
                warnings.append(f"Host Apache reported: {raw_out}")
                return True, f"Edited vhost structure valid. (Host Apache -t warning: {raw_out})", warnings
            return False, raw_out or "Apache syntax test failed.", warnings
        except Exception as exc:
            warnings.append(f"Could not execute {binary_path} -t: {exc}")
            return True, f"Structure lint passed (could not run {binary_path} -t: {exc}).", warnings

    # Nginx syntax test
    if system_applied:
        try:
            proc = subprocess.run([binary_path, "-t"], capture_output=True, text=True, timeout=8)
            raw_out = (proc.stderr or proc.stdout or "").strip()
            return proc.returncode == 0, raw_out or ("syntax is ok" if proc.returncode == 0 else "nginx -t failed"), warnings
        except Exception as exc:
            return False, f"Failed to run nginx -t: {exc}", warnings

    # Isolated standalone Nginx validation before writing to system directories
    with tempfile.TemporaryDirectory(prefix="cp_nginx_test_") as tmpdir:
        site_conf = os.path.join(tmpdir, "site.conf")
        main_conf = os.path.join(tmpdir, "nginx.conf")
        pid_file = os.path.join(tmpdir, "nginx.pid")
        err_log = os.path.join(tmpdir, "error.log")

        # Rewrite log paths & missing SSL cert paths only for isolated syntax check
        # while warning if SSL cert files do not exist yet on disk.
        test_snippet = config_text
        cert_matches = re.findall(r'ssl_certificate(?:_key)?\s+"?([^";\s]+)"?\s*;', test_snippet)
        missing_certs = [c for c in cert_matches if not os.path.isfile(c)]
        if missing_certs:
            warnings.append(
                "SSL certificate file(s) not found on disk yet: " + ", ".join(sorted(set(missing_certs)))
            )

        test_snippet = re.sub(
            r"^\s*(?:access_log|error_log)\s+[^;]+;",
            "  access_log off;",
            test_snippet,
            flags=re.MULTILINE,
        )
        # Comment out fastcgi_params include if not present in temp prefix
        test_snippet = re.sub(
            r"^\s*include\s+fastcgi_params\s*;",
            "    # include fastcgi_params;",
            test_snippet,
            flags=re.MULTILINE,
        )

        with open(site_conf, "w", encoding="utf-8") as f:
            f.write(test_snippet + "\n")

        nginx_wrapper = (
            f"pid {pid_file};\n"
            f"error_log {err_log};\n"
            "events { worker_connections 128; }\n"
            "http {\n"
            "  default_type application/octet-stream;\n"
            "  access_log off;\n"
            f"  client_body_temp_path {tmpdir};\n"
            f"  proxy_temp_path {tmpdir};\n"
            f"  fastcgi_temp_path {tmpdir};\n"
            f"  uwsgi_temp_path {tmpdir};\n"
            f"  scgi_temp_path {tmpdir};\n"
            f"  include {site_conf};\n"
            "}\n"
        )
        with open(main_conf, "w", encoding="utf-8") as f:
            f.write(nginx_wrapper)

        try:
            proc = subprocess.run(
                [binary_path, "-t", "-c", main_conf, "-p", tmpdir, "-e", err_log],
                capture_output=True,
                text=True,
                timeout=8,
            )
            raw_out = (proc.stderr or proc.stdout or "").strip()
            if proc.returncode == 0:
                return True, f"nginx -t syntax is ok\n{raw_out}".strip(), warnings
            # Older nginx (<1.19.5) doesn't accept -e; retry without -e
            if "invalid option" in raw_out.lower():
                proc = subprocess.run(
                    [binary_path, "-t", "-c", main_conf, "-p", tmpdir],
                    capture_output=True,
                    text=True,
                    timeout=8,
                )
                raw_out = (proc.stderr or proc.stdout or "").strip()
                if proc.returncode == 0:
                    return True, f"nginx -t syntax is ok\n{raw_out}".strip(), warnings
            # If the ONLY error is missing SSL certificate file before cert issuance, surface as warning
            if missing_certs and ("cannot load certificate" in raw_out.lower() or "no such file" in raw_out.lower()):
                return (
                    True,
                    f"Nginx directive syntax is valid (issue SSL certificate first before enabling HTTPS).\n{raw_out}",
                    warnings,
                )
            return False, raw_out or "nginx -t failed", warnings
        except Exception as exc:
            return True, f"Structure lint passed (isolated nginx -t unavailable: {exc})", warnings


def _reload_web_server(engine: str, binary_path: Optional[str]) -> Tuple[bool, str]:
    if not binary_path:
        return False, f"{engine} binary not found; skipped live reload."
    is_apache = engine.lower() == "apache"
    cmd = [binary_path, "-k", "graceful"] if is_apache else [binary_path, "-s", "reload"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
        out = (proc.stderr or proc.stdout or "").strip()
        if proc.returncode == 0:
            return True, out or f"{engine} reloaded gracefully."
        return False, out or f"{engine} reload exited with code {proc.returncode}."
    except Exception as exc:
        return False, f"{engine} reload failed: {exc}"


@router.post("/{site_id}/test-config")
async def test_website_server_config(
    site_id: int,
    payload: Dict[str, Any],
    current_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(select(Website).where(Website.id == site_id))
    row = res.scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Website not found")
    await _ensure_site_access(db, current_user, row.domain)

    engine = str(payload.get("engine") or row.engine or "Nginx")
    config_text = str(payload.get("config") or "").strip()
    if not config_text:
        raise HTTPException(status_code=400, detail="Server configuration cannot be empty.")

    binary_path = _find_web_server_binary(engine)
    syntax_ok, syntax_output, warnings = _run_web_server_syntax_test(
        engine=engine,
        binary_path=binary_path,
        config_text=config_text,
        system_applied=False,
    )
    return {
        "success": syntax_ok,
        "syntax_ok": syntax_ok,
        "engine": engine,
        "binary_found": bool(binary_path),
        "binary_path": binary_path,
        "output": syntax_output,
        "warnings": warnings,
        "message": f"{engine} syntax check passed" if syntax_ok else f"{engine} syntax check failed",
    }


@router.post("/{site_id}/apply-config")
async def apply_website_server_config(
    site_id: int,
    payload: Dict[str, Any],
    current_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(select(Website).where(Website.id == site_id))
    row = res.scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Website not found")
    await _ensure_site_access(db, current_user, row.domain)

    engine = str(payload.get("engine") or row.engine or "Nginx")
    config_text = str(payload.get("config") or "").strip()
    if not config_text:
        raise HTTPException(status_code=400, detail="Server configuration cannot be empty.")

    # Pre-validate structure before touching disk
    struct_ok, struct_errors, warnings = _lint_server_config_structure(engine, config_text)
    if not struct_ok:
        return {
            "success": False,
            "syntax_ok": False,
            "reloaded": False,
            "written_paths": [],
            "warnings": warnings,
            "output": "Config validation failed:\n- " + "\n- ".join(struct_errors),
            "message": f"{engine} configuration has syntax errors and was not applied.",
        }

    try:
        configs = json.loads(row.server_configs or "{}")
    except Exception:
        configs = {}
    configs[engine] = config_text
    row.engine = engine
    row.server_configs = json.dumps(configs)
    await db.commit()

    written_paths: List[str] = []
    local_conf: Optional[str] = None
    if row.root and os.path.isdir(row.root):
        local_conf = os.path.join(row.root, f".crosspanel_{engine.lower()}.conf")
        with open(local_conf, "w", encoding="utf-8") as f:
            f.write(config_text + "\n")
        written_paths.append(local_conf)

    # Try writing to OS Nginx/Apache vhost directory if writable
    safe_domain = re.sub(r"[^a-zA-Z0-9._-]+", "_", row.domain or f"site_{row.id}")
    sys_conf: Optional[str] = None
    sys_previous: Optional[str] = None
    sys_symlink: Optional[str] = None
    unwritable_target_dir: Optional[str] = None
    unwritable_enabled_dir: Optional[str] = None

    for target_spec in _get_vhost_targets(engine):
        target_dir = target_spec["dir"]
        enabled_dir = target_spec["enabled_dir"]
        if not target_dir or not os.path.isdir(target_dir):
            continue
        if os.access(target_dir, os.W_OK):
            sys_conf = os.path.join(target_dir, f"{safe_domain}.conf")
            if os.path.isfile(sys_conf):
                try:
                    with open(sys_conf, "r", encoding="utf-8", errors="replace") as prev_f:
                        sys_previous = prev_f.read()
                except Exception:
                    sys_previous = None
            with open(sys_conf, "w", encoding="utf-8") as f:
                f.write(config_text + "\n")
            written_paths.append(sys_conf)
            if enabled_dir and os.path.isdir(enabled_dir) and os.access(enabled_dir, os.W_OK):
                link_path = os.path.join(enabled_dir, f"{safe_domain}.conf")
                if not os.path.exists(link_path):
                    try:
                        os.symlink(sys_conf, link_path)
                        sys_symlink = link_path
                        written_paths.append(link_path)
                    except Exception:
                        pass
            break
        elif unwritable_target_dir is None:
            unwritable_target_dir = target_dir
            unwritable_enabled_dir = enabled_dir

    binary_path = _find_web_server_binary(engine)
    syntax_ok, syntax_output, test_warnings = _run_web_server_syntax_test(
        engine=engine,
        binary_path=binary_path,
        config_text=config_text,
        system_applied=bool(sys_conf),
    )
    warnings.extend(w for w in test_warnings if w not in warnings)

    # Automatic rollback if system vhost failed real server syntax check
    if not syntax_ok and sys_conf:
        try:
            if sys_previous is not None:
                with open(sys_conf, "w", encoding="utf-8") as f:
                    f.write(sys_previous)
            else:
                os.remove(sys_conf)
                if sys_symlink and os.path.islink(sys_symlink):
                    os.remove(sys_symlink)
            syntax_output = f"{syntax_output}\n[CrossPanel] Rolled back {sys_conf} to preserve live server state."
        except Exception:
            pass

    reloaded = False
    reload_note = ""
    if syntax_ok and sys_conf and binary_path:
        reloaded, reload_note = _reload_web_server(engine, binary_path)
        if reload_note:
            syntax_output = f"{syntax_output}\n{reload_note}".strip()

    requires_terminal = False
    terminal_command: Optional[str] = None
    if syntax_ok and not sys_conf and unwritable_target_dir and local_conf:
        requires_terminal = True
        dest_file = os.path.join(unwritable_target_dir, f"{safe_domain}.conf")
        if engine.lower() == "apache":
            enable_step = (
                f" && sudo ln -sf '{dest_file}' '{os.path.join(unwritable_enabled_dir, safe_domain + '.conf')}'"
                if unwritable_enabled_dir
                else ""
            )
            test_reload = "sudo apachectl -t && sudo apachectl -k graceful"
        else:
            enable_step = (
                f" && sudo ln -sf '{dest_file}' '{os.path.join(unwritable_enabled_dir, safe_domain + '.conf')}'"
                if unwritable_enabled_dir
                else ""
            )
            test_reload = "sudo nginx -t && sudo nginx -s reload"
        terminal_command = f"sudo cp '{local_conf}' '{dest_file}'{enable_step} && {test_reload}"

    status_msg = (
        f"{engine} configuration applied & reloaded"
        if (syntax_ok and reloaded)
        else (
            f"{engine} configuration validated & saved"
            + (f" ({written_paths[-1]})" if written_paths else "")
            if syntax_ok
            else f"{engine} syntax check failed"
        )
    )

    return {
        "success": syntax_ok,
        "syntax_ok": syntax_ok,
        "reloaded": reloaded,
        "binary_found": bool(binary_path),
        "binary_path": binary_path,
        "written_paths": written_paths,
        "warnings": warnings,
        "requires_terminal": requires_terminal,
        "command": terminal_command,
        "output": syntax_output,
        "message": status_msg,
    }


@router.get("/{site_id}/wordpress")
async def get_wordpress_info(
    site_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(select(Website).where(Website.id == site_id))
    row = res.scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Website not found")
    await _ensure_site_access(db, current_user, row.domain)

    root = row.root or ""
    is_wp = _is_wordpress_site(row)
    wp_version = "Unknown"
    version_file = os.path.join(root, "wp-includes", "version.php")
    if os.path.isfile(version_file):
        try:
            content = open(version_file, "r", encoding="utf-8", errors="replace").read()
            m = re.search(r"\$wp_version\s*=\s*'([^']+)'", content)
            if m:
                wp_version = m.group(1)
        except Exception:
            pass

    wp_config_path = os.path.join(root, "wp-config.php")
    has_config = os.path.isfile(wp_config_path)
    has_sample = os.path.isfile(os.path.join(root, "wp-config-sample.php"))
    maintenance = os.path.isfile(os.path.join(root, ".maintenance"))
    wp_debug = False
    db_name = ""
    db_user = ""
    db_host = "127.0.0.1"

    if has_config:
        try:
            cfg = open(wp_config_path, "r", encoding="utf-8", errors="replace").read()
            wp_debug = bool(re.search(r"define\(\s*['\"]WP_DEBUG['\"]\s*,\s*true\s*\)", cfg, re.IGNORECASE))
            for key, var in (("DB_NAME", "db_name"), ("DB_USER", "db_user"), ("DB_HOST", "db_host")):
                m = re.search(rf"define\(\s*['\"]{key}['\"]\s*,\s*['\"]([^'\"]*)['\"]\s*\)", cfg)
                if m:
                    if var == "db_name":
                        db_name = m.group(1)
                    elif var == "db_user":
                        db_user = m.group(1)
                    else:
                        db_host = m.group(1)
        except Exception:
            pass

    plugins: List[str] = []
    plugins_dir = os.path.join(root, "wp-content", "plugins")
    if os.path.isdir(plugins_dir):
        plugins = sorted([d for d in os.listdir(plugins_dir) if os.path.isdir(os.path.join(plugins_dir, d))])

    themes: List[str] = []
    themes_dir = os.path.join(root, "wp-content", "themes")
    if os.path.isdir(themes_dir):
        themes = sorted([d for d in os.listdir(themes_dir) if os.path.isdir(os.path.join(themes_dir, d))])

    return {
        "is_wordpress": is_wp,
        "version": wp_version,
        "has_config": has_config,
        "has_sample": has_sample,
        "maintenance": maintenance,
        "wp_debug": wp_debug,
        "db_name": db_name,
        "db_user": db_user,
        "db_host": db_host,
        "plugins": plugins,
        "themes": themes,
        "site_url": f"http://127.0.0.1:{row.port or '8080'}",
        "admin_url": f"http://127.0.0.1:{row.port or '8080'}/wp-admin",
    }


@router.post("/{site_id}/wordpress/action")
async def wordpress_action(
    site_id: int,
    payload: Dict[str, Any],
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(select(Website).where(Website.id == site_id))
    row = res.scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Website not found")
    await _ensure_site_access(db, current_user, row.domain)

    root = row.root or ""
    if not root or not os.path.isdir(root):
        raise HTTPException(status_code=400, detail=f"WordPress directory not found: {root}")

    action = str(payload.get("action") or "").lower()
    wp_config_path = os.path.join(root, "wp-config.php")

    if action == "toggle_maintenance":
        maint_path = os.path.join(root, ".maintenance")
        if os.path.isfile(maint_path):
            os.remove(maint_path)
            return {"success": True, "maintenance": False, "message": "WordPress maintenance mode disabled."}
        with open(maint_path, "w", encoding="utf-8") as f:
            f.write("<?php $upgrading = time(); ?>\n")
        return {"success": True, "maintenance": True, "message": "WordPress maintenance mode enabled."}

    if action == "toggle_debug":
        if not os.path.isfile(wp_config_path):
            raise HTTPException(status_code=400, detail="wp-config.php does not exist yet. Create config first.")
        cfg = open(wp_config_path, "r", encoding="utf-8", errors="replace").read()
        currently_true = bool(re.search(r"define\(\s*['\"]WP_DEBUG['\"]\s*,\s*true\s*\)", cfg, re.IGNORECASE))
        new_val = "false" if currently_true else "true"
        if re.search(r"define\(\s*['\"]WP_DEBUG['\"]\s*,", cfg):
            cfg = re.sub(r"define\(\s*['\"]WP_DEBUG['\"]\s*,\s*(?:true|false)\s*\)", f"define( 'WP_DEBUG', {new_val} )", cfg, flags=re.IGNORECASE)
        else:
            cfg += f"\ndefine( 'WP_DEBUG', {new_val} );\n"
        with open(wp_config_path, "w", encoding="utf-8") as f:
            f.write(cfg)
        return {"success": True, "wp_debug": not currently_true, "message": f"WP_DEBUG set to {new_val}."}

    if action == "create_config":
        sample_path = os.path.join(root, "wp-config-sample.php")
        if not os.path.isfile(sample_path):
            raise HTTPException(status_code=400, detail="wp-config-sample.php not found.")
        cfg = open(sample_path, "r", encoding="utf-8", errors="replace").read()
        db_name = str(payload.get("db_name") or "wordpress")
        db_user = str(payload.get("db_user") or "root")
        db_pass = str(payload.get("db_password") or "")
        db_host = str(payload.get("db_host") or "127.0.0.1")
        cfg = cfg.replace("database_name_here", db_name).replace("username_here", db_user).replace("password_here", db_pass).replace("localhost", db_host)
        with open(wp_config_path, "w", encoding="utf-8") as f:
            f.write(cfg)
        return {"success": True, "message": "wp-config.php created with your database settings."}

    if action == "install_plugin":
        slug = re.sub(r"[^a-zA-Z0-9_-]", "", str(payload.get("slug") or "").strip())
        if not slug:
            raise HTTPException(status_code=400, detail="Enter a valid WordPress plugin slug (e.g. classic-editor, woocommerce).")
        plugins_dir = os.path.join(root, "wp-content", "plugins")
        os.makedirs(plugins_dir, exist_ok=True)
        zip_path = os.path.join(plugins_dir, f"{slug}.zip")
        try:
            urllib.request.urlretrieve(f"https://downloads.wordpress.org/plugin/{slug}.latest-stable.zip", zip_path)
            with zipfile.ZipFile(zip_path, "r") as zf:
                zf.extractall(plugins_dir)
            os.remove(zip_path)
            return {"success": True, "message": f"Plugin '{slug}' installed into wp-content/plugins/."}
        except Exception as e:
            if os.path.exists(zip_path):
                os.remove(zip_path)
            raise HTTPException(status_code=400, detail=f"Failed to install plugin '{slug}': {e}")

    if action == "delete_plugin":
        slug = re.sub(r"[^a-zA-Z0-9_-]", "", str(payload.get("slug") or "").strip())
        target_dir = os.path.join(root, "wp-content", "plugins", slug)
        if not slug or not os.path.isdir(target_dir):
            raise HTTPException(status_code=404, detail="Plugin directory not found.")
        shutil.rmtree(target_dir)
        return {"success": True, "message": f"Plugin '{slug}' removed."}

    raise HTTPException(status_code=400, detail=f"Unsupported WordPress action: {action}")


_PUBLIC_IP_CACHE: Dict[str, Any] = {"ip": "", "ts": 0.0}
_MULTI_PART_TLDS = {
    "co.uk", "org.uk", "ac.uk", "gov.uk",
    "com.au", "net.au", "org.au",
    "com.kh", "org.kh", "edu.kh", "gov.kh",
    "com.sg", "com.my", "com.vn", "com.br", "com.mx", "com.cn", "com.tw", "com.hk",
    "co.jp", "co.kr", "co.in", "co.nz", "co.id", "co.za", "co.th",
}


def _detect_local_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.5)
        try:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
        finally:
            s.close()
    except Exception:
        pass
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip:
            return ip
    except Exception:
        pass
    return "127.0.0.1"


def _detect_public_ip_sync() -> str:
    now = time.time()
    if _PUBLIC_IP_CACHE["ip"] and (now - float(_PUBLIC_IP_CACHE["ts"])) < 120.0:
        return str(_PUBLIC_IP_CACHE["ip"])
    for url in ("https://api.ipify.org", "https://ipv4.icanhazip.com", "https://ifconfig.me/ip"):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "CrossPanel/1.0"})
            with urllib.request.urlopen(req, timeout=2.0) as resp:
                cand = resp.read().decode("utf-8", errors="ignore").strip()
                if re.match(r"^(?:\d{1,3}\.){3}\d{1,3}$", cand):
                    _PUBLIC_IP_CACHE["ip"] = cand
                    _PUBLIC_IP_CACHE["ts"] = now
                    return cand
        except Exception:
            continue
    return ""


def _split_domain_parts(domain: str) -> Tuple[str, str, bool]:
    clean = (domain or "").strip().lower().rstrip(".")
    if not clean or "." not in clean:
        return clean or "example.com", "@", False
    parts = [p for p in clean.split(".") if p]
    if len(parts) <= 2:
        return clean, "@", False
    last_two = ".".join(parts[-2:])
    if last_two in _MULTI_PART_TLDS:
        if len(parts) == 3:
            return clean, "@", False
        apex = ".".join(parts[-3:])
        host_label = ".".join(parts[:-3])
        return apex, host_label, True
    apex = ".".join(parts[-2:])
    host_label = ".".join(parts[:-2])
    return apex, host_label, True


def _resolve_cname_sync(domain: str) -> List[str]:
    if not domain or domain.endswith(".localhost") or domain == "localhost":
        return []
    dig = shutil.which("dig")
    if dig:
        try:
            proc = subprocess.run([dig, "+short", "CNAME", domain], capture_output=True, text=True, timeout=3)
            if proc.returncode == 0 and proc.stdout.strip():
                return [ln.strip().rstrip(".") for ln in proc.stdout.splitlines() if ln.strip()]
        except Exception:
            pass
    return []


async def _build_dns_setup_info(domain: str) -> Dict[str, Any]:
    import asyncio

    clean_domain = (domain or "").strip().lower().rstrip(".")
    host_ip = _detect_local_ip()
    public_ip = await asyncio.to_thread(_detect_public_ip_sync)
    server_ip = public_ip or host_ip
    apex_domain, host_label, is_subdomain = _split_domain_parts(clean_domain)

    resolved_ips: List[str] = []
    if clean_domain:
        def _lookup() -> List[str]:
            try:
                infos = socket.getaddrinfo(clean_domain, None)
                return sorted({info[4][0] for info in infos if info and info[4]})
            except Exception:
                return []
        resolved_ips = await asyncio.to_thread(_lookup)

    resolved_cnames = await asyncio.to_thread(_resolve_cname_sync, clean_domain)
    is_local = clean_domain.endswith(".localhost") or clean_domain == "localhost" or not clean_domain
    dns_matched = bool(
        is_local
        or (server_ip and server_ip in resolved_ips)
        or (host_ip and host_ip in resolved_ips)
        or ("127.0.0.1" in resolved_ips)
    )

    records: List[Dict[str, Any]] = []
    if is_subdomain:
        records.append({
            "type": "A",
            "host": host_label,
            "fqdn": clean_domain,
            "value": server_ip,
            "ttl": "Auto",
            "recommended": True,
            "note": f"Points {clean_domain} directly to this server's IPv4 address.",
        })
        records.append({
            "type": "CNAME",
            "host": host_label,
            "fqdn": clean_domain,
            "value": apex_domain,
            "ttl": "Auto",
            "recommended": False,
            "note": f"Alternative to A record: aliases {host_label} to {apex_domain} (ensure {apex_domain} A record points to {server_ip}).",
        })
    else:
        target_domain = clean_domain or "yourdomain.com"
        records.append({
            "type": "A",
            "host": "@",
            "fqdn": target_domain,
            "value": server_ip,
            "ttl": "Auto",
            "recommended": True,
            "note": f"Points root domain {target_domain} directly to this server's IPv4 address.",
        })
        records.append({
            "type": "CNAME",
            "host": "www",
            "fqdn": f"www.{target_domain}",
            "value": target_domain,
            "ttl": "Auto",
            "recommended": True,
            "note": f"Points www.{target_domain} to your root domain {target_domain}.",
        })

    if not clean_domain:
        hint = f"Point your domain's A record (@) to {server_ip}."
    elif is_local:
        hint = f"{clean_domain} is a local development domain (resolves locally)."
    elif dns_matched:
        hint = f"{clean_domain} resolves to this server ({', '.join(resolved_ips)})."
    elif resolved_ips:
        hint = f"{clean_domain} currently resolves to {', '.join(resolved_ips)} (expected {server_ip}). If using Cloudflare Proxy (orange cloud), HTTPS traffic is proxied through Cloudflare."
    else:
        hint = f"Add an A record for '{host_label}' → {server_ip} in Cloudflare, Namecheap, or your DNS provider."

    return {
        "domain": clean_domain,
        "apex_domain": apex_domain,
        "host_label": host_label,
        "is_subdomain": is_subdomain,
        "is_local": is_local,
        "public_ip": public_ip,
        "host_ip": host_ip,
        "server_ip": server_ip,
        "resolved_ips": resolved_ips,
        "resolved_cnames": resolved_cnames,
        "dns_matched": dns_matched,
        "dns_record_hint": hint,
        "records": records,
    }


@router.get("/dns-info")
async def get_domain_dns_setup_info(
    domain: str = "",
    _user: User = Depends(get_current_user),
):
    return await _build_dns_setup_info(domain)


@router.post("/{site_id}/connect-domain")
async def connect_domain(
    site_id: int,
    payload: Dict[str, Any],
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(select(Website).where(Website.id == site_id))
    row = res.scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Website not found")
    await _ensure_site_access(db, current_user, row.domain)

    domain = str(payload.get("domain") or row.domain).strip().lower()
    if not domain:
        raise HTTPException(status_code=400, detail="Domain cannot be empty.")

    if domain != row.domain:
        dup = await db.execute(select(Website).where(Website.domain == domain, Website.id != site_id))
        if dup.scalar_one_or_none():
            raise HTTPException(status_code=400, detail="This domain is already connected to another website.")
        if _is_sub_account_user(current_user):
            await check_domain(db, await _get_sub_account_profile(db, current_user), domain)
        old_domain = row.domain
        row.domain = domain
        await sync_website_to_deployed_app(db, row, row.env_vars or "", bool(row.env_enabled))
        await db.commit()
        await db.refresh(row)
        await _rename_sub_website(db, current_user, old_domain, row.domain)
        emit_sync_event("website", "domain_connected", project_name=row.source_app or "", domain=row.domain)

    dns_info = await _build_dns_setup_info(domain)
    return {
        "success": True,
        **dns_info,
        "website": _serialize_website(row),
    }


@router.post("/{site_id}/issue-ssl")
async def issue_website_ssl(
    site_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(select(Website).where(Website.id == site_id))
    row = res.scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Website not found")
    await _ensure_site_access(db, current_user, row.domain)

    domain = row.domain
    ssl_dir = os.path.join(row.root if (row.root and os.path.isdir(row.root)) else settings.PROJECTS_DIR, ".ssl")
    os.makedirs(ssl_dir, exist_ok=True)
    cert_path = os.path.join(ssl_dir, f"{domain}.crt")
    key_path = os.path.join(ssl_dir, f"{domain}.key")

    issuer = "CrossPanel Self-Signed TLS"
    cert_type = "self_signed"
    valid_until = datetime.utcnow() + timedelta(days=365)

    # Try Certbot first if installed and domain is public
    certbot_bin = shutil.which("certbot")
    if certbot_bin and not domain.endswith(".localhost") and domain != "localhost":
        proc = subprocess.run(
            [certbot_bin, "certonly", "--nginx", "-d", domain, "--non-interactive", "--agree-tos", "--register-unsafely-without-email"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        le_cert = f"/etc/letsencrypt/live/{domain}/fullchain.pem"
        le_key = f"/etc/letsencrypt/live/{domain}/privkey.pem"
        if proc.returncode == 0 and os.path.isfile(le_cert):
            cert_path = le_cert
            key_path = le_key
            issuer = "Let's Encrypt"
            cert_type = "letsencrypt"
            valid_until = datetime.utcnow() + timedelta(days=90)

    if cert_type == "self_signed":
        openssl_bin = shutil.which("openssl") or "/usr/bin/openssl"
        proc = subprocess.run(
            [
                openssl_bin, "req", "-x509", "-nodes", "-days", "365",
                "-newkey", "rsa:2048",
                "-keyout", key_path,
                "-out", cert_path,
                "-subj", f"/CN={domain}/O=CrossPanel",
            ],
            capture_output=True,
            text=True,
            timeout=20,
        )
        if proc.returncode != 0:
            raise HTTPException(status_code=500, detail=f"Failed to generate SSL certificate: {proc.stderr or proc.stdout}")

    row.ssl = True
    row.redirect = True
    ssl_q = await db.execute(select(SSLCertificate).where(SSLCertificate.domain == domain))
    ssl_row = ssl_q.scalar_one_or_none()
    if ssl_row:
        ssl_row.issuer = issuer
        ssl_row.cert_type = cert_type
        ssl_row.valid_until = valid_until
        ssl_row.status = "active"
        ssl_row.is_active = True
        ssl_row.cert_path = cert_path
    else:
        db.add(SSLCertificate(
            domain=domain,
            issuer=issuer,
            cert_type=cert_type,
            valid_until=valid_until,
            status="active",
            auto_renew=True,
            is_active=True,
            cert_path=cert_path,
        ))
    await db.commit()
    await db.refresh(row)

    return {
        "success": True,
        "domain": domain,
        "issuer": issuer,
        "cert_path": cert_path,
        "key_path": key_path,
        "valid_until": valid_until.isoformat(),
        "message": f"Free SSL ({issuer}) active for {domain}",
        "website": _serialize_website(row),
    }


@router.get("/{site_id}/logs")
async def get_website_logs(
    site_id: int,
    lines: int = 150,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(select(Website).where(Website.id == site_id))
    row = res.scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Website not found")
    await _ensure_site_access(db, current_user, row.domain)

    root = row.root or ""
    collected: List[str] = []
    sources: List[str] = []

    if root and os.path.isdir(root):
        candidates = [
            os.path.join(root, "runtime.log"),
            os.path.join(root, "error.log"),
            os.path.join(root, "access.log"),
            os.path.join(root, "app.log"),
            os.path.join(root, "wp-content", "debug.log"),
        ]
        for p in candidates:
            if os.path.isfile(p) and os.access(p, os.R_OK):
                try:
                    content = open(p, "r", encoding="utf-8", errors="replace").read().splitlines()
                    if content:
                        sources.append(os.path.relpath(p, root))
                        collected.extend([f"[{os.path.basename(p)}] {line}" for line in content[-lines:]])
                except Exception:
                    pass

    if (row.mode or "").lower() == "docker" and row.source_app:
        from app.services.docker_service import DockerService
        app_q = await db.execute(select(DeployedApp).where(DeployedApp.name == row.source_app))
        app_row = app_q.scalar_one_or_none()
        if app_row and app_row.container_id:
            d_logs = await DockerService.get_container_logs(app_row.container_id, lines=lines)
            if d_logs:
                sources.append(f"docker:{app_row.container_id}")
                collected.extend(d_logs.splitlines()[-lines:])

    final_lines = collected[-lines:]
    return {
        "domain": row.domain,
        "root": root,
        "sources": sources,
        "logs": final_lines,
        "text": "\n".join(final_lines),
    }


@router.post("/{site_id}/toggle")
async def toggle_website(
    site_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(select(Website).where(Website.id == site_id))
    row = res.scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Website not found")
    await _ensure_site_access(db, current_user, row.domain)

    row.active = not bool(row.active)
    if row.source_app:
        app_q = await db.execute(select(DeployedApp).where(DeployedApp.name == row.source_app))
        app_row = app_q.scalar_one_or_none()
        if app_row:
            app_row.status = "running" if row.active else "stopped"
            if (row.mode or "").lower() == "docker" and app_row.container_id:
                from app.services.docker_service import DockerService
                if row.active:
                    await DockerService.start_container(app_row.container_id)
                else:
                    await DockerService.stop_container(app_row.container_id)
    await db.commit()
    await db.refresh(row)
    emit_sync_event("website", "toggled", project_name=row.source_app or "", domain=row.domain)
    return _serialize_website(row)


@router.delete("/{site_id}")
async def delete_website(
    site_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    role_low = (current_user.role or "").lower()
    if role_low not in ("superadmin", "administrator", "admin", "operator", "developer", "subaccount"):
        raise HTTPException(status_code=403, detail="Insufficient permissions to delete websites.")
    res = await db.execute(select(Website).where(Website.id == site_id))
    row = res.scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Website not found")
    await _ensure_site_access(db, current_user, row.domain)
    dom = row.domain
    src = row.source_app or ""
    await db.delete(row)
    await db.commit()
    await _unregister_sub_website(db, current_user, dom)
    emit_sync_event("website", "deleted", project_name=src, domain=dom)
    return {"success": True, "id": site_id}
