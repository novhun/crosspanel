import asyncio
import base64
import ftplib
import hashlib
import hmac
import html
import json
import os
import posixpath
import secrets
import time
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.settings import CloudConnection, SystemSetting

STORAGE_PROVIDER_IDS = ("ftp_storage", "s3_r2", "google_drive", "onedrive", "nextcloud")

STORAGE_PROVIDER_PRESETS: List[Dict[str, Any]] = [
    {
        "id": "ftp_storage",
        "name": "FTP / FTPS / SFTP Backup",
        "category": "storage",
        "description": "Connect any remote FTP, FTPS (TLS), or SFTP (SSH) server to upload and store automated CrossPanel backups.",
        "default_base_url": "ftp://backup.example.com:21",
        "auth_type": "basic",
        "auth_header": "Authorization",
        "token_hint": "FTP / SFTP account password",
        "sample_endpoints": [],
    },
    {
        "id": "s3_r2",
        "name": "AWS S3 / Cloudflare R2 / MinIO",
        "category": "storage",
        "description": "Connect S3-compatible object storage (AWS S3, Cloudflare R2, MinIO, Wasabi, Backblaze B2, DigitalOcean Spaces) for off-site backups.",
        "default_base_url": "https://<account_id>.r2.cloudflarestorage.com",
        "auth_type": "api_key",
        "auth_header": "Authorization",
        "token_hint": "S3 / R2 Secret Access Key",
        "sample_endpoints": [],
    },
    {
        "id": "google_drive",
        "name": "Google Drive",
        "category": "storage",
        "description": "Connect Google Drive via Drive API v3 (OAuth Access Token or Refresh Token) to store and retrieve CrossPanel backups.",
        "default_base_url": "https://www.googleapis.com/drive/v3",
        "auth_type": "bearer",
        "auth_header": "Authorization",
        "token_hint": "Google OAuth Access Token (or Refresh Token if Client ID & Secret are set)",
        "sample_endpoints": [
            {"label": "Drive Quota & Account", "method": "GET", "path": "/about?fields=user,storageQuota"},
            {"label": "List Backup Files", "method": "GET", "path": "/files?pageSize=20&fields=files(id,name,size,modifiedTime)"},
        ],
    },
    {
        "id": "onedrive",
        "name": "Microsoft OneDrive",
        "category": "storage",
        "description": "Connect Microsoft OneDrive via Microsoft Graph API (supports simple & large chunked uploads) for automated backups.",
        "default_base_url": "https://graph.microsoft.com/v1.0",
        "auth_type": "bearer",
        "auth_header": "Authorization",
        "token_hint": "Microsoft Graph OAuth Access Token (or Refresh Token if Client ID & Secret are set)",
        "sample_endpoints": [
            {"label": "Drive Info & Quota", "method": "GET", "path": "/me/drive"},
            {"label": "Root Children", "method": "GET", "path": "/me/drive/root/children"},
        ],
    },
    {
        "id": "nextcloud",
        "name": "Nextcloud (WebDAV)",
        "category": "storage",
        "description": "Connect self-hosted Nextcloud or ownCloud via WebDAV using your username and an App Password for encrypted off-site backups.",
        "default_base_url": "https://cloud.example.com",
        "auth_type": "basic",
        "auth_header": "Authorization",
        "token_hint": "Nextcloud App Password (Settings -> Security -> Devices & sessions)",
        "sample_endpoints": [],
    },
]


def is_storage_provider(provider: str) -> bool:
    return (provider or "").strip().lower() in STORAGE_PROVIDER_IDS


def _parse_meta(conn: CloudConnection) -> Dict[str, Any]:
    try:
        parsed = json.loads(conn.meta_json or "{}")
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def _clean_remote_path(path: str, leading_slash: bool = False) -> str:
    raw = (path or "").replace("\\", "/").strip()
    parts = [p for p in raw.split("/") if p and p not in (".", "..")]
    joined = "/".join(parts)
    if leading_slash:
        return f"/{joined}" if joined else "/"
    return joined


def _join_remote(base_dir: str, extra_sub: str = "", filename: str = "") -> str:
    parts = [
        _clean_remote_path(base_dir, leading_slash=False),
        _clean_remote_path(extra_sub, leading_slash=False),
        os.path.basename(filename) if filename else "",
    ]
    return "/".join(p for p in parts if p)


def _format_size(n: int) -> str:
    if n >= 1024 * 1024 * 1024:
        return f"{round(n / (1024 ** 3), 2)} GB"
    if n >= 1024 * 1024:
        return f"{round(n / (1024 ** 2), 2)} MB"
    if n >= 1024:
        return f"{round(n / 1024, 1)} KB"
    return f"{n} B"


# ==============================================================================
# Pure-Python AWS Signature Version 4 (for AWS S3, Cloudflare R2, MinIO, etc.)
# ==============================================================================

