import json
import os
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.models.settings import CloudConnection, DeployedApp, FrpAdminConfig, TunnelConfig, Website
from app.schemas.deploy_schemas import (
    FrpAdminCreateRequest,
    FrpAdminUpdateRequest,
    TunnelCreateRequest,
    TunnelUpdateRequest,
)
from app.services.env_sync_service import emit_sync_event
from app.services.frp_service import FrpService
from app.services.package_manager import PackageManagerService
from app.services.tunnel_service import TunnelProvisionError, TunnelService

router = APIRouter(prefix="/tunnel", tags=["Network Tunnels"])


class CloudQuickConnectRequest(BaseModel):
    name: str
    provider: str  # cloudflare, ngrok, frp
    api_token: str
    account_id: Optional[str] = ""
    base_url: Optional[str] = None
    authtoken: Optional[str] = None
    region: Optional[str] = ""
    frp_server_addr: Optional[str] = ""
    frp_bind_port: Optional[int] = 7000
    frp_token: Optional[str] = ""


async def _find_tunnel(db: AsyncSession, identifier: str) -> Optional[TunnelConfig]:
    ident = (identifier or "").strip()
    if ident.isdigit():
        by_id = await db.get(TunnelConfig, int(ident))
        if by_id:
            return by_id
    res = await db.execute(select(TunnelConfig).where(TunnelConfig.name == ident))
    by_name = res.scalar_one_or_none()
    if by_name:
        return by_name
    res_url = await db.execute(select(TunnelConfig).where(TunnelConfig.remote_url == ident))
    return res_url.scalar_one_or_none()


async def _conn_map(db: AsyncSession) -> Dict[int, CloudConnection]:
    res = await db.execute(select(CloudConnection))
    return {c.id: c for c in res.scalars().all()}


async def _frp_admin_map(db: AsyncSession) -> Dict[int, FrpAdminConfig]:
    res = await db.execute(select(FrpAdminConfig))
    return {a.id: a for a in res.scalars().all()}


@router.get("/list")
async def list_tunnels(db: AsyncSession = Depends(get_db)):
    res = await db.execute(select(TunnelConfig).order_by(TunnelConfig.id.desc()))
    db_tunnels = res.scalars().all()
    await TunnelService.sync_tunnel_runtime(db, db_tunnels)
    conns = await _conn_map(db)
    frp_admins = await _frp_admin_map(db)
    return [TunnelService.serialize_tunnel(d, conns, frp_admins) for d in db_tunnels]


@router.get("/clients")
async def get_tunnel_clients():
    return await TunnelService.get_clients_status()


@router.post("/clients/{provider}/install")
async def install_tunnel_client(provider: str):
    key_map = {
        "cloudflare": "cloudflared",
        "cloudflared": "cloudflared",
        "ngrok": "ngrok",
        "frp": "frpc",
        "frpc": "frpc",
        "frps": "frps",
    }
    pkg_key = key_map.get(provider.strip().lower())
    if not pkg_key:
        raise HTTPException(status_code=400, detail=f"Unsupported tunnel provider '{provider}'.")
    res = await PackageManagerService.install_package(pkg_key)
    if not res.get("success") or not res.get("installed"):
        fb = await TunnelService.install_client_binary(pkg_key)
        if fb.get("success"):
            res = {**res, **fb, "installed": True, "requires_terminal": False}
        elif fb.get("message"):
            base_msg = str(res.get("message") or "").strip()
            fb_msg = str(fb.get("message") or "").strip()
            res = {
                **res,
                "message": f"{base_msg} | Standalone download: {fb_msg}" if base_msg else fb_msg,
            }
    clients = await TunnelService.get_clients_status()
    return {**res, "clients": clients}


@router.post("/clients/{provider}/uninstall")
async def uninstall_tunnel_client(provider: str):
    key_map = {
        "cloudflare": "cloudflared",
        "cloudflared": "cloudflared",
        "ngrok": "ngrok",
        "frp": "frpc",
        "frpc": "frpc",
        "frps": "frps",
    }
    pkg_key = key_map.get(provider.strip().lower())
    if not pkg_key:
        raise HTTPException(status_code=400, detail=f"Unsupported tunnel provider '{provider}'.")
    TunnelService.uninstall_managed_binary(pkg_key)
    res = await PackageManagerService.uninstall_package(pkg_key)
    clients = await TunnelService.get_clients_status()
    return {**res, "clients": clients}


