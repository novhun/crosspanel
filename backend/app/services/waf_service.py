import asyncio
import datetime
import ipaddress
import json
import os
import re
import shutil
import subprocess
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.settings import DeployedApp, SystemSetting, TunnelConfig, Website
from app.services.log_service import append_panel_log

_DATA_DIR = Path(__file__).resolve().parents[2] / "data"
WAF_DIR = _DATA_DIR / "waf"
NGINX_WAF_CONF = WAF_DIR / "crosspanel-waf.conf"

DEFAULT_PROTECTIONS: Dict[str, bool] = {
    "Defend against CC attacks": True,
    "Keyword blocking": True,
    "Block malicious scans": True,
    "SQL injection protection": True,
    "XSS protection": True,
}

DEFAULT_CONFIG: Dict[str, Any] = {
    "enabled": True,
    "mode": "Block",  # Block | Monitor only | Challenge
    "cc_limit": 120,
    "block_duration": 600,
    "features": dict(DEFAULT_PROTECTIONS),
    "blocked_regions": [],
    "site_states": {},
}

DEFAULT_IP_RULES: List[Dict[str, Any]] = [
    {"id": 1, "address": "127.0.0.1", "list": "Whitelist", "note": "Localhost loopback", "enabled": True, "created_at": ""},
]

DEFAULT_CUSTOM_RULES: List[Dict[str, Any]] = [
    {"id": 1, "name": "Sensitive env/git files", "field": "URL", "operator": "Regex", "value": r"(\.env|\.git/config|wp-config\.php)", "action": "Block", "enabled": True},
    {"id": 2, "name": "Scanner User-Agents", "field": "User-Agent", "operator": "Regex", "value": r"(sqlmap|nikto|nmap|masscan|acunetix|dirbuster)", "action": "Block", "enabled": True},
]

# Built-in signature patterns for live inspection & log scanning
_SQLI_RE = re.compile(
    r"(union\s+select|select\s+.+\s+from|drop\s+table|insert\s+into|or\s+1\s*=\s*1|'?\s*or\s+'1'='1|information_schema|sleep\(\d+\)|benchmark\(|xp_cmdshell)",
    re.IGNORECASE,
)
_XSS_RE = re.compile(
    r"(<script\b|javascript:|onerror\s*=|onload\s*=|document\.cookie|<iframe\b|alert\()",
    re.IGNORECASE,
)
_SCAN_RE = re.compile(
    r"(/\.env\b|/\.git\b|/wp-login\.php|/wp-admin|/phpmyadmin|/etc/passwd|\.\./\.\./|/xmlrpc\.php|/actuator/env|/\.aws/credentials|sqlmap|nikto|masscan|acunetix)",
    re.IGNORECASE,
)
_KEYWORD_RE = re.compile(
    r"(cmd\.exe|/bin/sh|/bin/bash|eval\(|base64_decode|wget\s+http|curl\s+http.+\|\s*sh)",
    re.IGNORECASE,
)

# Common Nginx/Apache combined access log parser
_ACCESS_LOG_RE = re.compile(
    r'^(?P<ip>\d{1,3}(?:\.\d{1,3}){3}|[0-9a-fA-F:]+)\s+\S+\s+\S+\s+\[(?P<ts>[^\]]+)\]\s+"(?P<method>[A-Z]+)\s+(?P<path>[^"\s]+)[^"]*"\s+(?P<status>\d{3})\s+\S+(?:\s+"[^"]*"\s+"(?P<ua>[^"]*)")?'
)
_PANEL_LOG_RE = re.compile(
    r"^\[(?P<ts>\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})\]\s+\[(?P<level>[A-Z]+)\]\s+\[(?P<src>[^\]]+)\]\s+(?P<method>GET|POST|PUT|PATCH|DELETE)\s+(?P<path>\S+)\s+->\s+(?P<status>\d{3}).*?from\s+(?P<ip>[0-9a-fA-F.:]+)"
)

# In-memory cache for fast middleware inspection (synced on load/update)
_RUNTIME_CACHE: Dict[str, Any] = {
    "config": dict(DEFAULT_CONFIG),
    "ip_rules": list(DEFAULT_IP_RULES),
    "custom_rules": list(DEFAULT_CUSTOM_RULES),
    "loaded": False,
}


async def _get_setting_json(db: AsyncSession, key: str, default: Any) -> Any:
    res = await db.execute(select(SystemSetting).where(SystemSetting.key == key))
    row = res.scalar_one_or_none()
    if not row or not row.value:
        return json.loads(json.dumps(default))
    try:
        return json.loads(row.value)
    except Exception:
        return json.loads(json.dumps(default))


