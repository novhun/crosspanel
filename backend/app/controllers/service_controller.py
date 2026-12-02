import os
import psutil
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.db.database import get_db
from app.models.settings import ManagedService
from app.services.docker_service import DockerService
from app.services.os_manager.factory import os_manager_factory
from app.services.package_manager import get_os_type

router = APIRouter(prefix="/service", tags=["Service Management"])


class ModeSwitchRequest(BaseModel):
    mode: str  # 'native' or 'docker'


class ServiceActionRequest(BaseModel):
    mode: Optional[str] = None


class InstallRequest(BaseModel):
    mode: str = "native"
    version: Optional[str] = "latest"


class UninstallRequest(BaseModel):
    mode: Optional[str] = "native"


class ConfigSaveRequest(BaseModel):
    default_port: Optional[int] = None
    content: Optional[str] = None


_PROCESS_KEYWORDS: Dict[str, tuple] = {
    "nginx": ("nginx",),
    "apache": ("httpd", "apache2"),
    "php-fpm": ("php-fpm", "php"),
    "mariadb": ("mariadbd", "mysqld", "mysql"),
    "postgresql": ("postgres",),
    "redis": ("redis-server", "redis"),
    "memcached": ("memcached",),
    "supervisor": ("supervisord",),
    "docker": ("dockerd", "com.docker.backend", "docker"),
}


def _collect_service_metrics() -> Dict[str, Dict[str, float]]:
    metrics: Dict[str, Dict[str, float]] = {k: {"cpu": 0.0, "mem_mb": 0.0} for k in _PROCESS_KEYWORDS}
    try:
        for proc in psutil.process_iter(["name", "cpu_percent", "memory_info"]):
            pname = (proc.info.get("name") or "").lower()
            if not pname:
                continue
            for svc_key, kws in _PROCESS_KEYWORDS.items():
                if any(kw in pname for kw in kws):
                    metrics[svc_key]["cpu"] += float(proc.info.get("cpu_percent") or 0.0)
                    mem_info = proc.info.get("memory_info")
                    if mem_info:
                        metrics[svc_key]["mem_mb"] += mem_info.rss / (1024.0 * 1024.0)
    except Exception:
        pass
    return metrics


def _resolve_config_path(canon: str) -> str:
    candidates_map: Dict[str, List[str]] = {
        "nginx": ["/opt/homebrew/etc/nginx/nginx.conf", "/usr/local/etc/nginx/nginx.conf", "/etc/nginx/nginx.conf", "C:\\nginx\\conf\\nginx.conf"],
        "apache": ["/opt/homebrew/etc/httpd/httpd.conf", "/usr/local/etc/httpd/httpd.conf", "/etc/apache2/apache2.conf", "/etc/httpd/conf/httpd.conf"],
        "php-fpm": ["/opt/homebrew/etc/php/8.3/php-fpm.conf", "/opt/homebrew/etc/php/8.2/php-fpm.conf", "/etc/php/8.3/fpm/php-fpm.conf", "/etc/php-fpm.conf"],
        "mariadb": ["/opt/homebrew/etc/my.cnf", "/usr/local/etc/my.cnf", "/etc/mysql/mariadb.conf.d/50-server.cnf", "/etc/my.cnf"],
        "postgresql": ["/opt/homebrew/var/postgresql@16/postgresql.conf", "/etc/postgresql/16/main/postgresql.conf", "/var/lib/pgsql/data/postgresql.conf"],
        "redis": ["/opt/homebrew/etc/redis.conf", "/usr/local/etc/redis.conf", "/etc/redis/redis.conf", "/etc/redis.conf"],
        "memcached": ["/opt/homebrew/etc/memcached.conf", "/etc/memcached.conf"],
        "supervisor": ["/opt/homebrew/etc/supervisord.conf", "/etc/supervisor/supervisord.conf", "/etc/supervisord.conf"],
    }
    candidates = candidates_map.get(canon, [f"/etc/{canon}/{canon}.conf"])
    for p in candidates:
        if os.path.isfile(p):
            return p
    return candidates[0]