@router.get("/targets")
async def list_local_targets(db: AsyncSession = Depends(get_db)):
    targets: List[Dict[str, Any]] = []
    web_res = await db.execute(select(Website).order_by(Website.id.desc()))
    for w in web_res.scalars().all():
        try:
            port_num = int(w.port or 80)
        except Exception:
            port_num = 80
        targets.append({
            "id": f"website:{w.id}",
            "kind": "Website",
            "label": f"{w.domain} (:{port_num})",
            "domain": w.domain,
            "host": "127.0.0.1",
            "port": port_num,
            "protocol": "HTTPS" if w.ssl else "HTTP",
        })

    app_res = await db.execute(select(DeployedApp).order_by(DeployedApp.id.desc()))
    for a in app_res.scalars().all():
        if a.port:
            targets.append({
                "id": f"app:{a.id}",
                "kind": "Deployment",
                "label": f"{a.name} ({a.runtime or a.template_name} · :{a.port})",
                "domain": a.domain or "",
                "host": "127.0.0.1",
                "port": int(a.port),
                "protocol": "HTTP",
            })

    return {"targets": targets}


@router.get("/cloud-profiles")
async def list_tunnel_cloud_profiles(db: AsyncSession = Depends(get_db)):
    from app.controllers.cloud_controller import _serialize_conn

    res = await db.execute(select(CloudConnection).order_by(CloudConnection.id.desc()))
    rows = res.scalars().all()
    profiles = []
    for r in rows:
        item = _serialize_conn(r)
        prov = (r.provider or "").lower()
        item["tunnel_supported"] = prov in ("cloudflare", "ngrok", "frp")
        meta = item.get("meta") if isinstance(item.get("meta"), dict) else {}
        item["has_authtoken"] = bool(meta.get("authtoken"))
        profiles.append(item)
    return {"profiles": profiles}


@router.post("/cloud-quick-connect")
async def quick_connect_cloud_profile(req: CloudQuickConnectRequest, db: AsyncSession = Depends(get_db)):
    from app.controllers.cloud_controller import test_cloud_connection

    prov = req.provider.strip().lower()
    if prov not in ("cloudflare", "ngrok", "frp"):
        raise HTTPException(status_code=400, detail="Quick Cloud Connect supports 'cloudflare', 'ngrok', or 'frp'.")

    if prov == "cloudflare":
        default_url = "https://api.cloudflare.com/client/v4"
        default_name = "Cloudflare API v4"
        auth_type = "bearer"
    elif prov == "ngrok":
        default_url = "https://api.ngrok.com"
        default_name = "Ngrok API"
        auth_type = "bearer"
    else:
        default_url = "http://127.0.0.1:7500"
        default_name = "FRP Server Admin API (frps)"
        auth_type = "basic"

    base_url = (req.base_url or default_url).strip().rstrip("/")
    token = (req.api_token or "").strip()
    if not token and prov != "frp":
        raise HTTPException(status_code=400, detail="API token / key is required.")

    meta: Dict[str, Any] = {}
    if prov == "cloudflare" and req.account_id and req.account_id.strip():
        meta["account_id"] = req.account_id.strip()
    if req.authtoken and req.authtoken.strip():
        meta["authtoken"] = req.authtoken.strip()
    if prov == "frp":
        if req.frp_server_addr and req.frp_server_addr.strip():
            meta["server_addr"] = req.frp_server_addr.strip()
        if req.frp_bind_port:
            meta["bind_port"] = int(req.frp_bind_port)
        if req.frp_token and req.frp_token.strip():
            meta["frp_token"] = req.frp_token.strip()

    conn = CloudConnection(
        name=req.name.strip() or default_name,
        provider=prov,
        base_url=base_url,
        auth_type=auth_type if token else ("none" if prov == "frp" else auth_type),
        auth_header="Authorization",
        api_token=token,
        region=(req.region or "").strip(),
        status="pending",
        meta_json=json.dumps(meta),
    )
    db.add(conn)
    await db.commit()
    await db.refresh(conn)

    test_out = await test_cloud_connection(conn.id, db)
    emit_sync_event("cloud", "quick_connect", project_name=conn.name)
    return {
        "success": bool(test_out.get("success")),
        "error": test_out.get("error"),
        "status_code": test_out.get("status_code"),
        "connection": test_out.get("connection"),
    }


