import base64
import json
import re
import secrets
import time
from datetime import datetime
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.controllers.auth_controller import require_admin
from app.db.database import get_db
from app.models.settings import (
    AnsiblePlaybook,
    CloudConnection,
    CloudWebhook,
    DatabaseBackup,
    DeployedApp,
    FirewallRule,
    JenkinsConfig,
    ManagedDatabase,
    ManagedService,
    TunnelConfig,
    Website,
)
from app.models.user import User
from app.services.cloud_storage_service import (
    CloudStorageService,
    STORAGE_PROVIDER_IDS,
    STORAGE_PROVIDER_PRESETS,
    _resolve_google_access_token,
    _resolve_onedrive_access_token,
    complete_google_drive_oauth_callback,
    get_google_drive_oauth_config,
    is_storage_provider,
    render_google_oauth_callback_html,
    save_google_drive_oauth_config,
    start_google_drive_oauth,
)
from app.services.docker_service import DockerService
from app.services.os_manager.factory import os_manager_factory
from app.services.task_queue import TaskQueueManager

router = APIRouter(prefix="/cloud", tags=["Cloud & Remote API Hub"])
public_cloud_router = APIRouter(prefix="/cloud", tags=["Cloud Webhooks"])

PROVIDER_PRESETS: List[Dict[str, Any]] = [
    {
        "id": "crosspanel",
        "name": "Remote CrossPanel Node",
        "category": "panel",
        "description": "Connect another CrossPanel server API to monitor metrics and control its services, Docker, websites, and databases.",
        "default_base_url": "http://127.0.0.1:8000/api",
        "auth_type": "bearer",
        "auth_header": "Authorization",
        "token_hint": "JWT Bearer token or CrossPanel X-API-Key",
        "sample_endpoints": [
            {"label": "System Status", "method": "GET", "path": "/system/status"},
            {"label": "Services List", "method": "GET", "path": "/service/list"},
            {"label": "Websites List", "method": "GET", "path": "/websites"},
            {"label": "Docker Containers", "method": "GET", "path": "/docker/containers"},
            {"label": "Databases List", "method": "GET", "path": "/database/list"},
        ],
    },
    {
        "id": "cloudflare",
        "name": "Cloudflare API v4",
        "category": "dns",
        "description": "Manage Cloudflare DNS zones, auto-provision Zero Trust Named Tunnels + CNAME records, create DNS records, and purge edge cache.",
        "default_base_url": "https://api.cloudflare.com/client/v4",
        "auth_type": "bearer",
        "auth_header": "Authorization",
        "token_hint": "Cloudflare API Token (Zone:Read/DNS:Edit + Account:Cloudflare Tunnel:Edit)",
        "sample_endpoints": [
            {"label": "Verify Token", "method": "GET", "path": "/user/tokens/verify"},
            {"label": "List Accounts", "method": "GET", "path": "/accounts?per_page=20"},
            {"label": "List DNS Zones", "method": "GET", "path": "/zones?per_page=50"},
        ],
    },
    {
        "id": "ngrok",
        "name": "Ngrok API",
        "category": "dns",
        "description": "Connect Ngrok REST API to auto-fetch tunnel authtokens, reserve custom domains, and launch managed Ngrok tunnels.",
        "default_base_url": "https://api.ngrok.com",
        "auth_type": "bearer",
        "auth_header": "Authorization",
        "token_hint": "Ngrok API Key (from dashboard.ngrok.com/api)",
        "sample_endpoints": [
            {"label": "Reserved Domains", "method": "GET", "path": "/reserved_domains?limit=50"},
            {"label": "Online Endpoints", "method": "GET", "path": "/endpoints?limit=50"},
            {"label": "Tunnel Credentials", "method": "GET", "path": "/credentials?limit=25"},
        ],
    },
    {
        "id": "frp",
        "name": "FRP Server Admin API (frps)",
        "category": "dns",
        "description": "Connect any FRP Server (frps) Admin Dashboard API to monitor active proxies/traffic and auto-configure FRP Clients (frpc).",
        "default_base_url": "http://127.0.0.1:7500",
        "auth_type": "basic",
        "auth_header": "Authorization",
        "token_hint": "Dashboard Basic credentials as user:password (default admin:admin)",
        "sample_endpoints": [
            {"label": "Server Info", "method": "GET", "path": "/api/serverinfo"},
            {"label": "TCP Proxies", "method": "GET", "path": "/api/proxy/tcp"},
            {"label": "HTTP Proxies", "method": "GET", "path": "/api/proxy/http"},
        ],
    },
    {
        "id": "digitalocean",
        "name": "DigitalOcean API v2",
        "category": "compute",
        "description": "Monitor Droplets, inspect IPs/regions/specs, and execute power-on, reboot, or shutdown actions.",
        "default_base_url": "https://api.digitalocean.com/v2",
        "auth_type": "bearer",
        "auth_header": "Authorization",
        "token_hint": "DigitalOcean Personal Access Token",
        "sample_endpoints": [
            {"label": "Account Profile", "method": "GET", "path": "/account"},
            {"label": "List Droplets", "method": "GET", "path": "/droplets?per_page=50"},
            {"label": "List Domains", "method": "GET", "path": "/domains"},
        ],
    },
    {
        "id": "hetzner",
        "name": "Hetzner Cloud API",
        "category": "compute",
        "description": "List Hetzner Cloud servers and trigger power on, reboot, or shutdown lifecycle actions.",
        "default_base_url": "https://api.hetzner.cloud/v1",
        "auth_type": "bearer",
        "auth_header": "Authorization",
        "token_hint": "Hetzner Cloud Project API Token",
        "sample_endpoints": [
            {"label": "List Servers", "method": "GET", "path": "/servers?per_page=50"},
            {"label": "List Volumes", "method": "GET", "path": "/volumes"},
        ],
    },
    {
        "id": "vultr",
        "name": "Vultr API v2",
        "category": "compute",
        "description": "List Vultr cloud instances and control instance start, reboot, or halt actions.",
        "default_base_url": "https://api.vultr.com/v2",
        "auth_type": "bearer",
        "auth_header": "Authorization",
        "token_hint": "Vultr API Key",
        "sample_endpoints": [
            {"label": "Account Info", "method": "GET", "path": "/account"},
            {"label": "List Instances", "method": "GET", "path": "/instances?per_page=50"},
        ],
    },
    {
        "id": "linode",
        "name": "Akamai / Linode API v4",
        "category": "compute",
        "description": "Inspect Linode compute instances and execute boot, reboot, or shutdown actions.",
        "default_base_url": "https://api.linode.com/v4",
        "auth_type": "bearer",
        "auth_header": "Authorization",
        "token_hint": "Linode Personal Access Token",
        "sample_endpoints": [
            {"label": "Profile", "method": "GET", "path": "/profile"},
            {"label": "Linode Instances", "method": "GET", "path": "/linode/instances"},
        ],
    },
    {
        "id": "upcloud",
        "name": "UpCloud API v1.3",
        "category": "compute",
        "description": "Inspect UpCloud servers and trigger start, restart, or stop operations.",
        "default_base_url": "https://api.upcloud.com/1.3",
        "auth_type": "bearer",
        "auth_header": "Authorization",
        "token_hint": "UpCloud API Token",
        "sample_endpoints": [
            {"label": "List Servers", "method": "GET", "path": "/server"},
            {"label": "Account Details", "method": "GET", "path": "/account"},
        ],
    },
    {
        "id": "github",
        "name": "GitHub REST API",
        "category": "git",
        "description": "Browse repositories, inspect workflow runs, and import repos directly into CrossPanel Git Deploy.",
        "default_base_url": "https://api.github.com",
        "auth_type": "bearer",
        "auth_header": "Authorization",
        "token_hint": "GitHub Personal Access Token (repo + actions scope)",
        "sample_endpoints": [
            {"label": "Authenticated User", "method": "GET", "path": "/user"},
            {"label": "My Repositories", "method": "GET", "path": "/user/repos?sort=updated&per_page=25"},
        ],
    },
    {
        "id": "gitlab",
        "name": "GitLab REST API v4",
        "category": "git",
        "description": "List GitLab projects and send repositories directly into CrossPanel Deployments.",
        "default_base_url": "https://gitlab.com/api/v4",
        "auth_type": "api_key",
        "auth_header": "PRIVATE-TOKEN",
        "token_hint": "GitLab Personal Access Token (PRIVATE-TOKEN)",
        "sample_endpoints": [
            {"label": "Current User", "method": "GET", "path": "/user"},
            {"label": "Member Projects", "method": "GET", "path": "/projects?membership=true&per_page=25"},
        ],
    },
    {
        "id": "vercel",
        "name": "Vercel API",
        "category": "paas",
        "description": "Inspect Vercel projects, domains, and recent deployment status.",
        "default_base_url": "https://api.vercel.com",
        "auth_type": "bearer",
        "auth_header": "Authorization",
        "token_hint": "Vercel Personal Access Token",
        "sample_endpoints": [
            {"label": "Current User", "method": "GET", "path": "/v2/user"},
            {"label": "Projects", "method": "GET", "path": "/v9/projects?limit=30"},
        ],
    },
    {
        "id": "netlify",
        "name": "Netlify API",
        "category": "paas",
        "description": "Inspect Netlify sites and trigger immediate site builds via REST API.",
        "default_base_url": "https://api.netlify.com/api/v1",
        "auth_type": "bearer",
        "auth_header": "Authorization",
        "token_hint": "Netlify Personal Access Token",
        "sample_endpoints": [
            {"label": "Current User", "method": "GET", "path": "/user"},
            {"label": "List Sites", "method": "GET", "path": "/sites?per_page=30"},
        ],
    },
    {
        "id": "render",
        "name": "Render API v1",
        "category": "paas",
        "description": "List Render services and trigger manual deploys or service restarts.",
        "default_base_url": "https://api.render.com/v1",
        "auth_type": "bearer",
        "auth_header": "Authorization",
        "token_hint": "Render API Key",
        "sample_endpoints": [
            {"label": "Owners", "method": "GET", "path": "/owners?limit=10"},
            {"label": "List Services", "method": "GET", "path": "/services?limit=30"},
        ],
    },
    {
        "id": "coolify",
        "name": "Coolify API v1",
        "category": "panel",
        "description": "Manage self-hosted Coolify servers, applications, and container deployments.",
        "default_base_url": "https://app.coolify.io/api/v1",
        "auth_type": "bearer",
        "auth_header": "Authorization",
        "token_hint": "Coolify API Bearer Token",
        "sample_endpoints": [
            {"label": "Coolify Version", "method": "GET", "path": "/version"},
            {"label": "Applications", "method": "GET", "path": "/applications"},
        ],
    },
    {
        "id": "portainer",
        "name": "Portainer API",
        "category": "panel",
        "description": "Connect to a Portainer server to inspect Docker endpoints and stacks.",
        "default_base_url": "https://portainer.example.com/api",
        "auth_type": "api_key",
        "auth_header": "X-API-Key",
        "token_hint": "Portainer Access Token (X-API-Key)",
        "sample_endpoints": [
            {"label": "System Status", "method": "GET", "path": "/status"},
            {"label": "Docker Endpoints", "method": "GET", "path": "/endpoints"},
        ],
    },
    {
        "id": "dokploy",
        "name": "Dokploy API",
        "category": "panel",
        "description": "Connect to a Dokploy host via x-api-key header to inspect projects and deployments.",
        "default_base_url": "https://dokploy.example.com/api",
        "auth_type": "api_key",
        "auth_header": "x-api-key",
        "token_hint": "Dokploy User API Key",
        "sample_endpoints": [
            {"label": "Projects", "method": "GET", "path": "/project.all"},
        ],
    },
    {
        "id": "railway",
        "name": "Railway GraphQL API",
        "category": "paas",
        "description": "Query Railway projects and environments using GraphQL POST requests.",
        "default_base_url": "https://backboard.railway.app/graphql/v2",
        "auth_type": "bearer",
        "auth_header": "Authorization",
        "token_hint": "Railway Account or Project Token",
        "sample_endpoints": [
            {
                "label": "GraphQL Me + Projects",
                "method": "POST",
                "path": "/",
                "body": {"query": "{ me { id email projects { edges { node { id name } } } } }"},
            }
        ],
    },
    {
        "id": "discord",
        "name": "Discord / Slack Alert Webhook",
        "category": "notify",
        "description": "Send deployment alerts, backup confirmations, and health notifications to Discord or Slack.",
        "default_base_url": "https://discord.com/api/webhooks/YOUR_ID/YOUR_TOKEN",
        "auth_type": "none",
        "auth_header": "Authorization",
        "token_hint": "No extra token needed (secret lives inside webhook URL)",
        "sample_endpoints": [
            {
                "label": "Send Test Alert",
                "method": "POST",
                "path": "",
                "body": {"content": "CrossPanel Cloud Hub connected successfully!"},
            }
        ],
    },
    {
        "id": "custom",
        "name": "Custom Cloud / REST API",
        "category": "custom",
        "description": "Connect any AWS proxy, Proxmox, OpenStack, n8n, or internal REST API.",
        "default_base_url": "https://",
        "auth_type": "bearer",
        "auth_header": "Authorization",
        "token_hint": "Bearer token, API key, or choose None",
        "sample_endpoints": [
            {"label": "Root Health Check", "method": "GET", "path": "/"},
        ],
    },
]


