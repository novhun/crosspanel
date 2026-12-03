from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Any, Dict, List, Optional
import asyncio
import json
import os
import re
import shutil
import socket

from app.core.config import settings
from app.db.database import get_db
from app.models.settings import (
    CloudConnection,
    DeployedApp,
    LocalDnsRecord,
    TunnelConfig,
    Website,
)
from app.services.package_manager import get_os_type
from app.controllers import cloud_controller as cc

router = APIRouter(prefix="/dns", tags=["DNS Manager"])

DNS_CLOUD_PROVIDERS = {"cloudflare", "digitalocean"}
VALID_RECORD_TYPES = {"A", "AAAA", "CNAME", "TXT", "MX", "SRV", "NS", "CAA", "PTR"}
MARKER_START = "# BEGIN CROSSPANEL DNS"
MARKER_END = "# END CROSSPANEL DNS"
DOMAIN_RE = re.compile(r"^[A-Za-z0-9_.*@-]{1,253}$")


class CloudDnsRecordPayload(BaseModel):
    type: str = "A"
    name: str
    content: str
    ttl: int = 1
    proxied: bool = False
    priority: Optional[int] = None
    comment: str = ""


class SyncToCloudPayload(BaseModel):
    conn_id: int
    zone_id: str
    domain: str
    record_type: str = "A"
    content: str
    ttl: int = 1
    proxied: bool = False


class LocalDnsRecordPayload(BaseModel):
    zone: str = ""
    name: str
    record_type: str = "A"
    content: str
    ttl: int = 300
    priority: Optional[int] = None
    sync_hosts: bool = True
    source: str = "manual"
    notes: str = ""


def _hosts_file_path() -> str:
    if get_os_type() == "windows":
        sys_root = os.environ.get("SystemRoot", r"C:\Windows")
        return os.path.join(sys_root, "System32", "drivers", "etc", "hosts")
    return "/etc/hosts"


def _managed_hosts_dir() -> str:
    d = os.path.join(settings.DATA_DIR, "dns")
    os.makedirs(d, exist_ok=True)
    return d


def _clean_dns_token(val: str) -> str:
    return re.sub(r"[\r\n\t\x00]+", "", (val or "").strip())


def _extract_root_zone(domain: str) -> str:
    host = _clean_dns_token(domain).lower().rstrip(".")
    if not host:
        return "localhost"
    parts = [p for p in host.split(".") if p]
    if len(parts) <= 2:
        return host
    return ".".join(parts[-2:])


def _detect_local_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(0.5)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            if ip:
                return ip
    except Exception:
        pass
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip:
            return ip
    except Exception:
        pass
    return "127.0.0.1"


def _parse_hosts_file(path: str) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    if not os.path.isfile(path):
        return entries
    in_managed = False
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            for idx, raw in enumerate(f, start=1):
                line = raw.strip()
                if line == MARKER_START:
                    in_managed = True
                    continue
                if line == MARKER_END:
                    in_managed = False
                    continue
                if not line or line.startswith("#"):
                    continue
                comment = ""
                if "#" in line:
                    line, comment = line.split("#", 1)
                    line = line.strip()
                    comment = comment.strip()
                parts = line.split()
                if len(parts) >= 2:
                    ip = parts[0]
                    hosts = [h.lower() for h in parts[1:] if h]
                    entries.append({
                        "line": idx,
                        "ip": ip,
                        "hostnames": hosts,
                        "comment": comment,
                        "managed_by_crosspanel": in_managed,
                    })
    except Exception:
        pass
    return entries


def _serialize_local_record(rec: LocalDnsRecord) -> Dict[str, Any]:
    return {
        "id": rec.id,
        "zone": rec.zone,
        "name": rec.name,
        "record_type": rec.record_type,
        "content": rec.content,
        "ttl": int(rec.ttl or 300),
        "priority": rec.priority,
        "sync_hosts": bool(rec.sync_hosts),
        "source": rec.source or "manual",
        "notes": rec.notes or "",
        "created_at": rec.created_at.isoformat() if rec.created_at else None,
        "updated_at": rec.updated_at.isoformat() if rec.updated_at else None,
    }


def _build_managed_hosts_block(records: List[LocalDnsRecord]) -> str:
    lines: List[str] = [MARKER_START]
    seen = set()
    for r in records:
        if not r.sync_hosts:
            continue
        rtype = (r.record_type or "A").upper()
        host = _clean_dns_token(r.name).lower().rstrip(".")
        target = _clean_dns_token(r.content)
        if not host or not target or "*" in host:
            continue
        ip = ""
        if rtype in ("A", "AAAA"):
            ip = target
        elif rtype == "CNAME" and (target == "localhost" or target.endswith(".localhost") or target.endswith(".trycloudflare.com")):
            ip = "127.0.0.1"
        if not ip:
            continue
        key = (ip, host)
        if key in seen:
            continue
        seen.add(key)
        lines.append(f"{ip}\t{host}\t# crosspanel:{r.source or 'manual'}")
    lines.append(MARKER_END)
    return "\n".join(lines) + "\n"


def _write_managed_hosts_artifacts(records: List[LocalDnsRecord], attempt_system_write: bool = False) -> Dict[str, Any]:
    block = _build_managed_hosts_block(records)
    managed_dir = _managed_hosts_dir()
    staged_path = os.path.join(managed_dir, "crosspanel.hosts")
    with open(staged_path, "w", encoding="utf-8") as f:
        f.write(block)

    hosts_path = _hosts_file_path()
    hosts_writable = os.access(hosts_path, os.W_OK)
    applied_to_system = False
    requires_sudo = False
    message = f"Staged CrossPanel hosts block to {staged_path}."

    if attempt_system_write:
        try:
            existing = ""
            if os.path.isfile(hosts_path):
                with open(hosts_path, "r", encoding="utf-8", errors="ignore") as f:
                    existing = f.read()
                backup_path = os.path.join(managed_dir, "hosts.bak")
                if not os.path.exists(backup_path):
                    with open(backup_path, "w", encoding="utf-8") as bf:
                        bf.write(existing)

            pattern = re.compile(rf"{re.escape(MARKER_START)}[\s\S]*?{re.escape(MARKER_END)}\n?", re.MULTILINE)
            cleaned = pattern.sub("", existing).rstrip()
            new_content = (cleaned + "\n\n" if cleaned else "") + block
            with open(hosts_path, "w", encoding="utf-8") as f:
                f.write(new_content)
            applied_to_system = True
            message = f"Updated system hosts file ({hosts_path}) with CrossPanel DNS records."
        except PermissionError:
            requires_sudo = True
            message = f"Administrator permission required to modify {hosts_path}."
        except Exception as exc:
            requires_sudo = True
            message = f"Could not write {hosts_path}: {exc}"

    if get_os_type() == "windows":
        apply_cmd = f'powershell -Command "Add-Content -Path \'{hosts_path}\' -Value (Get-Content \'{staged_path}\' -Raw)"'
    else:
        apply_cmd = (
            f"sudo python3 -c \"p='{hosts_path}'; m='{staged_path}'; "
            "import re; t=open(p).read(); b=open(m).read(); "
            "t=re.sub(r'# BEGIN CROSSPANEL DNS[\\s\\S]*?# END CROSSPANEL DNS\\n?', '', t).rstrip(); "
            "open(p,'w').write((t+'\\n\\n' if t else '')+b)\""
        )

    return {
        "staged_file": staged_path,
        "hosts_file": hosts_path,
        "hosts_writable": hosts_writable,
        "applied_to_system": applied_to_system,
        "requires_sudo": requires_sudo or not hosts_writable,
        "preview": block,
        "apply_command": apply_cmd,
        "message": message,
    }


