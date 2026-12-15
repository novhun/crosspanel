import asyncio
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.controllers.auth_controller import require_admin
from app.db.database import get_db
from app.models.user import User
from app.services.storage_service import StorageService

router = APIRouter(prefix="/storage", tags=["Block Storage & External Drives"])


class StorageConfigUpdate(BaseModel):
    software_path: Optional[str] = None
    websites_path: Optional[str] = None
    projects_path: Optional[str] = None
    backups_path: Optional[str] = None


class StorageMountRequest(BaseModel):
    device: str = ""
    mountpoint: Optional[str] = None
    disk_number: Optional[int] = None
    partition_number: Optional[int] = None


class StorageUnmountRequest(BaseModel):
    device: str = ""
    mountpoint: Optional[str] = None
    eject: bool = False


class StoragePrepareRequest(BaseModel):
    mountpoint: str
    folder_name: str = "CrossPanel"
    set_as_default_for: Optional[list[str]] = None  # ["software", "websites", "projects", "backups"]


@router.get("/devices")
async def list_storage_devices(db: AsyncSession = Depends(get_db)):
    """Discover all real block devices, partitions, and external HDDs across Linux, macOS, and Windows."""
    await StorageService.load_from_db(db)
    return await asyncio.to_thread(StorageService.list_block_devices)


@router.get("/config")
async def get_storage_config(db: AsyncSession = Depends(get_db)):
    """Return configured and effective CrossPanel storage paths for software, websites, projects, and backups."""
    return await StorageService.load_from_db(db)


@router.put("/config")
async def update_storage_config(
    payload: StorageConfigUpdate,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Save default block storage / external HDD paths for software installs, websites, deployments, and backups."""
    try:
        updated = await StorageService.save_to_db(db, payload.model_dump(exclude_unset=True))
        return {
            "success": True,
            "config": updated,
            "message": "Storage locations updated successfully.",
        }
    except (ValueError, PermissionError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/mount")
async def mount_storage_device(
    req: StorageMountRequest,
    _admin: User = Depends(require_admin),
):
    """Mount an unmounted block partition or external drive."""
    res = await asyncio.to_thread(
        StorageService.mount_device,
        req.device,
        req.mountpoint,
        req.disk_number,
        req.partition_number,
    )
    if not res.get("success") and not res.get("requires_terminal"):
        raise HTTPException(status_code=400, detail=res.get("message") or "Mount failed.")
    return res


@router.post("/unmount")
async def unmount_storage_device(
    req: StorageUnmountRequest,
    _admin: User = Depends(require_admin),
):
    """Safely unmount or eject a non-system block volume / external HDD."""
    res = await asyncio.to_thread(
        StorageService.unmount_device,
        req.device,
        req.mountpoint,
        req.eject,
    )
    if not res.get("success") and not res.get("requires_terminal"):
        raise HTTPException(status_code=400, detail=res.get("message") or "Unmount failed.")
    return res


@router.post("/prepare")
async def prepare_storage_drive(
    req: StoragePrepareRequest,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Create CrossPanel/{software,websites,projects,backups} layout on a mounted drive and optionally assign it as default."""
    try:
        res = await asyncio.to_thread(
            StorageService.prepare_drive_layout,
            req.mountpoint,
            req.folder_name,
        )
        roles = req.set_as_default_for or []
        if roles:
            paths = res["paths"]
            updates = {}
            if "software" in roles:
                updates["software_path"] = paths["software"]
            if "websites" in roles:
                updates["websites_path"] = paths["websites"]
            if "projects" in roles:
                updates["projects_path"] = paths["projects"]
            if "backups" in roles:
                updates["backups_path"] = paths["backups"]
            if updates:
                res["config"] = await StorageService.save_to_db(db, updates)
        return res
    except (ValueError, PermissionError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