async def _set_setting_json(db: AsyncSession, key: str, value: Any, desc: str = "") -> None:
    payload = json.dumps(value)
    res = await db.execute(select(SystemSetting).where(SystemSetting.key == key))
    row = res.scalar_one_or_none()
    if row:
        row.value = payload
    else:
        db.add(SystemSetting(key=key, value=payload, description=desc))
    await db.commit()


_REGION_COORDS: Dict[str, Tuple[float, float]] = {
    "North America": (37.77, -98.58),
    "Europe": (50.11, 8.68),
    "Asia-Pacific": (1.35, 103.82),
    "Local Network": (11.56, 104.92),
    "Other": (25.20, 55.27),
}


def _infer_geo(ip: str) -> Dict[str, Any]:
    region = _infer_region(ip)
    base_lat, base_lon = _REGION_COORDS.get(region, (20.0, 0.0))
    # Deterministic small spread by IP octets so distinct IPs in the same region don't overlap on the map
    try:
        addr = ipaddress.ip_address(ip.strip())
        if addr.version == 4 and not (addr.is_loopback or addr.is_private):
            octets = [int(p) for p in str(addr).split(".")]
            lat_off = ((octets[1] % 25) - 12) * 0.65
            lon_off = ((octets[2] % 31) - 15) * 0.95
            base_lat = max(-55.0, min(68.0, base_lat + lat_off))
            base_lon = max(-165.0, min(170.0, base_lon + lon_off))
    except Exception:
        pass
    return {"region": region, "lat": round(base_lat, 3), "lon": round(base_lon, 3)}


def _infer_region(ip: str) -> str:
    try:
        addr = ipaddress.ip_address(ip)
        if addr.is_loopback or addr.is_private:
            return "Local Network"
        first = int(str(addr).split(".")[0]) if addr.version == 4 else 0
        if first in (1, 14, 27, 36, 42, 49, 58, 59, 60, 61, 101, 103, 106, 110, 111, 112, 113, 114, 115, 116, 117, 118, 119, 120, 121, 122, 123, 124, 125, 175, 180, 182, 183, 202, 203, 210, 211, 218, 219, 220, 221, 222, 223):
            return "Asia-Pacific"
        if first in (2, 5, 31, 37, 46, 51, 62, 77, 78, 79, 80, 81, 82, 83, 84, 85, 86, 87, 88, 89, 90, 91, 92, 93, 94, 95, 109, 141, 145, 151, 176, 178, 185, 188, 193, 194, 195, 212, 213, 217):
            return "Europe"
        if first in (3, 4, 6, 7, 8, 9, 11, 12, 13, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 26, 28, 29, 30, 32, 33, 34, 35, 38, 40, 44, 45, 47, 48, 50, 52, 54, 63, 64, 65, 66, 67, 68, 69, 70, 71, 72, 73, 74, 75, 76, 96, 97, 98, 99, 100, 104, 107, 108, 128, 129, 130, 131, 132, 134, 135, 136, 137, 138, 139, 140, 142, 143, 144, 146, 147, 148, 149, 152, 155, 156, 157, 158, 159, 160, 161, 162, 163, 164, 165, 166, 167, 168, 169, 170, 172, 173, 174, 184, 192, 198, 199, 204, 205, 206, 207, 208, 209, 216):
            return "North America"
        return "Other"
    except Exception:
        return "Other"


def _ip_matches(ip: str, rule_addr: str) -> bool:
    try:
        target = ipaddress.ip_address(ip.strip())
        if "/" in rule_addr:
            net = ipaddress.ip_network(rule_addr.strip(), strict=False)
            return target in net
        return target == ipaddress.ip_address(rule_addr.strip())
    except Exception:
        return ip.strip() == rule_addr.strip()


def validate_ip_or_cidr(address: str) -> str:
    cleaned = (address or "").strip()
    if not cleaned:
        raise ValueError("IP address or CIDR is required.")
    if "/" in cleaned:
        ipaddress.ip_network(cleaned, strict=False)
    else:
        ipaddress.ip_address(cleaned)
    return cleaned


