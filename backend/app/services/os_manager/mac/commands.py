import asyncio
import os
import re
from typing import Dict, Any, List, Optional
from app.core.config import settings


def _mac_env() -> Dict[str, str]:
    env = os.environ.copy()
    extra = "/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/usr/local/sbin:/usr/sbin:/sbin"
    current = env.get("PATH", "")
    if "/opt/homebrew/bin" not in current:
        env["PATH"] = f"{extra}:{current}" if current else extra
    return env


def _pf_anchor_path() -> str:
    return os.path.join(settings.DATA_DIR, "pf_crosspanel.conf")


def _parse_pf_rule_line(line: str, idx: int, prefix: str = "pf") -> Optional[Dict[str, Any]]:
    clean = line.strip()
    if not clean or clean.startswith("#"):
        return None
    lower = clean.lower()
    action = "DENY" if lower.startswith("block") else "ALLOW"
    direction = "OUT" if " out " in f" {lower} " else "IN"
    proto = "UDP" if " udp" in lower else ("TCP" if " tcp" in lower else "ANY")

    port_match = re.search(r"\bport\s+(?:=\s*)?(\{[^}]+\}|[0-9:]+|[A-Za-z0-9_-]+)", clean)
    port = port_match.group(1).strip("{} ") if port_match else "all"

    comment_match = re.search(r"#\s*(.+)$", clean)
    name = comment_match.group(1).strip() if comment_match else clean[:60]

    return {
        "id": f"{prefix}-{idx}",
        "name": name,
        "action": action,
        "direction": direction,
        "protocol": proto,
        "port": port,
        "enabled": True,
        "os_type": "mac",
    }


class MacCommands:
    SERVICE_MAP = {
        "nginx": "nginx",
        "php-fpm": "php",
        "mariadb": "mariadb",
        "docker": "docker",
        "redis": "redis",
        "postgresql": "postgresql@16",
    }

    @classmethod
    async def run_sh(cls, cmd: str, timeout: float = 15.0) -> Dict[str, Any]:
        try:
            proc = await asyncio.create_subprocess_shell(
                cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=_mac_env(),
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
            return {
                "success": proc.returncode == 0,
                "stdout": stdout.decode("utf-8", errors="ignore").strip(),
                "stderr": stderr.decode("utf-8", errors="ignore").strip(),
                "exit_code": proc.returncode,
            }
        except asyncio.TimeoutError:
            return {"success": False, "stdout": "", "stderr": "Command timed out", "exit_code": -1}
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
    async def install_service(cls, service_name: str, version: Optional[str] = None) -> Dict[str, Any]:
        from app.services.package_manager import PackageManagerService
        return await PackageManagerService.install_package(service_name, version=version)

    @classmethod
    async def uninstall_service(cls, service_name: str) -> Dict[str, Any]:
        from app.services.package_manager import PackageManagerService
        return await PackageManagerService.uninstall_package(service_name)

    @classmethod
    async def get_firewall_rules(cls) -> List[Dict[str, Any]]:
        rules: List[Dict[str, Any]] = []
        # 1. Query active kernel pf rules (or crosspanel anchor)
        for prefix, cmd in (
            ("pf", "pfctl -sr 2>/dev/null || sudo -n pfctl -sr 2>/dev/null"),
            ("pf-cp", "pfctl -a crosspanel -sr 2>/dev/null || sudo -n pfctl -a crosspanel -sr 2>/dev/null"),
        ):
            res = await cls.run_sh(cmd, timeout=5.0)
            if res["success"] and res["stdout"]:
                for idx, line in enumerate(res["stdout"].splitlines(), start=1):
                    parsed = _parse_pf_rule_line(line, idx, prefix=prefix)
                    if parsed:
                        rules.append(parsed)
        return rules

    @classmethod
    async def _apply_pf_anchor(cls, conf_path: str, has_rules: bool) -> Dict[str, Any]:
        pf_prefix = "" if os.geteuid() == 0 else "sudo -n "
        if has_rules:
            cmd = f"{pf_prefix}pfctl -a crosspanel -f '{conf_path}'"
        else:
            cmd = f"{pf_prefix}pfctl -a crosspanel -F rules"
        res = await cls.run_sh(cmd, timeout=5.0)
        return res

    @classmethod
    async def add_firewall_rule(
        cls,
        name: str,
        port: str,
        protocol: str = "TCP",
        action: str = "ALLOW",
        direction: str = "IN",
    ) -> Dict[str, Any]:
        act = "pass" if action.upper() == "ALLOW" else "block drop"
        dir_kw = "out" if direction.upper() == "OUT" else "in"
        proto_kw = protocol.lower() if protocol.upper() in ("TCP", "UDP") else "tcp"
        clean_port = str(port).strip().replace("-", ":")
        safe_name = name.replace("\n", " ").strip()
        rule_line = f"{act} {dir_kw} proto {proto_kw} from any to any port {clean_port} # {safe_name}"

        conf_path = _pf_anchor_path()
        existing: List[str] = []
        if os.path.isfile(conf_path):
            with open(conf_path, "r", encoding="utf-8") as f:
                existing = [ln.rstrip("\n") for ln in f if ln.strip()]

        if rule_line not in existing:
            existing.append(rule_line)
        with open(conf_path, "w", encoding="utf-8") as f:
            f.write("\n".join(existing) + "\n")

        os_res = await cls._apply_pf_anchor(conf_path, has_rules=True)
        return {
            "success": True,
            "applied_to_os": os_res["success"],
            "rule_line": rule_line,
            "message": (
                f"pf rule applied for port {clean_port} ({proto_kw.upper()})"
                if os_res["success"]
                else f"pf rule saved for port {clean_port} ({proto_kw.upper()}); run with sudo pfctl to enforce at kernel level"
            ),
        }

    @classmethod
    async def delete_firewall_rule(cls, name: str, port: str = "") -> Dict[str, Any]:
        conf_path = _pf_anchor_path()
        if os.path.isfile(conf_path):
            with open(conf_path, "r", encoding="utf-8") as f:
                lines = [ln.rstrip("\n") for ln in f if ln.strip()]
            filtered = [
                ln for ln in lines
                if not ((name and f"# {name}" in ln) or (port and f"port {port}" in ln))
            ]
            with open(conf_path, "w", encoding="utf-8") as f:
                f.write(("\n".join(filtered) + "\n") if filtered else "")
            os_res = await cls._apply_pf_anchor(conf_path, has_rules=bool(filtered))
        else:
            os_res = {"success": True, "stderr": ""}

        return {
            "success": True,
            "applied_to_os": os_res["success"],
            "message": f"pf rule '{name}' removed",
        }
