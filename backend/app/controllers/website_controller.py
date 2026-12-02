import json
import os
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.core.config import settings
from app.db.database import get_db
from app.models.settings import DeployedApp, Website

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
    envVars: str = ""
    database: str = "None"
    serverConfigs: Dict[str, str] = {}
    sourceApp: Optional[str] = None


def _serialize_website(row: Website) -> Dict[str, Any]:
    try:
        server_configs = json.loads(row.server_configs or "{}")
    except Exception:
        server_configs = {}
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
        "envVars": row.env_vars or "",
        "database": row.database or "None",
        "serverConfigs": server_configs if isinstance(server_configs, dict) else {},
        "sourceApp": row.source_app,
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
    row = q.scalar_one_or_none()
    if row:
        row.active = active
        row.mode = mode_label
        row.port = str(port)
        row.root = doc_root
        row.target = f"http://127.0.0.1:{port}"
        row.source_app = app_name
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
            env_enabled=False,
            env_vars="",
            database="None",
            server_configs="{}",
            source_app=app_name,
        )
        db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


@router.get("")
async def list_websites(db: AsyncSession = Depends(get_db)) -> List[Dict[str, Any]]:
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
    return [_serialize_website(r) for r in res.scalars().all()]


@router.post("")
async def create_website(payload: WebsitePayload, db: AsyncSession = Depends(get_db)):
    domain = payload.domain.strip().lower()
    existing = await db.execute(select(Website).where(Website.domain == domain))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="This domain already exists.")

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
        env_vars=payload.envVars,
        database=payload.database,
        server_configs=json.dumps(payload.serverConfigs or {}),
        source_app=payload.sourceApp,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return _serialize_website(row)


@router.put("/{site_id}")
async def update_website(site_id: int, payload: WebsitePayload, db: AsyncSession = Depends(get_db)):
    res = await db.execute(select(Website).where(Website.id == site_id))
    row = res.scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Website not found")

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
    row.env_vars = payload.envVars
    row.database = payload.database
    row.server_configs = json.dumps(payload.serverConfigs or {})
    await db.commit()
    await db.refresh(row)
    return _serialize_website(row)


@router.post("/{site_id}/toggle")
async def toggle_website(site_id: int, db: AsyncSession = Depends(get_db)):
    res = await db.execute(select(Website).where(Website.id == site_id))
    row = res.scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Website not found")

    row.active = not bool(row.active)
    await db.commit()
    await db.refresh(row)
    return _serialize_website(row)


@router.delete("/{site_id}")
async def delete_website(site_id: int, db: AsyncSession = Depends(get_db)):
    res = await db.execute(select(Website).where(Website.id == site_id))
    row = res.scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Website not found")
    await db.delete(row)
    await db.commit()
    return {"success": True, "id": site_id}