def _match_cloud_zone(domain: str, zones: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    host = (domain or "").lower().rstrip(".")
    if not host:
        return None
    best: Optional[Dict[str, Any]] = None
    best_len = -1
    for z in zones:
        zname = str(z.get("name") or "").lower().rstrip(".")
        if not zname:
            continue
        if host == zname or host.endswith(f".{zname}"):
            if len(zname) > best_len:
                best = z
                best_len = len(zname)
    return best


async def _fetch_zones_for_conn(conn: CloudConnection, account_id_override: str = "") -> Dict[str, Any]:
    prov = (conn.provider or "").lower().strip()
    if prov == "cloudflare":
        acct_id = account_id_override.strip() or cc._cf_account_id(conn)
        raw: List[Dict[str, Any]] = []
        used_unfiltered = False

        for page in range(1, 21):
            base_path = "/zones?per_page=50" if (used_unfiltered or not acct_id) else f"/zones?account.id={acct_id}&per_page=50"
            res = await cc._cloud_http(conn, "GET", f"{base_path}&page={page}")
            if not res.get("ok") and acct_id and not used_unfiltered and page == 1:
                used_unfiltered = True
                res = await cc._cloud_http(conn, "GET", f"/zones?per_page=50&page={page}")
            if not res.get("ok"):
                return {"ok": False, "error": cc._extract_api_error(res, f"{conn.name}"), "zones": []}
            data = res.get("data") if isinstance(res.get("data"), dict) else {}
            batch = data.get("result", []) or []
            raw.extend(batch)
            total_pages = int(((data.get("result_info") or {}).get("total_pages")) or 1)
            if page >= total_pages or not batch:
                break

        zones = []
        for z in raw:
            z_acct = str(((z.get("account") or {}).get("id")) or "")
            if acct_id and z_acct and z_acct != acct_id and not used_unfiltered:
                continue
            zones.append({
                "zone_id": str(z.get("id") or ""),
                "name": str(z.get("name") or ""),
                "status": str(z.get("status") or "active"),
                "plan": str(((z.get("plan") or {}).get("name")) or "Free"),
                "name_servers": z.get("name_servers") or [],
                "account_id": z_acct or acct_id or "",
                "account_name": str(((z.get("account") or {}).get("name")) or ""),
                "connection_id": conn.id,
                "connection_name": conn.name,
                "provider": prov,
                "paused": bool(z.get("paused", False)),
            })
        return {"ok": True, "error": "", "zones": zones}

    if prov == "digitalocean":
        raw = []
        for page in range(1, 11):
            res = await cc._cloud_http(conn, "GET", f"/domains?per_page=100&page={page}")
            if not res.get("ok"):
                return {"ok": False, "error": cc._extract_api_error(res, f"{conn.name}"), "zones": []}
            data = res.get("data") if isinstance(res.get("data"), dict) else {}
            batch = data.get("domains", []) or []
            raw.extend(batch)
            if not ((data.get("links") or {}).get("pages") or {}).get("next") or not batch:
                break
        zones = []
        for z in raw:
            name = str(z.get("name") or "")
            zones.append({
                "zone_id": name,
                "name": name,
                "status": "active",
                "plan": "DigitalOcean DNS",
                "name_servers": ["ns1.digitalocean.com", "ns2.digitalocean.com", "ns3.digitalocean.com"],
                "account_id": "",
                "account_name": "",
                "connection_id": conn.id,
                "connection_name": conn.name,
                "provider": prov,
                "paused": False,
            })
        return {"ok": True, "error": "", "zones": zones}

    return {"ok": False, "error": f"Unsupported DNS provider '{prov}'", "zones": []}


def _normalize_cloud_record(prov: str, zone_id: str, r: Dict[str, Any], zone_name: str = "") -> Dict[str, Any]:
    if prov == "digitalocean":
        return {
            "id": str(r.get("id") or ""),
            "zone_id": zone_id,
            "zone_name": zone_name,
            "type": str(r.get("type") or "").upper(),
            "name": str(r.get("name") or ""),
            "content": str(r.get("data") or ""),
            "ttl": int(r.get("ttl") or 1800),
            "proxied": False,
            "priority": r.get("priority"),
            "comment": "",
            "modified_on": None,
        }
    return {
        "id": str(r.get("id") or ""),
        "zone_id": zone_id,
        "zone_name": zone_name,
        "type": str(r.get("type") or "").upper(),
        "name": str(r.get("name") or ""),
        "content": str(r.get("content") or ""),
        "ttl": int(r.get("ttl") or 1),
        "proxied": bool(r.get("proxied", False)),
        "priority": r.get("priority"),
        "comment": str(r.get("comment") or ""),
        "modified_on": r.get("modified_on"),
    }


def _format_cf_dns_error(res: Dict[str, Any], prefix: str, provider: str = "cloudflare") -> str:
    msg = cc._extract_api_error(res, prefix)
    if provider == "cloudflare" and res.get("status_code") == 403:
        return (
            f"{msg}. Authentication succeeded for listing zones, but this token lacks a "
            "'com.cloudflare.api.account.zone' (DNS Read/Write) policy in Cloudflare Dashboard."
        )
    return msg


async def _inspect_cf_token_policies(conn: CloudConnection, acct_id: str = "") -> Optional[Dict[str, Any]]:
    resolved_acct = acct_id.strip() or cc._cf_account_id(conn)
    verify_path = f"/accounts/{resolved_acct}/tokens/verify" if resolved_acct else "/user/tokens/verify"
    vr = await cc._cloud_http(conn, "GET", verify_path, timeout=8.0)
    if not vr.get("ok") or not isinstance(vr.get("data"), dict):
        return None
    token_id = str(((vr["data"].get("result") or {}).get("id")) or "")
    status = str(((vr["data"].get("result") or {}).get("status")) or "active")
    if not token_id or not resolved_acct:
        return {"token_id": token_id, "token_name": "", "status": status, "account_policies": 0, "zone_policies": 0, "has_zone_dns_perm": False, "missing_zone_dns_scope": False, "summary": ""}

    tr = await cc._cloud_http(conn, "GET", f"/accounts/{resolved_acct}/tokens/{token_id}", timeout=8.0)
    if not tr.get("ok") or not isinstance(tr.get("data"), dict):
        return {"token_id": token_id, "token_name": "", "status": status, "account_policies": 0, "zone_policies": 0, "has_zone_dns_perm": False, "missing_zone_dns_scope": False, "summary": ""}

    res_obj = tr["data"].get("result") or {}
    tname = str(res_obj.get("name") or "")
    policies = res_obj.get("policies") or []
    acct_pols = 0
    zone_pols = 0
    has_zone_dns = False
    for pol in policies:
        if not isinstance(pol, dict):
            continue
        rkeys = list((pol.get("resources") or {}).keys())
        if any(".zone" in rk for rk in rkeys):
            zone_pols += 1
        elif any(rk.startswith("com.cloudflare.api.account.") for rk in rkeys):
            acct_pols += 1
        for pg in pol.get("permission_groups") or []:
            if not isinstance(pg, dict):
                continue
            pname = str(pg.get("name") or "").lower()
            if pname in ("dns read", "dns write", "zone dns read", "zone dns write"):
                has_zone_dns = True

    missing_zone = acct_pols > 0 and zone_pols == 0 and not has_zone_dns
    summary = ""
    if missing_zone:
        summary = (
            f"Inspected token '{tname or token_id}': {acct_pols} Account policy (com.cloudflare.api.account.*), "
            f"{zone_pols} Zone policies (com.cloudflare.api.account.zone). Cloudflare's 'All Account permissions' "
            "omits Zone DNS — add a Zone -> DNS -> Edit policy in Cloudflare Dashboard to enable API editing."
        )
    return {
        "token_id": token_id,
        "token_name": tname,
        "status": status,
        "account_policies": acct_pols,
        "zone_policies": zone_pols,
        "has_zone_dns_perm": has_zone_dns,
        "missing_zone_dns_scope": missing_zone,
        "summary": summary,
    }


async def _dig_query(host: str, rtype: str, ns_server: str = "") -> List[Dict[str, Any]]:
    clean_host = _clean_dns_token(host).lower().rstrip(".")
    clean_type = (rtype or "A").strip().upper()
    if not clean_host or not DOMAIN_RE.match(clean_host) or clean_type not in VALID_RECORD_TYPES:
        return []
    dig_bin = shutil.which("dig")
    results: List[Dict[str, Any]] = []
    if dig_bin:
        cmd = [dig_bin, "+time=2", "+tries=1", "+noall", "+answer"]
        clean_ns = _clean_dns_token(ns_server).lower().rstrip(".")
        if clean_ns and DOMAIN_RE.match(clean_ns):
            cmd.append(f"@{clean_ns}")
        cmd.extend([clean_host, clean_type])
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=3.5)
            for line in out.decode("utf-8", errors="ignore").splitlines():
                parts = line.strip().split(None, 4)
                if len(parts) < 5 or parts[0].startswith(";"):
                    continue
                rec_name = parts[0].rstrip(".").lower()
                try:
                    ttl = int(parts[1])
                except ValueError:
                    ttl = 300
                rec_type = parts[3].upper()
                val = parts[4].strip()
                prio: Optional[int] = None
                if rec_type == "MX" and " " in val:
                    p_str, target_mx = val.split(None, 1)
                    if p_str.isdigit():
                        prio = int(p_str)
                        val = target_mx.rstrip(".")
                elif rec_type in ("CNAME", "NS") and val.endswith("."):
                    val = val.rstrip(".")
                elif rec_type == "TXT":
                    val = val.strip('"')
                results.append({
                    "name": rec_name,
                    "ttl": ttl,
                    "type": rec_type,
                    "content": val,
                    "priority": prio,
                })
        except Exception:
            pass
        return results

    if clean_type in ("A", "AAAA"):
        try:
            infos = await asyncio.to_thread(socket.getaddrinfo, clean_host, None)
            for info in infos:
                ip = str(info[4][0]) if info and info[4] else ""
                if not ip:
                    continue
                is_v6 = ":" in ip
                if (clean_type == "AAAA" and is_v6) or (clean_type == "A" and not is_v6):
                    results.append({"name": clean_host, "ttl": 300, "type": clean_type, "content": ip, "priority": None})
        except Exception:
            pass
    return results