def detect_nginx_status() -> Dict[str, Any]:
    nginx_bin = shutil.which("nginx")
    if not nginx_bin:
        for cand in ("/opt/homebrew/bin/nginx", "/usr/local/bin/nginx", "/usr/sbin/nginx"):
            if os.path.isfile(cand):
                nginx_bin = cand
                break
    installed = bool(nginx_bin)
    version = ""
    running = False
    config_ok: Optional[bool] = None
    if nginx_bin:
        try:
            res = subprocess.run([nginx_bin, "-v"], capture_output=True, text=True, timeout=3)
            raw_v = (res.stderr or res.stdout or "").strip()
            version = raw_v.replace("nginx version:", "").strip()
        except Exception:
            pass
        try:
            ps = subprocess.run(["pgrep", "-x", "nginx"], capture_output=True, text=True, timeout=2)
            running = ps.returncode == 0
        except Exception:
            running = False
        try:
            t_res = subprocess.run([nginx_bin, "-t"], capture_output=True, text=True, timeout=4)
            config_ok = t_res.returncode == 0
        except Exception:
            config_ok = None
    return {
        "installed": installed,
        "running": running,
        "version": version or ("Not installed" if not installed else "Nginx"),
        "binary": nginx_bin or "",
        "config_path": str(NGINX_WAF_CONF),
        "config_ok": config_ok,
    }


def generate_nginx_waf_config(
    config: Dict[str, Any],
    ip_rules: List[Dict[str, Any]],
    custom_rules: List[Dict[str, Any]],
) -> str:
    WAF_DIR.mkdir(parents=True, exist_ok=True)
    enabled = bool(config.get("enabled", True))
    mode = config.get("mode", "Block")
    cc_limit = max(1, int(config.get("cc_limit", 120)))
    features = config.get("features") or {}

    lines = [
        "# =============================================================================",
        "# CrossPanel WAF Nginx Include Configuration (auto-generated)",
        f"# Generated: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"# Status: {'ENABLED' if enabled else 'DISABLED'} | Mode: {mode}",
        "# Include inside your Nginx server { ... } block:",
        f"#   include {NGINX_WAF_CONF};",
        "# =============================================================================",
        "",
    ]

    if not enabled:
        lines.append("# WAF is currently disabled in CrossPanel.")
        content = "\n".join(lines) + "\n"
        NGINX_WAF_CONF.write_text(content, encoding="utf-8")
        return content

    # Rate limit note (zone goes in http{}, limit_req goes in server{})
    if features.get("Defend against CC attacks", True):
        rps = max(1, round(cc_limit / 60, 2))
        lines.extend([
            f"# CC Rate Limit ({cc_limit} req/min per IP ~ {rps} req/s)",
            f"# Place in http {{}}: limit_req_zone $binary_remote_addr zone=cp_waf_cc:10m rate={cc_limit}r/m;",
            "limit_req zone=cp_waf_cc burst=20 nodelay;" if mode == "Block" else "# Monitor/Challenge mode: limit_req dry-run",
            "",
        ])

    # Whitelist first, then Blacklist
    active_wl = [r for r in ip_rules if r.get("enabled", True) and r.get("list") == "Whitelist"]
    active_bl = [r for r in ip_rules if r.get("enabled", True) and r.get("list") == "Blacklist"]
    if active_wl or active_bl:
        lines.append("# IP Whitelist & Blacklist")
        for r in active_wl:
            lines.append(f"allow {r['address']}; # {r.get('note', 'whitelist')}")
        for r in active_bl:
            lines.append(f"deny {r['address']}; # {r.get('note', 'blacklist')}")
        lines.append("")

    if features.get("Block malicious scans", True):
        lines.extend([
            "# Block sensitive files and common scanner probes",
            r'location ~* /(\.env|\.git|wp-config\.php|xmlrpc\.php|\.aws/credentials) {',
            "    return 403;" if mode == "Block" else "    add_header X-CrossPanel-WAF 'monitor-scan';",
            "}",
            "",
        ])

    if features.get("SQL injection protection", True):
        lines.extend([
            "# SQL Injection URI / Query Guard",
            r'if ($query_string ~* "(union.*select|drop.*table|information_schema|sleep\(|benchmark\()") {',
            "    return 403;" if mode == "Block" else "    add_header X-CrossPanel-WAF 'monitor-sqli';",
            "}",
            "",
        ])

    if features.get("XSS protection", True):
        lines.extend([
            "# XSS URI Guard",
            r'if ($query_string ~* "(<script|javascript:|onerror=|onload=|document\.cookie)") {',
            "    return 403;" if mode == "Block" else "    add_header X-CrossPanel-WAF 'monitor-xss';",
            "}",
            "",
        ])

    active_custom = [r for r in custom_rules if r.get("enabled", True)]
    if active_custom:
        lines.append("# Custom Rules")
        for rule in active_custom:
            field = rule.get("field", "URL")
            val = str(rule.get("value", "")).replace('"', '\\"')
            act = rule.get("action", "Block")
            var = "$http_user_agent" if field == "User-Agent" else "$request_uri"
            op = "~*" if rule.get("operator") in ("Regex", "Contains") else "="
            directive = "return 403;" if act == "Block" and mode == "Block" else f"add_header X-CrossPanel-WAF '{act}';"
            lines.append(f"# Rule: {rule.get('name', 'Custom')}")
            lines.append(f'if ({var} {op} "{val}") {{ {directive} }}')
        lines.append("")

    content = "\n".join(lines) + "\n"
    NGINX_WAF_CONF.write_text(content, encoding="utf-8")
    return content