DEFAULT_SERVICES = [
    {
        "name": "nginx",
        "display_name": "Nginx Web Server",
        "description": "High-performance HTTP web server & reverse proxy.",
        "default_port": 80,
        "category": "web",
        "docker_image": "nginx:alpine",
        "docker_container_name": "crosspanel_nginx",
        "supports_docker": True,
    },
    {
        "name": "apache",
        "display_name": "Apache",
        "description": "HTTP web server with dynamic module support.",
        "default_port": 8081,
        "category": "web",
        "docker_image": "httpd:alpine",
        "docker_container_name": "crosspanel_apache",
        "supports_docker": True,
    },
    {
        "name": "php-fpm",
        "display_name": "PHP-FPM Runtime",
        "description": "FastCGI Process Manager for PHP web applications.",
        "default_port": 9000,
        "category": "runtime",
        "docker_image": "php:8.2-fpm-alpine",
        "docker_container_name": "crosspanel_phpfpm",
        "supports_docker": True,
    },
    {
        "name": "mariadb",
        "display_name": "MariaDB Database Server",
        "description": "Fast, open-source SQL relational database engine.",
        "default_port": 3306,
        "category": "db",
        "docker_image": "mariadb:10.11",
        "docker_container_name": "crosspanel_mariadb",
        "supports_docker": True,
    },
    {
        "name": "postgresql",
        "display_name": "PostgreSQL",
        "description": "Advanced enterprise object-relational SQL database.",
        "default_port": 5432,
        "category": "db",
        "docker_image": "postgres:16-alpine",
        "docker_container_name": "crosspanel_postgres",
        "supports_docker": True,
    },
    {
        "name": "redis",
        "display_name": "Redis Cache Server",
        "description": "In-memory data structure store for caching and sessions.",
        "default_port": 6379,
        "category": "cache",
        "docker_image": "redis:alpine",
        "docker_container_name": "crosspanel_redis",
        "supports_docker": True,
    },
    {
        "name": "memcached",
        "display_name": "Memcached",
        "description": "High-performance distributed memory object caching system.",
        "default_port": 11211,
        "category": "cache",
        "docker_image": "memcached:alpine",
        "docker_container_name": "crosspanel_memcached",
        "supports_docker": True,
    },
    {
        "name": "supervisor",
        "display_name": "Supervisor",
        "description": "Process control system for background workers and queues.",
        "default_port": 9001,
        "category": "runtime",
        "docker_image": "ochinchina/supervisord:latest",
        "docker_container_name": "crosspanel_supervisor",
        "supports_docker": True,
    },
    {
        "name": "docker",
        "display_name": "Docker Engine",
        "description": "Container virtualization runtime for isolated apps.",
        "default_port": 2375,
        "category": "container",
        "docker_image": "",
        "docker_container_name": "",
        "supports_docker": False,
    },
]


def _canonical_service_name(name: str) -> str:
    n = name.lower().strip().replace(" ", "-")
    if "nginx" in n:
        return "nginx"
    if "apache" in n or "httpd" in n:
        return "apache"
    if "php" in n:
        return "php-fpm"
    if "maria" in n:
        return "mariadb"
    if "mysql" in n:
        return "mysql"
    if "postgres" in n:
        return "postgresql"
    if "redis" in n:
        return "redis"
    if "memcached" in n:
        return "memcached"
    if "supervisor" in n:
        return "supervisor"
    if "docker" in n:
        return "docker"
    return n


async def _ensure_seed_services(db: AsyncSession) -> List[ManagedService]:
    result = await db.execute(select(ManagedService))
    existing = result.scalars().all()
    existing_names = {s.name for s in existing}
    added = False
    for s_def in DEFAULT_SERVICES:
        if s_def["name"] not in existing_names:
            db.add(
                ManagedService(
                    name=s_def["name"],
                    display_name=s_def["display_name"],
                    description=s_def["description"],
                    default_port=s_def["default_port"],
                    category=s_def["category"],
                    run_mode="native",
                    docker_image=s_def["docker_image"],
                    docker_container_name=s_def["docker_container_name"],
                )
            )
            added = True
    if added:
        await db.commit()
        result = await db.execute(select(ManagedService))
        existing = result.scalars().all()
    return existing


