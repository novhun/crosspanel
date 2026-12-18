"""
Run one File Manager operation as an unprivileged OS user.

The panel (root) starts this module in a fresh interpreter. After importing, it drops to the
customer's uid/gid, moves into their home and performs exactly one FileService call, so the
kernel enforces what that user may read or write (symlinks included).

Protocol (stdin): first line is a JSON header {"uid", "gid", "home", "op", "args", "kwargs"}.
  - op "upload":   remaining stdin bytes are written to args[0] (a file path).
  - op "download": the file at args[0] is streamed raw to stdout.
  - any FileService method in ALLOWED_OPS: the JSON result is printed to stdout.
Errors are printed as {"error": <exception class>, "message": ...} with exit code 2.
"""

from __future__ import annotations

import json
import os
import sys

ALLOWED_OPS = {
    "list_dir", "read_file", "write_file", "create_folder", "rename_item", "transfer_items",
    "move_to_trash", "delete_items", "zip_item", "unzip_item", "chmod_item",
    "list_trash", "restore_trash", "delete_trash_items", "empty_trash",
}


def _drop_privileges(uid: int, gid: int, home: str) -> None:
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        os.setgroups([])
        os.setgid(gid)
        os.setuid(uid)
    elif hasattr(os, "geteuid") and os.geteuid() != uid:
        raise PermissionError("File worker must start as root or as the target user.")
    os.environ["HOME"] = home
    os.chdir(home)
    os.umask(0o027)


def main() -> int:
    stdin = sys.stdin.buffer
    header = json.loads(stdin.readline().decode("utf-8"))
    from app.services.file_service import FileService  # import while still privileged

    try:
        _drop_privileges(int(header["uid"]), int(header["gid"]), header["home"])
        # Defaults that depend on HOME must be recomputed for this user.
        FileService.DEFAULT_DIR = header["home"]
        FileService.TRASH_ROOT = os.path.join(header["home"], ".local", "share", "Trash")
        op = header["op"]
        args = header.get("args") or []
        kwargs = header.get("kwargs") or {}
        if op == "upload":
            with open(args[0], "wb") as out:
                while True:
                    chunk = stdin.read(1024 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
            result = {"success": True}
        elif op == "download":
            with open(args[0], "rb") as src:
                # Fail before any bytes are sent if it is a directory.
                if os.path.isdir(args[0]):
                    raise IsADirectoryError("Create a .zip archive before downloading a directory.")
                out = sys.stdout.buffer
                while True:
                    chunk = src.read(1024 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
                out.flush()
            return 0
        elif op in ALLOWED_OPS:
            result = getattr(FileService, op)(*args, **kwargs)
        else:
            raise ValueError(f"Unsupported operation: {op}")
    except Exception as exc:  # reported back to the panel, which maps it to an HTTP status
        sys.stdout.write(json.dumps({"error": type(exc).__name__, "message": str(exc)}))
        return 2
    sys.stdout.write(json.dumps(result, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
