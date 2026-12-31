import asyncio
import datetime
import getpass
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import urllib.parse
import urllib.request
import zipfile
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.controllers.auth_controller import get_current_user, require_admin, require_staff
from app.core.config import settings
from app.db.database import get_db
from app.models.settings import DatabaseBackup, ManagedDatabase, SubAccount
from app.models.user import User
from app.services.docker_service import DockerService
from app.services.os_manager.factory import os_manager_factory
from app.services.package_manager import PackageManagerService, get_os_type
from app.services.sub_account_guard import check_new_database, ensure_names_available, is_admin_db_user

router = APIRouter(prefix="/database", tags=["Database Management"])

DB_TOOLS_DIR = os.path.join(settings.DATA_DIR, "db_tools")

DB_ENGINE_SPECS = [
    {
        "name": "MariaDB",
        "canonical_name": "mariadb",
        "category": "SQL Relational",
        "default_port": 3306,
        "default_version": "11.4",
        "available_versions": ["11.4.3", "10.11.10"],
        "description": "High-performance MySQL-compatible relational database server",
        "docker_supported": True,
    },
    {
        "name": "PostgreSQL",
        "canonical_name": "postgresql",
        "category": "SQL Relational",
        "default_port": 5432,
        "default_version": "17",
        "available_versions": ["17.4", "16.8"],
        "description": "Advanced enterprise object-relational database system",
        "docker_supported": True,
    },
    {
        "name": "MongoDB",
        "canonical_name": "mongodb",
        "category": "NoSQL Document",
        "default_port": 27017,
        "default_version": "7",
        "available_versions": ["8", "7"],
        "description": "Flexible JSON document-oriented NoSQL engine",
        "docker_supported": True,
    },
    {
        "name": "Redis",
        "canonical_name": "redis",
        "category": "Cache / Key-Value",
        "default_port": 6379,
        "default_version": "5.0",
        "available_versions": ["5.0.14.1", "7.4"],
        "description": "Ultra-fast in-memory key-value data store and broker",
        "docker_supported": True,
    },
    {
        "name": "SQLite",
        "canonical_name": "sqlite",
        "category": "Embedded SQL",
        "default_port": 0,
        "default_version": sqlite3.sqlite_version,
        "available_versions": [sqlite3.sqlite_version],
        "description": "Zero-configuration embedded relational database",
        "docker_supported": False,
    },
]

DB_TOOL_SPECS = {
    "crossdata": {
        "id": "crossdata",
        "name": "CrossData (SSO)",
        "engines": "PostgreSQL · MariaDB · MySQL · MongoDB · Redis",
        "description": "Universal browser database studio (cross-db) with 1-click AES-256-GCM SSO, data grid editing, SQL/NoSQL runner, and backup/restore.",
        "default_port": 4000,
        "docker_container": "crosspanel_crossdata",
        "docker_image": "crosspanel/crossdata:latest",
        "docker_env": [],
        "docker_internal_port": 4000,
        "default_credentials": "1-Click Encrypted SSO from CrossPanel Databases (AUTH_MODE=sso)",
    },
    "phpmyadmin": {
        "id": "phpmyadmin",
        "name": "phpMyAdmin",
        "engines": "MariaDB / MySQL",
        "description": "Web administration interface for MariaDB & MySQL databases, users, and SQL queries.",
        "default_port": 8888,
        "docker_container": "crosspanel_phpmyadmin",
        "docker_image": "phpmyadmin/phpmyadmin:latest",
        "docker_env": ["-e", "PMA_ARBITRARY=1", "-e", "PMA_HOST=host.docker.internal", "-e", "UPLOAD_LIMIT=256M"],
        "docker_internal_port": 80,
        "default_credentials": "Log in with your MariaDB/MySQL database username & password",
    },
    "pgadmin": {
        "id": "pgadmin",
        "name": "pgAdmin 4",
        "engines": "PostgreSQL",
        "description": "Official feature-rich PostgreSQL administration & query platform.",
        "default_port": 5050,
        "docker_container": "crosspanel_pgadmin",
        "docker_image": "dpage/pgadmin4:latest",
        "docker_env": ["-e", "PGADMIN_DEFAULT_EMAIL=admin@crosspanel.local", "-e", "PGADMIN_DEFAULT_PASSWORD=crosspanel"],
        "docker_internal_port": 80,
        "default_credentials": "Email: admin@crosspanel.local · Password: crosspanel (Docker)",
    },
    "adminer": {
        "id": "adminer",
        "name": "Adminer",
        "engines": "MariaDB · PostgreSQL · SQLite · MongoDB",
        "description": "Lightweight unified database management UI supporting SQL and NoSQL engines.",
        "default_port": 8089,
        "docker_container": "crosspanel_adminer",
        "docker_image": "adminer:latest",
        "docker_env": ["-e", "ADMINER_DESIGN=pepa-linha-dark"],
        "docker_internal_port": 8080,
        "default_credentials": "Select System (MySQL / PostgreSQL / SQLite) and log in with DB user",
    },
    "mongo-express": {
        "id": "mongo-express",
        "name": "Mongo Express",
        "engines": "MongoDB",
        "description": "Web-based MongoDB administrative interface to inspect collections and documents.",
        "default_port": 8084,
        "docker_container": "crosspanel_mongo_express",
        "docker_image": "mongo-express:latest",
        "docker_env": ["-e", "ME_CONFIG_MONGODB_SERVER=host.docker.internal", "-e", "ME_CONFIG_BASICAUTH_USERNAME=admin", "-e", "ME_CONFIG_BASICAUTH_PASSWORD=crosspanel"],
        "docker_internal_port": 8081,
        "default_credentials": "Basic Auth: admin / crosspanel",
    },
}


def _canonical_engine(engine_name: str) -> str:
    low = engine_name.lower().strip()
    if "maria" in low:
        return "mariadb"
    if "mysql" in low:
        return "mysql"
    if "postgres" in low:
        return "postgresql"
    if "mongo" in low:
        return "mongodb"
    if "redis" in low:
        return "redis"
    if "sqlite" in low:
        return "sqlite"
    return low


def build_connection_string(
    engine: str,
    db_name: str,
    user: str = "root",
    password: str = "",
    host: str = "127.0.0.1",
    port: int = 0,
) -> str:
    low = engine.lower()
    if "sqlite" in low or port == 0:
        sqlite_path = os.path.abspath(os.path.join(settings.PROJECTS_DIR, "sqlite_dbs", f"{db_name}.db"))
        return f"sqlite:///{sqlite_path}"
    u_enc = urllib.parse.quote(user or "", safe="")
    p_enc = urllib.parse.quote(password or "", safe="")
    auth = f"{u_enc}:{p_enc}@" if password else (f"{u_enc}@" if u_enc else "")
    if "postgres" in low:
        return f"postgresql://{auth}{host}:{port or 5432}/{db_name}"
    if "mongo" in low:
        return f"mongodb://{auth}{host}:{port or 27017}/{db_name}?authSource={db_name}"
    if "redis" in low:
        return f"redis://{auth}{host}:{port or 6379}/0"
    return f"mysql://{auth}{host}:{port or 3306}/{db_name}"


class TestConnectionRequest(BaseModel):
    host: str = "127.0.0.1"
    port: int
    engine: Optional[str] = "PostgreSQL"


class CreateDatabaseRequest(BaseModel):
    name: str
    engine: str = "PostgreSQL"
    user: str = "root"
    password: Optional[str] = ""
    host: str = "127.0.0.1"
    port: Optional[int] = None
    admin_user: Optional[str] = None
    admin_password: Optional[str] = None


class CreateDbUserRequest(BaseModel):
    engine: str = "MariaDB"
    username: str
    password: str
    grant_database: Optional[str] = None
    admin_user: Optional[str] = None
    admin_password: Optional[str] = None


class UpdateUserPasswordRequest(BaseModel):
    engine: str = "MariaDB"
    username: str
    new_password: str
    database_name: Optional[str] = None
    host: str = "127.0.0.1"
    port: Optional[int] = None
    admin_user: Optional[str] = None
    admin_password: Optional[str] = None


class AdminCredentialsSaveRequest(BaseModel):
    engine: str = "MariaDB"
    username: str = "root"
    password: str = ""
    host: str = "127.0.0.1"
    port: Optional[int] = None


class AdminPasswordRequest(BaseModel):
    engine: str = "MariaDB"
    new_password: str
    admin_user: Optional[str] = None
    current_password: Optional[str] = None
    host: str = "127.0.0.1"
    port: Optional[int] = None


class EngineInstallRequest(BaseModel):
    mode: str = "native"
    version: Optional[str] = "latest"


class EngineUninstallRequest(BaseModel):
    mode: Optional[str] = "native"


class EngineActionRequest(BaseModel):
    mode: Optional[str] = None


class ToolInstallRequest(BaseModel):
    mode: str = "native"
    port: Optional[int] = None
    version: Optional[str] = "latest"


class ToolModeRequest(BaseModel):
    mode: Optional[str] = "native"
    port: Optional[int] = None


class DbLoginRequest(BaseModel):
    engine: str = "MariaDB"
    host: str = "127.0.0.1"
    port: Optional[int] = None
    username: str = "root"
    password: str = ""
    database: Optional[str] = ""


class DbQueryRequest(BaseModel):
    engine: str = "MariaDB"
    host: str = "127.0.0.1"
    port: Optional[int] = None
    username: str = "root"
    password: str = ""
    database: Optional[str] = ""
    query: str


def check_port(host: str, port: int, timeout: float = 1.0) -> bool:
    if port <= 0:
        return False
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except Exception:
        return False


