import asyncio
import json
import os
import shlex
from datetime import datetime
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.core.config import settings
from app.models.settings import DeployedApp, Website

_SYNC_VERSION = 1
_LAST_EVENT: Dict[str, Any] = {"version": 1, "entity": "init", "action": "ready"}
_SUBSCRIBERS: Set[asyncio.Queue] = set()


def get_sync_state() -> Dict[str, Any]:
    return {"version": _SYNC_VERSION, "last_event": dict(_LAST_EVENT)}


def subscribe_sync_events() -> asyncio.Queue:
    q: asyncio.Queue = asyncio.Queue(maxsize=64)
    _SUBSCRIBERS.add(q)
    return q


def unsubscribe_sync_events(q: asyncio.Queue) -> None:
    _SUBSCRIBERS.discard(q)


def emit_sync_event(
    entity: str,
    action: str,
    project_name: str = "",
    domain: str = "",
    detail: str = "",
) -> Dict[str, Any]:
    global _SYNC_VERSION, _LAST_EVENT
    _SYNC_VERSION += 1
    evt = {
        "version": _SYNC_VERSION,
        "entity": entity,
        "action": action,
        "project": project_name,
        "domain": domain,
        "detail": detail,
        "timestamp": datetime.utcnow().isoformat() + "Z",
    }
    _LAST_EVENT = evt
    stale: List[asyncio.Queue] = []
    for q in list(_SUBSCRIBERS):
        try:
            q.put_nowait(evt)
        except asyncio.QueueFull:
            stale.append(q)
    for q in stale:
        _SUBSCRIBERS.discard(q)
    return evt


def parse_env_text(text: str) -> Dict[str, str]:
    """Parse standard .env text into an ordered dictionary cleanly."""
    parsed: Dict[str, str] = {}
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        clean_key = key.strip()
        if not clean_key:
            continue
        clean_val = val.strip()
        if len(clean_val) >= 2 and clean_val[0] == clean_val[-1] and clean_val[0] in ('"', "'"):
            inner = clean_val[1:-1]
            if clean_val[0] == '"':
                inner = inner.replace('\\"', '"').replace("\\n", "\n")
            clean_val = inner
        else:
            # Strip trailing inline comment separated by whitespace
            if " #" in clean_val:
                clean_val = clean_val.split(" #", 1)[0].rstrip()
        parsed[clean_key] = clean_val
    return parsed


def format_env_text(env_map: Dict[str, str]) -> str:
    """Format environment dictionary into valid .env file contents."""
    lines: List[str] = []
    for k, v in env_map.items():
        clean_k = str(k).strip()
        if not clean_k:
            continue
        val_str = str(v if v is not None else "")
        if "\n" in val_str or " " in val_str or "#" in val_str or '"' in val_str:
            escaped = val_str.replace('"', '\\"').replace("\n", "\\n")
            lines.append(f'{clean_k}="{escaped}"')
        else:
            lines.append(f"{clean_k}={val_str}")
    return "\n".join(lines) + ("\n" if lines else "")


def write_project_env_files(app_dir: str, work_dir: Optional[str], content: str) -> List[str]:
    written: List[str] = []
    targets = {os.path.realpath(app_dir)} if app_dir else set()
    if work_dir:
        targets.add(os.path.realpath(work_dir))
    for directory in targets:
        if directory and os.path.isdir(directory):
            env_path = os.path.join(directory, ".env")
            try:
                with open(env_path, "w", encoding="utf-8") as f:
                    f.write(content)
                written.append(env_path)
            except Exception:
                pass
    return written


def extract_app_env_dict(row: DeployedApp) -> Tuple[Dict[str, str], Dict[str, Any]]:
    """Return (production_env_dict, parsed_settings_json) for a DeployedApp."""
    out: Dict[str, str] = {}
    try:
        raw = json.loads(row.env_vars or "{}")
        if isinstance(raw, dict):
            for k, v in raw.items():
                if str(k).strip():
                    out[str(k).strip()] = str(v)
    except Exception:
        pass

    try:
        extra = json.loads(row.settings_json or "{}")
        if not isinstance(extra, dict):
            extra = {}
    except Exception:
        extra = {}

    variables = extra.get("variables")
    if isinstance(variables, list):
        # Production entries stored in structured variables override env_vars JSON
        prod_from_list: Dict[str, str] = {}
        has_prod = False
        for var in variables:
            if isinstance(var, dict) and str(var.get("name") or "").strip():
                if (var.get("environment") or "Production") == "Production":
                    has_prod = True
                    prod_from_list[str(var["name"]).strip()] = str(var.get("value") or "")
        if has_prod or variables:
            out = prod_from_list
    return out, extra


async def sync_website_to_deployed_app(
    db: AsyncSession,
    site: Website,
    env_text: str,
    env_enabled: bool,
) -> Optional[DeployedApp]:
    """Propagate Website domain, port, active, and .env changes back into the linked DeployedApp."""
    app_row: Optional[DeployedApp] = None
    if site.source_app:
        app_row = (await db.execute(select(DeployedApp).where(DeployedApp.name == site.source_app))).scalar_one_or_none()
    if not app_row and site.root:
        real_root = os.path.realpath(site.root)
        proj_base = os.path.realpath(settings.PROJECTS_DIR)
        if real_root.startswith(proj_base + os.sep):
            rel = os.path.relpath(real_root, proj_base).split(os.sep)[0]
            app_row = (await db.execute(select(DeployedApp).where(DeployedApp.name == rel))).scalar_one_or_none()
            if app_row and not site.source_app:
                site.source_app = app_row.name

    if not app_row:
        return None

    if site.domain:
        app_row.domain = site.domain.strip().lower()
    if site.port and str(site.port).isdigit() and int(site.port) > 0 and site.project_type == "Proxy Project":
        app_row.port = int(site.port)
    app_row.status = "running" if site.active else "stopped"
    app_row.updated_at = datetime.utcnow()

    try:
        extra = json.loads(app_row.settings_json or "{}")
        if not isinstance(extra, dict):
            extra = {}
    except Exception:
        extra = {}
    extra["https"] = bool(site.ssl)
    extra["redirectHttps"] = bool(site.redirect)

    parsed_map = parse_env_text(env_text) if env_enabled else {}
    existing_vars = extra.get("variables")
    preview_vars = (
        [v for v in existing_vars if isinstance(v, dict) and v.get("environment") == "Preview"]
        if isinstance(existing_vars, list)
        else []
    )
    prod_vars = [
        {"id": f"sync-{idx}-{k}", "name": k, "value": v, "environment": "Production"}
        for idx, (k, v) in enumerate(parsed_map.items())
    ]
    extra["variables"] = [*prod_vars, *preview_vars]
    app_row.settings_json = json.dumps(extra)
    app_row.env_vars = json.dumps(parsed_map)

    app_dir = os.path.join(settings.PROJECTS_DIR, app_row.name)
    os.makedirs(app_dir, exist_ok=True)
    sub = (app_row.root_directory or "./").strip().lstrip("/\\")
    work_dir = os.path.realpath(os.path.join(app_dir, sub)) if sub else os.path.realpath(app_dir)
    if not work_dir.startswith(os.path.realpath(app_dir)):
        work_dir = app_dir
    os.makedirs(work_dir, exist_ok=True)

    formatted = format_env_text(parsed_map) if env_enabled else ""
    write_project_env_files(app_dir, work_dir, formatted)
    return app_row
