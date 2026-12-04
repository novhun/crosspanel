import asyncio
import os
import re
import shlex
from typing import Dict, Any, List, Optional, Tuple
from app.core.config import settings


SOCKETFILTERFW = "/usr/libexec/ApplicationFirewall/socketfilterfw"
PF_ANCHOR_NAME = "crosspanel"
PF_SYSTEM_ANCHOR_FILE = "/etc/pf.anchors/crosspanel"
_PORT_RE = re.compile(r"^(\d{1,5})(?:[-:](\d{1,5}))?$")


def _mac_env() -> Dict[str, str]:
    env = os.environ.copy()
    extra = "/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/usr/local/sbin:/usr/sbin:/sbin"
    current = env.get("PATH", "")
    if "/opt/homebrew/bin" not in current:
        env["PATH"] = f"{extra}:{current}" if current else extra
    return env


def _pf_anchor_path() -> str:
    os.makedirs(settings.DATA_DIR, exist_ok=True)
    return os.path.join(settings.DATA_DIR, "pf_crosspanel.conf")


def normalize_port_spec(port: str) -> Tuple[str, Optional[str]]:
    """Validate and normalize a port or port range for pf (e.g. '8080' or '8000:8010')."""
    raw = str(port or "").strip()
    m = _PORT_RE.match(raw)
    if not m:
        return "", "Port must be a number (1-65535) or range (e.g. 8000-8010)."
    p1 = int(m.group(1))
    if p1 < 1 or p1 > 65535:
        return "", "Port must be between 1 and 65535."
    if m.group(2):
        p2 = int(m.group(2))
        if p2 < 1 or p2 > 65535 or p2 < p1:
            return "", "Port range end must be between start port and 65535."
        return f"{p1}:{p2}", None
    return str(p1), None


def _build_pf_rule_line(name: str, port: str, protocol: str = "TCP", action: str = "ALLOW", direction: str = "IN") -> str:
    act = "pass" if action.upper() == "ALLOW" else "block drop"
    dir_kw = "out" if direction.upper() == "OUT" else "in"
    proto_upper = (protocol or "TCP").upper()
    if proto_upper == "UDP":
        proto_clause = "proto udp"
    elif proto_upper == "ANY" or proto_upper == "TCP/UDP":
        proto_clause = "proto { tcp, udp }"
    else:
        proto_clause = "proto tcp"
    clean_port = str(port).strip().replace("-", ":")
    safe_name = re.sub(r"[\r\n#]+", " ", (name or f"Port {clean_port}")).strip()[:80]
    return f"{act} {dir_kw} quick {proto_clause} from any to any port {clean_port} # {safe_name}"


def _parse_pf_rule_line(line: str, idx: int, prefix: str = "pf") -> Optional[Dict[str, Any]]:
    clean = line.strip()
    if not clean or clean.startswith("#"):
        return None
    lower = clean.lower()
    if not (lower.startswith("pass") or lower.startswith("block")):
        return None
    action = "DENY" if lower.startswith("block") else "ALLOW"
    direction = "OUT" if " out " in f" {lower} " else "IN"
    if "{ tcp, udp }" in lower or "{tcp, udp}" in lower:
        proto = "ANY"
    elif " udp" in lower:
        proto = "UDP"
    elif " tcp" in lower:
        proto = "TCP"
    else:
        proto = "ANY"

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
        "source": "pf-anchor" if prefix == "pf-cp" else "pf-system",
        "applied_to_os": True,
    }


def _parse_alf_apps(output: str) -> List[Dict[str, Any]]:
    apps: List[Dict[str, Any]] = []
    current_path: Optional[str] = None
    for raw_line in (output or "").splitlines():
        line = raw_line.strip()
        m_path = re.match(r"^\d+\s*:\s*(.+)$", line)
        if m_path:
            current_path = m_path.group(1).strip()
            continue
        if current_path and ("allow" in line.lower() or "block" in line.lower()):
            action = "DENY" if "block" in line.lower() else "ALLOW"
            apps.append({
                "path": current_path,
                "name": os.path.basename(current_path.rstrip("/")),
                "action": action,
                "detail": line,
            })
            current_path = None
    return apps


