from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from typing import List, Dict, Any, Optional
import asyncio
import os
import subprocess
import psutil
import platform
import socket
import datetime
import time
from app.db.database import get_db
from app.models.settings import FirewallRule, SystemSetting
from app.schemas.server_stats import (
    SystemStatus,
    FirewallRuleCreate,
    FirewallRuleResponse,
    TargetOSUpdate,
    ProcessInfo,
    HardwareDiagnostics,
    DiskPartitionInfo,
    NetInterfaceInfo
)
from pydantic import BaseModel

class GeneralSettingsPayload(BaseModel):
    panel_name: Optional[str] = None
    panel_port: Optional[str] = None
    target_os: Optional[str] = None
    timezone: Optional[str] = None
    terminal_enabled: Optional[bool] = None
    two_factor_auth: Optional[bool] = None
    auto_updates: Optional[bool] = None
    login_path: Optional[str] = None
    sub_account_default_deployments: Optional[int] = None
    sub_account_max_limit: Optional[int] = None
from app.controllers.auth_controller import require_admin
from app.models.user import User
from app.services.os_manager.factory import os_manager_factory
from app.services.metrics_service import MetricsService
from app.core.config import settings

router = APIRouter(prefix="/system", tags=["System & Metrics"])

def _detected_os_label() -> str:
    if settings.HOST_OS == "mac":
        return "macOS"
    if settings.HOST_OS == "windows":
        return "Windows"
    return "Linux"


def _normalize_factory_target_os(value: str) -> str:
    low = (value or "auto").strip().lower()
    if low == "auto" or low.startswith("auto"):
        return "auto"
    if "mac" in low or "darwin" in low:
        return "mac"
    if "win" in low:
        return "windows"
    if "linux" in low:
        return "linux"
    return "auto"


def _detected_os_label() -> str:
    if settings.HOST_OS == "mac":
        return "macOS (brew services)"
    if settings.HOST_OS == "windows":
        return "Windows (Services)"
    return "Linux (systemd)"


def _normalize_factory_target_os(value: str) -> str:
    low = (value or "auto").strip().lower()
    if low == "auto" or low.startswith("auto"):
        return "auto"
    if "mac" in low or "darwin" in low:
        return "mac"
    if "win" in low:
        return "windows"
    if "linux" in low:
        return "linux"
    return "auto"


@router.get("/settings")
async def get_general_settings(_admin: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(SystemSetting))
    rows = result.scalars().all()
    setting_map = {r.key: r.value for r in rows}
    detected_label = _detected_os_label()
    saved_target_os = setting_map.get("target_os", "auto")
    return {
        "panel_name": setting_map.get("panel_name", settings.PROJECT_NAME),
        "panel_port": setting_map.get("panel_port", str(settings.PORT)),
        "target_os": saved_target_os,
        "detected_os": detected_label,
        "host_os": settings.HOST_OS,
        "host_platform": f"{platform.system()} {platform.release()} ({platform.machine()})",
        "timezone": setting_map.get("timezone", "UTC"),
        "terminal_enabled": setting_map.get("terminal_enabled", "true") == "true",
        "two_factor_auth": setting_map.get("two_factor_auth", "false") == "true",
        "auto_updates": setting_map.get("auto_updates", "true") == "true",
        "login_path": setting_map.get("login_path", "/login"),
        "sub_account_default_deployments": max(0, int(setting_map.get("sub_account_default_deployments", "2") or 2)),
        "sub_account_max_limit": max(1, int(setting_map.get("sub_account_max_limit", "100") or 100)),
    }

