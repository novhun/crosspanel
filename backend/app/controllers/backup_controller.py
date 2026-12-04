import os
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.controllers.auth_controller import require_admin
from app.db.database import get_db
from app.models.settings import DatabaseBackup
from app.models.user import User
from app.services.backup_service import BACKUPS_DIR, BackupService, _find_backup_file, _infer_backup_kind, _serialize_backup

router = APIRouter(prefix="/backups", tags=["Backup & Restore Center"])


class FullBackupPayload(BaseModel):
    include_websites: bool = True
    include_databases: bool = True
    include_services: bool = True
    exclude_node_modules: bool = True
    storage_connection_id: Optional[int] = None
    remote_path: str = ""


class DatabaseBackupPayload(BaseModel):
    db_name: str
    storage_connection_id: Optional[int] = None
    remote_path: str = ""


class WebsiteBackupPayload(BaseModel):
    domain: str
    exclude_node_modules: bool = True
    storage_connection_id: Optional[int] = None
    remote_path: str = ""


class ServiceBackupPayload(BaseModel):
    service_name: str
    custom_path: str = ""
    storage_connection_id: Optional[int] = None
    remote_path: str = ""


class DirectoryBackupPayload(BaseModel):
    target_path: str
    label: str = ""
    exclude_node_modules: bool = True
    storage_connection_id: Optional[int] = None
    remote_path: str = ""


class RestoreBackupPayload(BaseModel):
    restore_path: str = ""
    restart_service: bool = False


@router.get("/overview")
async def get_backup_overview(db: AsyncSession = Depends(get_db)):
    return await BackupService.get_inventory(db)


@router.post("/full")
async def create_full_backup(payload: FullBackupPayload, db: AsyncSession = Depends(get_db)):
    try:
        return await BackupService.create_full_backup(
            db,
            include_websites=payload.include_websites,
            include_databases=payload.include_databases,
            include_services=payload.include_services,
            exclude_node_modules=payload.exclude_node_modules,
            storage_connection_id=payload.storage_connection_id,
            remote_path=payload.remote_path,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/database")
async def create_database_backup_endpoint(payload: DatabaseBackupPayload, db: AsyncSession = Depends(get_db)):
    try:
        return await BackupService.create_database_backup(
            db,
            db_name=payload.db_name,
            storage_connection_id=payload.storage_connection_id,
            remote_path=payload.remote_path,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/website")
async def create_website_backup_endpoint(payload: WebsiteBackupPayload, db: AsyncSession = Depends(get_db)):
    try:
        return await BackupService.create_website_backup(
            db,
            domain=payload.domain,
            exclude_node_modules=payload.exclude_node_modules,
            storage_connection_id=payload.storage_connection_id,
            remote_path=payload.remote_path,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/service")
async def create_service_backup_endpoint(payload: ServiceBackupPayload, db: AsyncSession = Depends(get_db)):
    try:
        return await BackupService.create_service_backup(
            db,
            service_name=payload.service_name,
            custom_path=payload.custom_path,
            storage_connection_id=payload.storage_connection_id,
            remote_path=payload.remote_path,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/directory")
async def create_directory_backup_endpoint(payload: DirectoryBackupPayload, db: AsyncSession = Depends(get_db)):
    try:
        return await BackupService.create_directory_backup(
            db,
            target_path=payload.target_path,
            label=payload.label,
            exclude_node_modules=payload.exclude_node_modules,
            storage_connection_id=payload.storage_connection_id,
            remote_path=payload.remote_path,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/upload")
async def upload_backup_file(
    file: UploadFile = File(...),
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    safe_name = os.path.basename((file.filename or "").strip())
    if not safe_name or not safe_name.lower().endswith((".tar.gz", ".tgz", ".zip", ".sql", ".sqlite3", ".db")):
        raise HTTPException(
            status_code=400,
            detail="Unsupported backup file type. Upload .tar.gz, .tgz, .zip, .sql, .sqlite3, or .db.",
        )

    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    dest = BACKUPS_DIR / safe_name
    content = await file.read()
    if len(content) > 512 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Uploaded backup exceeds 512 MB limit.")
    dest.write_bytes(content)

    # Infer kind from filename/extension
    low = safe_name.lower()
    if low.startswith("full-"):
        kind = "full"
    elif low.startswith("website-"):
        kind = "website"
    elif low.startswith("service-"):
        kind = "service"
    elif low.startswith("dir-"):
        kind = "directory"
    elif low.endswith((".sqlite3", ".db")):
        kind = "sqlite"
    else:
        kind = "sql"

    existing = (await db.execute(select(DatabaseBackup).where(DatabaseBackup.filename == safe_name))).scalar_one_or_none()
    if existing:
        existing.file_size = len(content)
        existing.file_path = str(dest)
        existing.notes = "Uploaded manually"
        rec = existing
    else:
        rec = DatabaseBackup(
            filename=safe_name,
            database_type=kind,
            database_name=safe_name.split("-")[0] or "uploaded",
            file_size=len(content),
            file_path=str(dest),
            notes="Uploaded manually",
        )
        db.add(rec)
    await db.commit()
    await db.refresh(rec)
    return {"success": True, "message": f"Uploaded backup '{safe_name}'.", "backup": _serialize_backup(rec)}


@router.get("/{filename}/inspect")
async def inspect_backup_endpoint(filename: str, db: AsyncSession = Depends(get_db)):
    try:
        return await BackupService.inspect_backup(db, filename)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/{filename}/download")
async def download_backup_endpoint(filename: str, db: AsyncSession = Depends(get_db)):
    safe = os.path.basename(filename)
    rec = (await db.execute(select(DatabaseBackup).where(DatabaseBackup.filename == safe))).scalar_one_or_none()
    fpath = _find_backup_file(safe, rec)
    if not fpath:
        raise HTTPException(status_code=404, detail="Backup file not found")
    return FileResponse(path=str(fpath), filename=safe, media_type="application/octet-stream")


@router.post("/{filename}/restore")
async def restore_backup_endpoint(
    filename: str,
    payload: Optional[RestoreBackupPayload] = None,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    opts = payload or RestoreBackupPayload()
    try:
        return await BackupService.restore_backup(
            db,
            filename=filename,
            restore_path=opts.restore_path,
            restart_service=opts.restart_service,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.delete("/{filename}")
async def delete_backup_endpoint(
    filename: str,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    try:
        return await BackupService.delete_backup(db, filename)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