async def _build_cf_fallback_dns_records(
    zone_id: str,
    zone_name: str,
    nameservers: List[str],
    tunnel_hostnames: List[Dict[str, Any]],
    extra_hosts: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    clean_zone = _clean_dns_token(zone_name).lower().rstrip(".")
    ns_primary = nameservers[0] if nameservers else ""
    out: List[Dict[str, Any]] = []
    seen = set()

    def _push(rtype: str, name: str, content: str, ttl: int = 300, proxied: bool = False, priority: Optional[int] = None, source: str = "authoritative_ns"):
        k = (rtype.upper(), name.lower().rstrip("."), content.strip())
        if not content.strip() or k in seen:
            return
        seen.add(k)
        out.append({
            "id": f"pub_{abs(hash(k)) % 10**10}",
            "zone_id": zone_id,
            "zone_name": clean_zone,
            "type": rtype.upper(),
            "name": name.lower().rstrip("."),
            "content": content.strip(),
            "ttl": ttl,
            "proxied": proxied,
            "priority": priority,
            "comment": f"Live via {source}",
            "modified_on": None,
            "read_only": True,
            "source": source,
        })

    # Seed Cloudflare NS directly
    for ns in nameservers:
        _push("NS", clean_zone, ns.rstrip("."), ttl=86400, source="cloudflare_zone")

    # Seed Cloudflare Tunnel hostnames belonging to this zone
    zone_tunnel_hosts: List[str] = []
    for th in tunnel_hostnames:
        h = str(th.get("hostname") or "").lower().rstrip(".")
        if h == clean_zone or h.endswith(f".{clean_zone}"):
            zone_tunnel_hosts.append(h)
            _push("CNAME", h, str(th.get("cname_target") or ""), ttl=1, proxied=True, source="cf_tunnel_ingress")

    # Authoritative NS dig probes for root zone and discovered subdomains
    query_pairs: List[tuple[str, str]] = [
        (clean_zone, "NS"),
        (clean_zone, "A"),
        (clean_zone, "AAAA"),
        (clean_zone, "MX"),
        (clean_zone, "TXT"),
        (clean_zone, "CAA"),
    ]
    sub_candidates = list(dict.fromkeys(zone_tunnel_hosts + (extra_hosts or []) + [f"www.{clean_zone}", f"api.{clean_zone}", f"mail.{clean_zone}", f"_dmarc.{clean_zone}"]))
    for sub in sub_candidates[:16]:
        s = sub.lower().rstrip(".")
        if s == clean_zone or s.endswith(f".{clean_zone}"):
            query_pairs.append((s, "CNAME"))
            query_pairs.append((s, "A"))
            if s.startswith("_dmarc."):
                query_pairs.append((s, "TXT"))

    dig_results = await asyncio.gather(*[_dig_query(h, rt, ns_primary) for h, rt in query_pairs], return_exceptions=True)
    for res_list in dig_results:
        if isinstance(res_list, list):
            for rec in res_list:
                _push(rec["type"], rec["name"], rec["content"], ttl=rec["ttl"], priority=rec["priority"], source="authoritative_ns")

    return out


async def _fetch_zone_records(conn: CloudConnection, zone_id: str, zone_name: str = "") -> List[Dict[str, Any]]:
    prov = (conn.provider or "").lower().strip()
    if prov == "cloudflare":
        records: List[Dict[str, Any]] = []
        for page in range(1, 51):
            res = await cc._cloud_http(conn, "GET", f"/zones/{zone_id}/dns_records?per_page=100&page={page}")
            if not res.get("ok"):
                err_code = 403 if res.get("status_code") == 403 else 502
                raise HTTPException(status_code=err_code, detail=_format_cf_dns_error(res, "Cloudflare DNS API error", prov))
            data = res.get("data") if isinstance(res.get("data"), dict) else {}
            batch = data.get("result", []) or []
            records.extend(_normalize_cloud_record(prov, zone_id, item, zone_name) for item in batch)
            total_pages = int(((data.get("result_info") or {}).get("total_pages")) or 1)
            if page >= total_pages or not batch:
                break
        return records

    if prov == "digitalocean":
        records = []
        for page in range(1, 21):
            res = await cc._cloud_http(conn, "GET", f"/domains/{zone_id}/records?per_page=200&page={page}")
            if not res.get("ok"):
                raise HTTPException(status_code=502, detail=cc._extract_api_error(res, "DigitalOcean DNS API error"))
            data = res.get("data") if isinstance(res.get("data"), dict) else {}
            batch = data.get("domain_records", []) or []
            records.extend(_normalize_cloud_record(prov, zone_id, item, zone_name) for item in batch)
            if not ((data.get("links") or {}).get("pages") or {}).get("next") or not batch:
                break
        return records

    raise HTTPException(status_code=400, detail=f"Provider '{prov}' does not support DNS record management yet.")


async def _fetch_cf_zone_dnssec(conn: CloudConnection, zone_id: str) -> Optional[Dict[str, Any]]:
    res = await cc._cloud_http(conn, "GET", f"/zones/{zone_id}/dnssec", timeout=10.0)
    if not res.get("ok") or not isinstance(res.get("data"), dict):
        return None
    d = res["data"].get("result") or {}
    if not isinstance(d, dict):
        return None
    return {
        "status": str(d.get("status") or "disabled"),
        "ds": str(d.get("ds") or ""),
        "algorithm": str(d.get("algorithm") or ""),
        "key_tag": d.get("key_tag"),
    }


async def _fetch_cf_account_tunnels(
    conn: CloudConnection,
    acct_id: str,
    zones: List[Dict[str, Any]],
    all_records: List[Dict[str, Any]],
) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]], str]:
    if not acct_id:
        return [], [], ""
    tun_res = await cc._cloud_http(conn, "GET", f"/accounts/{acct_id}/cfd_tunnel?is_deleted=false&per_page=50")
    if not tun_res.get("ok"):
        return [], [], cc._extract_api_error(tun_res, "Cloudflare Tunnels")
    tunnels = (tun_res.get("data") or {}).get("result", []) if isinstance(tun_res.get("data"), dict) else []
    if not tunnels:
        return [], [], ""

    rec_lookup = {
        (str(r.get("name") or "").lower().rstrip("."), str(r.get("type") or "").upper())
        for r in all_records
    }
    cfg_tasks = [
        cc._cloud_http(conn, "GET", f"/accounts/{acct_id}/cfd_tunnel/{t.get('id')}/configurations", timeout=10.0)
        for t in tunnels[:25]
        if t.get("id")
    ]
    cfg_results = await asyncio.gather(*cfg_tasks, return_exceptions=True) if cfg_tasks else []

    hostnames: List[Dict[str, Any]] = []
    tunnels_summary: List[Dict[str, Any]] = []
    for idx, t in enumerate(tunnels):
        tid = str(t.get("id") or "")
        tname = str(t.get("name") or tid)
        tstatus = str(t.get("status") or "inactive")
        cname_target = f"{tid}.cfargotunnel.com"
        cfg_res = cfg_results[idx] if idx < len(cfg_results) else None
        t_host_count = 0
        if cfg_res and not isinstance(cfg_res, Exception) and cfg_res.get("ok") and isinstance(cfg_res.get("data"), dict):
            config_obj = ((cfg_res["data"].get("result") or {}).get("config")) or {}
            for rule in config_obj.get("ingress", []) or []:
                host = str(rule.get("hostname") or "").strip().lower()
                service = str(rule.get("service") or "").strip()
                if not host:
                    continue
                t_host_count += 1
                z_match = _match_cloud_zone(host, zones)
                has_dns = (host, "CNAME") in rec_lookup or (host, "A") in rec_lookup
                hostnames.append({
                    "tunnel_id": tid,
                    "tunnel_name": tname,
                    "tunnel_status": tstatus,
                    "hostname": host,
                    "service": service,
                    "cname_target": cname_target,
                    "has_dns_record": has_dns,
                    "zone_id": z_match["zone_id"] if z_match else "",
                    "zone_name": z_match["name"] if z_match else "",
                })
        tunnels_summary.append({
            "id": tid,
            "name": tname,
            "status": tstatus,
            "tun_type": str(t.get("tun_type") or "cfd_tunnel"),
            "remote_config": bool(t.get("remote_config", False)),
            "cname_target": cname_target,
            "hostname_count": t_host_count,
        })
    return hostnames, tunnels_summary, ""


