import asyncio
import base64
import json
import os
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import httpx
import psutil
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.settings import CloudConnection, FrpAdminConfig, TunnelConfig
from app.services.docker_service import DockerService
from app.services.package_manager import PackageManagerService

FRP_DATA_DIR = os.path.join(settings.DATA_DIR, "tunnels", "frp")
os.makedirs(FRP_DATA_DIR, exist_ok=True)


def _mask(secret: str) -> str:
    if not secret:
        return ""
    if len(secret) <= 6:
        return "••••••"
    return f"{secret[:3]}••••{secret[-3:]}"


def _sanitize(text: str, secrets_list: Optional[List[str]] = None) -> str:
    out = text or ""
    for s in secrets_list or []:
        if s and len(s) >= 4:
            out = out.replace(s, _mask(s))
    return out


def _format_allow_ports_toml(raw: str) -> str:
    items: List[str] = []
    for part in (raw or "").split(","):
        p = part.strip()
        if not p:
            continue
        if "-" in p:
            segs = p.split("-", 1)
            if segs[0].strip().isdigit() and segs[1].strip().isdigit():
                items.append(f"{{ start = {int(segs[0].strip())}, end = {int(segs[1].strip())} }}")
        elif p.isdigit():
            items.append(f"{{ single = {int(p)} }}")
    if not items:
        return ""
    return "allowPorts = [\n  " + ",\n  ".join(items) + "\n]\n"


