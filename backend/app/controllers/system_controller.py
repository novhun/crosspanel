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
from app.controllers.auth_controller import require_admin
from app.models.user import User
from app.services.os_manager.factory import os_manager_factory
from app.core.config import settings

router = APIRouter(prefix="/system", tags=["System & Metrics"])

@router.get("/settings")
async def get_general_settings(_admin: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(SystemSetting))
    rows = result.scalars().all()
    setting_map = {r.key: r.value for r in rows}
    return {
        "panel_name": setting_map.get("panel_name", settings.PROJECT_NAME),
        "panel_port": setting_map.get("panel_port", str(settings.PORT)),
        "target_os": setting_map.get("target_os", "Linux (systemd)"),
        "timezone": setting_map.get("timezone", "UTC"),
        "terminal_enabled": setting_map.get("terminal_enabled", "true") == "true",
        "two_factor_auth": setting_map.get("two_factor_auth", "false") == "true",
        "auto_updates": setting_map.get("auto_updates", "true") == "true",
        "login_path": setting_map.get("login_path", "/login"),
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
    await db.commit()
    return {"success": True, "message": "Settings saved to database"}

@router.get("/status", response_model=SystemStatus)
async def get_system_status():
    stats = await os_manager_factory.get_system_stats()
    return stats

@router.get("/firewall")
async def get_firewall_rules(db: AsyncSession = Depends(get_db)):
    # Fetch from system firewall
    sys_rules = await os_manager_factory.get_firewall_rules()
    # Also fetch database recorded rules
    result = await db.execute(select(FirewallRule))
    db_rules = result.scalars().all()
    
    combined = list(sys_rules)
    for r in db_rules:
        combined.append({
            "id": r.id,
            "name": r.name,
            "port": r.port,
            "protocol": r.protocol,
            "action": r.action,
            "direction": r.direction,
            "enabled": r.enabled,
            "os_type": r.os_type,
            "created_at": r.created_at
        })
    return combined

@router.post("/firewall")
async def add_firewall_rule(rule_in: FirewallRuleCreate, _admin: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    # Apply to OS Firewall
    os_res = await os_manager_factory.add_firewall_rule(
        name=rule_in.name,
        port=rule_in.port,
        protocol=rule_in.protocol,
        action=rule_in.action,
        direction=rule_in.direction
    )

    db_rule = FirewallRule(
        name=rule_in.name,
        port=rule_in.port,
        protocol=rule_in.protocol,
        action=rule_in.action,
        direction=rule_in.direction,
        enabled=rule_in.enabled,
        os_type=os_manager_factory.os_name
    )
    db.add(db_rule)
    await db.commit()
    await db.refresh(db_rule)
    return {"success": True, "rule": db_rule, "os_result": os_res}

@router.delete("/firewall/{rule_name}")
async def delete_firewall_rule(rule_name: str, _admin: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    os_res = await os_manager_factory.delete_firewall_rule(rule_name)
    if rule_name.isdigit():
        result = await db.execute(select(FirewallRule).where(FirewallRule.id == int(rule_name)))
    else:
        result = await db.execute(select(FirewallRule).where(FirewallRule.name == rule_name))
    rule = result.scalar_one_or_none()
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


@router.get("/logs")
async def get_system_logs(
    lines: int = Query(60, ge=10, le=200),
    category: str = Query("System"),
):
    sys_name = platform.system()
    cat = category.strip().lower()
    raw_lines: List[tuple] = []  # (source, line)

    def collect() -> List[tuple]:
        items: List[tuple] = []
        if cat == "website":
            web_logs = [
                ("nginx/error", "/var/log/nginx/error.log"),
                ("nginx/access", "/var/log/nginx/access.log"),
                ("apache2/error", "/var/log/apache2/error.log"),
                ("httpd/error", "/var/log/httpd/error_log"),
                ("nginx/error", "/opt/homebrew/var/log/nginx/error.log"),
                ("nginx/access", "/opt/homebrew/var/log/nginx/access.log"),
                ("nginx/error", "/usr/local/var/log/nginx/error.log"),
            ]
            for src, p in web_logs:
                for line in _tail_file(p, max(10, lines // 2)):
                    items.append((src, line))

            # Include real runtime logs from CrossPanel-managed web projects
            if os.path.isdir(settings.PROJECTS_DIR):
                for proj in sorted(os.listdir(settings.PROJECTS_DIR)):
                    proj_dir = os.path.join(settings.PROJECTS_DIR, proj)
                    if not os.path.isdir(proj_dir):
                        continue
                    for fn in ("runtime.log", "access.log", "error.log", "app.log"):
                        log_path = os.path.join(proj_dir, fn)
                        for line in _tail_file(log_path, 25):
                            items.append((proj, line))

            # Include deploy/install task logs from TaskQueueManager
            try:
                from app.services.task_queue import TaskQueueManager
                for t in TaskQueueManager.list_tasks():
                    if t.get("category") in ("install", "deploy", "update", "general"):
                        for line in (t.get("logs") or [])[-15:]:
                            items.append((t.get("name", "deploy")[:32], line))
            except Exception:
                pass
        elif cat == "service":
            if sys_name == "Linux":
                out = _run_log_cmd(
                    ["journalctl", "-u", "nginx", "-u", "mariadb", "-u", "mysql", "-u", "docker", "-u", "redis", "-n", str(lines), "--no-pager"],
                    lines,
                )
                for line in out:
                    items.append(("systemd", line))
            elif sys_name == "Darwin":
                for log_dir in ("/opt/homebrew/var/log", "/usr/local/var/log"):
                    if os.path.isdir(log_dir):
                        for root, _dirs, files in os.walk(log_dir):
                            for fn in files:
                                if fn.endswith(".log"):
                                    for line in _tail_file(os.path.join(root, fn), 20):
                                        items.append((fn, line))
            elif sys_name == "Windows":
                out = _run_log_cmd(
                    ["powershell", "-NoProfile", "-Command", f"Get-EventLog -LogName Application -Newest {lines} | Format-Table -HideTableHeaders TimeGenerated,Source,Message"],
                    lines,
                )
                for line in out:
                    items.append(("EventLog", line))

            try:
                from app.services.task_queue import TaskQueueManager
                for t in TaskQueueManager.list_tasks():
                    if t.get("category") in ("service", "install", "fix"):
                        for line in (t.get("logs") or [])[-15:]:
                            items.append((t.get("name", "service")[:32], line))
            except Exception:
                pass
        else:
            if sys_name == "Linux":
                out = _run_log_cmd(["journalctl", "-n", str(lines), "--no-pager"], lines)
                if out:
                    for line in out:
                        items.append(("journald", line))
                else:
                    for p in ("/var/log/syslog", "/var/log/messages"):
                        for line in _tail_file(p, lines):
                            items.append((os.path.basename(p), line))
            elif sys_name == "Darwin":
                sys_log = _tail_file("/var/log/system.log", lines)
                if sys_log:
                    for line in sys_log:
                        items.append(("system.log", line))
                else:
                    out = _run_log_cmd(["log", "show", "--last", "2m", "--style", "compact"], lines)
                    for line in out:
                        items.append(("os_log", line))
            elif sys_name == "Windows":
                out = _run_log_cmd(
                    ["powershell", "-NoProfile", "-Command", f"Get-EventLog -LogName System -Newest {lines} | Format-Table -HideTableHeaders TimeGenerated,Source,Message"],
                    lines,
                )
                for line in out:
                    items.append(("SystemEvent", line))

            # Include CrossPanel task queue logs so system activity is always visible
            try:
                from app.services.task_queue import TaskQueueManager
                for t in TaskQueueManager.list_tasks():
                    for line in (t.get("logs") or [])[-10:]:
                        items.append((t.get("name", "crosspanel")[:32], line))
            except Exception:
                pass
        return items[-lines:]

    raw_lines = await asyncio.to_thread(collect)
    now_str = datetime.datetime.now().strftime("%H:%M:%S")
    entries = []
    for idx, (src, line) in enumerate(raw_lines, start=1):
        entries.append({
            "id": idx,
            "time": now_str,
            "category": category if category in ("System", "Service", "Website") else "System",
            "source": src,
            "level": _classify_level(line),
            "message": line[:200],
            "detail": line,
        })

    return {
        "logs": [line for _src, line in raw_lines],
        "entries": entries,
    }


@router.get("/updates/check")
async def check_panel_updates(_admin: User = Depends(require_admin)):
    from app.services.update_service import UpdateService
    return await asyncio.to_thread(UpdateService.check_for_updates)


@router.post("/updates/apply")
async def apply_panel_update(_admin: User = Depends(require_admin)):
    from app.services.update_service import UpdateService
    return await asyncio.to_thread(UpdateService.apply_update)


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
