import asyncio
import glob
import os
import re
import shutil
import subprocess
from typing import Dict, Any, List, Optional


class WindowsCommands:
    # Service name mapping on Windows (Windows Services)
    SERVICE_MAP = {
        "nginx": ["nginx"],
        "apache": ["Apache2.4", "httpd", "apache2"],
        "php-fpm": ["php-cgi", "php"],
        "mariadb": ["mariadb", "mysql", "MySQL80", "MySQL57"],
        "mysql": ["mysql", "MySQL80", "MySQL57", "mariadb"],
        "docker": ["com.docker.service", "docker"],
        "redis": ["redis", "Redis"],
        "memcached": ["memcached"],
        "supervisor": ["supervisord", "supervisor"],
        "postgresql": ["postgresql-x64-18", "postgresql-x64-17", "postgresql-x64-16", "postgresql-x64-15", "postgresql-x64-14", "postgresql"],
    }

    # Running daemon executable names (without .exe)
    PROCESS_MAP = {
        "nginx": ["nginx"],
        "apache": ["httpd"],
        "php-fpm": ["php-cgi"],
        "mariadb": ["mariadbd", "mysqld"],
        "mysql": ["mysqld", "mariadbd"],
        "redis": ["redis-server"],
        "memcached": ["memcached"],
        "supervisor": ["supervisord"],
        "postgresql": ["postgres"],
        "docker": ["com.docker.backend", "dockerd", "Docker Desktop"],
    }

    # Common local binary search patterns (portable dir checked automatically via PackageManagerService)
    BINARY_CANDIDATES = {
        "nginx": [r"C:\laragon\bin\nginx\*\nginx.exe", r"C:\nginx*\nginx.exe"],
        "apache": [r"C:\laragon\bin\apache\*\bin\httpd.exe", r"C:\Apache24\bin\httpd.exe", r"C:\Apache*\bin\httpd.exe"],
        "redis": [r"C:\laragon\bin\redis\*\redis-server.exe", r"C:\Program Files\Redis\redis-server.exe"],
        "mariadb": [
            r"C:\laragon\bin\mariadb\*\bin\mysqld.exe",
            r"C:\laragon\bin\mysql\*\bin\mysqld.exe",
            r"C:\Program Files\MariaDB*\bin\mariadbd.exe",
            r"C:\Program Files\MariaDB*\bin\mysqld.exe",
        ],
        "mysql": [r"C:\laragon\bin\mysql\*\bin\mysqld.exe", r"C:\Program Files\MySQL\MySQL Server *\bin\mysqld.exe"],
        "php-fpm": [r"C:\laragon\bin\php\*\php-cgi.exe", r"C:\php*\php-cgi.exe", r"C:\tools\php*\php-cgi.exe"],
        "memcached": [r"C:\memcached\memcached.exe", r"C:\Program Files\memcached\memcached.exe"],
        "supervisor": [],
        "postgresql": [r"C:\laragon\bin\postgresql\*\bin\postgres.exe", r"C:\Program Files\PostgreSQL\*\bin\postgres.exe"],
        "docker": [r"C:\Program Files\Docker\Docker\resources\bin\docker.exe"],
    }

    _DAEMON_EXES = {
        "nginx": ["nginx.exe"],
        "apache": ["httpd.exe"],
        "php-fpm": ["php-cgi.exe", "php.exe"],
        "mariadb": ["mariadbd.exe", "mysqld.exe"],
        "mysql": ["mysqld.exe", "mariadbd.exe"],
        "postgresql": ["pg_ctl.exe", "postgres.exe"],
        "redis": ["redis-server.exe"],
        "memcached": ["memcached.exe"],
        "supervisor": ["supervisord.exe"],
        "docker": ["Docker Desktop.exe", "dockerd.exe"],
    }

    @classmethod
    def find_binary(cls, service_name: str) -> Optional[str]:
        from app.services.package_manager import PackageManagerService

        key = service_name.lower()
        daemon_names = cls._DAEMON_EXES.get(key, [f"{key}.exe", key])
        patterns = cls.BINARY_CANDIDATES.get(key, [])
        hit = PackageManagerService.find_binary(daemon_names, win_globs=patterns, service_key=key)
        if hit:
            return hit
        which_hit = shutil.which(service_name)
        if which_hit:
            return which_hit
        for pattern in patterns:
            matches = glob.glob(pattern)
            if matches:
                return matches[0]
        return None

    @classmethod
    async def run_powershell(cls, cmd: str, timeout: float = 10.0) -> Dict[str, Any]:
        ps_args = ["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd]
        try:
            proc = await asyncio.create_subprocess_exec(
                *ps_args,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
            return {
                "success": proc.returncode == 0,
                "stdout": stdout.decode("utf-8", errors="ignore").strip(),
                "stderr": stderr.decode("utf-8", errors="ignore").strip(),
                "exit_code": proc.returncode,
            }
        except NotImplementedError:
            def _run_sync() -> Dict[str, Any]:
                creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
                try:
                    cp = subprocess.run(
                        ps_args,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        timeout=timeout,
                        creationflags=creationflags,
                    )
                    return {
                        "success": cp.returncode == 0,
                        "stdout": (cp.stdout or b"").decode("utf-8", errors="ignore").strip(),
                        "stderr": (cp.stderr or b"").decode("utf-8", errors="ignore").strip(),
                        "exit_code": cp.returncode,
                    }
                except subprocess.TimeoutExpired:
                    return {"success": False, "stdout": "", "stderr": "PowerShell command timed out", "exit_code": -1}
                except Exception as exc:
                    return {"success": False, "stdout": "", "stderr": str(exc), "exit_code": -1}

            return await asyncio.to_thread(_run_sync)
        except asyncio.TimeoutError:
            try:
                proc.kill()
            except Exception:
                pass
            return {"success": False, "stdout": "", "stderr": "PowerShell command timed out", "exit_code": -1}
        except Exception as e:
            return {"success": False, "stdout": "", "stderr": str(e), "exit_code": -1}

    @classmethod
    async def get_service_status(cls, service_name: str) -> Dict[str, Any]:
        from app.services.package_manager import PackageManagerService
        return await PackageManagerService.detect_package(service_name)

    @classmethod
    def _spawn_detached(cls, cmd_args: List[str], cwd: str, log_path: str, extra_env: Optional[Dict[str, str]] = None) -> None:
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        env = os.environ.copy()
        if extra_env:
            env.update(extra_env)
        creationflags = 0
        for flag_name in ("DETACHED_PROCESS", "CREATE_NEW_PROCESS_GROUP", "CREATE_NO_WINDOW"):
            creationflags |= getattr(subprocess, flag_name, 0)
        with open(log_path, "a", encoding="utf-8", errors="replace") as log_f:
            subprocess.Popen(
                cmd_args,
                cwd=cwd,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=log_f,
                stderr=log_f,
                creationflags=creationflags,
                close_fds=True,
            )

    @classmethod
    def _tail_log(cls, log_path: str, max_lines: int = 12) -> str:
        if not os.path.isfile(log_path):
            return ""
        try:
            with open(log_path, "r", encoding="utf-8", errors="replace") as f:
                lines = [ln.rstrip() for ln in f.readlines()[-max_lines:] if ln.strip()]
            return "\n".join(lines)
        except Exception:
            return ""

    @classmethod
    async def start_service(cls, service_name: str, port: Optional[int] = None) -> Dict[str, Any]:
        from app.services.package_manager import PACKAGE_CATALOG, PackageManagerService

        key = service_name.lower()
        status = await PackageManagerService.detect_package(key)
        if status.get("running"):
            return {"success": True, "requires_terminal": False, "message": f"{service_name} is already running."}

        # Special handling for Docker Desktop on Windows
        if key == "docker":
            res = await PackageManagerService.control_service(key, "start")
            if res.get("success"):
                return res
            desktop_exe = r"C:\Program Files\Docker\Docker\Docker Desktop.exe"
            if os.path.isfile(desktop_exe):
                cls._spawn_detached([desktop_exe], os.path.dirname(desktop_exe), PackageManagerService.get_service_log_path(key))
                return {
                    "success": True,
                    "requires_terminal": False,
                    "message": "Launching Docker Desktop in the background; daemon will be ready shortly.",
                }
            return res

        # Prefer Windows Service SCM only when the package isn't using a portable CrossPanel copy
        svc_dir = PackageManagerService.get_service_dir(key)
        if not os.path.isdir(svc_dir):
            res = await PackageManagerService.control_service(key, "start")
            if res.get("success"):
                return res
            if res.get("requires_terminal"):
                return res

        bin_path = cls.find_binary(key)
        if not bin_path or not os.path.isfile(bin_path):
            return {
                "success": False,
                "requires_terminal": False,
                "message": f"Native binary for '{service_name}' is not installed. Click Install first.",
            }

        spec = PACKAGE_CATALOG.get(key, {})
        target_port = port or int(spec.get("default_port") or 0)
        log_path = PackageManagerService.get_service_log_path(key)
        bin_dir = os.path.dirname(bin_path)
        root_dir = svc_dir if os.path.isdir(svc_dir) else (
            os.path.dirname(bin_dir) if os.path.basename(bin_dir).lower() == "bin" else bin_dir
        )

        # Ensure portable directory configs/datadirs are initialized before first launch
        if os.path.isdir(svc_dir):
            PackageManagerService._post_install_win_portable(key, svc_dir, target_port)

        if key == "nginx":
            os.makedirs(os.path.join(root_dir, "logs"), exist_ok=True)
            os.makedirs(os.path.join(root_dir, "temp"), exist_ok=True)
            cls._spawn_detached([bin_path], root_dir, log_path)
        elif key == "apache":
            conf_path = os.path.join(root_dir, "conf", "httpd.conf")
            if os.path.isfile(conf_path) and target_port:
                try:
                    with open(conf_path, "r", encoding="utf-8", errors="replace") as cf:
                        txt = cf.read()
                    txt = re.sub(r'(?m)^Define\s+SRVROOT\s+".*?"', f'Define SRVROOT "{root_dir.replace(chr(92), "/")}"', txt)
                    txt = re.sub(r"(?m)^Listen\s+\d+", f"Listen {target_port}", txt)
                    with open(conf_path, "w", encoding="utf-8") as cf:
                        cf.write(txt)
                except Exception:
                    pass
            cls._spawn_detached([bin_path], root_dir, log_path)
        elif key == "php-fpm":
            bind_port = target_port or 9000
            cls._spawn_detached(
                [bin_path, "-b", f"127.0.0.1:{bind_port}"],
                bin_dir,
                log_path,
                extra_env={"PHP_FCGI_MAX_REQUESTS": "0"},
            )
        elif key == "redis":
            cmd = [bin_path]
            for conf_name in ("redis.windows.conf", "redis.conf"):
                cpath = os.path.join(bin_dir, conf_name)
                if os.path.isfile(cpath):
                    cmd.append(cpath)
                    break
            if target_port:
                cmd.extend(["--port", str(target_port)])
            cls._spawn_detached(cmd, bin_dir, log_path)
        elif key == "mariadb" or key == "mysql":
            data_dir = os.path.join(root_dir, "data")
            os.makedirs(data_dir, exist_ok=True)
            if not os.path.isdir(os.path.join(data_dir, "mysql")):
                init_exe = PackageManagerService.find_binary(["mariadb-install-db.exe", "mysql_install_db.exe"], service_key=key)
                if init_exe:
                    await asyncio.to_thread(
                        subprocess.run,
                        [init_exe, f"--datadir={data_dir}"],
                        cwd=os.path.dirname(init_exe),
                        capture_output=True,
                        timeout=120,
                    )
            cmd = [bin_path, f"--datadir={data_dir}", f"--port={target_port or 3306}", "--console"]
            cls._spawn_detached(cmd, bin_dir, log_path)
        elif key == "postgresql":
            data_dir = os.path.join(root_dir, "data")
            pg_ctl = PackageManagerService.find_binary(["pg_ctl.exe"], service_key=key)
            initdb = PackageManagerService.find_binary(["initdb.exe"], service_key=key)
            if initdb and not os.path.isfile(os.path.join(data_dir, "PG_VERSION")):
                os.makedirs(data_dir, exist_ok=True)
                await asyncio.to_thread(
                    subprocess.run,
                    [initdb, "-D", data_dir, "-U", "postgres", "-A", "trust", "-E", "UTF8"],
                    cwd=os.path.dirname(initdb),
                    capture_output=True,
                    timeout=120,
                )
            if pg_ctl and os.path.isfile(os.path.join(data_dir, "PG_VERSION")):
                pg_res = await PackageManagerService.run_exec(
                    [pg_ctl, "-D", data_dir, "-o", f"-p {target_port or 5432}", "-l", log_path, "start"],
                    cwd=os.path.dirname(pg_ctl),
                    timeout=20.0,
                )
                if not pg_res["success"]:
                    err_detail = cls._tail_log(log_path) or pg_res["stderr"] or pg_res["stdout"]
                    return {
                        "success": False,
                        "requires_terminal": False,
                        "message": f"PostgreSQL failed to start: {err_detail}",
                    }
            else:
                cls._spawn_detached([bin_path, "-D", data_dir, "-p", str(target_port or 5432)], bin_dir, log_path)
        elif key == "memcached":
            cls._spawn_detached([bin_path, "-p", str(target_port or 11211), "-l", "127.0.0.1"], bin_dir, log_path)
        elif key == "supervisor":
            conf_path = os.path.join(root_dir, "supervisord.conf")
            cmd = [bin_path, "-c", conf_path] if os.path.isfile(conf_path) else [bin_path]
            cls._spawn_detached(cmd, root_dir, log_path)
        else:
            cls._spawn_detached([bin_path], root_dir, log_path)

        # Verify process actually remained running
        wait_loops = 6 if key in ("mariadb", "mysql", "postgresql") else 3
        for _ in range(wait_loops):
            await asyncio.sleep(0.5)
            after = await PackageManagerService.detect_package(key)
            if after.get("running"):
                return {
                    "success": True,
                    "requires_terminal": False,
                    "message": f"{spec.get('display_name', service_name)} started natively via {bin_path}.",
                }

        tail = cls._tail_log(log_path)
        return {
            "success": False,
            "requires_terminal": False,
            "message": f"{spec.get('display_name', service_name)} exited right after launch.{(' Logs: ' + tail) if tail else ''}",
        }

    @classmethod
    async def stop_service(cls, service_name: str) -> Dict[str, Any]:
        import psutil
        from app.services.package_manager import PackageManagerService

        key = service_name.lower()
        svc_dir = PackageManagerService.get_service_dir(key)

        # Graceful daemon stop hooks on Windows
        if key == "nginx":
            bin_path = cls.find_binary(key)
            if bin_path and os.path.isfile(bin_path):
                root_dir = svc_dir if os.path.isdir(svc_dir) else os.path.dirname(bin_path)
                await PackageManagerService.run_exec([bin_path, "-p", root_dir, "-s", "quit"], cwd=root_dir, timeout=5.0)
        elif key == "postgresql":
            pg_ctl = PackageManagerService.find_binary(["pg_ctl.exe"], service_key=key)
            data_dir = os.path.join(svc_dir, "data")
            if pg_ctl and os.path.isfile(os.path.join(data_dir, "PG_VERSION")):
                await PackageManagerService.run_exec([pg_ctl, "-D", data_dir, "stop", "-m", "fast"], cwd=os.path.dirname(pg_ctl), timeout=10.0)
        elif key in ("mariadb", "mysql"):
            admin_exe = PackageManagerService.find_binary(["mariadb-admin.exe", "mysqladmin.exe"], service_key=key)
            if admin_exe:
                await PackageManagerService.run_exec([admin_exe, "-u", "root", "shutdown"], cwd=os.path.dirname(admin_exe), timeout=6.0)

        res = await PackageManagerService.control_service(key, "stop")
        proc_names = {p.lower() for p in cls.PROCESS_MAP.get(key, [key])}
        killed_any = False
        for proc in psutil.process_iter(["name", "exe"]):
            pname = os.path.splitext((proc.info.get("name") or "").lower())[0]
            if pname in proc_names:
                exe_low = (proc.info.get("exe") or "").lower()
                if key == "mysql" and "mariadb" in exe_low:
                    continue
                if key == "mariadb" and "\\mysql server" in exe_low:
                    continue
                try:
                    proc.terminate()
                    killed_any = True
                except Exception:
                    try:
                        proc.kill()
                        killed_any = True
                    except Exception:
                        pass

        if killed_any:
            await asyncio.sleep(0.4)
            return {"success": True, "requires_terminal": False, "message": f"{service_name} stopped cleanly."}
        if res.get("no_windows_service"):
            return {"success": True, "requires_terminal": False, "message": f"{service_name} is already stopped."}
        return res

    @classmethod
    async def restart_service(cls, service_name: str, port: Optional[int] = None) -> Dict[str, Any]:
        await cls.stop_service(service_name)
        await asyncio.sleep(0.6)
        return await cls.start_service(service_name, port=port)

    @classmethod
    async def install_service(cls, service_name: str, version: Optional[str] = None, task_id: Optional[str] = None) -> Dict[str, Any]:
        from app.services.package_manager import PackageManagerService
        return await PackageManagerService.install_package(service_name, version=version, task_id=task_id)

    @classmethod
    async def uninstall_service(cls, service_name: str) -> Dict[str, Any]:
        from app.services.package_manager import PackageManagerService
        await cls.stop_service(service_name)
        return await PackageManagerService.uninstall_package(service_name)

    @classmethod
    async def get_firewall_rules(cls) -> List[Dict[str, Any]]:
        # Retrieve inbound rules via PowerShell
        cmd = "Get-NetFirewallRule -Direction Inbound -Enabled True | Select-Object -First 25 -Property DisplayName, Action, Direction | ConvertTo-Json"
        res = await cls.run_powershell(cmd)
        rules = []
        if res["success"] and res["stdout"]:
            import json
            try:
                raw = json.loads(res["stdout"])
                if isinstance(raw, dict):
                    raw = [raw]
                for item in raw:
                    rules.append({
                        "name": item.get("DisplayName", "Rule"),
                        "action": "ALLOW" if item.get("Action") in [2, "Allow", "allow"] else "DENY",
                        "direction": "IN",
                        "protocol": "TCP/UDP",
                        "port": "All/Custom",
                        "enabled": True
                    })
            except Exception:
                pass
        return rules

    @classmethod
    async def add_firewall_rule(cls, name: str, port: str, protocol: str = "TCP", action: str = "ALLOW", direction: str = "IN") -> Dict[str, Any]:
        dir_arg = "Inbound" if direction.upper() == "IN" else "Outbound"
        act_arg = "Allow" if action.upper() == "ALLOW" else "Block"
        cmd = f"New-NetFirewallRule -DisplayName '{name}' -Direction {dir_arg} -Action {act_arg} -Protocol {protocol} -LocalPort {port}"
        res = await cls.run_powershell(cmd)
        return {
            "success": res["success"],
            "message": "Firewall rule created in Windows Defender Firewall" if res["success"] else res["stderr"]
        }

    @classmethod
    async def delete_firewall_rule(cls, name: str, port: str = "") -> Dict[str, Any]:
        cmd = f"Remove-NetFirewallRule -DisplayName '{name}' -ErrorAction SilentlyContinue"
        res = await cls.run_powershell(cmd)
        return {
            "success": res["success"],
            "applied_to_os": res["success"],
            "message": f"Firewall rule '{name}' removed." if res["success"] else res["stderr"]
        }

    @classmethod
    async def get_listening_ports(cls) -> List[Dict[str, Any]]:
        cmd = "Get-NetTCPConnection -State Listen | Select-Object -First 60 -Property LocalAddress, LocalPort, OwningProcess | ConvertTo-Json"
        res = await cls.run_powershell(cmd)
        ports: List[Dict[str, Any]] = []
        seen = set()
        if res["success"] and res["stdout"]:
            import json
            try:
                raw = json.loads(res["stdout"])
                if isinstance(raw, dict):
                    raw = [raw]
                for item in raw:
                    port_str = str(item.get("LocalPort") or "")
                    addr = str(item.get("LocalAddress") or "*")
                    if not port_str.isdigit():
                        continue
                    is_local = addr in ("127.0.0.1", "::1")
                    key = (port_str, "TCP", "localhost" if is_local else "all")
                    if key in seen:
                        continue
                    seen.add(key)
                    ports.append({
                        "port": port_str,
                        "protocol": "TCP",
                        "address": addr,
                        "scope": "Localhost" if is_local else "All Interfaces",
                        "process": f"PID {item.get('OwningProcess', '')}".strip(),
                        "pid": item.get("OwningProcess"),
                        "user": "",
                    })
            except Exception:
                pass
        return sorted(ports, key=lambda x: int(x["port"]))

    @classmethod
    async def get_firewall_status(cls) -> Dict[str, Any]:
        res = await cls.run_powershell("(Get-NetFirewallProfile | Where-Object {$_.Enabled -eq $true}).Count")
        enabled = res["success"] and res["stdout"].strip().isdigit() and int(res["stdout"].strip()) > 0
        ports = await cls.get_listening_ports()
        return {
            "os_type": "windows",
            "backend_name": "Windows Defender Firewall",
            "supported": True,
            "firewall_enabled": enabled,
            "alf_state": 1 if enabled else 0,
            "alf_state_text": "Active" if enabled else "Disabled",
            "stealth_mode": False,
            "block_all": False,
            "allow_signed_builtin": False,
            "allow_signed_downloaded": False,
            "alf_apps": [],
            "pf_enabled": None,
            "pf_anchor_installed": False,
            "pf_syntax_valid": True,
            "pf_conf_path": "",
            "pf_conf_preview": "",
            "staged_rules_count": 0,
            "can_enforce_directly": True,
            "supports_admin_prompt": False,
            "apply_command": "",
            "listening_ports": ports,
        }

    @classmethod
    async def set_firewall_setting(cls, setting: str, enabled: bool, use_admin_prompt: bool = False) -> Dict[str, Any]:
        if setting.lower() != "firewall":
            return {"success": False, "message": f"Setting '{setting}' is specific to macOS."}
        val = "True" if enabled else "False"
        cmd = f"Set-NetFirewallProfile -Profile Domain,Public,Private -Enabled {val}"
        res = await cls.run_powershell(cmd)
        return {
            "success": res["success"],
            "applied_to_os": res["success"],
            "requires_terminal": not res["success"],
            "command": cmd,
            "message": f"Windows Defender Firewall {'enabled' if enabled else 'disabled'}." if res["success"] else (res["stderr"] or "Administrator privileges required."),
        }