@router.post("/settings")
async def save_general_settings(payload: GeneralSettingsPayload, _admin: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    data = payload.model_dump(exclude_unset=True)
    for k, v in data.items():
        val_str = str(v).lower() if isinstance(v, bool) else str(v)
        res = await db.execute(select(SystemSetting).where(SystemSetting.key == k))
        item = res.scalars().first()
        if item:
            item.value = val_str
        else:
            db.add(SystemSetting(key=k, value=val_str))
    if "target_os" in data and data["target_os"] is not None:
        os_manager_factory.set_target_os(_normalize_factory_target_os(str(data["target_os"])))
    await db.commit()
    return {"success": True, "message": "Settings saved to database"}

@router.get("/status", response_model=SystemStatus)
async def get_system_status():
    stats = await os_manager_factory.get_system_stats()
    return stats


@router.get("/metrics/history")
async def get_metrics_history(
    range: str = Query(default="1h", description="Preset window: 5m, 15m, 30m, 1h, 6h, 1d, 7d, this_month, 30d, custom"),
    start_date: Optional[str] = Query(default=None, description="ISO date or datetime (YYYY-MM-DD or YYYY-MM-DDTHH:MM)"),
    end_date: Optional[str] = Query(default=None, description="ISO date or datetime (YYYY-MM-DD or YYYY-MM-DDTHH:MM)"),
    db: AsyncSession = Depends(get_db),
):
    """Return time-series CPU, RAM, Disk, Network Traffic, and Disk I/O history with summary stats."""
    return await MetricsService.query_history(
        db=db,
        range_key=range,
        start_date=start_date,
        end_date=end_date,
    )


@router.post("/metrics/sample")
async def trigger_metrics_sample(db: AsyncSession = Depends(get_db)):
    """Record an immediate live host metric sample into SQLite."""
    snap = await MetricsService.record_sample(db=db)
    return {
        "success": True,
        "recorded_at": snap["recorded_at"].isoformat() + "Z",
        "cpu_percent": snap["cpu_percent"],
        "ram_percent": snap["ram_percent"],
        "disk_percent": snap["disk_percent"],
    }


@router.delete("/metrics/history")
async def clear_metrics_history(
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Clear stored historical metric samples."""
    from sqlalchemy import delete as sql_delete
    from app.models.settings import MetricSample

    await db.execute(sql_delete(MetricSample))
    await db.commit()
    return {"success": True, "message": "Metric monitor history cleared."}

class FirewallTogglePayload(BaseModel):
    setting: str = "firewall"  # firewall, stealth, block_all, allow_signed
    enabled: bool
    use_admin_prompt: bool = False


class FirewallApplyPayload(BaseModel):
    use_admin_prompt: bool = False


class MacFirewallAppPayload(BaseModel):
    app_path: str
    action: str = "allow"  # allow, block, remove
    use_admin_prompt: bool = False


@router.get("/firewall/status")
async def get_firewall_status(db: AsyncSession = Depends(get_db)):
    status = await os_manager_factory.get_firewall_status()
    result = await db.execute(select(FirewallRule))
    db_rules = result.scalars().all()
    status["managed_rules_count"] = len(db_rules)
    status["enabled_rules_count"] = sum(1 for r in db_rules if r.enabled)
    return status


@router.get("/firewall")
async def get_firewall_rules(db: AsyncSession = Depends(get_db)):
    sys_rules = await os_manager_factory.get_firewall_rules()
    result = await db.execute(select(FirewallRule).order_by(FirewallRule.id.desc()))
    db_rules = result.scalars().all()

    pf_anchor_ports = {
        (str(r.get("port", "")).replace("-", ":"), str(r.get("protocol", "")).upper(), str(r.get("action", "")).upper())
        for r in sys_rules
        if r.get("source") == "pf-anchor"
    }

    combined: List[Dict[str, Any]] = []
    for r in db_rules:
        norm_port = str(r.port or "").replace("-", ":")
        key = (norm_port, str(r.protocol or "TCP").upper(), str(r.action or "ALLOW").upper())
        combined.append({
            "id": r.id,
            "name": r.name,
            "port": r.port,
            "protocol": r.protocol,
            "action": r.action,
            "direction": r.direction,
            "enabled": r.enabled,
            "os_type": r.os_type,
            "source": "managed",
            "applied_to_os": True if (os_manager_factory.os_name != "mac" or key in pf_anchor_ports) else False,
            "created_at": r.created_at,
        })

    # Include non-duplicate OS-native rules (skip pf-anchor duplicates already represented by managed DB rules)
    for sr in sys_rules:
        if sr.get("source") == "pf-anchor":
            continue
        combined.append(sr)
    return combined


@router.post("/firewall")
async def add_firewall_rule(rule_in: FirewallRuleCreate, _admin: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    from app.services.os_manager.mac.commands import normalize_port_spec
    norm_port, port_err = normalize_port_spec(rule_in.port)
    if port_err:
        raise HTTPException(status_code=400, detail=port_err)

    proto = (rule_in.protocol or "TCP").upper()
    if proto not in ("TCP", "UDP", "ANY"):
        proto = "TCP"
    act = "DENY" if (rule_in.action or "").upper() == "DENY" else "ALLOW"
    direction = "OUT" if (rule_in.direction or "").upper() == "OUT" else "IN"
    clean_name = (rule_in.name or "").strip() or f"Port {norm_port}"

    os_res = await os_manager_factory.add_firewall_rule(
        name=clean_name,
        port=norm_port,
        protocol=proto,
        action=act,
        direction=direction,
    )

    db_rule = FirewallRule(
        name=clean_name,
        port=norm_port,
        protocol=proto,
        action=act,
        direction=direction,
        enabled=rule_in.enabled,
        os_type=os_manager_factory.os_name,
    )
    db.add(db_rule)
    await db.commit()
    await db.refresh(db_rule)

    return {
        "success": True,
        "rule": {
            "id": db_rule.id,
            "name": db_rule.name,
            "port": db_rule.port,
            "protocol": db_rule.protocol,
            "action": db_rule.action,
            "direction": db_rule.direction,
            "enabled": db_rule.enabled,
            "os_type": db_rule.os_type,
            "source": "managed",
            "applied_to_os": bool(os_res.get("applied_to_os", os_res.get("success"))),
            "created_at": db_rule.created_at,
        },
        "os_result": os_res,
    }


@router.patch("/firewall/{rule_id}/toggle")
async def toggle_firewall_rule(rule_id: int, _admin: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    rule = await db.get(FirewallRule, rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="Firewall rule not found")
    rule.enabled = not bool(rule.enabled)
    await db.commit()
    await db.refresh(rule)

    all_rules = (await db.execute(select(FirewallRule))).scalars().all()
    os_res = await os_manager_factory.sync_firewall_rules(
        [
            {
                "name": r.name,
                "port": r.port,
                "protocol": r.protocol,
                "action": r.action,
                "direction": r.direction,
                "enabled": r.enabled,
            }
            for r in all_rules
        ],
        use_admin_prompt=False,
    )
    return {"success": True, "enabled": rule.enabled, "os_result": os_res}


@router.post("/firewall/apply")
async def apply_firewall_rules(payload: FirewallApplyPayload, _admin: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    all_rules = (await db.execute(select(FirewallRule))).scalars().all()
    os_res = await os_manager_factory.sync_firewall_rules(
        [
            {
                "name": r.name,
                "port": r.port,
                "protocol": r.protocol,
                "action": r.action,
                "direction": r.direction,
                "enabled": r.enabled,
            }
            for r in all_rules
        ],
        use_admin_prompt=payload.use_admin_prompt,
    )
    status = await os_manager_factory.get_firewall_status()
    return {"success": bool(os_res.get("success")), "os_result": os_res, "status": status}


@router.post("/firewall/toggle")
async def toggle_os_firewall(payload: FirewallTogglePayload, _admin: User = Depends(require_admin)):
    res = await os_manager_factory.set_firewall_setting(
        setting=payload.setting,
        enabled=payload.enabled,
        use_admin_prompt=payload.use_admin_prompt,
    )
    status = await os_manager_factory.get_firewall_status()
    return {"success": bool(res.get("success")), "os_result": res, "status": status}


@router.post("/firewall/mac-app")
async def manage_mac_firewall_app(payload: MacFirewallAppPayload, _admin: User = Depends(require_admin)):
    res = await os_manager_factory.manage_mac_firewall_app(
        app_path=payload.app_path,
        action=payload.action,
        use_admin_prompt=payload.use_admin_prompt,
    )
    status = await os_manager_factory.get_firewall_status()
    return {"success": bool(res.get("success")), "os_result": res, "status": status}


@router.delete("/firewall/{rule_name:path}")
async def delete_firewall_rule(rule_name: str, _admin: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    rule = None
    if rule_name.isdigit():
        result = await db.execute(select(FirewallRule).where(FirewallRule.id == int(rule_name)))
        rule = result.scalar_one_or_none()
    if rule is None:
        result = await db.execute(select(FirewallRule).where(FirewallRule.name == rule_name))
        rule = result.scalar_one_or_none()

    target_name = rule.name if rule else rule_name
    target_port = rule.port if rule else ""
    os_res = await os_manager_factory.delete_firewall_rule(target_name, port=target_port)

    if rule:
        await db.delete(rule)
        await db.commit()
    return {"success": True, "os_result": os_res}

@router.post("/target-os")
async def set_target_os(payload: TargetOSUpdate, _admin: User = Depends(require_admin)):
    valid_targets = ["auto", "windows", "linux", "mac"]
    if payload.target_os.lower() not in valid_targets:
        raise HTTPException(status_code=400, detail="Invalid target OS. Choose auto, windows, linux, or mac.")
    
    settings.TARGET_OS = payload.target_os.lower()
    os_manager_factory.set_target_os(settings.TARGET_OS)
    return {"success": True, "target_os": settings.TARGET_OS, "message": f"Target environment switched to {settings.TARGET_OS.upper()}"}

@router.post("/terminal-toggle")
async def toggle_terminal(_admin: User = Depends(require_admin)):
    settings.TERMINAL_ENABLED = not settings.TERMINAL_ENABLED
    return {"success": True, "terminal_enabled": settings.TERMINAL_ENABLED}

_io_prev_state: Dict[str, Any] = {
    "ts": 0.0,
    "net_by_nic": {},
    "disk_read": 0,
    "disk_write": 0,
}

@router.get("/io-stats")
async def get_io_stats(nic: str = Query("All")):
    now = time.monotonic()
    prev_ts = _io_prev_state["ts"]
    dt = max(now - prev_ts, 0.1) if prev_ts > 0 else 0.0

    # Network counters per NIC
    try:
        per_nic = psutil.net_io_counters(pernic=True) or {}
    except Exception:
        per_nic = {}

    interfaces = [
        name for name, c in per_nic.items()
        if not name.startswith("lo") and (c.bytes_sent > 0 or c.bytes_recv > 0)
    ]
    if not interfaces:
        interfaces = list(per_nic.keys())

    if nic != "All" and nic in per_nic:
        c = per_nic[nic]
        bytes_sent = c.bytes_sent
        bytes_recv = c.bytes_recv
    else:
        bytes_sent = sum(c.bytes_sent for name, c in per_nic.items() if not name.startswith("lo")) if per_nic else 0
        bytes_recv = sum(c.bytes_recv for name, c in per_nic.items() if not name.startswith("lo")) if per_nic else 0

    prev_net = _io_prev_state["net_by_nic"].get(nic)
    if dt > 0 and prev_net is not None:
        upstream_kbps = round(max(0, bytes_sent - prev_net[0]) / 1024 / dt, 2)
        downstream_kbps = round(max(0, bytes_recv - prev_net[1]) / 1024 / dt, 2)
    else:
        upstream_kbps = 0.0
        downstream_kbps = 0.0
    _io_prev_state["net_by_nic"][nic] = (bytes_sent, bytes_recv)

    # Disk I/O counters
    try:
        disk_io = psutil.disk_io_counters()
        read_bytes = disk_io.read_bytes if disk_io else 0
        write_bytes = disk_io.write_bytes if disk_io else 0
    except Exception:
        read_bytes = 0
        write_bytes = 0

    if dt > 0 and prev_ts > 0:
        read_mbps = round(max(0, read_bytes - _io_prev_state["disk_read"]) / (1024 * 1024) / dt, 2)
        write_mbps = round(max(0, write_bytes - _io_prev_state["disk_write"]) / (1024 * 1024) / dt, 2)
    else:
        read_mbps = 0.0
        write_mbps = 0.0

    _io_prev_state["disk_read"] = read_bytes
    _io_prev_state["disk_write"] = write_bytes
    _io_prev_state["ts"] = now

    # Mounted physical disk partitions (deduplicated & skipping virtual/simulator/recovery mounts)
    disks = []
    seen_devices = set()
    is_mac = platform.system() == "Darwin"
    try:
        parts = psutil.disk_partitions(all=False)
        if is_mac:
            # On macOS APFS, "/" is the sealed OS snapshot and "/System/Volumes/Data" holds user data
            # sharing the same container. Show a single clean "Root (/)" using Data volume stats if present.
            data_part = next((p for p in parts if p.mountpoint == "/System/Volumes/Data"), None)
            root_part = next((p for p in parts if p.mountpoint == "/"), None)
            primary = data_part or root_part
            if primary:
                try:
                    usage = psutil.disk_usage(primary.mountpoint)
                    if usage.total > 0:
                        seen_devices.add(primary.device)
                        if root_part:
                            seen_devices.add(root_part.device)
                        disks.append({
                            "name": "Root (/)",
                            "device": primary.device,
                            "used_gb": round(usage.used / (1024 ** 3), 2),
                            "capacity_gb": round(usage.total / (1024 ** 3), 2),
                        })
                except Exception:
                    pass

        for part in parts:
            mp = part.mountpoint
            opts = set((part.opts or "").split(","))
            if part.device in seen_devices:
                continue
            if is_mac:
                if (
                    mp == "/"
                    or mp.startswith("/System/Volumes")
                    or mp.startswith("/private/")
                    or mp == "/Volumes/Recovery"
                    or "ro" in opts
                ):
                    continue
            else:
                if (
                    part.fstype in ("tmpfs", "devtmpfs", "squashfs", "overlay")
                    or mp.startswith(("/snap", "/run/", "/dev", "/sys", "/proc", "/boot/efi"))
                ):
                    continue
            try:
                usage = psutil.disk_usage(mp)
                if usage.total <= 0:
                    continue
                seen_devices.add(part.device)
                label = "Root (/)" if mp == "/" else (mp.rsplit("/", 1)[-1] if mp.startswith("/Volumes/") else mp)
                disks.append({
                    "name": label or mp,
                    "device": part.device,
                    "used_gb": round(usage.used / (1024 ** 3), 2),
                    "capacity_gb": round(usage.total / (1024 ** 3), 2),
                })
            except Exception:
                continue
    except Exception:
        pass

    return {
        "upstream_kbps": upstream_kbps,
        "downstream_kbps": downstream_kbps,
        "sent_gb": round(bytes_sent / (1024 ** 3), 3),
        "received_gb": round(bytes_recv / (1024 ** 3), 3),
        "read_mbps": read_mbps,
        "write_mbps": write_mbps,
        "interfaces": sorted(interfaces),
        "disks": disks,
    }

@router.get("/processes", response_model=List[ProcessInfo])
async def list_system_processes(
    sort_by: str = Query("cpu", pattern="^(cpu|memory|pid|name)$"),
    limit: int = Query(50, ge=5, le=200),
    search: Optional[str] = Query(None)
):
    procs = []
    for p in psutil.process_iter(['pid', 'name', 'status', 'create_time', 'num_threads']):
        try:
            p_dict = p.info
            name = p_dict.get('name') or "Unknown"
            if search and search.lower() not in name.lower() and search not in str(p_dict.get('pid')):
                continue
            
            # Fast resource lookup with fallback
            try:
                cpu_p = p.cpu_percent(interval=None) or 0.0
            except Exception:
                cpu_p = 0.0
            
            try:
                mem_info = p.memory_info()
                mem_mb = round(mem_info.rss / (1024 * 1024), 2)
                mem_p = round(p.memory_percent(), 2)
            except Exception:
                mem_mb = 0.0
                mem_p = 0.0

            try:
                u_name = p.username()
            except Exception:
                u_name = "SYSTEM"

            c_time = "N/A"
            if p_dict.get('create_time'):
                try:
                    c_time = datetime.datetime.fromtimestamp(p_dict['create_time']).strftime('%Y-%m-%d %H:%M:%S')
                except Exception:
                    pass

            procs.append(ProcessInfo(
                pid=p_dict['pid'],
                name=name,
                username=u_name,
                cpu_percent=round(cpu_p, 1),
                memory_percent=round(mem_p, 1),
                memory_mb=mem_mb,
                status=str(p_dict.get('status') or "running"),
                num_threads=p_dict.get('num_threads') or 1,
                create_time=c_time
            ))
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    if sort_by == "cpu":
        procs.sort(key=lambda x: x.cpu_percent, reverse=True)
    elif sort_by == "memory":
        procs.sort(key=lambda x: x.memory_mb, reverse=True)
    elif sort_by == "pid":
        procs.sort(key=lambda x: x.pid)
    elif sort_by == "name":
        procs.sort(key=lambda x: x.name.lower())

    return procs[:limit]

@router.post("/processes/{pid}/kill")
async def kill_process(pid: int):
    if pid <= 4:
        raise HTTPException(status_code=400, detail="Cannot kill critical system kernel process (PID <= 4)")
    try:
        proc = psutil.Process(pid)
        name = proc.name()
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except psutil.TimeoutExpired:
            proc.kill()
        return {"success": True, "pid": pid, "name": name, "message": f"Process {name} (PID: {pid}) terminated successfully."}
    except psutil.NoSuchProcess:
        raise HTTPException(status_code=404, detail="Process not found or already terminated")
    except psutil.AccessDenied:
        raise HTTPException(status_code=403, detail="Access denied: elevated privileges required to terminate this process")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to terminate process: {str(e)}")

@router.get("/hardware", response_model=HardwareDiagnostics)
async def get_hardware_diagnostics():
    # CPU
    try:
        cpu_freq = psutil.cpu_freq()
    except Exception:
        cpu_freq = None
    freq_curr = round(cpu_freq.current, 1) if cpu_freq else 0.0
    freq_max = round(cpu_freq.max, 1) if cpu_freq else 0.0

    # Memory
    mem = psutil.virtual_memory()
    swap = psutil.swap_memory()

    # Partitions
    partitions_data = []
    for part in psutil.disk_partitions(all=False):
        try:
            usage = psutil.disk_usage(part.mountpoint)
            partitions_data.append(DiskPartitionInfo(
                device=part.device,
                mountpoint=part.mountpoint,
                fstype=part.fstype,
                total_gb=round(usage.total / (1024 ** 3), 2),
                used_gb=round(usage.used / (1024 ** 3), 2),
                free_gb=round(usage.free / (1024 ** 3), 2),
                percent=usage.percent
            ))
        except Exception:
            continue

    # Network Interfaces
    net_ifaces = []
    try:
        addrs = psutil.net_if_addrs()
        for iface_name, addr_list in addrs.items():
            for addr in addr_list:
                family_str = "IPv4" if addr.family == socket.AF_INET else ("IPv6" if hasattr(socket, 'AF_INET6') and addr.family == socket.AF_INET6 else str(addr.family))
                if addr.address and not addr.address.startswith("127.") and addr.address != "::1":
                    net_ifaces.append(NetInterfaceInfo(
                        interface=iface_name,
                        family=family_str,
                        address=addr.address,
                        netmask=addr.netmask
                    ))
    except Exception:
        pass

    # Boot time
    boot_ts = psutil.boot_time()
    boot_str = datetime.datetime.fromtimestamp(boot_ts).strftime('%Y-%m-%d %H:%M:%S')
    uptime_sec = round(datetime.datetime.now().timestamp() - boot_ts, 1)

    cpu_model = platform.processor() or "Multi-Core CPU"
    if not cpu_model or cpu_model.isspace():
        cpu_model = platform.machine()

    return HardwareDiagnostics(
        cpu_model=cpu_model,
        architecture=platform.machine(),
        physical_cores=psutil.cpu_count(logical=False) or 1,
        logical_cores=psutil.cpu_count(logical=True) or 1,
        cpu_freq_current=freq_curr,
        cpu_freq_max=freq_max,
        ram_total_gb=round(mem.total / (1024 ** 3), 2),
        ram_used_gb=round(mem.used / (1024 ** 3), 2),
        swap_total_gb=round(swap.total / (1024 ** 3), 2),
        swap_used_gb=round(swap.used / (1024 ** 3), 2),
        swap_percent=swap.percent,
        boot_time=boot_str,
        uptime_seconds=uptime_sec,
        hostname=platform.node(),
        os_name=platform.system(),
        os_version=platform.version(),
        partitions=partitions_data,
        network_interfaces=net_ifaces
    )

def _tail_file(path: str, lines: int) -> List[str]:
    if not os.path.isfile(path) or not os.access(path, os.R_OK):
        return []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read().splitlines()
        return content[-lines:]
    except Exception:
        return []


def _classify_level(text: str) -> str:
    lower = text.lower()
    if any(k in lower for k in ("error", "err ", "fail", "critical", "fatal", "panic", "exception")):
        return "Error"
    if any(k in lower for k in ("warn", "deprecated", "timeout", "retry")):
        return "Warning"
    return "Info"


def _run_log_cmd(cmd: List[str], limit: int) -> List[str]:
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=4)
        if res.returncode == 0 and res.stdout.strip():
            return [line for line in res.stdout.splitlines() if line.strip()][-limit:]
    except Exception:
        pass
    return []


class LogRetentionPayload(BaseModel):
    enabled: Optional[bool] = None
    retention_days: Optional[int] = None
    metrics_retention_days: Optional[int] = None
    include_project_logs: Optional[bool] = None


class LogCleanPayload(BaseModel):
    category: str = "All"
    older_than_days: Optional[int] = None
    include_metrics: bool = False


@router.get("/logs")
async def get_system_logs(
    lines: int = Query(100, ge=10, le=500),
    category: str = Query("System"),
    db: AsyncSession = Depends(get_db),
):
    from app.services.log_service import collect_logs

    return await collect_logs(category=category, lines=lines, db=db)


@router.get("/logs/storage")
async def get_system_log_storage(db: AsyncSession = Depends(get_db)):
    from app.services.log_service import get_log_storage_stats

    return await get_log_storage_stats(db)


@router.get("/logs/retention")
async def get_system_log_retention(db: AsyncSession = Depends(get_db)):
    from app.services.log_service import get_log_retention_policy

    return await get_log_retention_policy(db)


@router.put("/logs/retention")
async def update_system_log_retention(
    payload: LogRetentionPayload,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    from app.services.log_service import save_log_retention_policy

    updated = await save_log_retention_policy(db, payload.model_dump(exclude_unset=True))
    return {
        "success": True,
        "retention": updated,
        "message": (
            f"Auto-clean enabled ({updated['retention_days']} days retention)."
            if updated["enabled"]
            else "Auto-clean policy disabled."
        ),
    }


@router.post("/logs/clean")
async def clean_system_logs(
    payload: LogCleanPayload,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    from app.services.log_service import clean_logs

    return await clean_logs(
        db=db,
        category=payload.category,
        older_than_days=payload.older_than_days,
        include_metrics=payload.include_metrics,
    )


@router.post("/logs/clear")
async def clear_system_logs(
    category: str = Query("Panel"),
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    from app.services.log_service import clean_logs

    res = await clean_logs(db=db, category=category, older_than_days=None, include_metrics=False)
    return {
        "success": True,
        "cleared": res["cleared_files"],
        "freed_bytes": res["freed_bytes"],
        "freed_formatted": res["freed_formatted"],
        "category": category,
        "message": res["message"],
    }


class UpdateApplyPayload(BaseModel):
    tag: Optional[str] = None
    source: str = "auto"  # auto | release | branch
    skip_build: bool = False


@router.get("/updates/check")
async def check_panel_updates(_admin: User = Depends(require_admin)):
    from app.services.update_service import UpdateService
    return await asyncio.to_thread(UpdateService.check_for_updates)


@router.get("/updates/releases")
async def list_panel_releases(
    limit: int = Query(15, ge=1, le=30),
    _admin: User = Depends(require_admin),
):
    from app.services.update_service import UpdateService
    return await asyncio.to_thread(UpdateService.list_releases, limit)


@router.post("/updates/apply")
async def apply_panel_update(
    payload: Optional[UpdateApplyPayload] = None,
    _admin: User = Depends(require_admin),
):
    from app.services.update_service import UpdateService
    target_tag = payload.tag if payload else None
    source = payload.source if payload else "auto"
    skip_build = payload.skip_build if payload else False
    return await asyncio.to_thread(
        UpdateService.apply_update,
        False,
        skip_build,
        target_tag,
        source,
    )


@router.post("/restart")
async def restart_panel_endpoint(_admin: User = Depends(require_admin)):
    import sys
    from pathlib import Path
    backend_dir = Path(__file__).resolve().parents[2]
    env = os.environ.copy()
    env["PYTHONPATH"] = str(backend_dir)
    subprocess.Popen(
        [sys.executable, "-m", "app.services.CLI.csp", "restart"],
        cwd=str(backend_dir),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    return {"success": True, "message": "CrossPanel restart initiated. Refresh the page in a few seconds."}