@router.get("/cloud-resources")
async def discover_tunnel_cloud_resources(
    conn_id: int = Query(...),
    account_id: str = Query(""),
    db: AsyncSession = Depends(get_db),
):
    conn = await db.get(CloudConnection, conn_id)
    if not conn:
        raise HTTPException(status_code=404, detail="Cloud Connect profile not found.")
    try:
        return await TunnelService.discover_cloud_resources(conn, account_id=account_id, db=db)
    except TunnelProvisionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


# =====================================================================
# FRP MANAGER: ADMIN SERVERS (frps Local Hosting + Remote Admin API)
# =====================================================================


@router.get("/frp/admins")
async def list_frp_admins(db: AsyncSession = Depends(get_db)):
    res = await db.execute(select(FrpAdminConfig).order_by(FrpAdminConfig.id.desc()))
    rows = res.scalars().all()
    await FrpService.sync_admins_runtime(db, rows)
    conns = await _conn_map(db)
    return {"admins": [FrpService.serialize_admin(a, conns) for a in rows]}


@router.post("/frp/admins")
async def create_frp_admin(req: FrpAdminCreateRequest, db: AsyncSession = Depends(get_db)):
    role = (req.role or "local").strip().lower()
    if role not in ("local", "remote"):
        raise HTTPException(status_code=400, detail="FRP Admin role must be 'local' or 'remote'.")
    c_mode = (req.connect_mode or "manual").strip().lower()
    if c_mode not in ("auto_cloud", "manual"):
        raise HTTPException(status_code=400, detail="connect_mode must be 'auto_cloud' or 'manual'.")
    if c_mode == "auto_cloud" and not req.cloud_connection_id:
        raise HTTPException(status_code=400, detail="Select a Cloud Connect FRP profile for Auto Cloud Connect mode.")
    if req.bind_port < 1 or req.bind_port > 65535:
        raise HTTPException(status_code=400, detail="Bind port must be between 1 and 65535.")

    adm = FrpAdminConfig(
        name=req.name.strip() or ("Local FRP Server" if role == "local" else "Remote FRP Admin"),
        role=role,
        connect_mode=c_mode,
        cloud_connection_id=req.cloud_connection_id,
        server_addr=(req.server_addr or ("0.0.0.0" if role == "local" else "")).strip(),
        bind_port=int(req.bind_port or 7000),
        vhost_http_port=int(req.vhost_http_port if req.vhost_http_port is not None else 8080),
        vhost_https_port=int(req.vhost_https_port if req.vhost_https_port is not None else 8443),
        subdomain_host=(req.subdomain_host or "").strip(),
        allow_ports=(req.allow_ports or "").strip(),
        auth_token=(req.auth_token or "").strip(),
        dashboard_url=(req.dashboard_url or "").strip(),
        dashboard_port=int(req.dashboard_port if req.dashboard_port is not None else 7500),
        dashboard_user=(req.dashboard_user or "admin").strip(),
        dashboard_password=(req.dashboard_password or "admin").strip(),
        execution_mode=(req.execution_mode or "native").lower(),
        custom_toml=(req.custom_toml or "").strip(),
        status="inactive",
    )
    db.add(adm)
    await db.commit()
    await db.refresh(adm)

    if req.start_now:
        try:
            admin_out = await FrpService.launch_frps_admin(db, adm)
        except TunnelProvisionError as exc:
            await db.delete(adm)
            await db.commit()
            raise HTTPException(status_code=exc.status_code, detail=exc.message)
    else:
        conns = await _conn_map(db)
        admin_out = FrpService.serialize_admin(adm, conns)

    emit_sync_event("tunnel", "frp_admin_created", project_name=adm.name)
    return {"success": True, "admin": admin_out}


