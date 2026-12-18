import asyncio
import json
import mimetypes
import os
import shutil
import subprocess
import sys
from typing import Any, Dict, List, Optional, Tuple
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.controllers.auth_controller import get_current_user
from app.db.database import get_db
from app.models.settings import SubAccount, Website
from app.models.user import User
from app.services import os_user_service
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

_BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

# ----------------------------------------------------------------------
# Who is asking: admins see the host; sub-accounts see their roots (+ OS home)
# ----------------------------------------------------------------------


async def _load_sub(db: AsyncSession, user: User) -> Optional[SubAccount]:
    sub_q = await db.execute(select(SubAccount).where(SubAccount.email == user.email.lower()))
    return sub_q.scalar_one_or_none()


def _os_home_of(sub: Optional[SubAccount]) -> Optional[Dict[str, Any]]:
    """The sub-account's OS account, when one was created and is usable."""
    if not sub or not sub.enabled or sub.os_user_status != "created" or not sub.os_username:
        return None
    info = os_user_service.get_posix_user(sub.os_username)
    home = (info or {}).get("home") or sub.os_home or ""
    if not home or not os.path.isdir(home):
        return None
    return {"name": sub.os_username, "home": os.path.realpath(home),
            "uid": (info or {}).get("uid"), "gid": (info or {}).get("gid")}


async def _get_subaccount_roots(db: AsyncSession, user: User) -> Optional[List[str]]:
    if (user.role or "").lower() != "subaccount":
        return None
    sub = await _load_sub(db, user)
    allowed = set(json.loads(sub.resources or "[]")) if sub else set()
    roots: List[str] = []
    if allowed:
        sites_q = await db.execute(select(Website).where(Website.domain.in_(list(allowed))))
        roots = [os.path.realpath(s.root) for s in sites_q.scalars().all() if s.root]
    home = _os_home_of(sub)
    if home:
        roots.insert(0, home["home"])
    return roots


def _check_path_in_roots(path_str: str, roots: Optional[List[str]]):
    if roots is None:
        return
    resolved = os.path.realpath(FileService._resolve_path(path_str))
    for r in roots:
        if resolved == r or resolved.startswith(r + os.sep):
            return
    raise HTTPException(status_code=403, detail="Access restricted to your home folder and allocated website directories.")


# ----------------------------------------------------------------------
# File operations: in-process for admins, as the OS user inside its home
# ----------------------------------------------------------------------

_PATH_ARGS = {
    "list_dir": (0,), "read_file": (0,), "write_file": (0,), "create_folder": (0,),
    "rename_item": (0, 1), "transfer_items": (0, 1), "move_to_trash": (0,), "delete_items": (0,),
    "zip_item": (0, 1), "unzip_item": (0, 1), "chmod_item": (0,),
}
_USER_TRASH_OPS = {"list_trash", "restore_trash", "delete_trash_items", "empty_trash"}
_ERRORS = {
    "FileNotFoundError": FileNotFoundError, "PermissionError": PermissionError, "FileExistsError": FileExistsError,
    "IsADirectoryError": IsADirectoryError, "NotADirectoryError": NotADirectoryError,
}


