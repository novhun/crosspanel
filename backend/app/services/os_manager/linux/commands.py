import asyncio
import shutil
import platform
from typing import Dict, Any, List, Optional

class LinuxCommands:
    SERVICE_MAP = {
        "nginx": "nginx",
        "php-fpm": "php8.2-fpm",
        "mariadb": "mariadb",
        "docker": "docker",
        "redis": "redis-server",
        "postgresql": "postgresql"
    }

    @classmethod
    async def run_bash(cls, cmd: str) -> Dict[str, Any]:
        try:
            # If on native Linux:
            if platform.system() == "Linux":
                proc = await asyncio.create_subprocess_shell(
                    cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE
                )
                stdout, stderr = await proc.communicate()
                return {
                    "success": proc.returncode == 0,
                    "stdout": stdout.decode("utf-8", errors="ignore").strip(),
                    "stderr": stderr.decode("utf-8", errors="ignore").strip(),
                    "exit_code": proc.returncode
                }
            # If running on Windows with WSL available:
            elif shutil.which("wsl"):
                proc = await asyncio.create_subprocess_exec(
                    "wsl", "bash", "-c", cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE
                )
                stdout, stderr = await proc.communicate()
                return {
                    "success": proc.returncode == 0,
                    "stdout": stdout.decode("utf-8", errors="ignore").strip(),
                    "stderr": stderr.decode("utf-8", errors="ignore").strip(),
                    "exit_code": proc.returncode
                }
            else:
                # Simulated Linux response when on non-Linux host without WSL
                return {
                    "success": True,
                    "stdout": f"[Linux Sim] Command executed: {cmd}",
                    "stderr": "",
                    "exit_code": 0
                }
        except Exception as e:
            return {"success": False, "stdout": "", "stderr": str(e), "exit_code": -1}

    @classmethod
    async def get_service_status(cls, service_name: str) -> Dict[str, Any]:
        from app.services.package_manager import PackageManagerService
        return await PackageManagerService.detect_package(service_name)

    @classmethod
    async def start_service(cls, service_name: str) -> Dict[str, Any]:
        from app.services.package_manager import PackageManagerService
        return await PackageManagerService.control_service(service_name, "start")

    @classmethod
    async def stop_service(cls, service_name: str) -> Dict[str, Any]:
        from app.services.package_manager import PackageManagerService
        return await PackageManagerService.control_service(service_name, "stop")

    @classmethod
    async def restart_service(cls, service_name: str) -> Dict[str, Any]:
        from app.services.package_manager import PackageManagerService
        return await PackageManagerService.control_service(service_name, "restart")

    @classmethod
    async def install_service(cls, service_name: str, version: Optional[str] = None, task_id: Optional[str] = None) -> Dict[str, Any]:
        from app.services.package_manager import PackageManagerService
        return await PackageManagerService.install_package(service_name, version=version, task_id=task_id)

    @classmethod
    async def uninstall_service(cls, service_name: str) -> Dict[str, Any]:
        from app.services.package_manager import PackageManagerService
        return await PackageManagerService.uninstall_package(service_name)

    @classmethod
    async def get_firewall_rules(cls) -> List[Dict[str, Any]]:
        cmd = "ufw status numbered"
        res = await cls.run_bash(cmd)
        rules = []
        if res["success"]:
            for line in res["stdout"].split("\n"):
                if "ALLOW" in line or "DENY" in line:
                    parts = line.split()
                    rules.append({
                        "name": f"Rule {parts[0] if parts else 'UFW'}",
                        "action": "ALLOW" if "ALLOW" in line else "DENY",
                        "direction": "IN",
                        "protocol": "TCP/UDP",
                        "port": parts[1] if len(parts) > 1 else "Custom",
                        "enabled": True
                    })
        return rules

    @classmethod
    async def add_firewall_rule(cls, name: str, port: str, protocol: str = "TCP", action: str = "ALLOW", direction: str = "IN") -> Dict[str, Any]:
        act = "allow" if action.upper() == "ALLOW" else "deny"
        cmd = f"ufw {act} {port}/{protocol.lower()}"
        res = await cls.run_bash(cmd)
        return {
            "success": res["success"],
            "message": f"UFW rule applied: {cmd}" if res["success"] else res["stderr"]
        }

    @classmethod
    async def delete_firewall_rule(cls, name: str, port: str = "") -> Dict[str, Any]:
        cmd = f"ufw delete allow {port}" if port else f"ufw delete allow {name}"
        res = await cls.run_bash(cmd)
        return {
            "success": res["success"],
            "applied_to_os": res["success"],
            "message": f"UFW rule removed: {name}" if res["success"] else res["stderr"]
        }

    @classmethod
    async def get_listening_ports(cls) -> List[Dict[str, Any]]:
        ports: List[Dict[str, Any]] = []
        seen = set()
        res = await cls.run_bash("ss -tulnp 2>/dev/null || netstat -tuln 2>/dev/null")
        if res["success"] and res["stdout"]:
            for line in res["stdout"].splitlines()[1:]:
                parts = line.split()
                if len(parts) < 5:
                    continue
                proto = "UDP" if parts[0].lower().startswith("udp") else "TCP"
                local_ep = parts[4] if len(parts) > 4 else parts[3]
                if ":" not in local_ep:
                    continue
                addr, port_str = local_ep.rsplit(":", 1)
                addr = addr.strip("[]") or "*"
                if not port_str.isdigit():
                    continue
                is_local = addr in ("127.0.0.1", "::1", "localhost")
                key = (port_str, proto, "localhost" if is_local else "all")
                if key in seen:
                    continue
                seen.add(key)
                ports.append({
                    "port": port_str,
                    "protocol": proto,
                    "address": addr,
                    "scope": "Localhost" if is_local else "All Interfaces",
                    "process": parts[-1][:40] if "users:" in parts[-1] else "service",
                    "pid": None,
                    "user": "",
                })
        return sorted(ports, key=lambda x: int(x["port"]))

    @classmethod
    async def get_firewall_status(cls) -> Dict[str, Any]:
        res = await cls.run_bash("ufw status 2>&1")
        out = res["stdout"] or ""
        enabled = "status: active" in out.lower()
        ports = await cls.get_listening_ports()
        return {
            "os_type": "linux",
            "backend_name": "UFW (Linux)",
            "supported": True,
            "firewall_enabled": enabled,
            "alf_state": 1 if enabled else 0,
            "alf_state_text": "Active" if enabled else "Inactive",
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
            "apply_command": "sudo ufw reload",
            "listening_ports": ports,
        }

    @classmethod
    async def set_firewall_setting(cls, setting: str, enabled: bool, use_admin_prompt: bool = False) -> Dict[str, Any]:
        if setting.lower() != "firewall":
            return {"success": False, "message": f"Setting '{setting}' is specific to macOS."}
        cmd = "ufw --force enable" if enabled else "ufw disable"
        res = await cls.run_bash(cmd)
        return {
            "success": res["success"],
            "applied_to_os": res["success"],
            "requires_terminal": not res["success"],
            "command": f"sudo {cmd}",
            "message": f"UFW {'enabled' if enabled else 'disabled'}." if res["success"] else (res["stderr"] or "Failed to update UFW state."),
        }