@router.put("/frp/admins/{admin_id}")
async def update_frp_admin(admin_id: int, req: FrpAdminUpdateRequest, db: AsyncSession = Depends(get_db)):
    adm = await db.get(FrpAdminConfig, admin_id)
    if not adm:
        raise HTTPException(status_code=404, detail="FRP Admin configuration not found.")

    if req.name is not None:
        adm.name = req.name.strip() or adm.name
    if req.role is not None:
        adm.role = req.role.strip().lower()
    if req.connect_mode is not None:
        adm.connect_mode = req.connect_mode.strip().lower()
    if req.cloud_connection_id is not None:
        adm.cloud_connection_id = req.cloud_connection_id or None
    if req.server_addr is not None:
        adm.server_addr = req.server_addr.strip()
    if req.bind_port is not None:
        if req.bind_port < 1 or req.bind_port > 65535:
            raise HTTPException(status_code=400, detail="Bind port must be between 1 and 65535.")
        adm.bind_port = int(req.bind_port)
    if req.vhost_http_port is not None:
        adm.vhost_http_port = int(req.vhost_http_port)
    if req.vhost_https_port is not None:
        adm.vhost_https_port = int(req.vhost_https_port)
    if req.subdomain_host is not None:
        adm.subdomain_host = req.subdomain_host.strip()
    if req.allow_ports is not None:
        adm.allow_ports = req.allow_ports.strip()
    if req.auth_token is not None and req.auth_token.strip():
        adm.auth_token = req.auth_token.strip()
    if req.dashboard_url is not None:
        adm.dashboard_url = req.dashboard_url.strip()
    if req.dashboard_port is not None:
        adm.dashboard_port = int(req.dashboard_port)
    if req.dashboard_user is not None:
        adm.dashboard_user = req.dashboard_user.strip()
    if req.dashboard_password is not None and req.dashboard_password.strip():
        adm.dashboard_password = req.dashboard_password.strip()
    if req.execution_mode is not None:
        adm.execution_mode = req.execution_mode.strip().lower()
    if req.custom_toml is not None:
        adm.custom_toml = req.custom_toml.strip()

    await db.commit()
    await db.refresh(adm)
    conns = await _conn_map(db)
    emit_sync_event("tunnel", "frp_admin_updated", project_name=adm.name)
    return {"success": True, "admin": FrpService.serialize_admin(adm, conns)}


@router.post("/frp/admins/{admin_id}/start")
async def start_frp_admin(admin_id: int, db: AsyncSession = Depends(get_db)):
    adm = await db.get(FrpAdminConfig, admin_id)
    if not adm:
        raise HTTPException(status_code=404, detail="FRP Admin configuration not found.")
    try:
        out = await FrpService.launch_frps_admin(db, adm)
        emit_sync_event("tunnel", "frp_admin_started", project_name=adm.name)
        return {"success": True, "message": f"FRP Admin '{adm.name}' online.", "admin": out}
    except TunnelProvisionError as exc:
        adm.status = "error"
        adm.last_error = exc.message
        adm.pid = None
        await db.commit()
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.post("/frp/admins/{admin_id}/stop")
async def stop_frp_admin(admin_id: int, db: AsyncSession = Depends(get_db)):
    adm = await db.get(FrpAdminConfig, admin_id)
    if not adm:
        raise HTTPException(status_code=404, detail="FRP Admin configuration not found.")
    await FrpService.stop_frps_admin(str(adm.id), pid=adm.pid, execution_mode=adm.execution_mode or "native")
    adm.status = "inactive"
    adm.pid = None
    await db.commit()
    await db.refresh(adm)
    conns = await _conn_map(db)
    emit_sync_event("tunnel", "frp_admin_stopped", project_name=adm.name)
    return {"success": True, "message": f"FRP Admin '{adm.name}' stopped.", "admin": FrpService.serialize_admin(adm, conns)}