def _build_bind_export(records: List[Dict[str, Any]]) -> str:
    if not records:
        return "; No Cloud DNS records found\n"
    lines: List[str] = ["; Exported by CrossPanel DNS Manager"]
    by_zone: Dict[str, List[Dict[str, Any]]] = {}
    for r in records:
        z = str(r.get("zone_name") or r.get("zone_id") or "zone")
        by_zone.setdefault(z, []).append(r)
    for zname, zrecs in by_zone.items():
        lines.append(f"\n; --- Zone: {zname} ({len(zrecs)} records) ---")
        lines.append(f"$ORIGIN {zname.rstrip('.')}.")
        for r in zrecs:
            ttl = int(r.get("ttl") or 1)
            ttl_str = "300" if ttl == 1 else str(ttl)
            prio = f"{r['priority']} " if r.get("priority") is not None and r.get("type") in ("MX", "SRV") else ""
            content = str(r.get("content") or "")
            if r.get("type") == "TXT" and not content.startswith('"'):
                content = f'"{content}"'
            lines.append(f"{r.get('name')}\t{ttl_str}\tIN\t{r.get('type')}\t{prio}{content}")
    return "\n".join(lines) + "\n"


async def _get_dns_conn(db: AsyncSession, conn_id: int) -> CloudConnection:
    conn = await db.get(CloudConnection, conn_id)
    if not conn:
        raise HTTPException(status_code=404, detail="Cloud connection not found.")
    if (conn.provider or "").lower().strip() not in DNS_CLOUD_PROVIDERS:
        raise HTTPException(status_code=400, detail=f"Connection '{conn.name}' ({conn.provider}) is not a Cloud DNS provider.")
    return conn


def _validate_record_fields(rtype: str, name: str, content: str) -> tuple[str, str, str]:
    clean_type = (rtype or "A").strip().upper()
    if clean_type not in VALID_RECORD_TYPES:
        raise HTTPException(status_code=400, detail=f"Unsupported DNS record type '{rtype}'.")
    clean_name = _clean_dns_token(name)
    clean_content = _clean_dns_token(content)
    if not clean_name or not clean_content:
        raise HTTPException(status_code=400, detail="Record name and content/value are required.")
    return clean_type, clean_name, clean_content


