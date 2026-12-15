import json
import mimetypes
import os
import shutil
from typing import List, Optional
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.controllers.auth_controller import get_current_user
from app.db.database import get_db
from app.models.settings import SubAccount, Website
from app.models.user import User
from app.services.file_service import FileService
from app.schemas.deploy_schemas import (
    FileChmodRequest,
    FileDeleteRequest,
    FileMkdirRequest,
    FileRenameRequest,
    FileTransferRequest,
    FileTrashIdsRequest,
    FileUnzipRequest,
    FileWriteRequest,
    FileZipRequest,
)

async def _get_subaccount_roots(db: AsyncSession, user: User) -> Optional[List[str]]:
    if (user.role or "").lower() != "subaccount":
        return None
    sub_q = await db.execute(select(SubAccount).where(SubAccount.email == user.email.lower()))
    sub = sub_q.scalar_one_or_none()
    allowed = set(json.loads(sub.resources or "[]")) if sub else set()
    if not allowed:
        return []
    sites_q = await db.execute(select(Website).where(Website.domain.in_(list(allowed))))
    return [os.path.realpath(s.root) for s in sites_q.scalars().all() if s.root]


def _check_path_in_roots(path_str: str, roots: Optional[List[str]]):
    if roots is None:
        return
    resolved = os.path.realpath(FileService._resolve_path(path_str))
    for r in roots:
        if resolved == r or resolved.startswith(r + os.sep):
            return
    raise HTTPException(status_code=403, detail="Access restricted to your allocated website directories.")


_NOT_PATHS = {"content", "create_only", "permanent", "mode"}


async def _guard_subaccount_files(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    roots = await _get_subaccount_roots(db, current_user)
    if roots is None:
        return
    if "/trash" in request.url.path:
        raise HTTPException(status_code=403, detail="Trash operations are restricted for sub-accounts.")
    q_path = request.query_params.get("path")
    if q_path:
        _check_path_in_roots(q_path, roots)
    # Uploads are forms, and check their target folder themselves.
    if request.method != "GET" and not request.url.path.endswith("/files/upload"):
        try:
            body = await request.json()
        except Exception:
            body = None
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="Invalid request.")
        for key, val in body.items():
            if key in _NOT_PATHS:
                continue
            # Anything unknown counts as a path, so a new field can't slip past this check.
            for item in val if isinstance(val, list) else [val]:
                if isinstance(item, str):
                    _check_path_in_roots(item, roots)


router = APIRouter(
    prefix="/files",
    tags=["Advanced File Manager"],
    dependencies=[Depends(_guard_subaccount_files)],
)


@router.get("/list")
async def list_directory(
    path: Optional[str] = Query("", description="Relative or absolute path"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    roots = await _get_subaccount_roots(db, current_user)
    if roots is not None:
        if not (path or "").strip():
            entries = []
            for r in roots:
                if os.path.isdir(r):
                    entries.append({
                        "name": os.path.basename(r) or r,
                        "path": r,
                        "is_dir": True,
                        "size": 0,
                        "modified": "",
                        "permissions": "drwxr-xr-x",
                    })
            return {"path": "/", "items": entries, "parent": "/"}
        _check_path_in_roots(path or "", roots)
    try:
        return FileService.list_dir(path or "", include_drives=(roots is None))
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/read")
async def read_file(
    path: str = Query(..., description="File path to read"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    roots = await _get_subaccount_roots(db, current_user)
    _check_path_in_roots(path, roots)
    try:
        resolved = FileService._resolve_path(path)
        content = FileService.read_file(resolved)
        return {"path": FileService._norm(resolved), "content": content}
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/download")
async def download_file(path: str = Query(..., description="File path to download")):
    try:
        resolved = FileService._resolve_path(path)
        if not os.path.exists(resolved):
            raise FileNotFoundError(f"File not found: {resolved}")
        if os.path.isdir(resolved):
            raise IsADirectoryError("Create a .zip archive before downloading a directory.")
        return FileResponse(
            path=resolved,
            filename=os.path.basename(resolved),
            media_type="application/octet-stream",
        )
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/view")
async def view_file(path: str = Query(..., description="File path to preview inline")):
    try:
        resolved = FileService._resolve_path(path)
        if not os.path.exists(resolved):
            raise FileNotFoundError(f"File not found: {resolved}")
        if os.path.isdir(resolved):
            raise IsADirectoryError("Cannot preview a directory.")
        mime_type, _ = mimetypes.guess_type(resolved)
        return FileResponse(
            path=resolved,
            media_type=mime_type or "application/octet-stream",
        )
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/write")
async def write_file(req: FileWriteRequest):
    try:
        return FileService.write_file(req.path, req.content, create_only=req.create_only)
    except FileExistsError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/mkdir")
async def make_directory(req: FileMkdirRequest):
    try:
        return FileService.create_folder(req.path)
    except FileExistsError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/rename")
async def rename_item(req: FileRenameRequest):
    try:
        return FileService.rename_item(req.old_path, req.new_path)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except FileExistsError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/copy")
async def copy_items(req: FileTransferRequest):
    try:
        return FileService.transfer_items(req.source_paths, req.destination_dir, move=False)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except FileExistsError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/move")
async def move_items(req: FileTransferRequest):
    try:
        return FileService.transfer_items(req.source_paths, req.destination_dir, move=True)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except FileExistsError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/delete")
async def delete_item(req: FileDeleteRequest):
    try:
        targets = req.paths if req.paths else ([req.path] if req.path else [])
        if req.permanent:
            return FileService.delete_items(targets)
        return FileService.move_to_trash(targets)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/trash")
async def list_trash():
    try:
        return FileService.list_trash()
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/trash/move")
async def move_to_trash(req: FileDeleteRequest):
    try:
        targets = req.paths if req.paths else ([req.path] if req.path else [])
        return FileService.move_to_trash(targets)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/trash/restore")
async def restore_trash(req: FileTrashIdsRequest):
    try:
        return FileService.restore_trash(req.trash_ids)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except FileExistsError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/trash/delete")
async def delete_trash_items(req: FileTrashIdsRequest):
    try:
        return FileService.delete_trash_items(req.trash_ids)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/trash/empty")
async def empty_trash():
    try:
        return FileService.empty_trash()
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/upload")
async def upload_files(
    target_dir: str = Form(...),
    files: List[UploadFile] = File(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _check_path_in_roots(target_dir, await _get_subaccount_roots(db, current_user))
    try:
        resolved_dir = FileService._resolve_path(target_dir)
        if not os.path.isdir(resolved_dir):
            raise NotADirectoryError(f"Target directory not found: {resolved_dir}")

        saved: List[str] = []
        for upload in files:
            safe_name = os.path.basename(upload.filename or "")
            if not safe_name or safe_name in (".", ".."):
                raise ValueError(f"Invalid filename: {upload.filename}")
            dest_path = os.path.join(resolved_dir, safe_name)
            with open(dest_path, "wb") as out:
                shutil.copyfileobj(upload.file, out)
            saved.append(safe_name)

        return {
            "success": True,
            "files": saved,
            "message": f"Uploaded {len(saved)} file(s) to {FileService._norm(resolved_dir)}.",
        }
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/zip")
async def zip_item(req: FileZipRequest):
    try:
        return FileService.zip_item(req.source_path, req.target_zip)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/unzip")
async def unzip_item(req: FileUnzipRequest):
    try:
        return FileService.unzip_item(req.zip_path, req.extract_to)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/chmod")
async def chmod_item(req: FileChmodRequest):
    try:
        return FileService.chmod_item(req.path, req.mode)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