@router.post("/frp/admins/{admin_id}/restart")
async def restart_frp_admin(admin_id: int, db: AsyncSession = Depends(get_db)):
    adm = await db.get(FrpAdminConfig, admin_id)
    if not adm:
        raise HTTPException(status_code=404, detail="FRP Admin configuration not found.")
    try:
        out = await FrpService.launch_frps_admin(db, adm)
        emit_sync_event("tunnel", "frp_admin_restarted", project_name=adm.name)
        return {"success": True, "message": f"FRP Admin '{adm.name}' restarted.", "admin": out}
    except TunnelProvisionError as exc:
        adm.status = "error"
        adm.last_error = exc.message
        adm.pid = None
        await db.commit()
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.get("/frp/admins/{admin_id}/dashboard")
async def inspect_frp_admin_dashboard(admin_id: int, db: AsyncSession = Depends(get_db)):
    adm = await db.get(FrpAdminConfig, admin_id)
    if not adm:
        raise HTTPException(status_code=404, detail="FRP Admin configuration not found.")
    cloud_conn = await db.get(CloudConnection, adm.cloud_connection_id) if adm.cloud_connection_id else None
    dash = await FrpService.inspect_frps_admin(adm, cloud_conn=cloud_conn)
    return {"admin": FrpService.serialize_admin(adm), **dash}


@router.delete("/frp/admins/{admin_id}/offline-proxies")
async def clear_frp_admin_offline_proxies(admin_id: int, db: AsyncSession = Depends(get_db)):
    adm = await db.get(FrpAdminConfig, admin_id)
    if not adm:
        raise HTTPException(status_code=404, detail="FRP Admin configuration not found.")
    cloud_conn = await db.get(CloudConnection, adm.cloud_connection_id) if adm.cloud_connection_id else None
    return await FrpService.clear_offline_proxies(adm, cloud_conn=cloud_conn)


@router.get("/frp/admins/{admin_id}/logs")
async def get_frp_admin_logs(admin_id: int, lines: int = Query(200), db: AsyncSession = Depends(get_db)):
    adm = await db.get(FrpAdminConfig, admin_id)
    if not adm:
        raise HTTPException(status_code=404, detail="FRP Admin configuration not found.")
    return {
        "id": adm.id,
        "name": adm.name,
        "status": adm.status,
        "last_error": adm.last_error or "",
        "text": FrpService.read_server_logs(adm.id, tail=max(20, min(1000, lines))),
    }


@router.delete("/frp/admins/{admin_id}")
async def delete_frp_admin(admin_id: int, db: AsyncSession = Depends(get_db)):
    adm = await db.get(FrpAdminConfig, admin_id)
    if not adm:
        raise HTTPException(status_code=404, detail="FRP Admin configuration not found.")
    await FrpService.stop_frps_admin(str(adm.id), pid=adm.pid, execution_mode=adm.execution_mode or "native")
    for p in (FrpService.server_log_path(adm.id), FrpService.server_toml_path(adm.id)):
        if os.path.isfile(p):
            try:
                os.remove(p)
            except Exception:
                pass
    name = adm.name
    await db.delete(adm)
    await db.commit()
    emit_sync_event("tunnel", "frp_admin_deleted", project_name=name)
    return {"success": True, "message": f"FRP Admin '{name}' deleted."}


# =====================================================================
# UNIFIED TUNNELS / FRP CLIENT (frpc) CRUD & LIFECYCLE
# =====================================================================