async def _save_or_update_cloud_record(
    conn: CloudConnection,
    zone_id: str,
    payload: CloudDnsRecordPayload,
    record_id: Optional[str] = None,
) -> Dict[str, Any]:
    prov = (conn.provider or "").lower().strip()
    rtype, name, content = _validate_record_fields(payload.type, payload.name, payload.content)
    ttl = int(payload.ttl or 1)

    if prov == "cloudflare":
        body: Dict[str, Any] = {
            "type": rtype,
            "name": name,
            "content": content,
            "ttl": ttl if ttl > 0 else 1,
        }
        if rtype in ("A", "AAAA", "CNAME"):
            body["proxied"] = bool(payload.proxied)
        if rtype in ("MX", "SRV") and payload.priority is not None:
            body["priority"] = int(payload.priority)
        if payload.comment.strip():
            body["comment"] = payload.comment.strip()[:100]

        if record_id:
            res = await cc._cloud_http(conn, "PATCH", f"/zones/{zone_id}/dns_records/{record_id}", json_body=body)
        else:
            res = await cc._cloud_http(conn, "POST", f"/zones/{zone_id}/dns_records", json_body=body)

        if not res.get("ok"):
            err_code = 403 if res.get("status_code") == 403 else 502
            raise HTTPException(status_code=err_code, detail=_format_cf_dns_error(res, "Cloudflare DNS save failed", prov))
        item = (res.get("data") or {}).get("result") or body
        return _normalize_cloud_record(prov, zone_id, item)

    if prov == "digitalocean":
        body = {
            "type": rtype,
            "name": name,
            "data": content,
            "ttl": ttl if ttl >= 30 else 1800,
        }
        if payload.priority is not None:
            body["priority"] = int(payload.priority)
        if record_id:
            res = await cc._cloud_http(conn, "PUT", f"/domains/{zone_id}/records/{record_id}", json_body=body)
        else:
            res = await cc._cloud_http(conn, "POST", f"/domains/{zone_id}/records", json_body=body)
        if not res.get("ok"):
            raise HTTPException(status_code=502, detail=cc._extract_api_error(res, "DigitalOcean DNS save failed"))
        item = (res.get("data") or {}).get("domain_record") or body
        return _normalize_cloud_record(prov, zone_id, item)

    raise HTTPException(status_code=400, detail=f"Unsupported DNS provider '{prov}'.")


@router.get("/overview")
async def get_dns_overview(db: AsyncSession = Depends(get_db)):
    """Aggregate live Cloud DNS zones + all local panel domains (Websites, Deployments, Tunnels, Local DNS, /etc/hosts)."""
    websites = (await db.execute(select(Website).order_by(Website.id.desc()))).scalars().all()
    apps = (await db.execute(select(DeployedApp).order_by(DeployedApp.id.desc()))).scalars().all()
    tunnels = (await db.execute(select(TunnelConfig).order_by(TunnelConfig.id.desc()))).scalars().all()
    local_recs = (await db.execute(select(LocalDnsRecord).order_by(LocalDnsRecord.id.desc()))).scalars().all()
    conns = (
        await db.execute(
            select(CloudConnection).order_by(CloudConnection.id.desc())
        )
    ).scalars().all()

    dns_conns = [c for c in conns if (c.provider or "").lower() in DNS_CLOUD_PROVIDERS]

    zone_tasks = [_fetch_zones_for_conn(c) for c in dns_conns]
    zone_results = await asyncio.gather(*zone_tasks, return_exceptions=True) if zone_tasks else []

    cloud_zones: List[Dict[str, Any]] = []
    cloud_warnings: List[Dict[str, Any]] = []
    for conn, zr in zip(dns_conns, zone_results):
        if isinstance(zr, Exception):
            cloud_warnings.append({"connection_id": conn.id, "connection_name": conn.name, "error": str(zr)})
        elif not zr.get("ok"):
            cloud_warnings.append({"connection_id": conn.id, "connection_name": conn.name, "error": zr.get("error", "Cloud API error")})
        else:
            cloud_zones.extend(zr.get("zones", []))

    hosts_path = _hosts_file_path()
    hosts_entries = _parse_hosts_file(hosts_path)
    hosts_by_name: Dict[str, List[str]] = {}
    for he in hosts_entries:
        for hn in he["hostnames"]:
            hosts_by_name.setdefault(hn, [])
            if he["ip"] not in hosts_by_name[hn]:
                hosts_by_name[hn].append(he["ip"])

    local_ip = _detect_local_ip()
    domain_map: Dict[str, Dict[str, Any]] = {}

    def _slot(dom: str) -> Dict[str, Any]:
        key = dom.strip().lower().rstrip(".")
        if key not in domain_map:
            zone_match = _match_cloud_zone(key, cloud_zones)
            is_local_tld = key == "localhost" or key.endswith(".localhost") or key.endswith(".local") or key.endswith(".test")
            domain_map[key] = {
                "domain": key,
                "sources": [],
                "website": None,
                "deployment": None,
                "tunnel": None,
                "local_records": [],
                "hosts_ips": hosts_by_name.get(key, []),
                "cloud_zone": zone_match,
                "is_local_only": is_local_tld,
                "recommended_ip": "127.0.0.1" if is_local_tld else local_ip,
            }
        return domain_map[key]

    for w in websites:
        if not w.domain:
            continue
        item = _slot(w.domain)
        if "Website" not in item["sources"]:
            item["sources"].append("Website")
        item["website"] = {
            "id": w.id,
            "domain": w.domain,
            "project_type": w.project_type,
            "engine": w.engine,
            "port": w.port,
            "target": w.target,
            "ssl": bool(w.ssl),
            "active": bool(w.active),
        }

    for a in apps:
        dom = (a.domain or "").strip().lower()
        if not dom:
            continue
        item = _slot(dom)
        if "Deployment" not in item["sources"]:
            item["sources"].append("Deployment")
        item["deployment"] = {
            "id": a.id,
            "name": a.name,
            "domain": dom,
            "port": a.port,
            "runtime": a.runtime,
            "status": a.status,
        }

    for t in tunnels:
        dom = (t.custom_domain or "").strip().lower()
        if not dom and t.remote_url:
            cleaned = re.sub(r"^https?://", "", t.remote_url.strip()).split("/")[0].split(":")[0].lower()
            dom = cleaned
        if not dom:
            continue
        item = _slot(dom)
        if "Tunnel" not in item["sources"]:
            item["sources"].append("Tunnel")
        item["tunnel"] = {
            "id": str(t.id),
            "name": t.name,
            "tunnel_type": t.tunnel_type,
            "remote_url": t.remote_url or "",
            "local_target": f"{t.local_host or '127.0.0.1'}:{t.local_port}",
            "status": t.status,
            "cloud_tunnel_id": t.cloud_tunnel_id or "",
            "cloud_dns_record_id": t.cloud_dns_record_id or "",
        }

    for lr in local_recs:
        dom = (lr.name or "").strip().lower()
        if not dom:
            continue
        item = _slot(dom)
        if "Local DNS" not in item["sources"]:
            item["sources"].append("Local DNS")
        item["local_records"].append(_serialize_local_record(lr))

    # Count matched panel domains inside each Cloud zone
    for cz in cloud_zones:
        zname = cz["name"].lower().rstrip(".")
        linked = [
            d for d, info in domain_map.items()
            if d == zname or d.endswith(f".{zname}")
        ]
        cz["panel_domains"] = sorted(linked)

    hosts_meta = _write_managed_hosts_artifacts(local_recs, attempt_system_write=False)

    return {
        "host_info": {
            "hostname": socket.gethostname(),
            "local_ip": local_ip,
            "os_type": get_os_type(),
            "hosts_file": hosts_path,
            "hosts_writable": hosts_meta["hosts_writable"],
            "managed_hosts_file": hosts_meta["staged_file"],
        },
        "cloud_connections": [cc._serialize_conn(c) for c in dns_conns],
        "cloud_zones": cloud_zones,
        "cloud_warnings": cloud_warnings,
        "panel_domains": sorted(domain_map.values(), key=lambda x: x["domain"]),
        "local_records": [_serialize_local_record(r) for r in local_recs],
        "hosts_entries": hosts_entries,
        "managed_hosts_preview": hosts_meta["preview"],
        "apply_hosts_command": hosts_meta["apply_command"],
    }


