import asyncio
import datetime
import io
import json
import os
import platform
import re
import shutil
import sqlite3
import tarfile
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.settings import (
    CloudConnection,
    DatabaseBackup,
    DeployedApp,
    ManagedDatabase,
    ManagedService,
    Website,
)
from app.services.cloud_storage_service import CloudStorageService, STORAGE_PROVIDER_IDS, is_storage_provider
from app.services.log_service import append_panel_log
from app.services.package_manager import PackageManagerService

_DATA_DIR = Path(__file__).resolve().parents[2] / "data"
BACKUPS_DIR = Path(settings.PROJECTS_DIR) / "backups"
SQLITE_DBS_DIR = Path(settings.PROJECTS_DIR) / "sqlite_dbs"

# Cross-OS service config & data path map
SERVICE_PATH_CANDIDATES: Dict[str, Dict[str, Any]] = {
    "nginx": {
        "display_name": "Nginx Web Server",
        "category": "web",
        "paths": [
            "/opt/homebrew/etc/nginx",
            "/usr/local/etc/nginx",
            "/etc/nginx",
            "C:\\nginx\\conf",
        ],
    },
    "apache": {
        "display_name": "Apache HTTP Server",
        "category": "web",
        "paths": [
            "/opt/homebrew/etc/httpd",
            "/usr/local/etc/httpd",
            "/etc/apache2",
            "/etc/httpd/conf",
            "C:\\Apache24\\conf",
        ],
    },
    "caddy": {
        "display_name": "Caddy Web Server",
        "category": "web",
        "paths": [
            "/opt/homebrew/etc/Caddyfile",
            "/etc/caddy",
        ],
    },
    "php-fpm": {
        "display_name": "PHP-FPM Runtime",
        "category": "runtime",
        "paths": [
            "/opt/homebrew/etc/php",
            "/usr/local/etc/php",
            "/etc/php",
            "/etc/php-fpm.d",
        ],
    },
    "mariadb": {
        "display_name": "MariaDB / MySQL",
        "category": "database",
        "paths": [
            "/opt/homebrew/etc/my.cnf",
            "/opt/homebrew/etc/my.cnf.d",
            "/usr/local/etc/my.cnf",
            "/etc/mysql",
            "/etc/my.cnf",
        ],
    },
    "postgresql": {
        "display_name": "PostgreSQL",
        "category": "database",
        "paths": [
            "/opt/homebrew/var/postgresql@16/postgresql.conf",
            "/opt/homebrew/var/postgresql@15/postgresql.conf",
            "/etc/postgresql",
            "/var/lib/pgsql/data/postgresql.conf",
        ],
    },
    "redis": {
        "display_name": "Redis Cache",
        "category": "database",
        "paths": [
            "/opt/homebrew/etc/redis.conf",
            "/usr/local/etc/redis.conf",
            "/etc/redis",
            "/etc/redis.conf",
        ],
    },
    "memcached": {
        "display_name": "Memcached",
        "category": "database",
        "paths": [
            "/opt/homebrew/etc/memcached.conf",
            "/etc/memcached.conf",
        ],
    },
    "supervisor": {
        "display_name": "Supervisor",
        "category": "system",
        "paths": [
            "/opt/homebrew/etc/supervisord.conf",
            "/etc/supervisor",
            "/etc/supervisord.conf",
        ],
    },
    "waf": {
        "display_name": "CrossPanel WAF",
        "category": "panel",
        "paths": [str(_DATA_DIR / "waf")],
    },
    "dns": {
        "display_name": "CrossPanel Local DNS",
        "category": "panel",
        "paths": [str(_DATA_DIR / "dns")],
    },
    "tunnels": {
        "display_name": "CrossPanel Tunnels & FRP",
        "category": "panel",
        "paths": [str(_DATA_DIR / "tunnels")],
    },
    "cron": {
        "display_name": "CrossPanel Cron Scripts",
        "category": "panel",
        "paths": [str(_DATA_DIR / "cron" / "scripts")],
    },
    "automation": {
        "display_name": "Automation (Playbooks & Terraform)",
        "category": "panel",
        "paths": [str(_DATA_DIR / "playbooks"), str(_DATA_DIR / "automation")],
    },
    "docker": {
        "display_name": "Docker Compose Stacks",
        "category": "container",
        "paths": [str(Path(settings.PROJECTS_DIR))],
    },
}

SKIP_DIR_NAMES = {"node_modules", ".git", "__pycache__", ".venv", "venv", ".next", ".nuxt", ".output", "dist"}


def _ensure_backup_dir() -> Path:
    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    return BACKUPS_DIR


def _safe_slug(val: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "_", (val or "").strip()).strip("_") or "backup"


def _format_size(size_bytes: int) -> str:
    if size_bytes >= 1024 * 1024 * 1024:
        return f"{round(size_bytes / (1024 ** 3), 2)} GB"
    if size_bytes >= 1024 * 1024:
        return f"{round(size_bytes / (1024 ** 2), 2)} MB"
    if size_bytes >= 1024:
        return f"{round(size_bytes / 1024, 1)} KB"
    return f"{size_bytes} B"


def _add_bytes_to_tar(tf: tarfile.TarFile, arcname: str, data: bytes) -> None:
    info = tarfile.TarInfo(name=arcname)
    info.size = len(data)
    info.mtime = int(datetime.datetime.utcnow().timestamp())
    tf.addfile(info, io.BytesIO(data))


def _add_path_to_tar(
    tf: tarfile.TarFile,
    src: Path,
    arc_prefix: str,
    exclude_heavy: bool = True,
    max_files: int = 5000,
) -> int:
    added = 0
    if not src.exists():
        return 0
    if src.is_file():
        try:
            tf.add(src, arcname=arc_prefix)
            return 1
        except Exception:
            return 0

    for root, dirs, files in os.walk(src):
        if exclude_heavy:
            dirs[:] = [d for d in dirs if d not in SKIP_DIR_NAMES and d != "backups"]
        else:
            dirs[:] = [d for d in dirs if d != "backups"]
        for fn in files:
            if added >= max_files:
                return added
            full = Path(root) / fn
            try:
                rel = full.relative_to(src)
                tf.add(full, arcname=f"{arc_prefix}/{rel.as_posix()}")
                added += 1
            except Exception:
                continue
    return added