class FileOps:
    """Dispatch FileService calls.

    For a sub-account with an OS account (POSIX, panel running as root), any operation that
    touches its home runs in a worker process with that user's uid/gid. Every other sub-account
    path is pinned to its real parent folder first, so a symlink the customer swaps in after the
    access check cannot redirect a root-run operation.
    """

    def __init__(self, run_as: Optional[Dict[str, Any]] = None, pin_paths: bool = False, roots: Optional[List[str]] = None):
        self.run_as = run_as
        self.pin_paths = pin_paths
        self.roots = roots

    def _check_pinned(self, pinned: str) -> None:
        """Re-check after pinning: a link swapped since the request was checked must not widen access."""
        if self.roots is None or self._in_home(pinned):
            return
        if not any(pinned == r or pinned.startswith(r + os.sep) for r in self.roots):
            raise PermissionError("Access restricted to your home folder and allocated website directories.")

    @staticmethod
    def _pin(path: str) -> str:
        absolute = FileService._resolve_path(path)
        parent, base = os.path.split(absolute.rstrip(os.sep) or absolute)
        return os.path.join(os.path.realpath(parent), base) if base else os.path.realpath(absolute)

    def _in_home(self, pinned: str) -> bool:
        home = (self.run_as or {}).get("home", "")
        return bool(home) and (pinned == home or pinned.startswith(home + os.sep))

    def _prepare(self, op: str, args: Tuple[Any, ...]) -> Tuple[List[Any], bool]:
        out = list(args)
        touches_home = False
        if not self.pin_paths:
            return out, False
        for i in _PATH_ARGS.get(op, ()):
            if i >= len(out) or out[i] is None:
                continue
            if isinstance(out[i], list):
                out[i] = [self._pin(p) for p in out[i]]
                pinned_list = out[i]
            else:
                out[i] = self._pin(out[i])
                pinned_list = [out[i]]
            for p in pinned_list:
                self._check_pinned(p)
                touches_home = touches_home or self._in_home(p)
        return out, touches_home

    def _uses_worker(self, op: str, touches_home: bool) -> bool:
        return self.run_as is not None and (touches_home or op in _USER_TRASH_OPS)

    def _worker(self, op: str, args: List[Any], kwargs: Dict[str, Any], stdin_extra: Optional[bytes] = None,
                raw_output: bool = False) -> Any:
        ra = self.run_as or {}
        header = json.dumps({"uid": ra["uid"], "gid": ra["gid"], "home": ra["home"], "op": op, "args": args, "kwargs": kwargs})
        proc = subprocess.run(
            [sys.executable, "-E", "-s", "-c",
             f"import sys; sys.path.insert(0, {_BACKEND_DIR!r}); from app.services.file_ops_worker import main; sys.exit(main())"],
            input=header.encode("utf-8") + b"\n" + (stdin_extra or b""),
            capture_output=True, timeout=600, cwd="/",
            env={"PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8"},
        )
        if proc.returncode == 0:
            return proc.stdout if raw_output else json.loads(proc.stdout.decode("utf-8") or "{}")
        try:
            err = json.loads(proc.stdout.decode("utf-8"))
        except Exception:
            err = {"error": "RuntimeError", "message": (proc.stderr or b"File operation failed.").decode("utf-8", "replace")[-400:]}
        raise _ERRORS.get(err.get("error", ""), ValueError)(err.get("message", "File operation failed."))

    async def call(self, op: str, *args: Any, **kwargs: Any) -> Any:
        prepared, touches_home = self._prepare(op, args)
        if self._uses_worker(op, touches_home):
            return await asyncio.to_thread(self._worker, op, prepared, kwargs)
        return await asyncio.to_thread(getattr(FileService, op), *prepared, **kwargs)

    # Streaming helpers for upload / download
    def target(self, path: str) -> Tuple[str, bool]:
        if not self.pin_paths:
            return FileService._resolve_path(path), False
        pinned = self._pin(path)
        self._check_pinned(pinned)
        return pinned, self.run_as is not None and self._in_home(pinned)

    async def upload_as_user(self, dest_path: str, data: bytes) -> None:
        await asyncio.to_thread(self._worker, "upload", [dest_path], {}, data)

    async def read_bytes_as_user(self, path: str) -> bytes:
        return await asyncio.to_thread(self._worker, "download", [path], {}, None, True)