class CloudConnectionCreate(BaseModel):
    name: str
    provider: str = "custom"
    base_url: str
    auth_type: str = "bearer"
    auth_header: str = "Authorization"
    api_token: str = ""
    region: str = ""
    meta: Optional[Dict[str, Any]] = None


class CloudConnectionUpdate(BaseModel):
    name: Optional[str] = None
    provider: Optional[str] = None
    base_url: Optional[str] = None
    auth_type: Optional[str] = None
    auth_header: Optional[str] = None
    api_token: Optional[str] = None
    region: Optional[str] = None
    meta: Optional[Dict[str, Any]] = None


class CloudActionRequest(BaseModel):
    action: str
    target_id: Optional[str] = None
    params: Optional[Dict[str, Any]] = None


class UniversalApiRequest(BaseModel):
    method: str = "GET"
    path: str = "/"
    headers: Optional[Dict[str, str]] = None
    body: Optional[Any] = None


class CloudWebhookCreate(BaseModel):
    name: str
    feature: str
    action: str
    target: str = ""
    secret: str = ""
    enabled: bool = True


class CloudWebhookUpdate(BaseModel):
    name: Optional[str] = None
    feature: Optional[str] = None
    action: Optional[str] = None
    target: Optional[str] = None
    secret: Optional[str] = None
    enabled: Optional[bool] = None


class LocalFeatureControlRequest(BaseModel):
    feature: str
    action: str
    target: str = ""
    params: Optional[Dict[str, Any]] = None
    conn_id: Optional[int] = None


class RemoteCrossPanelLoginRequest(BaseModel):
    base_url: str
    username: str
    password: str
    otp_code: Optional[str] = None
    conn_id: Optional[int] = None
    name: Optional[str] = None
    region: Optional[str] = None


def _normalize_token(token: str) -> str:
    cleaned = re.sub(r"[\r\n\t]+", "", (token or "").strip()).strip("\"'“”‘’")
    # Remove any accidental duplicate 'Bearer ' prefix when pasted
    if cleaned.lower().startswith("bearer "):
        cleaned = cleaned[7:].strip()
    return cleaned


def _parse_conn_meta(conn: CloudConnection) -> Dict[str, Any]:
    try:
        meta = json.loads(conn.meta_json or "{}")
        return meta if isinstance(meta, dict) else {}
    except Exception:
        return {}


def _cf_account_id(conn: CloudConnection) -> str:
    meta = _parse_conn_meta(conn)
    acct = str(meta.get("account_id") or "").strip()
    if acct:
        return acct
    reg = (conn.region or "").strip()
    if re.fullmatch(r"[a-f0-9]{32}", reg, flags=re.IGNORECASE):
        return reg
    return ""


def _extract_api_error(res: Dict[str, Any], prefix: str = "") -> str:
    if res.get("error"):
        base = str(res["error"])
        return f"{prefix}: {base}" if prefix else base
    code = res.get("status_code") or 0
    data = res.get("data")
    detail = ""
    if isinstance(data, dict):
        if isinstance(data.get("detail"), str) and data["detail"].strip():
            detail = data["detail"].strip()
        elif isinstance(data.get("detail"), list) and data["detail"]:
            first = data["detail"][0]
            if isinstance(first, dict):
                detail = str(first.get("msg") or first.get("detail") or first)
            else:
                detail = str(first)
        elif isinstance(data.get("message"), str) and data["message"].strip():
            detail = data["message"].strip()
        elif isinstance(data.get("error"), str) and data["error"].strip():
            detail = data["error"].strip()
        elif isinstance(data.get("error"), dict) and isinstance(data["error"].get("message"), str):
            detail = data["error"]["message"].strip()
        elif isinstance(data.get("errors"), list) and data["errors"]:
            first = data["errors"][0]
            if isinstance(first, dict):
                detail = str(first.get("message") or first.get("detail") or first)
            else:
                detail = str(first)
    elif isinstance(data, str) and data.strip():
        detail = data.strip()[:160]
    head = f"HTTP {code}" if code else "Request failed"
    if prefix:
        head = f"{prefix} ({head})"
    return f"{head} — {detail}" if detail else head


def _mask_token(token: str) -> str:
    if not token:
        return ""
    if len(token) <= 8:
        return "••••••••"
    return f"{token[:4]}••••{token[-4:]}"