@router.post("/create")
async def create_tunnel(req: TunnelCreateRequest, db: AsyncSession = Depends(get_db)):
    if req.local_port < 1 or req.local_port > 65535:
        raise HTTPException(status_code=400, detail="Local port must be between 1 and 65535.")

    t_type = (req.tunnel_type or "cloudflare").strip().lower()
    if t_type not in ("cloudflare", "ngrok", "frp"):
        raise HTTPException(status_code=400, detail="tunnel_type must be 'cloudflare', 'ngrok', or 'frp'.")

    c_mode = (req.connect_mode or "manual").strip().lower()
    if c_mode not in ("auto_cloud", "manual"):
        raise HTTPException(status_code=400, detail="connect_mode must be 'auto_cloud' or 'manual'.")

    if c_mode == "auto_cloud":
        if t_type == "frp":
            if not req.cloud_connection_id and not req.frp_admin_id:
                raise HTTPException(
                    status_code=400,
                    detail="Select an FRP Cloud Connect profile or FRP Admin server for Auto mode.",
                )
        elif not req.cloud_connection_id:
            raise HTTPException(status_code=400, detail="Select a Cloud Connect API profile for Auto Cloud Connect mode.")

    custom_dom = (req.custom_domain or "").strip().lower()
    if not custom_dom and req.name and "." in req.name and " " not in req.name and t_type != "frp":
        custom_dom = req.name.strip().lower()

    initial_remote = f"https://{custom_dom}" if (custom_dom and t_type != "frp") else ""

    db_item = TunnelConfig(
        name=req.name.strip() or (custom_dom or f"{t_type}-{req.local_port}"),
        tunnel_type=t_type,
        local_port=int(req.local_port),
        local_host=(req.local_host or "127.0.0.1").strip() or "127.0.0.1",
        protocol=(req.protocol or "HTTP").upper(),
        connect_mode=c_mode,
        manual_mode=(req.manual_mode or ("token" if req.auth_token else "quick")).lower(),
        cloud_connection_id=req.cloud_connection_id,
        cloud_account_id=(req.cloud_account_id or "").strip(),
        cloud_zone_id=(req.cloud_zone_id or "").strip(),
        cloud_tunnel_id=(req.cloud_tunnel_id or "").strip(),
        auth_token=(req.auth_token or "").strip(),
        custom_domain=custom_dom,
        frp_admin_id=req.frp_admin_id,
        frp_server_addr=(req.frp_server_addr or "").strip(),
        frp_server_port=int(req.frp_server_port or 7000),
        frp_protocol=(req.frp_protocol or "http").strip().lower(),
        frp_remote_port=req.frp_remote_port,
        frp_subdomain=(req.frp_subdomain or "").strip().lower(),
        frp_secret_key=(req.frp_secret_key or "").strip(),
        frp_use_encryption=True if req.frp_use_encryption is None else bool(req.frp_use_encryption),
        frp_use_compression=True if req.frp_use_compression is None else bool(req.frp_use_compression),
        frp_web_port=req.frp_web_port,
        frp_custom_toml=(req.frp_custom_toml or "").strip(),
        execution_mode=(req.execution_mode or "native").lower(),
        https_enabled=True if req.https_enabled is None else bool(req.https_enabled),
        websocket=True if req.websocket is None else bool(req.websocket),
        auto_start=True if req.auto_start is None else bool(req.auto_start),
        timeout=max(1, min(600, int(req.timeout or 30))),
        remote_url=initial_remote,
        status="inactive",
    )
    db.add(db_item)
    await db.commit()
    await db.refresh(db_item)

    if req.start_now:
        try:
            tunnel_res = await TunnelService.launch_tunnel(db, db_item)
        except TunnelProvisionError as exc:
            await db.delete(db_item)
            await db.commit()
            raise HTTPException(status_code=exc.status_code, detail=exc.message)
    else:
        conns = await _conn_map(db)
        frp_admins = await _frp_admin_map(db)
        tunnel_res = TunnelService.serialize_tunnel(db_item, conns, frp_admins)

    emit_sync_event("tunnel", "created", project_name=db_item.name, domain=db_item.custom_domain or "")
    return {
        "success": True,
        "tunnel": tunnel_res,
        "db_id": db_item.id,
    }


