import asyncio
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.controllers.auth_controller import require_admin
from app.db.database import get_db
from app.models.user import User
from app.services.storage_service import StorageService
from app.services.raid_service import RaidService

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


# ----------------------------------------------------------------------
# RAID Management (Software RAID + Hardware RAID Controllers)
# ----------------------------------------------------------------------


class RaidCreateRequest(BaseModel):
    name: str
    level: str
    devices: list[str]
    spares: list[str] = []
    filesystem: str = ""
    confirm: str = ""


class RaidArrayActionRequest(BaseModel):
    array_id: str = ""
    action: str  # stop | delete | add_member | add_spare | remove_member | check | repair | assemble
    device: str = ""
    confirm: str = ""


class RaidControllerActionRequest(BaseModel):
    controller_id: str  # e.g. "storcli:0", "ssacli:0", "arcconf:1"
    action: str  # create_vd | delete_vd | hotspare_add | hotspare_remove | locate_start | locate_stop | consistency_check
    drives: list[str] = []
    level: str = ""
    vd: str = ""
    name: str = ""
    confirm: str = ""


def _raid_response(res: dict) -> dict:
    if not res.get("success") and not res.get("requires_terminal"):
        raise HTTPException(status_code=400, detail=res.get("message") or "RAID operation failed.")
    return res


@router.get("/raid")
async def raid_overview(_admin: User = Depends(require_admin)):
    """Software RAID arrays (mdadm / AppleRAID / Storage Spaces), hardware RAID controllers, and free disks."""
    return await asyncio.to_thread(RaidService.overview)


@router.post("/raid/software/create")
async def raid_software_create(req: RaidCreateRequest, _admin: User = Depends(require_admin)):
    """Create a new software RAID array from free disks (destructive: erases the selected disks)."""
    try:
        res = await asyncio.to_thread(
            RaidService.software_create, req.name, req.level, req.devices, req.spares, req.filesystem, req.confirm
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return _raid_response(res)


@router.post("/raid/software/action")
async def raid_software_action(req: RaidArrayActionRequest, _admin: User = Depends(require_admin)):
    """Stop, delete, scrub, or add/remove member disks of a software RAID array."""
    try:
        res = await asyncio.to_thread(RaidService.software_action, req.array_id, req.action, req.device, req.confirm)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return _raid_response(res)


@router.post("/raid/controller/action")
async def raid_controller_action(req: RaidControllerActionRequest, _admin: User = Depends(require_admin)):
    """Manage hardware RAID controllers: virtual drives, hot spares, locate LEDs, and consistency checks."""
    try:
        res = await asyncio.to_thread(
            RaidService.controller_action, req.controller_id, req.action, req.drives, req.level, req.vd, req.name, req.confirm
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return _raid_response(res)