def _hmac_sha256(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _s3_signing_key(secret_key: str, date_stamp: str, region: str, service: str = "s3") -> bytes:
    k_date = _hmac_sha256(("AWS4" + secret_key).encode("utf-8"), date_stamp)
    k_region = _hmac_sha256(k_date, region)
    k_service = _hmac_sha256(k_region, service)
    return _hmac_sha256(k_service, "aws4_request")


def _build_s3_request(
    method: str,
    endpoint: str,
    bucket: str,
    key: str,
    access_key: str,
    secret_key: str,
    region: str = "auto",
    query_params: Optional[Dict[str, str]] = None,
    payload: bytes = b"",
    content_type: str = "",
) -> Tuple[str, Dict[str, str]]:
    ep = (endpoint or "").strip().rstrip("/")
    if not ep.startswith(("http://", "https://")):
        ep = f"https://{ep}"
    parsed = urllib.parse.urlparse(ep)
    host = parsed.netloc

    clean_bucket = bucket.strip().strip("/")
    clean_key = key.strip().lstrip("/")
    base_path = parsed.path.rstrip("/")
    raw_uri = f"{base_path}/{clean_bucket}" + (f"/{clean_key}" if clean_key else "")
    canonical_uri = urllib.parse.quote(raw_uri, safe="/-_.~")

    params = query_params or {}
    canonical_qs = "&".join(
        f"{urllib.parse.quote(k, safe='-_.~')}={urllib.parse.quote(str(v), safe='-_.~')}"
        for k, v in sorted(params.items())
    )

    now = datetime.now(timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    payload_hash = hashlib.sha256(payload).hexdigest()

    headers_to_sign: Dict[str, str] = {
        "host": host,
        "x-amz-content-sha256": payload_hash,
        "x-amz-date": amz_date,
    }
    if content_type:
        headers_to_sign["content-type"] = content_type

    sorted_keys = sorted(headers_to_sign.keys())
    canonical_headers = "".join(f"{k}:{headers_to_sign[k].strip()}\n" for k in sorted_keys)
    signed_headers = ";".join(sorted_keys)

    canonical_request = "\n".join([
        method.upper(),
        canonical_uri,
        canonical_qs,
        canonical_headers,
        signed_headers,
        payload_hash,
    ])

    eff_region = (region or "auto").strip() or "auto"
    credential_scope = f"{date_stamp}/{eff_region}/s3/aws4_request"
    string_to_sign = "\n".join([
        "AWS4-HMAC-SHA256",
        amz_date,
        credential_scope,
        hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
    ])
    signing_key = _s3_signing_key(secret_key, date_stamp, eff_region, "s3")
    signature = hmac.new(signing_key, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    auth_header = (
        f"AWS4-HMAC-SHA256 Credential={access_key}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )

    req_headers: Dict[str, str] = {
        "Host": host,
        "x-amz-date": amz_date,
        "x-amz-content-sha256": payload_hash,
        "Authorization": auth_header,
    }
    if content_type:
        req_headers["Content-Type"] = content_type

    full_url = f"{parsed.scheme}://{host}{canonical_uri}" + (f"?{canonical_qs}" if canonical_qs else "")
    return full_url, req_headers


# ==============================================================================
# OAuth Token Resolver (Google Drive & OneDrive)
# ==============================================================================

async def _resolve_google_access_token(conn: CloudConnection, meta: Dict[str, Any]) -> str:
    token = (conn.api_token or "").strip()
    client_id = str(meta.get("client_id") or os.environ.get("GOOGLE_DRIVE_CLIENT_ID") or "").strip()
    client_secret = str(meta.get("client_secret") or os.environ.get("GOOGLE_DRIVE_CLIENT_SECRET") or "").strip()
    refresh_token = str(meta.get("refresh_token") or "").strip()
    cached_access = str(meta.get("access_token") or "").strip()
    expires_at = float(meta.get("token_expires_at") or 0)

    # Reuse still-valid cached OAuth access token when available
    if cached_access and expires_at > time.time() + 60:
        return cached_access

    # Allow user to store refresh_token in meta OR in api_token when client_id + client_secret are provided
    eff_refresh = refresh_token or (token if (client_id and client_secret and not token.startswith("ya29.")) else "")
    if client_id and client_secret and eff_refresh:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "refresh_token": eff_refresh,
                    "grant_type": "refresh_token",
                },
            )
            if resp.status_code >= 400:
                raise RuntimeError(f"Google OAuth token refresh failed (HTTP {resp.status_code}): {resp.text[:200]}")
            data = resp.json()
            access = str(data.get("access_token") or "").strip()
            if not access:
                raise RuntimeError("Google OAuth refresh returned no access_token.")
            return access
    if cached_access:
        return cached_access
    if not token:
        raise RuntimeError("Google Drive OAuth Login or Access Token is required.")
    return token


# ==============================================================================
# Google Drive OAuth 2.0 Interactive Login Flow
# ==============================================================================

GOOGLE_OAUTH_SETTINGS_KEY = "google_drive_oauth_config"
_GOOGLE_OAUTH_STATES: Dict[str, Dict[str, Any]] = {}


def _prune_google_oauth_states() -> None:
    now = time.time()
    expired = [k for k, v in _GOOGLE_OAUTH_STATES.items() if now - float(v.get("created_at", 0)) > 600]
    for k in expired:
        _GOOGLE_OAUTH_STATES.pop(k, None)


async def get_google_drive_oauth_config(db: AsyncSession, include_secret: bool = False) -> Dict[str, Any]:
    res = await db.execute(select(SystemSetting).where(SystemSetting.key == GOOGLE_OAUTH_SETTINGS_KEY))
    row = res.scalar_one_or_none()
    stored: Dict[str, Any] = {}
    if row and row.value:
        try:
            parsed = json.loads(row.value)
            if isinstance(parsed, dict):
                stored = parsed
        except Exception:
            pass
    client_id = str(stored.get("client_id") or os.environ.get("GOOGLE_DRIVE_CLIENT_ID") or "").strip()
    client_secret = str(stored.get("client_secret") or os.environ.get("GOOGLE_DRIVE_CLIENT_SECRET") or "").strip()
    out: Dict[str, Any] = {
        "configured": bool(client_id and client_secret),
        "client_id": client_id,
        "has_secret": bool(client_secret),
        "callback_path": "/api/cloud/storage/oauth/callback/google_drive",
    }
    if include_secret:
        out["client_secret"] = client_secret
    return out


async def save_google_drive_oauth_config(db: AsyncSession, client_id: str, client_secret: str = "") -> Dict[str, Any]:
    current = await get_google_drive_oauth_config(db, include_secret=True)
    cid = (client_id or "").strip()
    csec = (client_secret or "").strip() or str(current.get("client_secret") or "")
    payload = json.dumps({"client_id": cid, "client_secret": csec})
    res = await db.execute(select(SystemSetting).where(SystemSetting.key == GOOGLE_OAUTH_SETTINGS_KEY))
    row = res.scalar_one_or_none()
    if row:
        row.value = payload
    else:
        db.add(SystemSetting(key=GOOGLE_OAUTH_SETTINGS_KEY, value=payload, description="Google Drive OAuth 2.0 client credentials"))
    await db.commit()
    return await get_google_drive_oauth_config(db, include_secret=False)


async def start_google_drive_oauth(
    db: AsyncSession,
    redirect_origin: str,
    client_id: str = "",
    client_secret: str = "",
    connection_name: str = "",
    folder_id: str = "",
    folder_name: str = "CrossPanelBackups",
    conn_id: Optional[int] = None,
) -> Dict[str, Any]:
    _prune_google_oauth_states()
    saved = await get_google_drive_oauth_config(db, include_secret=True)
    cid = (client_id or "").strip() or str(saved.get("client_id") or "")
    csec = (client_secret or "").strip() or str(saved.get("client_secret") or "")

    if not cid or not csec:
        raise ValueError("Google OAuth Client ID and Client Secret are required before signing in with Google.")

    # Persist credentials so future sign-ins are one-click
    if (client_id or "").strip() or (client_secret or "").strip():
        await save_google_drive_oauth_config(db, cid, csec)

    origin = (redirect_origin or "http://localhost:5173").strip().rstrip("/")
    redirect_uri = f"{origin}/api/cloud/storage/oauth/callback/google_drive"
    state = secrets.token_urlsafe(24)
    _GOOGLE_OAUTH_STATES[state] = {
        "created_at": time.time(),
        "origin": origin,
        "redirect_uri": redirect_uri,
        "client_id": cid,
        "client_secret": csec,
        "connection_name": (connection_name or "").strip(),
        "folder_id": (folder_id or "").strip(),
        "folder_name": (folder_name or "CrossPanelBackups").strip() or "CrossPanelBackups",
        "conn_id": conn_id,
    }

    params = urllib.parse.urlencode({
        "client_id": cid,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "https://www.googleapis.com/auth/drive.file https://www.googleapis.com/auth/userinfo.email",
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": state,
    })
    return {
        "authorize_url": f"https://accounts.google.com/o/oauth2/v2/auth?{params}",
        "redirect_uri": redirect_uri,
        "state": state,
    }


async def _ensure_google_drive_folder(access_token: str, folder_name: str) -> str:
    clean_name = (folder_name or "CrossPanelBackups").strip().replace("'", "")
    if not clean_name:
        return ""
    headers = {"Authorization": f"Bearer {access_token}"}
    async with httpx.AsyncClient(timeout=20.0) as client:
        q = f"name='{clean_name}' and mimeType='application/vnd.google-apps.folder' and trashed=false"
        search = await client.get(
            "https://www.googleapis.com/drive/v3/files",
            params={"q": q, "pageSize": 1, "fields": "files(id,name)"},
            headers=headers,
        )
        if search.status_code == 200:
            files = search.json().get("files") or []
            if files and files[0].get("id"):
                return str(files[0]["id"])
        create = await client.post(
            "https://www.googleapis.com/drive/v3/files",
            params={"fields": "id,name"},
            headers={**headers, "Content-Type": "application/json"},
            json={"name": clean_name, "mimeType": "application/vnd.google-apps.folder"},
        )
        if create.status_code in (200, 201):
            return str(create.json().get("id") or "")
    return ""


async def complete_google_drive_oauth_callback(
    db: AsyncSession,
    state: str,
    code: str = "",
    oauth_error: Optional[str] = None,
) -> Dict[str, Any]:
    _prune_google_oauth_states()
    st = _GOOGLE_OAUTH_STATES.pop((state or "").strip(), None)
    if not st:
        return {"success": False, "error": "OAuth state expired or invalid. Please click 'Sign in with Google' again.", "origin": "*"}

    origin = str(st.get("origin") or "*")
    if oauth_error:
        return {"success": False, "error": f"Google sign-in declined: {oauth_error}", "origin": origin}
    if not code:
        return {"success": False, "error": "Missing authorization code from Google.", "origin": origin}

    cid = str(st["client_id"])
    csec = str(st["client_secret"])
    redirect_uri = str(st["redirect_uri"])

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            tok_resp = await client.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "client_id": cid,
                    "client_secret": csec,
                    "code": code,
                    "grant_type": "authorization_code",
                    "redirect_uri": redirect_uri,
                },
            )
    except Exception as exc:
        return {"success": False, "error": f"Failed contacting Google OAuth token endpoint: {exc}", "origin": origin}

    if tok_resp.status_code >= 400:
        return {"success": False, "error": f"Google token exchange failed (HTTP {tok_resp.status_code}): {tok_resp.text[:220]}", "origin": origin}

    tok_data = tok_resp.json() if tok_resp.content else {}
    access_token = str(tok_data.get("access_token") or "").strip()
    refresh_token = str(tok_data.get("refresh_token") or "").strip()
    expires_in = int(tok_data.get("expires_in") or 3500)
    if not access_token:
        return {"success": False, "error": "Google did not return an access_token.", "origin": origin}

    # Fetch user profile & Drive quota
    email = ""
    display_name = ""
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            about_r = await client.get(
                "https://www.googleapis.com/drive/v3/about",
                params={"fields": "user(displayName,emailAddress),storageQuota"},
                headers={"Authorization": f"Bearer {access_token}"},
            )
            if about_r.status_code == 200:
                u = about_r.json().get("user") or {}
                email = str(u.get("emailAddress") or "")
                display_name = str(u.get("displayName") or "")
    except Exception:
        pass

    folder_id = str(st.get("folder_id") or "").strip()
    folder_name = str(st.get("folder_name") or "CrossPanelBackups").strip()
    if not folder_id:
        try:
            folder_id = await _ensure_google_drive_folder(access_token, folder_name)
        except Exception:
            folder_id = ""

    conn_row: Optional[CloudConnection] = None
    if st.get("conn_id"):
        conn_row = await db.get(CloudConnection, int(st["conn_id"]))
    if not conn_row and email:
        existing_rows = (
            await db.execute(select(CloudConnection).where(CloudConnection.provider == "google_drive"))
        ).scalars().all()
        for r in existing_rows:
            if _parse_meta(r).get("account_email") == email:
                conn_row = r
                break

    existing_meta = _parse_meta(conn_row) if conn_row else {}
    eff_refresh = refresh_token or str(existing_meta.get("refresh_token") or "")
    meta_out: Dict[str, Any] = {
        **existing_meta,
        "auth_method": "oauth",
        "client_id": cid,
        "client_secret": csec,
        "refresh_token": eff_refresh,
        "access_token": access_token,
        "token_expires_at": time.time() + expires_in,
        "account_email": email,
        "account_name": display_name,
        "folder_id": folder_id,
        "folder_name": folder_name,
    }
    conn_name = str(st.get("connection_name") or "").strip() or (f"Google Drive ({email})" if email else "Google Drive")
    stored_token = eff_refresh or access_token
    status_msg = f"Signed in as {email or display_name or 'Google Account'}" + (f" · Folder: {folder_name}" if folder_id else "")

    if conn_row:
        conn_row.name = conn_name
        conn_row.base_url = "https://www.googleapis.com/drive/v3"
        conn_row.auth_type = "bearer"
        conn_row.auth_header = "Authorization"
        conn_row.api_token = stored_token
        conn_row.status = "connected"
        conn_row.last_message = status_msg[:250]
        conn_row.last_checked = datetime.utcnow()
        conn_row.meta_json = json.dumps(meta_out)
    else:
        conn_row = CloudConnection(
            name=conn_name,
            provider="google_drive",
            base_url="https://www.googleapis.com/drive/v3",
            auth_type="bearer",
            auth_header="Authorization",
            api_token=stored_token,
            region="global",
            status="connected",
            last_message=status_msg[:250],
            last_checked=datetime.utcnow(),
            meta_json=json.dumps(meta_out),
        )
        db.add(conn_row)

    await db.commit()
    await db.refresh(conn_row)
    return {
        "success": True,
        "email": email,
        "display_name": display_name,
        "folder_id": folder_id,
        "connection": {
            "id": conn_row.id,
            "name": conn_row.name,
            "provider": conn_row.provider,
            "status": conn_row.status,
            "last_message": conn_row.last_message,
        },
        "origin": origin,
    }