async def _collect_panel_hosts_for_zone(db: AsyncSession, zone_name: str = "") -> List[str]:
    clean_zone = _clean_dns_token(zone_name).lower().rstrip(".")
    hosts: List[str] = []
    for model, attr in (
        (Website, Website.domain),
        (DeployedApp, DeployedApp.domain),
        (TunnelConfig, TunnelConfig.custom_domain),
        (LocalDnsRecord, LocalDnsRecord.name),
    ):
        vals = (await db.execute(select(attr))).scalars().all()
        for v in vals:
            h = _clean_dns_token(str(v or "")).lower().rstrip(".")
            if not h:
                continue
            if not clean_zone or h == clean_zone or h.endswith(f".{clean_zone}"):
                hosts.append(h)
    return list(dict.fromkeys(hosts))


@router.get("/cloud/{conn_id}/full")
async def get_cloud_account_full_dns(
    conn_id: int,
    account_id: str = "",
    db: AsyncSession = Depends(get_db),
):
    """Fetch full DNS inventory for a Cloud Account: all zones, all paginated records (with live NS fallback on 403), DNSSEC, token diagnostics, and all Cloudflare Tunnels & hostnames."""
    conn = await _get_dns_conn(db, conn_id)
    prov = (conn.provider or "").lower().strip()
    saved_acct = cc._cf_account_id(conn) if prov == "cloudflare" else ""
    req_acct = account_id.strip() or saved_acct

    accounts_map: Dict[str, str] = {}
    if saved_acct:
        accounts_map[saved_acct] = str((cc._parse_conn_meta(conn)).get("account_name") or saved_acct)
    if req_acct and req_acct not in accounts_map:
        accounts_map[req_acct] = req_acct

    warnings: List[str] = []
    if prov == "cloudflare":
        acc_res = await cc._cloud_http(conn, "GET", "/accounts?per_page=20")
        if acc_res.get("ok") and isinstance(acc_res.get("data"), dict):
            for a in acc_res["data"].get("result", []) or []:
                aid = str(a.get("id") or "")
                if aid:
                    accounts_map[aid] = str(a.get("name") or aid)

    z_res = await _fetch_zones_for_conn(conn, account_id_override=req_acct)
    zones: List[Dict[str, Any]] = z_res.get("zones", []) if z_res.get("ok") else []
    if not z_res.get("ok") and z_res.get("error"):
        warnings.append(f"Zones query: {z_res['error']}")

    for z in zones:
        aid = str(z.get("account_id") or "")
        if aid and aid not in accounts_map:
            accounts_map[aid] = str(z.get("account_name") or aid)

    resolved_acct = req_acct or (next(iter(accounts_map.keys()), ""))

    tunnel_hostnames: List[Dict[str, Any]] = []
    tunnels_list: List[Dict[str, Any]] = []
    if prov == "cloudflare" and resolved_acct:
        t_hosts, t_list, t_err = await _fetch_cf_account_tunnels(conn, resolved_acct, zones, [])
        tunnel_hostnames = t_hosts
        tunnels_list = t_list
        if t_err and (zones or not z_res.get("ok")):
            warnings.append(t_err)

    # Fetch all DNS records (and DNSSEC for Cloudflare) across every zone in parallel
    rec_tasks = [_fetch_zone_records(conn, z["zone_id"], z["name"]) for z in zones]
    dnssec_tasks = (
        [_fetch_cf_zone_dnssec(conn, z["zone_id"]) for z in zones]
        if prov == "cloudflare"
        else []
    )

    rec_results = await asyncio.gather(*rec_tasks, return_exceptions=True) if rec_tasks else []
    dnssec_results = await asyncio.gather(*dnssec_tasks, return_exceptions=True) if dnssec_tasks else []

    token_diag: Optional[Dict[str, Any]] = None
    all_records: List[Dict[str, Any]] = []
    has_fallback = False

    for idx, z in enumerate(zones):
        rr = rec_results[idx] if idx < len(rec_results) else []
        if isinstance(rr, Exception):
            status_code = getattr(rr, "status_code", 502)
            detail = getattr(rr, "detail", str(rr))
            if prov == "cloudflare" and status_code == 403:
                if token_diag is None:
                    token_diag = await _inspect_cf_token_policies(conn, resolved_acct)
                panel_hosts = await _collect_panel_hosts_for_zone(db, z["name"])
                fb_recs = await _build_cf_fallback_dns_records(
                    z["zone_id"],
                    z["name"],
                    z.get("name_servers") or [],
                    tunnel_hostnames,
                    panel_hosts,
                )
                z["record_count"] = len(fb_recs)
                z["source_mode"] = "public_ns_fallback"
                all_records.extend(fb_recs)
                has_fallback = True
                warnings.append(f"Zone {z['name']}: {detail}")
            else:
                warnings.append(f"Zone {z['name']}: {detail}")
                z["record_count"] = 0
        else:
            z["record_count"] = len(rr)
            z["source_mode"] = "cloud_api"
            all_records.extend(rr)

        if prov == "cloudflare" and idx < len(dnssec_results):
            ds_res = dnssec_results[idx]
            z["dnssec"] = None if isinstance(ds_res, Exception) else ds_res

    if not z_res.get("ok") and not tunnels_list and not tunnel_hostnames:
        raise HTTPException(
            status_code=502,
            detail=warnings[0] if warnings else f"Failed to load Cloud DNS for {conn.name}",
        )

    rec_lookup = {
        (str(r.get("name") or "").lower().rstrip("."), str(r.get("type") or "").upper())
        for r in all_records
    }
    for th in tunnel_hostnames:
        h = str(th.get("hostname") or "").lower().rstrip(".")
        th["has_dns_record"] = (h, "CNAME") in rec_lookup or (h, "A") in rec_lookup

    by_type: Dict[str, int] = {}
    proxied_count = 0
    for r in all_records:
        rt = str(r.get("type") or "OTHER").upper()
        by_type[rt] = by_type.get(rt, 0) + 1
        if r.get("proxied"):
            proxied_count += 1

    accounts_list = [{"id": aid, "name": aname} for aid, aname in accounts_map.items()]
    return {
        "connection": cc._serialize_conn(conn),
        "account_id": resolved_acct,
        "accounts": accounts_list,
        "zones": zones,
        "records": all_records,
        "tunnels": tunnels_list,
        "tunnel_hostnames": tunnel_hostnames,
        "source_mode": "public_ns_fallback" if has_fallback else "cloud_api",
        "token_diagnostics": token_diag,
        "summary": {
            "total_zones": len(zones),
            "total_records": len(all_records),
            "proxied_count": proxied_count,
            "dns_only_count": max(0, len(all_records) - proxied_count),
            "tunnel_count": len(tunnels_list),
            "tunnel_hostname_count": len(tunnel_hostnames),
            "by_type": by_type,
        },
        "bind_export": _build_bind_export(all_records),
        "warnings": warnings,
    }