def _serialize_conn(row: CloudConnection) -> Dict[str, Any]:
    try:
        meta = json.loads(row.meta_json or "{}")
    except Exception:
        meta = {}
    safe_meta: Dict[str, Any] = {}
    if isinstance(meta, dict):
        for k, v in meta.items():
            if k in ("client_secret", "refresh_token", "access_token") and v:
                safe_meta[f"has_{k}"] = True
                continue
            safe_meta[k] = v
    return {
        "id": row.id,
        "name": row.name,
        "provider": row.provider,
        "base_url": row.base_url,
        "auth_type": row.auth_type or "bearer",
        "auth_header": row.auth_header or "Authorization",
        "has_token": bool(row.api_token),
        "masked_token": _mask_token(row.api_token or ""),
        "region": row.region or "",
        "status": row.status or "pending",
        "last_message": row.last_message or "",
        "last_checked": row.last_checked.isoformat() if row.last_checked else None,
        "meta": safe_meta,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _serialize_hook(row: CloudWebhook) -> Dict[str, Any]:
    return {
        "id": row.id,
        "name": row.name,
        "hook_token": row.hook_token,
        "trigger_url": f"/api/cloud/trigger/{row.hook_token}",
        "has_secret": bool(row.secret),
        "feature": row.feature,
        "action": row.action,
        "target": row.target or "",
        "enabled": bool(row.enabled),
        "run_count": int(row.run_count or 0),
        "last_triggered": row.last_triggered.isoformat() if row.last_triggered else None,
        "last_status": row.last_status or "ready",
        "last_message": row.last_message or "",
    }


def _validate_base_url(url: str, provider: str = "") -> str:
    cleaned = (url or "").strip().rstrip("/")
    if provider == "ftp_storage":
        if "://" not in cleaned and cleaned:
            cleaned = f"ftp://{cleaned}"
        parsed = urlparse(cleaned)
        if parsed.scheme not in ("ftp", "ftps", "sftp", "http", "https") or not parsed.hostname:
            raise HTTPException(status_code=400, detail="Enter a valid FTP/FTPS/SFTP URL or hostname (e.g. ftp://host:21 or sftp://host:22).")
        return cleaned
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise HTTPException(status_code=400, detail="Enter a valid HTTP or HTTPS Base URL.")
    if provider == "crosspanel" and not parsed.path.rstrip("/").endswith("/api"):
        cleaned = f"{cleaned}/api"
    return cleaned


def _build_headers(conn: CloudConnection, extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    headers: Dict[str, str] = {"Accept": "application/json", "User-Agent": "CrossPanel/2.0"}
    prov = (conn.provider or "").lower()
    if prov == "ngrok" or "ngrok.com" in (conn.base_url or "").lower():
        headers["Ngrok-Version"] = "2"
    token = _normalize_token(conn.api_token or "")
    auth_type = (conn.auth_type or "bearer").lower()
    header_name = (conn.auth_header or "Authorization").strip()
    meta = _parse_conn_meta(conn)

    if token and auth_type != "none":
        # Cloudflare Authorization header ALWAYS requires Bearer prefix (including cfat_ account tokens)
        if header_name.lower() == "authorization" and (
            auth_type == "bearer" or prov == "cloudflare" or token.startswith("cfat_")
        ):
            headers[header_name] = token if token.lower().startswith("bearer ") else f"Bearer {token}"
        elif auth_type == "bearer":
            headers[header_name] = token if token.lower().startswith("bearer ") else f"Bearer {token}"
        elif auth_type == "basic":
            if token.lower().startswith("basic "):
                headers[header_name] = token
            else:
                b64 = base64.b64encode(token.encode("utf-8")).decode("ascii")
                headers[header_name] = f"Basic {b64}"
        else:
            headers[header_name] = token

        if prov == "crosspanel" and token.startswith("cp_"):
            headers["X-API-Key"] = token

    if prov == "cloudflare" and header_name.lower() == "x-auth-key" and meta.get("auth_email"):
        headers["X-Auth-Email"] = str(meta["auth_email"]).strip()

    if extra:
        for ek, ev in extra.items():
            for existing_k in [k for k in headers if k.lower() == ek.lower()]:
                del headers[existing_k]
            headers[ek] = ev
    return headers


def _join_url(base_url: str, path: str) -> str:
    if path.startswith("http://") or path.startswith("https://"):
        b = urlparse(base_url)
        p = urlparse(path)
        if b.netloc != p.netloc:
            raise HTTPException(status_code=400, detail="Target URL host must match the connected Base URL host.")
        return path
    if not path or path == "/":
        return base_url.rstrip("/") if not path else (base_url if base_url.endswith("/") else f"{base_url.rstrip('/')}/")
    if not path.startswith("/"):
        path = "/" + path
    return f"{base_url.rstrip('/')}{path}"


async def _cloud_http(
    conn: CloudConnection,
    method: str,
    path: str,
    json_body: Any = None,
    extra_headers: Optional[Dict[str, str]] = None,
    timeout: float = 15.0,
) -> Dict[str, Any]:
    url = _join_url(conn.base_url, path)
    headers = _build_headers(conn, extra_headers)
    prov = (conn.provider or "").strip().lower()
    if prov in ("google_drive", "onedrive"):
        try:
            meta = _parse_conn_meta(conn)
            fresh_token = (
                await _resolve_google_access_token(conn, meta)
                if prov == "google_drive"
                else await _resolve_onedrive_access_token(conn, meta)
            )
            if fresh_token:
                headers["Authorization"] = f"Bearer {fresh_token}"
        except Exception as exc:
            return {
                "ok": False,
                "status_code": 401,
                "latency_ms": 0.0,
                "url": url,
                "data": None,
                "error": str(exc),
            }
    t0 = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            resp = await client.request(method.upper(), url, headers=headers, json=json_body)
        elapsed_ms = round((time.monotonic() - t0) * 1000, 1)
        try:
            data = resp.json()
        except Exception:
            data = resp.text
        return {
            "ok": 200 <= resp.status_code < 300,
            "status_code": resp.status_code,
            "latency_ms": elapsed_ms,
            "url": url,
            "data": data,
        }
    except Exception as e:
        elapsed_ms = round((time.monotonic() - t0) * 1000, 1)
        return {
            "ok": False,
            "status_code": 0,
            "latency_ms": elapsed_ms,
            "url": url,
            "data": None,
            "error": str(e),
        }


async def _resolve_bridge_admin(db: AsyncSession) -> User:
    res = await db.execute(select(User).order_by(User.id.asc()))
    for u in res.scalars().all():
        if (u.role or "").lower() in ("superadmin", "administrator", "admin") and u.status == "active":
            return u
    return User(id=1, username="cloud-bridge", role="admin", status="active")


async def _find_website(db: AsyncSession, tgt: str) -> Optional[Website]:
    if not tgt:
        return None
    if tgt.isdigit():
        by_id = await db.get(Website, int(tgt))
        if by_id:
            return by_id
    res = await db.execute(select(Website).where(Website.domain == tgt.lower()))
    return res.scalar_one_or_none()


async def _execute_local_panel_feature(
    db: AsyncSession,
    feature: str,
    action: str,
    target: str,
    params: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Unified dispatcher enabling Cloud / Webhook control across all CrossPanel features."""
    feat = feature.strip().lower()
    act = action.strip().lower()
    tgt = target.strip()
    opts = params or {}

    try:
        if feat == "service":
            from app.controllers import service_controller

            if act == "list":
                svcs = await service_controller.list_services(db=db)
                running = sum(1 for s in svcs if s.get("is_active"))
                return {"success": True, "message": f"{running}/{len(svcs)} services active", "data": svcs}
            if not tgt:
                return {"success": False, "message": "Service target name is required (e.g. nginx, mariadb)."}
            if act == "logs":
                logs_res = await service_controller.get_service_logs(
                    tgt, mode=opts.get("mode"), lines=int(opts.get("lines") or 80), db=db
                )
                return {"success": True, "message": f"Fetched logs for {tgt}", "data": logs_res}
            if act == "status":
                st = await os_manager_factory.get_service_status(tgt)
                state = "running" if st.get("is_active") else ("stopped" if st.get("installed") else "not installed")
                return {"success": True, "message": f"Service {tgt} is {state}", "data": st}
            req = service_controller.ServiceActionRequest(mode=opts.get("mode"))
            if act == "start":
                res = await service_controller.start_service(tgt, req, db)
            elif act == "stop":
                res = await service_controller.stop_service(tgt, req, db)
            elif act == "restart":
                res = await service_controller.restart_service(tgt, req, db)
            else:
                return {"success": False, "message": f"Unsupported service action '{act}'."}
            msg = res.get("message") or (f"Terminal required: {res.get('command')}" if res.get("requires_terminal") else f"Service {tgt} {act} executed.")
            return {"success": bool(res.get("success")) or bool(res.get("requires_terminal")), "message": msg, "data": res}

        if feat == "docker":
            if act == "list":
                containers = await DockerService.list_containers()
                return {"success": True, "message": f"{len(containers)} Docker containers found", "data": containers}
            if act == "prune_volumes":
                res = await DockerService.run_cmd(["docker", "volume", "prune", "-f"])
                return {"success": bool(res.get("success")), "message": res.get("stdout") or res.get("stderr") or "Docker volume prune finished", "data": res}
            if not tgt:
                return {"success": False, "message": "Docker container name or ID is required."}
            if act == "logs":
                lines = int(opts.get("lines") or 80)
                logs = await DockerService.get_container_logs(tgt, lines=lines)
                return {"success": True, "message": f"Fetched {len(logs.splitlines())} log lines for {tgt}", "data": {"logs": logs}}
            if act == "status":
                containers = await DockerService.list_containers()
                match = next((c for c in containers if tgt in (c.get("Names") or "", c.get("ID") or "")), None)
                return {"success": match is not None, "message": f"{tgt}: {match.get('State') if match else 'not found'}", "data": match}
            if act == "start":
                res = await DockerService.start_container(tgt)
            elif act == "stop":
                res = await DockerService.stop_container(tgt)
            elif act == "restart":
                res = await DockerService.restart_container(tgt)
            else:
                return {"success": False, "message": f"Unsupported docker action '{act}'."}
            return {"success": bool(res.get("success")), "message": res.get("message") or f"Docker {tgt} {act} executed.", "data": res}

        if feat == "website":
            from app.controllers import website_controller

            admin_user = await _resolve_bridge_admin(db)
            if act == "list":
                sites = await website_controller.list_websites(admin_user, db)
                return {"success": True, "message": f"{len(sites)} configured websites", "data": sites}
            site = await _find_website(db, tgt)
            if not site:
                return {"success": False, "message": f"Website '{tgt}' not found."}
            if act == "logs":
                logs_res = await website_controller.get_website_logs(
                    site.id, lines=int(opts.get("lines") or 100), current_user=admin_user, db=db
                )
                return {"success": True, "message": f"Fetched logs for {site.domain}", "data": logs_res}
            if act == "status":
                return {"success": True, "message": f"{site.domain}: {'active' if site.active else 'stopped'} (SSL: {'on' if site.ssl else 'off'})", "data": {"id": site.id, "domain": site.domain, "active": bool(site.active), "ssl": bool(site.ssl)}}
            if act == "start" and site.active:
                return {"success": True, "message": f"Website {site.domain} is already running."}
            if act == "stop" and not site.active:
                return {"success": True, "message": f"Website {site.domain} is already stopped."}
            if act in ("toggle", "start", "stop"):
                updated = await website_controller.toggle_website(site.id, admin_user, db)
                return {"success": True, "message": f"Website {site.domain} {'started' if updated.get('active') else 'stopped'}.", "data": updated}
            if act == "issue_ssl":
                ssl_res = await website_controller.issue_website_ssl(site.id, admin_user, db)
                return {"success": True, "message": ssl_res.get("message") or f"SSL active for {site.domain}", "data": ssl_res}
            return {"success": False, "message": f"Unsupported website action '{act}'."}

        if feat == "database":
            from app.controllers import database_controller

            admin_user = await _resolve_bridge_admin(db)
            if act == "list":
                dbs = await database_controller.list_databases(admin_user, db)
                engines = await database_controller.list_database_engines()
                backups = await database_controller.list_backups(db)
                return {
                    "success": True,
                    "message": f"{len(dbs)} databases · {len(engines)} engines · {len(backups)} backups",
                    "data": {"databases": dbs, "engines": engines, "backups": backups},
                }
            if not tgt:
                return {"success": False, "message": "Database or engine target name is required."}
            if act == "backup":
                bak = await database_controller.create_database_backup(tgt, db)
                return {"success": bool(bak.get("success")), "message": bak.get("message") or f"Backup created for {tgt}", "data": bak}
            if act in ("start", "stop", "restart"):
                eng_res = await database_controller.control_database_engine(tgt, act, database_controller.EngineActionRequest(mode=opts.get("mode")), None)
                return {"success": bool(eng_res.get("success")) or bool(eng_res.get("requires_terminal")), "message": eng_res.get("message") or f"Database engine {tgt} {act} executed.", "data": eng_res}
            return {"success": False, "message": f"Unsupported database action '{act}'."}

        if feat == "deploy":
            from app.controllers import deploy_controller

            if act == "list":
                apps = (await db.execute(select(DeployedApp).order_by(DeployedApp.id.desc()))).scalars().all()
                return {
                    "success": True,
                    "message": f"{len(apps)} deployed apps",
                    "data": [
                        {
                            "id": a.id,
                            "name": a.name,
                            "template_name": a.template_name,
                            "status": a.status,
                            "port": a.port,
                            "source_url": a.source_url,
                            "mode": "native" if a.source_url == "native" or (a.container_id or "").startswith("native:") else "docker",
                        }
                        for a in apps
                    ],
                }
            if not tgt:
                return {"success": False, "message": "Deployed app name or ID is required."}
            if tgt.isdigit():
                app_row = await db.get(DeployedApp, int(tgt))
            else:
                app_row = (await db.execute(select(DeployedApp).where(DeployedApp.name == tgt))).scalar_one_or_none()
            if not app_row:
                return {"success": False, "message": f"Deployed app '{tgt}' not found."}
            if act == "logs":
                logs_res = await deploy_controller.get_app_logs(app_row.id, lines=int(opts.get("lines") or 100), db=db)
                return {"success": True, "message": f"Fetched logs for {app_row.name}", "data": logs_res}
            if act in ("start", "stop", "restart"):
                ctrl = await deploy_controller.control_app(app_row.id, act, db)
                return {"success": bool(ctrl.get("success")), "message": ctrl.get("message") or f"App {app_row.name} {act} executed.", "data": ctrl}
            return {"success": False, "message": f"Unsupported deploy action '{act}'."}

        if feat == "tunnel":
            from app.controllers import tunnel_controller
            from app.schemas.deploy_schemas import TunnelCreateRequest

            if act == "list":
                tunnels = await tunnel_controller.list_tunnels(db)
                return {"success": True, "message": f"{len(tunnels)} tunnels configured", "data": tunnels}
            if act == "create":
                name = str(opts.get("name") or tgt or f"tunnel-{secrets.token_hex(3)}").strip()
                t_type = str(opts.get("tunnel_type") or "cloudflare").lower()
                local_port = int(opts.get("local_port") or 80)
                auth_tok = str(opts.get("auth_token") or "")
                conn_id_val = int(opts["cloud_connection_id"]) if opts.get("cloud_connection_id") else None
                out = await tunnel_controller.create_tunnel(
                    TunnelCreateRequest(
                        name=name,
                        tunnel_type=t_type,
                        local_port=local_port,
                        auth_token=auth_tok,
                        connect_mode=str(opts.get("connect_mode") or ("auto_cloud" if conn_id_val else "manual")),
                        cloud_connection_id=conn_id_val,
                    ),
                    db,
                )
                tun = out.get("tunnel") or {}
                return {"success": True, "message": f"Tunnel '{name}' started ({tun.get('remote_url') or 'pending'})", "data": out}
            if act == "start":
                if not tgt:
                    return {"success": False, "message": "Tunnel ID or name is required."}
                out = await tunnel_controller.start_tunnel(tgt, db)
                tun = out.get("tunnel") or {}
                return {"success": bool(out.get("success", True)), "message": out.get("message") or f"Tunnel '{tgt}' started ({tun.get('remote_url') or ''})", "data": out}
            if act == "stop":
                if not tgt:
                    return {"success": False, "message": "Tunnel ID or name is required."}
                out = await tunnel_controller.stop_tunnel(tgt, db)
                return {"success": True, "message": out.get("message") or f"Tunnel '{tgt}' stopped.", "data": out}
            return {"success": False, "message": f"Unsupported tunnel action '{act}'."}

        if feat == "firewall":
            from app.controllers import system_controller

            if act == "list":
                rules = await system_controller.get_firewall_rules(db)
                serialized = [
                    {
                        **r,
                        "created_at": r["created_at"].isoformat() if isinstance(r.get("created_at"), datetime) else r.get("created_at"),
                    }
                    for r in rules
                ]
                return {"success": True, "message": f"{len(serialized)} firewall rules", "data": serialized}
            if act == "add":
                port = str(opts.get("port") or tgt).strip()
                if not port:
                    return {"success": False, "message": "Port is required to add a firewall rule."}
                name = str(opts.get("name") or f"cloud-port-{port}")
                proto = str(opts.get("protocol") or "TCP")
                fw_act = str(opts.get("rule_action") or "ALLOW")
                os_res = await os_manager_factory.add_firewall_rule(name=name, port=port, protocol=proto, action=fw_act, direction="IN")
                db.add(FirewallRule(name=name, port=port, protocol=proto, action=fw_act, direction="IN", enabled=True, os_type=os_manager_factory.os_name))
                await db.commit()
                return {"success": True, "message": f"Firewall rule '{name}' ({fw_act} {port}/{proto}) applied.", "data": os_res}
            if act == "delete":
                if not tgt:
                    return {"success": False, "message": "Rule name or ID is required."}
                os_res = await os_manager_factory.delete_firewall_rule(tgt)
                if tgt.isdigit():
                    rec = await db.get(FirewallRule, int(tgt))
                else:
                    rec = (await db.execute(select(FirewallRule).where(FirewallRule.name == tgt))).scalar_one_or_none()
                if rec:
                    await db.delete(rec)
                    await db.commit()
                return {"success": True, "message": f"Firewall rule '{tgt}' removed.", "data": os_res}
            return {"success": False, "message": f"Unsupported firewall action '{act}'."}

        if feat == "automation":
            from app.controllers import automation_controller

            if act == "list":
                jobs = await automation_controller.list_jenkins_jobs(db)
                pbs = await automation_controller.list_ansible_playbooks(db)
                return {
                    "success": True,
                    "message": f"{len(jobs)} Jenkins jobs · {len(pbs)} Ansible playbooks",
                    "data": {
                        "jenkins": [
                            {
                                "id": j.id,
                                "name": j.name,
                                "url": j.url,
                                "job_name": j.job_name,
                                "last_status": j.last_status,
                                "last_duration": j.last_duration,
                                "last_run": j.last_run.isoformat() if j.last_run else None,
                            }
                            for j in jobs
                        ],
                        "ansible": [
                            {
                                "id": p.id,
                                "name": p.name,
                                "description": p.description,
                                "inventory": p.inventory,
                                "last_status": p.last_status,
                                "last_run": p.last_run.isoformat() if p.last_run else None,
                                "last_output": p.last_output,
                            }
                            for p in pbs
                        ],
                    },
                }
            if act == "trigger_jenkins":
                if not tgt:
                    return {"success": False, "message": "Jenkins job name or ID required."}
                job = await db.get(JenkinsConfig, int(tgt)) if tgt.isdigit() else (await db.execute(select(JenkinsConfig).where(JenkinsConfig.name == tgt))).scalar_one_or_none()
                if not job:
                    return {"success": False, "message": f"Jenkins job '{tgt}' not found."}
                out = await automation_controller.trigger_jenkins_build(job.id, db)
                return {"success": bool(out.get("success")), "message": f"Triggered Jenkins job '{job.name}'", "data": out.get("result")}
            if act == "run_playbook":
                if not tgt:
                    return {"success": False, "message": "Ansible playbook name or ID required."}
                pb = await db.get(AnsiblePlaybook, int(tgt)) if tgt.isdigit() else (await db.execute(select(AnsiblePlaybook).where(AnsiblePlaybook.name == tgt))).scalar_one_or_none()
                if not pb:
                    return {"success": False, "message": f"Ansible playbook '{tgt}' not found."}
                out = await automation_controller.run_ansible_playbook(pb.id, db)
                return {"success": bool(out.get("success")), "message": f"Executed playbook '{pb.name}'", "data": {"output": out.get("output")}}
            return {"success": False, "message": f"Unsupported automation action '{act}'."}

        if feat == "ftp":
            from app.controllers import ftp_controller
            from app.services.ftp_service import FtpServerManager

            if act in ("status", "list"):
                st = FtpServerManager.status()
                accounts = await ftp_controller._load_all_accounts(db)
                return {
                    "success": True,
                    "message": f"FTP server is {'running' if st.get('running') else 'stopped'} ({len(accounts)} accounts)",
                    "data": {**st, "accounts_count": len(accounts)},
                }
            if act == "start":
                accounts = await ftp_controller._load_all_accounts(db)
                if not any(a.get("enabled") for a in accounts):
                    return {"success": False, "message": "Create and enable at least one FTP account in /ftp first."}
                port = int(opts.get("port") or (tgt if tgt.isdigit() else 2121))
                st = FtpServerManager.start(str(opts.get("host") or "0.0.0.0"), port, accounts)
                return {"success": True, "message": f"FTP server started on port {st.get('port', port)}", "data": st}
            if act == "stop":
                st = FtpServerManager.stop()
                return {"success": True, "message": "FTP server stopped.", "data": st}
            return {"success": False, "message": f"Unsupported FTP action '{act}'."}

        if feat == "system":
            from app.controllers import system_controller

            if act == "list":
                stats = await os_manager_factory.get_system_stats()
                procs = await system_controller.list_system_processes(sort_by="cpu", limit=15, search=None)
                hw = await system_controller.get_hardware_diagnostics()
                return {
                    "success": True,
                    "message": f"Host CPU {stats.get('cpu_percent')}% · RAM {stats.get('ram_percent')}%",
                    "data": {
                        "stats": stats,
                        "hardware": hw.model_dump() if hasattr(hw, "model_dump") else hw,
                        "processes": [p.model_dump() if hasattr(p, "model_dump") else p for p in procs],
                    },
                }
            if act == "status":
                stats = await os_manager_factory.get_system_stats()
                return {"success": True, "message": f"Host CPU {stats.get('cpu_percent')}% · RAM {stats.get('ram_percent')}%", "data": stats}
            if act == "hardware":
                hw = await system_controller.get_hardware_diagnostics()
                return {"success": True, "message": "Collected host hardware diagnostics.", "data": hw.model_dump() if hasattr(hw, "model_dump") else hw}
            if act == "processes":
                procs = await system_controller.list_system_processes(sort_by="cpu", limit=15, search=None)
                return {"success": True, "message": f"Top {len(procs)} active processes by CPU", "data": [p.model_dump() if hasattr(p, "model_dump") else p for p in procs]}
            if act == "kill_process":
                if not tgt.isdigit():
                    return {"success": False, "message": "Valid numeric PID required."}
                out = await system_controller.kill_process(int(tgt))
                return {"success": bool(out.get("success")), "message": out.get("message") or f"Terminated PID {tgt}", "data": out}
            return {"success": False, "message": f"Unsupported system action '{act}'."}

        return {"success": False, "message": f"Unsupported panel feature '{feat}'."}
    except HTTPException as exc:
        return {"success": False, "message": str(exc.detail)}
    except Exception as exc:
        return {"success": False, "message": f"{feat}.{act} failed: {exc}"}


@router.get("/providers")
async def list_cloud_providers() -> List[Dict[str, Any]]:
    return [*PROVIDER_PRESETS, *STORAGE_PROVIDER_PRESETS]


@router.get("/capabilities")
async def get_local_panel_capabilities(db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """Return every controllable local CrossPanel feature domain alongside live selectable targets."""
    svc_targets: List[Dict[str, str]] = []
    try:
        rows = (await db.execute(select(ManagedService).order_by(ManagedService.name.asc()))).scalars().all()
        for r in rows:
            svc_targets.append({"value": r.name, "label": f"{r.display_name} ({r.run_mode})"})
    except Exception:
        pass
    if not svc_targets:
        svc_targets = [{"value": n, "label": n} for n in ("nginx", "apache", "php-fpm", "mariadb", "postgresql", "redis")]

    docker_targets: List[Dict[str, str]] = []
    try:
        for c in await DockerService.list_containers():
            name = c.get("Names") or c.get("ID")
            if name:
                docker_targets.append({"value": str(name), "label": f"{name} ({c.get('State') or c.get('Status') or 'container'})"})
    except Exception:
        pass

    website_targets: List[Dict[str, str]] = []
    try:
        for w in (await db.execute(select(Website).order_by(Website.domain.asc()))).scalars().all():
            website_targets.append({"value": w.domain, "label": f"{w.domain} ({'active' if w.active else 'stopped'})"})
    except Exception:
        pass

    db_targets: List[Dict[str, str]] = []
    try:
        for d in (await db.execute(select(ManagedDatabase).order_by(ManagedDatabase.name.asc()))).scalars().all():
            db_targets.append({"value": d.name, "label": f"{d.name} ({d.engine})"})
    except Exception:
        pass

    deploy_targets: List[Dict[str, str]] = []
    try:
        for a in (await db.execute(select(DeployedApp).order_by(DeployedApp.name.asc()))).scalars().all():
            deploy_targets.append({"value": a.name, "label": f"{a.name} ({a.status})"})
    except Exception:
        pass

    tunnel_targets: List[Dict[str, str]] = []
    try:
        for t in (await db.execute(select(TunnelConfig).order_by(TunnelConfig.id.desc()))).scalars().all():
            tunnel_targets.append({"value": str(t.id), "label": f"{t.name} (:{t.local_port})"})
    except Exception:
        pass

    auto_targets: List[Dict[str, str]] = []
    try:
        for j in (await db.execute(select(JenkinsConfig))).scalars().all():
            auto_targets.append({"value": j.name, "label": f"Jenkins: {j.name}"})
        for p in (await db.execute(select(AnsiblePlaybook))).scalars().all():
            auto_targets.append({"value": p.name, "label": f"Ansible: {p.name}"})
    except Exception:
        pass

    fw_targets: List[Dict[str, str]] = []
    try:
        for r in (await db.execute(select(FirewallRule))).scalars().all():
            fw_targets.append({"value": r.name, "label": f"{r.name} ({r.action} {r.port}/{r.protocol})"})
    except Exception:
        pass

    return {
        "features": [
            {
                "id": "service",
                "label": "Services & Daemons",
                "description": "Start, stop, restart, stream logs, or inspect Nginx, Apache, PHP-FPM, MariaDB, Redis, and host services.",
                "actions": ["restart", "start", "stop", "logs", "status", "list"],
                "requires_target": True,
                "target_label": "Service name (e.g. nginx, mariadb)",
                "targets": svc_targets,
            },
            {
                "id": "docker",
                "label": "Docker Containers",
                "description": "Control containers, stream logs, inspect status, or prune unused Docker volumes.",
                "actions": ["restart", "start", "stop", "logs", "status", "list", "prune_volumes"],
                "requires_target": True,
                "target_label": "Container name or ID",
                "targets": docker_targets,
            },
            {
                "id": "website",
                "label": "Websites & SSL",
                "description": "Toggle website status, issue SSL certificates, view logs, or inspect configured virtual hosts.",
                "actions": ["toggle", "start", "stop", "issue_ssl", "logs", "status", "list"],
                "requires_target": True,
                "target_label": "Website domain",
                "targets": website_targets,
            },
            {
                "id": "database",
                "label": "Databases & Backups",
                "description": "Trigger instant database snapshot backups or control SQL/NoSQL database engines.",
                "actions": ["backup", "list", "start", "stop", "restart"],
                "requires_target": True,
                "target_label": "Database name (for backup) or engine (mariadb, postgresql)",
                "targets": db_targets,
            },
            {
                "id": "deploy",
                "label": "Deployed Apps",
                "description": "Start, stop, restart, or inspect logs of deployed native/Docker apps.",
                "actions": ["restart", "start", "stop", "logs", "list"],
                "requires_target": True,
                "target_label": "App name or ID",
                "targets": deploy_targets,
            },
            {
                "id": "tunnel",
                "label": "Network Tunnels",
                "description": "Launch, inspect, or stop Cloudflare/ngrok ingress tunnels.",
                "actions": ["list", "create", "start", "stop"],
                "requires_target": False,
                "target_label": "Tunnel ID or name (optional for list)",
                "targets": tunnel_targets,
            },
            {
                "id": "firewall",
                "label": "Host Firewall",
                "description": "Inspect host firewall rules, open ports, or remove rules remotely.",
                "actions": ["list", "add", "delete"],
                "requires_target": False,
                "target_label": "Port (for add) or rule name (for delete)",
                "targets": fw_targets,
            },
            {
                "id": "automation",
                "label": "Jenkins & Ansible",
                "description": "Trigger CI/CD Jenkins builds or execute Ansible provisioning playbooks.",
                "actions": ["trigger_jenkins", "run_playbook", "list"],
                "requires_target": True,
                "target_label": "Jenkins job or Ansible playbook name",
                "targets": auto_targets,
            },
            {
                "id": "ftp",
                "label": "Local FTP Server",
                "description": "Check FTP daemon status, start, or stop the built-in FTP server.",
                "actions": ["status", "start", "stop"],
                "requires_target": False,
                "target_label": "Optional host/port target",
                "targets": [],
            },
            {
                "id": "system",
                "label": "System Telemetry",
                "description": "Capture host CPU/RAM/disk status, hardware diagnostics, or manage active processes.",
                "actions": ["list", "status", "hardware", "processes", "kill_process"],
                "requires_target": False,
                "target_label": "Optional PID for kill_process",
                "targets": [],
            },
        ]
    }


@router.get("/connections")
async def list_cloud_connections(db: AsyncSession = Depends(get_db)) -> List[Dict[str, Any]]:
    res = await db.execute(select(CloudConnection).order_by(CloudConnection.id.desc()))
    return [_serialize_conn(r) for r in res.scalars().all()]


@router.post("/connections")
async def create_cloud_connection(
    payload: CloudConnectionCreate,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    prov = payload.provider.strip().lower()
    base_url = _validate_base_url(payload.base_url, prov)
    auth_type = payload.auth_type.strip().lower()
    auth_header = payload.auth_header.strip() or "Authorization"
    if prov == "cloudflare" and auth_header.lower() == "authorization" and auth_type == "api_key":
        auth_type = "bearer"
    cleaned_token = _normalize_token(payload.api_token)
    if prov == "crosspanel" and cleaned_token.lower().startswith(("http://", "https://")):
        raise HTTPException(
            status_code=400,
            detail="API Token looks like a URL instead of a token. Use 'Sign in to Remote Node' or paste a CrossPanel JWT Bearer token or cp_live_ API key.",
        )
    row = CloudConnection(
        name=payload.name.strip() or prov.upper(),
        provider=prov,
        base_url=base_url,
        auth_type=auth_type,
        auth_header=auth_header,
        api_token=cleaned_token,
        region=payload.region.strip(),
        status="pending",
        meta_json=json.dumps(payload.meta or {}),
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return _serialize_conn(row)


@router.put("/connections/{conn_id}")
async def update_cloud_connection(
    conn_id: int,
    payload: CloudConnectionUpdate,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    row = await db.get(CloudConnection, conn_id)
    if not row:
        raise HTTPException(status_code=404, detail="Cloud connection not found")

    if payload.name is not None:
        row.name = payload.name.strip()
    if payload.provider is not None:
        row.provider = payload.provider.strip().lower()
    if payload.base_url is not None:
        prov = (payload.provider or row.provider or "").strip().lower()
        row.base_url = _validate_base_url(payload.base_url, prov)
        row.status = "pending"
        row.last_message = ""
    if payload.auth_type is not None:
        row.auth_type = payload.auth_type.strip().lower()
        row.status = "pending"
    if payload.auth_header is not None:
        row.auth_header = payload.auth_header.strip() or "Authorization"
    if (row.provider or "").lower() == "cloudflare" and (row.auth_header or "Authorization").lower() == "authorization" and row.auth_type == "api_key":
        row.auth_type = "bearer"
    if payload.api_token is not None and payload.api_token.strip():
        cleaned_token = _normalize_token(payload.api_token)
        if (row.provider or "").lower() == "crosspanel" and cleaned_token.lower().startswith(("http://", "https://")):
            raise HTTPException(
                status_code=400,
                detail="API Token looks like a URL instead of a token. Use 'Sign in to Remote Node' or paste a CrossPanel JWT Bearer token or cp_live_ API key.",
            )
        row.api_token = cleaned_token
        row.status = "pending"
        row.last_message = ""
    if payload.region is not None:
        row.region = payload.region.strip()
    if payload.meta is not None:
        existing_meta = _parse_conn_meta(row)
        for mk, mv in payload.meta.items():
            if mk in ("client_secret", "refresh_token", "access_token") and not mv:
                continue
            existing_meta[mk] = mv
        row.meta_json = json.dumps(existing_meta)

    await db.commit()
    await db.refresh(row)
    return _serialize_conn(row)


@router.delete("/connections/{conn_id}")
async def delete_cloud_connection(
    conn_id: int,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    row = await db.get(CloudConnection, conn_id)
    if not row:
        raise HTTPException(status_code=404, detail="Cloud connection not found")
    await db.delete(row)
    await db.commit()
    return {"success": True, "id": conn_id}


@router.post("/crosspanel/login")
async def login_remote_crosspanel(
    payload: RemoteCrossPanelLoginRequest,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Authenticate against a remote CrossPanel node and obtain a JWT Bearer token."""
    username = (payload.username or "").strip()
    password = payload.password or ""
    if not username or not password:
        raise HTTPException(status_code=400, detail="Remote CrossPanel username and password are required.")

    base_url = _validate_base_url(payload.base_url, "crosspanel")
    login_url = f"{base_url}/auth/login"
    body: Dict[str, Any] = {"username": username, "password": password}
    if payload.otp_code and payload.otp_code.strip():
        body["otp_code"] = payload.otp_code.strip()

    try:
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
            resp = await client.post(
                login_url,
                headers={"Accept": "application/json", "User-Agent": "CrossPanel/2.0"},
                json=body,
            )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Could not reach remote CrossPanel at {login_url}: {exc}")

    try:
        data = resp.json()
    except Exception:
        data = resp.text

    if not (200 <= resp.status_code < 300):
        err = _extract_api_error({"status_code": resp.status_code, "data": data}, "Remote CrossPanel sign-in failed")
        raise HTTPException(status_code=400 if resp.status_code in (400, 401, 403) else 502, detail=err)

    if isinstance(data, dict) and data.get("requires_2fa"):
        return {
            "success": False,
            "requires_2fa": True,
            "base_url": base_url,
            "message": str(data.get("message") or "Enter the 6-digit 2FA code from your authenticator app."),
        }

    access_token = str(data.get("access_token") or "").strip() if isinstance(data, dict) else ""
    if not access_token:
        raise HTTPException(status_code=502, detail="Remote CrossPanel login response did not include an access_token.")

    remote_user = data.get("user") if isinstance(data, dict) and isinstance(data.get("user"), dict) else {}
    remote_username = str(remote_user.get("username") or username)

    serialized_conn: Optional[Dict[str, Any]] = None
    if payload.conn_id is not None:
        row = await db.get(CloudConnection, payload.conn_id)
        if not row:
            raise HTTPException(status_code=404, detail="Cloud connection not found")
        row.base_url = base_url
        row.auth_type = "bearer"
        row.auth_header = "Authorization"
        row.api_token = access_token
        if payload.name and payload.name.strip():
            row.name = payload.name.strip()
        if payload.region is not None:
            row.region = payload.region.strip()
        meta = _parse_conn_meta(row)
        meta["remote_username"] = remote_username
        if remote_user.get("role"):
            meta["remote_role"] = str(remote_user["role"])
        row.meta_json = json.dumps(meta)
        row.status = "connected"
        row.last_checked = datetime.utcnow()
        row.last_message = f"Authenticated as {remote_username} (JWT Bearer)"[:250]
        await db.commit()
        await db.refresh(row)
        serialized_conn = _serialize_conn(row)

    return {
        "success": True,
        "requires_2fa": False,
        "access_token": access_token,
        "base_url": base_url,
        "user": remote_user,
        "connection": serialized_conn,
        "message": f"Signed in to remote CrossPanel as {remote_username}.",
    }


@router.post("/connections/{conn_id}/test")
async def test_cloud_connection(conn_id: int, db: AsyncSession = Depends(get_db)):
    row = await db.get(CloudConnection, conn_id)
    if not row:
        raise HTTPException(status_code=404, detail="Cloud connection not found")

    task_id = TaskQueueManager.create_task(f"Verify cloud API: {row.name}", category="cloud")
    prov = (row.provider or "custom").lower()
    if prov == "cloudflare" and (row.auth_header or "Authorization").lower() == "authorization" and row.auth_type != "none":
        row.auth_type = "bearer"
    row.api_token = _normalize_token(row.api_token or "")
    cf_acct_id = _cf_account_id(row) if prov == "cloudflare" else ""

    cf_candidates: List[str] = []
    if cf_acct_id:
        cf_candidates.extend([
            f"/accounts/{cf_acct_id}/tokens/verify",
            f"/accounts/{cf_acct_id}/cfd_tunnel?is_deleted=false&per_page=1",
            f"/accounts/{cf_acct_id}",
            f"/zones?account.id={cf_acct_id}&per_page=1",
        ])
    cf_candidates.extend(["/user/tokens/verify", "/accounts?per_page=1", "/zones?per_page=1"])

    test_paths: Dict[str, List[str]] = {
        "crosspanel": ["/system/status", "/service/list"],
        "cloudflare": cf_candidates,
        "ngrok": ["/reserved_domains?limit=1", "/endpoints?limit=1", "/credentials?limit=1"],
        "frp": ["/api/serverinfo"],
        "digitalocean": ["/account", "/droplets?per_page=1", "/regions?per_page=1"],
        "hetzner": ["/servers?per_page=1", "/locations"],
        "vultr": ["/account", "/instances?per_page=1"],
        "linode": ["/profile", "/linode/instances?page=1&page_size=25"],
        "upcloud": ["/account", "/server"],
        "github": ["/user", "/user/repos?per_page=1"],
        "gitlab": ["/user", "/projects?membership=true&per_page=1"],
        "vercel": ["/v2/user", "/v9/projects?limit=1"],
        "netlify": ["/user", "/sites?per_page=1"],
        "render": ["/owners?limit=1", "/services?limit=1"],
        "coolify": ["/version", "/applications"],
        "portainer": ["/status", "/endpoints"],
        "dokploy": ["/project.all"],
        "discord": [""],
        "custom": [""],
    }

    res: Dict[str, Any] = {"ok": False, "status_code": 0, "latency_ms": 0.0, "data": None}
    used_path = ""
    scoped_note = ""

    if is_storage_provider(prov):
        TaskQueueManager.append_log(task_id, f"Testing backup storage provider '{prov}' ({row.base_url}) ...")
        res = await CloudStorageService.test_connection(row)
        row.last_checked = datetime.utcnow()
        if res.get("ok"):
            row.status = "connected"
            row.last_message = str(res.get("message") or f"Connected ({res.get('latency_ms', 0)} ms)")[:250]
            TaskQueueManager.append_log(task_id, f"Connected successfully: {row.last_message}")
            TaskQueueManager.complete_task(task_id, success=True, message=row.last_message)
        else:
            err_text = str(res.get("error") or res.get("message") or "Storage verification failed")
            row.status = "error"
            row.last_message = err_text[:250]
            TaskQueueManager.append_log(task_id, f"Verification failed: {row.last_message}")
            TaskQueueManager.complete_task(task_id, success=False, message=row.last_message)
        await db.commit()
        await db.refresh(row)
        return {
            "success": bool(res.get("ok")),
            "task_id": task_id,
            "status_code": int(res.get("status_code") or (200 if res.get("ok") else 500)),
            "latency_ms": res.get("latency_ms", 0.0),
            "error": None if res.get("ok") else row.last_message,
            "preview": res.get("data"),
            "connection": _serialize_conn(row),
        }

    if prov == "railway":
        res = await _cloud_http(row, "POST", "/", json_body={"query": "{ me { id email } }"})
    else:
        candidates = test_paths.get(prov, [""])
        for idx, path in enumerate(candidates):
            TaskQueueManager.append_log(task_id, f"Testing {prov} endpoint {row.base_url}{path} ...")
            res = await _cloud_http(row, "GET", path)
            used_path = path
            if res["ok"]:
                if idx > 0:
                    scoped_note = f" via {path} (primary check lacked scope)"
                break
            # Fallback to next endpoint when token is account/zone scoped
            fallback_codes = (400, 401, 403, 404) if prov == "cloudflare" else (401, 403, 404)
            if res.get("status_code") not in fallback_codes or idx == len(candidates) - 1:
                break

    row.last_checked = datetime.utcnow()
    err_msg: Optional[str] = None
    if res["ok"]:
        if prov == "cloudflare" and isinstance(res.get("data"), dict):
            meta = _parse_conn_meta(row)
            r_data = res["data"].get("result")
            if not meta.get("account_id"):
                found_id = ""
                found_name = ""
                if isinstance(r_data, list) and r_data:
                    first = r_data[0]
                    if isinstance(first, dict):
                        if isinstance(first.get("account"), dict) and first["account"].get("id"):
                            found_id = str(first["account"]["id"])
                            found_name = str(first["account"].get("name") or "")
                        elif first.get("id") and "accounts" in used_path:
                            found_id = str(first["id"])
                            found_name = str(first.get("name") or "")
                elif isinstance(r_data, dict) and r_data.get("id") and used_path.startswith("/accounts/"):
                    found_id = str(r_data["id"])
                    found_name = str(r_data.get("name") or "")
                if found_id:
                    meta["account_id"] = found_id
                    if found_name:
                        meta["account_name"] = found_name
                    row.meta_json = json.dumps(meta)
        row.status = "connected"
        row.last_message = f"HTTP {res['status_code']} ({res['latency_ms']} ms){scoped_note}"[:250]
        TaskQueueManager.append_log(task_id, f"Connected successfully: {row.last_message}")
        TaskQueueManager.complete_task(task_id, success=True, message=row.last_message)
    else:
        err_msg = _extract_api_error(res)
        if prov == "crosspanel" and res.get("status_code") == 401:
            tok = (row.api_token or "").strip()
            if not tok or tok.lower().startswith(("http://", "https://")):
                err_msg = f"{err_msg} (Saved API token is empty or looks like a URL — click Edit and sign in to the remote CrossPanel node)"
            else:
                err_msg = f"{err_msg} (Remote CrossPanel token invalid or expired — click Edit and sign in to refresh your JWT token)"
        elif prov == "digitalocean" and res.get("status_code") == 403:
            err_msg = f"{err_msg} (ensure DigitalOcean token is active and includes account:read / droplet:read scopes)"
        elif prov == "cloudflare" and not cf_acct_id and (row.api_token or "").startswith("cfat_"):
            err_msg = f"{err_msg} (Cloudflare Account Token 'cfat_...' detected — click Edit and enter your Cloudflare Account ID)"
        row.status = "error"
        row.last_message = err_msg[:250]
        TaskQueueManager.append_log(task_id, f"Verification failed at {used_path or '/'}: {row.last_message}")
        TaskQueueManager.complete_task(task_id, success=False, message=row.last_message)

    await db.commit()
    await db.refresh(row)
    return {
        "success": res["ok"],
        "task_id": task_id,
        "status_code": res["status_code"],
        "latency_ms": res["latency_ms"],
        "error": err_msg,
        "preview": res.get("data"),
        "connection": _serialize_conn(row),
    }


@router.get("/connections/{conn_id}/resources")
async def fetch_cloud_resources(conn_id: int, db: AsyncSession = Depends(get_db)):
    row = await db.get(CloudConnection, conn_id)
    if not row:
        raise HTTPException(status_code=404, detail="Cloud connection not found")

    prov = (row.provider or "custom").lower()
    items: List[Dict[str, Any]] = []
    extra: Dict[str, Any] = {}

    if is_storage_provider(prov):
        listing = await CloudStorageService.list_files(row)
        if not listing.get("success"):
            raise HTTPException(status_code=502, detail=listing.get("message") or "Failed to list remote backup files")
        for f in listing.get("files", []):
            items.append({
                "id": str(f.get("id") or f.get("path") or f.get("name")),
                "name": str(f.get("name") or "backup"),
                "kind": f"{prov.replace('_', ' ').upper()} Backup",
                "status": "stored",
                "detail": f"{f.get('size_label', '')} · {f.get('modified') or f.get('path', '')}".strip(" ·"),
                "actions": [],
            })
        return {"connection": _serialize_conn(row), "items": items, "extra": {"files": listing.get("files", [])}}

    if prov == "crosspanel":
        st_res = await _cloud_http(row, "GET", "/system/status")
        if not st_res["ok"]:
            err = _extract_api_error(st_res, "Remote CrossPanel error")
            if st_res.get("status_code") == 401:
                err = f"{err} — click Edit on this connection and sign in to the remote CrossPanel node."
            raise HTTPException(status_code=502, detail=err)

        svc_res = await _cloud_http(row, "GET", "/service/list")
        dock_res = await _cloud_http(row, "GET", "/docker/containers")
        web_res = await _cloud_http(row, "GET", "/websites")
        db_res = await _cloud_http(row, "GET", "/database/list")

        extra["system_status"] = st_res.get("data")
        for s in (svc_res.get("data") or []) if isinstance(svc_res.get("data"), list) else []:
            items.append({
                "id": s.get("name"),
                "name": s.get("display_name") or s.get("name"),
                "kind": "service",
                "status": "running" if s.get("is_active") else "stopped",
                "detail": f"Port {s.get('default_port') or '-'} · {s.get('run_mode', 'native')}",
                "actions": ["start", "stop", "restart"],
            })
        for c in (dock_res.get("data") or []) if isinstance(dock_res.get("data"), list) else []:
            cname = c.get("Names") or c.get("ID")
            items.append({
                "id": cname,
                "name": cname,
                "kind": "docker",
                "status": str(c.get("State") or c.get("Status") or "unknown").lower(),
                "detail": c.get("Image") or "",
                "actions": ["start", "stop", "restart"],
            })
        for w in (web_res.get("data") or []) if isinstance(web_res.get("data"), list) else []:
            items.append({
                "id": str(w.get("id")),
                "name": w.get("domain"),
                "kind": "website",
                "status": "running" if w.get("active") else "stopped",
                "detail": f"{w.get('engine')} · {w.get('runtime')}",
                "actions": ["toggle"],
            })
        for db_item in (db_res.get("data") or []) if isinstance(db_res.get("data"), list) else []:
            items.append({
                "id": db_item.get("name"),
                "name": db_item.get("name"),
                "kind": "database",
                "status": "active",
                "detail": f"{db_item.get('engine', 'SQL')} · {db_item.get('tables_count', 0)} tables",
                "actions": ["backup_db"],
            })

    elif prov == "cloudflare":
        acct_id = _cf_account_id(row)
        z_path = f"/zones?account.id={acct_id}&per_page=50" if acct_id else "/zones?per_page=50"
        z_res = await _cloud_http(row, "GET", z_path)
        zones = (z_res.get("data") or {}).get("result", []) if z_res.get("ok") and isinstance(z_res.get("data"), dict) else []
        if not acct_id and zones:
            acct_id = str((zones[0].get("account") or {}).get("id") or "")
        if not acct_id:
            acc_res = await _cloud_http(row, "GET", "/accounts?per_page=20")
            if acc_res.get("ok") and isinstance(acc_res.get("data"), dict):
                accts = acc_res["data"].get("result", []) or []
                if accts:
                    acct_id = str(accts[0].get("id") or "")

        tun_res: Dict[str, Any] = {"ok": False}
        if acct_id:
            tun_res = await _cloud_http(row, "GET", f"/accounts/{acct_id}/cfd_tunnel?is_deleted=false&per_page=50")
            if tun_res.get("ok") and isinstance(tun_res.get("data"), dict):
                for t in tun_res["data"].get("result", []) or []:
                    items.append({
                        "id": str(t.get("id") or ""),
                        "name": str(t.get("name") or t.get("id") or "tunnel"),
                        "kind": "cf_tunnel",
                        "status": str(t.get("status") or "inactive"),
                        "detail": f"Tunnel ID: {str(t.get('id') or '')[:12]}… · conns {len(t.get('connections') or [])}",
                        "actions": [],
                    })

        if not z_res.get("ok") and not tun_res.get("ok"):
            raise HTTPException(status_code=502, detail=_extract_api_error(z_res if not acct_id else tun_res, "Cloudflare API error"))

        for z in zones:
            items.append({
                "id": z.get("id"),
                "name": z.get("name"),
                "kind": "dns_zone",
                "status": z.get("status", "active"),
                "detail": f"Plan: {(z.get('plan') or {}).get('name', 'Free')}",
                "actions": ["inspect_dns", "point_website_dns", "purge_cache"],
            })

    elif prov == "ngrok":
        rd_res = await _cloud_http(row, "GET", "/reserved_domains?limit=50")
        ep_res = await _cloud_http(row, "GET", "/endpoints?limit=50")
        if not rd_res["ok"] and not ep_res["ok"]:
            raise HTTPException(status_code=502, detail=_extract_api_error(rd_res, "Ngrok API error"))
        for dom in (rd_res.get("data") or {}).get("reserved_domains", []) if isinstance(rd_res.get("data"), dict) else []:
            items.append({
                "id": str(dom.get("id")),
                "name": dom.get("domain"),
                "kind": "reserved_domain",
                "status": "reserved",
                "detail": f"Region: {dom.get('region') or 'auto'} · CNAME: {dom.get('cname_target') or '-'}",
                "actions": [],
            })
        for ep in (ep_res.get("data") or {}).get("endpoints", []) if isinstance(ep_res.get("data"), dict) else []:
            items.append({
                "id": str(ep.get("id")),
                "name": ep.get("url") or ep.get("hostport"),
                "kind": "endpoint",
                "status": "online",
                "detail": f"{ep.get('proto', 'https')} · {ep.get('type', 'ephemeral')}",
                "actions": [],
            })

    elif prov == "frp":
        info_res = await _cloud_http(row, "GET", "/api/serverinfo")
        if not info_res["ok"]:
            raise HTTPException(status_code=502, detail=_extract_api_error(info_res, "FRP Server Admin API error"))
        s_data = info_res.get("data") if isinstance(info_res.get("data"), dict) else {}
        extra["raw_response"] = s_data
        for ptype in ("tcp", "udp", "http", "https", "stcp", "xtcp"):
            p_res = await _cloud_http(row, "GET", f"/api/proxy/{ptype}")
            if p_res.get("ok") and isinstance(p_res.get("data"), dict):
                for pr in p_res["data"].get("proxies", []) or []:
                    items.append({
                        "id": str(pr.get("name") or ""),
                        "name": pr.get("name") or "proxy",
                        "kind": f"frp_{ptype}",
                        "status": pr.get("status", "offline"),
                        "detail": f"{ptype.upper()} · conns {pr.get('curConns', 0)} · in {pr.get('todayTrafficIn', 0)}B / out {pr.get('todayTrafficOut', 0)}B",
                        "actions": [],
                    })

    elif prov == "digitalocean":
        d_res = await _cloud_http(row, "GET", "/droplets?per_page=50")
        if not d_res["ok"]:
            raise HTTPException(status_code=502, detail=_extract_api_error(d_res, "DigitalOcean API error"))
        for d in (d_res.get("data") or {}).get("droplets", []):
            v4 = ((d.get("networks") or {}).get("v4") or [{}])[0].get("ip_address", "")
            items.append({
                "id": str(d.get("id")),
                "name": d.get("name"),
                "kind": "vm",
                "status": d.get("status", "active"),
                "detail": f"{v4} · {(d.get('region') or {}).get('slug', '')} · {d.get('vcpus')} vCPU / {d.get('memory')}MB",
                "actions": ["power_on", "reboot", "shutdown"],
            })

    elif prov == "hetzner":
        h_res = await _cloud_http(row, "GET", "/servers?per_page=50")
        if not h_res["ok"]:
            raise HTTPException(status_code=502, detail=_extract_api_error(h_res, "Hetzner API error"))
        for s in (h_res.get("data") or {}).get("servers", []):
            ip = ((s.get("public_net") or {}).get("ipv4") or {}).get("ip", "")
            items.append({
                "id": str(s.get("id")),
                "name": s.get("name"),
                "kind": "vm",
                "status": s.get("status", "running"),
                "detail": f"{ip} · {(s.get('datacenter') or {}).get('name', '')} · {(s.get('server_type') or {}).get('name', '')}",
                "actions": ["power_on", "reboot", "shutdown"],
            })

    elif prov == "vultr":
        v_res = await _cloud_http(row, "GET", "/instances?per_page=50")
        if not v_res["ok"]:
            raise HTTPException(status_code=502, detail=_extract_api_error(v_res, "Vultr API error"))
        for inst in (v_res.get("data") or {}).get("instances", []):
            items.append({
                "id": str(inst.get("id")),
                "name": inst.get("label") or inst.get("hostname"),
                "kind": "vm",
                "status": inst.get("power_status") or inst.get("status", "active"),
                "detail": f"{inst.get('main_ip', '')} · {inst.get('region', '')} · {inst.get('plan', '')}",
                "actions": ["power_on", "reboot", "shutdown"],
            })

    elif prov == "linode":
        l_res = await _cloud_http(row, "GET", "/linode/instances")
        if not l_res["ok"]:
            raise HTTPException(status_code=502, detail=_extract_api_error(l_res, "Linode API error"))
        for inst in (l_res.get("data") or {}).get("data", []):
            ip = (inst.get("ipv4") or [""])[0]
            items.append({
                "id": str(inst.get("id")),
                "name": inst.get("label"),
                "kind": "vm",
                "status": inst.get("status", "running"),
                "detail": f"{ip} · {inst.get('region', '')} · {inst.get('type', '')}",
                "actions": ["power_on", "reboot", "shutdown"],
            })

    elif prov == "upcloud":
        u_res = await _cloud_http(row, "GET", "/server")
        if not u_res["ok"]:
            raise HTTPException(status_code=502, detail=_extract_api_error(u_res, "UpCloud API error"))
        servers = ((u_res.get("data") or {}).get("servers") or {}).get("server", [])
        for s in servers:
            items.append({
                "id": str(s.get("uuid")),
                "name": s.get("title") or s.get("hostname"),
                "kind": "vm",
                "status": s.get("state", "started"),
                "detail": f"{s.get('zone', '')} · {s.get('plan', '')}",
                "actions": ["power_on", "reboot", "shutdown"],
            })

    elif prov == "github":
        g_res = await _cloud_http(row, "GET", "/user/repos?sort=updated&per_page=30")
        if not g_res["ok"]:
            raise HTTPException(status_code=502, detail=_extract_api_error(g_res, "GitHub API error"))
        for repo in (g_res.get("data") or []) if isinstance(g_res.get("data"), list) else []:
            items.append({
                "id": str(repo.get("full_name") or repo.get("id")),
                "name": repo.get("full_name"),
                "kind": "repository",
                "status": "private" if repo.get("private") else "public",
                "detail": f"Branch: {repo.get('default_branch', 'main')} · {repo.get('clone_url')}",
                "clone_url": repo.get("clone_url"),
                "branch": repo.get("default_branch", "main"),
                "actions": ["send_to_deploy", "inspect_actions"],
            })

    elif prov == "gitlab":
        gl_res = await _cloud_http(row, "GET", "/projects?membership=true&per_page=30")
        if not gl_res["ok"]:
            raise HTTPException(status_code=502, detail=_extract_api_error(gl_res, "GitLab API error"))
        for proj in (gl_res.get("data") or []) if isinstance(gl_res.get("data"), list) else []:
            items.append({
                "id": str(proj.get("path_with_namespace") or proj.get("id")),
                "name": proj.get("path_with_namespace") or proj.get("name"),
                "kind": "repository",
                "status": proj.get("visibility", "private"),
                "detail": f"Branch: {proj.get('default_branch', 'main')} · {proj.get('http_url_to_repo')}",
                "clone_url": proj.get("http_url_to_repo"),
                "branch": proj.get("default_branch", "main"),
                "actions": ["send_to_deploy"],
            })

    elif prov == "vercel":
        v_res = await _cloud_http(row, "GET", "/v9/projects?limit=30")
        if not v_res["ok"]:
            raise HTTPException(status_code=502, detail=_extract_api_error(v_res, "Vercel API error"))
        for p in (v_res.get("data") or {}).get("projects", []):
            items.append({
                "id": str(p.get("id")),
                "name": p.get("name"),
                "kind": "vercel_project",
                "status": "active",
                "detail": f"Framework: {p.get('framework') or 'custom'}",
                "actions": [],
            })

    elif prov == "netlify":
        n_res = await _cloud_http(row, "GET", "/sites?per_page=30")
        if not n_res["ok"]:
            raise HTTPException(status_code=502, detail=_extract_api_error(n_res, "Netlify API error"))
        for s in (n_res.get("data") or []) if isinstance(n_res.get("data"), list) else []:
            items.append({
                "id": str(s.get("id")),
                "name": s.get("name"),
                "kind": "netlify_site",
                "status": s.get("state") or "ready",
                "detail": s.get("ssl_url") or s.get("url") or "",
                "actions": ["trigger_build"],
            })

    elif prov == "render":
        r_res = await _cloud_http(row, "GET", "/services?limit=30")
        if not r_res["ok"]:
            raise HTTPException(status_code=502, detail=_extract_api_error(r_res, "Render API error"))
        for entry in (r_res.get("data") or []) if isinstance(r_res.get("data"), list) else []:
            svc = entry.get("service", entry) if isinstance(entry, dict) else {}
            items.append({
                "id": str(svc.get("id")),
                "name": svc.get("name"),
                "kind": "render_service",
                "status": svc.get("suspended", "not_suspended"),
                "detail": f"{svc.get('type', 'web')} · {(svc.get('serviceDetails') or {}).get('url', '')}",
                "actions": ["trigger_deploy", "restart_service"],
            })

    elif prov == "coolify":
        c_res = await _cloud_http(row, "GET", "/applications")
        if not c_res["ok"]:
            raise HTTPException(status_code=502, detail=_extract_api_error(c_res, "Coolify API error"))
        for app_item in (c_res.get("data") or []) if isinstance(c_res.get("data"), list) else []:
            items.append({
                "id": str(app_item.get("uuid") or app_item.get("id")),
                "name": app_item.get("name"),
                "kind": "coolify_app",
                "status": str(app_item.get("status") or "unknown").lower(),
                "detail": app_item.get("fqdn") or app_item.get("git_repository") or "",
                "actions": ["start", "stop", "restart"],
            })

    elif prov == "portainer":
        p_res = await _cloud_http(row, "GET", "/endpoints")
        if not p_res["ok"]:
            raise HTTPException(status_code=502, detail=_extract_api_error(p_res, "Portainer API error"))
        for ep in (p_res.get("data") or []) if isinstance(p_res.get("data"), list) else []:
            items.append({
                "id": str(ep.get("Id")),
                "name": ep.get("Name"),
                "kind": "portainer_endpoint",
                "status": "active" if ep.get("Status") == 1 else "offline",
                "detail": ep.get("URL") or "",
                "actions": [],
            })

    elif prov == "dokploy":
        dk_res = await _cloud_http(row, "GET", "/project.all")
        if not dk_res["ok"]:
            raise HTTPException(status_code=502, detail=_extract_api_error(dk_res, "Dokploy API error"))
        for proj in (dk_res.get("data") or []) if isinstance(dk_res.get("data"), list) else []:
            items.append({
                "id": str(proj.get("projectId") or proj.get("id")),
                "name": proj.get("name"),
                "kind": "dokploy_project",
                "status": "active",
                "detail": proj.get("description") or "",
                "actions": [],
            })

    elif prov == "discord":
        items.append({
            "id": "webhook-channel",
            "name": row.name,
            "kind": "notification_channel",
            "status": row.status or "ready",
            "detail": row.base_url,
            "actions": ["send_alert"],
        })

    else:
        c_res = await _cloud_http(row, "GET", "")
        extra["raw_response"] = c_res.get("data")
        items.append({
            "id": "root",
            "name": row.name,
            "kind": "custom_endpoint",
            "status": "connected" if c_res["ok"] else "error",
            "detail": f"HTTP {c_res['status_code']} ({c_res['latency_ms']} ms)",
            "actions": [],
        })

    return {
        "connection": _serialize_conn(row),
        "items": items,
        "extra": extra,
    }


@router.post("/connections/{conn_id}/action")
async def execute_cloud_action(
    conn_id: int,
    req: CloudActionRequest,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    row = await db.get(CloudConnection, conn_id)
    if not row:
        raise HTTPException(status_code=404, detail="Cloud connection not found")

    prov = (row.provider or "custom").lower()
    act = req.action.lower()
    tid = req.target_id or ""
    params = req.params or {}
    task_id = TaskQueueManager.create_task(f"Cloud {prov}: {act} {tid}".strip(), category="cloud")
    TaskQueueManager.append_log(task_id, f"Executing {act} on {row.name} ({prov}) target={tid}")

    res: Dict[str, Any] = {"ok": False, "status_code": 0, "data": None}
    message = ""

    if prov == "crosspanel":
        kind = str(params.get("kind") or "")
        if kind == "service" and act in ("start", "stop", "restart"):
            res = await _cloud_http(row, "POST", f"/service/{tid}/{act}")
        elif kind == "docker" and act in ("start", "stop", "restart"):
            res = await _cloud_http(row, "POST", f"/docker/containers/{tid}/action", json_body={"action": act})
        elif kind == "website" and act == "toggle":
            res = await _cloud_http(row, "POST", f"/websites/{tid}/toggle")
        elif act == "backup_db":
            res = await _cloud_http(row, "POST", f"/database/{tid}/backup")
        elif act == "remote_feature":
            res = await _cloud_http(row, "POST", "/cloud/local-feature", json_body=params)
        elif act == "restart_panel":
            res = await _cloud_http(row, "POST", "/system/restart")
        else:
            raise HTTPException(status_code=400, detail=f"Unsupported remote CrossPanel action: {kind}/{act}")

    elif prov == "digitalocean":
        do_map = {"power_on": "power_on", "reboot": "reboot", "shutdown": "shutdown"}
        if act not in do_map:
            raise HTTPException(status_code=400, detail=f"Unsupported DigitalOcean action: {act}")
        res = await _cloud_http(row, "POST", f"/droplets/{tid}/actions", json_body={"type": do_map[act]})

    elif prov == "hetzner":
        hz_map = {"power_on": "poweron", "reboot": "reboot", "shutdown": "shutdown"}
        if act not in hz_map:
            raise HTTPException(status_code=400, detail=f"Unsupported Hetzner action: {act}")
        res = await _cloud_http(row, "POST", f"/servers/{tid}/actions/{hz_map[act]}")

    elif prov == "vultr":
        v_map = {"power_on": "start", "reboot": "reboot", "shutdown": "halt"}
        if act not in v_map:
            raise HTTPException(status_code=400, detail=f"Unsupported Vultr action: {act}")
        res = await _cloud_http(row, "POST", f"/instances/{tid}/{v_map[act]}")

    elif prov == "linode":
        l_map = {"power_on": "boot", "reboot": "reboot", "shutdown": "shutdown"}
        if act not in l_map:
            raise HTTPException(status_code=400, detail=f"Unsupported Linode action: {act}")
        res = await _cloud_http(row, "POST", f"/linode/instances/{tid}/{l_map[act]}")

    elif prov == "upcloud":
        u_map = {"power_on": "start", "reboot": "restart", "shutdown": "stop"}
        if act not in u_map:
            raise HTTPException(status_code=400, detail=f"Unsupported UpCloud action: {act}")
        res = await _cloud_http(row, "POST", f"/server/{tid}/{u_map[act]}")

    elif prov == "cloudflare":
        if act == "inspect_dns":
            res = await _cloud_http(row, "GET", f"/zones/{tid}/dns_records?per_page=100")
        elif act == "purge_cache":
            res = await _cloud_http(row, "POST", f"/zones/{tid}/purge_cache", json_body={"purge_everything": True})
            if res.get("ok"):
                message = "Cloudflare edge cache purged for zone."
        elif act == "point_website_dns":
            record_name = str(params.get("domain") or "").strip()
            content_val = str(params.get("ip") or params.get("content") or "").strip()
            record_type = str(params.get("record_type") or "A").upper()
            if record_type not in ("A", "AAAA", "CNAME", "TXT"):
                record_type = "A"
            if not record_name or not content_val:
                raise HTTPException(status_code=400, detail="domain and record content/IP are required.")
            body: Dict[str, Any] = {"type": record_type, "name": record_name, "content": content_val, "ttl": 1}
            if record_type in ("A", "AAAA", "CNAME"):
                body["proxied"] = bool(params.get("proxied", True))
            res = await _cloud_http(row, "POST", f"/zones/{tid}/dns_records", json_body=body)
        else:
            raise HTTPException(status_code=400, detail=f"Unsupported Cloudflare action: {act}")

    elif prov in ("github", "gitlab") and act == "send_to_deploy":
        repo_name = (tid.split("/")[-1] if tid else "git-app").lower()
        clone_url = str(params.get("clone_url") or "")
        branch = str(params.get("branch") or "main")
        port = int(params.get("port") or 8080)
        if not clone_url:
            raise HTTPException(status_code=400, detail="clone_url is required.")
        existing_q = await db.execute(select(DeployedApp).where(DeployedApp.name == repo_name))
        app_row = existing_q.scalar_one_or_none()
        if not app_row:
            app_row = DeployedApp(
                name=repo_name,
                template_name="git-repo",
                status="created",
                port=port,
                source_url=clone_url,
                git_branch=branch,
            )
            db.add(app_row)
            await db.commit()
        res = {"ok": True, "status_code": 200, "data": {"name": repo_name, "clone_url": clone_url, "branch": branch}}
        message = f"Added repository {tid} to Deployments ({repo_name})."

    elif prov == "github" and act == "inspect_actions":
        res = await _cloud_http(row, "GET", f"/repos/{tid}/actions/runs?per_page=10")

    elif prov == "netlify" and act == "trigger_build":
        res = await _cloud_http(row, "POST", f"/sites/{tid}/builds")

    elif prov == "render":
        if act == "trigger_deploy":
            res = await _cloud_http(row, "POST", f"/services/{tid}/deploys", json_body={})
        elif act == "restart_service":
            res = await _cloud_http(row, "POST", f"/services/{tid}/restart")
        else:
            raise HTTPException(status_code=400, detail=f"Unsupported Render action: {act}")

    elif prov == "coolify" and act in ("start", "stop", "restart"):
        res = await _cloud_http(row, "GET", f"/applications/{tid}/{act}")

    elif prov == "discord" and act == "send_alert":
        text = str(params.get("message") or f"CrossPanel Cloud Hub test alert at {datetime.utcnow().isoformat()}Z")
        res = await _cloud_http(row, "POST", "", json_body={"content": text, "text": text})

    else:
        raise HTTPException(status_code=400, detail=f"Action '{act}' not supported for provider '{prov}'.")

    if not message:
        message = f"{act} completed (HTTP {res.get('status_code')})" if res.get("ok") else _extract_api_error(res, f"{act} failed")

    TaskQueueManager.append_log(task_id, message)
    TaskQueueManager.complete_task(task_id, success=bool(res.get("ok")), message=message)

    return {
        "success": bool(res.get("ok")),
        "task_id": task_id,
        "status_code": res.get("status_code", 0),
        "message": message,
        "data": res.get("data"),
    }


@router.post("/connections/{conn_id}/request")
async def universal_cloud_request(
    conn_id: int,
    req: UniversalApiRequest,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    row = await db.get(CloudConnection, conn_id)
    if not row:
        raise HTTPException(status_code=404, detail="Cloud connection not found")

    method = req.method.upper()
    if method not in ("GET", "POST", "PUT", "PATCH", "DELETE"):
        raise HTTPException(status_code=400, detail="Unsupported HTTP method.")

    task_id = TaskQueueManager.create_task(f"Cloud API {method} {req.path}", category="cloud")
    res = await _cloud_http(row, method, req.path, json_body=req.body, extra_headers=req.headers)
    TaskQueueManager.append_log(task_id, f"{method} {res.get('url')} -> HTTP {res.get('status_code')} ({res.get('latency_ms')} ms)")
    TaskQueueManager.complete_task(task_id, success=bool(res["ok"]), message=f"HTTP {res['status_code']}")

    return {
        "success": bool(res["ok"]),
        "task_id": task_id,
        "status_code": res["status_code"],
        "latency_ms": res["latency_ms"],
        "url": res["url"],
        "data": res.get("data"),
        "error": res.get("error"),
    }


# ── Local Panel Feature Bridge + Inbound Cloud Webhooks ────────────────────────

@router.post("/local-feature")
async def control_local_panel_feature(
    req: LocalFeatureControlRequest,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    if req.conn_id:
        conn = await db.get(CloudConnection, req.conn_id)
        if not conn:
            raise HTTPException(status_code=404, detail="Target CrossPanel connection not found")
        if (conn.provider or "").lower() != "crosspanel":
            raise HTTPException(status_code=400, detail="Panel Control target must be a Remote CrossPanel Node connection.")
        task_id = TaskQueueManager.create_task(f"Remote Panel [{conn.name}] {req.feature}.{req.action} {req.target}".strip(), category="cloud")
        remote_res = await _cloud_http(
            conn,
            "POST",
            "/cloud/local-feature",
            json_body={"feature": req.feature, "action": req.action, "target": req.target, "params": req.params},
        )
        if not remote_res["ok"]:
            err = _extract_api_error(remote_res, f"Remote {conn.name} error")
            TaskQueueManager.append_log(task_id, err)
            TaskQueueManager.complete_task(task_id, success=False, message=err)
            return {"success": False, "message": err, "data": remote_res.get("data"), "task_id": task_id}
        payload = remote_res.get("data") if isinstance(remote_res.get("data"), dict) else {"success": True, "message": f"Remote {req.feature}.{req.action} executed", "data": remote_res.get("data")}
        TaskQueueManager.append_log(task_id, str(payload.get("message") or ""))
        TaskQueueManager.complete_task(task_id, success=bool(payload.get("success", True)), message=str(payload.get("message") or ""))
        return {**payload, "task_id": task_id}

    task_id = TaskQueueManager.create_task(f"Panel Feature {req.feature}.{req.action} {req.target}".strip(), category="cloud")
    res = await _execute_local_panel_feature(db, req.feature, req.action, req.target, params=req.params)
    TaskQueueManager.append_log(task_id, res.get("message") or "")
    TaskQueueManager.complete_task(task_id, success=bool(res.get("success")), message=res.get("message") or "")
    return {**res, "task_id": task_id}


@router.get("/webhooks")
async def list_cloud_webhooks(db: AsyncSession = Depends(get_db)) -> List[Dict[str, Any]]:
    res = await db.execute(select(CloudWebhook).order_by(CloudWebhook.id.desc()))
    return [_serialize_hook(r) for r in res.scalars().all()]


@router.post("/webhooks")
async def create_cloud_webhook(
    payload: CloudWebhookCreate,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    hook_token = f"cphook_{secrets.token_hex(12)}"
    row = CloudWebhook(
        name=payload.name.strip() or f"{payload.feature}.{payload.action}",
        hook_token=hook_token,
        secret=payload.secret.strip(),
        feature=payload.feature.strip().lower(),
        action=payload.action.strip().lower(),
        target=payload.target.strip(),
        enabled=bool(payload.enabled),
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return _serialize_hook(row)


@router.put("/webhooks/{hook_id}")
async def update_cloud_webhook(
    hook_id: int,
    payload: CloudWebhookUpdate,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    row = await db.get(CloudWebhook, hook_id)
    if not row:
        raise HTTPException(status_code=404, detail="Webhook not found")
    if payload.name is not None:
        row.name = payload.name.strip() or row.name
    if payload.feature is not None:
        row.feature = payload.feature.strip().lower()
    if payload.action is not None:
        row.action = payload.action.strip().lower()
    if payload.target is not None:
        row.target = payload.target.strip()
    if payload.secret is not None:
        row.secret = payload.secret.strip()
    if payload.enabled is not None:
        row.enabled = bool(payload.enabled)
    await db.commit()
    await db.refresh(row)
    return _serialize_hook(row)


@router.post("/webhooks/{hook_id}/toggle")
async def toggle_cloud_webhook(
    hook_id: int,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    row = await db.get(CloudWebhook, hook_id)
    if not row:
        raise HTTPException(status_code=404, detail="Webhook not found")
    row.enabled = not bool(row.enabled)
    await db.commit()
    await db.refresh(row)
    return _serialize_hook(row)


@router.post("/webhooks/{hook_id}/rotate")
async def rotate_cloud_webhook_token(
    hook_id: int,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    row = await db.get(CloudWebhook, hook_id)
    if not row:
        raise HTTPException(status_code=404, detail="Webhook not found")
    row.hook_token = f"cphook_{secrets.token_hex(12)}"
    await db.commit()
    await db.refresh(row)
    return _serialize_hook(row)


@router.delete("/webhooks/{hook_id}")
async def delete_cloud_webhook(
    hook_id: int,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    row = await db.get(CloudWebhook, hook_id)
    if not row:
        raise HTTPException(status_code=404, detail="Webhook not found")
    await db.delete(row)
    await db.commit()
    return {"success": True, "id": hook_id}


@router.post("/webhooks/{hook_id}/test")
async def test_cloud_webhook(
    hook_id: int,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    row = await db.get(CloudWebhook, hook_id)
    if not row:
        raise HTTPException(status_code=404, detail="Webhook not found")
    return await _dispatch_webhook(row, db, trigger_meta={"source": "manual-test"})


async def _dispatch_webhook(
    row: CloudWebhook,
    db: AsyncSession,
    trigger_meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    task_id = TaskQueueManager.create_task(f"Webhook: {row.name}", category="cloud")
    meta_str = f" meta={json.dumps(trigger_meta)[:180]}" if trigger_meta else ""
    TaskQueueManager.append_log(task_id, f"Triggered {row.feature}.{row.action} (target={row.target}){meta_str}")
    res = await _execute_local_panel_feature(db, row.feature, row.action, row.target, params=trigger_meta)
    row.run_count = int(row.run_count or 0) + 1
    row.last_triggered = datetime.utcnow()
    row.last_status = "success" if res.get("success") else "failed"
    row.last_message = str(res.get("message") or "")[:250]
    await db.commit()
    await db.refresh(row)
    TaskQueueManager.append_log(task_id, row.last_message)
    TaskQueueManager.complete_task(task_id, success=bool(res.get("success")), message=row.last_message)
    return {
        "success": bool(res.get("success")),
        "task_id": task_id,
        "message": row.last_message,
        "data": res.get("data"),
        "webhook": _serialize_hook(row),
    }


@public_cloud_router.post("/trigger/{hook_token}")
async def trigger_cloud_webhook_public(
    hook_token: str,
    request: Request,
    secret: Optional[str] = Query(None),
    x_webhook_secret: Optional[str] = Header(None, alias="X-Webhook-Secret"),
    db: AsyncSession = Depends(get_db),
):
    q = await db.execute(select(CloudWebhook).where(CloudWebhook.hook_token == hook_token))
    row = q.scalar_one_or_none()
    if not row or not row.enabled:
        raise HTTPException(status_code=404, detail="Webhook not found or disabled")
    if row.secret and (x_webhook_secret or secret or "") != row.secret:
        raise HTTPException(status_code=403, detail="Invalid webhook secret")

    payload: Optional[Dict[str, Any]] = None
    try:
        raw = await request.json()
        if isinstance(raw, dict):
            payload = raw
    except Exception:
        payload = None
    return await _dispatch_webhook(row, db, trigger_meta=payload)


# ==============================================================================
# Cloud Backup Storage Routes (FTP / S3 / R2 / Google Drive / OneDrive / Nextcloud)
# ==============================================================================

class StorageUploadBackupPayload(BaseModel):
    filename: str
    remote_subpath: str = ""


class StoragePullBackupPayload(BaseModel):
    remote_id_or_path: str
    filename: str = ""


@router.get("/storage/destinations")
async def list_storage_destinations(db: AsyncSession = Depends(get_db)) -> List[Dict[str, Any]]:
    rows = (
        await db.execute(
            select(CloudConnection)
            .where(CloudConnection.provider.in_(STORAGE_PROVIDER_IDS))
            .order_by(CloudConnection.id.desc())
        )
    ).scalars().all()
    return [_serialize_conn(r) for r in rows]


@router.get("/storage/{conn_id}/files")
async def list_storage_backup_files(
    conn_id: int,
    remote_subpath: str = Query(""),
    db: AsyncSession = Depends(get_db),
):
    row = await db.get(CloudConnection, conn_id)
    if not row or not is_storage_provider(row.provider):
        raise HTTPException(status_code=404, detail="Backup storage connection not found")
    res = await CloudStorageService.list_files(row, remote_subpath=remote_subpath)
    if not res.get("success"):
        raise HTTPException(status_code=502, detail=res.get("message") or "Failed to list remote backup files")
    return {"connection": _serialize_conn(row), "files": res.get("files", [])}


@router.post("/storage/{conn_id}/upload-backup")
async def upload_local_backup_to_storage(
    conn_id: int,
    payload: StorageUploadBackupPayload,
    db: AsyncSession = Depends(get_db),
):
    import os
    from pathlib import Path
    from app.core.config import settings

    row = await db.get(CloudConnection, conn_id)
    if not row or not is_storage_provider(row.provider):
        raise HTTPException(status_code=404, detail="Backup storage connection not found")

    safe_name = os.path.basename((payload.filename or "").strip())
    if not safe_name:
        raise HTTPException(status_code=400, detail="Backup filename is required")

    candidates = [
        Path(settings.PROJECTS_DIR) / "backups" / safe_name,
        Path(settings.DATA_DIR) / "cron" / "backups" / safe_name,
    ]
    rec = (await db.execute(select(DatabaseBackup).where(DatabaseBackup.filename == safe_name))).scalar_one_or_none()
    if rec and rec.file_path:
        candidates.insert(0, Path(rec.file_path))

    local_file = next((p for p in candidates if p.is_file()), None)
    if not local_file:
        raise HTTPException(status_code=404, detail=f"Local backup snapshot '{safe_name}' not found")

    res = await CloudStorageService.upload_file(row, local_file, remote_subpath=payload.remote_subpath)
    if not res.get("success"):
        raise HTTPException(status_code=502, detail=res.get("message") or "Cloud backup upload failed")

    if rec:
        note_tag = f"Uploaded to {row.name} ({res.get('remote_path', '')})"
        rec.notes = f"{rec.notes} · {note_tag}"[:255] if rec.notes else note_tag[:255]
        await db.commit()

    return res


@router.post("/storage/{conn_id}/pull-backup")
async def pull_remote_backup_to_local(
    conn_id: int,
    payload: StoragePullBackupPayload,
    db: AsyncSession = Depends(get_db),
):
    import os
    from pathlib import Path
    from app.core.config import settings

    row = await db.get(CloudConnection, conn_id)
    if not row or not is_storage_provider(row.provider):
        raise HTTPException(status_code=404, detail="Backup storage connection not found")

    remote_ref = (payload.remote_id_or_path or "").strip()
    if not remote_ref:
        raise HTTPException(status_code=400, detail="Remote file ID or path is required")

    safe_name = os.path.basename((payload.filename or remote_ref).strip()) or f"cloud_backup_{int(time.time())}.sql"
    backup_dir = Path(settings.PROJECTS_DIR) / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    local_dest = backup_dir / safe_name

    res = await CloudStorageService.download_file(row, remote_ref, local_dest)
    if not res.get("success") or not local_dest.is_file():
        raise HTTPException(status_code=502, detail=res.get("message") or "Failed to download remote backup")

    size_bytes = local_dest.stat().st_size
    db_type = "sqlite" if safe_name.endswith((".db", ".sqlite", ".sqlite3")) else ("archive" if safe_name.endswith((".tar.gz", ".zip")) else "sql")
    db_name = safe_name.split("-")[0].split("_")[0] or "cloud"
    existing = (await db.execute(select(DatabaseBackup).where(DatabaseBackup.filename == safe_name))).scalar_one_or_none()
    if existing:
        existing.file_size = size_bytes
        existing.file_path = str(local_dest)
        existing.notes = f"Pulled from {row.name} ({row.provider})"
    else:
        db.add(
            DatabaseBackup(
                filename=safe_name,
                database_type=db_type,
                database_name=db_name,
                file_size=size_bytes,
                file_path=str(local_dest),
                notes=f"Pulled from {row.name} ({row.provider})",
            )
        )
    await db.commit()
    return {
        "success": True,
        "filename": safe_name,
        "size_bytes": size_bytes,
        "message": f"Pulled '{safe_name}' from {row.name} into local /backups.",
    }


# ==============================================================================
# Google Drive OAuth 2.0 Interactive Login Routes
# ==============================================================================

class GoogleDriveOAuthConfigPayload(BaseModel):
    client_id: str
    client_secret: str = ""


class GoogleDriveOAuthStartPayload(BaseModel):
    redirect_origin: str = "http://localhost:5173"
    client_id: str = ""
    client_secret: str = ""
    connection_name: str = ""
    folder_id: str = ""
    folder_name: str = "CrossPanelBackups"
    conn_id: Optional[int] = None


@router.get("/storage/oauth/google_drive/config")
async def get_google_oauth_settings(db: AsyncSession = Depends(get_db)):
    return await get_google_drive_oauth_config(db, include_secret=False)


@router.put("/storage/oauth/google_drive/config")
async def update_google_oauth_settings(
    payload: GoogleDriveOAuthConfigPayload,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    if not payload.client_id.strip():
        raise HTTPException(status_code=400, detail="Google OAuth Client ID is required.")
    cfg = await save_google_drive_oauth_config(db, payload.client_id, payload.client_secret)
    return {"success": True, "message": "Saved Google Drive OAuth credentials.", "config": cfg}


@router.post("/storage/oauth/google_drive/start")
async def start_google_oauth_login(
    payload: GoogleDriveOAuthStartPayload,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    try:
        return await start_google_drive_oauth(
            db,
            redirect_origin=payload.redirect_origin,
            client_id=payload.client_id,
            client_secret=payload.client_secret,
            connection_name=payload.connection_name,
            folder_id=payload.folder_id,
            folder_name=payload.folder_name,
            conn_id=payload.conn_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@public_cloud_router.get("/storage/oauth/callback/google_drive", response_class=HTMLResponse)
async def google_drive_oauth_callback(
    state: str = Query(""),
    code: str = Query(""),
    error: Optional[str] = Query(None),
    error_description: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    result = await complete_google_drive_oauth_callback(
        db,
        state=state,
        code=code,
        oauth_error=error_description or error if error else None,
    )
    return HTMLResponse(render_google_oauth_callback_html(result))