def render_google_oauth_callback_html(result: Dict[str, Any]) -> str:
    ok = bool(result.get("success"))
    title = "Connected to Google Drive" if ok else "Google Drive Sign-In Failed"
    msg = (
        f"Signed in as {result.get('email') or result.get('display_name') or 'Google Account'}. You can close this window."
        if ok
        else str(result.get("error") or "Authentication failed")
    )
    payload_json = json.dumps({"type": "crosspanel-cloud-oauth", "provider": "google_drive", **result})
    origin_json = json.dumps(str(result.get("origin") or "*"))
    return f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8" /><title>{html.escape(title)}</title>
<style>body{{font-family:system-ui,-apple-system,sans-serif;background:#0b1120;color:#e2e8f0;display:grid;place-items:center;min-height:100vh;margin:0;padding:24px}}
.card{{max-width:440px;border:1px solid rgba(148,163,184,.25);border-radius:16px;padding:24px;background:#0f172a;text-align:center}}
h1{{font-size:18px;margin:0 0 8px}}p{{font-size:13px;color:#94a3b8;line-height:1.5;margin:0 0 16px}}</style></head>
<body><div class="card"><h1>{html.escape(title)}</h1><p>{html.escape(msg)}</p>
<button onclick="window.close()" style="padding:8px 16px;border-radius:8px;border:none;background:#06b6d4;color:#042f2e;font-weight:600;cursor:pointer">Close Window</button></div>
<script>try{{if(window.opener){{window.opener.postMessage({payload_json},{origin_json});}}if({json.dumps(ok)}){{setTimeout(function(){{window.close();}},700);}}}}catch(e){{}}</script>
</body></html>"""


async def _resolve_onedrive_access_token(conn: CloudConnection, meta: Dict[str, Any]) -> str:
    token = (conn.api_token or "").strip()
    client_id = str(meta.get("client_id") or "").strip()
    client_secret = str(meta.get("client_secret") or "").strip()
    refresh_token = str(meta.get("refresh_token") or "").strip()
    tenant = str(meta.get("tenant_id") or "common").strip() or "common"

    eff_refresh = refresh_token or (token if (client_id and client_secret and token.startswith("M.R")) else "")
    if client_id and client_secret and eff_refresh:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token",
                data={
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "refresh_token": eff_refresh,
                    "grant_type": "refresh_token",
                    "scope": "Files.ReadWrite offline_access",
                },
            )
            if resp.status_code >= 400:
                raise RuntimeError(f"Microsoft OAuth token refresh failed (HTTP {resp.status_code}): {resp.text[:200]}")
            data = resp.json()
            access = str(data.get("access_token") or "").strip()
            if not access:
                raise RuntimeError("Microsoft OAuth refresh returned no access_token.")
            return access
    if not token:
        raise RuntimeError("Microsoft Graph OAuth Access Token (or Refresh Token credentials) is required.")
    return token


# ==============================================================================
# FTP / FTPS / SFTP Helpers (Blocking -> run in thread)
# ==============================================================================

def _parse_ftp_params(conn: CloudConnection, meta: Dict[str, Any]) -> Dict[str, Any]:
    raw_url = (conn.base_url or "").strip()
    proto = str(meta.get("protocol") or "").strip().lower()
    host = ""
    port = int(meta.get("port") or 0)

    if "://" in raw_url:
        p = urllib.parse.urlparse(raw_url)
        if not proto and p.scheme in ("ftp", "ftps", "sftp"):
            proto = p.scheme
        host = p.hostname or ""
        if not port and p.port:
            port = p.port
    else:
        parts = raw_url.split(":")
        host = parts[0].strip()
        if len(parts) > 1 and parts[1].isdigit() and not port:
            port = int(parts[1])

    if proto not in ("ftp", "ftps", "sftp"):
        proto = "ftp"
    if not port:
        port = 22 if proto == "sftp" else 21

    username = str(meta.get("username") or "").strip()
    password = (conn.api_token or "").strip()
    # Support user:password inside api_token if username omitted
    if not username and ":" in password:
        username, password = password.split(":", 1)
    if not username:
        username = "anonymous"

    remote_path = _clean_remote_path(str(meta.get("remote_path") or "/backups"), leading_slash=True)
    passive = bool(meta.get("passive", True))
    return {
        "protocol": proto,
        "host": host,
        "port": port,
        "username": username,
        "password": password,
        "remote_path": remote_path,
        "passive": passive,
    }


def _ftp_ensure_dir(ftp_client: ftplib.FTP, remote_dir: str) -> None:
    clean = _clean_remote_path(remote_dir, leading_slash=False)
    if not clean:
        return
    try:
        ftp_client.cwd("/")
    except Exception:
        pass
    for segment in clean.split("/"):
        try:
            ftp_client.cwd(segment)
        except Exception:
            ftp_client.mkd(segment)
            ftp_client.cwd(segment)


def _sftp_ensure_dir(sftp: Any, remote_dir: str) -> None:
    clean = _clean_remote_path(remote_dir, leading_slash=True)
    if clean == "/":
        return
    cur = ""
    for seg in clean.strip("/").split("/"):
        cur = f"{cur}/{seg}"
        try:
            sftp.stat(cur)
        except Exception:
            try:
                sftp.mkdir(cur)
            except Exception:
                pass


def _ftp_sync_op(
    params: Dict[str, Any],
    op: str,
    local_file: Optional[Path] = None,
    remote_subpath: str = "",
    remote_filename: str = "",
) -> Dict[str, Any]:
    host = params["host"]
    port = params["port"]
    proto = params["protocol"]
    if not host:
        raise RuntimeError("FTP/SFTP hostname is required.")

    target_dir = _clean_remote_path(
        posixpath.join(params["remote_path"], _clean_remote_path(remote_subpath, leading_slash=False)),
        leading_slash=True,
    )

    if proto == "sftp":
        import paramiko
        transport = paramiko.Transport((host, port))
        transport.banner_timeout = 15
        try:
            transport.connect(username=params["username"], password=params["password"])
            sftp = paramiko.SFTPClient.from_transport(transport)
            try:
                if op == "test":
                    _sftp_ensure_dir(sftp, target_dir)
                    entries = sftp.listdir(target_dir)
                    return {"ok": True, "message": f"SFTP connected ({host}:{port}, {len(entries)} items in {target_dir})"}
                if op == "list":
                    try:
                        attrs = sftp.listdir_attr(target_dir)
                    except FileNotFoundError:
                        return {"ok": True, "files": []}
                    files = [
                        {
                            "id": posixpath.join(target_dir, a.filename),
                            "name": a.filename,
                            "path": posixpath.join(target_dir, a.filename),
                            "size": int(a.st_size or 0),
                            "size_label": _format_size(int(a.st_size or 0)),
                            "modified": datetime.fromtimestamp(a.st_mtime, tz=timezone.utc).isoformat() if a.st_mtime else "",
                        }
                        for a in attrs
                        if not a.filename.startswith(".")
                    ]
                    return {"ok": True, "files": files}
                if op == "upload" and local_file:
                    _sftp_ensure_dir(sftp, target_dir)
                    remote_full = posixpath.join(target_dir, remote_filename or local_file.name)
                    sftp.put(str(local_file), remote_full)
                    return {"ok": True, "remote_path": remote_full, "message": f"Uploaded to sftp://{host}:{port}{remote_full}"}
                if op == "download" and local_file:
                    remote_full = remote_filename if remote_filename.startswith("/") else posixpath.join(target_dir, remote_filename)
                    sftp.get(remote_full, str(local_file))
                    return {"ok": True, "local_path": str(local_file), "message": f"Downloaded {remote_full}"}
            finally:
                sftp.close()
        finally:
            transport.close()
        return {"ok": False, "message": "Unsupported SFTP operation"}

    # FTP / FTPS
    ftp = ftplib.FTP_TLS() if proto == "ftps" else ftplib.FTP()
    ftp.connect(host, port, timeout=20)
    try:
        ftp.login(params["username"], params["password"])
        if proto == "ftps" and isinstance(ftp, ftplib.FTP_TLS):
            ftp.prot_p()
        ftp.set_pasv(params["passive"])

        if op == "test":
            _ftp_ensure_dir(ftp, target_dir)
            names = ftp.nlst()
            return {"ok": True, "message": f"{proto.upper()} connected ({host}:{port}, {len(names)} items in {target_dir})"}

        if op == "list":
            try:
                _ftp_ensure_dir(ftp, target_dir)
            except Exception:
                return {"ok": True, "files": []}
            files: List[Dict[str, Any]] = []
            try:
                for name, facts in ftp.mlsd():
                    if name in (".", "..") or facts.get("type") == "dir":
                        continue
                    sz = int(facts.get("size") or 0)
                    files.append({
                        "id": posixpath.join(target_dir, name),
                        "name": name,
                        "path": posixpath.join(target_dir, name),
                        "size": sz,
                        "size_label": _format_size(sz),
                        "modified": facts.get("modify") or "",
                    })
            except Exception:
                for raw_name in ftp.nlst():
                    bn = os.path.basename(raw_name.rstrip("/"))
                    if bn in ("", ".", ".."):
                        continue
                    sz = 0
                    try:
                        sz = int(ftp.size(bn) or 0)
                    except Exception:
                        pass
                    files.append({
                        "id": posixpath.join(target_dir, bn),
                        "name": bn,
                        "path": posixpath.join(target_dir, bn),
                        "size": sz,
                        "size_label": _format_size(sz),
                        "modified": "",
                    })
            return {"ok": True, "files": files}

        if op == "upload" and local_file:
            _ftp_ensure_dir(ftp, target_dir)
            fname = remote_filename or local_file.name
            with open(local_file, "rb") as fp:
                ftp.storbinary(f"STOR {fname}", fp)
            remote_full = posixpath.join(target_dir, fname)
            return {"ok": True, "remote_path": remote_full, "message": f"Uploaded to {proto}://{host}:{port}{remote_full}"}

        if op == "download" and local_file:
            remote_full = remote_filename if remote_filename.startswith("/") else posixpath.join(target_dir, remote_filename)
            with open(local_file, "wb") as fp:
                ftp.retrbinary(f"RETR {remote_full}", fp.write)
            return {"ok": True, "local_path": str(local_file), "message": f"Downloaded {remote_full}"}
    finally:
        try:
            ftp.quit()
        except Exception:
            try:
                ftp.close()
            except Exception:
                pass
    return {"ok": False, "message": "Unsupported FTP operation"}


# ==============================================================================
# Unified CloudStorageService
# ==============================================================================

class CloudStorageService:
    @classmethod
    async def test_connection(cls, conn: CloudConnection) -> Dict[str, Any]:
        t0 = time.perf_counter()
        prov = (conn.provider or "").strip().lower()
        meta = _parse_meta(conn)
        try:
            if prov == "ftp_storage":
                params = _parse_ftp_params(conn, meta)
                res = await asyncio.to_thread(_ftp_sync_op, params, "test")
                return {
                    "ok": bool(res.get("ok")),
                    "status_code": 200 if res.get("ok") else 500,
                    "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                    "message": res.get("message", "Connected"),
                    "data": res,
                }

            if prov == "s3_r2":
                bucket = str(meta.get("bucket") or "").strip()
                access_key = str(meta.get("access_key_id") or "").strip()
                secret_key = (conn.api_token or "").strip()
                if not bucket or not access_key or not secret_key:
                    raise RuntimeError("S3 / R2 requires Endpoint URL, Bucket Name, Access Key ID, and Secret Access Key.")
                url, headers = _build_s3_request(
                    "GET",
                    conn.base_url,
                    bucket,
                    "",
                    access_key,
                    secret_key,
                    region=conn.region or "auto",
                    query_params={"list-type": "2", "max-keys": "5"},
                )
                async with httpx.AsyncClient(timeout=20.0, verify=True) as client:
                    resp = await client.get(url, headers=headers)
                ok = 200 <= resp.status_code < 300
                return {
                    "ok": ok,
                    "status_code": resp.status_code,
                    "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                    "message": f"S3/R2 bucket '{bucket}' accessible (HTTP {resp.status_code})" if ok else f"S3/R2 error HTTP {resp.status_code}: {resp.text[:220]}",
                    "data": {"bucket": bucket, "region": conn.region or "auto"},
                    "error": None if ok else resp.text[:300],
                }

            if prov == "google_drive":
                token = await _resolve_google_access_token(conn, meta)
                async with httpx.AsyncClient(timeout=20.0) as client:
                    resp = await client.get(
                        "https://www.googleapis.com/drive/v3/about",
                        params={"fields": "user(displayName,emailAddress),storageQuota"},
                        headers={"Authorization": f"Bearer {token}"},
                    )
                ok = 200 <= resp.status_code < 300
                body = resp.json() if ok else resp.text[:240]
                email = body.get("user", {}).get("emailAddress", "") if isinstance(body, dict) else ""
                return {
                    "ok": ok,
                    "status_code": resp.status_code,
                    "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                    "message": f"Google Drive connected ({email or 'OK'})" if ok else f"Google Drive error HTTP {resp.status_code}: {body}",
                    "data": body,
                    "error": None if ok else str(body),
                }

            if prov == "onedrive":
                token = await _resolve_onedrive_access_token(conn, meta)
                async with httpx.AsyncClient(timeout=20.0) as client:
                    resp = await client.get(
                        "https://graph.microsoft.com/v1.0/me/drive",
                        headers={"Authorization": f"Bearer {token}"},
                    )
                ok = 200 <= resp.status_code < 300
                body = resp.json() if ok else resp.text[:240]
                owner = body.get("owner", {}).get("user", {}).get("displayName", "") if isinstance(body, dict) else ""
                return {
                    "ok": ok,
                    "status_code": resp.status_code,
                    "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                    "message": f"OneDrive connected ({owner or 'OK'})" if ok else f"OneDrive error HTTP {resp.status_code}: {body}",
                    "data": body,
                    "error": None if ok else str(body),
                }

            if prov == "nextcloud":
                username = str(meta.get("username") or "").strip()
                password = (conn.api_token or "").strip()
                if not username or not password:
                    raise RuntimeError("Nextcloud requires Server URL, Username, and App Password.")
                base = conn.base_url.rstrip("/")
                dav_url = f"{base}/remote.php/dav/files/{urllib.parse.quote(username)}/"
                async with httpx.AsyncClient(timeout=20.0) as client:
                    resp = await client.request(
                        "PROPFIND",
                        dav_url,
                        headers={"Depth": "0"},
                        auth=(username, password),
                    )
                ok = resp.status_code in (200, 207)
                return {
                    "ok": ok,
                    "status_code": resp.status_code,
                    "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                    "message": f"Nextcloud WebDAV connected ({username})" if ok else f"Nextcloud error HTTP {resp.status_code}: {resp.text[:220]}",
                    "data": {"dav_url": dav_url},
                    "error": None if ok else resp.text[:260],
                }

            return {"ok": False, "status_code": 400, "latency_ms": 0.0, "error": f"Unsupported storage provider '{prov}'"}
        except Exception as exc:
            return {
                "ok": False,
                "status_code": 0,
                "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                "message": str(exc),
                "error": str(exc),
            }

    @classmethod
    async def list_files(cls, conn: CloudConnection, remote_subpath: str = "") -> Dict[str, Any]:
        prov = (conn.provider or "").strip().lower()
        meta = _parse_meta(conn)
        try:
            if prov == "ftp_storage":
                params = _parse_ftp_params(conn, meta)
                res = await asyncio.to_thread(_ftp_sync_op, params, "list", None, remote_subpath)
                return {"success": True, "files": res.get("files", [])}

            if prov == "s3_r2":
                bucket = str(meta.get("bucket") or "").strip()
                access_key = str(meta.get("access_key_id") or "").strip()
                secret_key = (conn.api_token or "").strip()
                prefix = _join_remote(str(meta.get("remote_path") or "crosspanel-backups"), remote_subpath)
                q: Dict[str, str] = {"list-type": "2", "max-keys": "100"}
                if prefix:
                    q["prefix"] = prefix.rstrip("/") + "/"
                url, headers = _build_s3_request(
                    "GET", conn.base_url, bucket, "", access_key, secret_key, region=conn.region or "auto", query_params=q
                )
                async with httpx.AsyncClient(timeout=25.0) as client:
                    resp = await client.get(url, headers=headers)
                if resp.status_code >= 400:
                    raise RuntimeError(f"S3/R2 list failed (HTTP {resp.status_code}): {resp.text[:220]}")
                files: List[Dict[str, Any]] = []
                root = ET.fromstring(resp.text)
                for node in root.iter():
                    if node.tag.endswith("Contents"):
                        key = ""
                        sz = 0
                        mod = ""
                        for child in node:
                            if child.tag.endswith("Key"):
                                key = child.text or ""
                            elif child.tag.endswith("Size"):
                                sz = int(child.text or 0)
                            elif child.tag.endswith("LastModified"):
                                mod = child.text or ""
                        if key and not key.endswith("/"):
                            files.append({
                                "id": key,
                                "name": os.path.basename(key),
                                "path": key,
                                "size": sz,
                                "size_label": _format_size(sz),
                                "modified": mod,
                            })
                return {"success": True, "files": files}

            if prov == "google_drive":
                token = await _resolve_google_access_token(conn, meta)
                folder_id = str(meta.get("folder_id") or "").strip()
                q_str = f"'{folder_id}' in parents and trashed=false" if folder_id else "trashed=false"
                async with httpx.AsyncClient(timeout=25.0) as client:
                    resp = await client.get(
                        "https://www.googleapis.com/drive/v3/files",
                        params={"q": q_str, "pageSize": 50, "orderBy": "modifiedTime desc", "fields": "files(id,name,size,modifiedTime,mimeType)"},
                        headers={"Authorization": f"Bearer {token}"},
                    )
                if resp.status_code >= 400:
                    raise RuntimeError(f"Google Drive list failed (HTTP {resp.status_code}): {resp.text[:220]}")
                raw_files = resp.json().get("files") or []
                files = [
                    {
                        "id": f.get("id", ""),
                        "name": f.get("name", ""),
                        "path": f.get("id", ""),
                        "size": int(f.get("size") or 0),
                        "size_label": _format_size(int(f.get("size") or 0)),
                        "modified": f.get("modifiedTime") or "",
                    }
                    for f in raw_files
                    if f.get("mimeType") != "application/vnd.google-apps.folder"
                ]
                return {"success": True, "files": files}

            if prov == "onedrive":
                token = await _resolve_onedrive_access_token(conn, meta)
                folder = _join_remote(str(meta.get("remote_path") or "CrossPanelBackups"), remote_subpath)
                url = (
                    f"https://graph.microsoft.com/v1.0/me/drive/root:/{urllib.parse.quote(folder)}:/children"
                    if folder
                    else "https://graph.microsoft.com/v1.0/me/drive/root/children"
                )
                async with httpx.AsyncClient(timeout=25.0) as client:
                    resp = await client.get(url, headers={"Authorization": f"Bearer {token}"})
                if resp.status_code == 404:
                    return {"success": True, "files": []}
                if resp.status_code >= 400:
                    raise RuntimeError(f"OneDrive list failed (HTTP {resp.status_code}): {resp.text[:220]}")
                items = resp.json().get("value") or []
                files = [
                    {
                        "id": it.get("id", ""),
                        "name": it.get("name", ""),
                        "path": f"{folder}/{it.get('name', '')}".strip("/"),
                        "size": int(it.get("size") or 0),
                        "size_label": _format_size(int(it.get("size") or 0)),
                        "modified": it.get("lastModifiedDateTime") or "",
                    }
                    for it in items
                    if "file" in it
                ]
                return {"success": True, "files": files}

            if prov == "nextcloud":
                username = str(meta.get("username") or "").strip()
                password = (conn.api_token or "").strip()
                folder = _join_remote(str(meta.get("remote_path") or "CrossPanelBackups"), remote_subpath)
                base = conn.base_url.rstrip("/")
                dav_url = f"{base}/remote.php/dav/files/{urllib.parse.quote(username)}/{urllib.parse.quote(folder)}/" if folder else f"{base}/remote.php/dav/files/{urllib.parse.quote(username)}/"
                async with httpx.AsyncClient(timeout=25.0) as client:
                    resp = await client.request("PROPFIND", dav_url, headers={"Depth": "1"}, auth=(username, password))
                if resp.status_code == 404:
                    return {"success": True, "files": []}
                if resp.status_code not in (200, 207):
                    raise RuntimeError(f"Nextcloud list failed (HTTP {resp.status_code}): {resp.text[:220]}")
                files = []
                root = ET.fromstring(resp.text)
                for resp_node in root.iter():
                    if not resp_node.tag.endswith("response"):
                        continue
                    href = ""
                    sz = 0
                    mod = ""
                    is_col = False
                    for child in resp_node.iter():
                        if child.tag.endswith("href") and not href:
                            href = urllib.parse.unquote(child.text or "")
                        elif child.tag.endswith("getcontentlength"):
                            sz = int(child.text or 0)
                        elif child.tag.endswith("getlastmodified"):
                            mod = child.text or ""
                        elif child.tag.endswith("collection"):
                            is_col = True
                    if is_col or not href or href.rstrip("/").endswith(folder.rstrip("/")):
                        continue
                    fname = os.path.basename(href.rstrip("/"))
                    if fname:
                        files.append({
                            "id": f"{folder}/{fname}".strip("/"),
                            "name": fname,
                            "path": f"{folder}/{fname}".strip("/"),
                            "size": sz,
                            "size_label": _format_size(sz),
                            "modified": mod,
                        })
                return {"success": True, "files": files}

            return {"success": False, "files": [], "message": f"Unsupported storage provider '{prov}'"}
        except Exception as exc:
            return {"success": False, "files": [], "message": str(exc)}

    @classmethod
    async def upload_file(
        cls,
        conn: CloudConnection,
        local_path: Path,
        remote_subpath: str = "",
        remote_filename: Optional[str] = None,
    ) -> Dict[str, Any]:
        t0 = time.perf_counter()
        if not local_path.is_file():
            return {"success": False, "message": f"Local backup file not found: {local_path}"}

        prov = (conn.provider or "").strip().lower()
        meta = _parse_meta(conn)
        fname = os.path.basename(remote_filename or local_path.name)
        size_bytes = local_path.stat().st_size

        try:
            if prov == "ftp_storage":
                params = _parse_ftp_params(conn, meta)
                res = await asyncio.to_thread(_ftp_sync_op, params, "upload", local_path, remote_subpath, fname)
                return {
                    "success": bool(res.get("ok")),
                    "provider": prov,
                    "connection_name": conn.name,
                    "remote_path": res.get("remote_path", fname),
                    "size_bytes": size_bytes,
                    "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                    "message": res.get("message", "Uploaded via FTP"),
                }

            if prov == "s3_r2":
                bucket = str(meta.get("bucket") or "").strip()
                access_key = str(meta.get("access_key_id") or "").strip()
                secret_key = (conn.api_token or "").strip()
                key = _join_remote(str(meta.get("remote_path") or "crosspanel-backups"), remote_subpath, fname)
                payload = await asyncio.to_thread(local_path.read_bytes)
                url, headers = _build_s3_request(
                    "PUT",
                    conn.base_url,
                    bucket,
                    key,
                    access_key,
                    secret_key,
                    region=conn.region or "auto",
                    payload=payload,
                    content_type="application/octet-stream",
                )
                async with httpx.AsyncClient(timeout=180.0) as client:
                    resp = await client.put(url, headers=headers, content=payload)
                if resp.status_code >= 400:
                    raise RuntimeError(f"S3/R2 upload failed (HTTP {resp.status_code}): {resp.text[:240]}")
                return {
                    "success": True,
                    "provider": prov,
                    "connection_name": conn.name,
                    "remote_path": f"s3://{bucket}/{key}",
                    "size_bytes": size_bytes,
                    "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                    "message": f"Uploaded to s3://{bucket}/{key} ({_format_size(size_bytes)})",
                }

            if prov == "google_drive":
                token = await _resolve_google_access_token(conn, meta)
                folder_id = str(meta.get("folder_id") or "").strip()
                file_meta: Dict[str, Any] = {"name": fname}
                if folder_id:
                    file_meta["parents"] = [folder_id]
                raw_bytes = await asyncio.to_thread(local_path.read_bytes)
                boundary = f"crosspanel_{int(time.time() * 1000)}"
                body = (
                    f"--{boundary}\r\n"
                    "Content-Type: application/json; charset=UTF-8\r\n\r\n"
                    f"{json.dumps(file_meta)}\r\n"
                    f"--{boundary}\r\n"
                    "Content-Type: application/octet-stream\r\n\r\n"
                ).encode("utf-8") + raw_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")
                async with httpx.AsyncClient(timeout=180.0) as client:
                    resp = await client.post(
                        "https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart&fields=id,name,size",
                        headers={
                            "Authorization": f"Bearer {token}",
                            "Content-Type": f"multipart/related; boundary={boundary}",
                        },
                        content=body,
                    )
                if resp.status_code >= 400:
                    raise RuntimeError(f"Google Drive upload failed (HTTP {resp.status_code}): {resp.text[:240]}")
                j = resp.json()
                return {
                    "success": True,
                    "provider": prov,
                    "connection_name": conn.name,
                    "remote_path": f"gdrive://{j.get('id', fname)}/{fname}",
                    "size_bytes": size_bytes,
                    "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                    "message": f"Uploaded '{fname}' to Google Drive (id={j.get('id')}, {_format_size(size_bytes)})",
                }

            if prov == "onedrive":
                token = await _resolve_onedrive_access_token(conn, meta)
                rel = _join_remote(str(meta.get("remote_path") or "CrossPanelBackups"), remote_subpath, fname)
                raw_bytes = await asyncio.to_thread(local_path.read_bytes)
                async with httpx.AsyncClient(timeout=180.0) as client:
                    if size_bytes <= 4 * 1024 * 1024:
                        resp = await client.put(
                            f"https://graph.microsoft.com/v1.0/me/drive/root:/{urllib.parse.quote(rel)}:/content",
                            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/octet-stream"},
                            content=raw_bytes,
                        )
                        if resp.status_code >= 400:
                            raise RuntimeError(f"OneDrive upload failed (HTTP {resp.status_code}): {resp.text[:240]}")
                    else:
                        sess = await client.post(
                            f"https://graph.microsoft.com/v1.0/me/drive/root:/{urllib.parse.quote(rel)}:/createUploadSession",
                            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                            json={"item": {"@microsoft.graph.conflictBehavior": "replace", "name": fname}},
                        )
                        if sess.status_code >= 400:
                            raise RuntimeError(f"OneDrive upload session failed (HTTP {sess.status_code}): {sess.text[:220]}")
                        upload_url = sess.json().get("uploadUrl")
                        chunk_size = 5 * 1024 * 1024
                        for offset in range(0, size_bytes, chunk_size):
                            chunk = raw_bytes[offset : offset + chunk_size]
                            end_byte = offset + len(chunk) - 1
                            cr = await client.put(
                                upload_url,
                                headers={
                                    "Content-Length": str(len(chunk)),
                                    "Content-Range": f"bytes {offset}-{end_byte}/{size_bytes}",
                                },
                                content=chunk,
                            )
                            if cr.status_code >= 400:
                                raise RuntimeError(f"OneDrive chunk upload failed (HTTP {cr.status_code}): {cr.text[:200]}")
                return {
                    "success": True,
                    "provider": prov,
                    "connection_name": conn.name,
                    "remote_path": f"onedrive://{rel}",
                    "size_bytes": size_bytes,
                    "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                    "message": f"Uploaded to OneDrive /{rel} ({_format_size(size_bytes)})",
                }

            if prov == "nextcloud":
                username = str(meta.get("username") or "").strip()
                password = (conn.api_token or "").strip()
                folder = _join_remote(str(meta.get("remote_path") or "CrossPanelBackups"), remote_subpath)
                base = conn.base_url.rstrip("/")
                raw_bytes = await asyncio.to_thread(local_path.read_bytes)
                async with httpx.AsyncClient(timeout=180.0) as client:
                    # Ensure parent folders via MKCOL
                    cur_parts: List[str] = []
                    for seg in [p for p in folder.split("/") if p]:
                        cur_parts.append(seg)
                        mk_url = f"{base}/remote.php/dav/files/{urllib.parse.quote(username)}/{urllib.parse.quote('/'.join(cur_parts))}"
                        await client.request("MKCOL", mk_url, auth=(username, password))
                    rel = f"{folder}/{fname}".strip("/")
                    put_url = f"{base}/remote.php/dav/files/{urllib.parse.quote(username)}/{urllib.parse.quote(rel)}"
                    resp = await client.put(put_url, content=raw_bytes, auth=(username, password))
                if resp.status_code not in (200, 201, 204):
                    raise RuntimeError(f"Nextcloud WebDAV upload failed (HTTP {resp.status_code}): {resp.text[:240]}")
                return {
                    "success": True,
                    "provider": prov,
                    "connection_name": conn.name,
                    "remote_path": f"nextcloud://{rel}",
                    "size_bytes": size_bytes,
                    "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                    "message": f"Uploaded to Nextcloud /{rel} ({_format_size(size_bytes)})",
                }

            return {"success": False, "message": f"Provider '{prov}' does not support backup uploads."}
        except Exception as exc:
            return {
                "success": False,
                "provider": prov,
                "connection_name": conn.name,
                "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                "message": str(exc),
            }

    @classmethod
    async def download_file(cls, conn: CloudConnection, remote_id_or_path: str, local_dest: Path) -> Dict[str, Any]:
        prov = (conn.provider or "").strip().lower()
        meta = _parse_meta(conn)
        local_dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            if prov == "ftp_storage":
                params = _parse_ftp_params(conn, meta)
                res = await asyncio.to_thread(_ftp_sync_op, params, "download", local_dest, "", remote_id_or_path)
                return {"success": bool(res.get("ok")), "local_path": str(local_dest), "message": res.get("message", "Downloaded")}

            if prov == "s3_r2":
                bucket = str(meta.get("bucket") or "").strip()
                access_key = str(meta.get("access_key_id") or "").strip()
                secret_key = (conn.api_token or "").strip()
                url, headers = _build_s3_request("GET", conn.base_url, bucket, remote_id_or_path, access_key, secret_key, region=conn.region or "auto")
                async with httpx.AsyncClient(timeout=180.0) as client:
                    resp = await client.get(url, headers=headers)
                if resp.status_code >= 400:
                    raise RuntimeError(f"S3/R2 download failed (HTTP {resp.status_code})")
                await asyncio.to_thread(local_dest.write_bytes, resp.content)
                return {"success": True, "local_path": str(local_dest), "message": f"Pulled {remote_id_or_path} from S3/R2"}

            if prov == "google_drive":
                token = await _resolve_google_access_token(conn, meta)
                async with httpx.AsyncClient(timeout=180.0) as client:
                    resp = await client.get(
                        f"https://www.googleapis.com/drive/v3/files/{urllib.parse.quote(remote_id_or_path)}",
                        params={"alt": "media"},
                        headers={"Authorization": f"Bearer {token}"},
                    )
                if resp.status_code >= 400:
                    raise RuntimeError(f"Google Drive download failed (HTTP {resp.status_code})")
                await asyncio.to_thread(local_dest.write_bytes, resp.content)
                return {"success": True, "local_path": str(local_dest), "message": "Pulled backup from Google Drive"}

            if prov == "onedrive":
                token = await _resolve_onedrive_access_token(conn, meta)
                async with httpx.AsyncClient(timeout=180.0, follow_redirects=True) as client:
                    resp = await client.get(
                        f"https://graph.microsoft.com/v1.0/me/drive/items/{urllib.parse.quote(remote_id_or_path)}/content",
                        headers={"Authorization": f"Bearer {token}"},
                    )
                if resp.status_code >= 400:
                    raise RuntimeError(f"OneDrive download failed (HTTP {resp.status_code})")
                await asyncio.to_thread(local_dest.write_bytes, resp.content)
                return {"success": True, "local_path": str(local_dest), "message": "Pulled backup from OneDrive"}

            if prov == "nextcloud":
                username = str(meta.get("username") or "").strip()
                password = (conn.api_token or "").strip()
                base = conn.base_url.rstrip("/")
                url = f"{base}/remote.php/dav/files/{urllib.parse.quote(username)}/{urllib.parse.quote(remote_id_or_path.lstrip('/'))}"
                async with httpx.AsyncClient(timeout=180.0) as client:
                    resp = await client.get(url, auth=(username, password))
                if resp.status_code >= 400:
                    raise RuntimeError(f"Nextcloud download failed (HTTP {resp.status_code})")
                await asyncio.to_thread(local_dest.write_bytes, resp.content)
                return {"success": True, "local_path": str(local_dest), "message": f"Pulled {remote_id_or_path} from Nextcloud"}

            return {"success": False, "message": f"Unsupported storage provider '{prov}'"}
        except Exception as exc:
            return {"success": False, "message": str(exc)}