def evaluate_request(
    ip: str,
    path: str,
    user_agent: str = "",
    body: str = "",
    headers_text: str = "",
    config: Optional[Dict[str, Any]] = None,
    ip_rules: Optional[List[Dict[str, Any]]] = None,
    custom_rules: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    cfg = config or _RUNTIME_CACHE["config"]
    ips = ip_rules if ip_rules is not None else _RUNTIME_CACHE["ip_rules"]
    rules = custom_rules if custom_rules is not None else _RUNTIME_CACHE["custom_rules"]

    if not cfg.get("enabled", True):
        return {"matched": False, "action": "Allowed", "type": "None", "rule": "WAF Disabled"}

    mode = cfg.get("mode", "Block")

    def _resolve_action(rule_action: str = "Block") -> str:
        if mode == "Monitor only" or rule_action == "Log only":
            return "Logged"
        if mode == "Challenge" or rule_action == "Challenge":
            return "Challenged"
        return "Blocked"

    # 1. Whitelist always bypasses
    for r in ips:
        if r.get("enabled", True) and r.get("list") == "Whitelist" and _ip_matches(ip, r.get("address", "")):
            return {"matched": False, "action": "Allowed", "type": "Whitelist", "rule": f"Whitelisted IP ({r['address']})"}

    # 2. Blacklist
    for r in ips:
        if r.get("enabled", True) and r.get("list") == "Blacklist" and _ip_matches(ip, r.get("address", "")):
            return {"matched": True, "action": _resolve_action("Block"), "type": "IP Blacklist", "rule": f"Blacklisted ({r['address']})"}

    # 3. Region block
    region = _infer_region(ip)
    blocked_regions = cfg.get("blocked_regions") or []
    if region in blocked_regions:
        return {"matched": True, "action": _resolve_action("Block"), "type": "Region block", "rule": f"Blocked region ({region})"}

    # 4. Custom rules
    for rule in rules:
        if not rule.get("enabled", True):
            continue
        field = rule.get("field", "URL")
        operator = rule.get("operator", "Contains")
        pattern = str(rule.get("value", ""))
        if not pattern:
            continue
        haystack = path if field == "URL" else (user_agent if field == "User-Agent" else (body if field == "Body" else headers_text))
        hit = False
        if operator == "Equals":
            hit = haystack.lower() == pattern.lower()
        elif operator == "Regex":
            try:
                hit = bool(re.search(pattern, haystack, re.IGNORECASE))
            except re.error:
                hit = pattern.lower() in haystack.lower()
        else:
            hit = pattern.lower() in haystack.lower()
        if hit:
            return {
                "matched": True,
                "action": _resolve_action(rule.get("action", "Block")),
                "type": "Custom rule",
                "rule": rule.get("name", "Custom Rule"),
            }

    # 5. Built-in protection modules
    features = cfg.get("features") or DEFAULT_PROTECTIONS
    combined = f"{path} {body}"

    if features.get("SQL injection protection", True) and _SQLI_RE.search(combined):
        return {"matched": True, "action": _resolve_action("Block"), "type": "SQL injection", "rule": "SQLi Signature"}

    if features.get("XSS protection", True) and _XSS_RE.search(combined):
        return {"matched": True, "action": _resolve_action("Block"), "type": "XSS attack", "rule": "XSS Signature"}

    if features.get("Block malicious scans", True) and (_SCAN_RE.search(path) or _SCAN_RE.search(user_agent)):
        return {"matched": True, "action": _resolve_action("Block"), "type": "Malicious scan", "rule": "Scanner / Sensitive Probe"}

    if features.get("Keyword blocking", True) and _KEYWORD_RE.search(combined):
        return {"matched": True, "action": _resolve_action("Block"), "type": "Keyword match", "rule": "Dangerous Command Keyword"}

    return {"matched": False, "action": "Allowed", "type": "None", "rule": "Clean request"}


class WafService:
    @classmethod
    async def load_state(cls, db: AsyncSession) -> Tuple[Dict[str, Any], List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
        config = await _get_setting_json(db, "waf_config", DEFAULT_CONFIG)
        # Ensure all keys present
        merged_cfg = dict(DEFAULT_CONFIG)
        merged_cfg.update(config or {})
        merged_features = dict(DEFAULT_PROTECTIONS)
        merged_features.update(merged_cfg.get("features") or {})
        merged_cfg["features"] = merged_features

        ip_rules = await _get_setting_json(db, "waf_ip_rules", DEFAULT_IP_RULES)
        custom_rules = await _get_setting_json(db, "waf_custom_rules", DEFAULT_CUSTOM_RULES)
        events = await _get_setting_json(db, "waf_events", [])

        _RUNTIME_CACHE["config"] = merged_cfg
        _RUNTIME_CACHE["ip_rules"] = ip_rules
        _RUNTIME_CACHE["custom_rules"] = custom_rules
        _RUNTIME_CACHE["loaded"] = True
        return merged_cfg, ip_rules, custom_rules, events

    @classmethod
    async def save_config(cls, db: AsyncSession, patch: Dict[str, Any]) -> Dict[str, Any]:
        cfg, ip_rules, custom_rules, _events = await cls.load_state(db)
        for key in ("enabled", "mode", "cc_limit", "block_duration", "blocked_regions", "site_states"):
            if key in patch and patch[key] is not None:
                cfg[key] = patch[key]
        if "features" in patch and isinstance(patch["features"], dict):
            feats = dict(cfg.get("features") or DEFAULT_PROTECTIONS)
            feats.update(patch["features"])
            cfg["features"] = feats
        await _set_setting_json(db, "waf_config", cfg, "CrossPanel WAF global configuration")
        _RUNTIME_CACHE["config"] = cfg
        await asyncio.to_thread(generate_nginx_waf_config, cfg, ip_rules, custom_rules)
        append_panel_log("Panel", "waf/config", f"Updated WAF config (enabled={cfg['enabled']}, mode={cfg['mode']}, cc_limit={cfg['cc_limit']})", "Info")
        return cfg

    @classmethod
    async def save_ip_rules(cls, db: AsyncSession, ip_rules: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        cfg, _old, custom_rules, _events = await cls.load_state(db)
        await _set_setting_json(db, "waf_ip_rules", ip_rules, "CrossPanel WAF IP blacklist/whitelist")
        _RUNTIME_CACHE["ip_rules"] = ip_rules
        await asyncio.to_thread(generate_nginx_waf_config, cfg, ip_rules, custom_rules)
        return ip_rules

    @classmethod
    async def save_custom_rules(cls, db: AsyncSession, custom_rules: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        cfg, ip_rules, _old, _events = await cls.load_state(db)
        await _set_setting_json(db, "waf_custom_rules", custom_rules, "CrossPanel WAF custom rules")
        _RUNTIME_CACHE["custom_rules"] = custom_rules
        await asyncio.to_thread(generate_nginx_waf_config, cfg, ip_rules, custom_rules)
        return custom_rules

    @classmethod
    async def append_event(cls, db: AsyncSession, event: Dict[str, Any]) -> Dict[str, Any]:
        _cfg, _ips, _rules, events = await cls.load_state(db)
        next_id = max((int(e.get("id", 0)) for e in events), default=0) + 1
        now = datetime.datetime.now()
        entry = {
            "id": next_id,
            "time": event.get("time") or now.strftime("%H:%M:%S"),
            "timestamp": event.get("timestamp") or now.isoformat(),
            "ip": event.get("ip", "127.0.0.1"),
            "site": event.get("site", "panel"),
            "type": event.get("type", "Custom rule"),
            "region": event.get("region") or _infer_region(event.get("ip", "127.0.0.1")),
            "path": event.get("path", "/"),
            "action": event.get("action", "Blocked"),
            "rule": event.get("rule", ""),
            "user_agent": event.get("user_agent", ""),
            "source": event.get("source", "live"),
        }
        events.append(entry)
        # Keep most recent 500 events
        if len(events) > 500:
            events = events[-500:]
        await _set_setting_json(db, "waf_events", events, "CrossPanel WAF security events")
        return entry

    @classmethod
    async def scan_real_logs(cls, db: AsyncSession) -> Dict[str, Any]:
        cfg, ip_rules, custom_rules, existing_events = await cls.load_state(db)
        cc_limit = max(10, int(cfg.get("cc_limit", 120)))

        # Candidate real log files across Linux/macOS + CrossPanel managed logs
        candidates: List[Tuple[str, str]] = [
            ("nginx/access", "/var/log/nginx/access.log"),
            ("nginx/error", "/var/log/nginx/error.log"),
            ("nginx/access", "/opt/homebrew/var/log/nginx/access.log"),
            ("nginx/error", "/opt/homebrew/var/log/nginx/error.log"),
            ("nginx/access", "/usr/local/var/log/nginx/access.log"),
            ("apache/access", "/var/log/apache2/access.log"),
            ("panel/api", str(_DATA_DIR / "logs" / "panel.log")),
        ]
        if os.path.isdir(settings.PROJECTS_DIR):
            for proj in sorted(os.listdir(settings.PROJECTS_DIR)):
                pdir = os.path.join(settings.PROJECTS_DIR, proj)
                if os.path.isdir(pdir):
                    for fn in ("access.log", "error.log", "runtime.log"):
                        fp = os.path.join(pdir, fn)
                        if os.path.isfile(fp):
                            candidates.append((proj, fp))

        def _do_scan() -> Tuple[int, List[str], List[Dict[str, Any]], Dict[int, Dict[str, int]]]:
            lines_scanned = 0
            files_scanned: List[str] = []
            detected: List[Dict[str, Any]] = []
            hourly: Dict[int, Dict[str, int]] = {h: {"allowed": 0, "blocked": 0} for h in range(24)}
            ip_counts: Counter = Counter()

            for site_label, path_str in candidates:
                if not os.path.isfile(path_str) or not os.access(path_str, os.R_OK):
                    continue
                files_scanned.append(path_str)
                try:
                    with open(path_str, "r", encoding="utf-8", errors="replace") as f:
                        tail = f.readlines()[-1000:]
                except Exception:
                    continue

                for line in tail:
                    raw = line.strip()
                    if not raw:
                        continue
                    lines_scanned += 1
                    hour_idx = datetime.datetime.now().hour
                    ip = "127.0.0.1"
                    req_path = "/"
                    ua = ""
                    ts_display = datetime.datetime.now().strftime("%H:%M:%S")

                    m_acc = _ACCESS_LOG_RE.match(raw)
                    m_pan = _PANEL_LOG_RE.match(raw) if not m_acc else None
                    if m_acc:
                        ip = m_acc.group("ip")
                        req_path = m_acc.group("path")
                        ua = m_acc.group("ua") or ""
                        ts_raw = m_acc.group("ts")
                        hm = re.search(r":(\d{2}):(\d{2}):(\d{2})", ts_raw)
                        if hm:
                            hour_idx = int(hm.group(1)) % 24
                            ts_display = f"{hm.group(1)}:{hm.group(2)}:{hm.group(3)}"
                    elif m_pan:
                        ip = m_pan.group("ip")
                        req_path = m_pan.group("path")
                        ts_part = m_pan.group("ts")[11:19]
                        ts_display = ts_part
                        try:
                            hour_idx = int(ts_part[:2]) % 24
                        except Exception:
                            pass
                    else:
                        continue

                    ip_counts[ip] += 1
                    verdict = evaluate_request(
                        ip=ip,
                        path=req_path,
                        user_agent=ua,
                        config=cfg,
                        ip_rules=ip_rules,
                        custom_rules=custom_rules,
                    )
                    if verdict["matched"]:
                        hourly[hour_idx]["blocked"] += 1
                        detected.append({
                            "time": ts_display,
                            "timestamp": datetime.datetime.now().isoformat(),
                            "ip": ip,
                            "site": site_label,
                            "type": verdict["type"],
                            "region": _infer_region(ip),
                            "path": req_path[:180],
                            "action": verdict["action"],
                            "rule": verdict["rule"],
                            "user_agent": ua[:120],
                            "source": os.path.basename(path_str),
                        })
                    else:
                        hourly[hour_idx]["allowed"] += 1

            # Check CC bursts from scanned logs
            if (cfg.get("features") or {}).get("Defend against CC attacks", True):
                for ip, cnt in ip_counts.items():
                    if cnt > cc_limit and not any(
                        r.get("enabled", True) and r.get("list") == "Whitelist" and _ip_matches(ip, r.get("address", ""))
                        for r in ip_rules
                    ):
                        detected.append({
                            "time": datetime.datetime.now().strftime("%H:%M:%S"),
                            "timestamp": datetime.datetime.now().isoformat(),
                            "ip": ip,
                            "site": "global",
                            "type": "CC attack",
                            "region": _infer_region(ip),
                            "path": f"({cnt} requests > {cc_limit} RPM)",
                            "action": "Rate limited" if cfg.get("mode") == "Block" else "Logged",
                            "rule": f"CC Threshold ({cc_limit}/min)",
                            "user_agent": "",
                            "source": "log-scanner",
                        })

            return lines_scanned, files_scanned, detected, hourly

        lines_scanned, files_scanned, detected, hourly = await asyncio.to_thread(_do_scan)

        # Deduplicate against existing events by (time, ip, path, type)
        existing_sigs = {(e.get("time"), e.get("ip"), e.get("path"), e.get("type")) for e in existing_events}
        next_id = max((int(e.get("id", 0)) for e in existing_events), default=0) + 1
        new_count = 0
        for item in detected:
            sig = (item["time"], item["ip"], item["path"], item["type"])
            if sig not in existing_sigs:
                item["id"] = next_id
                next_id += 1
                existing_events.append(item)
                existing_sigs.add(sig)
                new_count += 1

        if len(existing_events) > 500:
            existing_events = existing_events[-500:]
        await _set_setting_json(db, "waf_events", existing_events, "CrossPanel WAF security events")

        # Save scanned traffic stats
        scan_stats = {
            "last_scan": datetime.datetime.now().isoformat(),
            "lines_scanned": lines_scanned,
            "files_scanned": files_scanned,
            "hourly": hourly,
        }
        await _set_setting_json(db, "waf_scan_stats", scan_stats, "CrossPanel WAF latest log scan stats")
        append_panel_log("Panel", "waf/scan", f"WAF scanned {lines_scanned} lines across {len(files_scanned)} files; {new_count} new threats detected", "Info" if new_count == 0 else "Warning")

        return {
            "lines_scanned": lines_scanned,
            "files_scanned": files_scanned,
            "new_threats": new_count,
            "total_events": len(existing_events),
            "last_scan": scan_stats["last_scan"],
        }

    @classmethod
    async def get_overview(cls, db: AsyncSession) -> Dict[str, Any]:
        cfg, ip_rules, custom_rules, events = await cls.load_state(db)
        scan_stats = await _get_setting_json(db, "waf_scan_stats", {})
        nginx_info = await asyncio.to_thread(detect_nginx_status)

        # Ensure Nginx WAF include file exists on disk
        if not NGINX_WAF_CONF.exists():
            await asyncio.to_thread(generate_nginx_waf_config, cfg, ip_rules, custom_rules)

        # Gather REAL websites from SQLite (Website + TunnelConfig + DeployedApp)
        sites: List[Dict[str, Any]] = []
        seen_domains = set()
        site_states = cfg.get("site_states") or {}

        event_counts_by_site: Counter = Counter(e.get("site", "") for e in events)

        res_w = await db.execute(select(Website))
        for w in res_w.scalars().all():
            dom = w.domain
            if not dom or dom in seen_domains:
                continue
            seen_domains.add(dom)
            srv = "Nginx"
            if getattr(w, "runtime", "") and "apache" in str(w.runtime).lower():
                srv = "Apache"
            elif getattr(w, "runtime", "") and "caddy" in str(w.runtime).lower():
                srv = "Caddy"
            blocked = event_counts_by_site.get(dom, 0)
            sites.append({
                "name": dom,
                "server": srv,
                "source": "Website",
                "status": getattr(w, "status", "Running") or "Running",
                "requests": max(blocked, int(scan_stats.get("lines_scanned", 0) // max(1, len(seen_domains)))),
                "blocked": blocked,
                "protected": bool(site_states.get(dom, True)) if srv == "Nginx" else False,
            })

        res_t = await db.execute(select(TunnelConfig))
        for t in res_t.scalars().all():
            dom = (t.custom_domain or "").strip()
            if not dom and t.public_url:
                dom = t.public_url.replace("https://", "").replace("http://", "").split("/")[0]
            if not dom or dom in seen_domains:
                continue
            seen_domains.add(dom)
            blocked = event_counts_by_site.get(dom, 0)
            sites.append({
                "name": dom,
                "server": "Nginx",
                "source": f"Tunnel ({t.tunnel_type})",
                "status": t.status or "Stopped",
                "requests": blocked,
                "blocked": blocked,
                "protected": bool(site_states.get(dom, True)),
            })

        res_a = await db.execute(select(DeployedApp))
        for app_row in res_a.scalars().all():
            dom = (getattr(app_row, "domain", "") or app_row.name or "").strip()
            if not dom or dom in seen_domains:
                continue
            seen_domains.add(dom)
            blocked = event_counts_by_site.get(dom, 0)
            sites.append({
                "name": dom,
                "server": "Nginx",
                "source": "Deployed App",
                "status": getattr(app_row, "status", "Ready") or "Ready",
                "requests": blocked,
                "blocked": blocked,
                "protected": bool(site_states.get(dom, True)),
            })

        # Build 24h traffic series from scan_stats + events
        hourly_raw = scan_stats.get("hourly") or {}
        events_by_hour: Counter = Counter()
        for e in events:
            t_str = str(e.get("time", ""))
            if len(t_str) >= 2 and t_str[:2].isdigit():
                events_by_hour[int(t_str[:2]) % 24] += 1

        traffic_24h = []
        total_allowed = 0
        total_blocked = 0
        for h in range(24):
            bucket = hourly_raw.get(str(h)) or hourly_raw.get(h) or {}
            allowed = int(bucket.get("allowed", 0))
            blocked = max(int(bucket.get("blocked", 0)), events_by_hour.get(h, 0))
            total_allowed += allowed
            total_blocked += blocked
            traffic_24h.append({"hour": f"{h:02d}:00", "allowed": allowed, "blocked": blocked})

        total_requests = total_allowed + total_blocked
        block_rate = round((total_blocked / total_requests) * 100, 2) if total_requests > 0 else 0.0

        # Top attack types, regions, and offending IPs
        type_counts = Counter(e.get("type", "Unknown") for e in events)
        region_counts = Counter(e.get("region", "Other") for e in events)
        ip_counts = Counter(e.get("ip", "unknown") for e in events)

        attack_breakdown = [
            {"type": k, "count": v, "action": cfg.get("mode", "Block")}
            for k, v in type_counts.most_common(10)
        ]
        regions_summary = [{"name": k, "count": v} for k, v in region_counts.most_common(10)]
        top_ips = []
        map_points = []
        latest_type_by_ip: Dict[str, str] = {}
        latest_action_by_ip: Dict[str, str] = {}
        for ev in events:
            ev_ip = ev.get("ip", "")
            if ev_ip:
                latest_type_by_ip[ev_ip] = ev.get("type", "Unknown")
                latest_action_by_ip[ev_ip] = ev.get("action", "Blocked")

        for ip_addr, cnt in ip_counts.most_common(25):
            geo = _infer_geo(ip_addr)
            if len(top_ips) < 10:
                top_ips.append({"ip": ip_addr, "count": cnt, "region": geo["region"]})
            map_points.append({
                "ip": ip_addr,
                "count": cnt,
                "region": geo["region"],
                "lat": geo["lat"],
                "lon": geo["lon"],
                "type": latest_type_by_ip.get(ip_addr, "Threat"),
                "action": latest_action_by_ip.get(ip_addr, "Blocked"),
            })

        server_location = {"label": "Protected Server", "lat": 11.56, "lon": 104.92}

        nginx_site_count = sum(1 for s in sites if s["server"] == "Nginx")

        return {
            "config": cfg,
            "nginx": nginx_info,
            "summary": {
                "requests_today": total_requests,
                "allowed_today": total_allowed,
                "blocked_today": total_blocked,
                "block_rate": block_rate,
                "nginx_websites": nginx_site_count,
                "total_websites": len(sites),
                "total_events": len(events),
                "active_custom_rules": sum(1 for r in custom_rules if r.get("enabled", True)),
                "blacklisted_ips": sum(1 for r in ip_rules if r.get("enabled", True) and r.get("list") == "Blacklist"),
                "whitelisted_ips": sum(1 for r in ip_rules if r.get("enabled", True) and r.get("list") == "Whitelist"),
                "last_scan": scan_stats.get("last_scan"),
                "lines_scanned": int(scan_stats.get("lines_scanned", 0)),
                "files_scanned_count": len(scan_stats.get("files_scanned") or []),
            },
            "sites": sites,
            "traffic": traffic_24h,
            "events": list(reversed(events[-100:])),
            "ip_rules": ip_rules,
            "custom_rules": custom_rules,
            "regions": regions_summary,
            "top_ips": top_ips,
            "map_points": map_points,
            "server_location": server_location,
            "attack_breakdown": attack_breakdown,
        }