class FrpService:
    _frps_procs: Dict[str, asyncio.subprocess.Process] = {}
    _frps_log_tasks: Dict[str, asyncio.Task] = {}

    @classmethod
    def server_toml_path(cls, admin_id: Any) -> str:
        os.makedirs(FRP_DATA_DIR, exist_ok=True)
        return os.path.join(FRP_DATA_DIR, f"frps_{admin_id}.toml")

    @classmethod
    def server_log_path(cls, admin_id: Any) -> str:
        os.makedirs(FRP_DATA_DIR, exist_ok=True)
        return os.path.join(FRP_DATA_DIR, f"frps_{admin_id}.log")

    @classmethod
    def client_toml_path(cls, tunnel_id: Any) -> str:
        os.makedirs(FRP_DATA_DIR, exist_ok=True)
        return os.path.join(FRP_DATA_DIR, f"frpc_{tunnel_id}.toml")

    @classmethod
    def append_server_log(cls, admin_id: Any, message: str, secrets_list: Optional[List[str]] = None) -> None:
        ts = datetime.utcnow().strftime("%H:%M:%S")
        safe = _sanitize((message or "").rstrip("\n"), secrets_list)
        try:
            with open(cls.server_log_path(admin_id), "a", encoding="utf-8", errors="ignore") as f:
                for line in safe.splitlines() or [""]:
                    f.write(f"[{ts}] {line}\n")
        except Exception:
            pass

    @classmethod
    def clear_server_log(cls, admin_id: Any) -> None:
        try:
            with open(cls.server_log_path(admin_id), "w", encoding="utf-8") as f:
                f.write("")
        except Exception:
            pass

    @classmethod
    def read_server_logs(cls, admin_id: Any, tail: int = 200) -> str:
        path = cls.server_log_path(admin_id)
        if not os.path.isfile(path):
            return ""
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                lines = f.readlines()
            return "".join(lines[-tail:])
        except Exception:
            return ""

    @classmethod
    def generate_frps_toml(cls, admin: FrpAdminConfig) -> str:
        if admin.custom_toml and admin.custom_toml.strip():
            return admin.custom_toml.strip() + "\n"

        bind_addr = (admin.server_addr or "0.0.0.0").strip() or "0.0.0.0"
        if bind_addr not in ("0.0.0.0", "127.0.0.1", "::"):
            # Listen on all interfaces if a public hostname/IP was recorded as client-facing addr
            bind_addr = "0.0.0.0"

        lines = [
            f'bindAddr = "{bind_addr}"',
            f"bindPort = {int(admin.bind_port or 7000)}",
        ]
        if admin.vhost_http_port and int(admin.vhost_http_port) > 0:
            lines.append(f"vhostHTTPPort = {int(admin.vhost_http_port)}")
        if admin.vhost_https_port and int(admin.vhost_https_port) > 0:
            lines.append(f"vhostHTTPSPort = {int(admin.vhost_https_port)}")
        if admin.subdomain_host and admin.subdomain_host.strip():
            lines.append(f'subDomainHost = "{admin.subdomain_host.strip()}"')

        if admin.auth_token and admin.auth_token.strip():
            lines.extend([
                "",
                'auth.method = "token"',
                f'auth.token = "{admin.auth_token.strip()}"',
            ])

        dash_port = int(admin.dashboard_port or 7500)
        if dash_port > 0:
            web_addr = "0.0.0.0" if (admin.execution_mode or "native") == "docker" else "127.0.0.1"
            lines.extend([
                "",
                f'webServer.addr = "{web_addr}"',
                f"webServer.port = {dash_port}",
                f'webServer.user = "{(admin.dashboard_user or "admin").strip()}"',
                f'webServer.password = "{(admin.dashboard_password or "admin").strip()}"',
            ])

        allow_ports_block = _format_allow_ports_toml(admin.allow_ports or "")
        if allow_ports_block:
            lines.extend(["", allow_ports_block.rstrip()])

        return "\n".join(lines) + "\n"

    @classmethod
    async def resolve_client_server_params(
        cls,
        db: AsyncSession,
        rec: TunnelConfig,
    ) -> Tuple[str, int, str, Dict[str, Any]]:
        """Resolve serverAddr, serverPort, authToken, and extra hints from linked Admin/Cloud Connect or Manual config."""
        meta_hints: Dict[str, Any] = {
            "vhost_http_port": 0,
            "vhost_https_port": 0,
            "subdomain_host": "",
        }
        c_mode = (rec.connect_mode or "manual").lower()

        if c_mode == "auto_cloud":
            if rec.frp_admin_id:
                admin = await db.get(FrpAdminConfig, rec.frp_admin_id)
                if admin:
                    addr = (admin.server_addr or "127.0.0.1").strip()
                    if addr in ("0.0.0.0", "::", ""):
                        addr = "127.0.0.1"
                    meta_hints["vhost_http_port"] = int(admin.vhost_http_port or 0)
                    meta_hints["vhost_https_port"] = int(admin.vhost_https_port or 0)
                    meta_hints["subdomain_host"] = admin.subdomain_host or ""
                    return (
                        addr,
                        int(admin.bind_port or 7000),
                        (rec.auth_token or admin.auth_token or "").strip(),
                        meta_hints,
                    )

            if rec.cloud_connection_id:
                conn = await db.get(CloudConnection, rec.cloud_connection_id)
                if conn:
                    try:
                        cmeta = json.loads(conn.meta_json or "{}")
                    except Exception:
                        cmeta = {}
                    from urllib.parse import urlparse
                    parsed = urlparse(conn.base_url or "")
                    srv_addr = str(cmeta.get("server_addr") or rec.frp_server_addr or parsed.hostname or "127.0.0.1").strip()
                    srv_port = int(cmeta.get("bind_port") or rec.frp_server_port or 7000)
                    tok = str(rec.auth_token or cmeta.get("frp_token") or "").strip()

                    # Probe remote frps Admin API /api/serverinfo if reachable to enrich bindPort & vhost ports
                    try:
                        from app.controllers.cloud_controller import _cloud_http
                        info_res = await _cloud_http(conn, "GET", "/api/serverinfo", timeout=5.0)
                        if info_res.get("ok") and isinstance(info_res.get("data"), dict):
                            sdata = info_res["data"]
                            if sdata.get("bindPort"):
                                srv_port = int(sdata["bindPort"])
                            meta_hints["vhost_http_port"] = int(sdata.get("vhostHTTPPort") or 0)
                            meta_hints["vhost_https_port"] = int(sdata.get("vhostHTTPSPort") or 0)
                            meta_hints["subdomain_host"] = str(sdata.get("subdomainHost") or "")
                    except Exception:
                        pass
                    return srv_addr, srv_port, tok, meta_hints

        addr = (rec.frp_server_addr or "127.0.0.1").strip()
        port = int(rec.frp_server_port or 7000)
        tok = (rec.auth_token or "").strip()
        return addr, port, tok, meta_hints

    @classmethod
    def build_frpc_toml(
        cls,
        rec: TunnelConfig,
        server_addr: str,
        server_port: int,
        auth_token: str,
    ) -> str:
        if rec.frp_custom_toml and rec.frp_custom_toml.strip():
            return rec.frp_custom_toml.strip() + "\n"

        proto = (rec.frp_protocol or "http").strip().lower()
        if proto not in ("tcp", "udp", "http", "https", "stcp", "xtcp"):
            proto = "http"

        proxy_name = re.sub(r"[^a-zA-Z0-9_.-]+", "-", (rec.name or rec.custom_domain or f"proxy-{rec.id}").strip()).strip("-") or f"proxy-{rec.id}"
        local_ip = (rec.local_host or "127.0.0.1").strip() or "127.0.0.1"
        if (rec.execution_mode or "native") == "docker" and local_ip in ("127.0.0.1", "localhost"):
            local_ip = "host.docker.internal"

        lines = [
            f'serverAddr = "{server_addr}"',
            f"serverPort = {int(server_port or 7000)}",
        ]
        if auth_token:
            lines.extend([
                "",
                'auth.method = "token"',
                f'auth.token = "{auth_token}"',
            ])
        if rec.frp_web_port and int(rec.frp_web_port) > 0:
            lines.extend([
                "",
                'webServer.addr = "127.0.0.1"',
                f"webServer.port = {int(rec.frp_web_port)}",
            ])

        lines.extend([
            "",
            "[[proxies]]",
            f'name = "{proxy_name}"',
            f'type = "{proto}"',
            f'localIP = "{local_ip}"',
            f"localPort = {int(rec.local_port or 8000)}",
        ])

        use_enc = True if rec.frp_use_encryption is None else bool(rec.frp_use_encryption)
        use_cmp = True if rec.frp_use_compression is None else bool(rec.frp_use_compression)
        lines.append(f"transport.useEncryption = {'true' if use_enc else 'false'}")
        lines.append(f"transport.useCompression = {'true' if use_cmp else 'false'}")

        if proto in ("tcp", "udp"):
            rport = int(rec.frp_remote_port or rec.local_port or 6000)
            lines.append(f"remotePort = {rport}")
        elif proto in ("http", "https"):
            if rec.custom_domain and rec.custom_domain.strip():
                lines.append(f'customDomains = ["{rec.custom_domain.strip().lower()}"]')
            if rec.frp_subdomain and rec.frp_subdomain.strip():
                lines.append(f'subdomain = "{rec.frp_subdomain.strip().lower()}"')
            if not (rec.custom_domain and rec.custom_domain.strip()) and not (rec.frp_subdomain and rec.frp_subdomain.strip()):
                lines.append(f'subdomain = "{proxy_name.lower()}"')
        elif proto in ("stcp", "xtcp"):
            lines.append(f'secretKey = "{(rec.frp_secret_key or auth_token or "crosspanel-stcp").strip()}"')

        return "\n".join(lines) + "\n"

    @classmethod
    def compute_frp_remote_url(
        cls,
        rec: TunnelConfig,
        server_addr: str,
        server_port: int,
        hints: Dict[str, Any],
    ) -> str:
        proto = (rec.frp_protocol or "http").strip().lower()
        if proto in ("tcp", "udp"):
            rport = int(rec.frp_remote_port or rec.local_port or 6000)
            return f"{proto}://{server_addr}:{rport}"
        if proto in ("http", "https"):
            host = (rec.custom_domain or "").strip().lower()
            if not host and rec.frp_subdomain and hints.get("subdomain_host"):
                host = f"{rec.frp_subdomain.strip().lower()}.{hints['subdomain_host']}"
            if not host:
                host = server_addr
            vhost_port = int(hints.get("vhost_https_port" if proto == "https" else "vhost_http_port") or 0)
            default_p = 443 if proto == "https" else 80
            port_suffix = f":{vhost_port}" if vhost_port and vhost_port != default_p else ""
            return f"{proto}://{host}{port_suffix}"
        return f"{proto}://{server_addr}:{server_port}/{rec.name}"

    @classmethod
    def generate_frpc_snippet_for_admin(cls, admin: FrpAdminConfig) -> str:
        addr = (admin.server_addr or "YOUR_SERVER_IP").strip()
        if addr in ("0.0.0.0", "::", ""):
            addr = "YOUR_SERVER_IP"
        lines = [
            f'serverAddr = "{addr}"',
            f"serverPort = {int(admin.bind_port or 7000)}",
        ]
        if admin.auth_token:
            lines.extend(['auth.method = "token"', f'auth.token = "{admin.auth_token}"'])
        lines.extend([
            "",
            "[[proxies]]",
            'name = "my-service"',
            'type = "tcp" # or http / https / udp / stcp',
            'localIP = "127.0.0.1"',
            "localPort = 8000",
            "remotePort = 6000",
        ])
        return "\n".join(lines)

    @classmethod
    async def inspect_frps_admin(
        cls,
        admin: FrpAdminConfig,
        cloud_conn: Optional[CloudConnection] = None,
    ) -> Dict[str, Any]:
        """Query live frps Admin Dashboard API (/api/serverinfo + /api/proxy/*)."""
        base_url = ""
        headers: Dict[str, str] = {"Accept": "application/json"}

        if admin.connect_mode == "auto_cloud" and cloud_conn is not None:
            from app.controllers.cloud_controller import _cloud_http
            s_res = await _cloud_http(cloud_conn, "GET", "/api/serverinfo", timeout=6.0)
            if not s_res.get("ok"):
                from app.controllers.cloud_controller import _extract_api_error
                return {
                    "reachable": False,
                    "error": _extract_api_error(s_res, "FRP Admin API"),
                    "server_info": None,
                    "proxies": [],
                    "client_toml_template": cls.generate_frpc_snippet_for_admin(admin),
                }
            s_info = s_res.get("data") if isinstance(s_res.get("data"), dict) else {}
            proxies: List[Dict[str, Any]] = []
            for ptype in ("tcp", "udp", "http", "https", "stcp", "xtcp"):
                pr_res = await _cloud_http(cloud_conn, "GET", f"/api/proxy/{ptype}", timeout=5.0)
                if pr_res.get("ok") and isinstance(pr_res.get("data"), dict):
                    for item in pr_res["data"].get("proxies", []) or []:
                        proxies.append({**item, "proxy_type": ptype})
            return {
                "reachable": True,
                "error": "",
                "server_info": s_info,
                "proxies": proxies,
                "client_toml_template": cls.generate_frpc_snippet_for_admin(admin),
            }

        if (admin.role or "local") == "remote" and admin.dashboard_url:
            base_url = admin.dashboard_url.strip().rstrip("/")
        else:
            port = int(admin.dashboard_port or 7500)
            base_url = f"http://127.0.0.1:{port}"

        user = (admin.dashboard_user or "").strip()
        pwd = (admin.dashboard_password or "").strip()
        if user or pwd:
            b64 = base64.b64encode(f"{user}:{pwd}".encode("utf-8")).decode("ascii")
            headers["Authorization"] = f"Basic {b64}"

        try:
            async with httpx.AsyncClient(timeout=5.0, follow_redirects=True) as client:
                r_info = await client.get(f"{base_url}/api/serverinfo", headers=headers)
                if r_info.status_code >= 400:
                    return {
                        "reachable": False,
                        "error": f"HTTP {r_info.status_code} from {base_url}/api/serverinfo",
                        "server_info": None,
                        "proxies": [],
                        "client_toml_template": cls.generate_frpc_snippet_for_admin(admin),
                    }
                s_info = r_info.json() if r_info.text else {}
                proxies = []
                for ptype in ("tcp", "udp", "http", "https", "stcp", "xtcp"):
                    try:
                        rp = await client.get(f"{base_url}/api/proxy/{ptype}", headers=headers)
                        if rp.status_code == 200:
                            for item in (rp.json() or {}).get("proxies", []) or []:
                                proxies.append({**item, "proxy_type": ptype})
                    except Exception:
                        pass
                return {
                    "reachable": True,
                    "error": "",
                    "server_info": s_info,
                    "proxies": proxies,
                    "client_toml_template": cls.generate_frpc_snippet_for_admin(admin),
                }
        except Exception as exc:
            return {
                "reachable": False,
                "error": str(exc),
                "server_info": None,
                "proxies": [],
                "client_toml_template": cls.generate_frpc_snippet_for_admin(admin),
            }

    @classmethod
    async def clear_offline_proxies(
        cls,
        admin: FrpAdminConfig,
        cloud_conn: Optional[CloudConnection] = None,
    ) -> Dict[str, Any]:
        if admin.connect_mode == "auto_cloud" and cloud_conn is not None:
            from app.controllers.cloud_controller import _cloud_http, _extract_api_error
            res = await _cloud_http(cloud_conn, "DELETE", "/api/proxies?status=offline", timeout=5.0)
            if not res.get("ok"):
                return {"success": False, "message": _extract_api_error(res, "Clear offline proxies")}
            return {"success": True, "message": "Cleared offline proxies on FRP Server."}

        base_url = (
            admin.dashboard_url.strip().rstrip("/")
            if (admin.role or "local") == "remote" and admin.dashboard_url
            else f"http://127.0.0.1:{int(admin.dashboard_port or 7500)}"
        )
        headers: Dict[str, str] = {"Accept": "application/json"}
        user = (admin.dashboard_user or "").strip()
        pwd = (admin.dashboard_password or "").strip()
        if user or pwd:
            b64 = base64.b64encode(f"{user}:{pwd}".encode("utf-8")).decode("ascii")
            headers["Authorization"] = f"Basic {b64}"

        try:
            async with httpx.AsyncClient(timeout=5.0, follow_redirects=True) as client:
                r = await client.delete(f"{base_url}/api/proxies?status=offline", headers=headers)
                if r.status_code >= 400:
                    return {"success": False, "message": f"HTTP {r.status_code}: {r.text[:120]}"}
                return {"success": True, "message": "Cleared offline proxies on FRP Server."}
        except Exception as exc:
            return {"success": False, "message": str(exc)}

    @classmethod
    async def _pump_server_stream(
        cls,
        admin_id: str,
        stream: asyncio.StreamReader,
        secrets_list: List[str],
    ) -> None:
        try:
            while True:
                raw = await stream.readline()
                if not raw:
                    break
                line = raw.decode("utf-8", errors="ignore").rstrip("\r\n")
                cls.append_server_log(admin_id, line, secrets_list)
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            cls.append_server_log(admin_id, f"[stream error] {exc}")

    @classmethod
    async def launch_frps_admin(
        cls,
        db: AsyncSession,
        admin: FrpAdminConfig,
    ) -> Dict[str, Any]:
        from app.services.tunnel_service import TunnelProvisionError

        admin_key = str(admin.id)
        await cls.stop_frps_admin(admin_key, pid=admin.pid, execution_mode=admin.execution_mode or "native")
        cls.clear_server_log(admin_key)

        role = (admin.role or "local").lower()
        c_mode = (admin.connect_mode or "manual").lower()
        cloud_conn: Optional[CloudConnection] = None

        if c_mode == "auto_cloud":
            if not admin.cloud_connection_id:
                raise TunnelProvisionError("Select an FRP Cloud Connect profile for Auto Cloud Connect mode.", status_code=400)
            cloud_conn = await db.get(CloudConnection, admin.cloud_connection_id)
            if not cloud_conn:
                raise TunnelProvisionError("Linked FRP Cloud Connect profile not found.", status_code=404)

        if role == "remote":
            cls.append_server_log(admin_key, f"Connecting to remote frps Admin '{admin.name}'...")
            inspect_res = await cls.inspect_frps_admin(admin, cloud_conn=cloud_conn)
            if not inspect_res.get("reachable"):
                err_msg = inspect_res.get("error") or "Unable to reach remote frps Admin API"
                cls.append_server_log(admin_key, f"ERROR: {err_msg}")
                raise TunnelProvisionError(err_msg, status_code=502)

            s_info = inspect_res.get("server_info") or {}
            if s_info.get("bindPort"):
                admin.bind_port = int(s_info["bindPort"])
            if s_info.get("vhostHTTPPort") is not None:
                admin.vhost_http_port = int(s_info["vhostHTTPPort"])
            if s_info.get("vhostHTTPSPort") is not None:
                admin.vhost_https_port = int(s_info["vhostHTTPSPort"])
            if s_info.get("subdomainHost"):
                admin.subdomain_host = str(s_info["subdomainHost"])
            if c_mode == "auto_cloud" and cloud_conn:
                try:
                    cmeta = json.loads(cloud_conn.meta_json or "{}")
                except Exception:
                    cmeta = {}
                if cmeta.get("server_addr") and not admin.server_addr:
                    admin.server_addr = str(cmeta["server_addr"])
                if cmeta.get("frp_token") and not admin.auth_token:
                    admin.auth_token = str(cmeta["frp_token"])

            admin.status = "active"
            admin.last_error = ""
            admin.pid = None
            await db.commit()
            await db.refresh(admin)
            cls.append_server_log(admin_key, f"Connected to remote frps v{s_info.get('version', 'unknown')} (bindPort {admin.bind_port})")
            return cls.serialize_admin(admin)

        # Local hosted frps daemon
        toml_text = cls.generate_frps_toml(admin)
        toml_path = cls.server_toml_path(admin.id)
        with open(toml_path, "w", encoding="utf-8") as f:
            f.write(toml_text)

        exec_mode = (admin.execution_mode or "native").lower()
        secrets_list = [admin.auth_token or "", admin.dashboard_password or ""]
        cls.append_server_log(admin_key, f"Starting local frps server '{admin.name}' ({exec_mode}) on :{admin.bind_port}...")

        pid: Optional[int] = None
        if exec_mode == "docker":
            docker_bin = DockerService.resolve_docker_bin()
            if not docker_bin or not await DockerService.is_docker_running():
                raise TunnelProvisionError("Docker execution selected, but Docker daemon is not running.", status_code=400)
            cname = f"crosspanel_frps_{admin.id}"
            await cls._stop_docker(cname)
            cmd = [
                docker_bin, "run", "-d", "--name", cname,
                "-p", f"{int(admin.bind_port or 7000)}:{int(admin.bind_port or 7000)}",
                "-v", f"{toml_path}:/etc/frp/frps.toml:ro",
            ]
            if admin.dashboard_port and int(admin.dashboard_port) > 0:
                cmd.extend(["-p", f"127.0.0.1:{int(admin.dashboard_port)}:{int(admin.dashboard_port)}"])
            if admin.vhost_http_port and int(admin.vhost_http_port) > 0:
                cmd.extend(["-p", f"{int(admin.vhost_http_port)}:{int(admin.vhost_http_port)}"])
            if admin.vhost_https_port and int(admin.vhost_https_port) > 0:
                cmd.extend(["-p", f"{int(admin.vhost_https_port)}:{int(admin.vhost_https_port)}"])
            cmd.extend(["snowdreamtech/frps:latest", "-c", "/etc/frp/frps.toml"])
            proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            out, err = await asyncio.wait_for(proc.communicate(), timeout=20.0)
            if proc.returncode != 0:
                err_txt = (err or out).decode("utf-8", errors="ignore").strip()
                cls.append_server_log(admin_key, f"Docker error: {err_txt}", secrets_list)
                raise TunnelProvisionError(f"Failed to start frps Docker container: {err_txt}", status_code=500)
        else:
            bin_path = PackageManagerService.find_binary(["frps", "frps.exe"])
            if not bin_path:
                raise TunnelProvisionError(
                    "'frps' server binary is not installed. Install FRP Server (frps) from the Installation tab or choose Docker.",
                    status_code=400,
                )
            proc = await asyncio.create_subprocess_exec(
                bin_path, "-c", toml_path,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            pid = proc.pid
            cls._frps_procs[admin_key] = proc
            if proc.stdout:
                cls._frps_log_tasks[admin_key] = asyncio.create_task(
                    cls._pump_server_stream(admin_key, proc.stdout, secrets_list)
                )
            await asyncio.sleep(1.0)
            if proc.returncode is not None and proc.returncode != 0:
                tail = cls.read_server_logs(admin_key, tail=25)
                raise TunnelProvisionError(
                    f"frps exited unexpectedly (code {proc.returncode}).\n{tail}",
                    status_code=400,
                )

        admin.status = "active"
        admin.pid = pid
        admin.last_error = ""
        await db.commit()
        await db.refresh(admin)
        cls.append_server_log(admin_key, f"frps online (bindPort={admin.bind_port}, dashboardPort={admin.dashboard_port})")
        return cls.serialize_admin(admin)

    @classmethod
    async def stop_frps_admin(cls, admin_key: str, pid: Optional[int] = None, execution_mode: str = "native") -> None:
        task = cls._frps_log_tasks.pop(admin_key, None)
        if task and not task.done():
            task.cancel()
        proc = cls._frps_procs.pop(admin_key, None)
        if proc and proc.returncode is None:
            try:
                proc.terminate()
                await asyncio.wait_for(proc.wait(), timeout=3.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        if pid and psutil.pid_exists(pid):
            try:
                p = psutil.Process(pid)
                p.terminate()
            except Exception:
                pass
        if execution_mode == "docker":
            await cls._stop_docker(f"crosspanel_frps_{admin_key}")

    @classmethod
    async def _stop_docker(cls, cname: str) -> None:
        docker_bin = DockerService.resolve_docker_bin()
        if not docker_bin:
            return
        try:
            proc = await asyncio.create_subprocess_exec(
                docker_bin, "rm", "-f", cname,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            await asyncio.wait_for(proc.communicate(), timeout=8.0)
        except Exception:
            pass

    @classmethod
    async def sync_admins_runtime(cls, db: AsyncSession, rows: List[FrpAdminConfig]) -> None:
        changed = False
        for adm in rows:
            if (adm.role or "local") != "local":
                continue
            if adm.status == "active":
                key = str(adm.id)
                if (adm.execution_mode or "native").lower() == "docker":
                    from app.services.tunnel_service import TunnelService
                    alive = await TunnelService.is_container_running(f"crosspanel_frps_{adm.id}")
                else:
                    proc = cls._frps_procs.get(key)
                    if proc is not None:
                        alive = proc.returncode is None
                        if not alive and proc.returncode != 0:
                            adm.status = "error"
                            adm.last_error = f"frps exited with code {proc.returncode}"
                            adm.pid = None
                            changed = True
                            continue
                    elif adm.pid:
                        from app.services.tunnel_service import TunnelService
                        alive = TunnelService.is_pid_alive(adm.pid)
                    else:
                        alive = False
                if not alive:
                    adm.status = "inactive"
                    adm.pid = None
                    changed = True
        if changed:
            await db.commit()

    @classmethod
    async def launch_frpc_tunnel(
        cls,
        db: AsyncSession,
        rec: TunnelConfig,
    ) -> Dict[str, Any]:
        from app.services.tunnel_service import TunnelProvisionError, TunnelService

        tunnel_key = str(rec.id)
        server_addr, server_port, auth_token, hints = await cls.resolve_client_server_params(db, rec)
        if not server_addr:
            raise TunnelProvisionError("FRP Server address (serverAddr) is required.", status_code=400)

        rec.frp_server_addr = server_addr
        rec.frp_server_port = int(server_port or 7000)

        toml_text = cls.build_frpc_toml(rec, server_addr, server_port, auth_token)
        toml_path = cls.client_toml_path(rec.id)
        with open(toml_path, "w", encoding="utf-8") as f:
            f.write(toml_text)

        secrets_mask = [auth_token, rec.frp_secret_key or ""]
        exec_mode = (rec.execution_mode or "native").lower()
        TunnelService.append_log(
            tunnel_key,
            f"Generated frpc config -> {server_addr}:{server_port} (proto={rec.frp_protocol or 'http'})",
            secrets_mask,
        )

        pid: Optional[int] = None
        if exec_mode == "docker":
            docker_bin = DockerService.resolve_docker_bin()
            if not docker_bin or not await DockerService.is_docker_running():
                raise TunnelProvisionError("Docker execution selected, but Docker daemon is not running.", status_code=400)
            cname = f"crosspanel_tunnel_{rec.id}"
            await TunnelService._stop_docker_container(cname)
            cmd = [
                docker_bin, "run", "-d", "--name", cname,
                "--add-host=host.docker.internal:host-gateway",
                "-v", f"{toml_path}:/etc/frp/frpc.toml:ro",
                "snowdreamtech/frpc:latest", "-c", "/etc/frp/frpc.toml",
            ]
            proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            out, err = await asyncio.wait_for(proc.communicate(), timeout=20.0)
            if proc.returncode != 0:
                err_txt = (err or out).decode("utf-8", errors="ignore").strip()
                TunnelService.append_log(tunnel_key, f"Docker error: {err_txt}", secrets_mask)
                raise TunnelProvisionError(f"Failed to start frpc Docker container: {err_txt}", status_code=500)
        else:
            bin_path = PackageManagerService.find_binary(["frpc", "frpc.exe"])
            if not bin_path:
                raise TunnelProvisionError(
                    "'frpc' client binary is not installed. Install FRP Client (frpc) from the Installation tab or choose Docker.",
                    status_code=400,
                )
            proc = await asyncio.create_subprocess_exec(
                bin_path, "-c", toml_path,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            pid = proc.pid
            TunnelService._active_procs[tunnel_key] = proc
            if proc.stdout:
                TunnelService._log_tasks[tunnel_key] = asyncio.create_task(
                    TunnelService._pump_stream(tunnel_key, proc.stdout, secrets_mask)
                )
            await asyncio.sleep(1.2)
            if proc.returncode is not None and proc.returncode != 0:
                tail = TunnelService.read_logs(tunnel_key, tail=25)
                raise TunnelProvisionError(
                    f"frpc exited unexpectedly (code {proc.returncode}). Check server address, port, and auth token.\n{tail}",
                    status_code=400,
                )

        remote_url = cls.compute_frp_remote_url(rec, server_addr, server_port, hints)
        rec.remote_url = remote_url
        rec.pid = pid
        rec.status = "active"
        rec.last_error = ""
        await db.commit()
        await db.refresh(rec)

        TunnelService.append_log(tunnel_key, f"FRP client online: {remote_url} -> {rec.local_host}:{rec.local_port}")
        c_map = {rec.cloud_connection_id: await db.get(CloudConnection, rec.cloud_connection_id)} if rec.cloud_connection_id else None
        a_map = {rec.frp_admin_id: await db.get(FrpAdminConfig, rec.frp_admin_id)} if rec.frp_admin_id else None
        info = TunnelService.serialize_tunnel(rec, conn_map=c_map, frp_admin_map=a_map)
        TunnelService._active_tunnels[tunnel_key] = info
        return info

    @classmethod
    def serialize_admin(
        cls,
        adm: FrpAdminConfig,
        conn_map: Optional[Dict[int, CloudConnection]] = None,
    ) -> Dict[str, Any]:
        conn_obj = conn_map.get(adm.cloud_connection_id) if (conn_map and adm.cloud_connection_id) else None
        running = (adm.status or "inactive") in ("active", "running")
        return {
            "id": adm.id,
            "name": adm.name,
            "role": adm.role or "local",
            "connect_mode": adm.connect_mode or "manual",
            "cloud_connection_id": adm.cloud_connection_id,
            "cloud_connection_name": conn_obj.name if conn_obj else None,
            "server_addr": adm.server_addr or "0.0.0.0",
            "bind_port": int(adm.bind_port or 7000),
            "vhost_http_port": int(adm.vhost_http_port or 0),
            "vhost_https_port": int(adm.vhost_https_port or 0),
            "subdomain_host": adm.subdomain_host or "",
            "allow_ports": adm.allow_ports or "",
            "has_auth_token": bool(adm.auth_token),
            "masked_auth_token": _mask(adm.auth_token or ""),
            "dashboard_url": adm.dashboard_url or "",
            "dashboard_port": int(adm.dashboard_port or 7500),
            "dashboard_user": adm.dashboard_user or "admin",
            "has_dashboard_password": bool(adm.dashboard_password),
            "execution_mode": adm.execution_mode or "native",
            "custom_toml": adm.custom_toml or "",
            "generated_toml": cls.generate_frps_toml(adm),
            "client_snippet": cls.generate_frpc_snippet_for_admin(adm),
            "status": adm.status or "inactive",
            "running": running,
            "pid": adm.pid,
            "last_error": adm.last_error or "",
            "created_at": adm.created_at.isoformat() if adm.created_at else None,
        }