_SUPPORTS_DOCKER = {s["name"]: s["supports_docker"] for s in DEFAULT_SERVICES}


@router.get("/list")
async def list_services(db: AsyncSession = Depends(get_db)):
    services = await _ensure_seed_services(db)
    os_type = get_os_type()
    proc_metrics = _collect_service_metrics()
    output: List[Dict[str, Any]] = []

    for svc in services:
        supports_docker = _SUPPORTS_DOCKER.get(svc.name, svc.name != "docker")
        native_info = await os_manager_factory.get_service_status(svc.name)
        native_installed = bool(native_info.get("installed", False))
        native_running = bool(native_info.get("is_active", False))
        native_status = "running" if native_running else ("stopped" if native_installed else "not_installed")

        docker_installed = False
        docker_running = False
        docker_available = False
        docker_status = "not_installed"
        if supports_docker:
            d_info = await DockerService.get_service_container_info(svc.name)
            docker_available = bool(d_info.get("docker_available", False))
            docker_installed = bool(d_info.get("installed", False))
            docker_running = bool(d_info.get("is_active", False))
            docker_status = d_info.get("status", "stopped") if docker_installed else "not_installed"

        # Smart run_mode selection if only one is actually installed on host
        effective_mode = svc.run_mode
        if effective_mode == "docker" and not supports_docker:
            effective_mode = "native"
        elif effective_mode == "native" and not native_installed and docker_installed:
            effective_mode = "docker"
        elif effective_mode == "docker" and not docker_installed and native_installed:
            effective_mode = "native"

        active_status = docker_status if effective_mode == "docker" else native_status
        is_active = docker_running if effective_mode == "docker" else native_running
        installed = docker_installed or native_installed
        available_modes = ["native", "docker"] if supports_docker else ["native"]

        output.append({
            "id": svc.id,
            "name": svc.name,
            "display_name": svc.display_name,
            "description": svc.description,
            "default_port": svc.default_port,
            "category": svc.category,
            "run_mode": effective_mode,
            "supports_docker": supports_docker,
            "available_modes": available_modes,
            "status": "running" if is_active else "stopped",
            "is_active": is_active,
            "installed": installed,
            "native_installed": native_installed,
            "native_running": native_running,
            "native_status": native_status,
            "native_version": native_info.get("version") or "",
            "docker_installed": docker_installed,
            "docker_running": docker_running,
            "docker_status": docker_status,
            "docker_available": docker_available,
            "docker_image": svc.docker_image,
            "docker_container_name": svc.docker_container_name,
            "version": (native_info.get("version") or svc.docker_image or "") if installed else "",
            "install_command": native_info.get("install_command") or "",
            "uninstall_command": native_info.get("uninstall_command") or "",
            "manager": native_info.get("manager") or "",
            "binary_path": native_info.get("binary_path") or "",
            "os_type": os_type,
            "cpu_percent": round(proc_metrics.get(svc.name, {}).get("cpu", 0.0), 1),
            "memory_mb": round(proc_metrics.get(svc.name, {}).get("mem_mb", 0.0), 1),
            "config_path": _resolve_config_path(svc.name),
        })

    return output


