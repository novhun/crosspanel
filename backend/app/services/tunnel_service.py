import asyncio
import base64
import json
import os
import re
import secrets
import shutil
import subprocess
from datetime import datetime
from typing import Any, Dict, List, Optional

import httpx
import psutil
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.settings import CloudConnection, TunnelConfig
from app.services.docker_service import DockerService
from app.services.package_manager import PackageManagerService, get_os_type

TUNNELS_LOG_DIR = os.path.join(settings.DATA_DIR, "tunnels")
os.makedirs(TUNNELS_LOG_DIR, exist_ok=True)


class TunnelProvisionError(Exception):
    """Raised when Cloud Connect API provisioning or client launch fails."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _mask_secret(token: str) -> str:
    if not token:
        return ""
    if len(token) <= 10:
        return "••••••••"
    return f"{token[:4]}••••{token[-4:]}"


def _sanitize_log_text(text: str, secrets_to_mask: Optional[List[str]] = None) -> str:
    out = text or ""
    for sec in secrets_to_mask or []:
        if sec and len(sec) > 6:
            out = out.replace(sec, _mask_secret(sec))
    return out


class TunnelService:
    # In-memory process registry keyed by tunnel DB ID (or fallback key)
    _active_procs: Dict[str, asyncio.subprocess.Process] = {}
    _log_tasks: Dict[str, asyncio.Task] = {}
    _active_tunnels: Dict[str, Dict[str, Any]] = {}

    @classmethod
    def log_path(cls, tunnel_key: Any) -> str:
        safe_key = re.sub(r"[^a-zA-Z0-9_.-]+", "_", str(tunnel_key))
        os.makedirs(TUNNELS_LOG_DIR, exist_ok=True)
        return os.path.join(TUNNELS_LOG_DIR, f"tunnel_{safe_key}.log")

    @classmethod
    def append_log(cls, tunnel_key: Any, message: str, secrets_to_mask: Optional[List[str]] = None) -> None:
        path = cls.log_path(tunnel_key)
        ts = datetime.utcnow().strftime("%H:%M:%S")
        safe = _sanitize_log_text((message or "").rstrip("\n"), secrets_to_mask)
        try:
            with open(path, "a", encoding="utf-8", errors="ignore") as f:
                for line in safe.splitlines() or [""]:
                    f.write(f"[{ts}] {line}\n")
        except Exception:
            pass

    @classmethod
    def clear_log(cls, tunnel_key: Any) -> None:
        path = cls.log_path(tunnel_key)
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write("")
        except Exception:
            pass

    @classmethod
    def read_logs(cls, tunnel_key: Any, tail: int = 200) -> str:
        path = cls.log_path(tunnel_key)
        if not os.path.isfile(path):
            return ""
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                lines = f.readlines()
            return "".join(lines[-tail:])
        except Exception:
            return ""

    @classmethod
    def is_pid_alive(cls, pid: Optional[int]) -> bool:
        if not pid or pid <= 0:
            return False
        try:
            if not psutil.pid_exists(pid):
                return False
            proc = psutil.Process(pid)
            return proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE
        except Exception:
            return False

    @classmethod
    async def is_container_running(cls, container_name: str) -> bool:
        docker_bin = DockerService.resolve_docker_bin()
        if not docker_bin:
            return False
        try:
            proc = await asyncio.create_subprocess_exec(
                docker_bin, "inspect", "-f", "{{.State.Running}}", container_name,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=4.0)
            return proc.returncode == 0 and out.decode("utf-8", errors="ignore").strip().lower() == "true"
        except Exception:
            return False

    @classmethod
    async def _probe_binary_version(cls, binary_path: Optional[str], args: List[str]) -> str:
        if not binary_path:
            return ""
        try:
            proc = await asyncio.create_subprocess_exec(
                binary_path, *args,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=4.0)
            line = out.decode("utf-8", errors="ignore").splitlines()[0].strip()
            return line[:64]
        except Exception:
            return ""

    @classmethod
    async def get_clients_status(cls) -> Dict[str, Any]:
        os_name = get_os_type()
        cf_info = await PackageManagerService.detect_package("cloudflared")
        ng_info = await PackageManagerService.detect_package("ngrok")
        frps_info = await PackageManagerService.detect_package("frps")
        frpc_info = await PackageManagerService.detect_package("frpc")
        docker_avail = await DockerService.is_docker_running()

        if cf_info.get("installed") and cf_info.get("binary_path"):
            v = await cls._probe_binary_version(cf_info["binary_path"], ["--version"])
            if v:
                cf_info["version"] = v.replace("cloudflared version ", "").split(" (")[0]
        if ng_info.get("installed") and ng_info.get("binary_path"):
            v = await cls._probe_binary_version(ng_info["binary_path"], ["version"])
            if v:
                ng_info["version"] = v.replace("ngrok version ", "").strip()
        if frps_info.get("installed") and frps_info.get("binary_path"):
            v = await cls._probe_binary_version(frps_info["binary_path"], ["--version"])
            if v:
                frps_info["version"] = v.strip()
        if frpc_info.get("installed") and frpc_info.get("binary_path"):
            v = await cls._probe_binary_version(frpc_info["binary_path"], ["--version"])
            if v:
                frpc_info["version"] = v.strip()

        return {
            "os_type": os_name,
            "docker_available": docker_avail,
            "clients": {
                "cloudflare": {
                    "provider": "Cloudflare",
                    "binary": "cloudflared",
                    **cf_info,
                },
                "ngrok": {
                    "provider": "Ngrok",
                    "binary": "ngrok",
                    **ng_info,
                },
                "frps": {
                    "provider": "FRP Server (Admin)",
                    "binary": "frps",
                    **frps_info,
                },
                "frpc": {
                    "provider": "FRP Client",
                    "binary": "frpc",
                    **frpc_info,
                },
            },
        }

    @classmethod
    async def discover_cloud_resources(
        cls,
        conn: CloudConnection,
        account_id: str = "",
        db: Optional[AsyncSession] = None,
    ) -> Dict[str, Any]:
        from app.controllers.cloud_controller import _cloud_http, _extract_api_error

        prov = (conn.provider or "").lower()
        warnings: List[str] = []

        if prov == "cloudflare":
            try:
                cmeta = json.loads(conn.meta_json or "{}")
                if not isinstance(cmeta, dict):
                    cmeta = {}
            except Exception:
                cmeta = {}
            meta_acct = str(
                cmeta.get("account_id")
                or (conn.region if re.fullmatch(r"[a-f0-9]{32}", (conn.region or "").strip(), flags=re.I) else "")
                or ""
            ).strip()

            accounts: List[Dict[str, Any]] = []
            if meta_acct:
                accounts.append({
                    "id": meta_acct,
                    "name": str(cmeta.get("account_name") or f"Configured Account ({meta_acct[:8]}…)"),
                })

            acc_res = await _cloud_http(conn, "GET", "/accounts?per_page=20")
            if acc_res.get("ok") and isinstance(acc_res.get("data"), dict):
                seen_ids = {a["id"] for a in accounts}
                for acc in acc_res["data"].get("result", []) or []:
                    aid = str(acc.get("id", "") or "")
                    if aid and aid not in seen_ids:
                        seen_ids.add(aid)
                        accounts.append({"id": aid, "name": acc.get("name", "")})
            elif not meta_acct:
                warnings.append(_extract_api_error(acc_res, "Accounts lookup"))

            selected_account = (
                account_id.strip()
                or meta_acct
                or (accounts[0]["id"] if accounts else "")
            )

            z_path = f"/zones?account.id={selected_account}&per_page=50" if selected_account else "/zones?per_page=50"
            zone_res = await _cloud_http(conn, "GET", z_path)
            if not zone_res.get("ok") and selected_account:
                zone_res = await _cloud_http(conn, "GET", "/zones?per_page=50")

            zones: List[Dict[str, Any]] = []
            if zone_res.get("ok") and isinstance(zone_res.get("data"), dict):
                for z in zone_res["data"].get("result", []) or []:
                    zones.append({
                        "id": z.get("id", ""),
                        "name": z.get("name", ""),
                        "status": z.get("status", "active"),
                        "account_id": (z.get("account") or {}).get("id", ""),
                    })
            else:
                warnings.append(_extract_api_error(zone_res, "Zones lookup"))

            if not selected_account and zones:
                selected_account = zones[0].get("account_id", "")

            cf_tunnels: List[Dict[str, Any]] = []
            if selected_account:
                tun_res = await _cloud_http(
                    conn,
                    "GET",
                    f"/accounts/{selected_account}/cfd_tunnel?is_deleted=false&per_page=50",
                )
                if tun_res.get("ok") and isinstance(tun_res.get("data"), dict):
                    for t in tun_res["data"].get("result", []) or []:
                        cf_tunnels.append({
                            "id": t.get("id", ""),
                            "name": t.get("name", ""),
                            "status": t.get("status", "inactive"),
                            "remote_config": bool(t.get("remote_config")),
                        })
                else:
                    warnings.append(_extract_api_error(tun_res, "Cloudflare Tunnels lookup"))

            if not accounts and not zones and not cf_tunnels and warnings:
                raise TunnelProvisionError(warnings[0], status_code=502)

            # Match the best Cloudflare Tunnel for the current host device
            import platform
            import socket
            raw_hostname = (socket.gethostname() or "").strip()
            clean_host = re.sub(r"\.local$", "", raw_hostname, flags=re.IGNORECASE).strip()
            host_tokens = {
                tok
                for tok in re.split(r"[^a-z0-9]+", clean_host.lower())
                if len(tok) >= 2 and tok not in ("my", "the", "local", "lan", "home", "mrs", "mr", "ms", "pc")
            }
            os_name = platform.system().lower()
            existing_local_ids = set()
            if db is not None:
                try:
                    ex_res = await db.execute(
                        select(TunnelConfig.cloud_tunnel_id).where(
                            TunnelConfig.tunnel_type == "cloudflare",
                            TunnelConfig.cloud_tunnel_id != "",
                        )
                    )
                    existing_local_ids = {str(r[0]).strip() for r in ex_res.all() if r and r[0]}
                except Exception:
                    pass

            recommended_id = ""
            recommended_name = ""
            best_score = 0
            for t in cf_tunnels:
                tid = str(t.get("id") or "")
                tname = str(t.get("name") or "")
                tlow = tname.lower()
                t_tokens = {tok for tok in re.split(r"[^a-z0-9]+", tlow) if len(tok) >= 2}
                score = 0
                if tid and tid in existing_local_ids:
                    score += 100
                if clean_host and clean_host.lower() in tlow:
                    score += 50
                overlap = host_tokens & t_tokens
                score += len(overlap) * 20
                if os_name == "darwin" and any(k in tlow for k in ("mac", "macbook", "darwin")):
                    score += 10
                elif os_name == "linux" and any(k in tlow for k in ("linux", "ubuntu", "debian")):
                    score += 5
                elif os_name == "windows" and any(k in tlow for k in ("win", "windows")):
                    score += 5
                if any(k in tlow for k in ("crosspanel", "onepanel")):
                    score += 8
                if str(t.get("status") or "").lower() in ("healthy", "active"):
                    score += 4
                if score > best_score:
                    best_score = score
                    recommended_id = tid
                    recommended_name = tname

            return {
                "provider": "cloudflare",
                "connection_id": conn.id,
                "connection_name": conn.name,
                "accounts": accounts,
                "selected_account_id": selected_account,
                "zones": zones,
                "tunnels": cf_tunnels,
                "recommended_tunnel_id": recommended_id if best_score >= 10 else "",
                "recommended_tunnel_name": recommended_name if best_score >= 10 else "",
                "host_device": clean_host or raw_hostname,
                "warnings": warnings,
            }

        if prov == "ngrok":
            rd_res = await _cloud_http(conn, "GET", "/reserved_domains?limit=50")
            ep_res = await _cloud_http(conn, "GET", "/endpoints?limit=50")
            cred_res = await _cloud_http(conn, "GET", "/credentials?limit=25")

            reserved_domains: List[Dict[str, Any]] = []
            if rd_res.get("ok") and isinstance(rd_res.get("data"), dict):
                for d in rd_res["data"].get("reserved_domains", []) or []:
                    reserved_domains.append({
                        "id": d.get("id", ""),
                        "domain": d.get("domain", ""),
                        "region": d.get("region", ""),
                        "cname_target": d.get("cname_target", ""),
                    })
            else:
                warnings.append(_extract_api_error(rd_res, "Reserved domains lookup"))

            endpoints: List[Dict[str, Any]] = []
            if ep_res.get("ok") and isinstance(ep_res.get("data"), dict):
                for e in ep_res["data"].get("endpoints", []) or []:
                    endpoints.append({
                        "id": e.get("id", ""),
                        "url": e.get("url", ""),
                        "hostport": e.get("hostport", ""),
                        "proto": e.get("proto", "https"),
                    })
            else:
                warnings.append(_extract_api_error(ep_res, "Endpoints lookup"))

            credentials: List[Dict[str, Any]] = []
            if cred_res.get("ok") and isinstance(cred_res.get("data"), dict):
                for c in cred_res["data"].get("credentials", []) or []:
                    credentials.append({
                        "id": c.get("id", ""),
                        "description": c.get("description", ""),
                    })

            if not reserved_domains and not endpoints and not credentials and warnings:
                raise TunnelProvisionError(warnings[0], status_code=502)

            try:
                meta = json.loads(conn.meta_json or "{}")
            except Exception:
                meta = {}

            return {
                "provider": "ngrok",
                "connection_id": conn.id,
                "connection_name": conn.name,
                "reserved_domains": reserved_domains,
                "endpoints": endpoints,
                "credentials": credentials,
                "has_authtoken": bool(meta.get("authtoken")),
                "warnings": warnings,
            }

        if prov == "frp":
            info_res = await _cloud_http(conn, "GET", "/api/serverinfo")
            if not info_res.get("ok"):
                raise TunnelProvisionError(_extract_api_error(info_res, "FRP Server Admin API"), status_code=502)
            sdata = info_res.get("data") if isinstance(info_res.get("data"), dict) else {}
            proxies: List[Dict[str, Any]] = []
            for ptype in ("tcp", "udp", "http", "https", "stcp", "xtcp"):
                pr_res = await _cloud_http(conn, "GET", f"/api/proxy/{ptype}")
                if pr_res.get("ok") and isinstance(pr_res.get("data"), dict):
                    for item in pr_res["data"].get("proxies", []) or []:
                        proxies.append({**item, "proxy_type": ptype})
            try:
                cmeta = json.loads(conn.meta_json or "{}")
            except Exception:
                cmeta = {}
            from urllib.parse import urlparse
            parsed = urlparse(conn.base_url or "")
            return {
                "provider": "frp",
                "connection_id": conn.id,
                "connection_name": conn.name,
                "server_addr": str(cmeta.get("server_addr") or parsed.hostname or ""),
                "bind_port": int(sdata.get("bindPort") or cmeta.get("bind_port") or 7000),
                "vhost_http_port": int(sdata.get("vhostHTTPPort") or 0),
                "vhost_https_port": int(sdata.get("vhostHTTPSPort") or 0),
                "subdomain_host": str(sdata.get("subdomainHost") or ""),
                "version": str(sdata.get("version") or ""),
                "has_frp_token": bool(cmeta.get("frp_token")),
                "proxies": proxies,
                "warnings": warnings,
            }

        raise TunnelProvisionError(
            f"Cloud provider '{conn.provider}' does not natively provision Cloudflare, Ngrok, or FRP tunnels. "
            "Select a Cloudflare API v4, Ngrok API, or FRP Server Admin profile, or switch to Manual Connect.",
            status_code=400,
        )

    @classmethod
    async def provision_cloudflare_cloud_tunnel(
        cls,
        conn: CloudConnection,
        tunnel_key: Any,
        tunnel_name: str,
        domain: str,
        local_host: str,
        local_port: int,
        protocol: str = "HTTP",
        account_id: str = "",
        zone_id: str = "",
        cloud_tunnel_id: str = "",
        timeout: int = 30,
    ) -> Dict[str, Any]:
        from app.controllers.cloud_controller import _cloud_http, _extract_api_error

        cls.append_log(tunnel_key, f"Auto Cloud Connect: querying Cloudflare API via profile '{conn.name}'...")

        try:
            cmeta = json.loads(conn.meta_json or "{}")
            if not isinstance(cmeta, dict):
                cmeta = {}
        except Exception:
            cmeta = {}

        acct_id = (
            (account_id or "").strip()
            or str(cmeta.get("account_id") or "").strip()
            or (conn.region.strip() if re.fullmatch(r"[a-f0-9]{32}", (conn.region or "").strip(), flags=re.I) else "")
        )
        selected_zone_id = (zone_id or "").strip()

        zones_list: List[Dict[str, Any]] = []
        if not selected_zone_id or not acct_id:
            z_path = f"/zones?account.id={acct_id}&per_page=50" if acct_id else "/zones?per_page=50"
            z_res = await _cloud_http(conn, "GET", z_path)
            if not z_res.get("ok") and acct_id:
                z_res = await _cloud_http(conn, "GET", "/zones?per_page=50")
            if z_res.get("ok") and isinstance(z_res.get("data"), dict):
                zones_list = z_res["data"].get("result", []) or []

        if not acct_id:
            acc_res = await _cloud_http(conn, "GET", "/accounts?per_page=20")
            if acc_res.get("ok") and isinstance(acc_res.get("data"), dict):
                accts = acc_res["data"].get("result", []) or []
                if accts:
                    acct_id = str(accts[0].get("id") or "")
            if not acct_id and zones_list:
                acct_id = str((zones_list[0].get("account") or {}).get("id") or "")

        if not acct_id:
            raise TunnelProvisionError(
                "Could not determine Cloudflare Account ID from your Cloud Connect profile. "
                "Ensure your Cloudflare API Token has Account:Read + Account:Cloudflare Tunnel:Edit permissions.",
                status_code=400,
            )

        clean_domain = (domain or "").strip().lower()
        if clean_domain and not selected_zone_id and zones_list:
            # Longest suffix match against user's Cloudflare DNS zones
            matches = [
                z for z in zones_list
                if clean_domain == str(z.get("name", "")).lower()
                or clean_domain.endswith("." + str(z.get("name", "")).lower())
            ]
            if matches:
                matches.sort(key=lambda z: len(str(z.get("name", ""))), reverse=True)
                selected_zone_id = str(matches[0].get("id") or "")

        cf_tunnel_id = (cloud_tunnel_id or "").strip()
        if cf_tunnel_id:
            cls.append_log(tunnel_key, f"Reusing Cloudflare Tunnel ID {cf_tunnel_id} on account {acct_id}...")
        else:
            safe_cf_name = re.sub(r"[^a-zA-Z0-9-]+", "-", tunnel_name or f"cp-{tunnel_port_tag(local_port)}").strip("-")[:55]
            safe_cf_name = safe_cf_name or f"crosspanel-{secrets.token_hex(3)}"
            tunnel_secret = base64.b64encode(os.urandom(32)).decode("ascii")
            cls.append_log(tunnel_key, f"Creating Cloudflare Named Tunnel '{safe_cf_name}' via API...")
            create_res = await _cloud_http(
                conn,
                "POST",
                f"/accounts/{acct_id}/cfd_tunnel",
                json_body={
                    "name": safe_cf_name,
                    "tunnel_secret": tunnel_secret,
                    "config_src": "cloudflare",
                },
            )
            if not create_res.get("ok"):
                err = _extract_api_error(create_res, "Failed to create Cloudflare Tunnel via API")
                cls.append_log(tunnel_key, f"ERROR: {err}")
                raise TunnelProvisionError(
                    f"{err}. Verify your Cloudflare API token has 'Account: Cloudflare Tunnel: Edit' scope.",
                    status_code=502,
                )
            cf_data = (create_res.get("data") or {}).get("result") or {}
            cf_tunnel_id = str(cf_data.get("id") or "")
            if not cf_tunnel_id:
                raise TunnelProvisionError("Cloudflare API created tunnel without returning a tunnel ID.", status_code=502)

        cf_origin_host = "127.0.0.1" if (local_host or "").strip().lower() == "localhost" else (local_host or "127.0.0.1")
        origin_url = f"{(protocol or 'HTTP').lower()}://{cf_origin_host}:{int(local_port)}"
        new_rule: Dict[str, Any] = {
            "service": origin_url,
            "originRequest": {
                "noTLSVerify": (protocol or "HTTP").upper() == "HTTPS",
                "connectTimeout": max(1, min(600, int(timeout or 30))),
            },
        }
        if clean_domain:
            new_rule["hostname"] = clean_domain

        existing_ingress: List[Dict[str, Any]] = []
        if cloud_tunnel_id and clean_domain:
            cur_cfg_res = await _cloud_http(
                conn,
                "GET",
                f"/accounts/{acct_id}/cfd_tunnel/{cf_tunnel_id}/configurations",
            )
            if cur_cfg_res.get("ok") and isinstance(cur_cfg_res.get("data"), dict):
                cur_cfg = ((cur_cfg_res["data"].get("result") or {}).get("config")) or {}
                for rule in cur_cfg.get("ingress", []) or []:
                    if not isinstance(rule, dict):
                        continue
                    rhost = str(rule.get("hostname") or "").strip().lower()
                    if rhost and rhost != clean_domain:
                        existing_ingress.append(rule)

        ingress: List[Dict[str, Any]] = [new_rule] + existing_ingress
        if clean_domain:
            ingress.append({"service": "http_status:404"})

        cls.append_log(tunnel_key, f"Updating Cloudflare Tunnel ingress -> {clean_domain or '*'} -> {origin_url}...")
        cfg_res = await _cloud_http(
            conn,
            "PUT",
            f"/accounts/{acct_id}/cfd_tunnel/{cf_tunnel_id}/configurations",
            json_body={"config": {"ingress": ingress}},
        )
        if not cfg_res.get("ok"):
            err = _extract_api_error(cfg_res, "Failed to update tunnel ingress config")
            cls.append_log(tunnel_key, f"ERROR: {err}")
            raise TunnelProvisionError(err, status_code=502)

        dns_record_id = ""
        dns_warning = ""
        if clean_domain and selected_zone_id:
            target_cname = f"{cf_tunnel_id}.cfargotunnel.com"
            cls.append_log(tunnel_key, f"Syncing Cloudflare DNS CNAME: {clean_domain} -> {target_cname}...")
            existing_dns = await _cloud_http(
                conn,
                "GET",
                f"/zones/{selected_zone_id}/dns_records?name={clean_domain}",
            )
            existing_records = (
                (existing_dns.get("data") or {}).get("result", [])
                if existing_dns.get("ok") and isinstance(existing_dns.get("data"), dict)
                else []
            )
            cname_body = {
                "type": "CNAME",
                "name": clean_domain,
                "content": target_cname,
                "proxied": True,
                "ttl": 1,
            }
            if not existing_dns.get("ok"):
                err_txt = _extract_api_error(existing_dns)
                cls.append_log(tunnel_key, f"Warning: DNS lookup failed: {err_txt}")
                if existing_dns.get("status_code") == 403:
                    dns_warning = (
                        f"Tunnel daemon connected, but Cloudflare DNS CNAME could not be synced ({err_txt}). "
                        f"Your token lacks a Zone -> DNS -> Edit policy, or update DNS manually: "
                        f"delete conflicting A/AAAA records for {clean_domain} and add CNAME {clean_domain} -> {target_cname} (Proxied)."
                    )
            else:
                existing_cname = next(
                    (r for r in existing_records if str(r.get("type") or "").upper() == "CNAME"),
                    None,
                )
                # Remove conflicting A/AAAA records so CNAME can be created cleanly
                for rec_item in existing_records:
                    if str(rec_item.get("type") or "").upper() in ("A", "AAAA") and rec_item.get("id"):
                        await _cloud_http(
                            conn,
                            "DELETE",
                            f"/zones/{selected_zone_id}/dns_records/{rec_item['id']}",
                        )
                if existing_cname and existing_cname.get("id"):
                    rec_id = str(existing_cname["id"])
                    dns_upd = await _cloud_http(
                        conn,
                        "PUT",
                        f"/zones/{selected_zone_id}/dns_records/{rec_id}",
                        json_body=cname_body,
                    )
                    if dns_upd.get("ok"):
                        dns_record_id = rec_id
                    else:
                        err_txt = _extract_api_error(dns_upd)
                        cls.append_log(tunnel_key, f"Warning: DNS update failed: {err_txt}")
                        dns_warning = (
                            f"Tunnel daemon connected, but DNS CNAME update failed ({err_txt}). "
                            f"Point CNAME {clean_domain} -> {target_cname} (Proxied) in Cloudflare DNS."
                        )
                else:
                    dns_crt = await _cloud_http(
                        conn,
                        "POST",
                        f"/zones/{selected_zone_id}/dns_records",
                        json_body=cname_body,
                    )
                    if dns_crt.get("ok") and isinstance(dns_crt.get("data"), dict):
                        dns_record_id = str(((dns_crt["data"] or {}).get("result") or {}).get("id") or "")
                    else:
                        err_txt = _extract_api_error(dns_crt)
                        cls.append_log(tunnel_key, f"Warning: DNS CNAME creation failed: {err_txt}")
                        dns_warning = (
                            f"Tunnel daemon connected, but DNS CNAME creation failed ({err_txt}). "
                            f"Delete any conflicting A/AAAA record and add CNAME {clean_domain} -> {target_cname} (Proxied) in Cloudflare DNS."
                        )

        cls.append_log(tunnel_key, "Fetching Cloudflare Tunnel connector token...")
        tok_res = await _cloud_http(conn, "GET", f"/accounts/{acct_id}/cfd_tunnel/{cf_tunnel_id}/token")
        if not tok_res.get("ok"):
            err = _extract_api_error(tok_res, "Failed to retrieve Cloudflare Tunnel token")
            cls.append_log(tunnel_key, f"ERROR: {err}")
            raise TunnelProvisionError(err, status_code=502)

        connector_token = str((tok_res.get("data") or {}).get("result") or "").strip()
        if not connector_token:
            raise TunnelProvisionError("Cloudflare API returned an empty tunnel token.", status_code=502)

        remote_url = f"https://{clean_domain}" if clean_domain else f"https://{cf_tunnel_id}.cfargotunnel.com"
        cls.append_log(tunnel_key, f"Cloudflare Cloud Connect provisioned successfully -> {remote_url}")

        return {
            "cloud_account_id": acct_id,
            "cloud_zone_id": selected_zone_id,
            "cloud_tunnel_id": cf_tunnel_id,
            "cloud_dns_record_id": dns_record_id,
            "dns_warning": dns_warning,
            "auth_token": connector_token,
            "remote_url": remote_url,
        }

    @classmethod
    async def cleanup_cloudflare_cloud_tunnel(
        cls,
        conn: CloudConnection,
        rec: TunnelConfig,
    ) -> Dict[str, Any]:
        """Delete the remote Cloudflare Tunnel (after clearing edge connections) and its DNS CNAME record."""
        from app.services.log_service import append_panel_log

        acct_id = (rec.cloud_account_id or "").strip()
        zone_id = (rec.cloud_zone_id or "").strip()
        cf_tunnel_id = (rec.cloud_tunnel_id or "").strip()
        dns_record_id = (rec.cloud_dns_record_id or "").strip()
        clean_domain = (rec.custom_domain or "").strip().lower()

        result: Dict[str, Any] = {
            "attempted": False,
            "provider": "cloudflare",
            "tunnel_deleted": False,
            "dns_deleted": False,
            "warnings": [],
        }

        if not acct_id and not zone_id and not cf_tunnel_id:
            return result
        result["attempted"] = True

        # 1. Remove DNS CNAME record if present (by saved ID or by matching hostname -> tunnel target)
        if zone_id:
            target_record_ids: List[str] = []
            if dns_record_id:
                target_record_ids.append(dns_record_id)
            elif clean_domain and cf_tunnel_id:
                expected_target = f"{cf_tunnel_id}.cfargotunnel.com"
                list_res = await _cloud_http(
                    conn,
                    "GET",
                    f"/zones/{zone_id}/dns_records?type=CNAME&name={clean_domain}",
                )
                if list_res.get("ok") and isinstance(list_res.get("data"), dict):
                    for item in (list_res["data"].get("result") or []):
                        if str(item.get("content") or "").strip().lower() == expected_target.lower() and item.get("id"):
                            target_record_ids.append(str(item["id"]))

            for rid in target_record_ids:
                del_dns = await _cloud_http(conn, "DELETE", f"/zones/{zone_id}/dns_records/{rid}")
                if del_dns.get("ok") or del_dns.get("status_code") == 404:
                    result["dns_deleted"] = True
                else:
                    result["warnings"].append(
                        f"DNS record cleanup failed: {_extract_api_error(del_dns, 'HTTP error')}"
                    )

        # 2. Clear active Cloudflare edge connections, then delete the remote Named Tunnel
        if acct_id and cf_tunnel_id:
            # Clear lingering connections so Cloudflare does not reject DELETE with "active connections"
            await _cloud_http(conn, "DELETE", f"/accounts/{acct_id}/cfd_tunnel/{cf_tunnel_id}/connections")
            del_tun = await _cloud_http(
                conn,
                "DELETE",
                f"/accounts/{acct_id}/cfd_tunnel/{cf_tunnel_id}?cascade=true",
            )
            if del_tun.get("ok") or del_tun.get("status_code") == 404:
                result["tunnel_deleted"] = True
            else:
                # Fallback without ?cascade=true in case older API rejects query param
                del_tun2 = await _cloud_http(conn, "DELETE", f"/accounts/{acct_id}/cfd_tunnel/{cf_tunnel_id}")
                if del_tun2.get("ok") or del_tun2.get("status_code") == 404:
                    result["tunnel_deleted"] = True
                else:
                    result["warnings"].append(
                        f"Cloudflare tunnel delete failed: {_extract_api_error(del_tun2, 'HTTP error')}"
                    )

        append_panel_log(
            "Service",
            f"tunnel/{rec.name}",
            f"Cloudflare cloud cleanup: tunnel_deleted={result['tunnel_deleted']}, dns_deleted={result['dns_deleted']}, warnings={len(result['warnings'])}",
            "Warning" if result["warnings"] else "Info",
        )
        return result

    @classmethod
    async def provision_ngrok_cloud_tunnel(
        cls,
        db: AsyncSession,
        conn: CloudConnection,
        tunnel_key: Any,
        tunnel_name: str,
        domain: str = "",
        existing_authtoken: str = "",
    ) -> Dict[str, Any]:
        from app.controllers.cloud_controller import _cloud_http, _extract_api_error

        cls.append_log(tunnel_key, f"Auto Cloud Connect: resolving Ngrok credentials via profile '{conn.name}'...")
        try:
            meta = json.loads(conn.meta_json or "{}")
            if not isinstance(meta, dict):
                meta = {}
        except Exception:
            meta = {}

        authtoken = (existing_authtoken or meta.get("authtoken") or "").strip()
        if not authtoken:
            cls.append_log(tunnel_key, "Requesting managed Ngrok agent authtoken via Ngrok API /credentials...")
            cred_res = await _cloud_http(
                conn,
                "POST",
                "/credentials",
                json_body={"description": f"CrossPanel tunnel: {tunnel_name}"},
            )
            if cred_res.get("ok") and isinstance(cred_res.get("data"), dict):
                authtoken = str(cred_res["data"].get("token") or "").strip()
                if authtoken:
                    meta["authtoken"] = authtoken
                    conn.meta_json = json.dumps(meta)
                    await db.commit()
                    cls.append_log(tunnel_key, "Ngrok agent authtoken generated and cached on Cloud Connect profile.")
            else:
                err = _extract_api_error(cred_res, "Ngrok API credential check")
                cls.append_log(tunnel_key, f"Warning: {err}")

        clean_domain = (domain or "").strip().lower()
        remote_url = f"https://{clean_domain}" if clean_domain else ""

        return {
            "auth_token": authtoken,
            "remote_url": remote_url,
        }

    @classmethod
    async def _pump_stream(
        cls,
        tunnel_key: str,
        stream: asyncio.StreamReader,
        secrets_to_mask: List[str],
        url_future: Optional[asyncio.Future] = None,
        url_pattern: str = r"https://[a-zA-Z0-9.-]+",
    ) -> None:
        try:
            while True:
                raw = await stream.readline()
                if not raw:
                    break
                line = raw.decode("utf-8", errors="ignore").rstrip("\r\n")
                cls.append_log(tunnel_key, line, secrets_to_mask=secrets_to_mask)
                if url_future and not url_future.done():
                    match = re.search(url_pattern, line)
                    if match:
                        url_future.set_result(match.group(0))
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            cls.append_log(tunnel_key, f"[stream error] {exc}")

    @classmethod
    async def launch_tunnel(
        cls,
        db: AsyncSession,
        rec: TunnelConfig,
    ) -> Dict[str, Any]:
        """Start a configured TunnelConfig record (Auto Cloud Connect or Manual Connect)."""
        tunnel_key = str(rec.id)
        await cls.stop_tunnel(tunnel_key)
        cls.clear_log(tunnel_key)

        t_type = (rec.tunnel_type or "cloudflare").lower()
        c_mode = (rec.connect_mode or "manual").lower()
        m_mode = (rec.manual_mode or "quick").lower()
        exec_mode = (rec.execution_mode or "native").lower()
        local_host = (rec.local_host or "127.0.0.1").strip()
        local_port = int(rec.local_port or 8000)
        protocol = (rec.protocol or "HTTP").upper()
        timeout = int(rec.timeout or 30)
        clean_domain = (rec.custom_domain or "").strip().lower()
        origin_url = f"{protocol.lower()}://{local_host}:{local_port}"

        cls.append_log(
            tunnel_key,
            f"Starting {t_type.upper()} tunnel '{rec.name}' ({c_mode} / {exec_mode}) -> {origin_url}",
        )

        if t_type == "frp":
            from app.services.frp_service import FrpService
            return await FrpService.launch_frpc_tunnel(db, rec)

        # Step 1: Resolve Auto Cloud Connect credentials / remote config
        auth_token = (rec.auth_token or "").strip()
        dns_warning = ""
        if c_mode == "auto_cloud":
            if not rec.cloud_connection_id:
                raise TunnelProvisionError("Auto Cloud Connect requires selecting a Cloud Connect API profile.", status_code=400)
            conn = await db.get(CloudConnection, rec.cloud_connection_id)
            if not conn:
                raise TunnelProvisionError("Linked Cloud Connect profile no longer exists.", status_code=404)

            if t_type == "cloudflare":
                prov_res = await cls.provision_cloudflare_cloud_tunnel(
                    conn=conn,
                    tunnel_key=tunnel_key,
                    tunnel_name=rec.name,
                    domain=clean_domain,
                    local_host=local_host,
                    local_port=local_port,
                    protocol=protocol,
                    account_id=rec.cloud_account_id or "",
                    zone_id=rec.cloud_zone_id or "",
                    cloud_tunnel_id=rec.cloud_tunnel_id or "",
                    timeout=timeout,
                )
                rec.cloud_account_id = prov_res["cloud_account_id"]
                rec.cloud_zone_id = prov_res["cloud_zone_id"]
                rec.cloud_tunnel_id = prov_res["cloud_tunnel_id"]
                rec.cloud_dns_record_id = prov_res["cloud_dns_record_id"]
                dns_warning = str(prov_res.get("dns_warning") or "")
                rec.auth_token = prov_res["auth_token"]
                rec.remote_url = prov_res["remote_url"]
                auth_token = prov_res["auth_token"]
                await db.commit()
            elif t_type == "ngrok":
                ng_res = await cls.provision_ngrok_cloud_tunnel(
                    db=db,
                    conn=conn,
                    tunnel_key=tunnel_key,
                    tunnel_name=rec.name,
                    domain=clean_domain,
                    existing_authtoken=auth_token,
                )
                if ng_res.get("auth_token"):
                    rec.auth_token = ng_res["auth_token"]
                    auth_token = ng_res["auth_token"]
                if ng_res.get("remote_url"):
                    rec.remote_url = ng_res["remote_url"]
                await db.commit()
        else:
            if m_mode == "token" and not auth_token:
                msg = (
                    "Manual Token mode requires pasting a Cloudflare Tunnel Connector Token."
                    if t_type == "cloudflare"
                    else "Manual Token mode requires pasting an Ngrok Authtoken."
                )
                raise TunnelProvisionError(msg, status_code=400)

        secrets_mask = [auth_token] if auth_token else []

        # Step 2: Launch via Docker or Native binary
        remote_url = rec.remote_url or (f"https://{clean_domain}" if clean_domain else "")
        pid: Optional[int] = None

        if exec_mode == "docker":
            docker_bin = DockerService.resolve_docker_bin()
            if not docker_bin or not await DockerService.is_docker_running():
                raise TunnelProvisionError(
                    "Docker execution mode selected, but Docker daemon is not running/installed on this host.",
                    status_code=400,
                )
            container_name = f"crosspanel_tunnel_{rec.id}"
            await cls._stop_docker_container(container_name)
            docker_target = origin_url.replace("127.0.0.1", "host.docker.internal").replace("localhost", "host.docker.internal")

            if t_type == "cloudflare":
                if auth_token:
                    cmd = [
                        docker_bin, "run", "-d", "--name", container_name,
                        "--add-host=host.docker.internal:host-gateway",
                        "-e", f"TUNNEL_TOKEN={auth_token}",
                        "cloudflare/cloudflared:latest", "tunnel", "--no-autoupdate", "run",
                    ]
                else:
                    cmd = [
                        docker_bin, "run", "-d", "--name", container_name,
                        "--add-host=host.docker.internal:host-gateway",
                        "cloudflare/cloudflared:latest", "tunnel", "--no-autoupdate", "--url", docker_target,
                    ]
            else:
                cmd = [docker_bin, "run", "-d", "--name", container_name, "--add-host=host.docker.internal:host-gateway"]
                if auth_token:
                    cmd.extend(["-e", f"NGROK_AUTHTOKEN={auth_token}"])
                cmd.extend(["ngrok/ngrok:latest", "http", docker_target.replace("http://", ""), "--log=stdout", "--log-format=logfmt"])
                if clean_domain:
                    url_val = clean_domain if clean_domain.startswith("http") else f"https://{clean_domain}"
                    cmd.append(f"--url={url_val}")

            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            out, err = await asyncio.wait_for(proc.communicate(), timeout=20.0)
            if proc.returncode != 0:
                err_txt = (err or out).decode("utf-8", errors="ignore").strip()
                cls.append_log(tunnel_key, f"Docker launch error: {err_txt}", secrets_mask)
                raise TunnelProvisionError(f"Failed to start Docker tunnel container: {err_txt}", status_code=500)
            cls.append_log(tunnel_key, f"Started Docker container {container_name}")

            if t_type == "cloudflare" and not remote_url:
                for _ in range(12):
                    await asyncio.sleep(0.75)
                    lp = await asyncio.create_subprocess_exec(
                        docker_bin, "logs", container_name,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.STDOUT,
                    )
                    lout, _ = await lp.communicate()
                    txt = lout.decode("utf-8", errors="ignore")
                    m = re.search(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com", txt)
                    if m:
                        remote_url = m.group(0)
                        break

        else:
            # Native binary mode
            if t_type == "cloudflare":
                bin_path = PackageManagerService.find_binary(["cloudflared", "cloudflared.exe"])
                if not bin_path:
                    raise TunnelProvisionError(
                        "'cloudflared' client is not installed on this machine. Install it from the Installation tab or switch Execution Mode to Docker.",
                        status_code=400,
                    )

                env = os.environ.copy()
                if auth_token:
                    env["TUNNEL_TOKEN"] = auth_token
                    cmd = [bin_path, "tunnel", "--no-autoupdate", "--protocol", "http2", "run"]
                    url_pattern = r"https://[a-zA-Z0-9-]+\.cfargotunnel\.com"
                else:
                    cmd = [
                        bin_path,
                        "tunnel",
                        "--no-autoupdate",
                        "--protocol",
                        "http2",
                        "--proxy-connect-timeout",
                        f"{max(1, min(600, timeout))}s",
                    ]
                    if protocol == "HTTPS":
                        cmd.append("--no-tls-verify")
                    cmd.extend(["--url", origin_url])
                    url_pattern = r"https://[a-zA-Z0-9-]+\.trycloudflare\.com"

                # Detach child process and write directly to the tunnel log file so
                # cloudflared survives backend reloads without SIGPIPE.
                log_path = cls.log_path(tunnel_key)
                log_fp = open(log_path, "ab")
                try:
                    proc = await asyncio.create_subprocess_exec(
                        *cmd,
                        stdout=log_fp,
                        stderr=asyncio.subprocess.STDOUT,
                        env=env,
                        start_new_session=(os.name != "nt"),
                    )
                finally:
                    log_fp.close()

                pid = proc.pid
                cls._active_procs[tunnel_key] = proc

                if not auth_token:
                    for _ in range(18):
                        await asyncio.sleep(0.5)
                        txt = cls.read_logs(tunnel_key, tail=80)
                        m = re.search(url_pattern, txt)
                        if m:
                            remote_url = m.group(0)
                            break
                        if proc.returncode is not None:
                            break
                else:
                    # Wait briefly to verify token-based tunnel doesn't exit immediately
                    await asyncio.sleep(1.5)

                if proc.returncode is not None and proc.returncode != 0:
                    tail = cls.read_logs(tunnel_key, tail=25)
                    raise TunnelProvisionError(
                        f"cloudflared exited unexpectedly (code {proc.returncode}). Check tunnel token and network access.\n{tail}",
                        status_code=400,
                    )

            else:
                bin_path = PackageManagerService.find_binary(["ngrok", "ngrok.exe"])
                if not bin_path:
                    raise TunnelProvisionError(
                        "'ngrok' client is not installed on this machine. Install it from the Installation tab or switch Execution Mode to Docker.",
                        status_code=400,
                    )

                env = os.environ.copy()
                if auth_token:
                    env["NGROK_AUTHTOKEN"] = auth_token

                target_arg = f"{protocol.lower()}://{local_host}:{local_port}" if protocol == "HTTPS" else f"{local_host}:{local_port}"
                cmd = [bin_path, "http", target_arg, "--log=stdout", "--log-format=logfmt"]
                if clean_domain:
                    url_val = clean_domain if clean_domain.startswith("http") else f"https://{clean_domain}"
                    cmd.append(f"--url={url_val}")

                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT,
                    env=env,
                )
                pid = proc.pid
                cls._active_procs[tunnel_key] = proc

                loop = asyncio.get_running_loop()
                url_fut = loop.create_future()
                if proc.stdout:
                    cls._log_tasks[tunnel_key] = asyncio.create_task(
                        cls._pump_stream(tunnel_key, proc.stdout, secrets_mask, url_fut, r"url=(https://[^\s]+)")
                    )

                # Wait for stdout URL or poll Ngrok's local agent API (4040..4043)
                got_live_url = False
                for _ in range(12):
                    if url_fut.done():
                        res_val = url_fut.result()
                        remote_url = res_val.replace("url=", "") if res_val else remote_url
                        break
                    if proc.returncode is not None:
                        break
                    cur_logs = cls.read_logs(tunnel_key, tail=30)
                    if "ERR_NGROK_" in cur_logs or "authentication failed" in cur_logs.lower():
                        break
                    for web_port in (4040, 4041, 4042, 4043):
                        try:
                            async with httpx.AsyncClient(timeout=1.0) as client:
                                resp = await client.get(f"http://127.0.0.1:{web_port}/api/tunnels")
                                if resp.status_code == 200:
                                    tunnels_data = (resp.json() or {}).get("tunnels") or []
                                    https_tunnels = [t for t in tunnels_data if str(t.get("public_url", "")).startswith("https://")]
                                    picked = https_tunnels[0] if https_tunnels else (tunnels_data[0] if tunnels_data else None)
                                    if picked and picked.get("public_url"):
                                        remote_url = picked["public_url"]
                                        got_live_url = True
                                        break
                        except Exception:
                            pass
                    if got_live_url:
                        break
                    await asyncio.sleep(0.55)

                if proc.returncode is not None:
                    log_task = cls._log_tasks.get(tunnel_key)
                    if log_task and not log_task.done():
                        try:
                            await asyncio.wait_for(asyncio.shield(log_task), timeout=1.0)
                        except Exception:
                            pass
                    if proc.returncode != 0:
                        tail = cls.read_logs(tunnel_key, tail=25)
                        raise TunnelProvisionError(
                            f"ngrok exited unexpectedly (code {proc.returncode}).\n{tail}",
                            status_code=400,
                        )
                else:
                    cur_logs = cls.read_logs(tunnel_key, tail=25)
                    if "ERR_NGROK_" in cur_logs or "authentication failed" in cur_logs.lower():
                        await cls.stop_tunnel(tunnel_key, pid=pid)
                        raise TunnelProvisionError(
                            f"ngrok failed to connect:\n{cur_logs}",
                            status_code=400,
                        )

        if not remote_url:
            remote_url = (
                f"https://{clean_domain}"
                if clean_domain
                else (
                    f"https://{re.sub(r'[^a-z0-9-]+', '-', (rec.name or 'app').lower()).strip('-')}.trycloudflare.com"
                    if t_type == "cloudflare"
                    else f"https://{re.sub(r'[^a-z0-9-]+', '-', (rec.name or 'app').lower()).strip('-')}.ngrok-free.app"
                )
            )

        rec.remote_url = remote_url
        rec.pid = pid
        rec.status = "active"
        rec.last_error = dns_warning
        await db.commit()
        await db.refresh(rec)

        cls.append_log(tunnel_key, f"Tunnel online: {remote_url} -> {origin_url}")
        info = cls.serialize_tunnel(rec)
        cls._active_tunnels[tunnel_key] = info
        return info

    @classmethod
    async def _stop_docker_container(cls, container_name: str) -> None:
        docker_bin = DockerService.resolve_docker_bin()
        if not docker_bin:
            return
        try:
            proc = await asyncio.create_subprocess_exec(
                docker_bin, "rm", "-f", container_name,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            await asyncio.wait_for(proc.communicate(), timeout=8.0)
        except Exception:
            pass

    @classmethod
    async def stop_tunnel(cls, tunnel_id: str, pid: Optional[int] = None, execution_mode: str = "native") -> Dict[str, Any]:
        key = str(tunnel_id)
        stopped = False

        task = cls._log_tasks.pop(key, None)
        if task and not task.done():
            task.cancel()

        proc = cls._active_procs.pop(key, None)
        if proc and proc.returncode is None:
            try:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=3.0)
                except asyncio.TimeoutError:
                    proc.kill()
                stopped = True
            except Exception:
                pass

        if pid and cls.is_pid_alive(pid):
            try:
                p = psutil.Process(pid)
                p.terminate()
                stopped = True
            except Exception:
                pass

        if execution_mode == "docker":
            await cls._stop_docker_container(f"crosspanel_tunnel_{key}")

        cls._active_tunnels.pop(key, None)
        if stopped:
            cls.append_log(key, f"Tunnel process {key} stopped.")
        return {"success": True, "message": f"Tunnel {key} stopped."}

    @classmethod
    async def sync_tunnel_runtime(cls, db: AsyncSession, rows: List[TunnelConfig]) -> None:
        changed = False
        for rec in rows:
            if rec.status == "active":
                key = str(rec.id)
                exec_mode = (rec.execution_mode or "native").lower()
                if exec_mode == "docker":
                    alive = await cls.is_container_running(f"crosspanel_tunnel_{rec.id}")
                else:
                    proc = cls._active_procs.get(key)
                    if proc is not None:
                        alive = proc.returncode is None
                        if not alive and proc.returncode != 0:
                            rec.status = "error"
                            rec.last_error = f"Process exited with code {proc.returncode}"
                            rec.pid = None
                            changed = True
                            continue
                    elif rec.pid:
                        alive = cls.is_pid_alive(rec.pid)
                    else:
                        alive = False

                if not alive:
                    rec.status = "inactive"
                    rec.pid = None
                    changed = True

        if changed:
            await db.commit()

    @classmethod
    async def auto_start_tunnels(cls) -> None:
        """Start any tunnels marked with auto_start=True that are not currently alive."""
        from app.db.database import AsyncSessionLocal
        from app.services.log_service import append_panel_log

        await asyncio.sleep(1.0)
        try:
            async with AsyncSessionLocal() as db:
                res = await db.execute(select(TunnelConfig).where(TunnelConfig.auto_start == True))  # noqa: E712
                rows = res.scalars().all()
                await cls.sync_tunnel_runtime(db, rows)
                for rec in rows:
                    if rec.status == "active":
                        continue
                    try:
                        await cls.launch_tunnel(db, rec)
                        append_panel_log("Service", f"tunnel/{rec.name}", f"Auto-started tunnel '{rec.name}' -> {rec.remote_url or rec.custom_domain}", "Info")
                    except Exception as exc:
                        rec.status = "error"
                        rec.last_error = str(exc)[:300]
                        rec.pid = None
                        await db.commit()
                        append_panel_log("Service", f"tunnel/{rec.name}", f"Auto-start failed for '{rec.name}': {exc}", "Error")
        except Exception:
            pass

    @classmethod
    def serialize_tunnel(
        cls,
        rec: TunnelConfig,
        conn_map: Optional[Dict[int, CloudConnection]] = None,
        frp_admin_map: Optional[Dict[int, Any]] = None,
    ) -> Dict[str, Any]:
        conn_obj = conn_map.get(rec.cloud_connection_id) if (conn_map and rec.cloud_connection_id) else None
        frp_adm = frp_admin_map.get(rec.frp_admin_id) if (frp_admin_map and rec.frp_admin_id) else None
        is_running = rec.status in ("active", "running")
        t_type = (rec.tunnel_type or "cloudflare").lower()
        frpc_toml_preview = ""
        if t_type == "frp":
            from app.services.frp_service import FrpService
            srv_addr = rec.frp_server_addr or (frp_adm.server_addr if frp_adm else "127.0.0.1")
            if srv_addr in ("0.0.0.0", "::", ""):
                srv_addr = "127.0.0.1"
            srv_port = rec.frp_server_port or (frp_adm.bind_port if frp_adm else 7000)
            c_tok = ""
            if conn_obj:
                try:
                    c_tok = str(json.loads(conn_obj.meta_json or "{}").get("frp_token") or "")
                except Exception:
                    c_tok = ""
            tok_preview = rec.auth_token or (frp_adm.auth_token if frp_adm else "") or c_tok
            frpc_toml_preview = FrpService.build_frpc_toml(rec, srv_addr, srv_port, tok_preview or "")

        return {
            "id": str(rec.id),
            "name": rec.name,
            "tunnel_type": t_type,
            "local_host": rec.local_host or "127.0.0.1",
            "local_port": int(rec.local_port or 8000),
            "protocol": (rec.protocol or "HTTP").upper(),
            "connect_mode": rec.connect_mode or "manual",
            "manual_mode": rec.manual_mode or "quick",
            "cloud_connection_id": rec.cloud_connection_id,
            "cloud_connection_name": conn_obj.name if conn_obj else None,
            "cloud_account_id": rec.cloud_account_id or "",
            "cloud_zone_id": rec.cloud_zone_id or "",
            "cloud_tunnel_id": rec.cloud_tunnel_id or "",
            "cloud_dns_record_id": rec.cloud_dns_record_id or "",
            "has_auth_token": bool(rec.auth_token),
            "masked_auth_token": _mask_secret(rec.auth_token or ""),
            "custom_domain": rec.custom_domain or "",
            "frp_admin_id": rec.frp_admin_id,
            "frp_admin_name": frp_adm.name if frp_adm else None,
            "frp_server_addr": rec.frp_server_addr or "",
            "frp_server_port": int(rec.frp_server_port or 7000),
            "frp_protocol": (rec.frp_protocol or "http").lower(),
            "frp_remote_port": rec.frp_remote_port,
            "frp_subdomain": rec.frp_subdomain or "",
            "has_frp_secret_key": bool(rec.frp_secret_key),
            "frp_use_encryption": True if rec.frp_use_encryption is None else bool(rec.frp_use_encryption),
            "frp_use_compression": True if rec.frp_use_compression is None else bool(rec.frp_use_compression),
            "frp_web_port": rec.frp_web_port,
            "frp_custom_toml": rec.frp_custom_toml or "",
            "generated_toml": frpc_toml_preview,
            "execution_mode": rec.execution_mode or "native",
            "https_enabled": True if rec.https_enabled is None else bool(rec.https_enabled),
            "websocket": True if rec.websocket is None else bool(rec.websocket),
            "auto_start": True if rec.auto_start is None else bool(rec.auto_start),
            "timeout": int(rec.timeout or 30),
            "last_error": rec.last_error or "",
            "remote_url": rec.remote_url or "",
            "status": "active" if is_running else (rec.status or "inactive"),
            "running": is_running,
            "pid": rec.pid,
            "created_at": rec.created_at.isoformat() if rec.created_at else None,
        }

    @classmethod
    async def install_client_binary(cls, pkg_key: str) -> Dict[str, Any]:
        """Fallback standalone installer placing official static binary in DATA_DIR/bin without root."""
        import io
        import platform
        import stat
        import tarfile
        import zipfile

        key = pkg_key.strip().lower()
        os_name = get_os_type()
        machine = platform.machine().lower()
        is_arm = "arm" in machine or "aarch64" in machine
        arch_eq = "arm64" if is_arm else "amd64"

        bin_dir = os.path.join(settings.DATA_DIR, "bin")
        os.makedirs(bin_dir, exist_ok=True)
        ext = ".exe" if os_name == "windows" else ""

        try:
            async with httpx.AsyncClient(timeout=120.0, follow_redirects=True) as client:
                if key == "ngrok":
                    plat = "darwin" if os_name == "darwin" else ("windows" if os_name == "windows" else "linux")
                    suffix = "zip" if plat in ("darwin", "windows") else "tgz"
                    url = f"https://bin.equinox.io/c/bNyj1mQVY4c/ngrok-v3-stable-{plat}-{arch_eq}.{suffix}"
                    resp = await client.get(url)
                    if resp.status_code >= 400:
                        return {"success": False, "message": f"Failed to download ngrok binary (HTTP {resp.status_code})."}
                    target_path = os.path.join(bin_dir, f"ngrok{ext}")
                    if suffix == "zip":
                        with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
                            for member in zf.namelist():
                                if os.path.basename(member).lower() in ("ngrok", "ngrok.exe"):
                                    with open(target_path, "wb") as out_f:
                                        out_f.write(zf.read(member))
                                    break
                    else:
                        with tarfile.open(fileobj=io.BytesIO(resp.content), mode="r:gz") as tf:
                            for m in tf.getmembers():
                                if m.isfile() and os.path.basename(m.name) == "ngrok":
                                    fobj = tf.extractfile(m)
                                    if fobj:
                                        with open(target_path, "wb") as out_f:
                                            out_f.write(fobj.read())
                                    break
                    if os_name != "windows" and os.path.isfile(target_path):
                        os.chmod(target_path, os.stat(target_path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
                    return {"success": os.path.isfile(target_path), "binary_path": target_path, "message": f"Installed standalone ngrok into {target_path}"}

                if key == "cloudflared":
                    if os_name == "darwin":
                        cand_arches = [arch_eq, "amd64"] if arch_eq != "amd64" else ["amd64"]
                        resp = None
                        for ca in cand_arches:
                            url = f"https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-darwin-{ca}.tgz"
                            r = await client.get(url)
                            if r.status_code < 400 and len(r.content) > 1024:
                                resp = r
                                break
                            resp = r
                        if not resp or resp.status_code >= 400:
                            code = resp.status_code if resp else "unknown"
                            return {"success": False, "message": f"Failed to download cloudflared macOS release (HTTP {code})."}
                        target_path = os.path.join(bin_dir, "cloudflared")
                        with tarfile.open(fileobj=io.BytesIO(resp.content), mode="r:gz") as tf:
                            for m in tf.getmembers():
                                if m.isfile() and os.path.basename(m.name) == "cloudflared":
                                    fobj = tf.extractfile(m)
                                    if fobj:
                                        with open(target_path, "wb") as out_f:
                                            out_f.write(fobj.read())
                                    break
                    else:
                        plat = "windows" if os_name == "windows" else "linux"
                        url = f"https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-{plat}-{arch_eq}{ext}"
                        resp = await client.get(url)
                        if resp.status_code >= 400:
                            return {"success": False, "message": f"Failed to download cloudflared (HTTP {resp.status_code})."}
                        target_path = os.path.join(bin_dir, f"cloudflared{ext}")
                        with open(target_path, "wb") as out_f:
                            out_f.write(resp.content)
                    if os_name != "windows" and os.path.isfile(target_path):
                        os.chmod(target_path, os.stat(target_path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
                    return {"success": os.path.isfile(target_path), "binary_path": target_path, "message": f"Installed standalone cloudflared into {target_path}"}

                if key in ("frps", "frpc"):
                    ver = "0.61.1"
                    try:
                        r_rel = await client.get("https://api.github.com/repos/fatedier/frp/releases/latest", timeout=8.0)
                        if r_rel.status_code == 200:
                            tag = str((r_rel.json() or {}).get("tag_name") or "").lstrip("v")
                            if tag:
                                ver = tag
                    except Exception:
                        pass
                    plat = "darwin" if os_name == "darwin" else ("windows" if os_name == "windows" else "linux")
                    suffix = "zip" if plat == "windows" else "tar.gz"
                    url = f"https://github.com/fatedier/frp/releases/download/v{ver}/frp_{ver}_{plat}_{arch_eq}.{suffix}"
                    resp = await client.get(url)
                    if resp.status_code >= 400:
                        return {"success": False, "message": f"Failed to download FRP v{ver} (HTTP {resp.status_code})."}
                    installed_paths = []
                    if suffix == "zip":
                        with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
                            for member in zf.namelist():
                                bname = os.path.basename(member).lower()
                                if bname in ("frps.exe", "frpc.exe"):
                                    tp = os.path.join(bin_dir, bname)
                                    with open(tp, "wb") as out_f:
                                        out_f.write(zf.read(member))
                                    installed_paths.append(tp)
                    else:
                        with tarfile.open(fileobj=io.BytesIO(resp.content), mode="r:gz") as tf:
                            for m in tf.getmembers():
                                bname = os.path.basename(m.name)
                                if m.isfile() and bname in ("frps", "frpc"):
                                    fobj = tf.extractfile(m)
                                    if fobj:
                                        tp = os.path.join(bin_dir, bname)
                                        with open(tp, "wb") as out_f:
                                            out_f.write(fobj.read())
                                        os.chmod(tp, os.stat(tp).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
                                        installed_paths.append(tp)
                    return {
                        "success": bool(installed_paths),
                        "binary_path": installed_paths[0] if installed_paths else None,
                        "message": f"Installed FRP v{ver} binaries ({', '.join(installed_paths)})",
                    }
        except Exception as exc:
            return {"success": False, "message": f"Standalone installer failed: {exc}"}

        return {"success": False, "message": f"No standalone installer for '{key}'."}

    @classmethod
    def uninstall_managed_binary(cls, pkg_key: str) -> None:
        bin_dir = os.path.join(settings.DATA_DIR, "bin")
        for cand in (pkg_key, f"{pkg_key}.exe"):
            p = os.path.join(bin_dir, cand)
            if os.path.isfile(p):
                try:
                    os.remove(p)
                except Exception:
                    pass

    # Backwards-compatible helper signatures used by legacy callers
    @classmethod
    async def create_tunnel(cls, name: str, tunnel_type: str, local_port: int, auth_token: str = "") -> Dict[str, Any]:
        clean = re.sub(r"[^a-z0-9-]+", "-", (name or "app").lower()).strip("-") or "app"
        return {
            "id": f"tunnel-{secrets.token_hex(4)}",
            "name": name,
            "tunnel_type": tunnel_type.lower(),
            "local_port": local_port,
            "remote_url": f"https://{clean}.trycloudflare.com" if tunnel_type.lower() == "cloudflare" else f"https://{clean}.ngrok-free.app",
            "status": "active",
            "pid": None,
        }

    @classmethod
    def list_tunnels(cls) -> List[Dict[str, Any]]:
        return list(cls._active_tunnels.values())


def tunnel_port_tag(port: int) -> str:
    return f"p{int(port or 8000)}"