async def _file_ops(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> FileOps:
    if (current_user.role or "").lower() != "subaccount":
        return FileOps()
    sub = await _load_sub(db, current_user)
    home = _os_home_of(sub)
    run_as = None
    if home and home.get("uid") is not None and os.name != "nt" and os_user_service.is_privileged():
        run_as = home
    return FileOps(run_as=run_as, pin_paths=True, roots=await _get_subaccount_roots(db, current_user))


_NOT_PATHS = {"content", "create_only", "permanent", "mode", "trash_ids"}


async def _guard_subaccount_files(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    roots = await _get_subaccount_roots(db, current_user)
    if roots is None:
        return
    if "/trash" in request.url.path:
        # Trash is per OS user: allowed only when operations run as the customer's own account.
        ops = await _file_ops(current_user, db)
        if ops.run_as is None:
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


def _http_error(e: Exception) -> HTTPException:
    if isinstance(e, HTTPException):
        return e
    if isinstance(e, FileNotFoundError):
        return HTTPException(status_code=404, detail=str(e))
    if isinstance(e, FileExistsError):
        return HTTPException(status_code=409, detail=str(e))
    if isinstance(e, PermissionError):
        return HTTPException(status_code=403, detail=str(e))
    return HTTPException(status_code=400, detail=str(e))


@router.get("/list")
async def list_directory(
    path: Optional[str] = Query("", description="Relative or absolute path"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    fs: FileOps = Depends(_file_ops),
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
        return await fs.call("list_dir", path or "", include_drives=(roots is None))
    except Exception as e:
        raise _http_error(e)


@router.get("/read")
async def read_file(
    path: str = Query(..., description="File path to read"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    fs: FileOps = Depends(_file_ops),
):
    roots = await _get_subaccount_roots(db, current_user)
    _check_path_in_roots(path, roots)
    try:
        target, _ = fs.target(path)
        content = await fs.call("read_file", target)
        return {"path": FileService._norm(target), "content": content}
    except Exception as e:
        raise _http_error(e)


async def _file_response(path: str, fs: FileOps, filename: Optional[str], media_type: str):
    target, as_user = fs.target(path)
    if as_user:
        data = await fs.read_bytes_as_user(target)
        headers = {"Content-Disposition": f'attachment; filename="{os.path.basename(target)}"'} if filename else {}
        return StreamingResponse(iter([data]), media_type=media_type, headers=headers)
    if not os.path.exists(target):
        raise FileNotFoundError(f"File not found: {target}")
    if os.path.isdir(target):
        raise IsADirectoryError("Create a .zip archive before downloading a directory." if filename else "Cannot preview a directory.")
    return FileResponse(path=target, filename=os.path.basename(target) if filename else None, media_type=media_type)


@router.get("/download")
async def download_file(path: str = Query(..., description="File path to download"), fs: FileOps = Depends(_file_ops)):
    try:
        return await _file_response(path, fs, os.path.basename(path), "application/octet-stream")
    except Exception as e:
        raise _http_error(e)


@router.get("/view")
async def view_file(path: str = Query(..., description="File path to preview inline"), fs: FileOps = Depends(_file_ops)):
    try:
        mime_type, _ = mimetypes.guess_type(path)
        return await _file_response(path, fs, None, mime_type or "application/octet-stream")
    except Exception as e:
        raise _http_error(e)


@router.post("/write")
async def write_file(req: FileWriteRequest, fs: FileOps = Depends(_file_ops)):
    try:
        return await fs.call("write_file", req.path, req.content, create_only=req.create_only)
    except Exception as e:
        raise _http_error(e)


@router.post("/mkdir")
async def make_directory(req: FileMkdirRequest, fs: FileOps = Depends(_file_ops)):
    try:
        return await fs.call("create_folder", req.path)
    except Exception as e:
        raise _http_error(e)


@router.post("/rename")
async def rename_item(req: FileRenameRequest, fs: FileOps = Depends(_file_ops)):
    try:
        return await fs.call("rename_item", req.old_path, req.new_path)
    except Exception as e:
        raise _http_error(e)


@router.post("/copy")
async def copy_items(req: FileTransferRequest, fs: FileOps = Depends(_file_ops)):
    try:
        return await fs.call("transfer_items", req.source_paths, req.destination_dir, move=False)
    except Exception as e:
        raise _http_error(e)


@router.post("/move")
async def move_items(req: FileTransferRequest, fs: FileOps = Depends(_file_ops)):
    try:
        return await fs.call("transfer_items", req.source_paths, req.destination_dir, move=True)
    except Exception as e:
        raise _http_error(e)


@router.post("/delete")
async def delete_item(req: FileDeleteRequest, fs: FileOps = Depends(_file_ops)):
    try:
        targets = req.paths if req.paths else ([req.path] if req.path else [])
        if req.permanent:
            return await fs.call("delete_items", targets)
        return await fs.call("move_to_trash", targets)
    except Exception as e:
        raise _http_error(e)


@router.get("/trash")
async def list_trash(fs: FileOps = Depends(_file_ops)):
    try:
        return await fs.call("list_trash")
    except Exception as e:
        raise _http_error(e)


@router.post("/trash/move")
async def move_to_trash(req: FileDeleteRequest, fs: FileOps = Depends(_file_ops)):
    try:
        targets = req.paths if req.paths else ([req.path] if req.path else [])
        return await fs.call("move_to_trash", targets)
    except Exception as e:
        raise _http_error(e)


@router.post("/trash/restore")
async def restore_trash(req: FileTrashIdsRequest, fs: FileOps = Depends(_file_ops)):
    try:
        return await fs.call("restore_trash", req.trash_ids)
    except Exception as e:
        raise _http_error(e)


@router.post("/trash/delete")
async def delete_trash_items(req: FileTrashIdsRequest, fs: FileOps = Depends(_file_ops)):
    try:
        return await fs.call("delete_trash_items", req.trash_ids)
    except Exception as e:
        raise _http_error(e)


@router.post("/trash/empty")
async def empty_trash(fs: FileOps = Depends(_file_ops)):
    try:
        return await fs.call("empty_trash")
    except Exception as e:
        raise _http_error(e)


@router.post("/upload")
async def upload_files(
    target_dir: str = Form(...),
    files: List[UploadFile] = File(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    fs: FileOps = Depends(_file_ops),
):
    _check_path_in_roots(target_dir, await _get_subaccount_roots(db, current_user))
    try:
        resolved_dir, as_user = fs.target(target_dir)
        if not as_user and not os.path.isdir(resolved_dir):
            raise NotADirectoryError(f"Target directory not found: {resolved_dir}")

        saved: List[str] = []
        for upload in files:
            safe_name = os.path.basename(upload.filename or "")
            if not safe_name or safe_name in (".", ".."):
                raise ValueError(f"Invalid filename: {upload.filename}")
            dest_path = os.path.join(resolved_dir, safe_name)
            if as_user:
                await fs.upload_as_user(dest_path, await upload.read())
            else:
                with open(dest_path, "wb") as out:
                    shutil.copyfileobj(upload.file, out)
            saved.append(safe_name)

        return {
            "success": True,
            "files": saved,
            "message": f"Uploaded {len(saved)} file(s) to {FileService._norm(resolved_dir)}.",
        }
    except Exception as e:
        raise _http_error(e)


@router.post("/zip")
async def zip_item(req: FileZipRequest, fs: FileOps = Depends(_file_ops)):
    try:
        return await fs.call("zip_item", req.source_path, req.target_zip)
    except Exception as e:
        raise _http_error(e)


@router.post("/unzip")
async def unzip_item(req: FileUnzipRequest, fs: FileOps = Depends(_file_ops)):
    try:
        return await fs.call("unzip_item", req.zip_path, req.extract_to)
    except Exception as e:
        raise _http_error(e)


@router.post("/chmod")
async def chmod_item(req: FileChmodRequest, fs: FileOps = Depends(_file_ops)):
    try:
        return await fs.call("chmod_item", req.path, req.mode)
    except Exception as e:
        raise _http_error(e)