@router.post("/{service_name}/install")
async def install_service_endpoint(
    service_name: str,
    req: InstallRequest,
    db: AsyncSession = Depends(get_db),
):
    from app.services.task_queue import TaskQueueManager
    canon = _canonical_service_name(service_name)
    mode = req.mode.lower()
    if mode not in ("native", "docker"):
        raise HTTPException(status_code=400, detail="Mode must be 'native' or 'docker'")

    task_id = TaskQueueManager.create_task(f"Install service {canon} ({mode})", category="install")
    TaskQueueManager.append_log(task_id, f"Installing {canon} in {mode} mode (version={req.version or 'latest'})...")

    result = await db.execute(select(ManagedService).where(ManagedService.name == canon))
    svc = result.scalar_one_or_none()

    if mode == "docker":
        if not _SUPPORTS_DOCKER.get(canon, canon != "docker"):
            TaskQueueManager.complete_task(task_id, success=False, message=f"{service_name} does not support Docker mode")
            raise HTTPException(status_code=400, detail=f"{service_name} does not support Docker mode")
        res = await DockerService.install_service_container(canon, req.version or "latest")
    else:
        res = await os_manager_factory.install_service(canon, version=req.version)

    if res.get("output"):
        TaskQueueManager.append_log(task_id, res["output"])
    TaskQueueManager.complete_task(task_id, success=bool(res.get("success", False)), message=res.get("message") or "")

    if svc and res.get("success"):
        svc.run_mode = mode
        await db.commit()

    return {
        "success": bool(res.get("success", False)),
        "task_id": task_id,
        "name": canon,
        "mode": mode,
        "version": res.get("version") or req.version or "latest",
        "requires_terminal": bool(res.get("requires_terminal", False)),
        "command": res.get("command") or "",
        "output": res.get("output") or "",
        "message": res.get("message") or "",
    }


@router.post("/{service_name}/uninstall")
async def uninstall_service_endpoint(
    service_name: str,
    req: UninstallRequest = UninstallRequest(),
    db: AsyncSession = Depends(get_db),
):
    canon = _canonical_service_name(service_name)
    result = await db.execute(select(ManagedService).where(ManagedService.name == canon))
    svc = result.scalar_one_or_none()

    mode = (req.mode or (svc.run_mode if svc else "native")).lower()
    if mode == "docker":
        res = await DockerService.uninstall_service_container(canon)
    else:
        res = await os_manager_factory.uninstall_service(canon)

    return {
        "success": bool(res.get("success", False)),
        "name": canon,
        "mode": mode,
        "requires_terminal": bool(res.get("requires_terminal", False)),
        "command": res.get("command") or "",
        "output": res.get("output") or "",
        "message": res.get("message") or "",
    }


@router.post("/{service_name}/mode")
async def switch_service_mode(service_name: str, req: ModeSwitchRequest, db: AsyncSession = Depends(get_db)):
    if req.mode not in ("native", "docker"):
        raise HTTPException(status_code=400, detail="Mode must be 'native' or 'docker'")

    canon = _canonical_service_name(service_name)
    result = await db.execute(select(ManagedService).where(ManagedService.name == canon))
    svc = result.scalar_one_or_none()
    if not svc:
        raise HTTPException(status_code=404, detail=f"Service '{service_name}' not found")
    if req.mode == "docker" and not _SUPPORTS_DOCKER.get(canon, canon != "docker"):
        raise HTTPException(status_code=400, detail=f"Service '{svc.display_name}' runs natively and does not support Docker container mode")

    svc.run_mode = req.mode
    await db.commit()
    return {"success": True, "name": canon, "mode": req.mode, "message": f"{svc.display_name} switched to {req.mode.upper()} mode."}


@router.post("/{service_name}/start")
async def start_service(
    service_name: str,
    req: ServiceActionRequest = ServiceActionRequest(),
    db: AsyncSession = Depends(get_db),
):
    canon = _canonical_service_name(service_name)
    result = await db.execute(select(ManagedService).where(ManagedService.name == canon))
    svc = result.scalar_one_or_none()
    target_mode = req.mode or (svc.run_mode if svc else "native")

    if target_mode == "docker":
        if not _SUPPORTS_DOCKER.get(canon, canon != "docker"):
            raise HTTPException(status_code=400, detail="Docker mode unsupported for this service")
        res = await DockerService.start_service_container(canon)
    else:
        res = await os_manager_factory.start_service(canon)

    return {
        "success": bool(res.get("success", False)),
        "mode": target_mode,
        "requires_terminal": bool(res.get("requires_terminal", False)),
        "command": res.get("command") or "",
        "message": res.get("message") or "",
        "details": res,
    }


