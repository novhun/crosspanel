import json
import os
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.models.settings import CloudConnection, DeployedApp, TunnelConfig, Website
from app.schemas.deploy_schemas import TunnelCreateRequest, TunnelUpdateRequest
from app.services.env_sync_service import emit_sync_event
from app.services.package_manager import PackageManagerService
from app.services.tunnel_service import TunnelProvisionError, TunnelService

router = APIRouter(prefix="/tunnel", tags=["Network Tunnels"])


class CloudQuickConnectRequest(BaseModel):
    name: str
    provider: str  # cloudflare, ngrok
    api_token: str
    base_url: Optional[str] = None
    authtoken: Optional[str] = None
    region: Optional[str] = ""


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


@router.get("/list")
async def list_tunnels(db: AsyncSession = Depends(get_db)):
    res = await db.execute(select(TunnelConfig).order_by(TunnelConfig.id.desc()))
    db_tunnels = res.scalars().all()
    await TunnelService.sync_tunnel_runtime(db, db_tunnels)
    conns = await _conn_map(db)
    return [TunnelService.serialize_tunnel(d, conns) for d in db_tunnels]


@router.get("/clients")
async def get_tunnel_clients():
    return await TunnelService.get_clients_status()


@router.post("/clients/{provider}/install")
async def install_tunnel_client(provider: str):
    key_map = {"cloudflare": "cloudflared", "cloudflared": "cloudflared", "ngrok": "ngrok"}
    pkg_key = key_map.get(provider.strip().lower())
    if not pkg_key:
        raise HTTPException(status_code=400, detail=f"Unsupported tunnel provider '{provider}'.")
    res = await PackageManagerService.install_package(pkg_key)
    clients = await TunnelService.get_clients_status()
    return {**res, "clients": clients}


@router.post("/clients/{provider}/uninstall")
async def uninstall_tunnel_client(provider: str):
    key_map = {"cloudflare": "cloudflared", "cloudflared": "cloudflared", "ngrok": "ngrok"}
    pkg_key = key_map.get(provider.strip().lower())
    if not pkg_key:
        raise HTTPException(status_code=400, detail=f"Unsupported tunnel provider '{provider}'.")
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
        item["tunnel_supported"] = prov in ("cloudflare", "ngrok")
        meta = item.get("meta") if isinstance(item.get("meta"), dict) else {}
        item["has_authtoken"] = bool(meta.get("authtoken"))
        profiles.append(item)
    return {"profiles": profiles}


@router.post("/cloud-quick-connect")
async def quick_connect_cloud_profile(req: CloudQuickConnectRequest, db: AsyncSession = Depends(get_db)):
    from app.controllers.cloud_controller import test_cloud_connection

    prov = req.provider.strip().lower()
    if prov not in ("cloudflare", "ngrok"):
        raise HTTPException(status_code=400, detail="Quick Cloud Connect supports 'cloudflare' or 'ngrok'.")

    default_url = "https://api.cloudflare.com/client/v4" if prov == "cloudflare" else "https://api.ngrok.com"
    base_url = (req.base_url or default_url).strip().rstrip("/")
    token = (req.api_token or "").strip()
    if not token:
        raise HTTPException(status_code=400, detail="API token / key is required.")

    meta: Dict[str, Any] = {}
    if req.authtoken and req.authtoken.strip():
        meta["authtoken"] = req.authtoken.strip()

    conn = CloudConnection(
        name=req.name.strip() or ("Cloudflare API v4" if prov == "cloudflare" else "Ngrok API"),
        provider=prov,
        base_url=base_url,
        auth_type="bearer",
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
        return await TunnelService.discover_cloud_resources(conn, account_id=account_id)
    except TunnelProvisionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.post("/create")
async def create_tunnel(req: TunnelCreateRequest, db: AsyncSession = Depends(get_db)):
    if req.local_port < 1 or req.local_port > 65535:
        raise HTTPException(status_code=400, detail="Local port must be between 1 and 65535.")

    t_type = (req.tunnel_type or "cloudflare").strip().lower()
    if t_type not in ("cloudflare", "ngrok"):
        raise HTTPException(status_code=400, detail="tunnel_type must be 'cloudflare' or 'ngrok'.")

    c_mode = (req.connect_mode or "manual").strip().lower()
    if c_mode not in ("auto_cloud", "manual"):
        raise HTTPException(status_code=400, detail="connect_mode must be 'auto_cloud' or 'manual'.")

    if c_mode == "auto_cloud" and not req.cloud_connection_id:
        raise HTTPException(status_code=400, detail="Select a Cloud Connect API profile for Auto Cloud Connect mode.")

    custom_dom = (req.custom_domain or "").strip().lower()
    if not custom_dom and req.name and "." in req.name and " " not in req.name:
        custom_dom = req.name.strip().lower()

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
        execution_mode=(req.execution_mode or "native").lower(),
        https_enabled=True if req.https_enabled is None else bool(req.https_enabled),
        websocket=True if req.websocket is None else bool(req.websocket),
        auto_start=True if req.auto_start is None else bool(req.auto_start),
        timeout=max(1, min(600, int(req.timeout or 30))),
        remote_url=f"https://{custom_dom}" if custom_dom else "",
        status="inactive",
    )
    db.add(db_item)
    await db.commit()
    await db.refresh(db_item)

    if req.start_now:
        try:
            tunnel_res = await TunnelService.launch_tunnel(db, db_item)
        except TunnelProvisionError as exc:
            # Remove unfinished item if initial create+connect failed so user can fix input cleanly
            await db.delete(db_item)
            await db.commit()
            raise HTTPException(status_code=exc.status_code, detail=exc.message)
    else:
        conns = await _conn_map(db)
        tunnel_res = TunnelService.serialize_tunnel(db_item, conns)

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
    emit_sync_event("tunnel", "updated", project_name=rec.name, domain=rec.custom_domain or "")
    return {"success": True, "tunnel": TunnelService.serialize_tunnel(rec, conns)}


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
        emit_sync_event("tunnel", "stopped", project_name=rec.name, domain=rec.custom_domain or "")
        return {"success": True, "message": f"Tunnel '{rec.name}' stopped.", "tunnel": TunnelService.serialize_tunnel(rec, conns)}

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
async def delete_tunnel(tunnel_id: str, db: AsyncSession = Depends(get_db)):
    rec = await _find_tunnel(db, tunnel_id)
    if rec:
        await TunnelService.stop_tunnel(str(rec.id), pid=rec.pid, execution_mode=rec.execution_mode or "native")
        log_file = TunnelService.log_path(str(rec.id))
        if os.path.isfile(log_file):
            try:
                os.remove(log_file)
            except Exception:
                pass
        name = rec.name
        await db.delete(rec)
        await db.commit()
        emit_sync_event("tunnel", "deleted", project_name=name)
        return {"success": True, "message": f"Tunnel '{name}' deleted."}

    await TunnelService.stop_tunnel(tunnel_id)
    return {"success": True, "message": f"Tunnel {tunnel_id} deleted."}