@router.get("/cloud/{conn_id}/zones/{zone_id}/records")
async def list_cloud_dns_records(
    conn_id: int,
    zone_id: str,
    record_type: str = "",
    search: str = "",
    db: AsyncSession = Depends(get_db),
):
    conn = await _get_dns_conn(db, conn_id)
    prov = (conn.provider or "").lower().strip()
    source_mode = "cloud_api"
    warning = ""
    token_diag: Optional[Dict[str, Any]] = None

    try:
        records = await _fetch_zone_records(conn, zone_id)
    except HTTPException as exc:
        if exc.status_code == 403 and prov == "cloudflare":
            z_det = await cc._cloud_http(conn, "GET", f"/zones/{zone_id}", timeout=10.0)
            if z_det.get("ok") and isinstance(z_det.get("data"), dict):
                z_obj = z_det["data"].get("result") or {}
                zname = str(z_obj.get("name") or "")
                nameservers = z_obj.get("name_servers") or []
                acct_id = str(((z_obj.get("account") or {}).get("id")) or cc._cf_account_id(conn) or "")
                token_diag = await _inspect_cf_token_policies(conn, acct_id)
                t_hosts, _, _ = await _fetch_cf_account_tunnels(
                    conn,
                    acct_id,
                    [{"zone_id": zone_id, "name": zname}],
                    [],
                )
                panel_hosts = await _collect_panel_hosts_for_zone(db, zname)
                records = await _build_cf_fallback_dns_records(zone_id, zname, nameservers, t_hosts, panel_hosts)
                source_mode = "public_ns_fallback"
                warning = (token_diag or {}).get("summary") or str(exc.detail)
            else:
                raise
        else:
            raise

    rt = record_type.strip().upper()
    q = search.strip().lower()
    if rt and rt != "ALL":
        records = [r for r in records if r["type"] == rt]
    if q:
        records = [
            r for r in records
            if q in r["name"].lower() or q in r["content"].lower() or q in r["type"].lower()
        ]
    return {
        "connection_id": conn_id,
        "zone_id": zone_id,
        "provider": conn.provider,
        "source_mode": source_mode,
        "warning": warning,
        "token_diagnostics": token_diag,
        "records": records,
    }


@router.post("/cloud/{conn_id}/zones/{zone_id}/records")
async def create_cloud_dns_record(
    conn_id: int,
    zone_id: str,
    payload: CloudDnsRecordPayload,
    db: AsyncSession = Depends(get_db),
):
    conn = await _get_dns_conn(db, conn_id)
    rec = await _save_or_update_cloud_record(conn, zone_id, payload)
    return {"success": True, "record": rec}


@router.put("/cloud/{conn_id}/zones/{zone_id}/records/{record_id}")
async def update_cloud_dns_record(
    conn_id: int,
    zone_id: str,
    record_id: str,
    payload: CloudDnsRecordPayload,
    db: AsyncSession = Depends(get_db),
):
    conn = await _get_dns_conn(db, conn_id)
    rec = await _save_or_update_cloud_record(conn, zone_id, payload, record_id=record_id)
    return {"success": True, "record": rec}


@router.delete("/cloud/{conn_id}/zones/{zone_id}/records/{record_id}")
async def delete_cloud_dns_record(
    conn_id: int,
    zone_id: str,
    record_id: str,
    db: AsyncSession = Depends(get_db),
):
    conn = await _get_dns_conn(db, conn_id)
    prov = (conn.provider or "").lower().strip()
    if prov == "cloudflare":
        res = await cc._cloud_http(conn, "DELETE", f"/zones/{zone_id}/dns_records/{record_id}")
    elif prov == "digitalocean":
        res = await cc._cloud_http(conn, "DELETE", f"/domains/{zone_id}/records/{record_id}")
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported DNS provider '{prov}'.")

    if not res.get("ok"):
        err_code = 403 if res.get("status_code") == 403 else 502
        raise HTTPException(status_code=err_code, detail=_format_cf_dns_error(res, "Failed to delete DNS record", prov))
    return {"success": True, "deleted_id": record_id}


@router.post("/sync-to-cloud")
async def sync_panel_domain_to_cloud(payload: SyncToCloudPayload, db: AsyncSession = Depends(get_db)):
    """Upsert a DNS record inside a Cloud DNS zone for any local panel domain."""
    conn = await _get_dns_conn(db, payload.conn_id)
    existing = await _fetch_zone_records(conn, payload.zone_id)
    clean_dom = _clean_dns_token(payload.domain).lower().rstrip(".")
    clean_type = (payload.record_type or "A").strip().upper()
    match = next(
        (r for r in existing if r["name"].lower().rstrip(".") == clean_dom and r["type"] == clean_type),
        None,
    )
    rec_payload = CloudDnsRecordPayload(
        type=clean_type,
        name=clean_dom,
        content=payload.content,
        ttl=payload.ttl,
        proxied=payload.proxied,
    )
    saved = await _save_or_update_cloud_record(
        conn,
        payload.zone_id,
        rec_payload,
        record_id=match["id"] if match else None,
    )
    return {
        "success": True,
        "action": "updated" if match else "created",
        "record": saved,
    }


@router.get("/local/records")
async def list_local_dns_records(db: AsyncSession = Depends(get_db)):
    recs = (await db.execute(select(LocalDnsRecord).order_by(LocalDnsRecord.id.desc()))).scalars().all()
    hosts_meta = _write_managed_hosts_artifacts(recs, attempt_system_write=False)
    return {
        "records": [_serialize_local_record(r) for r in recs],
        "hosts_entries": _parse_hosts_file(_hosts_file_path()),
        **hosts_meta,
    }


@router.post("/local/records")
async def create_local_dns_record(payload: LocalDnsRecordPayload, db: AsyncSession = Depends(get_db)):
    rtype, name, content = _validate_record_fields(payload.record_type, payload.name, payload.content)
    zone = _clean_dns_token(payload.zone) or _extract_root_zone(name)
    row = LocalDnsRecord(
        zone=zone.lower(),
        name=name.lower(),
        record_type=rtype,
        content=content,
        ttl=int(payload.ttl or 300),
        priority=payload.priority,
        sync_hosts=bool(payload.sync_hosts),
        source=payload.source or "manual",
        notes=(payload.notes or "")[:255],
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)

    all_recs = (await db.execute(select(LocalDnsRecord).order_by(LocalDnsRecord.id.desc()))).scalars().all()
    hosts_meta = _write_managed_hosts_artifacts(all_recs, attempt_system_write=False)
    return {"success": True, "record": _serialize_local_record(row), "hosts": hosts_meta}