@router.post("/{service_name}/stop")
async def stop_service(
    service_name: str,
    req: ServiceActionRequest = ServiceActionRequest(),
    db: AsyncSession = Depends(get_db),
):
    canon = _canonical_service_name(service_name)
    result = await db.execute(select(ManagedService).where(ManagedService.name == canon))
    svc = result.scalar_one_or_none()
    target_mode = req.mode or (svc.run_mode if svc else "native")

    if target_mode == "docker":
        res = await DockerService.stop_service_container(canon)
    else:
        res = await os_manager_factory.stop_service(canon)

    return {
        "success": bool(res.get("success", False)),
        "mode": target_mode,
        "requires_terminal": bool(res.get("requires_terminal", False)),
        "command": res.get("command") or "",
        "message": res.get("message") or "",
        "details": res,
    }


@router.post("/{service_name}/restart")
async def restart_service(
    service_name: str,
    req: ServiceActionRequest = ServiceActionRequest(),
    db: AsyncSession = Depends(get_db),
):
    canon = _canonical_service_name(service_name)
    result = await db.execute(select(ManagedService).where(ManagedService.name == canon))
    svc = result.scalar_one_or_none()
    target_mode = req.mode or (svc.run_mode if svc else "native")

    if target_mode == "docker":
        res = await DockerService.restart_service_container(canon)
    else:
        res = await os_manager_factory.restart_service(canon)

    return {
        "success": bool(res.get("success", False)),
        "mode": target_mode,
        "requires_terminal": bool(res.get("requires_terminal", False)),
        "command": res.get("command") or "",
        "message": res.get("message") or "",
        "details": res,
    }


@router.get("/{service_name}/logs")
async def get_service_logs(
    service_name: str,
    mode: Optional[str] = None,
    lines: int = 80,
    db: AsyncSession = Depends(get_db),
):
    canon = _canonical_service_name(service_name)
    result = await db.execute(select(ManagedService).where(ManagedService.name == canon))
    svc = result.scalar_one_or_none()
    target_mode = mode or (svc.run_mode if svc else "native")

    if target_mode == "docker":
        cname = svc.docker_container_name if svc and svc.docker_container_name else f"crosspanel_{canon}"
        logs_text = await DockerService.get_container_logs(cname, lines=lines)
    else:
        logs_text = await os_manager_factory.get_service_logs(canon, lines=lines)
    return {"name": canon, "mode": target_mode, "logs": logs_text}


@router.get("/{service_name}/config")
async def get_service_config(service_name: str, db: AsyncSession = Depends(get_db)):
    canon = _canonical_service_name(service_name)
    result = await db.execute(select(ManagedService).where(ManagedService.name == canon))
    svc = result.scalar_one_or_none()
    config_path = _resolve_config_path(canon)
    exists = os.path.isfile(config_path)
    content = ""
    if exists and os.access(config_path, os.R_OK):
        try:
            with open(config_path, "r", encoding="utf-8", errors="replace") as f:
                content = f.read(65536)
        except Exception as e:
            content = f"# Unable to read {config_path}: {e}\n"
    return {
        "name": canon,
        "config_path": config_path,
        "exists": exists,
        "content": content,
        "default_port": svc.default_port if svc else None,
    }


@router.put("/{service_name}/config")
async def save_service_config(
    service_name: str,
    req: ConfigSaveRequest,
    db: AsyncSession = Depends(get_db),
):
    canon = _canonical_service_name(service_name)
    result = await db.execute(select(ManagedService).where(ManagedService.name == canon))
    svc = result.scalar_one_or_none()
    if svc and req.default_port is not None:
        svc.default_port = req.default_port
        await db.commit()

    config_path = _resolve_config_path(canon)
    file_written = False
    file_message = ""
    if req.content is not None and req.content.strip():
        try:
            parent = os.path.dirname(config_path)
            if os.path.isdir(parent) and os.access(config_path if os.path.exists(config_path) else parent, os.W_OK):
                with open(config_path, "w", encoding="utf-8") as f:
                    f.write(req.content)
                file_written = True
            else:
                file_message = f"Config path '{config_path}' is not writable without elevated permissions; port setting saved."
        except Exception as e:
            file_message = f"Could not write '{config_path}': {e}"

    return {
        "success": True,
        "name": canon,
        "config_path": config_path,
        "file_written": file_written,
        "message": file_message or f"Configuration saved for {canon}.",
    }