def _build_pf_install_script(conf_path: str, has_rules: bool) -> str:
    quoted_src = shlex.quote(conf_path)
    quoted_dst = shlex.quote(PF_SYSTEM_ANCHOR_FILE)
    anchor_line = f'anchor "{PF_ANCHOR_NAME}"'
    load_line = f'load anchor "{PF_ANCHOR_NAME}" from "{PF_SYSTEM_ANCHOR_FILE}"'

    parts = [
        "mkdir -p /etc/pf.anchors",
        f"cp {quoted_src} {quoted_dst}" if has_rules else f": > {quoted_dst}",
        f"(grep -qxF {shlex.quote(anchor_line)} /etc/pf.conf || printf '\\n{anchor_line}\\n' >> /etc/pf.conf)",
        f"(grep -qxF {shlex.quote(load_line)} /etc/pf.conf || printf '{load_line}\\n' >> /etc/pf.conf)",
        "pfctl -f /etc/pf.conf",
        f"pfctl -a {PF_ANCHOR_NAME} -f {quoted_dst}" if has_rules else f"pfctl -a {PF_ANCHOR_NAME} -F rules",
        "(pfctl -e 2>/dev/null || true)",
    ]
    return " && ".join(parts)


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
            try:
                proc.kill()
            except Exception:
                pass
            return {"success": False, "stdout": "", "stderr": "Command timed out", "exit_code": -1}
        except Exception as e:
            return {"success": False, "stdout": "", "stderr": str(e), "exit_code": -1}

    @classmethod
    async def run_privileged_mac(cls, inner_cmd: str, use_admin_prompt: bool = False, timeout: float = 45.0) -> Dict[str, Any]:
        """Run a privileged macOS command via root, passwordless sudo, or explicit macOS admin prompt."""
        display_cmd = f"sudo sh -c {shlex.quote(inner_cmd)}"
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            res = await cls.run_sh(inner_cmd, timeout=timeout)
            return {
                "success": res["success"],
                "applied_to_os": res["success"],
                "requires_terminal": False,
                "command": display_cmd,
                "output": res["stdout"] or res["stderr"],
                "message": "Applied cleanly to macOS firewall." if res["success"] else (res["stderr"] or res["stdout"] or "Command failed."),
            }

        sudo_check = await cls.run_sh("sudo -n true 2>/dev/null", timeout=3.0)
        if sudo_check["success"]:
            res = await cls.run_sh(f"sudo -n sh -c {shlex.quote(inner_cmd)}", timeout=timeout)
            return {
                "success": res["success"],
                "applied_to_os": res["success"],
                "requires_terminal": not res["success"],
                "command": display_cmd,
                "output": res["stdout"] or res["stderr"],
                "message": "Applied cleanly to macOS firewall via sudo." if res["success"] else (res["stderr"] or res["stdout"] or "sudo command failed."),
            }

        if use_admin_prompt:
            # Official macOS GUI authorization dialog (Touch ID / Admin Password)
            escaped = inner_cmd.replace("\\", "\\\\").replace('"', '\\"')
            osa_script = f'do shell script "{escaped}" with administrator privileges'
            try:
                proc = await asyncio.create_subprocess_exec(
                    "/usr/bin/osascript",
                    "-e",
                    osa_script,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    env=_mac_env(),
                )
                stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
                out_str = stdout.decode("utf-8", errors="ignore").strip()
                err_str = stderr.decode("utf-8", errors="ignore").strip()
                if proc.returncode == 0:
                    return {
                        "success": True,
                        "applied_to_os": True,
                        "requires_terminal": False,
                        "command": display_cmd,
                        "output": out_str,
                        "message": "Applied to macOS firewall with administrator authorization.",
                    }
                canceled = "-128" in err_str or "user canceled" in err_str.lower()
                return {
                    "success": False,
                    "applied_to_os": False,
                    "requires_terminal": True,
                    "command": display_cmd,
                    "output": err_str or out_str,
                    "message": (
                        "macOS administrator authorization was canceled. You can retry or run the sudo command in Terminal."
                        if canceled
                        else f"macOS authorization unavailable ({err_str or 'non-GUI session'}). Run the sudo command in Terminal."
                    ),
                }
            except asyncio.TimeoutError:
                return {
                    "success": False,
                    "applied_to_os": False,
                    "requires_terminal": True,
                    "command": display_cmd,
                    "output": "Authorization dialog timed out.",
                    "message": "Administrator prompt timed out. Retry or run the sudo command in Terminal.",
                }
            except Exception as exc:
                return {
                    "success": False,
                    "applied_to_os": False,
                    "requires_terminal": True,
                    "command": display_cmd,
                    "output": str(exc),
                    "message": f"Could not open macOS admin prompt: {exc}",
                }

        return {
            "success": False,
            "applied_to_os": False,
            "requires_terminal": True,
            "command": display_cmd,
            "output": "Administrator privileges required on macOS.",
            "message": "Saved in CrossPanel. Click 'Apply with macOS Admin Prompt' or run the sudo command in Terminal to enforce at kernel level.",
        }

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
    async def get_listening_ports(cls) -> List[Dict[str, Any]]:
        ports_map: Dict[Tuple[str, str, str], Dict[str, Any]] = {}

        # 1. lsof gives process name, PID, user, and bind address for user-owned sockets
        lsof_res = await cls.run_sh("lsof -iTCP -sTCP:LISTEN -nP 2>/dev/null", timeout=5.0)
        if lsof_res["success"] and lsof_res["stdout"]:
            for line in lsof_res["stdout"].splitlines()[1:]:
                parts = line.split()
                if len(parts) < 9:
                    continue
                proc_name, pid, user = parts[0], parts[1], parts[2]
                name_field = parts[-2] if parts[-1] == "(LISTEN)" else parts[-1]
                if ":" not in name_field:
                    continue
                addr, port_str = name_field.rsplit(":", 1)
                addr = addr.strip("[]") or "*"
                if not port_str.isdigit():
                    continue
                is_local = addr in ("127.0.0.1", "::1", "localhost")
                key = (port_str, "TCP", "localhost" if is_local else "all")
                if key not in ports_map:
                    ports_map[key] = {
                        "port": port_str,
                        "protocol": "TCP",
                        "address": addr,
                        "scope": "Localhost" if is_local else "All Interfaces",
                        "process": proc_name,
                        "pid": int(pid) if pid.isdigit() else None,
                        "user": user,
                    }

        # 2. netstat catches system/root listeners not visible to non-root lsof
        ns_res = await cls.run_sh("netstat -an -p tcp 2>/dev/null", timeout=5.0)
        if ns_res["success"] and ns_res["stdout"]:
            for line in ns_res["stdout"].splitlines():
                if "LISTEN" not in line:
                    continue
                parts = line.split()
                if len(parts) < 4:
                    continue
                local_ep = parts[3]
                if "." not in local_ep:
                    continue
                addr, port_str = local_ep.rsplit(".", 1)
                if not port_str.isdigit():
                    continue
                is_local = addr in ("127.0.0.1", "::1", "localhost")
                key = (port_str, "TCP", "localhost" if is_local else "all")
                if key not in ports_map:
                    ports_map[key] = {
                        "port": port_str,
                        "protocol": "TCP",
                        "address": addr,
                        "scope": "Localhost" if is_local else "All Interfaces",
                        "process": "system",
                        "pid": None,
                        "user": "root",
                    }

        return sorted(ports_map.values(), key=lambda item: int(item["port"]))

    @classmethod
    async def get_firewall_status(cls) -> Dict[str, Any]:
        # Query macOS Application Firewall (works without root!)
        state_res, stealth_res, blockall_res, signed_res, apps_res, sudo_res, ports = await asyncio.gather(
            cls.run_sh(f"{SOCKETFILTERFW} --getglobalstate", timeout=5.0),
            cls.run_sh(f"{SOCKETFILTERFW} --getstealthmode", timeout=5.0),
            cls.run_sh(f"{SOCKETFILTERFW} --getblockall", timeout=5.0),
            cls.run_sh(f"{SOCKETFILTERFW} --getallowsigned", timeout=5.0),
            cls.run_sh(f"{SOCKETFILTERFW} --listapps", timeout=5.0),
            cls.run_sh("sudo -n true 2>/dev/null", timeout=3.0),
            cls.get_listening_ports(),
        )

        state_txt = state_res["stdout"] or ""
        m_state = re.search(r"State\s*=\s*(\d+)", state_txt)
        alf_state = int(m_state.group(1)) if m_state else (1 if "enabled" in state_txt.lower() else 0)
        alf_enabled = alf_state > 0

        stealth_mode = "on" in (stealth_res["stdout"] or "").lower() or "enabled" in (stealth_res["stdout"] or "").lower()
        block_all = "enabled" in (blockall_res["stdout"] or "").lower() and "disabled" not in (blockall_res["stdout"] or "").lower()

        signed_txt = signed_res["stdout"] or ""
        allow_signed_builtin = "built-in signed software enabled" in signed_txt.lower()
        allow_signed_downloaded = "downloaded signed software enabled" in signed_txt.lower()
        alf_apps = _parse_alf_apps(apps_res["stdout"] or "")

        is_root = hasattr(os, "geteuid") and os.geteuid() == 0
        can_enforce_directly = is_root or bool(sudo_res["success"])

        # Check pf anchor installation in /etc/pf.conf
        pf_anchor_installed = False
        try:
            if os.path.isfile("/etc/pf.conf"):
                pf_etc = open("/etc/pf.conf", "r", encoding="utf-8", errors="ignore").read()
                pf_anchor_installed = f'anchor "{PF_ANCHOR_NAME}"' in pf_etc
        except Exception:
            pass

        # Check pf kernel status when privileged
        pf_enabled: Optional[bool] = None
        if can_enforce_directly:
            pf_prefix = "" if is_root else "sudo -n "
            pf_info = await cls.run_sh(f"{pf_prefix}pfctl -s info 2>&1", timeout=5.0)
            low_info = (pf_info["stdout"] or "").lower()
            if "status: enabled" in low_info:
                pf_enabled = True
            elif "status: disabled" in low_info:
                pf_enabled = False

        # Read staged pf_crosspanel.conf & validate syntax with pfctl -nf (no root needed!)
        conf_path = _pf_anchor_path()
        pf_conf_preview = ""
        staged_rules_count = 0
        pf_syntax_valid = True
        if os.path.isfile(conf_path):
            pf_conf_preview = open(conf_path, "r", encoding="utf-8", errors="ignore").read().strip()
            staged_rules_count = len([ln for ln in pf_conf_preview.splitlines() if ln.strip() and not ln.strip().startswith("#")])
            if staged_rules_count > 0:
                val_res = await cls.run_sh(f"pfctl -nf {shlex.quote(conf_path)} 2>&1", timeout=5.0)
                pf_syntax_valid = val_res["success"]

        apply_inner = _build_pf_install_script(conf_path, has_rules=staged_rules_count > 0)
        apply_command = f"sudo sh -c {shlex.quote(apply_inner)}"

        return {
            "os_type": "mac",
            "backend_name": "macOS Application Firewall + pf",
            "supported": True,
            "firewall_enabled": alf_enabled,
            "alf_state": alf_state,
            "alf_state_text": state_txt or ("Enabled" if alf_enabled else "Disabled"),
            "stealth_mode": stealth_mode,
            "block_all": block_all,
            "allow_signed_builtin": allow_signed_builtin,
            "allow_signed_downloaded": allow_signed_downloaded,
            "alf_apps": alf_apps,
            "pf_enabled": pf_enabled,
            "pf_anchor_installed": pf_anchor_installed,
            "pf_syntax_valid": pf_syntax_valid,
            "pf_conf_path": conf_path,
            "pf_conf_preview": pf_conf_preview,
            "staged_rules_count": staged_rules_count,
            "can_enforce_directly": can_enforce_directly,
            "supports_admin_prompt": True,
            "apply_command": apply_command,
            "listening_ports": ports,
        }

    @classmethod
    async def set_firewall_setting(cls, setting: str, enabled: bool, use_admin_prompt: bool = False) -> Dict[str, Any]:
        flag = "on" if enabled else "off"
        setting_map = {
            "firewall": f"{SOCKETFILTERFW} --setglobalstate {flag}",
            "stealth": f"{SOCKETFILTERFW} --setstealthmode {flag}",
            "block_all": f"{SOCKETFILTERFW} --setblockall {flag}",
            "allow_signed": f"{SOCKETFILTERFW} --setallowsigned {flag}",
        }
        cmd = setting_map.get(setting.lower())
        if not cmd:
            return {"success": False, "message": f"Unsupported macOS firewall setting: {setting}"}
        return await cls.run_privileged_mac(cmd, use_admin_prompt=use_admin_prompt)

    @classmethod
    async def manage_alf_app(cls, app_path: str, action: str = "allow", use_admin_prompt: bool = False) -> Dict[str, Any]:
        clean_path = (app_path or "").strip()
        if not clean_path.startswith("/") or not os.path.exists(clean_path):
            return {"success": False, "message": f"Application or binary path not found on disk: {clean_path}"}
        qpath = shlex.quote(clean_path)
        act = (action or "allow").lower()
        if act == "allow":
            cmd = f"{SOCKETFILTERFW} --add {qpath} && {SOCKETFILTERFW} --unblockapp {qpath}"
        elif act == "block":
            cmd = f"{SOCKETFILTERFW} --add {qpath} && {SOCKETFILTERFW} --blockapp {qpath}"
        elif act == "remove":
            cmd = f"{SOCKETFILTERFW} --remove {qpath}"
        else:
            return {"success": False, "message": f"Unsupported app action: {action}"}
        return await cls.run_privileged_mac(cmd, use_admin_prompt=use_admin_prompt)

    @classmethod
    async def get_firewall_rules(cls) -> List[Dict[str, Any]]:
        rules: List[Dict[str, Any]] = []
        is_root = hasattr(os, "geteuid") and os.geteuid() == 0
        pf_prefix = "" if is_root else "sudo -n "
        for prefix, cmd in (
            ("pf", f"{pf_prefix}pfctl -sr 2>/dev/null"),
            ("pf-cp", f"{pf_prefix}pfctl -a {PF_ANCHOR_NAME} -sr 2>/dev/null"),
        ):
            res = await cls.run_sh(cmd, timeout=5.0)
            if res["success"] and res["stdout"]:
                for idx, line in enumerate(res["stdout"].splitlines(), start=1):
                    parsed = _parse_pf_rule_line(line, idx, prefix=prefix)
                    if parsed:
                        rules.append(parsed)
        return rules

    @classmethod
    async def sync_pf_rules(cls, rules: List[Dict[str, Any]], use_admin_prompt: bool = False) -> Dict[str, Any]:
        conf_path = _pf_anchor_path()
        lines: List[str] = [
            "# Managed by CrossPanel — macOS pf anchor rules",
        ]
        active_lines: List[str] = []
        for r in rules:
            if not r.get("enabled", True):
                continue
            norm_port, err = normalize_port_spec(str(r.get("port", "")))
            if err:
                continue
            active_lines.append(
                _build_pf_rule_line(
                    name=str(r.get("name") or f"Port {norm_port}"),
                    port=norm_port,
                    protocol=str(r.get("protocol") or "TCP"),
                    action=str(r.get("action") or "ALLOW"),
                    direction=str(r.get("direction") or "IN"),
                )
            )

        with open(conf_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines + active_lines) + "\n")

        # Validate syntax with pfctl -nf (does not require root)
        pf_syntax_valid = True
        if active_lines:
            val_res = await cls.run_sh(f"pfctl -nf {shlex.quote(conf_path)} 2>&1", timeout=5.0)
            pf_syntax_valid = val_res["success"]
            if not pf_syntax_valid:
                return {
                    "success": False,
                    "applied_to_os": False,
                    "pf_syntax_valid": False,
                    "message": f"Generated pf rules failed syntax check: {val_res['stdout'] or val_res['stderr']}",
                }

        inner_cmd = _build_pf_install_script(conf_path, has_rules=bool(active_lines))
        res = await cls.run_privileged_mac(inner_cmd, use_admin_prompt=use_admin_prompt)
        res["pf_syntax_valid"] = pf_syntax_valid
        res["pf_conf_path"] = conf_path
        res["rules_count"] = len(active_lines)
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
        norm_port, err = normalize_port_spec(port)
        if err:
            return {"success": False, "applied_to_os": False, "message": err}

        rule_line = _build_pf_rule_line(name, norm_port, protocol, action, direction)
        conf_path = _pf_anchor_path()
        existing: List[str] = []
        if os.path.isfile(conf_path):
            with open(conf_path, "r", encoding="utf-8") as f:
                existing = [ln.rstrip("\n") for ln in f if ln.strip() and not ln.strip().startswith("#")]

        if rule_line not in existing:
            existing.append(rule_line)
        with open(conf_path, "w", encoding="utf-8") as f:
            f.write("# Managed by CrossPanel — macOS pf anchor rules\n" + "\n".join(existing) + "\n")

        val_res = await cls.run_sh(f"pfctl -nf {shlex.quote(conf_path)} 2>&1", timeout=5.0)
        inner_cmd = _build_pf_install_script(conf_path, has_rules=True)
        os_res = await cls.run_privileged_mac(inner_cmd, use_admin_prompt=False)
        return {
            "success": True,
            "applied_to_os": os_res["applied_to_os"],
            "requires_terminal": os_res["requires_terminal"],
            "command": os_res["command"],
            "pf_syntax_valid": val_res["success"],
            "rule_line": rule_line,
            "message": (
                f"macOS pf rule applied for port {norm_port} ({protocol.upper()})"
                if os_res["applied_to_os"]
                else f"Rule saved & validated for port {norm_port} ({protocol.upper()}). Click 'Apply to macOS pf' to enforce at kernel level."
            ),
        }

    @classmethod
    async def delete_firewall_rule(cls, name: str, port: str = "") -> Dict[str, Any]:
        conf_path = _pf_anchor_path()
        norm_port = str(port).strip().replace("-", ":") if port else ""
        filtered: List[str] = []
        if os.path.isfile(conf_path):
            with open(conf_path, "r", encoding="utf-8") as f:
                lines = [ln.rstrip("\n") for ln in f if ln.strip() and not ln.strip().startswith("#")]
            filtered = [
                ln for ln in lines
                if not ((name and f"# {name}" in ln) or (norm_port and f"port {norm_port} " in ln))
            ]
            with open(conf_path, "w", encoding="utf-8") as f:
                f.write(
                    ("# Managed by CrossPanel — macOS pf anchor rules\n" + "\n".join(filtered) + "\n")
                    if filtered
                    else "# Managed by CrossPanel — macOS pf anchor rules\n"
                )
            inner_cmd = _build_pf_install_script(conf_path, has_rules=bool(filtered))
            os_res = await cls.run_privileged_mac(inner_cmd, use_admin_prompt=False)
        else:
            os_res = {"applied_to_os": True, "requires_terminal": False, "command": ""}

        return {
            "success": True,
            "applied_to_os": os_res.get("applied_to_os", False),
            "requires_terminal": os_res.get("requires_terminal", False),
            "command": os_res.get("command", ""),
            "message": f"pf rule '{name}' removed",
        }