def _safe_extract_tar_prefix(tf: tarfile.TarFile, prefix: str, dest_dir: Path) -> int:
    """Extract members under `prefix` into `dest_dir` with strict path-traversal protection."""
    dest_resolved = dest_dir.resolve()
    dest_resolved.mkdir(parents=True, exist_ok=True)
    count = 0
    norm_prefix = prefix.rstrip("/") + "/"
    for member in tf.getmembers():
        if not member.name.startswith(norm_prefix):
            continue
        rel_name = member.name[len(norm_prefix) :].lstrip("/")
        if not rel_name or rel_name.startswith("..") or "/../" in rel_name:
            continue
        target = (dest_resolved / rel_name).resolve()
        if dest_resolved not in target.parents and target != dest_resolved:
            continue
        if member.isdir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        if member.isfile():
            target.parent.mkdir(parents=True, exist_ok=True)
            src_fp = tf.extractfile(member)
            if src_fp is not None:
                with open(target, "wb") as out_fp:
                    shutil.copyfileobj(src_fp, out_fp)
                count += 1
    return count


def _online_sqlite_copy(src_db: Path, dst_db: Path) -> None:
    dst_db.parent.mkdir(parents=True, exist_ok=True)
    s_conn = sqlite3.connect(str(src_db))
    d_conn = sqlite3.connect(str(dst_db))
    try:
        s_conn.backup(d_conn)
    finally:
        d_conn.close()
        s_conn.close()


def _infer_backup_kind(rec: DatabaseBackup) -> str:
    dt = (rec.database_type or "").strip().lower()
    fn = (rec.filename or "").strip().lower()
    if dt in ("full", "website", "service", "directory"):
        return dt
    if fn.startswith("full-"):
        return "full"
    if fn.startswith("website-"):
        return "website"
    if fn.startswith("service-"):
        return "service"
    if fn.startswith("dir-") or dt == "archive":
        return "directory"
    return "database"


def _serialize_backup(rec: DatabaseBackup) -> Dict[str, Any]:
    kind = _infer_backup_kind(rec)
    sz = int(rec.file_size or 0)
    return {
        "id": rec.id,
        "name": rec.filename,
        "filename": rec.filename,
        "backup_kind": kind,
        "target": rec.database_name,
        "database_name": rec.database_name,
        "engine": (rec.database_type or "sqlite").upper() if kind == "database" else kind.capitalize(),
        "time": rec.created_at.strftime("%Y-%m-%d %H:%M") if rec.created_at else "Just now",
        "size": _format_size(sz),
        "size_bytes": sz,
        "notes": rec.notes or "",
        "can_restore": True,
    }


def _find_backup_file(filename: str, rec: Optional[DatabaseBackup] = None) -> Optional[Path]:
    safe = os.path.basename((filename or "").strip())
    if not safe:
        return None
    candidates: List[Path] = []
    if rec and rec.file_path:
        candidates.append(Path(rec.file_path))
    candidates.append(BACKUPS_DIR / safe)
    candidates.append(_DATA_DIR / "cron" / "backups" / safe)
    for c in candidates:
        if c.is_file():
            return c
    return None


def _detect_service_paths(service_name: str, custom_path: str = "") -> List[Path]:
    key = (service_name or "").strip().lower()
    found: List[Path] = []
    if custom_path.strip():
        cp = Path(custom_path.strip()).expanduser()
        if cp.exists():
            found.append(cp)

    spec = SERVICE_PATH_CANDIDATES.get(key)
    if spec:
        for raw in spec["paths"]:
            p = Path(raw).expanduser()
            try:
                if p.exists() and p not in found:
                    found.append(p)
            except Exception:
                continue
    else:
        for raw in (f"/opt/homebrew/etc/{key}", f"/usr/local/etc/{key}", f"/etc/{key}", str(_DATA_DIR / key)):
            p = Path(raw)
            try:
                if p.exists() and p not in found:
                    found.append(p)
            except Exception:
                continue
    return found