@router.put("/{tunnel_id}")
async def update_tunnel(tunnel_id: str, req: TunnelUpdateRequest, db: AsyncSession = Depends(get_db)):
    rec = await _find_tunnel(db, tunnel_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Tunnel not found.")

    was_active = rec.status == "active"
    provider_changed = req.tunnel_type is not None and req.tunnel_type.strip().lower() != rec.tunnel_type

    if req.name is not None:
        rec.name = req.name.strip() or rec.name
    if req.tunnel_type is not None:
        rec.tunnel_type = req.tunnel_type.strip().lower()
    if req.local_port is not None:
        if req.local_port < 1 or req.local_port > 65535:
            raise HTTPException(status_code=400, detail="Local port must be between 1 and 65535.")
        rec.local_port = int(req.local_port)
    if req.local_host is not None:
        rec.local_host = req.local_host.strip() or "127.0.0.1"
    if req.protocol is not None:
        rec.protocol = req.protocol.upper()
    if req.connect_mode is not None:
        rec.connect_mode = req.connect_mode.strip().lower()
    if req.manual_mode is not None:
        rec.manual_mode = req.manual_mode.strip().lower()
    if req.cloud_connection_id is not None:
        rec.cloud_connection_id = req.cloud_connection_id or None
    if req.cloud_account_id is not None:
        rec.cloud_account_id = req.cloud_account_id.strip()
    if req.cloud_zone_id is not None:
        rec.cloud_zone_id = req.cloud_zone_id.strip()
    if req.cloud_tunnel_id is not None:
        rec.cloud_tunnel_id = req.cloud_tunnel_id.strip()
    if req.custom_domain is not None:
        rec.custom_domain = req.custom_domain.strip().lower()
    if req.auth_token is not None:
        if req.manual_mode == "quick" and not req.auth_token.strip():
            rec.auth_token = ""
        elif req.auth_token.strip():
            rec.auth_token = req.auth_token.strip()
    if req.frp_admin_id is not None:
        rec.frp_admin_id = req.frp_admin_id or None
    if req.frp_server_addr is not None:
        rec.frp_server_addr = req.frp_server_addr.strip()
    if req.frp_server_port is not None:
        rec.frp_server_port = int(req.frp_server_port)
    if req.frp_protocol is not None:
        rec.frp_protocol = req.frp_protocol.strip().lower()
    if req.frp_remote_port is not None:
        rec.frp_remote_port = req.frp_remote_port or None
    if req.frp_subdomain is not None:
        rec.frp_subdomain = req.frp_subdomain.strip().lower()
    if req.frp_secret_key is not None and req.frp_secret_key.strip():
        rec.frp_secret_key = req.frp_secret_key.strip()
    if req.frp_use_encryption is not None:
        rec.frp_use_encryption = bool(req.frp_use_encryption)
    if req.frp_use_compression is not None:
        rec.frp_use_compression = bool(req.frp_use_compression)
    if req.frp_web_port is not None:
        rec.frp_web_port = req.frp_web_port or None
    if req.frp_custom_toml is not None:
        rec.frp_custom_toml = req.frp_custom_toml.strip()
    if req.execution_mode is not None:
        rec.execution_mode = req.execution_mode.strip().lower()
    if req.https_enabled is not None:
        rec.https_enabled = bool(req.https_enabled)
    if req.websocket is not None:
        rec.websocket = bool(req.websocket)
    if req.auto_start is not None:
        rec.auto_start = bool(req.auto_start)
    if req.timeout is not None:
        rec.timeout = max(1, min(600, int(req.timeout)))

    if provider_changed and was_active:
        await TunnelService.stop_tunnel(str(rec.id), pid=rec.pid, execution_mode=rec.execution_mode or "native")
        rec.status = "inactive"
        rec.pid = None

    await db.commit()
    await db.refresh(rec)
    conns = await _conn_map(db)
    frp_admins = await _frp_admin_map(db)
    emit_sync_event("tunnel", "updated", project_name=rec.name, domain=rec.custom_domain or "")
    return {"success": True, "tunnel": TunnelService.serialize_tunnel(rec, conns, frp_admins)}


@router.post("/{tunnel_id}/start")
async def start_tunnel(tunnel_id: str, db: AsyncSession = Depends(get_db)):
    rec = await _find_tunnel(db, tunnel_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Tunnel not found.")
    try:
        tunnel_res = await TunnelService.launch_tunnel(db, rec)
        emit_sync_event("tunnel", "started", project_name=rec.name, domain=rec.custom_domain or "")
        return {"success": True, "message": f"Tunnel '{rec.name}' started.", "tunnel": tunnel_res}
    except TunnelProvisionError as exc:
        rec.status = "error"
        rec.last_error = exc.message
        rec.pid = None
        await db.commit()
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.post("/{tunnel_id}/stop")
async def stop_tunnel(tunnel_id: str, db: AsyncSession = Depends(get_db)):
    rec = await _find_tunnel(db, tunnel_id)
    if rec:
        await TunnelService.stop_tunnel(str(rec.id), pid=rec.pid, execution_mode=rec.execution_mode or "native")
        rec.status = "inactive"
        rec.pid = None
        await db.commit()
        await db.refresh(rec)
        conns = await _conn_map(db)
        frp_admins = await _frp_admin_map(db)
        emit_sync_event("tunnel", "stopped", project_name=rec.name, domain=rec.custom_domain or "")
        return {
            "success": True,
            "message": f"Tunnel '{rec.name}' stopped.",
            "tunnel": TunnelService.serialize_tunnel(rec, conns, frp_admins),
        }

    await TunnelService.stop_tunnel(tunnel_id)
    return {"success": True, "message": f"Tunnel {tunnel_id} stopped."}


@router.post("/{tunnel_id}/restart")
async def restart_tunnel(tunnel_id: str, db: AsyncSession = Depends(get_db)):
    rec = await _find_tunnel(db, tunnel_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Tunnel not found.")
    try:
        tunnel_res = await TunnelService.launch_tunnel(db, rec)
        emit_sync_event("tunnel", "restarted", project_name=rec.name, domain=rec.custom_domain or "")
        return {"success": True, "message": f"Tunnel '{rec.name}' restarted.", "tunnel": tunnel_res}
    except TunnelProvisionError as exc:
        rec.status = "error"
        rec.last_error = exc.message
        rec.pid = None
        await db.commit()
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.get("/{tunnel_id}/logs")
async def get_tunnel_logs(tunnel_id: str, lines: int = Query(200), db: AsyncSession = Depends(get_db)):
    rec = await _find_tunnel(db, tunnel_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Tunnel not found.")
    text = TunnelService.read_logs(str(rec.id), tail=max(20, min(1000, lines)))
    return {
        "id": str(rec.id),
        "name": rec.name,
        "status": rec.status,
        "last_error": rec.last_error or "",
        "remote_url": rec.remote_url or "",
        "text": text,
    }


@router.delete("/{tunnel_id}")
async def delete_tunnel(
    tunnel_id: str,
    delete_cloud: bool = Query(True, description="Also delete linked Cloudflare tunnel and DNS CNAME via Cloud API"),
    db: AsyncSession = Depends(get_db),
):
    rec = await _find_tunnel(db, tunnel_id)
    if rec:
        await TunnelService.stop_tunnel(str(rec.id), pid=rec.pid, execution_mode=rec.execution_mode or "native")

        cloud_cleanup: Optional[Dict[str, Any]] = None
        if (
            delete_cloud
            and (rec.tunnel_type or "").lower() == "cloudflare"
            and rec.cloud_connection_id
            and (rec.cloud_tunnel_id or rec.cloud_dns_record_id)
        ):
            conn = await db.get(CloudConnection, rec.cloud_connection_id)
            if conn:
                try:
                    cloud_cleanup = await TunnelService.cleanup_cloudflare_cloud_tunnel(conn, rec)
                except Exception as exc:
                    cloud_cleanup = {
                        "attempted": True,
                        "provider": "cloudflare",
                        "tunnel_deleted": False,
                        "dns_deleted": False,
                        "warnings": [str(exc)],
                    }

        for p in (TunnelService.log_path(str(rec.id)), FrpService.client_toml_path(rec.id)):
            if os.path.isfile(p):
                try:
                    os.remove(p)
                except Exception:
                    pass
        name = rec.name
        await db.delete(rec)
        await db.commit()
        emit_sync_event("tunnel", "deleted", project_name=name)

        msg = f"Tunnel '{name}' deleted."
        if cloud_cleanup and cloud_cleanup.get("attempted"):
            parts = []
            if cloud_cleanup.get("tunnel_deleted"):
                parts.append("remote Cloudflare tunnel removed")
            if cloud_cleanup.get("dns_deleted"):
                parts.append("Cloudflare DNS CNAME removed")
            if parts:
                msg = f"Tunnel '{name}' deleted ({', '.join(parts)})."
            elif cloud_cleanup.get("warnings"):
                msg = f"Tunnel '{name}' deleted locally (Cloudflare cleanup warning: {cloud_cleanup['warnings'][0]})."

        return {"success": True, "message": msg, "cloud_cleanup": cloud_cleanup}

    await TunnelService.stop_tunnel(tunnel_id)
    return {"success": True, "message": f"Tunnel {tunnel_id} deleted."}
