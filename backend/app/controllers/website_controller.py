import json
import os
import re
import shutil
import socket
import subprocess
import urllib.request
import zipfile
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.controllers.auth_controller import get_current_user, require_admin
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

router = APIRouter(prefix="/websites", tags=["Website Management"])

WEBSITE_APP_SLUGS = {
    "wordpress": {"runtime": "PHP 8.3", "index": "index.php"},
    "laravel": {"runtime": "PHP 8.3", "index": "index.php"},
    "react": {"runtime": "Node.js 22", "index": "index.html"},
    "nextjs": {"runtime": "Node.js 22", "index": "index.html"},
    "vuejs": {"runtime": "Node.js 22", "index": "index.html"},
    "nodejs": {"runtime": "Node.js 22", "index": "server.js"},
    "express": {"runtime": "Node.js 22", "index": "server.js"},
    "tailwind": {"runtime": "Node.js 22", "index": "index.html"},
    "fastapi": {"runtime": "Python 3.12", "index": "main.py"},
    "django": {"runtime": "Python 3.12", "index": "manage.py"},
    "flask": {"runtime": "Python 3.12", "index": "app.py"},
    "nginx": {"runtime": "Static", "index": "index.html"},
    "flutter": {"runtime": "Flutter Web", "index": "index.html"},
    "flutter-web": {"runtime": "Flutter Web", "index": "index.html"},
    "ghost": {"runtime": "Node.js 22", "index": "index.js"},
    "custom": {"runtime": "Static", "index": "index.html"},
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


def _serialize_website(row: Website) -> Dict[str, Any]:
    try:
        server_configs = json.loads(row.server_configs or "{}")
    except Exception:
        server_configs = {}
    env_text = _read_env_file(row.root or "", row.env_vars or "")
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
) -> Optional[Website]:
    slug_low = (slug or "").lower()
    if slug_low not in WEBSITE_APP_SLUGS:
        return None

    meta = WEBSITE_APP_SLUGS[slug_low]
    clean_slug = app_name.lower().replace("_", "-").replace(" ", "-")
    domain = f"{clean_slug}.localhost"
    doc_root = app_dir or os.path.join(settings.PROJECTS_DIR, app_name)
    mode_label = "Docker" if (mode or "").lower() == "docker" else "Native"

    q = await db.execute(
        select(Website).where((Website.source_app == app_name) | (Website.domain == domain))
    )
    app_q = await db.execute(select(DeployedApp).where(DeployedApp.name == app_name))
    linked_app = app_q.scalar_one_or_none()
    env_text = ""
    if linked_app:
        prod_env, _ = extract_app_env_dict(linked_app)
        env_text = format_env_text(prod_env)
    env_enabled = bool(env_text.strip())

    row = q.scalar_one_or_none()
    if row:
        row.active = active
        row.mode = mode_label
        row.port = str(port)
        row.root = doc_root
        row.target = f"http://127.0.0.1:{port}"
        row.source_app = app_name
        if env_enabled and not row.env_enabled:
            row.env_enabled = True
            row.env_vars = env_text
    else:
        row = Website(
            domain=domain,
            project_type="Website",
            root=doc_root,
            runtime=meta["runtime"],
            engine="Nginx",
            mode=mode_label,
            port=str(port),
            target=f"http://127.0.0.1:{port}",
            proxy_path="/",
            host=domain,
            websocket=True,
            timeout="60",
            ssl=False,
            redirect=False,
            index=meta["index"],
            notes=f"Auto-configured from {app_name} ({mode_label})",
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
    # Auto-sync any installed web apps from deployed_apps that aren't yet in websites
    apps_q = await db.execute(select(DeployedApp))
    for app_row in apps_q.scalars().all():
        if is_website_app(app_row.template_name):
            mode_val = "docker" if (app_row.source_url or "").lower() == "docker" else "native"
            await ensure_website_for_app(
                db=db,
                app_name=app_row.name,
                slug=app_row.template_name,
                mode=mode_val,
                port=app_row.port or 80,
                active=(app_row.status == "running"),
            )

    res = await db.execute(select(Website).order_by(Website.id.desc()))
    sites = res.scalars().all()
    if (current_user.role or "").lower() == "subaccount":
        sub_q = await db.execute(select(SubAccount).where(SubAccount.email == current_user.email.lower()))
        sub = sub_q.scalar_one_or_none()
        allowed = set(json.loads(sub.resources or "[]")) if sub else set()
        sites = [s for s in sites if s.domain in allowed]
    return [_serialize_website(r) for r in sites]


async def _ensure_site_access(db: AsyncSession, user: User, domain: str):
    if (user.role or "").lower() == "subaccount":
        sub_q = await db.execute(select(SubAccount).where(SubAccount.email == user.email.lower()))
        sub = sub_q.scalar_one_or_none()
        allowed = set(json.loads(sub.resources or "[]")) if sub else set()
        if domain not in allowed:
            raise HTTPException(status_code=403, detail="You do not have access to this website.")


@router.post("")
async def create_website(
    payload: WebsitePayload,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    domain = payload.domain.strip().lower()
    existing = await db.execute(select(Website).where(Website.domain == domain))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="This domain already exists.")

    env_text = payload.envContent if payload.envContent or not payload.envVars else payload.envVars
    row = Website(
        domain=domain,
        project_type=payload.projectType,
        root=payload.root.strip(),
        runtime=payload.runtime,
        engine=payload.engine,
        mode=payload.mode,
        port=str(payload.port),
        target=payload.target.strip(),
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
        source_app=payload.sourceApp,
    )
    db.add(row)
    _write_env_file(row.root or "", bool(payload.envEnabled), env_text)
    await sync_website_to_deployed_app(db, row, env_text, bool(payload.envEnabled))
    await db.commit()
    await db.refresh(row)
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

    domain = payload.domain.strip().lower()
    dup = await db.execute(select(Website).where(Website.domain == domain, Website.id != site_id))
    if dup.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="This domain already exists.")

    row.domain = domain
    row.project_type = payload.projectType
    row.root = payload.root.strip()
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
    emit_sync_event("website", "updated", project_name=row.source_app or "", domain=row.domain)
    return _serialize_website(row)