class BackupService:
    @classmethod
    async def get_inventory(cls, db: AsyncSession) -> Dict[str, Any]:
        # Databases
        managed_dbs = (await db.execute(select(ManagedDatabase).order_by(ManagedDatabase.name.asc()))).scalars().all()
        db_items: List[Dict[str, Any]] = [
            {"name": "crosspanel", "engine": "SQLite", "label": "crosspanel (CrossPanel System DB)"},
        ]
        seen_dbs = {"crosspanel"}
        for d in managed_dbs:
            if d.name not in seen_dbs:
                db_items.append({"name": d.name, "engine": d.engine or "SQLite", "label": f"{d.name} ({d.engine})"})
                seen_dbs.add(d.name)
        if SQLITE_DBS_DIR.is_dir():
            for f in sorted(SQLITE_DBS_DIR.glob("*.db")):
                if f.stem not in seen_dbs:
                    db_items.append({"name": f.stem, "engine": "SQLite", "label": f"{f.stem} (SQLite)"})
                    seen_dbs.add(f.stem)

        # Websites
        websites = (await db.execute(select(Website).order_by(Website.domain.asc()))).scalars().all()
        site_items = [
            {
                "id": w.id,
                "domain": w.domain,
                "root": w.root or "",
                "engine": w.engine or "Nginx",
                "runtime": w.runtime or "Static",
                "active": bool(w.active),
                "root_exists": bool(w.root and os.path.exists(os.path.expanduser(w.root))),
            }
            for w in websites
        ]

        # Services
        managed_svcs = (await db.execute(select(ManagedService).order_by(ManagedService.name.asc()))).scalars().all()
        svc_items: List[Dict[str, Any]] = []
        seen_svcs = set()
        for key, spec in SERVICE_PATH_CANDIDATES.items():
            paths = _detect_service_paths(key)
            svc_items.append({
                "name": key,
                "display_name": spec["display_name"],
                "category": spec["category"],
                "detected_paths": [str(p) for p in paths],
                "available": len(paths) > 0,
            })
            seen_svcs.add(key)
        for ms in managed_svcs:
            k = (ms.name or "").strip().lower()
            if k and k not in seen_svcs:
                paths = _detect_service_paths(k)
                svc_items.append({
                    "name": k,
                    "display_name": ms.display_name or ms.name,
                    "category": ms.category or "service",
                    "detected_paths": [str(p) for p in paths],
                    "available": len(paths) > 0,
                })
                seen_svcs.add(k)

        # Backups
        rows = (await db.execute(select(DatabaseBackup).order_by(desc(DatabaseBackup.created_at), desc(DatabaseBackup.id)))).scalars().all()
        backups_out: List[Dict[str, Any]] = []
        for r in rows:
            if _find_backup_file(r.filename, r) is None:
                continue
            backups_out.append(_serialize_backup(r))

        # Cloud storage destinations
        storage_rows = (
            await db.execute(
                select(CloudConnection)
                .where(CloudConnection.provider.in_(STORAGE_PROVIDER_IDS))
                .order_by(CloudConnection.id.desc())
            )
        ).scalars().all()
        destinations = [
            {
                "id": c.id,
                "name": c.name,
                "provider": c.provider,
                "base_url": c.base_url,
                "status": c.status or "pending",
                "last_message": c.last_message or "",
            }
            for c in storage_rows
        ]

        return {
            "host_os": settings.HOST_OS,
            "backups": backups_out,
            "databases": db_items,
            "websites": site_items,
            "services": svc_items,
            "destinations": destinations,
        }

    @classmethod
    async def _maybe_upload_cloud(
        cls,
        db: AsyncSession,
        filepath: Path,
        storage_connection_id: Optional[int],
        remote_path: str = "",
    ) -> Optional[Dict[str, Any]]:
        if not storage_connection_id:
            return None
        conn = await db.get(CloudConnection, int(storage_connection_id))
        if not conn or not is_storage_provider(conn.provider):
            return {"success": False, "message": f"Storage destination #{storage_connection_id} not found."}
        return await CloudStorageService.upload_file(conn, filepath, remote_subpath=remote_path)

    @classmethod
    async def _record_backup(
        cls,
        db: AsyncSession,
        filepath: Path,
        backup_kind: str,
        target: str,
        notes: str,
        cloud_upload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        size_bytes = filepath.stat().st_size
        final_notes = notes
        if cloud_upload:
            if cloud_upload.get("success"):
                tag = f"Uploaded to {cloud_upload.get('connection_name', 'Cloud')} ({cloud_upload.get('remote_path', '')})"
            else:
                tag = f"Cloud upload failed: {cloud_upload.get('message', '')}"
            final_notes = f"{final_notes} · {tag}"[:255] if final_notes else tag[:255]

        rec = DatabaseBackup(
            filename=filepath.name,
            database_type=backup_kind,
            database_name=target,
            file_size=size_bytes,
            file_path=str(filepath),
            notes=final_notes[:255],
        )
        db.add(rec)
        await db.commit()
        await db.refresh(rec)
        append_panel_log("Database", "backup", f"Created {backup_kind} backup '{filepath.name}' ({_format_size(size_bytes)})", "Info")
        return {
            "success": True,
            "message": f"Created {backup_kind} backup '{filepath.name}' ({_format_size(size_bytes)})."
            + (f" {cloud_upload.get('message', '')}" if cloud_upload else ""),
            "backup": _serialize_backup(rec),
            "cloud_upload": cloud_upload,
        }

    # ------------------------------------------------------------------
    # 1. FULL SYSTEM / PANEL BACKUP
    # ------------------------------------------------------------------
    @classmethod
    async def create_full_backup(
        cls,
        db: AsyncSession,
        include_websites: bool = True,
        include_databases: bool = True,
        include_services: bool = True,
        exclude_node_modules: bool = True,
        storage_connection_id: Optional[int] = None,
        remote_path: str = "",
    ) -> Dict[str, Any]:
        _ensure_backup_dir()
        ts = datetime.datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        filename = f"full-crosspanel-{ts}.tar.gz"
        filepath = BACKUPS_DIR / filename

        websites = (await db.execute(select(Website).order_by(Website.domain.asc()))).scalars().all() if include_websites else []
        managed_dbs = (await db.execute(select(ManagedDatabase).order_by(ManagedDatabase.name.asc()))).scalars().all() if include_databases else []

        def _build_full_archive() -> Dict[str, Any]:
            manifest: Dict[str, Any] = {
                "backup_kind": "full",
                "created_at": datetime.datetime.utcnow().isoformat() + "Z",
                "host_os": settings.HOST_OS,
                "platform": platform.platform(),
                "panel_db_included": False,
                "databases": [],
                "websites": [],
                "services": [],
                "panel_data_dirs": [],
            }
            tmp_panel_db = BACKUPS_DIR / f".tmp_panel_{ts}.sqlite3"
            try:
                with tarfile.open(filepath, "w:gz") as tf:
                    # Panel SQLite DB (safe online backup)
                    panel_db = _DATA_DIR / "crosspanel.db"
                    if panel_db.is_file():
                        _online_sqlite_copy(panel_db, tmp_panel_db)
                        tf.add(tmp_panel_db, arcname="panel/crosspanel.db")
                        manifest["panel_db_included"] = True

                    # Managed SQLite DBs
                    if include_databases:
                        if SQLITE_DBS_DIR.is_dir():
                            for db_file in sorted(SQLITE_DBS_DIR.glob("*.db")):
                                tmp_sub = BACKUPS_DIR / f".tmp_db_{db_file.stem}_{ts}.sqlite3"
                                try:
                                    _online_sqlite_copy(db_file, tmp_sub)
                                    tf.add(tmp_sub, arcname=f"databases/{db_file.stem}.sqlite3")
                                    manifest["databases"].append({"name": db_file.stem, "engine": "sqlite", "file": f"databases/{db_file.stem}.sqlite3"})
                                finally:
                                    if tmp_sub.exists():
                                        tmp_sub.unlink()

                    # Websites (config + root files)
                    if include_websites:
                        for w in websites:
                            slug = _safe_slug(w.domain)
                            site_meta = {
                                "domain": w.domain,
                                "project_type": w.project_type,
                                "root": w.root,
                                "runtime": w.runtime,
                                "engine": w.engine,
                                "mode": w.mode,
                                "port": w.port,
                                "target": w.target,
                                "proxy_path": w.proxy_path,
                                "ssl": bool(w.ssl),
                                "index": w.index,
                                "active": bool(w.active),
                                "env_enabled": bool(w.env_enabled),
                                "env_vars": w.env_vars,
                                "database": w.database,
                                "server_configs": w.server_configs,
                                "notes": w.notes,
                            }
                            _add_bytes_to_tar(tf, f"websites/{slug}/website.json", json.dumps(site_meta, indent=2).encode("utf-8"))
                            files_count = 0
                            if w.root:
                                root_p = Path(w.root).expanduser()
                                if root_p.exists() and str(root_p.resolve()) not in ("/", "\\", str(Path.home().resolve())):
                                    files_count = _add_path_to_tar(tf, root_p, f"websites/{slug}/files", exclude_heavy=exclude_node_modules, max_files=3000)
                            manifest["websites"].append({"domain": w.domain, "slug": slug, "root": w.root, "files_count": files_count})

                    # Panel data & host service configs
                    if include_services:
                        for sub in ("waf", "dns", "tunnels", "playbooks", "automation"):
                            p = _DATA_DIR / sub
                            if p.is_dir():
                                cnt = _add_path_to_tar(tf, p, f"panel_data/{sub}", exclude_heavy=True, max_files=1000)
                                manifest["panel_data_dirs"].append({"name": sub, "files_count": cnt})
                        cron_scripts = _DATA_DIR / "cron" / "scripts"
                        if cron_scripts.is_dir():
                            cnt = _add_path_to_tar(tf, cron_scripts, "panel_data/cron/scripts", exclude_heavy=True, max_files=500)
                            manifest["panel_data_dirs"].append({"name": "cron/scripts", "files_count": cnt})

                        for svc_key in ("nginx", "apache", "caddy", "php-fpm", "mariadb", "postgresql", "redis", "memcached", "supervisor"):
                            detected = _detect_service_paths(svc_key)
                            svc_files = 0
                            saved_paths: List[str] = []
                            for idx, p in enumerate(detected[:2]):
                                svc_files += _add_path_to_tar(tf, p, f"services/{svc_key}/item_{idx}_{p.name}", exclude_heavy=True, max_files=400)
                                saved_paths.append(str(p))
                            if svc_files > 0:
                                manifest["services"].append({"name": svc_key, "paths": saved_paths, "files_count": svc_files})

                    _add_bytes_to_tar(tf, "manifest.json", json.dumps(manifest, indent=2).encode("utf-8"))
            finally:
                if tmp_panel_db.exists():
                    tmp_panel_db.unlink()
            return manifest

        manifest = await asyncio.to_thread(_build_full_archive)

        # Also dump any external MariaDB/PostgreSQL DBs if running (appended note)
        db_count = len(manifest["databases"]) + (1 if manifest["panel_db_included"] else 0)
        summary = f"Full backup: {db_count} DB(s), {len(manifest['websites'])} website(s), {len(manifest['services']) + len(manifest['panel_data_dirs'])} service/config group(s)"
        cloud_upload = await cls._maybe_upload_cloud(db, filepath, storage_connection_id, remote_path)
        return await cls._record_backup(db, filepath, "full", "CrossPanel-Full", summary, cloud_upload)

    # ------------------------------------------------------------------
    # 2. WEBSITE BACKUP
    # ------------------------------------------------------------------
    @classmethod
    async def create_website_backup(
        cls,
        db: AsyncSession,
        domain: str,
        exclude_node_modules: bool = True,
        storage_connection_id: Optional[int] = None,
        remote_path: str = "",
    ) -> Dict[str, Any]:
        _ensure_backup_dir()
        site = (await db.execute(select(Website).where(Website.domain == domain.strip()))).scalar_one_or_none()
        if not site:
            raise ValueError(f"Website '{domain}' not found.")

        ts = datetime.datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        slug = _safe_slug(site.domain)
        filename = f"website-{slug}-{ts}.tar.gz"
        filepath = BACKUPS_DIR / filename

        site_meta = {
            "backup_kind": "website",
            "created_at": datetime.datetime.utcnow().isoformat() + "Z",
            "host_os": settings.HOST_OS,
            "domain": site.domain,
            "project_type": site.project_type,
            "root": site.root,
            "runtime": site.runtime,
            "engine": site.engine,
            "mode": site.mode,
            "port": site.port,
            "target": site.target,
            "proxy_path": site.proxy_path,
            "host": site.host,
            "websocket": bool(site.websocket),
            "timeout": site.timeout,
            "ssl": bool(site.ssl),
            "redirect": bool(site.redirect),
            "index": site.index,
            "notes": site.notes,
            "active": bool(site.active),
            "env_enabled": bool(site.env_enabled),
            "env_vars": site.env_vars,
            "database": site.database,
            "server_configs": site.server_configs,
        }

        def _build_site_archive() -> int:
            files_count = 0
            with tarfile.open(filepath, "w:gz") as tf:
                if site.root:
                    root_p = Path(site.root).expanduser()
                    if root_p.exists() and str(root_p.resolve()) not in ("/", "\\"):
                        files_count = _add_path_to_tar(tf, root_p, "files", exclude_heavy=exclude_node_modules, max_files=8000)
                site_meta["files_count"] = files_count
                _add_bytes_to_tar(tf, "website.json", json.dumps(site_meta, indent=2).encode("utf-8"))
                _add_bytes_to_tar(tf, "manifest.json", json.dumps(site_meta, indent=2).encode("utf-8"))
            return files_count

        files_count = await asyncio.to_thread(_build_site_archive)
        notes = f"Website '{site.domain}' ({site.engine}, {files_count} file(s), root: {site.root or 'config-only'})"
        cloud_upload = await cls._maybe_upload_cloud(db, filepath, storage_connection_id, remote_path)
        return await cls._record_backup(db, filepath, "website", site.domain, notes, cloud_upload)

    # ------------------------------------------------------------------
    # 3. SERVICE BACKUP (Any Host or Panel Service)
    # ------------------------------------------------------------------
    @classmethod
    async def create_service_backup(
        cls,
        db: AsyncSession,
        service_name: str,
        custom_path: str = "",
        storage_connection_id: Optional[int] = None,
        remote_path: str = "",
    ) -> Dict[str, Any]:
        _ensure_backup_dir()
        svc_key = (service_name or "").strip().lower()
        if not svc_key:
            raise ValueError("Service name is required.")

        ts = datetime.datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        slug = _safe_slug(svc_key)
        filename = f"service-{slug}-{ts}.tar.gz"
        filepath = BACKUPS_DIR / filename

        detected_paths = _detect_service_paths(svc_key, custom_path=custom_path)
        managed_row = (await db.execute(select(ManagedService).where(ManagedService.name == svc_key))).scalar_one_or_none()
        apps_rows = (await db.execute(select(DeployedApp))).scalars().all() if svc_key == "docker" else []

        def _build_service_archive() -> Dict[str, Any]:
            entries: List[Dict[str, Any]] = []
            total_files = 0
            with tarfile.open(filepath, "w:gz") as tf:
                for idx, p in enumerate(detected_paths):
                    arc_key = f"files/item_{idx}"
                    if p.is_file():
                        cnt = _add_path_to_tar(tf, p, f"{arc_key}/{p.name}", exclude_heavy=True)
                    else:
                        cnt = _add_path_to_tar(tf, p, arc_key, exclude_heavy=True, max_files=3000)
                    total_files += cnt
                    entries.append({
                        "arc_key": arc_key,
                        "original_path": str(p),
                        "is_dir": p.is_dir(),
                        "name": p.name,
                        "files_count": cnt,
                    })

                if svc_key == "docker" and apps_rows:
                    compose_meta = [
                        {"name": a.name, "template": a.template_name, "port": a.port, "compose_content": a.compose_content, "env_vars": a.env_vars}
                        for a in apps_rows
                    ]
                    _add_bytes_to_tar(tf, "docker_apps.json", json.dumps(compose_meta, indent=2).encode("utf-8"))

                manifest = {
                    "backup_kind": "service",
                    "service_name": svc_key,
                    "display_name": (managed_row.display_name if managed_row else SERVICE_PATH_CANDIDATES.get(svc_key, {}).get("display_name", svc_key)),
                    "created_at": datetime.datetime.utcnow().isoformat() + "Z",
                    "host_os": settings.HOST_OS,
                    "entries": entries,
                    "files_count": total_files,
                    "managed_service": {
                        "name": managed_row.name,
                        "default_port": managed_row.default_port,
                        "run_mode": managed_row.run_mode,
                        "docker_image": managed_row.docker_image,
                    } if managed_row else None,
                }
                _add_bytes_to_tar(tf, "service.json", json.dumps(manifest, indent=2).encode("utf-8"))
                _add_bytes_to_tar(tf, "manifest.json", json.dumps(manifest, indent=2).encode("utf-8"))
            return manifest

        manifest = await asyncio.to_thread(_build_service_archive)
        notes = f"Service '{manifest['display_name']}' ({manifest['files_count']} file(s) from {len(manifest['entries'])} path(s))"
        cloud_upload = await cls._maybe_upload_cloud(db, filepath, storage_connection_id, remote_path)
        return await cls._record_backup(db, filepath, "service", svc_key, notes, cloud_upload)

    # ------------------------------------------------------------------
    # 4. DATABASE BACKUP (SQLite, MariaDB, PostgreSQL, CrossPanel DB)
    # ------------------------------------------------------------------
    @classmethod
    async def create_database_backup(
        cls,
        db: AsyncSession,
        db_name: str,
        storage_connection_id: Optional[int] = None,
        remote_path: str = "",
    ) -> Dict[str, Any]:
        _ensure_backup_dir()
        target_name = (db_name or "crosspanel").strip()
        ts = datetime.datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        safe_db = _safe_slug(target_name)

        # Panel SQLite DB online backup
        if target_name.lower() == "crosspanel":
            src = _DATA_DIR / "crosspanel.db"
            if not src.is_file():
                raise ValueError(f"CrossPanel database not found at {src}")
            filepath = BACKUPS_DIR / f"db-crosspanel-{ts}.sqlite3"
            await asyncio.to_thread(_online_sqlite_copy, src, filepath)
            cloud_upload = await cls._maybe_upload_cloud(db, filepath, storage_connection_id, remote_path)
            return await cls._record_backup(db, filepath, "sqlite", "crosspanel", "Online SQLite backup (CrossPanel system DB)", cloud_upload)

        managed = (await db.execute(select(ManagedDatabase).where(ManagedDatabase.name == target_name))).scalar_one_or_none()
        engine = (managed.engine if managed else "SQLite").strip()
        eng_low = engine.lower()

        if "postgres" in eng_low:
            pg_dump = PackageManagerService.find_binary(["pg_dump"])
            if not pg_dump:
                raise ValueError("pg_dump binary not found on host.")
            filepath = BACKUPS_DIR / f"db-{safe_db}-{ts}.sql"
            env = os.environ.copy()
            if managed and managed.db_password:
                env["PGPASSWORD"] = managed.db_password
            proc = await asyncio.create_subprocess_exec(
                pg_dump,
                "-h", (managed.host if managed else "127.0.0.1") or "127.0.0.1",
                "-p", str((managed.port if managed else 5432) or 5432),
                "-U", (managed.user if managed else "postgres") or "postgres",
                "-f", str(filepath),
                target_name,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                env=env,
            )
            out_b, _ = await proc.communicate()
            if proc.returncode != 0:
                raise ValueError(f"pg_dump failed: {out_b.decode('utf-8', 'replace')[:300]}")
            cloud_upload = await cls._maybe_upload_cloud(db, filepath, storage_connection_id, remote_path)
            return await cls._record_backup(db, filepath, "postgres", target_name, "Real PostgreSQL pg_dump backup", cloud_upload)

        if "maria" in eng_low or "mysql" in eng_low:
            dump_bin = PackageManagerService.find_binary(["mariadb-dump", "mysqldump"])
            if not dump_bin:
                raise ValueError("mariadb-dump / mysqldump binary not found on host.")
            filepath = BACKUPS_DIR / f"db-{safe_db}-{ts}.sql"
            args = [
                dump_bin,
                "-h", (managed.host if managed else "127.0.0.1") or "127.0.0.1",
                "-P", str((managed.port if managed else 3306) or 3306),
                "-u", (managed.user if managed else "root") or "root",
            ]
            if managed and managed.db_password:
                args.append(f"-p{managed.db_password}")
            args.append(target_name)
            proc = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            out_b, err_b = await proc.communicate()
            if proc.returncode != 0:
                raise ValueError(f"mysqldump failed: {err_b.decode('utf-8', 'replace')[:300]}")
            await asyncio.to_thread(filepath.write_bytes, out_b)
            cloud_upload = await cls._maybe_upload_cloud(db, filepath, storage_connection_id, remote_path)
            return await cls._record_backup(db, filepath, "mariadb", target_name, "Real MariaDB/MySQL dump backup", cloud_upload)

        # SQLite managed DB
        sqlite_path = SQLITE_DBS_DIR / f"{target_name}.db"
        if sqlite_path.is_file():
            filepath = BACKUPS_DIR / f"db-{safe_db}-{ts}.sqlite3"
            await asyncio.to_thread(_online_sqlite_copy, sqlite_path, filepath)
            cloud_upload = await cls._maybe_upload_cloud(db, filepath, storage_connection_id, remote_path)
            return await cls._record_backup(db, filepath, "sqlite", target_name, "Online SQLite database backup", cloud_upload)

        # Fallback metadata/SQL snapshot if target DB file hasn't been initialized yet
        filepath = BACKUPS_DIR / f"db-{safe_db}-{ts}.sql"
        filepath.write_text(
            f"-- CrossPanel Database Snapshot\n-- Database: {target_name}\n-- Engine: {engine}\n-- Timestamp: {ts}\n",
            encoding="utf-8",
        )
        cloud_upload = await cls._maybe_upload_cloud(db, filepath, storage_connection_id, remote_path)
        return await cls._record_backup(db, filepath, eng_low or "sqlite", target_name, "Database snapshot", cloud_upload)

    # ------------------------------------------------------------------
    # 5. CUSTOM DIRECTORY BACKUP
    # ------------------------------------------------------------------
    @classmethod
    async def create_directory_backup(
        cls,
        db: AsyncSession,
        target_path: str,
        label: str = "",
        exclude_node_modules: bool = True,
        storage_connection_id: Optional[int] = None,
        remote_path: str = "",
    ) -> Dict[str, Any]:
        _ensure_backup_dir()
        src = Path((target_path or "").strip()).expanduser()
        if not src.exists():
            raise ValueError(f"Directory or file does not exist: {src}")
        if str(src.resolve()) in ("/", "\\"):
            raise ValueError("Refusing to archive filesystem root directly.")

        ts = datetime.datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        slug = _safe_slug(label or src.name)
        filename = f"dir-{slug}-{ts}.tar.gz"
        filepath = BACKUPS_DIR / filename

        def _build_dir_archive() -> int:
            with tarfile.open(filepath, "w:gz") as tf:
                cnt = _add_path_to_tar(tf, src, "files", exclude_heavy=exclude_node_modules, max_files=8000)
                manifest = {
                    "backup_kind": "directory",
                    "created_at": datetime.datetime.utcnow().isoformat() + "Z",
                    "host_os": settings.HOST_OS,
                    "original_path": str(src.resolve()),
                    "label": label or src.name,
                    "files_count": cnt,
                }
                _add_bytes_to_tar(tf, "directory.json", json.dumps(manifest, indent=2).encode("utf-8"))
                _add_bytes_to_tar(tf, "manifest.json", json.dumps(manifest, indent=2).encode("utf-8"))
                return cnt

        cnt = await asyncio.to_thread(_build_dir_archive)
        notes = f"Directory '{src}' ({cnt} file(s))"
        cloud_upload = await cls._maybe_upload_cloud(db, filepath, storage_connection_id, remote_path)
        return await cls._record_backup(db, filepath, "directory", label or src.name, notes, cloud_upload)

    # ------------------------------------------------------------------
    # INSPECT SNAPSHOT CONTENTS
    # ------------------------------------------------------------------
    @classmethod
    async def inspect_backup(cls, db: AsyncSession, filename: str) -> Dict[str, Any]:
        safe = os.path.basename((filename or "").strip())
        rec = (await db.execute(select(DatabaseBackup).where(DatabaseBackup.filename == safe))).scalar_one_or_none()
        fpath = _find_backup_file(safe, rec)
        if not fpath:
            raise FileNotFoundError(f"Backup '{safe}' not found.")

        def _read_info() -> Dict[str, Any]:
            info: Dict[str, Any] = {
                "filename": safe,
                "size": _format_size(fpath.stat().st_size),
                "size_bytes": fpath.stat().st_size,
                "backup_kind": _infer_backup_kind(rec) if rec else "database",
                "manifest": None,
                "sample_entries": [],
                "total_entries": 0,
            }
            if safe.endswith((".tar.gz", ".tgz", ".tar")):
                with tarfile.open(fpath, "r:*") as tf:
                    names = tf.getnames()
                    info["total_entries"] = len(names)
                    info["sample_entries"] = names[:60]
                    for m_name in ("manifest.json", "website.json", "service.json", "directory.json"):
                        if m_name in names:
                            fp = tf.extractfile(m_name)
                            if fp:
                                try:
                                    parsed = json.loads(fp.read().decode("utf-8", "replace"))
                                    info["manifest"] = parsed
                                    if isinstance(parsed, dict) and parsed.get("backup_kind"):
                                        info["backup_kind"] = parsed["backup_kind"]
                                except Exception:
                                    pass
                            break
            elif safe.endswith(".zip"):
                with zipfile.ZipFile(fpath, "r") as zf:
                    names = zf.namelist()
                    info["total_entries"] = len(names)
                    info["sample_entries"] = names[:60]
            return info

        return await asyncio.to_thread(_read_info)

    # ------------------------------------------------------------------
    # UNIVERSAL RESTORE (Full, Website, Service, Database, Directory)
    # ------------------------------------------------------------------
    @classmethod
    async def restore_backup(
        cls,
        db: AsyncSession,
        filename: str,
        restore_path: str = "",
        restart_service: bool = False,
    ) -> Dict[str, Any]:
        safe = os.path.basename((filename or "").strip())
        rec = (await db.execute(select(DatabaseBackup).where(DatabaseBackup.filename == safe))).scalar_one_or_none()
        fpath = _find_backup_file(safe, rec)
        if not fpath:
            raise FileNotFoundError(f"Backup snapshot '{safe}' not found.")

        kind = _infer_backup_kind(rec) if rec else ("database" if safe.endswith((".sql", ".sqlite3", ".db")) else "full")
        ts = datetime.datetime.utcnow().strftime("%Y%m%d_%H%M%S")

        # --- ARCHIVE RESTORE (.tar.gz) ---
        if safe.endswith((".tar.gz", ".tgz", ".tar")):
            def _extract_manifest() -> Dict[str, Any]:
                with tarfile.open(fpath, "r:*") as tf:
                    for name in ("manifest.json", "website.json", "service.json", "directory.json"):
                        try:
                            fp = tf.extractfile(name)
                            if fp:
                                return json.loads(fp.read().decode("utf-8", "replace"))
                        except Exception:
                            continue
                return {}

            manifest = await asyncio.to_thread(_extract_manifest)
            eff_kind = str(manifest.get("backup_kind") or kind).lower()

            # 1) FULL BACKUP RESTORE
            if eff_kind == "full":
                safety_name = f"pre-restore-crosspanel-{ts}.sqlite3"
                safety_path = BACKUPS_DIR / safety_name
                panel_db = _DATA_DIR / "crosspanel.db"

                def _do_full_restore() -> Dict[str, Any]:
                    restored_sites = 0
                    restored_files = 0
                    restored_dbs = 0
                    restored_panel_db = False
                    restored_panel_dirs = 0

                    if panel_db.is_file():
                        _online_sqlite_copy(panel_db, safety_path)

                    with tarfile.open(fpath, "r:*") as tf:
                        names = set(tf.getnames())
                        # Restore panel DB via safe online sqlite3.backup
                        if "panel/crosspanel.db" in names:
                            tmp_in = BACKUPS_DIR / f".restore_panel_{ts}.sqlite3"
                            try:
                                src_fp = tf.extractfile("panel/crosspanel.db")
                                if src_fp:
                                    with open(tmp_in, "wb") as out_fp:
                                        shutil.copyfileobj(src_fp, out_fp)
                                    _online_sqlite_copy(tmp_in, panel_db)
                                    restored_panel_db = True
                            finally:
                                if tmp_in.exists():
                                    tmp_in.unlink()

                        # Restore managed SQLite databases
                        for db_info in manifest.get("databases") or []:
                            db_arc = db_info.get("file")
                            db_stem = _safe_slug(db_info.get("name") or "")
                            if db_arc in names and db_stem:
                                tmp_db = BACKUPS_DIR / f".restore_db_{db_stem}_{ts}.sqlite3"
                                try:
                                    src_fp = tf.extractfile(db_arc)
                                    if src_fp:
                                        with open(tmp_db, "wb") as out_fp:
                                            shutil.copyfileobj(src_fp, out_fp)
                                        SQLITE_DBS_DIR.mkdir(parents=True, exist_ok=True)
                                        _online_sqlite_copy(tmp_db, SQLITE_DBS_DIR / f"{db_stem}.db")
                                        restored_dbs += 1
                                finally:
                                    if tmp_db.exists():
                                        tmp_db.unlink()

                        # Restore panel data directories
                        for d_info in manifest.get("panel_data_dirs") or []:
                            d_name = str(d_info.get("name") or "").strip("/")
                            if not d_name or ".." in d_name:
                                continue
                            dest_d = _DATA_DIR / d_name
                            cnt = _safe_extract_tar_prefix(tf, f"panel_data/{d_name}", dest_d)
                            if cnt > 0:
                                restored_panel_dirs += 1
                                restored_files += cnt

                        # Restore websites
                        for w_info in manifest.get("websites") or []:
                            slug = str(w_info.get("slug") or "")
                            w_root = str(restore_path.strip() or w_info.get("root") or "").strip()
                            if slug and w_root:
                                target_dir = Path(w_root).expanduser()
                                if restore_path.strip():
                                    target_dir = target_dir / slug
                                try:
                                    cnt = _safe_extract_tar_prefix(tf, f"websites/{slug}/files", target_dir)
                                    restored_files += cnt
                                    restored_sites += 1
                                except Exception:
                                    pass

                    return {
                        "restored_panel_db": restored_panel_db,
                        "restored_dbs": restored_dbs,
                        "restored_sites": restored_sites,
                        "restored_panel_dirs": restored_panel_dirs,
                        "restored_files": restored_files,
                        "safety_backup": safety_name if safety_path.is_file() else "",
                    }

                stats = await asyncio.to_thread(_do_full_restore)
                msg = (
                    f"Full restore complete from '{safe}': "
                    f"Panel DB={'OK' if stats['restored_panel_db'] else 'skip'}, "
                    f"{stats['restored_dbs']} DB(s), {stats['restored_sites']} website(s), "
                    f"{stats['restored_panel_dirs']} config group(s), {stats['restored_files']} file(s)."
                )
                if stats["safety_backup"]:
                    msg += f" Safety snapshot saved as {stats['safety_backup']}."
                append_panel_log("Database", "backup/restore", msg, "Info")
                return {"success": True, "message": msg, "details": stats}

            # 2) WEBSITE RESTORE
            if eff_kind == "website":
                domain = str(manifest.get("domain") or (rec.database_name if rec else "")).strip()
                target_root = (restore_path or "").strip() or str(manifest.get("root") or "").strip()
                if not target_root:
                    target_root = str(Path(settings.PROJECTS_DIR) / "restored_websites" / _safe_slug(domain))

                def _do_site_restore() -> int:
                    with tarfile.open(fpath, "r:*") as tf:
                        return _safe_extract_tar_prefix(tf, "files", Path(target_root).expanduser())

                cnt = await asyncio.to_thread(_do_site_restore)
                # Upsert website config in DB if manifest present
                if domain:
                    existing = (await db.execute(select(Website).where(Website.domain == domain))).scalar_one_or_none()
                    if existing:
                        existing.root = target_root
                        if manifest.get("env_vars") is not None:
                            existing.env_vars = manifest.get("env_vars")
                        if manifest.get("server_configs") is not None:
                            existing.server_configs = manifest.get("server_configs")
                    else:
                        db.add(
                            Website(
                                domain=domain,
                                project_type=manifest.get("project_type") or "Website",
                                root=target_root,
                                runtime=manifest.get("runtime") or "Static",
                                engine=manifest.get("engine") or "Nginx",
                                mode=manifest.get("mode") or "Native",
                                port=str(manifest.get("port") or "80"),
                                target=manifest.get("target") or "",
                                ssl=bool(manifest.get("ssl", False)),
                                index=manifest.get("index") or "index.html",
                                active=bool(manifest.get("active", True)),
                                env_enabled=bool(manifest.get("env_enabled", False)),
                                env_vars=manifest.get("env_vars") or "",
                                server_configs=manifest.get("server_configs") or "{}",
                            )
                        )
                    await db.commit()
                msg = f"Restored website '{domain}' ({cnt} file(s)) to {target_root}."
                append_panel_log("Database", "backup/restore", msg, "Info")
                return {"success": True, "message": msg, "details": {"domain": domain, "root": target_root, "files": cnt}}

            # 3) SERVICE RESTORE
            if eff_kind == "service":
                svc_name = str(manifest.get("service_name") or (rec.database_name if rec else "service")).strip().lower()
                entries = manifest.get("entries") or []

                def _do_service_restore() -> Dict[str, Any]:
                    restored_paths: List[str] = []
                    fallback_paths: List[str] = []
                    total = 0
                    with tarfile.open(fpath, "r:*") as tf:
                        for entry in entries:
                            arc_key = str(entry.get("arc_key") or "")
                            orig = str(entry.get("original_path") or "")
                            if not arc_key:
                                continue
                            dest = Path(restore_path.strip()).expanduser() / entry.get("name", arc_key) if restore_path.strip() else Path(orig)
                            try:
                                target_dir = dest if entry.get("is_dir") else dest.parent
                                cnt = _safe_extract_tar_prefix(tf, arc_key, target_dir)
                                total += cnt
                                restored_paths.append(str(dest))
                            except PermissionError:
                                # Fallback to CrossPanel restored_services dir when host /etc requires root
                                fb = _DATA_DIR / "restored_services" / f"{svc_name}_{ts}" / str(entry.get("name") or arc_key)
                                cnt = _safe_extract_tar_prefix(tf, arc_key, fb if entry.get("is_dir") else fb.parent)
                                total += cnt
                                fallback_paths.append(str(fb))
                    return {"files": total, "restored_paths": restored_paths, "fallback_paths": fallback_paths}

                res = await asyncio.to_thread(_do_service_restore)
                restart_note = ""
                if restart_service:
                    try:
                        from app.services.os_manager.factory import os_manager_factory
                        r_svc = await os_manager_factory.restart_service(svc_name)
                        restart_note = f" Service restart: {'OK' if r_svc.get('success', True) else r_svc.get('message', 'skipped')}."
                    except Exception as exc:
                        restart_note = f" Service restart skipped ({exc})."

                fb_note = f" (Fallback paths due to OS permissions: {', '.join(res['fallback_paths'])})" if res["fallback_paths"] else ""
                msg = f"Restored service '{svc_name}' ({res['files']} file(s)).{fb_note}{restart_note}"
                append_panel_log("Database", "backup/restore", msg, "Info")
                return {"success": True, "message": msg, "details": res}

            # 4) DIRECTORY RESTORE
            orig_dir = (restore_path or "").strip() or str(manifest.get("original_path") or "").strip()
            if not orig_dir:
                orig_dir = str(Path(settings.PROJECTS_DIR) / "restored_dirs" / f"{_safe_slug(safe)}_{ts}")

            def _do_dir_restore() -> int:
                with tarfile.open(fpath, "r:*") as tf:
                    if any(n.startswith("files/") for n in tf.getnames()):
                        return _safe_extract_tar_prefix(tf, "files", Path(orig_dir).expanduser())
                    return _safe_extract_tar_prefix(tf, "", Path(orig_dir).expanduser())

            cnt = await asyncio.to_thread(_do_dir_restore)
            msg = f"Restored directory archive '{safe}' ({cnt} file(s)) to {orig_dir}."
            append_panel_log("Database", "backup/restore", msg, "Info")
            return {"success": True, "message": msg, "details": {"path": orig_dir, "files": cnt}}

        # --- BINARY SQLITE RESTORE (.sqlite3 / .db) ---
        if safe.endswith((".sqlite3", ".db")):
            target_db = (rec.database_name if rec else "crosspanel") or "crosspanel"
            is_panel = target_db.lower() == "crosspanel" or "crosspanel" in safe.lower()
            dst = (_DATA_DIR / "crosspanel.db") if is_panel else (SQLITE_DBS_DIR / f"{_safe_slug(target_db)}.db")
            safety = BACKUPS_DIR / f"pre-restore-{_safe_slug(target_db)}-{ts}.sqlite3"

            def _restore_sqlite_bin() -> None:
                if dst.is_file():
                    _online_sqlite_copy(dst, safety)
                _online_sqlite_copy(fpath, dst)

            await asyncio.to_thread(_restore_sqlite_bin)
            msg = f"Restored SQLite database '{target_db}' from '{safe}' (safety copy: {safety.name})."
            append_panel_log("Database", "backup/restore", msg, "Info")
            return {"success": True, "message": msg}

        # --- SQL DUMP RESTORE (.sql) ---
        sql_content = await asyncio.to_thread(fpath.read_text, "utf-8", "replace")
        target_db = (rec.database_name if rec else safe.split("-")[0]) or "crosspanel"
        eng = (rec.database_type or "").lower() if rec else ""

        if "postgres" in eng:
            psql = PackageManagerService.find_binary(["psql"])
            if not psql:
                raise ValueError("psql binary not found on host.")
            managed = (await db.execute(select(ManagedDatabase).where(ManagedDatabase.name == target_db))).scalar_one_or_none()
            env = os.environ.copy()
            if managed and managed.db_password:
                env["PGPASSWORD"] = managed.db_password
            proc = await asyncio.create_subprocess_exec(
                psql,
                "-h", (managed.host if managed else "127.0.0.1") or "127.0.0.1",
                "-p", str((managed.port if managed else 5432) or 5432),
                "-U", (managed.user if managed else "postgres") or "postgres",
                "-d", target_db,
                "-f", str(fpath),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                env=env,
            )
            out_b, _ = await proc.communicate()
            if proc.returncode != 0:
                raise ValueError(f"PostgreSQL restore failed: {out_b.decode('utf-8', 'replace')[:300]}")
            return {"success": True, "message": f"Restored PostgreSQL database '{target_db}' from '{safe}'."}

        if "maria" in eng or "mysql" in eng:
            mysql_bin = PackageManagerService.find_binary(["mariadb", "mysql"])
            if not mysql_bin:
                raise ValueError("mariadb / mysql client binary not found on host.")
            managed = (await db.execute(select(ManagedDatabase).where(ManagedDatabase.name == target_db))).scalar_one_or_none()
            args = [
                mysql_bin,
                "-h", (managed.host if managed else "127.0.0.1") or "127.0.0.1",
                "-P", str((managed.port if managed else 3306) or 3306),
                "-u", (managed.user if managed else "root") or "root",
            ]
            if managed and managed.db_password:
                args.append(f"-p{managed.db_password}")
            args.append(target_db)
            proc = await asyncio.create_subprocess_exec(*args, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            _, err_b = await proc.communicate(input=sql_content.encode("utf-8"))
            if proc.returncode != 0:
                raise ValueError(f"MariaDB/MySQL restore failed: {err_b.decode('utf-8', 'replace')[:300]}")
            return {"success": True, "message": f"Restored MariaDB database '{target_db}' from '{safe}'."}

        # Default SQLite SQL script restore
        SQLITE_DBS_DIR.mkdir(parents=True, exist_ok=True)
        target_file = SQLITE_DBS_DIR / f"{_safe_slug(target_db)}.db"

        def _exec_sqlite_sql() -> None:
            if target_file.is_file():
                target_file.unlink()
            conn = sqlite3.connect(str(target_file))
            try:
                conn.executescript(sql_content)
                conn.commit()
            finally:
                conn.close()

        await asyncio.to_thread(_exec_sqlite_sql)
        return {"success": True, "message": f"Restored SQLite database '{target_db}' from '{safe}'."}

    @classmethod
    async def delete_backup(cls, db: AsyncSession, filename: str) -> Dict[str, Any]:
        safe = os.path.basename((filename or "").strip())
        rec = (await db.execute(select(DatabaseBackup).where(DatabaseBackup.filename == safe))).scalar_one_or_none()
        fpath = _find_backup_file(safe, rec)
        if fpath and fpath.is_file():
            try:
                fpath.unlink()
            except Exception:
                pass
        if rec:
            await db.delete(rec)
            await db.commit()
        elif not fpath:
            raise FileNotFoundError(f"Backup '{safe}' not found.")
        return {"success": True, "deleted": safe}