@router.put("/local/records/{record_id}")
async def update_local_dns_record(record_id: int, payload: LocalDnsRecordPayload, db: AsyncSession = Depends(get_db)):
    row = await db.get(LocalDnsRecord, record_id)
    if not row:
        raise HTTPException(status_code=404, detail="Local DNS record not found.")
    rtype, name, content = _validate_record_fields(payload.record_type, payload.name, payload.content)
    row.zone = (_clean_dns_token(payload.zone) or _extract_root_zone(name)).lower()
    row.name = name.lower()
    row.record_type = rtype
    row.content = content
    row.ttl = int(payload.ttl or 300)
    row.priority = payload.priority
    row.sync_hosts = bool(payload.sync_hosts)
    row.notes = (payload.notes or "")[:255]
    await db.commit()
    await db.refresh(row)

    all_recs = (await db.execute(select(LocalDnsRecord).order_by(LocalDnsRecord.id.desc()))).scalars().all()
    hosts_meta = _write_managed_hosts_artifacts(all_recs, attempt_system_write=False)
    return {"success": True, "record": _serialize_local_record(row), "hosts": hosts_meta}


@router.delete("/local/records/{record_id}")
async def delete_local_dns_record(record_id: int, db: AsyncSession = Depends(get_db)):
    row = await db.get(LocalDnsRecord, record_id)
    if not row:
        raise HTTPException(status_code=404, detail="Local DNS record not found.")
    await db.delete(row)
    await db.commit()

    all_recs = (await db.execute(select(LocalDnsRecord).order_by(LocalDnsRecord.id.desc()))).scalars().all()
    hosts_meta = _write_managed_hosts_artifacts(all_recs, attempt_system_write=False)
    return {"success": True, "deleted_id": record_id, "hosts": hosts_meta}


@router.post("/local/sync-from-panel")
async def sync_local_records_from_panel(db: AsyncSession = Depends(get_db)):
    """Ensure every Website, Deployment, and Tunnel domain has a corresponding LocalDnsRecord."""
    websites = (await db.execute(select(Website))).scalars().all()
    apps = (await db.execute(select(DeployedApp))).scalars().all()
    tunnels = (await db.execute(select(TunnelConfig))).scalars().all()
    existing = (await db.execute(select(LocalDnsRecord))).scalars().all()

    existing_keys = {(r.name.lower(), r.record_type.upper()) for r in existing}
    local_ip = _detect_local_ip()
    added: List[Dict[str, Any]] = []

    def _add_candidate(dom: str, source: str, content: str, rtype: str = "A", note: str = ""):
        clean = _clean_dns_token(dom).lower().rstrip(".")
        if not clean or (clean, rtype) in existing_keys:
            return
        existing_keys.add((clean, rtype))
        row = LocalDnsRecord(
            zone=_extract_root_zone(clean),
            name=clean,
            record_type=rtype,
            content=content,
            ttl=300,
            sync_hosts=True,
            source=source,
            notes=note[:255],
        )
        db.add(row)
        added.append({"name": clean, "type": rtype, "content": content, "source": source})

    for w in websites:
        if w.domain:
            is_loc = w.domain.endswith(".localhost") or w.domain == "localhost"
            _add_candidate(w.domain, "website", "127.0.0.1" if is_loc else local_ip, "A", f"Website ({w.engine})")

    for a in apps:
        if a.domain:
            is_loc = a.domain.endswith(".localhost") or a.domain == "localhost"
            _add_candidate(a.domain, "deployment", "127.0.0.1" if is_loc else local_ip, "A", f"App: {a.name} ({a.runtime})")

    for t in tunnels:
        if t.custom_domain:
            if t.cloud_tunnel_id:
                _add_candidate(
                    t.custom_domain,
                    "tunnel",
                    f"{t.cloud_tunnel_id}.cfargotunnel.com",
                    "CNAME",
                    f"Cloudflare Tunnel: {t.name}",
                )
            else:
                _add_candidate(
                    t.custom_domain,
                    "tunnel",
                    t.local_host or "127.0.0.1",
                    "A",
                    f"Tunnel: {t.name} ({t.tunnel_type})",
                )

    await db.commit()
    all_recs = (await db.execute(select(LocalDnsRecord).order_by(LocalDnsRecord.id.desc()))).scalars().all()
    hosts_meta = _write_managed_hosts_artifacts(all_recs, attempt_system_write=False)
    return {
        "success": True,
        "added_count": len(added),
        "added": added,
        "records": [_serialize_local_record(r) for r in all_recs],
        "hosts": hosts_meta,
    }


@router.post("/local/apply-hosts")
async def apply_local_dns_to_hosts(db: AsyncSession = Depends(get_db)):
    all_recs = (await db.execute(select(LocalDnsRecord).order_by(LocalDnsRecord.id.desc()))).scalars().all()
    result = _write_managed_hosts_artifacts(all_recs, attempt_system_write=True)
    return {"success": result["applied_to_system"], **result}


@router.get("/lookup")
async def dns_lookup(
    domain: str = Query(..., min_length=1),
    record_type: str = Query("A"),
    db: AsyncSession = Depends(get_db),
):
    """Run live DNS resolution via OS resolver, /etc/hosts, CrossPanel DB, and optional dig/nslookup."""
    clean_dom = _clean_dns_token(domain).lower().rstrip(".")
    clean_type = (record_type or "A").strip().upper()
    if clean_type not in VALID_RECORD_TYPES:
        clean_type = "A"
    if not clean_dom or not DOMAIN_RE.match(clean_dom):
        raise HTTPException(status_code=400, detail="Enter a valid domain or hostname.")

    def _resolve_socket() -> List[str]:
        try:
            infos = socket.getaddrinfo(clean_dom, None)
            return sorted({i[4][0] for i in infos if i and i[4]})
        except Exception:
            return []

    resolved_ips = await asyncio.to_thread(_resolve_socket)

    raw_tool_output = ""
    tool_used = "socket.getaddrinfo"
    dig_bin = shutil.which("dig")
    nslookup_bin = shutil.which("nslookup")
    try:
        if dig_bin:
            tool_used = "dig"
            proc = await asyncio.create_subprocess_exec(
                dig_bin, "+noall", "+answer", "+comments", clean_dom, clean_type,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=6.0)
            raw_tool_output = out.decode("utf-8", errors="replace").strip()
        elif nslookup_bin:
            tool_used = "nslookup"
            proc = await asyncio.create_subprocess_exec(
                nslookup_bin, f"-type={clean_type}", clean_dom,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=6.0)
            raw_tool_output = out.decode("utf-8", errors="replace").strip()
    except Exception as exc:
        raw_tool_output = f"{tool_used} error: {exc}"

    hosts_entries = _parse_hosts_file(_hosts_file_path())
    hosts_matches = [he for he in hosts_entries if clean_dom in he["hostnames"]]

    local_recs = (
        await db.execute(select(LocalDnsRecord).where(LocalDnsRecord.name == clean_dom))
    ).scalars().all()
    websites = (
        await db.execute(select(Website).where(Website.domain == clean_dom))
    ).scalars().all()
    tunnels = (
        await db.execute(select(TunnelConfig).where(TunnelConfig.custom_domain == clean_dom))
    ).scalars().all()

    return {
        "domain": clean_dom,
        "record_type": clean_type,
        "resolved_ips": resolved_ips,
        "tool_used": tool_used,
        "raw_output": raw_tool_output,
        "hosts_matches": hosts_matches,
        "local_records": [_serialize_local_record(r) for r in local_recs],
        "panel_website_count": len(websites),
        "panel_tunnel_count": len(tunnels),
    }