@router.post("/{site_id}/apply-config")
async def apply_website_server_config(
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

    engine = str(payload.get("engine") or row.engine or "Nginx")
    config_text = str(payload.get("config") or "").strip()
    if not config_text:
        raise HTTPException(status_code=400, detail="Server configuration cannot be empty.")

    try:
        configs = json.loads(row.server_configs or "{}")
    except Exception:
        configs = {}
    configs[engine] = config_text
    row.engine = engine
    row.server_configs = json.dumps(configs)
    await db.commit()

    written_paths: List[str] = []
    if row.root and os.path.isdir(row.root):
        local_conf = os.path.join(row.root, f".crosspanel_{engine.lower()}.conf")
        with open(local_conf, "w", encoding="utf-8") as f:
            f.write(config_text + "\n")
        written_paths.append(local_conf)

    # Try writing to system Nginx/Apache vhost directory if writable
    vhost_dirs = (
        ["/opt/homebrew/etc/nginx/servers", "/usr/local/etc/nginx/servers", "/etc/nginx/sites-enabled"]
        if engine.lower() == "nginx"
        else ["/opt/homebrew/etc/httpd/extra", "/etc/apache2/sites-enabled"]
    )
    for d in vhost_dirs:
        if os.path.isdir(d) and os.access(d, os.W_OK):
            sys_conf = os.path.join(d, f"{row.domain}.conf")
            with open(sys_conf, "w", encoding="utf-8") as f:
                f.write(config_text + "\n")
            written_paths.append(sys_conf)
            break

    syntax_ok = True
    syntax_output = "Config saved locally."
    if engine.lower() == "nginx":
        nginx_bin = shutil.which("nginx") or ("/opt/homebrew/bin/nginx" if os.path.exists("/opt/homebrew/bin/nginx") else None)
        if nginx_bin:
            proc = subprocess.run([nginx_bin, "-t"], capture_output=True, text=True, timeout=5)
            syntax_ok = proc.returncode == 0
            syntax_output = (proc.stderr or proc.stdout or "").strip()
            if syntax_ok:
                subprocess.run([nginx_bin, "-s", "reload"], capture_output=True, text=True, timeout=5)

    return {
        "success": syntax_ok,
        "written_paths": written_paths,
        "output": syntax_output,
        "message": f"{engine} configuration saved" + (f" ({written_paths[0]})" if written_paths else ""),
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
        row.domain = domain
        await db.commit()
        await db.refresh(row)

    resolved_ips: List[str] = []
    try:
        infos = socket.getaddrinfo(domain, None)
        resolved_ips = sorted({info[4][0] for info in infos if info and info[4]})
    except Exception:
        resolved_ips = []

    try:
        host_ip = socket.gethostbyname(socket.gethostname())
    except Exception:
        host_ip = "127.0.0.1"

    is_local = domain.endswith(".localhost") or domain == "localhost"
    dns_matched = is_local or (host_ip in resolved_ips) or ("127.0.0.1" in resolved_ips)

    return {
        "success": True,
        "domain": domain,
        "resolved_ips": resolved_ips,
        "host_ip": host_ip,
        "dns_matched": dns_matched,
        "dns_record_hint": f"Add an A record for {domain} → {host_ip}" if not dns_matched else f"{domain} resolves to this server.",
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
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(select(Website).where(Website.id == site_id))
    row = res.scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Website not found")
    dom = row.domain
    src = row.source_app or ""
    await db.delete(row)
    await db.commit()
    emit_sync_event("website", "deleted", project_name=src, domain=dom)
    return {"success": True, "id": site_id}