def _is_pid_running(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        import psutil

        if not psutil.pid_exists(pid):
            return False
        proc = psutil.Process(pid)
        return proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE
    except Exception:
        if os.name == "nt":
            return False
        try:
            os.kill(pid, 0)
            return True
        except Exception:
            return False


def _detached_popen_kwargs() -> Dict[str, Any]:
    if os.name == "nt":
        flags = 0
        for flag_name in ("DETACHED_PROCESS", "CREATE_NEW_PROCESS_GROUP", "CREATE_NO_WINDOW"):
            flags |= getattr(subprocess, flag_name, 0)
        return {"creationflags": flags, "stdin": subprocess.DEVNULL, "close_fds": True}
    return {"start_new_session": True, "stdin": subprocess.DEVNULL}


def _read_tool_pid(tool_dir: str) -> Optional[int]:
    pid_path = os.path.join(tool_dir, ".tool.pid")
    if not os.path.isfile(pid_path):
        return None
    try:
        with open(pid_path, "r", encoding="utf-8") as pf:
            pid = int(pf.read().strip())
        if _is_pid_running(pid):
            return pid
    except Exception:
        pass
    try:
        os.remove(pid_path)
    except Exception:
        pass
    return None


def _kill_tool_pid(tool_dir: str, port: Optional[int] = None) -> None:
    pid_path = os.path.join(tool_dir, ".tool.pid")
    killed_pids = set()
    if os.path.isfile(pid_path):
        try:
            with open(pid_path, "r", encoding="utf-8") as pf:
                pid = int(pf.read().strip())
            if pid > 0:
                killed_pids.add(pid)
                try:
                    import psutil

                    proc = psutil.Process(pid)
                    proc.terminate()
                    try:
                        proc.wait(timeout=2.0)
                    except psutil.TimeoutExpired:
                        proc.kill()
                except Exception:
                    if os.name != "nt":
                        os.kill(pid, 15)
        except Exception:
            pass
        try:
            os.remove(pid_path)
        except Exception:
            pass

    # Also clean up any orphaned tool processes still bound to this tool_dir or port
    # (prevents duplicate Windows SO_REUSEADDR php.exe listeners serving stale config)
    try:
        import psutil

        norm_dir = os.path.normcase(os.path.abspath(tool_dir))
        port_tokens = (f":{port}",) if port else ()
        for proc in psutil.process_iter(["pid", "name", "cmdline"]):
            pid = proc.info.get("pid")
            if not pid or pid in killed_pids or pid == os.getpid():
                continue
            cmdline = proc.info.get("cmdline") or []
            joined = " ".join(str(c) for c in cmdline)
            joined_norm = os.path.normcase(joined)
            matches_dir = norm_dir in joined_norm
            matches_port = bool(port_tokens and any(tok in joined for tok in port_tokens) and any(k in joined_norm for k in ("php", "pgadmin", "mongo-express")))
            if matches_dir or matches_port:
                try:
                    proc.terminate()
                    try:
                        proc.wait(timeout=2.0)
                    except psutil.TimeoutExpired:
                        proc.kill()
                except Exception:
                    pass
    except Exception:
        pass


async def _detect_tool(tool_id: str) -> Dict[str, Any]:
    spec = DB_TOOL_SPECS[tool_id]
    os_type = get_os_type()
    tool_dir = os.path.join(DB_TOOLS_DIR, tool_id)
    meta_file = os.path.join(tool_dir, "meta.json")
    port = spec["default_port"]
    if os.path.isfile(meta_file):
        try:
            port = int(json.loads(open(meta_file, "r", encoding="utf-8").read()).get("port", port))
        except Exception:
            pass

    native_installed = False
    native_running = False
    if tool_id in ("phpmyadmin", "adminer"):
        if os.path.isfile(os.path.join(tool_dir, "index.php")):
            native_installed = True
        elif tool_id == "phpmyadmin" and os.path.isdir("/usr/share/phpmyadmin"):
            native_installed = True
        elif tool_id == "adminer" and (os.path.isdir("/usr/share/adminer") or os.path.isfile("/usr/share/adminer/adminer.php")):
            native_installed = True
        native_running = _read_tool_pid(tool_dir) is not None
    elif tool_id == "pgadmin":
        if os.path.isdir(os.path.join(tool_dir, ".venv")):
            native_installed = True
        elif PackageManagerService.find_binary(["pgadmin4", "pgadmin4-web"]):
            native_installed = True
        elif os_type == "darwin" and os.path.isdir("/Applications/pgAdmin 4.app"):
            native_installed = True
        native_running = _read_tool_pid(tool_dir) is not None
    elif tool_id == "crossdata":
        from app.services.crossdata_service import CrossDataService
        sso_cfg = CrossDataService.get_sso_config()
        if sso_cfg.get("port"):
            port = int(sso_cfg["port"])
        native_installed = CrossDataService.is_native_installed()
        native_running = CrossDataService.is_native_running(port, pid_running=_read_tool_pid(tool_dir) is not None)
    elif tool_id == "mongo-express":
        if os.path.isfile(os.path.join(tool_dir, "node_modules", "mongo-express", "app.js")):
            native_installed = True
        elif PackageManagerService.find_binary(["mongo-express"]):
            native_installed = True
        native_running = _read_tool_pid(tool_dir) is not None

    docker_available = await DockerService.is_docker_running()
    docker_installed = False
    docker_running = False
    cname = spec["docker_container"]
    if docker_available:
        ins = await DockerService.run_cmd(["docker", "inspect", "--format", "{{json .State}}", cname], timeout=4.0)
        if ins["success"] and ins["stdout"]:
            docker_installed = True
            try:
                docker_running = bool(json.loads(ins["stdout"]).get("Running", False))
            except Exception:
                pass

    installed = native_installed or docker_installed
    running = native_running or docker_running
    active_mode = "docker" if (docker_installed and not native_installed) or docker_running else "native"

    extra_fields: Dict[str, Any] = {}
    tool_url = f"http://localhost:{port}"
    if tool_id == "crossdata":
        from app.services.crossdata_service import CrossDataService
        pub_sso = CrossDataService.get_public_sso_config()
        ext_url = str(pub_sso.get("external_url") or "").strip()
        if ext_url:
            tool_url = ext_url
        extra_fields = {
            "sso_supported": True,
            "external_url": ext_url,
            "sso_secret_masked": pub_sso.get("sso_secret_masked", ""),
            "sso_ready": bool(running or ext_url),
        }

    return {
        "id": tool_id,
        "name": spec["name"],
        "engines": spec["engines"],
        "description": spec["description"],
        "port": port,
        "url": tool_url,
        "installed": installed,
        "running": running,
        "native_installed": native_installed,
        "native_running": native_running,
        "docker_installed": docker_installed,
        "docker_running": docker_running,
        "docker_available": docker_available,
        "active_mode": active_mode,
        "default_credentials": spec["default_credentials"],
        "os_type": os_type,
        **extra_fields,
    }


def _find_php_bin() -> Optional[str]:
    return (
        PackageManagerService.find_binary(["php.exe", "php", "php8.3", "php8.2", "php8.1"], service_key="php-fpm")
        or PackageManagerService.find_binary(["php", "php8.3", "php8.2", "php8.1", "php.exe"])
    )


async def _start_native_tool(tool_id: str, port: int) -> Dict[str, Any]:
    tool_dir = os.path.join(DB_TOOLS_DIR, tool_id)
    _kill_tool_pid(tool_dir, port=port)
    os.makedirs(tool_dir, exist_ok=True)
    log_path = os.path.join(tool_dir, "tool.log")
    popen_kw = _detached_popen_kwargs()

    if tool_id in ("phpmyadmin", "adminer"):
        php_bin = _find_php_bin()
        if not php_bin:
            return {"success": False, "message": "PHP runtime is required to serve native phpMyAdmin/Adminer. Install PHP-FPM first or choose Docker mode."}
        php_ini: Optional[str] = None
        if os.name == "nt":
            php_ini = PackageManagerService.ensure_php_win_extensions(php_bin)
        doc_root = tool_dir
        if not os.path.isfile(os.path.join(doc_root, "index.php")):
            if tool_id == "phpmyadmin" and os.path.isdir("/usr/share/phpmyadmin"):
                doc_root = "/usr/share/phpmyadmin"
            elif tool_id == "adminer" and os.path.isfile("/usr/share/adminer/adminer.php"):
                doc_root = "/usr/share/adminer"
        php_cmd = [php_bin]
        if php_ini and os.path.isfile(php_ini):
            php_cmd.extend(["-c", php_ini])
        php_cmd.extend(["-S", f"0.0.0.0:{port}", "-t", doc_root])
        php_env = dict(os.environ)
        php_dir = os.path.dirname(php_bin)
        if php_dir and php_dir not in php_env.get("PATH", ""):
            php_env["PATH"] = f"{php_dir}{os.pathsep}{php_env.get('PATH', '')}"
        with open(log_path, "ab") as out_fp:
            proc = subprocess.Popen(
                php_cmd,
                cwd=doc_root,
                env=php_env,
                stdout=out_fp,
                stderr=out_fp,
                **popen_kw,
            )
        with open(os.path.join(tool_dir, ".tool.pid"), "w", encoding="utf-8") as f:
            f.write(str(proc.pid))
        await asyncio.sleep(0.5)
        if proc.poll() is not None:
            tail = ""
            if os.path.isfile(log_path):
                with open(log_path, "r", encoding="utf-8", errors="replace") as lf:
                    tail = "\n".join(lf.read().splitlines()[-8:]).strip()
            return {"success": False, "message": f"{DB_TOOL_SPECS[tool_id]['name']} exited immediately after launch.{(' Logs: ' + tail) if tail else ''}"}
        return {"success": True, "url": f"http://localhost:{port}", "message": f"{DB_TOOL_SPECS[tool_id]['name']} started natively on port {port}."}

    if tool_id == "pgadmin":
        py_name = "python.exe" if os.name == "nt" else "python"
        venv_py = os.path.join(tool_dir, ".venv", "Scripts" if os.name == "nt" else "bin", py_name)
        if not os.path.isfile(venv_py):
            return {"success": False, "message": "pgAdmin native venv not found. Install pgAdmin 4 first."}
        env = dict(os.environ)
        env["PGADMIN_LISTEN_PORT"] = str(port)
        env["PGADMIN_LISTEN_ADDRESS"] = "0.0.0.0"
        with open(log_path, "ab") as out_fp:
            proc = subprocess.Popen(
                [venv_py, "-m", "pgadmin4"],
                cwd=tool_dir,
                env=env,
                stdout=out_fp,
                stderr=out_fp,
                **popen_kw,
            )
        with open(os.path.join(tool_dir, ".tool.pid"), "w", encoding="utf-8") as f:
            f.write(str(proc.pid))
        await asyncio.sleep(0.8)
        return {"success": True, "url": f"http://localhost:{port}", "message": f"pgAdmin 4 started natively on port {port}."}

    if tool_id == "crossdata":
        from app.services.crossdata_service import CrossDataService
        return await CrossDataService.start_native(port)

    if tool_id == "mongo-express":
        node_bin = PackageManagerService.find_binary(["node", "node.exe"])
        app_js = os.path.join(tool_dir, "node_modules", "mongo-express", "app.js")
        if node_bin and os.path.isfile(app_js):
            env = dict(os.environ)
            env["VCAP_APP_PORT"] = str(port)
            env["ME_CONFIG_SITE_PORT"] = str(port)
            with open(log_path, "ab") as out_fp:
                proc = subprocess.Popen([node_bin, app_js], cwd=tool_dir, env=env, stdout=out_fp, stderr=out_fp, **popen_kw)
            with open(os.path.join(tool_dir, ".tool.pid"), "w", encoding="utf-8") as f:
                f.write(str(proc.pid))
            return {"success": True, "url": f"http://localhost:{port}", "message": f"Mongo Express started on port {port}."}
        return {"success": False, "message": "Node.js / mongo-express runtime not installed."}

    return {"success": False, "message": f"Unknown tool: {tool_id}"}


# ── Live DB Engine Execution Helpers ───────────────────────────────────────────

def _find_pg_bin(names: List[str]) -> Optional[str]:
    hit = PackageManagerService.find_binary(names, service_key="postgresql")
    if hit:
        return hit
    if os.name == "nt":
        try:
            import psutil

            if hasattr(psutil, "win_service_get"):
                from app.services.package_manager import PACKAGE_CATALOG

                for svc in PACKAGE_CATALOG.get("postgresql", {}).get("service_names", []):
                    try:
                        bp = str(psutil.win_service_get(svc).as_dict().get("binpath") or "").strip()
                        exe_m = re.match(r'^"([^"]+)"|^(\S+)', bp)
                        exe_path = (exe_m.group(1) or exe_m.group(2)) if exe_m else ""
                        if exe_path and os.path.isfile(exe_path):
                            bdir = os.path.dirname(exe_path)
                            for n in names:
                                cand = os.path.join(bdir, n)
                                if os.path.isfile(cand):
                                    return cand
                    except Exception:
                        continue
        except Exception:
            pass
    return None


def _find_maria_bin(names: List[str]) -> Optional[str]:
    return PackageManagerService.find_binary(names, service_key="mariadb") or PackageManagerService.find_binary(
        names, service_key="mysql"
    )


async def _exec_subprocess_capture(
    cmd: List[str],
    stdin_bytes: Optional[bytes] = None,
    env: Optional[Dict[str, str]] = None,
    timeout: float = 12.0,
    timeout_msg: str = "Command timed out.",
) -> Dict[str, Any]:
    """Run a subprocess safely across all asyncio event loops (including Windows SelectorEventLoop under uvicorn --reload)."""
    def _run_sync() -> Dict[str, Any]:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        try:
            cp = subprocess.run(
                cmd,
                input=stdin_bytes,
                stdin=None if stdin_bytes is not None else subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
                timeout=timeout,
                creationflags=creationflags,
            )
            return {
                "success": cp.returncode == 0,
                "stdout": (cp.stdout or b"").decode("utf-8", errors="replace").strip(),
                "stderr": (cp.stderr or b"").decode("utf-8", errors="replace").strip(),
                "returncode": cp.returncode,
            }
        except subprocess.TimeoutExpired:
            return {"success": False, "stdout": "", "stderr": timeout_msg, "returncode": -1}
        except Exception as exc:
            return {"success": False, "stdout": "", "stderr": str(exc), "returncode": -1}

    return await asyncio.to_thread(_run_sync)


DB_ADMIN_CREDS_FILE = os.path.join(settings.DATA_DIR, "db_admin_creds.json")


def _load_db_admin_creds() -> Dict[str, Dict[str, str]]:
    if not os.path.isfile(DB_ADMIN_CREDS_FILE):
        return {}
    try:
        with open(DB_ADMIN_CREDS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_db_admin_cred(engine: str, username: str, password: str) -> None:
    canon = _canonical_engine(engine)
    if canon == "mysql":
        canon = "mariadb"
    creds = _load_db_admin_creds()
    creds[canon] = {"username": username, "password": password}
    try:
        os.makedirs(os.path.dirname(DB_ADMIN_CREDS_FILE), exist_ok=True)
        with open(DB_ADMIN_CREDS_FILE, "w", encoding="utf-8") as f:
            json.dump(creds, f, indent=2)
        if os.name != "nt":
            os.chmod(DB_ADMIN_CREDS_FILE, 0o600)
    except Exception:
        pass


def _get_saved_admin_password(engine: str) -> str:
    canon = _canonical_engine(engine)
    if canon == "mysql":
        canon = "mariadb"
    entry = _load_db_admin_creds().get(canon) or {}
    return str(entry.get("password") or "")


def _detect_listening_bind(port: int) -> str:
    """Return actual listening bind IP for a local TCP port (e.g. 0.0.0.0, 127.0.0.1, ::)."""
    if port <= 0:
        return "local"
    try:
        import psutil

        found_binds: List[str] = []
        for conn in psutil.net_connections(kind="inet"):
            if conn.status == "LISTEN" and conn.laddr and conn.laddr.port == port:
                ip = str(conn.laddr.ip or "").strip()
                if ip:
                    found_binds.append(ip)
        if any(ip in ("0.0.0.0", "::", "*") for ip in found_binds):
            return "0.0.0.0"
        if found_binds:
            return found_binds[0]
    except Exception:
        pass
    return "127.0.0.1"


def _detect_host_primary_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.5)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def _find_mariadb_unix_socket() -> str:
    for cand in (
        "/tmp/mysql.sock",
        "/opt/homebrew/var/mysql/mysql.sock",
        "/usr/local/var/mysql/mysql.sock",
        "/var/run/mysqld/mysqld.sock",
        "/run/mysqld/mysqld.sock",
    ):
        if os.path.exists(cand):
            return cand
    return ""


def _clean_mariadb_stderr(err: str) -> str:
    lines = [
        ln for ln in (err or "").splitlines()
        if "warning: option --ssl-verify-server-cert is disabled" not in ln.lower()
        and "using a password on the command line interface can be insecure" not in ln.lower()
    ]
    return "\n".join(lines).strip()


async def _run_mariadb_sql(
    sql: str,
    host: str = "127.0.0.1",
    port: int = 3306,
    username: str = "root",
    password: str = "",
    database: str = "",
) -> Dict[str, Any]:
    d_maria = await DockerService.get_service_container_info("mariadb")
    d_mysql = await DockerService.get_service_container_info("mysql")
    container = d_maria["container_name"] if d_maria.get("is_active") else (d_mysql["container_name"] if d_mysql.get("is_active") else None)

    cli = _find_maria_bin(["mariadb", "mysql", "mariadb.exe", "mysql.exe"])
    is_local_host = host in ("127.0.0.1", "localhost", "::1", "")
    is_unix = os.name != "nt"
    is_linux = get_os_type() == "linux"
    unix_sock = _find_mariadb_unix_socket() if (is_unix and is_local_host) else ""

    # On macOS (Homebrew MariaDB) and Linux (Ubuntu/Debian), native MariaDB/MySQL commonly uses
    # unix_socket/auth_socket authentication which ONLY succeeds over the local Unix socket (without -h127.0.0.1).
    if cli and is_unix and is_local_host and not password:
        sock_cmd = [cli, f"-u{username}", "--batch", "--raw"]
        if unix_sock:
            sock_cmd.append(f"--socket={unix_sock}")
        if database:
            sock_cmd.append(database)
        sock_res = await _exec_subprocess_capture(
            sock_cmd,
            stdin_bytes=sql.encode("utf-8"),
            env=dict(os.environ),
            timeout=12.0,
            timeout_msg="MariaDB/MySQL Unix socket query timed out.",
        )
        if sock_res["success"]:
            return {"success": True, "stdout": sock_res["stdout"], "stderr": _clean_mariadb_stderr(sock_res["stderr"])}
        if is_linux and username == "root" and hasattr(os, "geteuid") and os.geteuid() != 0 and shutil.which("sudo"):
            sudo_res = await _exec_subprocess_capture(
                ["sudo", "-n"] + sock_cmd,
                stdin_bytes=sql.encode("utf-8"),
                env=dict(os.environ),
                timeout=12.0,
                timeout_msg="MariaDB/MySQL sudo Unix socket query timed out.",
            )
            if sudo_res["success"]:
                return {"success": True, "stdout": sudo_res["stdout"], "stderr": _clean_mariadb_stderr(sudo_res["stderr"])}

    if cli and check_port(host, port, timeout=1.0):
        cmd = [cli, f"-h{host}", f"-P{port}", f"-u{username}", "--batch", "--raw"]
        env = dict(os.environ)
        if password:
            env["MYSQL_PWD"] = password
        if database:
            cmd.append(database)
        res = await _exec_subprocess_capture(
            cmd,
            stdin_bytes=sql.encode("utf-8"),
            env=env,
            timeout=12.0,
            timeout_msg="MariaDB/MySQL query timed out.",
        )
        if res["success"]:
            return {"success": True, "stdout": res["stdout"], "stderr": _clean_mariadb_stderr(res["stderr"])}
        # If TCP auth failed on local Unix host (e.g. auth_socket ignores TCP password), try Unix socket
        if is_unix and is_local_host:
            sock_cmd = [cli, f"-u{username}", "--batch", "--raw"]
            if unix_sock:
                sock_cmd.append(f"--socket={unix_sock}")
            if database:
                sock_cmd.append(database)
            sock_env = dict(os.environ)
            if password:
                sock_env["MYSQL_PWD"] = password
            sock_res = await _exec_subprocess_capture(
                sock_cmd,
                stdin_bytes=sql.encode("utf-8"),
                env=sock_env,
                timeout=12.0,
                timeout_msg="MariaDB/MySQL Unix socket query timed out.",
            )
            if sock_res["success"]:
                return {"success": True, "stdout": sock_res["stdout"], "stderr": _clean_mariadb_stderr(sock_res["stderr"])}
        return {
            "success": res["success"],
            "stdout": res["stdout"],
            "stderr": _clean_mariadb_stderr(res["stderr"]) or res["stderr"],
        }

    if container:
        docker_cmd = ["docker", "exec", "-i"]
        pw = password if password else (_get_saved_admin_password("mariadb") or ("crosspanel" if username == "root" else ""))
        if pw:
            docker_cmd.extend(["-e", f"MYSQL_PWD={pw}"])
        docker_cmd.extend([container, "mariadb" if "mariadb" in container else "mysql", f"-u{username}", "--batch", "--raw"])
        if database:
            docker_cmd.append(database)
        res = await _exec_subprocess_capture(
            docker_cmd,
            stdin_bytes=sql.encode("utf-8"),
            timeout=12.0,
            timeout_msg="MariaDB Docker query timed out.",
        )
        return {
            "success": res["success"],
            "stdout": res["stdout"],
            "stderr": res["stderr"],
        }

    return {"success": False, "stdout": "", "stderr": f"MariaDB/MySQL server is not reachable on {host}:{port} and no local mariadb/mysql client binary was found."}


async def _run_postgres_sql(
    sql: str,
    host: str = "127.0.0.1",
    port: int = 5432,
    username: str = "postgres",
    password: str = "",
    database: str = "postgres",
    tuples_only: bool = False,
) -> Dict[str, Any]:
    d_pg = await DockerService.get_service_container_info("postgresql")
    container = d_pg["container_name"] if d_pg.get("is_active") else None

    if container:
        pw = password or _get_saved_admin_password("postgresql") or "crosspanel"
        cmd = ["docker", "exec", "-i", "-e", f"PGPASSWORD={pw}", container, "psql", "-w", "-U", username or "postgres", "-d", database or "postgres"]
        if tuples_only:
            cmd.append("-t")
        cmd.extend(["-A", "-F", "\t", "-c", sql])
        res = await PackageManagerService.run_exec(cmd, timeout=12.0)
        return res

    psql = _find_pg_bin(["psql", "psql.exe"])
    is_local_host = host in ("127.0.0.1", "localhost", "::1", "")
    is_linux = get_os_type() == "linux"

    # On Linux (Ubuntu/Debian), native PostgreSQL defaults to peer auth over Unix socket as OS user `postgres`
    if psql and is_linux and is_local_host and not password and username in ("postgres", ""):
        peer_args = [psql, "-w", "-d", database or "postgres"]
        if tuples_only:
            peer_args.append("-t")
        peer_args.extend(["-A", "-F", "\t", "-c", sql])
        for prefix in (["sudo", "-n", "-u", "postgres"], ["runuser", "-u", "postgres", "--"]):
            if shutil.which(prefix[0]):
                peer_res = await _exec_subprocess_capture(
                    prefix + peer_args,
                    stdin_bytes=None,
                    env=dict(os.environ),
                    timeout=12.0,
                    timeout_msg="PostgreSQL peer query timed out.",
                )
                if peer_res["success"]:
                    return {"success": True, "stdout": peer_res["stdout"], "stderr": peer_res["stderr"]}

    if psql and check_port(host, port, timeout=1.0):
        env = dict(os.environ)
        if password:
            env["PGPASSWORD"] = password
        cmd = [psql, "-w", "-h", host, "-p", str(port), "-U", username or "postgres", "-d", database or "postgres"]
        if tuples_only:
            cmd.append("-t")
        cmd.extend(["-A", "-F", "\t", "-c", sql])
        res = await _exec_subprocess_capture(
            cmd,
            stdin_bytes=None,
            env=env,
            timeout=12.0,
            timeout_msg="PostgreSQL query timed out.",
        )
        if not res["success"] and is_linux and is_local_host and username in ("postgres", ""):
            peer_args = [psql, "-w", "-d", database or "postgres"]
            if tuples_only:
                peer_args.append("-t")
            peer_args.extend(["-A", "-F", "\t", "-c", sql])
            for prefix in (["sudo", "-n", "-u", "postgres"], ["runuser", "-u", "postgres", "--"]):
                if shutil.which(prefix[0]):
                    peer_res = await _exec_subprocess_capture(
                        prefix + peer_args,
                        stdin_bytes=None,
                        env=dict(os.environ),
                        timeout=12.0,
                        timeout_msg="PostgreSQL peer query timed out.",
                    )
                    if peer_res["success"]:
                        return {"success": True, "stdout": peer_res["stdout"], "stderr": peer_res["stderr"]}
        return {
            "success": res["success"],
            "stdout": res["stdout"],
            "stderr": res["stderr"],
        }

    return {"success": False, "stdout": "", "stderr": f"PostgreSQL server is not reachable on {host}:{port}."}


def _parse_tab_table(stdout: str, skip_last_row_count: bool = False) -> Dict[str, Any]:
    lines = [ln for ln in stdout.splitlines() if ln.strip()]
    if skip_last_row_count and lines and re.match(r"^\(\d+ rows?\)$", lines[-1].strip()):
        lines = lines[:-1]
    if not lines:
        return {"columns": [], "rows": []}
    cols = lines[0].split("\t")
    rows = [ln.split("\t") for ln in lines[1:]]
    return {"columns": cols, "rows": rows}


# ── Engine Endpoints ───────────────────────────────────────────────────────────

@router.get("/engines")
async def list_database_engines():
    os_type = get_os_type()
    host_ip = _detect_host_primary_ip()
    engines_out: List[Dict[str, Any]] = []

    for spec in DB_ENGINE_SPECS:
        canon = spec["canonical_name"]
        native_info = await os_manager_factory.get_service_status(canon)
        native_installed = bool(native_info.get("installed", False))
        native_running = bool(native_info.get("is_active", False))
        native_version = native_info.get("version") or ""

        # On Ubuntu/Debian, users often install `mysql-server` (`mysql` service) alongside or instead of `mariadb`
        if canon == "mariadb" and not (native_installed and native_running):
            mysql_info = await os_manager_factory.get_service_status("mysql")
            if mysql_info.get("installed") or mysql_info.get("is_active"):
                native_installed = native_installed or bool(mysql_info.get("installed", False))
                native_running = native_running or bool(mysql_info.get("is_active", False))
                if not native_version and mysql_info.get("version"):
                    native_version = mysql_info.get("version") or ""

        docker_installed = False
        docker_running = False
        docker_available = False
        if spec["docker_supported"]:
            d_info = await DockerService.get_service_container_info(canon)
            docker_installed = bool(d_info.get("installed", False))
            docker_running = bool(d_info.get("is_active", False))
            docker_available = bool(d_info.get("docker_available", False))
            if canon == "mariadb" and not docker_running:
                d_mysql = await DockerService.get_service_container_info("mysql")
                docker_installed = docker_installed or bool(d_mysql.get("installed", False))
                docker_running = docker_running or bool(d_mysql.get("is_active", False))

        port = spec["default_port"]
        port_open = check_port("127.0.0.1", port, timeout=0.4) if port > 0 else False
        bind_addr = _detect_listening_bind(port) if port_open else "127.0.0.1"

        is_running = native_running or docker_running or port_open
        installed = native_installed or docker_installed or (port_open and canon != "sqlite")
        if canon == "sqlite":
            native_installed = True
            installed = True
            is_running = True
            bind_addr = "local"

        active_mode = "docker" if (docker_installed and not native_installed) else "native"
        if docker_running and not native_running:
            active_mode = "docker"

        engines_out.append({
            "name": spec["name"],
            "canonical_name": canon,
            "version": native_version or (spec["default_version"] if installed else ""),
            "available_versions": spec.get("available_versions") or [spec["default_version"]],
            "category": spec["category"],
            "description": spec["description"],
            "installed": installed,
            "native_installed": native_installed,
            "native_running": native_running,
            "native_version": native_version,
            "docker_installed": docker_installed,
            "docker_running": docker_running,
            "docker_available": docker_available,
            "status": "running" if is_running else "stopped",
            "port": port,
            "bind": bind_addr,
            "host": host_ip if bind_addr in ("0.0.0.0", "::", "*") else ("local" if canon == "sqlite" else bind_addr),
            "remote_accessible": bind_addr in ("0.0.0.0", "::", "*"),
            "has_saved_admin_password": bool(_get_saved_admin_password(canon)),
            "native_supported": True,
            "docker_supported": spec["docker_supported"],
            "active_mode": active_mode,
            "install_command": native_info.get("install_command") or "",
            "uninstall_command": native_info.get("uninstall_command") or "",
            "os_type": os_type,
        })

    return engines_out


@router.post("/engines/{engine_name}/install")
async def install_database_engine(engine_name: str, req: EngineInstallRequest, _admin: User = Depends(require_admin)):
    from app.services.task_queue import TaskQueueManager

    canon = _canonical_engine(engine_name)
    mode = req.mode.lower()
    if mode not in ("native", "docker"):
        raise HTTPException(status_code=400, detail="Mode must be 'native' or 'docker'")

    if mode == "docker" and canon == "sqlite":
        return {"success": False, "engine": engine_name, "mode": mode, "requires_terminal": False, "message": "SQLite runs embedded natively and has no server container."}

    task_id = TaskQueueManager.create_task(f"Install database {canon} ({mode})", category="install")
    TaskQueueManager.append_log(task_id, f"Installing {canon} in {mode} mode (version={req.version or 'latest'})...")

    try:
        if mode == "docker":
            res = await DockerService.install_service_container(canon, req.version or "latest", task_id=task_id)
        else:
            res = await os_manager_factory.install_service(canon, version=req.version, task_id=task_id)
    except Exception as exc:
        TaskQueueManager.append_log(task_id, f"[ERROR] {exc}")
        TaskQueueManager.complete_task(task_id, success=False, message=str(exc))
        raise

    TaskQueueManager.complete_task(task_id, success=bool(res.get("success", False)), message=res.get("message") or "")

    return {
        "success": bool(res.get("success", False)),
        "task_id": task_id,
        "engine": engine_name,
        "canonical_name": canon,
        "mode": mode,
        "requires_terminal": bool(res.get("requires_terminal", False)),
        "command": res.get("command") or "",
        "output": res.get("output") or "",
        "message": res.get("message") or "",
    }


@router.post("/engines/{engine_name}/uninstall")
async def uninstall_database_engine(engine_name: str, req: EngineUninstallRequest = EngineUninstallRequest(), _admin: User = Depends(require_admin)):
    canon = _canonical_engine(engine_name)
    mode = (req.mode or "native").lower()
    if mode == "docker":
        res = await DockerService.uninstall_service_container(canon)
    else:
        res = await os_manager_factory.uninstall_service(canon)

    return {
        "success": bool(res.get("success", False)),
        "engine": engine_name,
        "canonical_name": canon,
        "mode": mode,
        "requires_terminal": bool(res.get("requires_terminal", False)),
        "command": res.get("command") or "",
        "output": res.get("output") or "",
        "message": res.get("message") or "",
    }


@router.post("/engines/{engine_name}/{action}")
async def control_database_engine(engine_name: str, action: str, req: EngineActionRequest = EngineActionRequest(), _admin: User = Depends(require_admin)):
    if action not in ("start", "stop", "restart"):
        raise HTTPException(status_code=400, detail="Action must be start, stop, or restart")
    canon = _canonical_engine(engine_name)
    mode = req.mode
    if not mode:
        d_info = await DockerService.get_service_container_info(canon)
        mode = "docker" if d_info.get("installed") else "native"

    if mode == "docker":
        if action == "start":
            res = await DockerService.start_service_container(canon)
        elif action == "stop":
            res = await DockerService.stop_service_container(canon)
        else:
            res = await DockerService.restart_service_container(canon)
    else:
        if action == "start":
            res = await os_manager_factory.start_service(canon)
        elif action == "stop":
            res = await os_manager_factory.stop_service(canon)
        else:
            res = await os_manager_factory.restart_service(canon)

    return {
        "success": bool(res.get("success", False)),
        "engine": engine_name,
        "mode": mode,
        "requires_terminal": bool(res.get("requires_terminal", False)),
        "command": res.get("command") or "",
        "message": res.get("message") or "",
    }


# ── Database Admin Tools (phpMyAdmin, pgAdmin, Adminer, Mongo Express) ──────────

@router.get("/tools")
async def list_database_tools():
    return [await _detect_tool(tid) for tid in DB_TOOL_SPECS]


@router.post("/tools/{tool_id}/install")
async def install_database_tool(tool_id: str, req: ToolInstallRequest, _admin: User = Depends(require_admin)):
    if tool_id not in DB_TOOL_SPECS:
        raise HTTPException(status_code=404, detail=f"Unknown database admin tool: {tool_id}")
    spec = DB_TOOL_SPECS[tool_id]
    mode = req.mode.lower()
    port = req.port or spec["default_port"]
    tool_dir = os.path.join(DB_TOOLS_DIR, tool_id)

    if tool_id == "crossdata":
        from app.services.crossdata_service import CrossDataService
        if mode == "docker":
            return await CrossDataService.install_docker(port=port)
        return await CrossDataService.install_native(port=port)

    if mode == "docker":
        is_docker = await DockerService.is_docker_running()
        if not is_docker:
            return {"success": False, "requires_terminal": False, "message": "Docker daemon is not running or not installed. Start Docker or choose Native OS mode."}
        image = spec["docker_image"]
        if req.version and req.version not in ("latest", "Latest"):
            image = f"{image.split(':')[0]}:{req.version}"
        pull_res = await DockerService.run_cmd(["docker", "pull", image], timeout=240.0)
        if not pull_res["success"]:
            return {"success": False, "requires_terminal": False, "message": f"Docker pull failed: {pull_res['stderr'] or pull_res['stdout']}"}
        cname = spec["docker_container"]
        await DockerService.run_cmd(["docker", "rm", "-f", cname], timeout=15.0)
        run_args = ["docker", "run", "-d", "--name", cname, "--restart", "always", "-p", f"{port}:{spec['docker_internal_port']}"] + spec.get("docker_env", []) + [image]
        run_res = await DockerService.run_cmd(run_args, timeout=60.0)
        return {
            "success": run_res["success"],
            "requires_terminal": False,
            "url": f"http://localhost:{port}",
            "message": f"{spec['name']} Docker container started on http://localhost:{port}" if run_res["success"] else (run_res["stderr"] or "Failed to start container"),
        }

    os.makedirs(tool_dir, exist_ok=True)
    if tool_id == "adminer":
        php_bin = _find_php_bin()
        if not php_bin:
            return {"success": False, "requires_terminal": False, "message": "PHP is required for native Adminer. Install PHP-FPM first (in Service Management) or use Docker mode."}
        dest = os.path.join(tool_dir, "index.php")
        try:
            urllib.request.urlretrieve("https://www.adminer.org/latest.php", dest)
        except Exception as e:
            return {"success": False, "requires_terminal": False, "message": f"Failed to download Adminer: {e}"}
        with open(os.path.join(tool_dir, "meta.json"), "w", encoding="utf-8") as f:
            json.dump({"port": port, "mode": "native"}, f)
        return await _start_native_tool("adminer", port)

    if tool_id == "phpmyadmin":
        php_bin = _find_php_bin()
        if not php_bin:
            return {"success": False, "requires_terminal": False, "message": "PHP is required for native phpMyAdmin. Install PHP-FPM first (in Service Management) or use Docker mode."}
        if not os.path.isfile(os.path.join(tool_dir, "index.php")):
            zip_path = os.path.join(tool_dir, "pma.zip")
            try:
                urllib.request.urlretrieve("https://www.phpmyadmin.net/downloads/phpMyAdmin-latest-all-languages.zip", zip_path)
                with zipfile.ZipFile(zip_path, "r") as zf:
                    zf.extractall(tool_dir)
                for entry in os.listdir(tool_dir):
                    sub = os.path.join(tool_dir, entry)
                    if os.path.isdir(sub) and entry.lower().startswith("phpmyadmin"):
                        for item in os.listdir(sub):
                            target = os.path.join(tool_dir, item)
                            if os.path.exists(target):
                                shutil.rmtree(target, ignore_errors=True)
                            shutil.move(os.path.join(sub, item), target)
                        shutil.rmtree(sub, ignore_errors=True)
                        break
                os.remove(zip_path)
                cfg_path = os.path.join(tool_dir, "config.inc.php")
                if not os.path.isfile(cfg_path):
                    with open(cfg_path, "w", encoding="utf-8") as f:
                        f.write(
                            "<?php\n"
                            "$cfg['blowfish_secret'] = 'CrossPanelSecretKey_32_Bytes_Long_Key!';\n"
                            "$i = 1;\n"
                            "$cfg['Servers'][$i]['auth_type'] = 'cookie';\n"
                            "$cfg['Servers'][$i]['host'] = '127.0.0.1';\n"
                            "$cfg['Servers'][$i]['AllowNoPassword'] = true;\n"
                            "$cfg['AllowArbitraryServer'] = true;\n"
                        )
            except Exception as e:
                return {"success": False, "requires_terminal": False, "message": f"Failed to install native phpMyAdmin: {e}"}
        with open(os.path.join(tool_dir, "meta.json"), "w", encoding="utf-8") as f:
            json.dump({"port": port, "mode": "native"}, f)
        return await _start_native_tool("phpmyadmin", port)

    if tool_id == "pgadmin":
        venv_dir = os.path.join(tool_dir, ".venv")
        if not os.path.isdir(venv_dir):
            res = await PackageManagerService.run_exec([sys.executable, "-m", "venv", venv_dir], timeout=120.0)
            if not res["success"]:
                return {"success": False, "requires_terminal": False, "message": res["stderr"] or "Failed to create venv for pgAdmin"}
        pip_bin = os.path.join(venv_dir, "Scripts" if os.name == "nt" else "bin", "pip")
        pip_res = await PackageManagerService.run_exec([pip_bin, "install", "--quiet", "pgadmin4"], timeout=300.0)
        if not pip_res["success"]:
            return {"success": False, "requires_terminal": False, "message": pip_res["stderr"] or "Failed to install pgadmin4 via pip"}
        with open(os.path.join(tool_dir, "meta.json"), "w", encoding="utf-8") as f:
            json.dump({"port": port, "mode": "native"}, f)
        return {"success": True, "requires_terminal": False, "url": f"http://localhost:{port}", "message": "pgAdmin 4 installed natively."}

    if tool_id == "mongo-express":
        npm_bin = PackageManagerService.find_binary(["npm", "npm.cmd"])
        if not npm_bin:
            return {"success": False, "requires_terminal": False, "message": "Node.js / npm is required for native Mongo Express, or use Docker mode."}
        npm_res = await PackageManagerService.run_exec([npm_bin, "install", "--no-audit", "--no-fund", "mongo-express"], cwd=tool_dir, timeout=240.0)
        if not npm_res["success"]:
            return {"success": False, "requires_terminal": False, "message": npm_res["stderr"] or "Failed to install mongo-express"}
        with open(os.path.join(tool_dir, "meta.json"), "w", encoding="utf-8") as f:
            json.dump({"port": port, "mode": "native"}, f)
        return await _start_native_tool("mongo-express", port)

    return {"success": False, "message": "Unsupported tool"}


class CrossDataSsoConfigRequest(BaseModel):
    external_url: Optional[str] = None
    sso_secret: Optional[str] = None
    allowed_hosts: Optional[str] = None
    app_name: Optional[str] = None
    return_url: Optional[str] = None
    port: Optional[int] = None
    regenerate_secret: bool = False


@router.get("/tools/crossdata/sso-config")
async def get_crossdata_sso_config(_admin: User = Depends(require_admin)):
    """Return CrossData SSO configuration (external URL, masked/copyable SSO_SECRET, allowed hosts, port)."""
    from app.services.crossdata_service import CrossDataService
    return CrossDataService.get_public_sso_config()


@router.put("/tools/crossdata/sso-config")
async def update_crossdata_sso_config(
    req: CrossDataSsoConfigRequest,
    _admin: User = Depends(require_admin),
):
    """Update CrossData SSO settings (local or remote URL + shared SSO_SECRET) and restart local instance if running."""
    from app.services.crossdata_service import CrossDataService
    try:
        cfg = CrossDataService.save_sso_config(
            external_url=req.external_url,
            sso_secret=req.sso_secret,
            allowed_hosts=req.allowed_hosts,
            app_name=req.app_name,
            return_url=req.return_url,
            port=req.port,
            regenerate_secret=req.regenerate_secret,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    restarted = False
    info = await _detect_tool("crossdata")
    if not cfg.get("external_url"):
        if info.get("native_running"):
            await CrossDataService.start_native(int(cfg.get("port") or 4000), cfg=cfg)
            restarted = True
        elif info.get("docker_running"):
            await CrossDataService.start_docker(int(cfg.get("port") or 4000), cfg=cfg)
            restarted = True

    return {
        "success": True,
        "restarted": restarted,
        "config": CrossDataService.get_public_sso_config(),
        "message": "CrossData SSO configuration saved" + (" and local CrossData restarted." if restarted else "."),
    }


@router.post("/tools/{tool_id}/uninstall")
async def uninstall_database_tool(tool_id: str, req: ToolModeRequest = ToolModeRequest(), _admin: User = Depends(require_admin)):
    if tool_id not in DB_TOOL_SPECS:
        raise HTTPException(status_code=404, detail=f"Unknown database admin tool: {tool_id}")
    spec = DB_TOOL_SPECS[tool_id]
    mode = (req.mode or "native").lower()
    if mode == "docker":
        is_docker = await DockerService.is_docker_running()
        if not is_docker:
            return {"success": False, "requires_terminal": False, "message": "Docker daemon is not running."}
        rm_res = await DockerService.run_cmd(["docker", "rm", "-f", spec["docker_container"]], timeout=30.0)
        ok = rm_res["success"] or "No such container" in rm_res.get("stderr", "")
        return {"success": ok, "requires_terminal": False, "message": f"{spec['name']} Docker container uninstalled."}

    tool_dir = os.path.join(DB_TOOLS_DIR, tool_id)
    _kill_tool_pid(tool_dir)
    if os.path.isdir(tool_dir):
        shutil.rmtree(tool_dir, ignore_errors=True)
    return {"success": True, "requires_terminal": False, "message": f"{spec['name']} native installation removed."}


@router.post("/tools/{tool_id}/{action}")
async def control_database_tool(tool_id: str, action: str, req: ToolModeRequest = ToolModeRequest(), _admin: User = Depends(require_admin)):
    if tool_id not in DB_TOOL_SPECS or action not in ("start", "stop", "restart"):
        raise HTTPException(status_code=400, detail="Invalid tool or action")
    spec = DB_TOOL_SPECS[tool_id]
    info = await _detect_tool(tool_id)
    mode = req.mode or info["active_mode"]
    port = req.port or info["port"]

    if mode == "docker":
        cname = spec["docker_container"]
        if action == "start":
            res = await DockerService.start_container(cname)
        elif action == "stop":
            res = await DockerService.stop_container(cname)
        else:
            res = await DockerService.restart_container(cname)
        return {"success": res.get("success", False), "url": f"http://localhost:{port}", "message": res.get("message") or f"{spec['name']} {action}ed."}

    tool_dir = os.path.join(DB_TOOLS_DIR, tool_id)
    if action == "stop":
        _kill_tool_pid(tool_dir, port=port)
        return {"success": True, "message": f"{spec['name']} stopped."}
    return await _start_native_tool(tool_id, port)


# ── Real Databases, Passwords, Connection Strings, Users, Login & SQL ──────────

def _scan_sqlite_files(include_system: bool = False) -> List[Dict[str, Any]]:
    """Discover SQLite database files across sqlite_dbs/, projects/, and (optionally) panel data."""
    found: List[Dict[str, Any]] = []
    seen_paths = set()
    skip_dirs = {"node_modules", ".venv", "venv", ".git", "__pycache__", ".output", ".next", ".nuxt", "dist"}

    def _inspect_sqlite(fpath: str, display_name: Optional[str] = None) -> None:
        real = os.path.abspath(fpath)
        if real in seen_paths or not os.path.isfile(real):
            return
        seen_paths.add(real)
        try:
            size_mb = round(os.path.getsize(real) / (1024.0 * 1024.0), 3)
            conn = sqlite3.connect(f"file:{real}?mode=ro", uri=True)
            tables = conn.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
            conn.close()
        except Exception:
            return
        base = display_name or os.path.splitext(os.path.basename(real))[0]
        found.append({
            "name": base,
            "engine": "SQLite",
            "user": "local",
            "password": "",
            "host": "127.0.0.1",
            "port": 0,
            "size_mb": size_mb,
            "tables_count": tables,
            "file_path": real,
            "connection_string": f"sqlite:///{real}",
        })

    sqlite_dir = os.path.join(settings.PROJECTS_DIR, "sqlite_dbs")
    if os.path.isdir(sqlite_dir):
        for fname in sorted(os.listdir(sqlite_dir)):
            if fname.endswith((".db", ".sqlite", ".sqlite3")):
                _inspect_sqlite(os.path.join(sqlite_dir, fname))

    if os.path.isdir(settings.PROJECTS_DIR):
        for root, dirs, files in os.walk(settings.PROJECTS_DIR):
            dirs[:] = [d for d in dirs if d not in skip_dirs]
            rel_depth = os.path.relpath(root, settings.PROJECTS_DIR).count(os.sep)
            if rel_depth > 3:
                dirs[:] = []
                continue
            for fname in sorted(files):
                if fname.endswith((".db", ".sqlite", ".sqlite3")):
                    rel = os.path.relpath(os.path.join(root, fname), settings.PROJECTS_DIR)
                    proj_prefix = rel.split(os.sep)[0] if os.sep in rel else ""
                    stem = os.path.splitext(fname)[0]
                    label = f"{proj_prefix}/{stem}" if proj_prefix and proj_prefix != "sqlite_dbs" else stem
                    _inspect_sqlite(os.path.join(root, fname), display_name=label)

    if include_system:
        for candidate in (
            os.path.join(settings.DATA_DIR, "crosspanel.db"),
            os.path.join(os.path.dirname(settings.DATA_DIR), "crosspanel.db"),
        ):
            if os.path.isfile(candidate):
                _inspect_sqlite(candidate, display_name="crosspanel (system)")

    return found


def _coerce_bson_number(val: Any) -> float:
    """Safely convert numeric or BSON Long ({high, low, unsigned} / {$numberLong}) values to float."""
    if val is None:
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, dict):
        if "$numberLong" in val:
            try:
                return float(val["$numberLong"])
            except Exception:
                return 0.0
        if "low" in val:
            try:
                low = int(val.get("low") or 0)
                high = int(val.get("high") or 0)
                if low < 0:
                    low += 1 << 32
                return float((high << 32) + low)
            except Exception:
                return 0.0
        return 0.0
    try:
        return float(val)
    except Exception:
        return 0.0


async def _scan_mongodb_databases(
    host: str = "127.0.0.1",
    port: int = 27017,
    include_system: bool = False,
) -> Dict[str, Any]:
    """Scan live MongoDB databases via local mongosh/mongo or active Docker container."""
    d_mo = await DockerService.get_service_container_info("mongodb")
    mongosh = PackageManagerService.find_binary(["mongosh", "mongo", "mongosh.exe", "mongo.exe"])
    js = (
        "const list = (db.adminCommand({listDatabases: 1}).databases || []).map(d => {"
        "  let cols = 0;"
        "  try { cols = db.getSiblingDB(d.name).getCollectionNames().filter(n => !n.startsWith('system.')).length; } catch (e) {}"
        "  return { name: d.name, sizeOnDisk: Number(d.sizeOnDisk || 0), collections: cols };"
        "});"
        "print(JSON.stringify(list));"
    )
    saved_pw = _get_saved_admin_password("mongodb")
    saved_entry = _load_db_admin_creds().get("mongodb") or {}
    saved_user = str(saved_entry.get("username") or "admin").strip() or "admin"

    async def _run_scan(with_auth: bool) -> Dict[str, Any]:
        if with_auth and saved_pw:
            u_enc = urllib.parse.quote(saved_user, safe="")
            p_enc = urllib.parse.quote(saved_pw, safe="")
            uri = f"mongodb://{u_enc}:{p_enc}@{host}:{port}/admin?authSource=admin"
            docker_uri = f"mongodb://{u_enc}:{p_enc}@127.0.0.1:27017/admin?authSource=admin"
        else:
            uri = f"mongodb://{host}:{port}"
            docker_uri = "mongodb://127.0.0.1:27017"
        if d_mo.get("is_active"):
            return await DockerService.run_cmd(
                ["docker", "exec", d_mo["container_name"], "mongosh", docker_uri, "--quiet", "--eval", js],
                timeout=10.0,
            )
        if mongosh and check_port(host, port, timeout=0.6):
            return await _exec_subprocess_capture(
                [mongosh, uri, "--quiet", "--eval", js],
                timeout=10.0,
            )
        return {"success": False, "stdout": "", "stderr": ""}

    if not d_mo.get("is_active") and not (mongosh and check_port(host, port, timeout=0.6)):
        return {"reachable": False, "databases": [], "error": ""}

    res = await _run_scan(with_auth=False)
    if not res.get("success") and saved_pw:
        res = await _run_scan(with_auth=True)

    if not res.get("success"):
        return {"reachable": False, "databases": [], "error": res.get("stderr") or ""}

    dbs: List[Dict[str, Any]] = []
    parsed_ok = False
    try:
        raw = res.get("stdout") or ""
        start = raw.find("[")
        end = raw.rfind("]")
        parsed = json.loads(raw[start : end + 1]) if start != -1 and end != -1 else []
        if isinstance(parsed, list):
            parsed_ok = True
            system_dbs = {"admin", "config", "local"}
            for entry in parsed:
                if not isinstance(entry, dict):
                    continue
                dname = str(entry.get("name") or "").strip()
                if not dname:
                    continue
                if not include_system and dname in system_dbs:
                    continue
                size_bytes = _coerce_bson_number(entry.get("sizeOnDisk"))
                size_mb = round(size_bytes / (1024.0 * 1024.0), 3)
                cols_count = int(_coerce_bson_number(entry.get("collections")))
                dbs.append({
                    "name": dname,
                    "engine": "MongoDB",
                    "user": saved_user if saved_pw else "admin",
                    "password": saved_pw,
                    "host": host,
                    "port": port,
                    "size_mb": size_mb,
                    "tables_count": cols_count,
                    "connection_string": build_connection_string("MongoDB", dname, "", "", host, port),
                })
    except Exception as exc:
        return {"reachable": False, "databases": [], "error": str(exc)}
    return {"reachable": parsed_ok, "databases": dbs, "error": ""}


async def _scan_redis_databases(host: str = "127.0.0.1", port: int = 6379) -> Dict[str, Any]:
    """Scan live Redis logical databases (db0..db15) via redis-cli or active Docker container."""
    d_re = await DockerService.get_service_container_info("redis")
    redis_cli = PackageManagerService.find_binary(["redis-cli", "redis-cli.exe"])
    saved_pw = _get_saved_admin_password("redis")

    async def _run_redis_info(pw: str) -> Dict[str, Any]:
        if d_re.get("is_active"):
            cmd = ["docker", "exec", d_re["container_name"], "redis-cli"]
            if pw:
                cmd.extend(["-a", pw, "--no-auth-warning"])
            cmd.extend(["INFO", "keyspace"])
            return await DockerService.run_cmd(cmd, timeout=8.0)
        if redis_cli and check_port(host, port, timeout=0.6):
            cmd = [redis_cli, "-h", host, "-p", str(port)]
            if pw:
                cmd.extend(["-a", pw, "--no-auth-warning"])
            cmd.extend(["INFO", "keyspace"])
            return await _exec_subprocess_capture(cmd, timeout=8.0)
        return {"success": False, "stdout": "", "stderr": ""}

    if not d_re.get("is_active") and not (redis_cli and check_port(host, port, timeout=0.6)):
        return {"reachable": False, "databases": [], "error": ""}

    res = await _run_redis_info(saved_pw)
    if (not res.get("success") or "NOAUTH" in (res.get("stdout") or "") + (res.get("stderr") or "")) and saved_pw:
        res = await _run_redis_info("")

    combined = (res.get("stdout") or "") + "\n" + (res.get("stderr") or "")
    if not res.get("success") or "NOAUTH" in combined:
        return {"reachable": False, "databases": [], "error": combined.strip()}

    dbs: List[Dict[str, Any]] = []
    for ln in (res.get("stdout") or "").splitlines():
        m = re.match(r"^(db\d+):keys=(\d+)", ln.strip())
        if m:
            dname, keys = m.group(1), int(m.group(2))
            dbs.append({
                "name": dname,
                "engine": "Redis",
                "user": "default",
                "password": saved_pw,
                "host": host,
                "port": port,
                "size_mb": 0.0,
                "tables_count": keys,
                "connection_string": build_connection_string("Redis", dname, "default", saved_pw, host, port),
            })
    if not dbs:
        dbs.append({
            "name": "db0",
            "engine": "Redis",
            "user": "default",
            "password": saved_pw,
            "host": host,
            "port": port,
            "size_mb": 0.0,
            "tables_count": 0,
            "connection_string": build_connection_string("Redis", "db0", "default", saved_pw, host, port),
        })
    return {"reachable": True, "databases": dbs, "error": ""}


@router.get("/live-inventory")
async def get_live_inventory(
    include_system: bool = Query(False),
    _admin: User = Depends(require_admin),
    db: Optional[AsyncSession] = Depends(get_db),
):
    inventory: List[Dict[str, Any]] = []
    users_list: List[Dict[str, Any]] = []
    reachable_engines: List[str] = []
    auth_warnings: List[Dict[str, Any]] = []

    reachable_engines.append("SQLite")
    inventory.extend(_scan_sqlite_files(include_system=include_system))

    # MariaDB / MySQL real databases, sizes, table counts, and users (uses Unix socket + saved passwords)
    maria_where = "" if include_system else "WHERE s.SCHEMA_NAME NOT IN ('information_schema','performance_schema','mysql','sys') "
    m_res = await _run_mariadb_admin_sql(
        "SELECT s.SCHEMA_NAME, COUNT(t.TABLE_NAME), ROUND(COALESCE(SUM(t.DATA_LENGTH + t.INDEX_LENGTH), 0) / 1048576, 3) "
        f"FROM information_schema.SCHEMATA s LEFT JOIN information_schema.TABLES t ON t.TABLE_SCHEMA = s.SCHEMA_NAME "
        f"{maria_where}GROUP BY s.SCHEMA_NAME;",
        db=db,
    )
    maria_saved_pw = _get_saved_admin_password("mariadb")
    if m_res["success"]:
        reachable_engines.append("MariaDB")
        if m_res["stdout"]:
            for ln in m_res["stdout"].splitlines()[1:]:
                parts = ln.split("\t")
                dclean = parts[0].strip() if parts else ""
                if dclean:
                    tbls = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
                    mb = float(parts[2]) if len(parts) > 2 else 0.0
                    inventory.append({
                        "name": dclean,
                        "engine": "MariaDB",
                        "user": "root",
                        "password": maria_saved_pw,
                        "host": "127.0.0.1",
                        "port": 3306,
                        "size_mb": mb,
                        "tables_count": tbls,
                        "connection_string": build_connection_string("MariaDB", dclean, "root", maria_saved_pw, "127.0.0.1", 3306),
                    })
        u_res = await _run_mariadb_admin_sql("SELECT User, Host FROM mysql.user;", db=db)
        if u_res["success"] and u_res["stdout"]:
            for ln in u_res["stdout"].splitlines()[1:]:
                parts = ln.split("\t")
                if parts[0]:
                    users_list.append({"username": parts[0], "host": parts[1] if len(parts) > 1 else "localhost", "engine": "MariaDB"})
    elif check_port("127.0.0.1", 3306, timeout=0.5):
        auth_warnings.append({
            "engine": "MariaDB",
            "port": 3306,
            "message": m_res["stderr"] or "MariaDB/MySQL is listening on 127.0.0.1:3306; set or authenticate the root password to browse databases.",
        })

    # PostgreSQL real databases, sizes, and users (uses peer auth + saved passwords)
    pg_res = await _run_postgres_admin_sql(
        "SELECT d.datname, pg_catalog.pg_get_userbyid(d.datdba), ROUND(pg_database_size(d.datname)/1048576.0, 3) "
        "FROM pg_database d WHERE d.datistemplate = false;",
        db=db,
        tuples_only=True,
    )
    pg_saved_pw = _get_saved_admin_password("postgresql")
    if pg_res["success"]:
        reachable_engines.append("PostgreSQL")
        if pg_res["stdout"]:
            for ln in pg_res["stdout"].splitlines():
                clean = ln.strip()
                if not clean or clean.startswith("("):
                    continue
                parts = clean.split("\t")
                dname = parts[0].strip()
                owner = parts[1].strip() if len(parts) > 1 else "postgres"
                mb = float(parts[2]) if len(parts) > 2 else 0.0
                inventory.append({
                    "name": dname,
                    "engine": "PostgreSQL",
                    "user": owner,
                    "password": pg_saved_pw if owner == "postgres" else "",
                    "host": "127.0.0.1",
                    "port": 5432,
                    "size_mb": mb,
                    "tables_count": 0,
                    "connection_string": build_connection_string("PostgreSQL", dname, owner, pg_saved_pw if owner == "postgres" else "", "127.0.0.1", 5432),
                })
        pgu = await _run_postgres_admin_sql("SELECT usename FROM pg_user;", db=db, tuples_only=True)
        if pgu["success"] and pgu["stdout"]:
            for ln in pgu["stdout"].splitlines():
                uclean = ln.strip()
                if uclean and not uclean.startswith("("):
                    users_list.append({"username": uclean, "host": "127.0.0.1", "engine": "PostgreSQL"})
    elif check_port("127.0.0.1", 5432, timeout=0.5):
        auth_warnings.append({
            "engine": "PostgreSQL",
            "port": 5432,
            "message": pg_res["stderr"] or "PostgreSQL is listening on 127.0.0.1:5432; set or authenticate the postgres password to browse databases.",
        })

    # MongoDB real databases
    mo_scan = await _scan_mongodb_databases(include_system=include_system)
    if mo_scan["reachable"]:
        reachable_engines.append("MongoDB")
        inventory.extend(mo_scan["databases"])
    elif check_port("127.0.0.1", 27017, timeout=0.5):
        auth_warnings.append({
            "engine": "MongoDB",
            "port": 27017,
            "message": mo_scan["error"] or "MongoDB is listening on 127.0.0.1:27017.",
        })

    # Redis logical databases
    re_scan = await _scan_redis_databases()
    if re_scan["reachable"]:
        reachable_engines.append("Redis")
        inventory.extend(re_scan["databases"])
    elif check_port("127.0.0.1", 6379, timeout=0.5):
        auth_warnings.append({
            "engine": "Redis",
            "port": 6379,
            "message": re_scan["error"] or "Redis is listening on 127.0.0.1:6379 (authentication may be required).",
        })

    return {
        "databases": inventory,
        "users": users_list,
        "reachable_engines": reachable_engines,
        "auth_warnings": auth_warnings,
    }


@router.post("/scan")
async def scan_full_host_databases(
    include_system: bool = Query(True),
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Full host scan: detect every DB engine, bind host/port, database, user, and auth status."""
    engines = await list_database_engines()
    live = await get_live_inventory(include_system=include_system, _admin=_admin, db=db)
    return {
        "success": True,
        "host_ip": _detect_host_primary_ip(),
        "engines": engines,
        "databases": live["databases"],
        "users": live["users"],
        "reachable_engines": live["reachable_engines"],
        "auth_warnings": live["auth_warnings"],
    }


@router.get("/list")
async def list_databases(
    include_system: bool = Query(False),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(ManagedDatabase).order_by(ManagedDatabase.created_at.desc()))
    dbs = result.scalars().all()
    live = await get_live_inventory(include_system=include_system, _admin=current_user, db=db)
    live_by_key = {(ld["name"], ld["engine"]): ld for ld in live["databases"]}
    reachable = set(live.get("reachable_engines", []))

    items = []
    seen = set()
    for d in dbs:
        eng_canon = "MariaDB" if "maria" in d.engine.lower() or "mysql" in d.engine.lower() else (
            "PostgreSQL" if "postgres" in d.engine.lower() else (
                "SQLite" if "sqlite" in d.engine.lower() else (
                    "MongoDB" if "mongo" in d.engine.lower() else (
                        "Redis" if "redis" in d.engine.lower() else d.engine
                    )
                )
            )
        )
        live_match = live_by_key.get((d.name, eng_canon))
        if eng_canon in reachable and not live_match:
            continue
        pw = d.db_password or ""
        conn_str = d.connection_string or build_connection_string(d.engine, d.name, d.user, pw, d.host, d.port)
        size_mb = live_match["size_mb"] if live_match else (d.size_mb or 0)
        tables_count = live_match["tables_count"] if live_match else (d.tables_count or 0)
        seen.add((d.name, eng_canon))
        items.append({
            "id": d.id,
            "name": d.name,
            "engine": d.engine,
            "user": d.user,
            "password": pw,
            "host": d.host,
            "port": d.port,
            "size_mb": size_mb,
            "tables_count": tables_count,
            "run_mode": d.run_mode,
            "connection_string": conn_str,
            "created_at": d.created_at.isoformat() if d.created_at else None,
        })

    for idx, ld in enumerate(live["databases"]):
        if (ld["name"], ld["engine"]) not in seen:
            items.append({"id": 10000 + idx, **ld, "run_mode": "native"})

    if (current_user.role or "").lower() == "subaccount":
        sub_q = await db.execute(select(SubAccount).where(SubAccount.email == current_user.email.lower()))
        sub = sub_q.scalar_one_or_none()
        allowed = set(json.loads(sub.resources or "[]")) if sub else set()
        managed = {d.name for d in dbs}
        items = [it for it in items if it.get("name") in allowed and it.get("name") in managed]
        for it in items:
            if is_admin_db_user(it.get("user")):
                it.update(password="", connection_string="")

    return items


async def _run_mariadb_admin_sql(
    sql: str,
    db: Optional[AsyncSession] = None,
    host: str = "127.0.0.1",
    port: int = 3306,
    admin_user: str = "root",
    admin_password: str = "",
) -> Dict[str, Any]:
    """Run administrative MariaDB/MySQL SQL trying explicit, saved, Homebrew/Linux Unix-socket OS user, and default creds."""
    user = admin_user or "root"
    attempts: List[tuple] = []

    def _add(u: str, p: str) -> None:
        pair = (u, p)
        if u and pair not in attempts:
            attempts.append(pair)

    if admin_password:
        _add(user, admin_password)

    saved_entry = _load_db_admin_creds().get("mariadb") or {}
    saved_user = str(saved_entry.get("username") or "").strip() or user
    saved_pw = str(saved_entry.get("password") or "")
    if saved_pw:
        _add(saved_user, saved_pw)
        if saved_user != user:
            _add(user, saved_pw)

    # Local passwordless / Unix socket auth (Linux root@localhost & macOS Homebrew <os_user>@localhost)
    _add(user, "")
    if host in ("127.0.0.1", "localhost", "::1", ""):
        try:
            os_user = (getpass.getuser() or os.environ.get("USER") or "").strip()
        except Exception:
            os_user = (os.environ.get("USER") or "").strip()
        if os_user and os_user != user:
            _add(os_user, "")

    if db is not None:
        try:
            q = await db.execute(select(ManagedDatabase).where(ManagedDatabase.user == user))
            for row in q.scalars().all():
                if row.db_password:
                    _add(user, row.db_password)
        except Exception:
            pass

    _add(user, "crosspanel")

    last_res: Dict[str, Any] = {"success": False, "stdout": "", "stderr": ""}
    for cand_user, cand_pw in attempts:
        res = await _run_mariadb_sql(sql, host=host, port=port, username=cand_user, password=cand_pw)
        if res["success"]:
            return res
        last_res = res
        err_low = (res.get("stderr") or "").lower()
        if "access denied" not in err_low and "using password" not in err_low and "socket" not in err_low:
            break

    clean_err = _clean_mariadb_stderr(last_res.get("stderr") or "")
    if "access denied" in clean_err.lower():
        clean_err = (
            f"{clean_err} — Tip: If MariaDB root has a custom password, sign in once as 'root' via Login / SQL Console "
            f"(or set it in Engines → MariaDB) so CrossPanel saves your admin credentials."
        )
    return {"success": False, "stdout": last_res.get("stdout", ""), "stderr": clean_err or last_res.get("stderr", "")}


async def _run_postgres_admin_sql(
    sql: str,
    db: Optional[AsyncSession] = None,
    host: str = "127.0.0.1",
    port: int = 5432,
    admin_user: str = "postgres",
    admin_password: str = "",
    tuples_only: bool = False,
) -> Dict[str, Any]:
    """Run administrative PostgreSQL SQL automatically trying explicit, saved, peer/empty, and default passwords."""
    user = admin_user or "postgres"
    candidates: List[str] = []
    if admin_password:
        candidates.append(admin_password)
    saved_pw = _get_saved_admin_password("postgresql")
    if saved_pw and saved_pw not in candidates:
        candidates.append(saved_pw)
    if "" not in candidates:
        candidates.append("")
    if db is not None:
        try:
            q = await db.execute(select(ManagedDatabase).where(ManagedDatabase.user == user))
            for row in q.scalars().all():
                if row.db_password and row.db_password not in candidates:
                    candidates.append(row.db_password)
        except Exception:
            pass
    if "crosspanel" not in candidates:
        candidates.append("crosspanel")

    last_res: Dict[str, Any] = {"success": False, "stdout": "", "stderr": ""}
    for pw in candidates:
        res = await _run_postgres_sql(sql, host=host, port=port, username=user, password=pw, tuples_only=tuples_only)
        if res["success"]:
            return res
        last_res = res
        err_low = (res.get("stderr") or "").lower()
        if "password" not in err_low and "authentication" not in err_low:
            break
    return last_res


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


async def _check_sub_database_quota(db: AsyncSession, user: User, db_name: str) -> Optional[SubAccount]:
    if not _is_sub_account_user(user):
        return None
    sub = await _get_sub_account_profile(db, user)
    allowed = set(_parse_sub_resources(sub))
    existing = (await db.execute(select(ManagedDatabase).where(ManagedDatabase.name == db_name))).scalar_one_or_none()
    if existing:
        if existing.name not in allowed:
            raise HTTPException(
                status_code=403,
                detail=f"Database '{db_name}' is already owned by another account. Choose a different name.",
            )
        return sub
    all_dbs = (await db.execute(select(ManagedDatabase))).scalars().all()
    used = sum(1 for d in all_dbs if d.name in allowed)
    limit = max(0, int(sub.databases if sub.databases is not None else 2))
    if used >= limit:
        raise HTTPException(
            status_code=403,
            detail=f"Database quota limit reached ({used} / {limit}). Contact your administrator to increase your database quota.",
        )
    return sub


async def _register_sub_database(db: AsyncSession, sub: Optional[SubAccount], db_name: str) -> None:
    if sub is None or not db_name:
        return
    resources = _parse_sub_resources(sub)
    if db_name not in resources:
        resources.append(db_name)
        sub.resources = json.dumps(resources)
        await db.commit()


async def _unregister_sub_database(db: AsyncSession, user: User, db_name: str) -> None:
    if not _is_sub_account_user(user):
        return
    sub = (
        await db.execute(select(SubAccount).where(SubAccount.email == user.email.lower()))
    ).scalar_one_or_none()
    if not sub:
        return
    resources = _parse_sub_resources(sub)
    next_res = [r for r in resources if r != db_name]
    if len(next_res) != len(resources):
        sub.resources = json.dumps(next_res)
        await db.commit()


async def _ensure_sub_database_access(db: AsyncSession, user: User, db_name: str) -> None:
    if not _is_sub_account_user(user):
        return
    sub = await _get_sub_account_profile(db, user)
    allowed = set(_parse_sub_resources(sub))
    if db_name not in allowed:
        raise HTTPException(status_code=403, detail=f"You do not have access to database '{db_name}'.")
    # A website or project can share the name of a database the panel doesn't manage.
    if not (await db.execute(select(ManagedDatabase.id).where(ManagedDatabase.name == db_name))).first():
        raise HTTPException(status_code=404, detail="Database not found")


@router.post("/create")
async def create_database(
    req: CreateDatabaseRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    role_low = (current_user.role or "").lower()
    if role_low not in ("superadmin", "administrator", "admin", "operator", "developer", "subaccount"):
        raise HTTPException(status_code=403, detail="Insufficient permissions to create databases.")

    if not re.match(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$", req.name):
        raise HTTPException(status_code=400, detail="Invalid database name format (letters, numbers, underscores only).")
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$", req.user):
        raise HTTPException(status_code=400, detail="Invalid database username format (letters, numbers, underscores only).")

    sub_owner = await _check_sub_database_quota(db, current_user, req.name)
    engine_low = req.engine.lower()
    # For a sub-account, the database and its user must be new or already theirs.
    new_db_only = new_user_only = False
    if sub_owner is not None:
        check_new_database(req.name, req.user, req.password or "", needs_password="sqlite" not in engine_low)
        await ensure_names_available(db, sub_owner, req.name)
        owned = set(_parse_sub_resources(sub_owner))
        rows = (await db.execute(select(ManagedDatabase))).scalars().all()
        mine = next((d for d in rows if d.name == req.name), None)
        if mine and mine.engine != req.engine:
            raise HTTPException(status_code=400, detail=f"Database '{req.name}' already exists on {mine.engine}.")
        new_db_only = mine is None
        new_user_only = not any(d.user == req.user and d.engine == req.engine and d.name in owned for d in rows)
        if any(d.user == req.user and d.name not in owned for d in rows):
            raise HTTPException(status_code=403, detail=f"Database username '{req.user}' is already in use. Choose a different one.")
        req = req.model_copy(update={"host": "127.0.0.1", "port": None, "admin_user": None, "admin_password": None})
    host = req.host or "127.0.0.1"
    default_port = 5432 if "postgres" in engine_low else 3306 if ("maria" in engine_low or "mysql" in engine_low) else 27017 if "mongo" in engine_low else 0
    port = req.port if req.port is not None else default_port
    pw = req.password or ""
    safe_pw = pw.replace("'", "''")

    if port == 0 or "sqlite" in engine_low:
        db_dir = os.path.join(settings.PROJECTS_DIR, "sqlite_dbs")
        os.makedirs(db_dir, exist_ok=True)
        if new_db_only and os.path.lexists(os.path.join(db_dir, f"{req.name}.db")):
            raise HTTPException(status_code=403, detail=f"Database '{req.name}' is already in use. Choose a different name.")
        sqlite3.connect(os.path.join(db_dir, f"{req.name}.db")).close()
    elif "maria" in engine_low or "mysql" in engine_low:
        sql_parts = [f"CREATE DATABASE IF NOT EXISTS `{req.name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"]
        # "_" is a wildcard in grants, so "a_b" would also match "axb".
        grant_name = req.name.replace("_", "\\_")
        if req.user != "root":
            if pw:
                sql_parts.append(f"CREATE USER IF NOT EXISTS '{req.user}'@'%' IDENTIFIED BY '{safe_pw}';")
                sql_parts.append(f"CREATE USER IF NOT EXISTS '{req.user}'@'localhost' IDENTIFIED BY '{safe_pw}';")
                sql_parts.append(f"ALTER USER '{req.user}'@'%' IDENTIFIED BY '{safe_pw}';")
                sql_parts.append(f"ALTER USER '{req.user}'@'localhost' IDENTIFIED BY '{safe_pw}';")
            else:
                sql_parts.append(f"CREATE USER IF NOT EXISTS '{req.user}'@'%';")
                sql_parts.append(f"CREATE USER IF NOT EXISTS '{req.user}'@'localhost';")
            sql_parts.append(f"GRANT ALL PRIVILEGES ON `{grant_name}`.* TO '{req.user}'@'%';")
            sql_parts.append(f"GRANT ALL PRIVILEGES ON `{grant_name}`.* TO '{req.user}'@'localhost';")
            sql_parts.append("FLUSH PRIVILEGES;")
        # Without IF NOT EXISTS the server itself refuses names it already knows, and stops there.
        if new_user_only:
            sql_parts = [p.replace("CREATE USER IF NOT EXISTS", "CREATE USER") for p in sql_parts if not p.startswith("ALTER USER")]
        if new_db_only:
            sql_parts[0] = sql_parts[0].replace("IF NOT EXISTS ", "")
            sql_parts.sort(key=lambda p: not p.startswith("CREATE USER"))
        res = await _run_mariadb_admin_sql(
            "\n".join(sql_parts),
            db=db,
            host=host,
            port=port,
            admin_user=req.admin_user or "root",
            admin_password=req.admin_password or "",
        )
        if not res["success"]:
            err_txt = res.get("stderr") or "Unable to connect to MariaDB. Make sure MariaDB is installed and running."
            if sub_owner is not None and "access denied" in err_txt.lower():
                raise HTTPException(
                    status_code=400,
                    detail="MariaDB server root credentials have not been connected by the administrator yet. Ask your administrator to save the MariaDB root password once in Databases (or select SQLite).",
                )
            raise HTTPException(status_code=400, detail=f"MariaDB/MySQL error: {err_txt}")
        if sub_owner is None and req.admin_password:
            _save_db_admin_cred("mariadb", req.admin_user or "root", req.admin_password)
    elif "postgres" in engine_low:
        stmts = []
        if req.user != "postgres":
            if pw:
                stmts.append(f"DO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='{req.user}') THEN CREATE USER \"{req.user}\" WITH PASSWORD '{safe_pw}'; ELSE ALTER USER \"{req.user}\" WITH PASSWORD '{safe_pw}'; END IF; END $$;")
            else:
                stmts.append(f"DO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='{req.user}') THEN CREATE USER \"{req.user}\"; END IF; END $$;")
        if new_user_only:
            stmts = [f"CREATE USER \"{req.user}\" WITH PASSWORD '{safe_pw}';"]
        res_u = await _run_postgres_admin_sql("\n".join(stmts) if stmts else "SELECT 1;", db=db, host=host, port=port, admin_user=req.admin_user or "postgres", admin_password=req.admin_password or "")
        if not res_u["success"]:
            err_txt = res_u.get("stderr") or "Unable to connect to PostgreSQL server."
            if sub_owner is not None and ("password" in err_txt.lower() or "authentication" in err_txt.lower()):
                raise HTTPException(
                    status_code=400,
                    detail="PostgreSQL server admin credentials have not been connected by the administrator yet. Ask your administrator to save the PostgreSQL admin password once in Databases (or select SQLite).",
                )
            raise HTTPException(status_code=400, detail=f"PostgreSQL error: {err_txt}")
        owner_clause = f' OWNER "{req.user}"' if req.user != "postgres" else ""
        res_db = await _run_postgres_admin_sql(f'CREATE DATABASE "{req.name}"{owner_clause};', db=db, host=host, port=port, admin_user=req.admin_user or "postgres", admin_password=req.admin_password or "")
        if not res_db["success"] and (new_db_only or "already exists" not in res_db["stderr"].lower()):
            raise HTTPException(status_code=400, detail=f"PostgreSQL CREATE DATABASE failed: {res_db['stderr']}")
        if sub_owner is None and req.admin_password:
            _save_db_admin_cred("postgresql", req.admin_user or "postgres", req.admin_password)
    elif "mongo" in engine_low:
        d_mo = await DockerService.get_service_container_info("mongodb")
        mongosh = PackageManagerService.find_binary(["mongosh", "mongo"])
        js = f"db.getSiblingDB('{req.name}').createCollection('_init');"
        if req.user and pw:
            js += f"db.getSiblingDB('{req.name}').createUser({{user:'{req.user}',pwd:'{safe_pw}',roles:[{{role:'readWrite',db:'{req.name}'}}]}});"
        if d_mo.get("is_active"):
            m_res = await DockerService.run_cmd(["docker", "exec", d_mo["container_name"], "mongosh", "--quiet", "--eval", js], timeout=15.0)
        elif mongosh and check_port(host, port, timeout=1.0):
            m_res = await PackageManagerService.run_exec([mongosh, f"mongodb://{host}:{port}", "--quiet", "--eval", js], timeout=15.0)
        else:
            raise HTTPException(status_code=400, detail="MongoDB server is not installed/running.")
        if not m_res["success"]:
            raise HTTPException(status_code=400, detail=f"MongoDB error: {m_res['stderr']}")

    conn_str = build_connection_string(req.engine, req.name, req.user, pw, host, port)
    existing_q = await db.execute(select(ManagedDatabase).where(ManagedDatabase.name == req.name))
    existing = existing_q.scalar_one_or_none()
    if existing:
        existing.engine = req.engine
        existing.user = req.user
        existing.db_password = pw
        existing.connection_string = conn_str
        existing.host = host
        existing.port = port
        new_db = existing
    else:
        new_db = ManagedDatabase(
            name=req.name,
            engine=req.engine,
            user=req.user,
            db_password=pw,
            connection_string=conn_str,
            host=host,
            port=port,
            size_mb=0,
            tables_count=0,
            run_mode="native",
        )
        db.add(new_db)
    await db.commit()
    await db.refresh(new_db)
    await _register_sub_database(db, sub_owner, new_db.name)
    return {
        "success": True,
        "message": f"Database '{req.name}' & user '{req.user}' created on {req.engine}.",
        "database": {
            "id": new_db.id,
            "name": new_db.name,
            "engine": new_db.engine,
            "user": new_db.user,
            "password": pw,
            "host": new_db.host,
            "port": new_db.port,
            "connection_string": conn_str,
        },
    }


@router.post("/users/create")
async def create_database_user(req: CreateDbUserRequest, _admin: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$", req.username):
        raise HTTPException(status_code=400, detail="Invalid username format.")
    low = req.engine.lower()
    safe_pw = req.password.replace("'", "''")
    target_db = req.grant_database.strip() if req.grant_database else ""

    if "maria" in low or "mysql" in low:
        sql = [
            f"CREATE USER IF NOT EXISTS '{req.username}'@'%' IDENTIFIED BY '{safe_pw}';",
            f"CREATE USER IF NOT EXISTS '{req.username}'@'localhost' IDENTIFIED BY '{safe_pw}';",
            f"ALTER USER '{req.username}'@'%' IDENTIFIED BY '{safe_pw}';",
            f"ALTER USER '{req.username}'@'localhost' IDENTIFIED BY '{safe_pw}';",
        ]
        if target_db and re.match(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$", target_db):
            sql.append(f"GRANT ALL PRIVILEGES ON `{target_db}`.* TO '{req.username}'@'%';")
            sql.append(f"GRANT ALL PRIVILEGES ON `{target_db}`.* TO '{req.username}'@'localhost';")
        else:
            sql.append(f"GRANT ALL PRIVILEGES ON *.* TO '{req.username}'@'%' WITH GRANT OPTION;")
        sql.append("FLUSH PRIVILEGES;")
        res = await _run_mariadb_admin_sql("\n".join(sql), db=db, admin_user=req.admin_user or "root", admin_password=req.admin_password or "")
        if not res["success"]:
            raise HTTPException(status_code=400, detail=res["stderr"] or "Failed to create MariaDB user")
    elif "postgres" in low:
        sql = f"DO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='{req.username}') THEN CREATE USER \"{req.username}\" WITH PASSWORD '{safe_pw}'; ELSE ALTER USER \"{req.username}\" WITH PASSWORD '{safe_pw}'; END IF; END $$;"
        if target_db and re.match(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$", target_db):
            sql += f'\nGRANT ALL PRIVILEGES ON DATABASE "{target_db}" TO "{req.username}";'
        res = await _run_postgres_admin_sql(sql, db=db, admin_user=req.admin_user or "postgres", admin_password=req.admin_password or "")
        if not res["success"]:
            raise HTTPException(status_code=400, detail=res["stderr"] or "Failed to create PostgreSQL user")
    else:
        raise HTTPException(status_code=400, detail=f"User management not supported for {req.engine}")

    # Sync stored credentials on any matching ManagedDatabase rows (and upsert granted DB so password is saved & shown)
    q = await db.execute(select(ManagedDatabase).where(ManagedDatabase.user == req.username))
    for row in q.scalars().all():
        row.db_password = req.password
        row.connection_string = build_connection_string(row.engine, row.name, row.user, req.password, row.host, row.port)
    if target_db and re.match(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$", target_db):
        default_port = 5432 if "postgres" in low else 3306
        db_q = await db.execute(select(ManagedDatabase).where(ManagedDatabase.name == target_db))
        db_row = db_q.scalar_one_or_none()
        conn_str = build_connection_string(req.engine, target_db, req.username, req.password, "127.0.0.1", default_port)
        if db_row:
            db_row.user = req.username
            db_row.db_password = req.password
            db_row.connection_string = conn_str
        else:
            db.add(
                ManagedDatabase(
                    name=target_db,
                    engine=req.engine,
                    user=req.username,
                    db_password=req.password,
                    connection_string=conn_str,
                    host="127.0.0.1",
                    port=default_port,
                    size_mb=0,
                    tables_count=0,
                    run_mode="native",
                )
            )
    await db.commit()
    return {"success": True, "message": f"User '{req.username}' created & privileges granted on {req.engine}."}


async def _alter_mariadb_or_mysql_password(
    username: str,
    new_password: str,
    db: Optional[AsyncSession] = None,
    host: str = "127.0.0.1",
    port: int = 3306,
    admin_user: str = "root",
    admin_password: str = "",
) -> Dict[str, Any]:
    """Update MariaDB or MySQL 8 user/root password cleanly, including Ubuntu unix_socket/auth_socket switch."""
    safe_pw = new_password.replace("'", "''")
    # Discover existing host entries for this user (avoids MySQL 8 syntax error on `ALTER USER IF EXISTS`)
    hosts_res = await _run_mariadb_admin_sql(
        f"SELECT Host FROM mysql.user WHERE User = '{username}';",
        db=db,
        host=host,
        port=port,
        admin_user=admin_user,
        admin_password=admin_password,
    )
    if not hosts_res["success"]:
        return hosts_res

    user_hosts: List[str] = []
    for ln in (hosts_res.get("stdout") or "").splitlines()[1:]:
        h = ln.strip()
        if h and h not in user_hosts:
            user_hosts.append(h)
    if not user_hosts:
        user_hosts = ["localhost"]

    ver_res = await _run_mariadb_admin_sql(
        "SELECT VERSION();",
        db=db,
        host=host,
        port=port,
        admin_user=admin_user,
        admin_password=admin_password,
    )
    ver_str = (ver_res.get("stdout") or "").lower()
    is_mariadb = "mariadb" in ver_str

    stmts: List[str] = []
    for uh in user_hosts:
        safe_uh = uh.replace("'", "''")
        if is_mariadb:
            stmts.append(f"ALTER USER '{username}'@'{safe_uh}' IDENTIFIED BY '{safe_pw}';")
        else:
            # MySQL 8 on Ubuntu defaults root@localhost to auth_socket; switch to password auth cleanly
            stmts.append(f"ALTER USER '{username}'@'{safe_uh}' IDENTIFIED WITH mysql_native_password BY '{safe_pw}';")
    stmts.append("FLUSH PRIVILEGES;")

    res = await _run_mariadb_admin_sql(
        "\n".join(stmts),
        db=db,
        host=host,
        port=port,
        admin_user=admin_user,
        admin_password=admin_password,
    )
    if not res["success"] and not is_mariadb:
        # MySQL 8.4+ removed mysql_native_password by default -> retry with default caching_sha2_password
        fallback_stmts = [
            f"ALTER USER '{username}'@'{uh.replace(chr(39), chr(39)*2)}' IDENTIFIED WITH caching_sha2_password BY '{safe_pw}';"
            for uh in user_hosts
        ] + ["FLUSH PRIVILEGES;"]
        res = await _run_mariadb_admin_sql(
            "\n".join(fallback_stmts),
            db=db,
            host=host,
            port=port,
            admin_user=admin_user,
            admin_password=admin_password,
        )
    return res


@router.post("/users/password")
async def update_user_password(req: UpdateUserPasswordRequest, _admin: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_.-]{0,62}$", req.username):
        raise HTTPException(status_code=400, detail="Invalid username format.")
    low = req.engine.lower()
    safe_pw = req.new_password.replace("'", "''")
    host = req.host or "127.0.0.1"

    if "maria" in low or "mysql" in low:
        res = await _alter_mariadb_or_mysql_password(
            req.username,
            req.new_password,
            db=db,
            host=host,
            port=req.port or 3306,
            admin_user=req.admin_user or "root",
            admin_password=req.admin_password or "",
        )
        if not res["success"]:
            raise HTTPException(status_code=400, detail=res["stderr"] or "Failed to update MariaDB/MySQL password")
        if req.username == "root":
            _save_db_admin_cred("mariadb", "root", req.new_password)
    elif "postgres" in low:
        sql = f'ALTER USER "{req.username}" WITH PASSWORD \'{safe_pw}\';'
        res = await _run_postgres_admin_sql(
            sql,
            db=db,
            host=host,
            port=req.port or 5432,
            admin_user=req.admin_user or "postgres",
            admin_password=req.admin_password or "",
        )
        if not res["success"]:
            raise HTTPException(status_code=400, detail=res["stderr"] or "Failed to update PostgreSQL password")
        if req.username == "postgres":
            _save_db_admin_cred("postgresql", "postgres", req.new_password)
    elif "redis" in low:
        redis_cli = PackageManagerService.find_binary(["redis-cli", "redis-cli.exe"])
        d_re = await DockerService.get_service_container_info("redis")
        cur_pw = req.admin_password or _get_saved_admin_password("redis")
        if d_re.get("is_active"):
            cmd = ["docker", "exec", d_re["container_name"], "redis-cli"]
            if cur_pw:
                cmd.extend(["-a", cur_pw, "--no-auth-warning"])
            cmd.extend(["CONFIG", "SET", "requirepass", req.new_password])
            res = await DockerService.run_cmd(cmd, timeout=10.0)
        elif redis_cli and check_port(host, req.port or 6379, timeout=1.0):
            cmd = [redis_cli, "-h", host, "-p", str(req.port or 6379)]
            if cur_pw:
                cmd.extend(["-a", cur_pw, "--no-auth-warning"])
            cmd.extend(["CONFIG", "SET", "requirepass", req.new_password])
            res = await _exec_subprocess_capture(cmd, timeout=10.0)
            if res["success"]:
                rewrite_cmd = [redis_cli, "-h", host, "-p", str(req.port or 6379)]
                if req.new_password:
                    rewrite_cmd.extend(["-a", req.new_password, "--no-auth-warning"])
                rewrite_cmd.extend(["CONFIG", "REWRITE"])
                await _exec_subprocess_capture(rewrite_cmd, timeout=8.0)
        else:
            raise HTTPException(status_code=400, detail="Redis server is not reachable.")
        if not res.get("success") or "ERR" in (res.get("stdout") or ""):
            raise HTTPException(status_code=400, detail=res.get("stderr") or res.get("stdout") or "Failed to update Redis password")
        _save_db_admin_cred("redis", req.username or "default", req.new_password)
    elif "mongo" in low:
        d_mo = await DockerService.get_service_container_info("mongodb")
        mongosh = PackageManagerService.find_binary(["mongosh", "mongo", "mongosh.exe", "mongo.exe"])
        target_auth_db = req.database_name if (req.database_name and req.username.lower() != "admin") else "admin"
        target_role = (
            f"{{role:'readWrite', db:'{target_auth_db}'}}"
            if target_auth_db != "admin"
            else "{role:'root', db:'admin'}"
        )
        js = (
            f"const adb = db.getSiblingDB('{target_auth_db}');"
            f"try {{ adb.changeUserPassword('{req.username}', '{safe_pw}'); }} "
            f"catch (e) {{ adb.createUser({{user:'{req.username}', pwd:'{safe_pw}', roles:[{target_role}]}}); }}"
        )
        if d_mo.get("is_active"):
            res = await DockerService.run_cmd(["docker", "exec", d_mo["container_name"], "mongosh", "--quiet", "--eval", js], timeout=12.0)
        elif mongosh and check_port(host, req.port or 27017, timeout=1.0):
            res = await _exec_subprocess_capture([mongosh, f"mongodb://{host}:{req.port or 27017}", "--quiet", "--eval", js], timeout=12.0)
        else:
            raise HTTPException(status_code=400, detail="MongoDB server is not reachable.")
        if not res.get("success"):
            raise HTTPException(status_code=400, detail=res.get("stderr") or "Failed to update MongoDB password")
        if target_auth_db == "admin":
            _save_db_admin_cred("mongodb", req.username or "admin", req.new_password)
    elif "sqlite" in low:
        pass
    else:
        raise HTTPException(status_code=400, detail=f"Password update unsupported for {req.engine}")

    stmt = select(ManagedDatabase).where(ManagedDatabase.user == req.username)
    if req.database_name:
        stmt = stmt.where(ManagedDatabase.name == req.database_name)
    res_rows = await db.execute(stmt)
    matched_rows = res_rows.scalars().all()
    for row in matched_rows:
        row.db_password = req.new_password
        row.connection_string = build_connection_string(row.engine, row.name, row.user, req.new_password, row.host, row.port)
    if req.database_name and not matched_rows:
        default_port = 5432 if "postgres" in low else 3306 if ("maria" in low or "mysql" in low) else 27017 if "mongo" in low else 6379 if "redis" in low else 0
        db_q = await db.execute(select(ManagedDatabase).where(ManagedDatabase.name == req.database_name))
        existing_db = db_q.scalar_one_or_none()
        conn_str = build_connection_string(req.engine, req.database_name, req.username, req.new_password, host, req.port or default_port)
        if existing_db:
            existing_db.user = req.username
            existing_db.db_password = req.new_password
            existing_db.connection_string = conn_str
        else:
            db.add(
                ManagedDatabase(
                    name=req.database_name,
                    engine=req.engine,
                    user=req.username,
                    db_password=req.new_password,
                    connection_string=conn_str,
                    host=host,
                    port=req.port or default_port,
                    size_mb=0,
                    tables_count=0,
                    run_mode="native",
                )
            )
    await db.commit()
    return {"success": True, "message": f"Password updated for '{req.username}' ({req.engine})."}


@router.post("/admin-credentials")
async def save_database_admin_credentials(
    req: AdminCredentialsSaveRequest,
    _admin: User = Depends(require_admin),
):
    """Verify and save existing host database superuser credentials (without changing them) so CrossPanel & sub-accounts can provision DBs."""
    low = (req.engine or "MariaDB").lower()
    host = req.host or "127.0.0.1"
    if "maria" in low or "mysql" in low:
        user = req.username or "root"
        res = await _run_mariadb_sql("SELECT 1;", host=host, port=req.port or 3306, username=user, password=req.password or "")
        if not res["success"]:
            raise HTTPException(status_code=401, detail=res.get("stderr") or "MariaDB/MySQL admin authentication failed.")
        _save_db_admin_cred("mariadb", user, req.password or "")
        return {"success": True, "message": f"Verified and saved {req.engine} admin credentials for '{user}'."}
    if "postgres" in low:
        user = req.username or "postgres"
        res = await _run_postgres_sql("SELECT 1;", host=host, port=req.port or 5432, username=user, password=req.password or "")
        if not res["success"]:
            raise HTTPException(status_code=401, detail=res.get("stderr") or "PostgreSQL admin authentication failed.")
        _save_db_admin_cred("postgresql", user, req.password or "")
        return {"success": True, "message": f"Verified and saved PostgreSQL admin credentials for '{user}'."}
    raise HTTPException(status_code=400, detail=f"Saving admin credentials is not required for {req.engine}.")


@router.post("/admin-password")
async def change_database_admin_password(
    req: AdminPasswordRequest,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Convenience endpoint to update the engine's superuser/admin password (root, postgres, default, admin)."""
    canon = _canonical_engine(req.engine)
    default_admin = (
        "postgres" if canon == "postgresql"
        else "default" if canon == "redis"
        else "admin" if canon == "mongodb"
        else "root"
    )
    target_user = (req.admin_user or default_admin).strip() or default_admin
    return await update_user_password(
        UpdateUserPasswordRequest(
            engine=req.engine,
            username=target_user,
            new_password=req.new_password,
            host=req.host,
            port=req.port,
            admin_user=target_user,
            admin_password=req.current_password or "",
        ),
        _admin=_admin,
        db=db,
    )


@router.delete("/users/{engine_name}/{username}")
async def drop_database_user(engine_name: str, username: str, _admin: User = Depends(require_admin)):
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$", username):
        raise HTTPException(status_code=400, detail="Invalid username format.")
    if username in ("root", "postgres", "mariadb.sys"):
        raise HTTPException(status_code=400, detail="Refusing to drop built-in system superuser account.")
    low = engine_name.lower()
    if "maria" in low or "mysql" in low:
        sql = f"DROP USER IF EXISTS '{username}'@'%'; DROP USER IF EXISTS '{username}'@'localhost'; FLUSH PRIVILEGES;"
        res = await _run_mariadb_sql(sql)
        if not res["success"]:
            raise HTTPException(status_code=400, detail=res["stderr"] or "Failed to drop MariaDB user")
        return {"success": True, "message": f"User '{username}' removed from MariaDB."}
    if "postgres" in low:
        res = await _run_postgres_sql(f'DROP ROLE IF EXISTS "{username}";')
        if not res["success"]:
            raise HTTPException(status_code=400, detail=res["stderr"] or "Failed to drop PostgreSQL role")
        return {"success": True, "message": f"Role '{username}' removed from PostgreSQL."}
    raise HTTPException(status_code=400, detail=f"User drop unsupported for {engine_name}")


async def _run_mongo_js(
    js: str,
    *,
    host: str = "127.0.0.1",
    port: int = 27017,
    username: str = "",
    password: str = "",
    database: str = "",
    auth_source: str = "",
) -> Dict[str, Any]:
    """Execute a JavaScript snippet via native or Docker mongosh, handling authSource cleanly."""
    clean_host = (host or "127.0.0.1").strip()
    clean_port = int(port or 27017)
    clean_db = (database or "").strip()
    clean_user = (username or "").strip()
    clean_pw = password or ""

    def _build_uri(with_auth: bool) -> str:
        db_part = f"/{urllib.parse.quote(clean_db, safe='')}" if clean_db else "/admin"
        if with_auth and clean_user and clean_pw:
            u_enc = urllib.parse.quote(clean_user, safe="")
            p_enc = urllib.parse.quote(clean_pw, safe="")
            src = (auth_source or "").strip() or (clean_db if (clean_db and clean_user.lower() != "admin") else "admin")
            return f"mongodb://{u_enc}:{p_enc}@{clean_host}:{clean_port}{db_part}?authSource={urllib.parse.quote(src, safe='')}"
        return f"mongodb://{clean_host}:{clean_port}{db_part}"

    d_mo = await DockerService.get_service_container_info("mongodb")
    mongosh = PackageManagerService.find_binary(["mongosh", "mongo", "mongosh.exe", "mongo.exe"])

    async def _exec(uri: str) -> Dict[str, Any]:
        if d_mo.get("is_active") and clean_host in ("127.0.0.1", "localhost", "::1", ""):
            docker_uri = uri.replace(f"@{clean_host}:{clean_port}", f"@127.0.0.1:27017").replace(f"//{clean_host}:{clean_port}", "//127.0.0.1:27017")
            return await DockerService.run_cmd(
                ["docker", "exec", d_mo["container_name"], "mongosh", docker_uri, "--quiet", "--eval", js],
                timeout=15.0,
            )
        if mongosh:
            return await _exec_subprocess_capture([mongosh, uri, "--quiet", "--eval", js], timeout=15.0)
        return {"success": False, "stdout": "", "stderr": "mongosh CLI is not installed on this host."}

    res = await _exec(_build_uri(with_auth=bool(clean_user and clean_pw)))
    # If auth failed with DB-scoped authSource, retry against admin authSource; if local mongod has auth disabled, retry unauthenticated
    if not res.get("success") and clean_user and clean_pw:
        err_low = (res.get("stderr") or res.get("stdout") or "").lower()
        if "authentication failed" in err_low or "auth" in err_low:
            u_enc = urllib.parse.quote(clean_user, safe="")
            p_enc = urllib.parse.quote(clean_pw, safe="")
            db_part = f"/{urllib.parse.quote(clean_db, safe='')}" if clean_db else "/admin"
            alt_src = "admin" if (clean_db and clean_user.lower() != "admin") else (clean_db or "admin")
            res2 = await _exec(f"mongodb://{u_enc}:{p_enc}@{clean_host}:{clean_port}{db_part}?authSource={urllib.parse.quote(alt_src, safe='')}")
            if res2.get("success"):
                return res2
    return res


async def _run_redis_cmd(
    args: List[str],
    *,
    host: str = "127.0.0.1",
    port: int = 6379,
    password: str = "",
) -> Dict[str, Any]:
    """Execute a Redis command via native or Docker redis-cli."""
    clean_host = (host or "127.0.0.1").strip()
    clean_port = int(port or 6379)
    d_re = await DockerService.get_service_container_info("redis")
    redis_cli = PackageManagerService.find_binary(["redis-cli", "redis-cli.exe"])
    auth_flags = ["-a", password, "--no-auth-warning"] if password else []
    if d_re.get("is_active") and clean_host in ("127.0.0.1", "localhost", "::1", ""):
        return await DockerService.run_cmd(
            ["docker", "exec", d_re["container_name"], "redis-cli", *auth_flags, *args],
            timeout=10.0,
        )
    if redis_cli:
        return await _exec_subprocess_capture(
            [redis_cli, "-h", clean_host, "-p", str(clean_port), *auth_flags, *args],
            timeout=10.0,
        )
    return {"success": False, "stdout": "", "stderr": "redis-cli is not installed on this host."}


def _mongo_json_to_table(raw_stdout: str) -> Dict[str, Any]:
    """Convert JSON output from mongosh into tabular {columns, rows} for the UI grid."""
    text = (raw_stdout or "").strip()
    if not text:
        return {"columns": [], "rows": []}
    # Parse last JSON line if mongosh printed warnings before the result
    parsed = None
    for candidate in (text, text.splitlines()[-1].strip()):
        try:
            parsed = json.loads(candidate)
            break
        except Exception:
            continue
    if parsed is None:
        lines = [ln for ln in text.splitlines() if ln.strip()]
        return {"columns": ["Output"], "rows": [[ln] for ln in lines[:200]]}
    if isinstance(parsed, list):
        if not parsed:
            return {"columns": ["Result"], "rows": [["(0 documents)"]]}
        if all(isinstance(item, dict) for item in parsed):
            cols: List[str] = []
            for doc in parsed[:200]:
                for k in doc.keys():
                    if k not in cols:
                        cols.append(str(k))
            if "_id" in cols:
                cols = ["_id"] + [c for c in cols if c != "_id"]
            rows: List[List[str]] = []
            for doc in parsed[:200]:
                row = []
                for c in cols:
                    v = doc.get(c)
                    if v is None:
                        row.append("null")
                    elif isinstance(v, (dict, list)):
                        row.append(json.dumps(v, ensure_ascii=False))
                    else:
                        row.append(str(v))
                rows.append(row)
            return {"columns": cols, "rows": rows}
        return {"columns": ["Value"], "rows": [[json.dumps(x, ensure_ascii=False) if isinstance(x, (dict, list)) else str(x)] for x in parsed[:200]]}
    if isinstance(parsed, dict):
        return {
            "columns": ["Field", "Value"],
            "rows": [
                [str(k), json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else str(v)]
                for k, v in parsed.items()
            ],
        }
    return {"columns": ["Result"], "rows": [[str(parsed)]]}


async def _list_engine_tables(
    *,
    engine: str,
    host: str = "127.0.0.1",
    port: Optional[int] = None,
    username: str = "",
    password: str = "",
    database: str = "",
) -> List[str]:
    low = (engine or "").lower()
    if "sqlite" in low:
        dbname = database or "default"
        db_path = os.path.join(settings.PROJECTS_DIR, "sqlite_dbs", f"{dbname}.db")
        if not os.path.isfile(db_path):
            return []
        try:
            conn = sqlite3.connect(db_path)
            cur = conn.cursor()
            cur.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY name;")
            items = [str(r[0]) for r in cur.fetchall()]
            conn.close()
            return items
        except Exception:
            return []
    if "maria" in low or "mysql" in low:
        if not database:
            return []
        res = await _run_mariadb_sql("SHOW TABLES;", host=host, port=port or 3306, username=username or "root", password=password, database=database)
        if not res.get("success"):
            return []
        lines = [ln.strip() for ln in res["stdout"].splitlines() if ln.strip()]
        return lines[1:] if len(lines) > 1 and lines[0].lower().startswith("tables_in_") else lines
    if "postgres" in low:
        res = await _run_postgres_sql(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename;",
            host=host,
            port=port or 5432,
            username=username or "postgres",
            password=password,
            database=database or "postgres",
            tuples_only=True,
        )
        if not res.get("success"):
            return []
        return [ln.strip() for ln in res["stdout"].splitlines() if ln.strip() and not ln.strip().startswith("(")]
    if "mongo" in low:
        db_target = database or "test"
        res = await _run_mongo_js(
            "print(JSON.stringify(db.getCollectionNames().filter(n => !n.startsWith('system.')).sort()))",
            host=host,
            port=port or 27017,
            username=username,
            password=password,
            database=db_target,
        )
        if not res.get("success"):
            return []
        for candidate in reversed([ln.strip() for ln in res["stdout"].splitlines() if ln.strip()]):
            try:
                parsed = json.loads(candidate)
                if isinstance(parsed, list):
                    return [str(x) for x in parsed]
            except Exception:
                continue
        return []
    if "redis" in low:
        res = await _run_redis_cmd(["KEYS", "*"], host=host, port=port or 6379, password=password)
        if not res.get("success"):
            return []
        return [ln.strip() for ln in res["stdout"].splitlines() if ln.strip() and not ln.strip().startswith("(empty")][:100]
    return []


@router.post("/tables")
async def list_database_tables(req: DbLoginRequest, _staff: User = Depends(require_staff)):
    """List tables (SQL), collections (MongoDB), or keys (Redis) for a specific database."""
    tables = await _list_engine_tables(
        engine=req.engine,
        host=req.host,
        port=req.port,
        username=req.username,
        password=req.password,
        database=req.database or "",
    )
    return {
        "success": True,
        "engine": req.engine,
        "database": req.database or "",
        "tables": tables,
    }


@router.post("/login-session")
async def login_database_session(req: DbLoginRequest, _staff: User = Depends(require_staff)):
    low = req.engine.lower()
    if "sqlite" in low:
        db_dir = os.path.join(settings.PROJECTS_DIR, "sqlite_dbs")
        os.makedirs(db_dir, exist_ok=True)
        dbs = [f[:-3] for f in os.listdir(db_dir) if f.endswith(".db")]
        selected_db = req.database or (dbs[0] if dbs else "")
        tables = await _list_engine_tables(engine="SQLite", database=selected_db) if selected_db else []
        return {"success": True, "databases": dbs, "tables": tables, "version": sqlite3.sqlite_version, "message": f"Connected to local SQLite ({len(dbs)} database files)."}

    if "maria" in low or "mysql" in low:
        port = req.port or 3306
        res = await _run_mariadb_sql("SELECT VERSION();\nSHOW DATABASES;", host=req.host, port=port, username=req.username, password=req.password, database=req.database or "")
        if not res["success"]:
            raise HTTPException(status_code=401, detail=res["stderr"] or "Authentication failed.")
        if req.host in ("127.0.0.1", "localhost", "::1", "") and req.username.lower() == "root" and req.password:
            _save_db_admin_cred("mariadb", req.username, req.password)
        lines = [ln.strip() for ln in res["stdout"].splitlines() if ln.strip()]
        version = lines[1] if len(lines) > 1 and not lines[1].startswith("Database") else "MariaDB/MySQL"
        db_list = [ln for ln in lines if ln not in ("VERSION()", "Database", version)]
        tables = await _list_engine_tables(engine=req.engine, host=req.host, port=port, username=req.username, password=req.password, database=req.database or "") if req.database else []
        return {"success": True, "databases": db_list, "tables": tables, "version": version, "message": f"Authenticated as '{req.username}' on {req.engine} ({len(db_list)} databases)."}

    if "postgres" in low:
        port = req.port or 5432
        res = await _run_postgres_sql("SELECT datname FROM pg_database WHERE datistemplate = false;", host=req.host, port=port, username=req.username, password=req.password, database=req.database or "postgres", tuples_only=True)
        if not res["success"]:
            raise HTTPException(status_code=401, detail=res["stderr"] or "PostgreSQL authentication failed.")
        if req.host in ("127.0.0.1", "localhost", "::1", "") and req.username.lower() == "postgres" and req.password:
            _save_db_admin_cred("postgresql", req.username, req.password)
        db_list = [ln.strip() for ln in res["stdout"].splitlines() if ln.strip() and not ln.strip().startswith("(")]
        tables = await _list_engine_tables(engine="PostgreSQL", host=req.host, port=port, username=req.username, password=req.password, database=req.database or "postgres")
        return {"success": True, "databases": db_list, "tables": tables, "version": "PostgreSQL", "message": f"Authenticated as '{req.username}' on PostgreSQL."}

    if "mongo" in low:
        port = req.port or 27017
        js = (
            "const ver = db.version();"
            "let dbs = [];"
            "try { dbs = db.adminCommand({ listDatabases: 1, nameOnly: true }).databases.map(d => d.name); } catch (e) { dbs = [db.getName()]; }"
            "const cols = db.getCollectionNames().filter(n => !n.startsWith('system.')).sort();"
            "print(JSON.stringify({ version: ver, databases: dbs, tables: cols }));"
        )
        res = await _run_mongo_js(js, host=req.host, port=port, username=req.username, password=req.password, database=req.database or "admin")
        if not res.get("success"):
            raise HTTPException(status_code=401, detail=res.get("stderr") or res.get("stdout") or "MongoDB authentication failed.")
        info: Dict[str, Any] = {}
        for candidate in reversed([ln.strip() for ln in (res.get("stdout") or "").splitlines() if ln.strip()]):
            try:
                parsed = json.loads(candidate)
                if isinstance(parsed, dict):
                    info = parsed
                    break
            except Exception:
                continue
        db_list = [str(x) for x in (info.get("databases") or ([req.database] if req.database else ["admin"]))]
        if req.database and req.database not in db_list:
            db_list.insert(0, req.database)
        cols = [str(x) for x in (info.get("tables") or [])]
        ver = str(info.get("version") or "MongoDB")
        return {
            "success": True,
            "databases": db_list,
            "tables": cols,
            "version": ver,
            "message": f"Connected to MongoDB {ver} ({len(cols)} collection(s) in '{req.database or db_list[0]}').",
        }

    if "redis" in low:
        port = req.port or 6379
        ping_res = await _run_redis_cmd(["PING"], host=req.host, port=port, password=req.password)
        if not ping_res.get("success") or "PONG" not in (ping_res.get("stdout") or "").upper():
            raise HTTPException(status_code=401, detail=ping_res.get("stderr") or ping_res.get("stdout") or "Redis authentication failed.")
        keys = await _list_engine_tables(engine="Redis", host=req.host, port=port, password=req.password)
        return {
            "success": True,
            "databases": ["0"],
            "tables": keys,
            "version": "Redis",
            "message": f"Connected to Redis ({len(keys)} key(s) found).",
        }

    raise HTTPException(status_code=400, detail=f"Interactive login not implemented for {req.engine}")


@router.post("/query")
async def execute_database_query(req: DbQueryRequest, _staff: User = Depends(require_staff)):
    q = req.query.strip()
    if not q:
        raise HTTPException(status_code=400, detail="Query cannot be empty.")
    low = req.engine.lower()

    if "sqlite" in low:
        dbname = req.database or "default"
        db_path = os.path.join(settings.PROJECTS_DIR, "sqlite_dbs", f"{dbname}.db")
        if not os.path.isfile(db_path):
            raise HTTPException(status_code=404, detail=f"SQLite database '{dbname}' not found.")
        try:
            conn = sqlite3.connect(db_path)
            cur = conn.cursor()
            cur.execute(q)
            if cur.description:
                cols = [d[0] for d in cur.description]
                rows = [[str(c) if c is not None else "NULL" for c in r] for r in cur.fetchmany(200)]
                conn.close()
                return {"success": True, "columns": cols, "rows": rows, "message": f"{len(rows)} row(s) returned."}
            conn.commit()
            affected = cur.rowcount
            conn.close()
            return {"success": True, "columns": [], "rows": [], "message": f"Query executed ({affected} rows affected)."}
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    if "maria" in low or "mysql" in low:
        res = await _run_mariadb_sql(q, host=req.host, port=req.port or 3306, username=req.username, password=req.password, database=req.database or "")
        if not res["success"]:
            raise HTTPException(status_code=400, detail=res["stderr"] or "SQL execution error")
        parsed = _parse_tab_table(res["stdout"])
        return {"success": True, **parsed, "raw_output": res["stdout"], "message": "Query executed cleanly."}

    if "postgres" in low:
        res = await _run_postgres_sql(q, host=req.host, port=req.port or 5432, username=req.username, password=req.password, database=req.database or "postgres")
        if not res["success"]:
            raise HTTPException(status_code=400, detail=res["stderr"] or "PostgreSQL query error")
        parsed = _parse_tab_table(res["stdout"], skip_last_row_count=True)
        return {"success": True, **parsed, "raw_output": res["stdout"], "message": "Query executed cleanly."}

    if "mongo" in low:
        wrapped_js = (
            f"const __cpRes = (() => {{ return ({q}); }})();"
            "if (__cpRes && typeof __cpRes.toArray === 'function') { print(JSON.stringify(__cpRes.limit ? __cpRes.limit(100).toArray() : __cpRes.toArray())); }"
            "else { print(JSON.stringify(__cpRes ?? null)); }"
        )
        res = await _run_mongo_js(
            wrapped_js,
            host=req.host,
            port=req.port or 27017,
            username=req.username,
            password=req.password,
            database=req.database or "test",
        )
        if not res.get("success"):
            # Fallback to raw eval for multi-statement MongoDB scripts
            res = await _run_mongo_js(
                q,
                host=req.host,
                port=req.port or 27017,
                username=req.username,
                password=req.password,
                database=req.database or "test",
            )
            if not res.get("success"):
                raise HTTPException(status_code=400, detail=res.get("stderr") or res.get("stdout") or "MongoDB query error")
        parsed = _mongo_json_to_table(res.get("stdout") or "")
        return {"success": True, **parsed, "raw_output": res.get("stdout") or "", "message": "MongoDB query executed cleanly."}

    if "redis" in low:
        import shlex
        try:
            cmd_parts = shlex.split(q)
        except Exception:
            cmd_parts = q.split()
        res = await _run_redis_cmd(cmd_parts, host=req.host, port=req.port or 6379, password=req.password)
        if not res.get("success"):
            raise HTTPException(status_code=400, detail=res.get("stderr") or res.get("stdout") or "Redis command error")
        lines = [ln for ln in (res.get("stdout") or "").splitlines() if ln != ""]
        return {
            "success": True,
            "columns": ["Result"],
            "rows": [[ln] for ln in lines[:200]],
            "raw_output": res.get("stdout") or "",
            "message": f"Redis command executed ({len(lines)} line(s)).",
        }

    raise HTTPException(status_code=400, detail=f"Query runner unsupported for {req.engine}")


@router.delete("/{db_name}")
async def delete_database(
    db_name: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    role_low = (current_user.role or "").lower()
    if role_low not in ("superadmin", "administrator", "admin", "operator", "developer", "subaccount"):
        raise HTTPException(status_code=403, detail="Insufficient permissions to delete databases.")
    await _ensure_sub_database_access(db, current_user, db_name)

    result = await db.execute(select(ManagedDatabase).where(ManagedDatabase.name == db_name))
    target = result.scalar_one_or_none()
    if target:
        eng = target.engine.lower()
        if "sqlite" in eng:
            db_file = os.path.join(settings.PROJECTS_DIR, "sqlite_dbs", f"{target.name}.db")
            if os.path.exists(db_file):
                os.remove(db_file)
        elif "maria" in eng or "mysql" in eng:
            if re.match(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$", target.name):
                await _run_mariadb_admin_sql(f"DROP DATABASE IF EXISTS `{target.name}`;", db=db)
        elif "postgres" in eng:
            if re.match(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$", target.name):
                await _run_postgres_admin_sql(f'DROP DATABASE IF EXISTS "{target.name}";', db=db)
        # Otherwise the customer couldn't use this username again: new users must not exist yet.
        shared = (await db.execute(select(ManagedDatabase.id).where(ManagedDatabase.user == target.user, ManagedDatabase.id != target.id))).first()
        if _is_sub_account_user(current_user) and not shared and not is_admin_db_user(target.user) and re.match(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$", target.user or ""):
            if "maria" in eng or "mysql" in eng:
                await _run_mariadb_admin_sql(f"DROP USER IF EXISTS '{target.user}'@'%'; DROP USER IF EXISTS '{target.user}'@'localhost';", db=db)
            elif "postgres" in eng:
                await _run_postgres_admin_sql(f'DROP ROLE IF EXISTS "{target.user}";', db=db)
        await db.delete(target)
        await db.commit()
        await _unregister_sub_database(db, current_user, db_name)
        return {"success": True, "message": f"Database '{db_name}' deleted."}

    # Also handle live unmanaged DB deletion (SQLite file or engine DB)
    sqlite_file = os.path.join(settings.PROJECTS_DIR, "sqlite_dbs", f"{db_name}.db")
    if os.path.exists(sqlite_file):
        os.remove(sqlite_file)
        await _unregister_sub_database(db, current_user, db_name)
        return {"success": True, "message": f"SQLite database '{db_name}' deleted."}

    raise HTTPException(status_code=404, detail="Database not found")


@router.post("/test-connection")
async def test_database_connection(req: TestConnectionRequest, _staff: User = Depends(require_staff)):
    if _canonical_engine(req.engine or "") == "sqlite":
        return {"success": True, "message": f"SQLite embedded engine ready (v{sqlite3.sqlite_version})."}
    is_open = check_port(req.host, req.port, timeout=1.5)
    if is_open:
        return {"success": True, "message": f"TCP Connection to {req.engine} on {req.host}:{req.port} established cleanly."}
    raise HTTPException(
        status_code=400,
        detail=f"Unable to connect to {req.engine} at {req.host}:{req.port}. Service may be stopped or blocked.",
    )


@router.post("/{db_name}/backup")
async def create_database_backup(
    db_name: str,
    storage_connection_id: Optional[int] = Query(None),
    remote_path: str = Query(""),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _ensure_sub_database_access(db, current_user, db_name)
    from pathlib import Path
    from app.models.settings import CloudConnection
    from app.services.cloud_storage_service import CloudStorageService, is_storage_provider

    result = await db.execute(select(ManagedDatabase).where(ManagedDatabase.name == db_name))
    target = result.scalar_one_or_none()
    engine = target.engine if target else "MariaDB"
    eng_low = engine.lower()

    backup_dir = os.path.join(settings.PROJECTS_DIR, "backups")
    os.makedirs(backup_dir, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    filename = f"{db_name}-{ts}.sql"
    filepath = os.path.join(backup_dir, filename)

    dump_text = ""
    if "sqlite" in eng_low or os.path.isfile(os.path.join(settings.PROJECTS_DIR, "sqlite_dbs", f"{db_name}.db")):
        engine = "SQLite"
        sqlite_path = os.path.join(settings.PROJECTS_DIR, "sqlite_dbs", f"{db_name}.db")
        if os.path.isfile(sqlite_path):
            conn = sqlite3.connect(sqlite_path)
            dump_text = "\n".join(conn.iterdump())
            conn.close()
    elif "maria" in eng_low or "mysql" in eng_low:
        dump_bin = _find_maria_bin(["mariadb-dump", "mysqldump", "mariadb-dump.exe", "mysqldump.exe"])
        if dump_bin and check_port("127.0.0.1", 3306, timeout=1.0):
            res = await PackageManagerService.run_exec([dump_bin, "-h127.0.0.1", "-uroot", db_name], timeout=60.0)
            if res["success"]:
                dump_text = res["stdout"]
    elif "postgres" in eng_low:
        pg_dump = _find_pg_bin(["pg_dump", "pg_dump.exe"])
        if pg_dump and check_port("127.0.0.1", 5432, timeout=1.0):
            res = await PackageManagerService.run_exec([pg_dump, "-w", "-h", "127.0.0.1", "-U", "postgres", db_name], timeout=60.0)
            if res["success"]:
                dump_text = res["stdout"]

    with open(filepath, "w", encoding="utf-8") as f:
        if dump_text:
            f.write(dump_text)
        else:
            f.write(f"-- CrossPanel Database Snapshot\n-- Database: {db_name}\n-- Engine: {engine}\n-- Timestamp: {ts}\n\n")

    file_bytes = os.path.getsize(filepath)
    size_kb = max(1.0, round(file_bytes / 1024.0, 2))
    notes = "Real database dump" if dump_text else "Metadata snapshot"
    cloud_upload: Optional[Dict[str, Any]] = None

    if storage_connection_id is not None:
        conn_row = await db.get(CloudConnection, storage_connection_id)
        if conn_row and is_storage_provider(conn_row.provider):
            cloud_upload = await CloudStorageService.upload_file(conn_row, Path(filepath), remote_subpath=remote_path)
            if cloud_upload.get("success"):
                notes = f"{notes} · Uploaded to {conn_row.name} ({cloud_upload.get('remote_path', '')})"[:255]
            else:
                notes = f"{notes} · Cloud upload error: {cloud_upload.get('message', '')}"[:255]

    backup_rec = DatabaseBackup(
        database_name=db_name,
        filename=filename,
        database_type=engine.lower(),
        file_size=file_bytes,
        file_path=filepath,
        notes=notes,
    )
    db.add(backup_rec)
    await db.commit()
    msg = f"Snapshot '{filename}' created ({size_kb} KB)."
    if cloud_upload:
        msg += f" {cloud_upload.get('message', '')}"
    return {
        "success": True,
        "message": msg,
        "backup": {"filename": filename, "engine": engine, "size": f"{size_kb} KB", "time": ts, "notes": notes},
        "cloud_upload": cloud_upload,
    }


@router.get("/backups")
async def list_backups(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    allowed_dbs: Optional[set] = None
    if _is_sub_account_user(current_user):
        sub = await _get_sub_account_profile(db, current_user)
        allowed_dbs = set(_parse_sub_resources(sub))
    result = await db.execute(select(DatabaseBackup).order_by(DatabaseBackup.created_at.desc()))
    rows = result.scalars().all()
    out = []
    for r in rows:
        if allowed_dbs is not None and r.database_name not in allowed_dbs:
            continue
        fpath = r.file_path or ""
        backup_path = os.path.join(settings.PROJECTS_DIR, "backups", os.path.basename(r.filename or ""))
        if not (os.path.isfile(fpath) or os.path.isfile(backup_path)):
            continue
        kb = round((r.file_size or 0) / 1024.0, 1)
        size_str = f"{round(kb / 1024.0, 2)} MB" if kb >= 1024 else f"{kb} KB"
        out.append({
            "id": r.id,
            "name": r.filename,
            "filename": r.filename,
            "database_name": r.database_name,
            "engine": (r.database_type or "sqlite").capitalize(),
            "time": r.created_at.strftime("%Y-%m-%d %H:%M") if r.created_at else "Just now",
            "size": size_str,
            "notes": r.notes,
        })
    return out


@router.get("/backups/{filename}/download")
async def download_backup(
    filename: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    safe_name = os.path.basename(filename)
    if _is_sub_account_user(current_user):
        rec = (await db.execute(select(DatabaseBackup).where(DatabaseBackup.filename == safe_name))).scalar_one_or_none()
        if not rec:
            raise HTTPException(status_code=404, detail="Backup file not found")
        await _ensure_sub_database_access(db, current_user, rec.database_name)
    filepath = os.path.join(settings.PROJECTS_DIR, "backups", safe_name)
    if not os.path.isfile(filepath):
        raise HTTPException(status_code=404, detail="Backup file not found")
    return FileResponse(path=filepath, filename=safe_name, media_type="application/sql")


@router.post("/backups/{filename}/restore")
async def restore_backup(filename: str, _admin: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    safe_name = os.path.basename(filename)
    result = await db.execute(select(DatabaseBackup).where(DatabaseBackup.filename == safe_name))
    rec = result.scalar_one_or_none()
    filepath = rec.file_path if rec and os.path.isfile(rec.file_path) else os.path.join(settings.PROJECTS_DIR, "backups", safe_name)
    if not os.path.isfile(filepath):
        raise HTTPException(status_code=404, detail="Backup file not found")

    sql_content = open(filepath, "r", encoding="utf-8", errors="replace").read()
    target_db = rec.database_name if rec else safe_name.split("-")[0]
    eng = (rec.database_type or "").lower() if rec else ""

    if "sqlite" in eng:
        db_dir = os.path.join(settings.PROJECTS_DIR, "sqlite_dbs")
        os.makedirs(db_dir, exist_ok=True)
        target_file = os.path.join(db_dir, f"{target_db}.db")
        if os.path.isfile(target_file):
            os.remove(target_file)
        conn = sqlite3.connect(target_file)
        conn.executescript(sql_content)
        conn.commit()
        conn.close()
        return {"success": True, "message": f"Restored SQLite database '{target_db}' from {safe_name}."}

    if "maria" in eng or "mysql" in eng:
        res = await _run_mariadb_sql(sql_content, database=target_db)
        if not res["success"]:
            raise HTTPException(status_code=400, detail=res["stderr"] or "MariaDB restore failed")
        return {"success": True, "message": f"Restored '{target_db}' from {safe_name}."}

    if "postgres" in eng:
        res = await _run_postgres_sql(sql_content, database=target_db)
        if not res["success"]:
            raise HTTPException(status_code=400, detail=res["stderr"] or "PostgreSQL restore failed")
        return {"success": True, "message": f"Restored '{target_db}' from {safe_name}."}

    raise HTTPException(status_code=400, detail="Unsupported engine for automatic SQL restore.")


class AutoLoginRequest(BaseModel):
    site_id: Optional[int] = None
    engine: Optional[str] = None
    database: Optional[str] = None
    host: str = "127.0.0.1"
    port: Optional[int] = None
    username: Optional[str] = None
    password: Optional[str] = None
    tool: Optional[str] = None
    return_url: Optional[str] = None


def _extract_website_db_creds(root: str) -> Dict[str, Any]:
    """Extract DB credentials from a website's wp-config.php or .env file."""
    creds: Dict[str, Any] = {}
    if not root or not os.path.isdir(root):
        return creds

    wp_cfg = os.path.join(root, "wp-config.php")
    if os.path.isfile(wp_cfg):
        try:
            txt = open(wp_cfg, "r", encoding="utf-8", errors="replace").read()
            for wp_k, out_k in (("DB_NAME", "database"), ("DB_USER", "username"), ("DB_PASSWORD", "password"), ("DB_HOST", "host")):
                m = re.search(rf"define\(\s*['\"]{wp_k}['\"]\s*,\s*['\"]([^'\"]*)['\"]\s*\)", txt)
                if m:
                    creds[out_k] = m.group(1)
            creds.setdefault("engine", "MariaDB")
            return creds
        except Exception:
            pass

    env_file = os.path.join(root, ".env")
    if os.path.isfile(env_file):
        try:
            txt = open(env_file, "r", encoding="utf-8", errors="replace").read()
            env_map: Dict[str, str] = {}
            for line in txt.splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                env_map[k.strip()] = v.strip().strip('"').strip("'")
            if env_map.get("DB_DATABASE") or env_map.get("DB_NAME"):
                creds["database"] = env_map.get("DB_DATABASE") or env_map.get("DB_NAME")
            if env_map.get("DB_USERNAME") or env_map.get("DB_USER"):
                creds["username"] = env_map.get("DB_USERNAME") or env_map.get("DB_USER")
            if "DB_PASSWORD" in env_map or "DB_PASS" in env_map:
                creds["password"] = env_map.get("DB_PASSWORD", env_map.get("DB_PASS", ""))
            if env_map.get("DB_HOST"):
                creds["host"] = env_map["DB_HOST"]
            if env_map.get("DB_PORT") and env_map["DB_PORT"].isdigit():
                creds["port"] = int(env_map["DB_PORT"])
            if env_map.get("DB_CONNECTION"):
                conn = env_map["DB_CONNECTION"].lower()
                if "pgsql" in conn or "postgres" in conn:
                    creds["engine"] = "PostgreSQL"
                elif "sqlite" in conn:
                    creds["engine"] = "SQLite"
                else:
                    creds["engine"] = "MariaDB"
        except Exception:
            pass
    return creds


def _ensure_phpmyadmin_signon(tool_dir: str):
    """Ensure phpMyAdmin config.inc.php and crosspanel_signon.php support 1-click auto-login."""
    if not os.path.isdir(tool_dir) or not os.path.isfile(os.path.join(tool_dir, "index.php")):
        return
    cfg_path = os.path.join(tool_dir, "config.inc.php")
    signon_path = os.path.join(tool_dir, "crosspanel_signon.php")
    with open(cfg_path, "w", encoding="utf-8") as f:
        f.write(
            "<?php\n"
            "$cfg['blowfish_secret'] = 'CrossPanelSecretKey_32_Bytes_Long_Key!';\n"
            "$i = 1;\n"
            "$cfg['Servers'][$i]['auth_type'] = 'signon';\n"
            "$cfg['Servers'][$i]['SignonSession'] = 'SignonSession';\n"
            "$cfg['Servers'][$i]['SignonURL'] = '/crosspanel_signon.php';\n"
            "$cfg['Servers'][$i]['host'] = '127.0.0.1';\n"
            "$cfg['Servers'][$i]['port'] = '3306';\n"
            "$cfg['Servers'][$i]['connect_type'] = 'tcp';\n"
            "$cfg['Servers'][$i]['AllowNoPassword'] = true;\n"
            "$cfg['AllowArbitraryServer'] = true;\n"
        )
    with open(signon_path, "w", encoding="utf-8") as f:
        f.write(
            "<?php\n"
            "ini_set('session.use_cookies', '1');\n"
            "session_set_cookie_params(0, '/');\n"
            "session_name('SignonSession');\n"
            "@session_start();\n"
            "\n"
            "if ($_SERVER['REQUEST_METHOD'] === 'POST') {\n"
            "    $_SESSION['PMA_single_signon_user'] = $_POST['user'] ?? 'root';\n"
            "    $_SESSION['PMA_single_signon_password'] = $_POST['password'] ?? '';\n"
            "    $_SESSION['PMA_single_signon_host'] = $_POST['host'] ?? '127.0.0.1';\n"
            "    $_SESSION['PMA_single_signon_port'] = (int)($_POST['port'] ?? 3306);\n"
            "    unset($_SESSION['PMA_single_signon_error_message']);\n"
            "    session_write_close();\n"
            "    header('Cache-Control: no-store, no-cache, must-revalidate');\n"
            "    header('Location: /index.php?server=1&_t=' . time());\n"
            "    exit;\n"
            "}\n"
            "\n"
            "if (!empty($_GET['token'])) {\n"
            "    $tok = preg_replace('/[^a-zA-Z0-9_-]/', '', $_GET['token']);\n"
            "    $file = __DIR__ . '/.crosspanel_signon_' . $tok . '.json';\n"
            "    if (is_file($file)) {\n"
            "        $data = json_decode(file_get_contents($file), true);\n"
            "        @unlink($file);\n"
            "        if (is_array($data)) {\n"
            "            $_SESSION['PMA_single_signon_user'] = !empty($data['user']) ? $data['user'] : 'root';\n"
            "            $_SESSION['PMA_single_signon_password'] = $data['password'] ?? '';\n"
            "            $_SESSION['PMA_single_signon_host'] = !empty($data['host']) ? $data['host'] : '127.0.0.1';\n"
            "            $_SESSION['PMA_single_signon_port'] = !empty($data['port']) ? (int)$data['port'] : 3306;\n"
            "            unset($_SESSION['PMA_single_signon_error_message']);\n"
            "            $db = !empty($data['db']) ? $data['db'] : '';\n"
            "            session_write_close();\n"
            "            $target = '/index.php?server=1' . ($db ? '&db=' . urlencode($db) : '') . '&_t=' . time();\n"
            "            header('Cache-Control: no-store, no-cache, must-revalidate');\n"
            "            header('Location: ' . $target);\n"
            "            exit;\n"
            "        }\n"
            "    }\n"
            "}\n"
            "\n"
            "$err = $_SESSION['PMA_single_signon_error_message'] ?? '';\n"
            "unset($_SESSION['PMA_single_signon_error_message']);\n"
            "session_write_close();\n"
            "?>\n"
            "<!doctype html><html><head><meta charset='utf-8'><title>CrossPanel phpMyAdmin Sign-In</title>"
            "<style>body{font-family:system-ui,sans-serif;background:#0f172a;color:#e2e8f0;display:grid;place-items:center;min-height:100vh;margin:0}"
            ".card{background:#1e293b;border:1px solid #334155;border-radius:12px;padding:24px;width:340px}"
            "input{width:100%;box-sizing:border-box;padding:8px 10px;margin:6px 0 12px;border-radius:6px;border:1px solid #475569;background:#0f172a;color:#fff}"
            "button{width:100%;padding:10px;border:0;border-radius:6px;background:#06b6d4;color:#0f172a;font-weight:700;cursor:pointer}"
            ".err{background:#7f1d1d;color:#fecaca;padding:8px 10px;border-radius:6px;font-size:13px;margin-bottom:12px}</style></head>"
            "<body><div class='card'><h3 style='margin-top:0'>phpMyAdmin Sign-In</h3>"
            "<?php if ($err): ?><div class='err'><?= htmlspecialchars($err) ?></div><?php endif; ?>"
            "<form method='post'>"
            "<label>Host<input name='host' value='127.0.0.1'></label>"
            "<label>Port<input name='port' value='3306'></label>"
            "<label>Username<input name='user' value='root'></label>"
            "<label>Password<input type='password' name='password' placeholder='Leave blank if none'></label>"
            "<button type='submit'>Sign In</button></form></div></body></html>\n"
        )


async def _sub_auto_login_request(db: AsyncSession, user: User, req: AutoLoginRequest) -> AutoLoginRequest:
    """Sub-accounts sign in to one of their own databases, with its own saved login and nothing else."""
    from app.models.settings import Website

    name = (req.database or "").split(" · ", 1)[0].strip()
    if not name and req.site_id is not None:
        site = await db.get(Website, req.site_id)
        allowed = {r.lower() for r in _parse_sub_resources(await _get_sub_account_profile(db, user))}
        if not site or (site.domain or "").lower() not in allowed:
            raise HTTPException(status_code=403, detail="You do not have access to this website.")
        name = str(_extract_website_db_creds(site.root or "").get("database") or "").strip()
        if not name and site.database != "None":
            name = (site.database or "").split(" · ", 1)[0].strip()
    if not name:
        raise HTTPException(status_code=400, detail="Choose one of your databases.")
    await _ensure_sub_database_access(db, user, name)
    row = (await db.execute(select(ManagedDatabase).where(ManagedDatabase.name == name))).scalar_one()
    if is_admin_db_user(row.user) or ("sqlite" not in row.engine.lower() and not row.db_password):
        raise HTTPException(status_code=403, detail="This database has no login of its own. Ask your administrator to add one.")
    return AutoLoginRequest(
        database=name,
        engine=row.engine,
        host=row.host or "127.0.0.1",
        port=row.port or None,
        username=row.user,
        password=row.db_password,
        tool=req.tool,
        return_url=req.return_url,
    )


@router.post("/auto-login")
async def auto_login_database_panel(
    req: AutoLoginRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.models.settings import Website

    if _is_sub_account_user(current_user):
        req = await _sub_auto_login_request(db, current_user, req)

    site_creds: Dict[str, Any] = {}
    if req.site_id is not None:
        site_row = await db.get(Website, req.site_id)
        if site_row:
            if (current_user.role or "").lower() == "subaccount":
                sub_q = await db.execute(select(SubAccount).where(SubAccount.email == current_user.email.lower()))
                sub = sub_q.scalar_one_or_none()
                allowed = set(json.loads(sub.resources or "[]")) if sub else set()
                if site_row.domain not in allowed:
                    raise HTTPException(status_code=403, detail="You do not have access to this website.")
            site_creds = _extract_website_db_creds(site_row.root or "")
            if not req.database and site_row.database and site_row.database != "None":
                site_creds.setdefault("database", site_row.database)

    db_name = (req.database or site_creds.get("database") or "").strip()
    if " · " in db_name:
        parts = db_name.split(" · ", 1)
        db_name = parts[0].strip()
        if not req.engine and len(parts) > 1:
            site_creds.setdefault("engine", parts[1].strip())

    if (current_user.role or "").lower() == "subaccount" and db_name and req.site_id is None:
        sub_q = await db.execute(select(SubAccount).where(SubAccount.email == current_user.email.lower()))
        sub = sub_q.scalar_one_or_none()
        allowed = set(json.loads(sub.resources or "[]")) if sub else set()
        if db_name not in allowed:
            raise HTTPException(status_code=403, detail="You do not have access to this database.")

    db_row = None
    if db_name:
        q = await db.execute(select(ManagedDatabase).where(ManagedDatabase.name == db_name))
        db_row = q.scalar_one_or_none()

    engine_raw = (req.engine or site_creds.get("engine") or (db_row.engine if db_row else "MariaDB")).lower()
    host = req.host or site_creds.get("host") or (db_row.host if db_row else "127.0.0.1") or "127.0.0.1"
    if host == "localhost":
        host = "127.0.0.1"
    username = req.username or site_creds.get("username") or (db_row.user if db_row else ("postgres" if "postgres" in engine_raw else "root"))
    resolved_password = ""
    if req.password is not None and req.password != "":
        resolved_password = req.password
    elif site_creds.get("password"):
        resolved_password = str(site_creds["password"])
    elif db_row and db_row.db_password and (not req.username or req.username == db_row.user):
        resolved_password = str(db_row.db_password)

    # For staff/admin users (never sub-accounts), fall back to saved host engine admin credentials
    # (from Login / SQL Console, Save Admin Credentials, or Create DB) when password is not otherwise set.
    resolved_auth_source = ""
    if db_row and db_row.connection_string and "mongo" in engine_raw:
        try:
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(str(db_row.connection_string)).query)
            if qs.get("authSource"):
                resolved_auth_source = str(qs["authSource"][0]).strip()
        except Exception:
            pass

    if not resolved_password and not _is_sub_account_user(current_user):
        cred_key = (
            "postgresql" if "postgres" in engine_raw
            else ("mariadb" if ("maria" in engine_raw or "mysql" in engine_raw)
            else ("mongodb" if "mongo" in engine_raw
            else ("redis" if "redis" in engine_raw else "")))
        )
        if cred_key:
            saved_entry = _load_db_admin_creds().get(cred_key) or {}
            saved_user = str(saved_entry.get("username") or "").strip()
            saved_pw = str(saved_entry.get("password") or "")
            if saved_pw and (
                username.lower() in ("root", "postgres", "admin", "default", "")
                or (saved_user and username.lower() == saved_user.lower())
            ):
                if saved_user and username.lower() in ("root", "postgres", "admin", "default", ""):
                    username = saved_user
                resolved_password = saved_pw
                if cred_key == "mongodb":
                    resolved_auth_source = "admin"

    # Also check any ManagedDatabase row matching this exact username (for non-root users)
    if not resolved_password and not _is_sub_account_user(current_user) and username and username.lower() not in ("root", "postgres"):
        u_row = (
            await db.execute(
                select(ManagedDatabase)
                .where(ManagedDatabase.user == username, ManagedDatabase.db_password != "")
                .order_by(ManagedDatabase.created_at.desc())
            )
        ).scalars().first()
        if u_row and u_row.db_password:
            resolved_password = str(u_row.db_password)

    resolved_port = (
        req.port
        or site_creds.get("port")
        or (db_row.port if db_row and db_row.port else None)
        or (
            5432 if "postgres" in engine_raw
            else (27017 if "mongo" in engine_raw else (6379 if "redis" in engine_raw else 3306))
        )
    )

    requested_tool = (req.tool or "").strip().lower()
    if requested_tool and requested_tool in DB_TOOL_SPECS:
        preferred = [requested_tool]
    elif "sqlite" in engine_raw:
        preferred = ["adminer"]
    elif "redis" in engine_raw:
        preferred = ["crossdata"]
    elif "mongo" in engine_raw:
        preferred = ["crossdata", "mongo-express"]
    elif "postgres" in engine_raw:
        preferred = ["crossdata", "adminer", "pgadmin"]
    else:
        preferred = ["crossdata", "phpmyadmin", "adminer"]

    chosen_id = preferred[0]
    chosen_info = None
    for tid in preferred:
        info = await _detect_tool(tid)
        is_ready = bool(info.get("running") or info.get("installed") or info.get("external_url"))
        if requested_tool:
            chosen_id = tid
            chosen_info = info
            break
        # Auto-select CrossData only when it is actively running or configured externally (don't block phpMyAdmin if CrossData isn't installed yet)
        if tid == "crossdata":
            if info.get("running") or info.get("external_url"):
                chosen_id = tid
                chosen_info = info
                break
            continue
        if is_ready:
            chosen_id = tid
            chosen_info = info
            break
    if not chosen_info:
        chosen_id = preferred[-1] if not requested_tool else preferred[0]
        chosen_info = await _detect_tool(chosen_id)

    if chosen_id == "crossdata":
        from app.services.crossdata_service import CrossDataService

        if "sqlite" in engine_raw:
            raise HTTPException(
                status_code=400,
                detail="CrossData SSO disables SQLite for security. Use Adminer or SQL Console for SQLite databases.",
            )

        sso_cfg = CrossDataService.get_sso_config()
        ext_url = str(sso_cfg.get("external_url") or "").strip().rstrip("/")
        port = int(chosen_info.get("port") or sso_cfg.get("port") or 4000)

        if not ext_url:
            if not chosen_info["running"]:
                if chosen_info["native_installed"]:
                    start_res = await CrossDataService.start_native(port, cfg=sso_cfg)
                    if not start_res.get("success"):
                        raise HTTPException(status_code=400, detail=start_res.get("message") or "Failed to start CrossData.")
                    chosen_info = await _detect_tool("crossdata")
                elif chosen_info["docker_installed"]:
                    d_res = await DockerService.start_container(DB_TOOL_SPECS["crossdata"]["docker_container"])
                    if not d_res.get("success"):
                        raise HTTPException(status_code=400, detail=d_res.get("message") or "Failed to start CrossData container.")
                    chosen_info = await _detect_tool("crossdata")
                else:
                    raise HTTPException(
                        status_code=400,
                        detail="CrossData (SSO) is not installed yet. Click Install on CrossData in Web Administration Consoles (or configure an external CrossData URL).",
                    )
            req_host = (request.url.hostname or "localhost").strip()
            req_scheme = request.url.scheme or "http"
            base_url = f"{req_scheme}://{req_host}:{port}"
        else:
            base_url = ext_url

        target_is_docker = bool((not ext_url) and chosen_info.get("active_mode") == "docker")
        return_url = (req.return_url or sso_cfg.get("return_url") or "").strip()
        try:
            _, sso_token = CrossDataService.build_sso_launch_payload(
                engine=engine_raw,
                database=db_name,
                host=host,
                port=int(resolved_port),
                username=username,
                password=resolved_password,
                auth_source=resolved_auth_source,
                return_url=return_url,
                target_is_docker=target_is_docker,
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

        return {
            "success": True,
            "tool": DB_TOOL_SPECS["crossdata"]["name"],
            "tool_id": "crossdata",
            "launch_method": "post",
            "url": f"{base_url}/api/sso/launch",
            "sso_token": sso_token,
            "database": db_name,
            "username": username,
            "message": f"CrossData SSO launch ready for {db_name or engine_raw}",
        }

    port = DB_TOOL_SPECS[chosen_id]["default_port"]
    needs_restart = False
    if chosen_id == "phpmyadmin":
        _ensure_phpmyadmin_signon(os.path.join(DB_TOOLS_DIR, "phpmyadmin"))
    if chosen_id in ("phpmyadmin", "adminer") and chosen_info["native_installed"] and os.name == "nt":
        php_bin = _find_php_bin()
        if php_bin:
            php_ini = PackageManagerService.ensure_php_win_extensions(php_bin)
            pid_path = os.path.join(DB_TOOLS_DIR, chosen_id, ".tool.pid")
            if php_ini and os.path.isfile(php_ini) and os.path.isfile(pid_path):
                if os.path.getmtime(php_ini) > os.path.getmtime(pid_path):
                    needs_restart = True
            # Detect orphaned duplicate php.exe processes bound to the same port/dir
            try:
                import psutil

                norm_dir = os.path.normcase(os.path.abspath(os.path.join(DB_TOOLS_DIR, chosen_id)))
                matches = 0
                for proc in psutil.process_iter(["cmdline"]):
                    joined = os.path.normcase(" ".join(str(c) for c in (proc.info.get("cmdline") or [])))
                    if norm_dir in joined or (f":{port}" in joined and "php" in joined):
                        matches += 1
                if matches > 1:
                    needs_restart = True
            except Exception:
                pass
    if not chosen_info["running"] or needs_restart:
        if chosen_info["native_installed"]:
            start_res = await _start_native_tool(chosen_id, port)
            if not start_res.get("success"):
                raise HTTPException(status_code=400, detail=start_res.get("message") or f"Failed to start {DB_TOOL_SPECS[chosen_id]['name']}")
        elif chosen_info["docker_installed"]:
            d_res = await DockerService.start_container(DB_TOOL_SPECS[chosen_id]["docker_container"])
            if not d_res.get("success"):
                raise HTTPException(status_code=400, detail=d_res.get("message") or f"Failed to start {DB_TOOL_SPECS[chosen_id]['name']} container")
        else:
            raise HTTPException(
                status_code=400,
                detail=f"{DB_TOOL_SPECS[chosen_id]['name']} is not installed yet. Install it from Databases → Installation first.",
            )

    if chosen_id == "phpmyadmin":
        import secrets
        tok = secrets.token_hex(12)
        pma_dir = os.path.join(DB_TOOLS_DIR, "phpmyadmin")
        if os.path.isdir(pma_dir):
            with open(os.path.join(pma_dir, f".crosspanel_signon_{tok}.json"), "w", encoding="utf-8") as f:
                json.dump({"user": username, "password": resolved_password, "host": host, "port": resolved_port, "db": db_name}, f)
            url = f"http://127.0.0.1:{port}/crosspanel_signon.php?token={tok}"
        else:
            params = urllib.parse.urlencode({"server": 1, "db": db_name} if db_name else {"server": 1})
            url = f"http://127.0.0.1:{port}/index.php?{params}"
    elif chosen_id == "adminer":
        driver = "pgsql" if "postgres" in engine_raw else ("sqlite" if "sqlite" in engine_raw else "server")
        params = urllib.parse.urlencode({driver: host, "username": username, "db": db_name})
        url = f"http://127.0.0.1:{port}/?{params}"
    else:
        url = f"http://127.0.0.1:{port}"

    return {
        "success": True,
        "tool": DB_TOOL_SPECS[chosen_id]["name"],
        "tool_id": chosen_id,
        "url": url,
        "database": db_name,
        "username": username,
        "message": f"Auto-login URL ready for {DB_TOOL_SPECS[chosen_id]['name']} ({url})",
    }


@router.get("/status")
async def get_database_status(_staff: User = Depends(require_staff)):
    mariadb_info = await os_manager_factory.get_service_status("mariadb")
    mariadb_running = mariadb_info.get("is_active", False) or check_port("127.0.0.1", 3306)
    pma_info = await _detect_tool("phpmyadmin")

    return {
        "engine": "mariadb / postgres",
        "mariadb_status": "running" if mariadb_running else "stopped",
        "mariadb_port": 3306,
        "postgres_port": 5432,
        "phpmyadmin_port": pma_info["port"],
        "phpmyadmin_active": pma_info["running"],
        "auto_password_free_ready": True,
    }


@router.post("/launch-phpmyadmin")
async def launch_phpmyadmin(_staff: User = Depends(require_staff)):
    info = await _detect_tool("phpmyadmin")
    if info["installed"] and info["running"]:
        return {
            "success": True,
            "port": info["port"],
            "url": info["url"],
            "message": f"phpMyAdmin is running on {info['url']}",
        }
    if info["installed"]:
        res = await control_database_tool("phpmyadmin", "start", ToolModeRequest(mode=info["active_mode"], port=info["port"]))
        return {
            "success": res.get("success", False),
            "port": info["port"],
            "url": info["url"],
            "message": res.get("message", "phpMyAdmin started."),
        }
    mode = "docker" if info["docker_available"] else "native"
    res = await install_database_tool("phpmyadmin", ToolInstallRequest(mode=mode, port=info["port"]))
    return {
        "success": res.get("success", False),
        "port": info["port"],
        "url": res.get("url") or info["url"],
        "message": res.get("message", "phpMyAdmin install attempted."),
    }


@router.get("/quick-access")
async def get_quick_access_info(_staff: User = Depends(require_staff)):
    pma_info = await _detect_tool("phpmyadmin")
    return {
        "phpmyadmin_url": pma_info["url"],
        "public_port": pma_info["port"],
        "host": "127.0.0.1",
        "default_user": "root",
        "password_policy": "Supports real DB credentials & arbitrary server login",
    }
